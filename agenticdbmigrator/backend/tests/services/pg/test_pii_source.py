"""PII flow: values already encrypted in the source are decrypted with a separate source key, then protected for the destination."""

import base64
import json
import os

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.api.routes.pg_migration import PiiApprove, PiiChange, PiiSettings, approve_pii, change_pii, change_pii_settings, get_pii
from app.services.pg import copy_rows, mapping_store, pii
from app.services.pg.config import PgConfig, set_pg_config
from app.services.pg.mapping import ColumnMapping, PgMapping, TableMapping

COL = "Customer.Payload"


def _key() -> str:  # a fresh test key every run, never a real one
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


@pytest.fixture(autouse=True)
def _workdir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cfg = PgConfig(host="h", database="d")
    set_pg_config(cfg)
    mapping_store.mark("compared", cfg.key)
    mapping_store.mark("proposed", cfg.key)


@pytest.fixture
def keys(monkeypatch):
    """A source key and a different destination key, both read from environment variables."""
    k = {"src": _key(), "dst": _key()}
    monkeypatch.setenv("TEST_SRC_KEY", k["src"])
    monkeypatch.setenv("TEST_DST_KEY", k["dst"])
    pii.set_settings("source", {"key_source": "env", "env": "TEST_SRC_KEY"})
    pii.set_settings("encrypt", {"key_source": "env", "env": "TEST_DST_KEY"})
    return k


def _mapping(cols: dict[str, tuple[str, str | None]]) -> PgMapping:
    """cols: source column -> (source type, destination type); None = the copy creates the table."""
    src = {"Customer": {c: {"type": s, "nullable": True} for c, (s, _) in cols.items()}}
    dest = {"customer": {c.lower(): {"type": d, "nullable": True} for c, (_, d) in cols.items() if d}}
    t = TableMapping(source="Customer", dest="customer", status="approved",
                     columns=[ColumnMapping(source=c, dest=c.lower(), type_level="exact") for c in cols])
    return PgMapping(destination_schema_exists=bool(dest), tables=[t], source_columns=src, dest_columns=dest or {})


def _bin() -> PgMapping:
    return _mapping({"Payload": ("varbinary(max)", None), "Note": ("nvarchar(50)", "text")})


def _token(alg: str, key: str, plain: str, as_bytes: bool):
    raw = base64.urlsafe_b64decode(key)
    tok = pii._encryptor(alg, raw)(plain)  # this tool's own encrypt: the layout the source holds
    if alg == "aes-256-gcm":
        return base64.b64decode(tok) if as_bytes else tok
    return tok.encode() if as_bytes else tok


# ── decrypt formats ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("alg", ["fernet", "aes-256-gcm"])
@pytest.mark.parametrize("as_bytes", [False, True])
def test_round_trip_str_and_bytes(keys, alg, as_bytes) -> None:
    pii.set_settings("source", {"algorithm": alg})
    p = pii.protector("hash", None, COL, True)
    value = "Jürgen 4111-1111"
    assert p(_token(alg, keys["src"], value, as_bytes)) == pii.protector("hash", None, COL)(value)


def test_wrong_key_and_garbage_name_only_the_column(keys) -> None:
    for alg in ("fernet", "aes-256-gcm"):
        pii.set_settings("source", {"algorithm": alg})
        p = pii.protector("hash", None, COL, True)
        for bad in (_token(alg, _key(), "top-secret-plain", False), _token(alg, _key(), "top-secret-plain", True), "plain text", b"\x00\x01", ""):
            with pytest.raises(ValueError) as e:
                p(bad)
            msg = str(e.value)
            assert msg == f"source decrypt failed for column {COL}"
            assert keys["src"] not in msg and "top-secret-plain" not in msg


def test_a_passphrase_or_short_key_is_a_generic_key_problem(monkeypatch) -> None:
    phrase = "a-long-enough-passphrase-but-not-a-key"
    for raw in (phrase, "short"):
        monkeypatch.setenv("TEST_SRC_KEY", raw)
        pii.set_settings("source", {"key_source": "env", "env": "TEST_SRC_KEY"})
        st = pii.status("source")
        assert not st["key_set"] and "base64" in st["problem"] and raw not in st["problem"]
    with pytest.raises(ValueError) as e:
        pii.set_settings("source", {"key_source": "entered"}, phrase)
    assert phrase not in str(e.value) and not pii._KEYS.exists()


def test_the_standard_base64_form_of_the_key_works(monkeypatch) -> None:
    raw = os.urandom(32)
    monkeypatch.setenv("TEST_SRC_KEY", base64.b64encode(raw).decode())
    pii.set_settings("source", {"key_source": "env", "env": "TEST_SRC_KEY"})
    assert pii._resolve("source") == raw


def test_generated_is_not_a_source_key_source() -> None:
    with pytest.raises(ValueError):
        pii.set_settings("source", {"key_source": "generated"})
    assert "generated" not in pii.SOURCE_KEY_SOURCES and pii.settings("source")["key_source"] == "env"


async def test_put_settings_rejects_generated_for_source() -> None:
    await _approved(_bin())
    resp = await change_pii_settings(PiiSettings(method="source", key_source="generated"))
    assert resp.status_code == 422
    resp = await change_pii_settings(PiiSettings(method="source", key_source="entered", key=_key()))
    assert resp.status_code == 200 and json.loads(resp.body)["data"]["settings"]["source"]["key_set"]
    assert pii._KEYS.exists() and "source" in json.loads(pii._KEYS.read_text())


# ── the plan row, allowed methods and the gate ──────────────────────────────

def test_source_key_is_irrelevant_until_a_column_uses_it() -> None:
    m = _bin()
    assert pii.key_problems(m) == []  # default env source key, no reference: not needed
    pii.update(m, [COL], None, None, "hash", None, True)
    assert [p["method"] for p in pii.key_problems(m)] == ["source"]
    pii.update(m, [COL], None, None, "redact")
    assert pii.key_problems(m) == []  # redact never decrypts


def test_allowed_for_source_encrypted_and_for_binary_sources() -> None:
    assert set(pii.allowed("varbinary(max)", "text", True, False, 64, "fernet", True)) == {"mask", "hash", "encrypt", "redact"}
    assert set(pii.allowed("varbinary(max)", "bytea", True, True, 64, "fernet", True)) == {"mask", "hash", "encrypt", "redact"}  # created as text
    assert "none" not in pii.allowed("nvarchar(50)", "text", True, False, 64, "fernet", True)
    assert "generalize" not in pii.allowed("date", "date", True, False, 64, "fernet", True)
    assert "hash" not in pii.allowed("nvarchar(50)", "varchar(40)", True, False, 64, "fernet", True)  # 64 hex characters, 40 room
    assert "mask" not in pii.allowed("varbinary(50)", "bytea", True, False, 64, "fernet", True)  # a non-text destination
    assert set(pii.allowed("varbinary(50)", "text", True)) == {"none", "hash", "redact"}  # raw bytes: no encrypt or mask
    assert set(pii.allowed("image", "text", False)) == {"none", "hash"}
    assert "encrypt" in pii.allowed("nvarchar(50)", "text", True)  # text sources unchanged


def test_update_flag_and_method_in_one_call_and_unflagging() -> None:
    m = _bin()
    for method in ("encrypt", "mask"):  # not allowed on raw bytes
        with pytest.raises(ValueError):
            pii.update(m, [COL], None, None, method)
    pii.update(m, [COL], None, None, "mask", None, True)
    r = {r["key"]: r for r in pii.rows(m)}[COL]
    assert r["source_encrypted"] and r["pii"] and r["method"] == "mask"
    pii.update(m, [COL], None, None, None, None, False)
    r = {r["key"]: r for r in pii.rows(m)}[COL]
    assert not r["source_encrypted"] and r["method"] == "none"


async def _approved(m: PgMapping) -> PgMapping:
    cfg = PgConfig(host="h", database="d")
    mapping_store.save_mapping(m)
    mapping_store.mark("approved", f"{cfg.key}|{m.fingerprint()}")
    return m


async def test_source_encrypted_with_none_blocks_approval_even_when_unprotected_is_accepted(keys) -> None:
    m = await _approved(_bin())
    resp = await change_pii(PiiChange(keys=[COL], source_encrypted=True))
    row = json.loads(resp.body)["data"]["rows"][0]
    assert resp.status_code == 200 and row["source_encrypted"] and row["method"] == "none" and "none" not in row["allowed"]
    assert pii.summary(pii.rows(m))["unprotected"] == 1
    resp = await approve_pii(PiiApprove(accept_unprotected=True))
    assert resp.status_code == 409 and pii.manifest() is None
    assert (await change_pii(PiiChange(keys=[COL], method="hash"))).status_code == 200
    assert (await approve_pii(PiiApprove())).status_code == 200


async def test_approve_is_blocked_by_a_missing_source_key_and_creates_no_key_file(monkeypatch, keys) -> None:
    m = await _approved(_bin())
    await change_pii(PiiChange(keys=[COL], method="encrypt", source_encrypted=True))
    monkeypatch.delenv("TEST_SRC_KEY")
    resp = await approve_pii(PiiApprove())
    body = json.loads(resp.body)
    assert resp.status_code == 409 and body["key_problems"][0]["method"] == "source" and "TEST_SRC_KEY" in body["error"]
    monkeypatch.setenv("TEST_SRC_KEY", keys["src"])
    assert (await approve_pii(PiiApprove())).status_code == 200
    assert pii.is_approved(m) and not pii._KEY.exists()  # no generated key for source (destination encrypt key is env too)


def test_signature_follows_the_flag_and_the_source_key(monkeypatch, keys) -> None:
    m = _bin()
    pii.update(m, [COL], None, None, "hash", None, True)
    pii.approve(m)
    assert pii.is_approved(m)
    monkeypatch.setenv("TEST_SRC_KEY", _key())
    assert not pii.is_approved(m)  # another source key
    monkeypatch.setenv("TEST_SRC_KEY", keys["src"])
    assert pii.is_approved(m)
    pii.set_settings("source", {"algorithm": "aes-256-gcm"})
    assert not pii.is_approved(m)  # another source algorithm
    pii.set_settings("source", {"algorithm": "fernet"})
    pii.update(m, [COL], None, None, None, None, False)  # the flag
    assert not pii.is_approved(m)


def test_a_signature_without_the_flag_is_what_it_was(keys) -> None:
    m = _bin()
    pii.update(m, ["Customer.Note"], True, "other", "hash")
    pii.approve(m)
    assert pii.is_approved(m)  # source key settings and the flag are absent from it while no column is source-encrypted


# ── composition: decrypt with the source key, protect with the destination's ──

def test_decrypt_then_each_method(keys) -> None:
    plain = "4111 1111 1111 1111"
    tok = _token("fernet", keys["src"], plain, True)
    assert pii.protector("hash", None, COL, True)(tok) == pii.protector("hash", None, COL)(plain)
    assert pii.protector("mask", {**pii.default_mask(None), "keep_last": 4}, COL, True)(tok) == "***************1111"
    out = pii.protector("encrypt", None, COL, True)(tok)
    assert Fernet(base64.urlsafe_b64encode(base64.urlsafe_b64decode(keys["dst"]))).decrypt(out.encode()).decode() == plain
    with pytest.raises(Exception):  # the source key does not open the destination's ciphertext
        Fernet(keys["src"].encode()).decrypt(out.encode())
    pii.set_settings("encrypt", {"algorithm": "aes-256-gcm"})
    raw = base64.b64decode(pii.protector("encrypt", None, COL, True)(tok))
    assert AESGCM(base64.urlsafe_b64decode(keys["dst"])).decrypt(raw[:12], raw[12:], None).decode() == plain


def test_redact_needs_no_source_key_and_the_same_key_for_both_is_allowed(monkeypatch, keys) -> None:
    monkeypatch.delenv("TEST_SRC_KEY")
    assert pii.protector("redact", None, COL, True)(b"anything") is None
    monkeypatch.setenv("TEST_SRC_KEY", keys["dst"])  # not required to differ
    tok = _token("fernet", keys["dst"], "x", False)
    assert Fernet(base64.urlsafe_b64encode(base64.urlsafe_b64decode(keys["dst"]))).decrypt(
        pii.protector("encrypt", None, COL, True)(tok).encode()) == b"x"


def test_a_source_encrypted_column_cannot_be_kept_or_generalized(keys) -> None:
    for method in ("none", "generalize"):
        with pytest.raises(ValueError):
            pii.protector(method, None, COL, True)


def test_generated_tables_get_text_columns_for_them() -> None:
    m = _mapping({"Payload": ("varbinary(max)", None), "Other": ("varbinary(max)", None), "Plain": ("varbinary(max)", None)})
    pii.update(m, ["Customer.Payload"], None, None, "mask", None, True)
    pii.update(m, ["Customer.Other"], None, None, "hash", None, True)
    pii.update(m, ["Customer.Plain"], None, None, "redact")
    assert pii.text_columns(m) == {"Customer.Payload", "Customer.Other"}


# ── binary values that are not source-encrypted ─────────────────────────────

def test_binary_values_are_hashed_raw_and_never_stringified() -> None:
    h = pii.protector("hash", None, COL)
    assert h(b"\x00\xffabc") == h(bytearray(b"\x00\xffabc")) != h(str(b"\x00\xffabc")) and len(h(b"x")) == 64
    for method in ("encrypt", "mask"):
        with pytest.raises(ValueError, match=f"binary value in {COL}: mark it as source-encrypted"):
            pii.protector(method, pii.default_mask(None), COL)(b"abc")
    assert pii.protector("mask", pii.default_mask(None), COL)("abcdef") == "**cdef" and pii.protector("encrypt")("abc")


# ── nothing secret leaves ───────────────────────────────────────────────────

async def test_the_source_key_is_in_no_payload_error_or_file(keys) -> None:
    await _approved(_bin())
    await change_pii_settings(PiiSettings(method="source", key_source="entered", key=keys["src"]))
    await change_pii(PiiChange(keys=[COL], method="hash", source_encrypted=True))
    await change_pii_settings(PiiSettings(method="encrypt", key_source="env", env="TEST_DST_KEY"))
    assert (await approve_pii(PiiApprove())).status_code == 200
    got = await get_pii()
    data = json.loads(got.body)["data"]
    assert data["settings"]["source"]["key_set"] and data["settings"]["source"]["fingerprint"]
    assert set(data["options"]["source"]["key_sources"]) == {"azure-keyvault", "env", "file", "entered"}
    assert set(data["options"]["source"]["algorithms"]) == {"fernet", "aes-256-gcm"} and "env" in data["options"]["source"]["fields"]
    assert any(r["source_encrypted"] for r in data["rows"])
    doc = pii.manifest()
    assert doc["keys"]["source"]["key_source"] == "entered" and doc["keys"]["source"]["key_set"] and "problem" in doc["keys"]["source"]
    assert {c["source"]: c["source_encrypted"] for c in doc["columns"]}[COL] is True
    raw = base64.urlsafe_b64decode(keys["src"])
    texts = [got.body.decode(), pii._MANIFEST.read_text(), pii._PATH.read_text(), json.dumps(doc), json.dumps(pii.status("source"))]
    for t in texts:
        for s in (keys["src"], raw.hex(), base64.b64encode(raw).decode()):
            assert s not in t
    with pytest.raises(ValueError) as e:
        pii.protector("hash", None, COL, True)("not ciphertext")
    assert keys["src"] not in str(e.value)


# ── the copy: a source-encrypted varbinary column arrives protected ─────────

class _Result:
    def __init__(self, rows):
        self.rows = list(rows)

    def fetchmany(self, n):
        out, self.rows = self.rows[:n], self.rows[n:]
        return out


class _Src:
    def __init__(self, rows):
        self.rows = rows

    def execution_options(self, **_):
        return self

    def execute(self, _stmt):
        return _Result(self.rows)


class _Copy:
    def __init__(self, written):
        self.written = written

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def write_row(self, row):
        self.written.append(row)


class _Cur(_Copy):
    def execute(self, query, _params=None):
        self.query = query
        return self

    def fetchone(self):
        q = self.query if isinstance(self.query, str) else ""
        if "attidentity" in q:
            return (False,)
        if "pg_get_serial_sequence" in q:
            return (None,)
        return (len(self.written),)  # SELECT count(*)

    def copy(self, _stmt):
        return _Copy(self.written)


class _Pg:
    connection = None  # psycopg.sql renders identifiers against a connection; none is needed here

    def __init__(self):
        self.written = []

    def cursor(self):
        return _Cur(self.written)


def _copy(m: PgMapping, rows: list[tuple], protect: dict) -> list[list]:
    pg = _Pg()
    keys = {"fk": {}, "dest_pk": {}, "src_pk": {}}
    copy_rows._copy_table(_Src(rows), pg, m.tables[0], m, "public", 100, True, keys, protect)
    return pg.written


def test_the_copy_writes_protected_values_and_keeps_null(keys) -> None:
    m = _mapping({"Id": ("int", None), "Payload": ("varbinary(max)", None), "Pin": ("nvarchar(300)", "varchar(64)"),
                  "Note": ("nvarchar(50)", "text")})
    pii.update(m, ["Customer.Payload"], None, None, "hash", None, True)
    pii.update(m, ["Customer.Pin"], None, None, "hash", None, True)  # long ciphertext, short destination column
    pii.update(m, ["Customer.Note"], True, "other", "mask")
    pii.approve(m)
    p = pii.protectors(m)
    pin = _token("fernet", keys["src"], "1234", False)
    assert len(pin) > 64
    out = _copy(m, [(1, _token("fernet", keys["src"], "s3cret", True), pin, "abcdefgh"), (2, None, None, None)], p)
    h = pii.protector("hash", None, "Customer.Payload")
    assert out[0][1] == h("s3cret") and out[0][3] == "****efgh" and out[0][2] == pii.protector("hash", None, "Customer.Pin")("1234")
    assert out[1][1:] == [None, None, None]
    assert all(b"s3cret" not in repr(v).encode() for v in out[0])


def test_a_wrong_source_key_fails_the_table_naming_only_the_column(keys) -> None:
    m = _bin()
    pii.update(m, [COL], None, None, "hash", None, True)
    pii.approve(m)
    bad = _token("fernet", _key(), "top-secret-plain", True)
    with pytest.raises(ValueError) as e:
        _copy(m, [(bad, "x")], pii.protectors(m))
    assert str(e.value) == f"source decrypt failed for column {COL}"
    assert copy_rows._why(e.value) == str(e.value)  # what the per-table result shows


# ── decrypt edge cases found in review ──────────────────────────────────────

def test_gcm_base64_text_stored_in_a_varbinary_column_and_padded_text(keys) -> None:
    pii.set_settings("source", {"algorithm": "aes-256-gcm"})
    p = pii.protector("hash", None, COL, True)
    expected = pii.protector("hash", None, COL)("secret")
    b64 = _token("aes-256-gcm", keys["src"], "secret", False)
    assert p(b64.encode()) == expected  # base64 text read back as bytes
    assert p(b64 + "   ") == expected and p(b64 + "\n") == expected  # CHAR(n) padding, trailing newline


@pytest.mark.parametrize("bad", [10**9, 3.5, True])
def test_a_non_text_value_in_a_flagged_column_fails_without_allocating(keys, bad) -> None:
    with pytest.raises(ValueError, match="source decrypt failed for column"):
        pii.protector("hash", None, COL, True)(bad)


def test_a_binary_key_file_gives_a_generic_problem_without_bytes_or_path(tmp_path) -> None:
    f = tmp_path / "raw.key"
    f.write_bytes(bytes(range(128, 160)))  # a raw 32-byte key that is not valid UTF-8
    pii.set_settings("source", {"key_source": "file", "file": str(f)})
    problem = pii.status("source")["problem"]
    assert "Cannot read the secret file" in problem and "0x" not in problem and str(f) not in problem
