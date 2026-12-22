"""PII review: detection by name, allowed methods per destination type, protection applied to values, and the gate."""

import base64
import json
import sys
import types
from datetime import date, datetime

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.api.routes.pg_migration import (PiiApprove, PiiChange, PiiSettings, approve_pii, change_pii, change_pii_settings, get_pii_manifest,
                                         get_pii)
from app.services.pg import mapping_store, pii
from app.services.pg.config import PgConfig, set_pg_config
from app.services.pg.mapping import ColumnMapping, PgMapping, TableMapping


@pytest.fixture(autouse=True)
def _workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = PgConfig(host="h", database="d")
    set_pg_config(cfg)
    mapping_store.mark("compared", cfg.key)
    mapping_store.mark("proposed", cfg.key)


def _mapping() -> PgMapping:
    cols = {"Email": "varchar(100)", "Password": "varchar(50)", "DateOfBirth": "date", "Ssn": "varchar(11)",
            "Notes": "text", "Salary": "integer", "ClassName": "varchar(20)"}
    src = {"Customer": {c: {"type": t.replace("varchar", "nvarchar") if "varchar" in t else t, "nullable": True} for c, t in cols.items()}}
    dest = {"customer": {c.lower(): {"type": {"Email": "text", "Password": "text", "Ssn": "varchar(20)"}.get(c, t), "nullable": c != "Ssn"}
                         for c, t in cols.items()}}
    t = TableMapping(source="Customer", dest="customer", status="approved",
                     columns=[ColumnMapping(source=c, dest=c.lower(), type_level="exact") for c in cols])
    return PgMapping(destination_schema_exists=True, tables=[t], source_columns=src, dest_columns=dest)


def test_detection_by_name_is_word_aware() -> None:
    assert pii.detect("Email")[0] == "email" and pii.detect("customer_email_address")[0] == "email"
    assert pii.detect("DateOfBirth") == ("birth_date", "generalize") and pii.detect("dob")[0] == "birth_date"
    assert pii.detect("Ssn")[0] == "national_id" and pii.detect("PasswordHash")[0] == "credential"
    assert pii.detect("CardNumber")[0] == "payment"
    assert pii.detect("ClassName")[0] is None and pii.detect("Notes")[0] is None  # "classname" must not hit "ssn"


def test_allowed_methods_follow_the_destination_column() -> None:
    assert set(pii.allowed("nvarchar(20)", "text", True)) == {"none", "mask", "hash", "encrypt", "redact"}
    assert "hash" not in pii.allowed("nvarchar(20)", "varchar(20)", True)  # 64 hex characters would not fit
    assert "encrypt" not in pii.allowed("nvarchar(20)", "varchar(20)", True)
    assert pii.allowed("date", "date", False) == ["none", "generalize"]
    assert pii.allowed("int", "integer", True) == ["none", "redact"]


def test_protection_functions() -> None:
    assert pii._mask("123-45-6789") == "*******6789" and pii._mask("ab") == "**"
    assert pii._mask("jane@corp.com", pii.default_mask("email")) == "j***@corp.com"
    assert pii._year(date(1990, 5, 17)) == date(1990, 1, 1)
    assert pii._year(datetime(1990, 5, 17, 8, 30)) == datetime(1990, 1, 1)
    assert pii._year("not a date") is None
    h = pii.protector("hash")
    assert h("a") == h("a") != h("b") and len(h("a")) == 64
    enc = pii.protector("encrypt")
    token = enc("secret")
    assert Fernet(base64.urlsafe_b64encode(pii._resolve("encrypt"))).decrypt(token.encode()) == b"secret"
    assert len(enc("x" * 11)) <= pii._token_len(11)


def test_rows_start_from_detection_and_a_choice_sticks() -> None:
    m = _mapping()
    by = {r["column"]: r for r in pii.rows(m)}
    assert by["Email"]["pii"] and by["Email"]["method"] == "mask"
    assert by["Ssn"]["method"] == "none"  # suggested "encrypt" does not fit varchar(20) for a varchar(11) source
    assert not by["Notes"]["pii"]
    pii.update(m, ["Customer.Notes"], True, "other", "hash")
    assert {r["column"]: r for r in pii.rows(m)}["Notes"]["method"] == "hash"
    pii.update(m, ["Customer.Notes"], False, None, None)
    assert {r["column"]: r for r in pii.rows(m)}["Notes"]["method"] == "none"  # not PII, never changed
    with pytest.raises(ValueError):
        pii.update(m, ["Customer.Salary"], True, None, "hash")  # integer destination
    with pytest.raises(ValueError):
        pii.update(m, ["Nope.x"], True, None, None)


def test_approval_is_undone_by_any_change() -> None:
    m = _mapping()
    assert not pii.is_approved(m)
    pii.approve(m)
    assert pii.is_approved(m)
    pii.update(m, ["Customer.Email"], None, None, "hash")
    assert not pii.is_approved(m)
    pii.approve(m)
    m.tables[0].columns.pop()  # the mapping changed
    assert not pii.is_approved(m)
    with pytest.raises(RuntimeError):
        pii.protectors(m)


async def test_api_requires_the_mapping_approved_and_flags_unprotected_pii() -> None:
    cfg, m = PgConfig(host="h", database="d"), _mapping()
    mapping_store.save_mapping(m)
    resp = await approve_pii(PiiApprove())
    assert resp.status_code == 409 and "mapping first" in json.loads(resp.body)["error"]
    mapping_store.mark("approved", f"{cfg.key}|{m.fingerprint()}")
    resp = await approve_pii(PiiApprove())  # Ssn and Password-like columns left as "Keep as is"
    assert resp.status_code == 409 and json.loads(resp.body)["unprotected"] >= 1
    assert (await change_pii(PiiChange(keys=["Customer.Ssn"], method="mask"))).status_code == 200
    assert (await change_pii(PiiChange(keys=["Customer.Ssn"], method="hash"))).status_code == 422
    data = json.loads((await approve_pii(PiiApprove(accept_unprotected=True))).body)["data"]
    assert data["approved"] and json.loads((await get_pii()).body)["data"]["approved"]


async def test_the_copy_is_refused_until_pii_is_approved() -> None:
    from app.api.routes.pg_migration import CopyRequest, start_copy

    cfg, m = PgConfig(host="h", database="d"), _mapping()
    mapping_store.save_mapping(m)
    mapping_store.mark("approved", f"{cfg.key}|{m.fingerprint()}")
    resp = await start_copy(CopyRequest())
    assert resp.status_code == 409 and "PII" in json.loads(resp.body)["error"]


def test_a_table_the_copy_creates_is_created_with_text_columns_for_hash_and_encrypt() -> None:
    from app.models.schemas import ColumnMetadata, TableMetadata
    from app.services.pg import ddl

    src = {"dbo.People": {"Ssn": {"type": "nvarchar(11)", "nullable": True}, "Email": {"type": "nvarchar(50)", "nullable": True}}}
    t = TableMapping(source="dbo.People", dest="people", status="approved",
                     columns=[ColumnMapping(source=c, dest=c.lower(), type_level="exact") for c in src["dbo.People"]])
    m = PgMapping(destination_schema_exists=False, tables=[t], source_columns=src, dest_columns={})
    by = {r["column"]: r for r in pii.rows(m)}
    assert by["Ssn"]["generated"] and by["Ssn"]["dest_type"] == "varchar(11)" and "encrypt" in by["Ssn"]["allowed"]
    pii.update(m, ["dbo.People.Ssn"], True, None, "encrypt")
    pii.update(m, ["dbo.People.Email"], None, None, "mask")
    assert pii.text_columns(m) == {"dbo.People.Ssn"}
    cols = [ColumnMetadata(name=c, data_type="nvarchar(11)", nullable=True, is_primary_key=False, is_foreign_key=False) for c in ("Ssn", "Email")]
    script = ddl.generate_ddl([TableMetadata(name="dbo.People", estimated_row_count=0, columns=cols, indexes=[])],
                              as_text=pii.text_columns(m))
    assert '"Ssn" text' in script and '"Email" varchar(11)' in script


# ── masking rules ───────────────────────────────────────────────────────────

def _rule(**kw) -> dict:
    return pii.default_mask(None) | kw


@pytest.mark.parametrize("value, rule, expected", [
    ("abcdef", _rule(keep_first=2, keep_last=2), "ab**ef"),
    ("abcdef", _rule(keep_first=0, keep_last=1), "*****f"),
    ("abcd", _rule(keep_last=1, char="#"), "###d"),
    ("123-45-6789", _rule(keep_separators=True), "***-**-6789"),
    ("123-45-6789", _rule(), "*******6789"),
    ("jane@corp.com", pii.default_mask("email"), "j***@corp.com"),
    ("abc", pii.default_mask("email"), "a**"),  # no "@": nothing to keep as a domain
    ("abcd", _rule(keep_last=4), "****"),  # no longer than the kept part: fully hidden
    ("ab", _rule(keep_first=2, keep_last=2), "**"),
])
def test_mask_rules(value, rule, expected) -> None:
    assert pii._mask(value, rule) == expected


@pytest.mark.parametrize("bad", [{"keep_last": 21}, {"keep_first": -1}, {"keep_first": True}, {"keep_last": "2"}, {"nope": 1},
                                 {"char": "**"}, {"char": " "}, {"char": ""}, {"keep_domain": "yes"}, {"keep_separators": 1}])
def test_update_rejects_bad_mask_rules(bad) -> None:
    m = _mapping()
    with pytest.raises(ValueError):
        pii.update(m, ["Customer.Email"], None, None, None, bad)
    assert not pii._load().get("columns")  # nothing saved


def test_update_rejects_mask_on_a_column_that_is_not_masked() -> None:
    m = _mapping()
    with pytest.raises(ValueError, match="only to columns protected with Mask"):
        pii.update(m, ["Customer.Notes"], None, None, None, {"keep_last": 2})
    with pytest.raises(ValueError):  # Password is encrypted, not masked
        pii.update(m, ["Customer.Password"], None, None, None, {"keep_last": 2})


@pytest.mark.parametrize("category, keep_first, keep_last, ok", [
    ("credential", 0, 0, True), ("credential", 0, 1, False), ("credential", 1, 0, False),
    ("payment", 6, 4, True), ("payment", 6, 5, False), ("national_id", 0, 4, True), ("national_id", 2, 3, False),
    ("email", 5, 5, True), ("other", 20, 20, True),
])
def test_mask_may_not_show_more_than_the_category_allows(category, keep_first, keep_last, ok) -> None:
    m = _mapping()
    args = (m, ["Customer.Notes"], True, category, "mask", {"keep_first": keep_first, "keep_last": keep_last})
    if ok:
        pii.update(*args)
        assert {r["column"]: r for r in pii.rows(m)}["Notes"]["mask"]["keep_last"] == keep_last
    else:
        with pytest.raises(ValueError, match="at most"):
            pii.update(*args)
        assert not {r["column"]: r for r in pii.rows(m)}["Notes"]["pii"]  # nothing saved
    assert pii.over_limit(category, _rule(keep_first=keep_first, keep_last=keep_last)) is not ok


def test_problems_flags_a_mask_that_breaks_the_limit_after_a_category_change() -> None:
    m = _mapping()
    pii.update(m, ["Customer.Notes"], True, "other", "mask", {"keep_last": 4})
    assert pii.problems([r for r in pii.rows(m) if r["pii"]]) == []
    pii.update(m, ["Customer.Notes"], None, "credential", None)
    assert [p["key"] for p in pii.problems([r for r in pii.rows(m) if r["pii"]])] == ["Customer.Notes"]


def test_rows_expose_the_mask_defaults_by_category() -> None:
    by = {r["column"]: r for r in pii.rows(_mapping())}
    assert by["Email"]["mask"] == pii.default_mask("email") and by["Email"]["mask"]["keep_domain"]
    assert by["Ssn"]["mask"] == pii.default_mask("national_id") | {"keep_last": 4}
    assert by["Password"]["mask"]["keep_last"] == 0 and by["Password"]["mask"]["keep_first"] == 0  # credential: show nothing
    assert by["Notes"]["mask"] == pii.default_mask(None) and by["Notes"]["mask"]["keep_last"] == 4 and not by["Notes"]["mask"]["keep_domain"]


# ── hash and encrypt algorithms ─────────────────────────────────────────────

_K = b"k" * 32  # fake key


@pytest.mark.parametrize("alg, length", [("hmac-sha256", 64), ("sha256", 64), ("hmac-sha512", 128), ("sha512", 128)])
def test_hash_algorithms(alg, length) -> None:
    assert set(pii._HASH_LEN) == set(pii.HASH_ALGORITHMS) and pii._HASH_LEN[alg] == length
    h = pii._hasher(alg, _K)
    assert len(h("a")) == length and h("a") == h("a") != h("b") and h(1) == h("1")
    assert pii._hasher(alg, b"j" * 32)("a") != h("a")  # a different key gives a different hash


def test_hmac_differs_from_a_plain_salted_hash() -> None:
    assert pii._hasher("hmac-sha256", _K)("a") != pii._hasher("sha256", _K)("a")
    assert pii._hasher("hmac-sha512", _K)("a") != pii._hasher("sha512", _K)("a")


@pytest.mark.parametrize("alg", list(pii.HASH_ALGORITHMS))
def test_per_column_hash_keys(alg) -> None:
    on, off = pii._hasher(alg, _K, "T.a"), pii._hasher(alg, _K)
    assert on("v") != pii._hasher(alg, _K, "T.b")("v") and on("v") == pii._hasher(alg, _K, "T.a")("v")
    assert off("v") == pii._hasher(alg, _K, None)("v")


def test_per_column_setting_reaches_the_protector() -> None:
    a, b = pii.protector("hash", column="T.a"), pii.protector("hash", column="T.b")
    assert a("v") == b("v")  # per_column is off
    pii.set_settings("hash", {"per_column": True})
    a, b = pii.protector("hash", column="T.a"), pii.protector("hash", column="T.b")
    assert a("v") != b("v") and a("v") == pii.protector("hash", column="T.a")("v")


def test_a_longer_hash_needs_a_wider_column() -> None:
    for alg, n in (("sha512", 100), ("hmac-sha512", 100)):
        assert "hash" not in pii.allowed("nvarchar(100)", f"varchar({n})", False, hash_len=pii._HASH_LEN[alg])
    assert "hash" in pii.allowed("nvarchar(100)", "varchar(100)", False, hash_len=64)
    for dest in ("varchar(128)", "varchar(200)", "text"):
        assert "hash" in pii.allowed("nvarchar(100)", dest, False, hash_len=128)


@pytest.mark.parametrize("alg", list(pii.ENCRYPT_ALGORITHMS))
def test_encrypt_round_trip(alg) -> None:
    token = pii._encryptor(alg, _K)("héllo wörld")
    if alg == "fernet":
        assert Fernet(base64.urlsafe_b64encode(_K)).decrypt(token.encode()) == "héllo wörld".encode()
    else:
        raw = base64.b64decode(token)
        assert AESGCM(_K).decrypt(raw[:12], raw[12:], None) == "héllo wörld".encode()


def test_gcm_nonce_modes() -> None:
    rnd, det = pii._encryptor("aes-256-gcm", _K, "random"), pii._encryptor("aes-256-gcm", _K, "deterministic")
    assert rnd("v") != rnd("v")
    assert det("v") == det("v") != det("w")
    raw = base64.b64decode(det("v"))
    assert AESGCM(_K).decrypt(raw[:12], raw[12:], None) == b"v"


@pytest.mark.parametrize("alg", list(pii.ENCRYPT_ALGORITHMS))
@pytest.mark.parametrize("n", [0, 1, 15, 16, 17, 100, 255])
def test_enc_len_matches_the_real_output(alg, n) -> None:
    assert len(pii._encryptor(alg, _K)("x" * n)) == pii._enc_len(alg, n)


def test_allowed_uses_the_algorithm_for_the_encrypted_width() -> None:
    fits_fernet = pii._enc_len("fernet", 10 * 4)
    assert fits_fernet > pii._enc_len("aes-256-gcm", 10 * 4)
    dest = f"varchar({fits_fernet})"
    assert "encrypt" in pii.allowed("nvarchar(10)", dest, False, enc_alg="fernet")
    assert "encrypt" in pii.allowed("nvarchar(10)", dest, False, enc_alg="aes-256-gcm")
    assert "encrypt" not in pii.allowed("nvarchar(10)", f"varchar({fits_fernet - 1})", False, enc_alg="fernet")


# ── key sources ─────────────────────────────────────────────────────────────

PASS = "fake-test-passphrase-123"
PASS2 = "another-fake-passphrase-456"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode()


def test_generated_key_is_created_only_when_needed() -> None:
    m = _mapping()
    st = pii.status("encrypt")
    assert st["key_source"] == "generated" and st["key_set"] is False and st["fingerprint"] is None and st["problem"] is None
    assert pii.key_problems(m) == [] and not pii._KEY.exists()
    assert pii.approve(m) is True and pii._KEY.exists()  # Password is encrypted
    assert pii.status("encrypt")["key_set"] and len(pii.status("encrypt")["fingerprint"]) == 8
    assert pii.approve(m) is False  # the key already exists
    pii._KEY.unlink()
    pii.protector("hash")
    assert pii._KEY.exists()  # building a protector creates it too


def test_entered_key() -> None:
    for weak in ("short", "a" * 11):
        with pytest.raises(ValueError, match="at least 12"):
            pii.set_settings("encrypt", {"key_source": "entered"}, weak)
    assert not pii._KEYS.exists() and pii.settings("encrypt")["key_source"] == "generated"  # nothing stored
    pii.set_settings("encrypt", {"key_source": "entered"}, PASS)
    st = pii.status("encrypt")
    assert st["key_set"] and len(st["fingerprint"]) == 8 and st["problem"] is None and pii._KEYS.exists()
    assert PASS not in json.dumps(st) and PASS not in pii._PATH.read_text()
    pii.set_settings("encrypt", {"algorithm": "aes-256-gcm"})  # no new key typed: the stored one is kept
    assert pii.status("encrypt")["fingerprint"] == st["fingerprint"]
    assert pii._resolve("encrypt") == pii._derive(PASS, "encrypt")
    pii.set_settings("encrypt", {"key_source": "env", "env": "FAKE_PII_KEY"})
    assert not pii._KEYS.exists() and PASS not in json.dumps(pii._load())  # the typed key is dropped


def test_entered_source_without_a_key_is_a_problem_and_a_key_needs_that_source() -> None:
    pii.set_settings("encrypt", {"key_source": "entered"})
    assert pii.status("encrypt")["problem"] == "No key has been entered"
    with pytest.raises(ValueError, match="only be entered"):
        pii.set_settings("hash", {"key_source": "env", "env": "FAKE_PII_KEY"}, PASS)
    assert not pii._KEYS.exists()


def test_a_base64_32_byte_key_is_used_as_it_is(monkeypatch) -> None:
    monkeypatch.setenv("FAKE_PII_KEY", _b64(b"e" * 32))
    pii.set_settings("encrypt", {"key_source": "env", "env": "FAKE_PII_KEY"})
    assert pii._resolve("encrypt") == b"e" * 32


def test_env_key(monkeypatch) -> None:
    m = _mapping()
    monkeypatch.delenv("FAKE_PII_KEY", raising=False)
    pii.set_settings("encrypt", {"key_source": "env", "env": "FAKE_PII_KEY"})
    st = pii.status("encrypt")
    assert st["env"] == "FAKE_PII_KEY" and not st["key_set"] and "FAKE_PII_KEY is not set" in st["problem"]
    assert [k["method"] for k in pii.key_problems(m)] == ["encrypt"]
    monkeypatch.setenv("FAKE_PII_KEY", PASS)
    st = pii.status("encrypt")
    assert st["key_set"] and st["problem"] is None and pii.key_problems(m) == [] and PASS not in json.dumps(st)
    pii.set_settings("encrypt", {"key_source": "env", "env": ""})  # unnamed
    assert "(not named)" in pii.status("encrypt")["problem"]


@pytest.mark.parametrize("name", ["bad name", "1ABC", "A-B", "A;B"])
def test_env_name_is_validated(name) -> None:
    with pytest.raises(ValueError, match="environment variable name"):
        pii.set_settings("encrypt", {"key_source": "env", "env": name})
    assert pii.settings("encrypt")["key_source"] == "generated"


def test_file_key(tmp_path) -> None:
    f = tmp_path / "k.txt"
    pii.set_settings("encrypt", {"key_source": "file", "file": str(f)})
    assert "Cannot read the secret file" in pii.status("encrypt")["problem"]  # missing
    f.write_text("  \n", encoding="utf-8")
    assert pii.status("encrypt")["problem"] == "The secret file is empty"
    f.write_text(PASS + "\n", encoding="utf-8")
    st = pii.status("encrypt")
    assert st["key_set"] and st["problem"] is None and st["file"] == str(f) and PASS not in json.dumps(st)
    assert pii._resolve("encrypt") == pii._derive(PASS, "encrypt")
    f.write_text("tiny", encoding="utf-8")
    assert "at least 12" in pii.status("encrypt")["problem"]


@pytest.fixture
def vault(monkeypatch):
    """A fake azure.identity / azure.keyvault.secrets; `state` sets what get_secret returns or raises."""
    state = {"value": _b64(b"v" * 32), "version": "ver1", "exc": None, "urls": []}

    class Client:
        def __init__(self, vault_url, credential):
            state["urls"].append(vault_url)

        def get_secret(self, name):
            if state["exc"]:
                raise state["exc"]
            return types.SimpleNamespace(value=state["value"], properties=types.SimpleNamespace(version=state["version"]))

    for name, attrs in (("azure", {}), ("azure.keyvault", {}), ("azure.identity", {"DefaultAzureCredential": lambda: object()}),
                        ("azure.keyvault.secrets", {"SecretClient": Client})):
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, mod)
    pii._vault_fetch.cache_clear()
    yield state
    pii._vault_fetch.cache_clear()


_VAULT = {"key_source": "azure-keyvault", "vault_url": "https://myvault.vault.azure.net/", "secret_name": "pii-key"}


def test_key_vault_secret_is_used_and_never_shown(vault) -> None:
    pii.set_settings("encrypt", _VAULT)
    assert pii._resolve("encrypt") == b"v" * 32 and vault["urls"] == ["https://myvault.vault.azure.net"]
    st = pii.status("encrypt")
    assert st["key_set"] and st["problem"] is None and st["vault_url"] == _VAULT["vault_url"] and st["secret_name"] == "pii-key"
    assert vault["value"] not in json.dumps(st) and vault["value"] not in json.dumps(pii._load())
    assert pii._vault_secret("https://myvault.vault.azure.net", "pii-key") == (vault["value"], "ver1")
    assert not pii._KEYS.exists()


@pytest.mark.parametrize("url, name", [
    ("http://myvault.vault.azure.net", "k"), ("https://myvault.example.com", "k"), ("https://evil.com/myvault.vault.azure.net", "k"),
    ("https://ab.vault.azure.net", "k"), ("", "k"),
    ("https://myvault.vault.azure.net", "bad name"), ("https://myvault.vault.azure.net", "a/b"), ("https://myvault.vault.azure.net", ""),
])
def test_key_vault_url_and_name_are_validated(vault, url, name) -> None:
    with pytest.raises(ValueError):
        pii._vault_secret(url, name)
    assert vault["urls"] == []  # no call was made
    pii.set_settings("encrypt", {"key_source": "azure-keyvault", "vault_url": url, "secret_name": name})
    assert pii.status("encrypt")["problem"] and not pii.status("encrypt")["key_set"]


def test_key_vault_errors_do_not_leak_the_exception_text(vault) -> None:
    vault["exc"] = RuntimeError("secret-detail-xyz https://myvault.vault.azure.net/secrets/pii-key tenant-123")
    pii.set_settings("encrypt", _VAULT)
    with pytest.raises(ValueError, match="RuntimeError") as e:
        pii._resolve("encrypt")
    assert "secret-detail-xyz" not in str(e.value) and "tenant-123" not in str(e.value)
    st = pii.status("encrypt")
    assert not st["key_set"] and "secret-detail-xyz" not in json.dumps(st)
    vault["exc"], vault["value"] = None, ""
    pii._vault_fetch.cache_clear()
    assert pii.status("encrypt")["problem"] == "The Key Vault secret is empty"


def test_key_vault_support_missing(monkeypatch) -> None:
    pii._vault_fetch.cache_clear()
    monkeypatch.setitem(sys.modules, "azure.identity", None)  # makes the import fail
    pii.set_settings("encrypt", _VAULT)
    assert "not installed" in pii.status("encrypt")["problem"]
    pii._vault_fetch.cache_clear()


# ── approval and the manifest ───────────────────────────────────────────────

def _approved_mapping(hash_notes: bool = False) -> PgMapping:
    m = _mapping()
    if hash_notes:
        pii.update(m, ["Customer.Notes"], True, "other", "hash")
    pii.approve(m)
    assert pii.is_approved(m)
    return m


@pytest.mark.parametrize("method, changes", [
    ("encrypt", {"algorithm": "aes-256-gcm"}), ("encrypt", {"nonce": "deterministic"}),
    ("encrypt", {"key_source": "env", "env": "FAKE_PII_KEY"}), ("hash", {"per_column": True}), ("hash", {"algorithm": "sha256"}),
    ("hash", {"key_source": "env", "env": "FAKE_PII_KEY"}),
])
def test_changing_a_setting_undoes_the_approval(monkeypatch, method, changes) -> None:
    monkeypatch.setenv("FAKE_PII_KEY", _b64(b"e" * 32))
    m = _approved_mapping(hash_notes=True)
    pii.set_settings(method, changes)
    assert not pii.is_approved(m)
    with pytest.raises(RuntimeError):
        pii.protectors(m)


def test_a_setting_of_a_method_not_in_use_does_not_undo_the_approval() -> None:
    m = _approved_mapping()  # nothing is hashed
    pii.set_settings("hash", {"per_column": True, "algorithm": "sha512"})
    assert pii.is_approved(m)


def test_changing_the_key_undoes_the_approval() -> None:
    m = _mapping()
    pii.set_settings("encrypt", {"key_source": "entered"}, PASS)
    pii.approve(m)
    assert pii.is_approved(m)
    pii.set_settings("encrypt", {"algorithm": "fernet"})  # same key and settings: still approved
    assert pii.is_approved(m)
    pii.set_settings("encrypt", {}, PASS2)
    assert not pii.is_approved(m)


def test_an_env_key_that_disappears_undoes_the_approval(monkeypatch) -> None:
    monkeypatch.setenv("FAKE_PII_KEY", PASS)
    pii.set_settings("encrypt", {"key_source": "env", "env": "FAKE_PII_KEY"})
    m = _approved_mapping()
    monkeypatch.delenv("FAKE_PII_KEY")
    assert not pii.is_approved(m)
    monkeypatch.setenv("FAKE_PII_KEY", PASS)
    assert pii.is_approved(m)  # the same key is back
    monkeypatch.setenv("FAKE_PII_KEY", PASS2)
    assert not pii.is_approved(m)


async def _save_approved_mapping() -> PgMapping:
    cfg, m = PgConfig(host="h", database="d"), _mapping()
    mapping_store.save_mapping(m)
    mapping_store.mark("approved", f"{cfg.key}|{m.fingerprint()}")
    return m


async def test_approve_route_is_blocked_by_an_unreadable_key(monkeypatch) -> None:
    await _save_approved_mapping()
    monkeypatch.delenv("FAKE_PII_KEY", raising=False)
    pii.set_settings("encrypt", {"key_source": "env", "env": "FAKE_PII_KEY"})
    resp = await approve_pii(PiiApprove(accept_unprotected=True))
    body = json.loads(resp.body)
    assert resp.status_code == 409 and body["key_problems"][0]["method"] == "encrypt" and "FAKE_PII_KEY" in body["error"]
    assert pii.manifest() is None
    monkeypatch.setenv("FAKE_PII_KEY", PASS)
    assert (await approve_pii(PiiApprove(accept_unprotected=True))).status_code == 200


async def test_manifest_has_references_and_no_key_material(monkeypatch) -> None:
    m = await _save_approved_mapping()
    pii.update(m, ["Customer.Notes"], True, "other", "hash")  # hash uses the generated key file
    pii.update(m, ["Customer.Email"], None, None, None, {"keep_last": 2})
    put = await change_pii_settings(PiiSettings(method="encrypt", key_source="entered", key=PASS))
    assert put.status_code == 200 and json.loads(put.body)["data"]["settings"]["encrypt"]["key_set"]
    assert PASS not in repr(PiiSettings(method="encrypt", key=PASS))
    resp = await approve_pii(PiiApprove(accept_unprotected=True))
    assert resp.status_code == 200 and json.loads(resp.body)["data"]["key_created"] is True

    doc = pii.manifest()
    assert doc["keys"]["encrypt"]["key_source"] == "entered" and len(doc["keys"]["encrypt"]["fingerprint"]) == 8
    assert doc["keys"]["hash"]["key_source"] == "generated" and doc["keys"]["hash"]["fingerprint"] == pii.status("hash")["fingerprint"]
    cols = {c["source"]: c for c in doc["columns"]}
    assert set(cols) == {"Customer.Email", "Customer.Password", "Customer.Notes", "Customer.DateOfBirth"}
    assert cols["Customer.Password"]["method"] == "encrypt" and cols["Customer.Notes"]["method"] == "hash"
    assert cols["Customer.Email"]["mask"]["keep_last"] == 2 and cols["Customer.Password"]["destination"] == "customer.password"
    assert json.loads((await get_pii_manifest()).body)["data"] == doc

    put2 = await change_pii_settings(PiiSettings(method="encrypt", key_source="entered", key=PASS2))  # changes the key
    assert json.loads(put2.body)["data"]["approved"] is False
    put3 = await change_pii_settings(PiiSettings(method="encrypt", key_source="entered", key=PASS))
    assert json.loads(put3.body)["data"]["approved"] is True  # back to the approved key
    bodies = [pii._MANIFEST.read_text(), pii._PATH.read_text(), put.body.decode(), put2.body.decode(), put3.body.decode(),
              (await get_pii()).body.decode()]
    gen = pii._KEY.read_text().strip()
    secrets = [PASS, PASS2, gen, _b64(pii._resolve("hash")), _b64(pii._resolve("encrypt")),
               base64.b64encode(pii._resolve("encrypt")).decode(), pii._resolve("encrypt").hex(), pii._resolve("hash").hex()]
    for text in bodies:
        for s in secrets:
            assert s not in text


async def test_manifest_references_env_and_vault(monkeypatch, vault) -> None:
    m = _mapping()
    monkeypatch.setenv("FAKE_PII_KEY", PASS)
    pii.set_settings("encrypt", {"key_source": "env", "env": "FAKE_PII_KEY"})
    pii.approve(m)
    assert pii.manifest()["keys"]["encrypt"]["env"] == "FAKE_PII_KEY" and PASS not in pii._MANIFEST.read_text()
    pii.set_settings("encrypt", _VAULT)
    pii.approve(m)
    k = pii.manifest()["keys"]["encrypt"]
    assert (k["vault_url"], k["secret_name"], k["key_source"]) == (_VAULT["vault_url"].strip(), "pii-key", "azure-keyvault")
    assert "env" not in k and vault["value"] not in pii._MANIFEST.read_text() and k["fingerprint"]


# ── API ─────────────────────────────────────────────────────────────────────

async def test_get_pii_shows_settings_options_and_key_problems() -> None:
    await _save_approved_mapping()
    data = json.loads((await get_pii()).body)["data"]
    assert set(data["settings"]) == {"hash", "encrypt", "source"} and data["key_problems"] == []
    assert data["settings"]["encrypt"]["algorithm"] == "fernet" and data["settings"]["hash"]["algorithm"] == "hmac-sha256"
    assert set(data["settings"]["hash"]) >= {"key_source", "key_set", "fingerprint", "problem", "per_column"}
    o = data["options"]
    assert set(o["hash_algorithms"]) == set(pii.HASH_ALGORITHMS) and set(o["encrypt_algorithms"]) == {"fernet", "aes-256-gcm"}
    assert set(o["key_sources"]) == set(pii.KEY_SOURCES) and set(o["nonce_modes"]) == {"random", "deterministic"}
    assert set(o["mask_presets"]) == set(pii.MASK_PRESETS) and o["mask_limits"]["credential"] == 0
    assert all("mask" in r for r in data["rows"])
    pii.set_settings("encrypt", {"key_source": "env", "env": "FAKE_PII_KEY"})
    data = json.loads((await get_pii()).body)["data"]
    assert [k["method"] for k in data["key_problems"]] == ["encrypt"] and data["settings"]["encrypt"]["problem"]


@pytest.mark.parametrize("kw", [
    {"method": "mask"}, {"method": "encrypt", "algorithm": "rot13"}, {"method": "hash", "key_source": "carrier-pigeon"},
    {"method": "encrypt", "nonce": "fixed"}, {"method": "encrypt", "key_source": "env", "env": "bad name"},
    {"method": "encrypt", "key_source": "entered", "key": "weakkey-xyz"},  # 11 characters
    {"method": "encrypt", "key_source": "env", "env": "FAKE_PII_KEY", "key": "typed-but-unused-key"},
])
async def test_put_settings_422_without_echoing_the_key(kw) -> None:
    await _save_approved_mapping()
    resp = await change_pii_settings(PiiSettings(**kw))
    assert resp.status_code == 422 and "error" in json.loads(resp.body)
    if kw.get("key"):
        assert kw["key"] not in resp.body.decode()
    assert not pii._KEYS.exists() and pii.settings("encrypt")["key_source"] == "generated"


async def test_put_settings_stores_and_returns_status_only() -> None:
    await _save_approved_mapping()
    resp = await change_pii_settings(PiiSettings(method="hash", algorithm="hmac-sha512", per_column=True, key_source="entered", key=PASS))
    data = json.loads(resp.body)["data"]
    assert resp.status_code == 200 and data["settings"]["hash"]["algorithm"] == "hmac-sha512" and data["settings"]["hash"]["per_column"]
    assert data["settings"]["hash"]["key_set"] and "key" not in data["settings"]["hash"] and PASS not in resp.body.decode()
    assert data["settings"]["encrypt"]["key_source"] == "generated" and data["approved"] is False


async def test_patch_pii_with_a_mask() -> None:
    await _save_approved_mapping()
    resp = await change_pii(PiiChange(keys=["Customer.Email"], mask={"keep_last": 2, "char": "#"}))
    row = json.loads(resp.body)["data"]["rows"][0]
    assert resp.status_code == 200 and row["mask"]["keep_last"] == 2 and row["mask"]["char"] == "#" and row["mask"]["keep_domain"]
    for mask in ({"keep_last": 99}, {"char": "ab"}, {"bogus": 1}):
        resp = await change_pii(PiiChange(keys=["Customer.Email"], mask=mask))
        assert resp.status_code == 422 and "error" in json.loads(resp.body)
    resp = await change_pii(PiiChange(keys=["Customer.Password"], method="mask", mask={"keep_last": 1}))  # credential: show nothing
    assert resp.status_code == 422 and "at most 0" in json.loads(resp.body)["error"]
    resp = await change_pii(PiiChange(keys=["Customer.Notes"], mask={"keep_last": 1}))  # not masked
    assert resp.status_code == 422


async def test_the_copy_applies_the_configured_algorithms() -> None:
    m = _mapping()
    pii.update(m, ["Customer.Notes"], True, "other", "hash")
    pii.update(m, ["Customer.Email"], None, None, None, {"keep_first": 2, "char": "#"})
    pii.set_settings("encrypt", {"algorithm": "aes-256-gcm", "nonce": "deterministic"})
    pii.set_settings("hash", {"algorithm": "hmac-sha512"})
    pii.approve(m)
    p = pii.protectors(m)
    raw = base64.b64decode(p["Customer.Password"]("value"))
    assert AESGCM(pii._resolve("encrypt")).decrypt(raw[:12], raw[12:], None) == b"value"
    assert p["Customer.Password"]("value") == p["Customer.Password"]("value")  # deterministic
    assert len(p["Customer.Notes"]("value")) == 128
    assert p["Customer.Email"]("jane@corp.com") == "ja##@corp.com"
    assert p["Customer.DateOfBirth"](date(1990, 5, 17)) == date(1990, 1, 1)
