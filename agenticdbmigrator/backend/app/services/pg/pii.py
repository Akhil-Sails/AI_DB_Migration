"""PII review for the PostgreSQL load: find likely PII columns by name, let a person correct them and choose a
protection per column, and apply the choice while the rows are copied.

Only column names and types are read here (no row data, no LLM). The load is blocked until the person approves
(see is_approved); any change to the mapping or to a classification undoes the approval.

shortcut: detection is by column name only, so PII hiding in a generic column ("notes", "value") is missed;
upgrade to sampling values locally (never sent to an LLM) when that matters.
"""

import base64
import functools
import hashlib
import hmac
import json
import os
import re
import time
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.services.pg.mapping import PgMapping
from app.services.pg.type_map import _family, _length, map_type

_PATH = Path(".agenticdbmigrator") / "pg_pii.json"
_KEY = Path(".agenticdbmigrator") / "pii.key"  # git-ignored; whoever holds it can reverse "encrypt" and recompute "hash"
_MANIFEST = Path(".agenticdbmigrator") / "pii_manifest.json"  # what was protected and which key reference to use to read it back
_KEYS = Path(".agenticdbmigrator") / "pii.keys.json"  # git-ignored; keys the person typed in (write-only, never returned)

METHODS = {
    "none": "Keep as is",
    "mask": "Mask (hide characters by your own rule)",
    "hash": "Hash (one-way; same value gives the same hash, so joins still work)",
    "encrypt": "Encrypt (reversible with the key)",
    "generalize": "Generalize date to January 1 of the same year",
    "redact": "Redact (store NULL)",
}

# Settings of the two keyed methods. The key itself is never part of a response or of pg_pii.json.
HASH_ALGORITHMS = {"hmac-sha256": "HMAC-SHA-256 (keyed, recommended)", "hmac-sha512": "HMAC-SHA-512 (keyed)",
                   "sha256": "SHA-256 with salt", "sha512": "SHA-512 with salt"}
ENCRYPT_ALGORITHMS = {"fernet": "Fernet (AES-128-CBC + HMAC-SHA-256)", "aes-256-gcm": "AES-256-GCM"}
KEY_SOURCES = {"azure-keyvault": "Azure Key Vault secret (recommended)", "env": "Environment variable (set by your secret manager)",
               "file": "Secret file (e.g. a mounted Docker / Kubernetes secret)", "entered": "Enter a key or passphrase (kept in a local file)",
               "generated": "Generate a key and keep it in a local key file"}
NONCE_MODES = {"random": "Random per value (recommended; same value gives a different result each time)",
               "deterministic": "Derived from the value (same value gives the same result, so equality and joins survive)"}
_HASH_LEN = {"hmac-sha256": 64, "sha256": 64, "hmac-sha512": 128, "sha512": 128}  # hex characters
_DEFAULTS = {"hash": {"algorithm": "hmac-sha256", "key_source": "generated", "per_column": False},
             "encrypt": {"algorithm": "fernet", "key_source": "generated", "nonce": "random"}}
_ALGORITHMS = {"hash": HASH_ALGORITHMS, "encrypt": ENCRYPT_ALGORITHMS}
_REF_FIELDS = ("env", "file", "vault_url", "secret_name")  # where a key lives: kept as a reference, never the key itself

MASK_PRESETS = {
    "last4": {"label": "Keep the last 4", "mask": {"keep_first": 0, "keep_last": 4, "char": "*", "keep_separators": False, "keep_domain": False}},
    "first_last2": {"label": "Keep the first 2 and last 2", "mask": {"keep_first": 2, "keep_last": 2, "char": "*", "keep_separators": False, "keep_domain": False}},
    "email": {"label": "Email: first letter and domain", "mask": {"keep_first": 1, "keep_last": 0, "char": "*", "keep_separators": False, "keep_domain": True}},
    "formatted": {"label": "Keep separators and the last 4 (123-45-6789 → ***-**-6789)", "mask": {"keep_first": 0, "keep_last": 4, "char": "*", "keep_separators": True, "keep_domain": False}},
    "full": {"label": "Hide everything", "mask": {"keep_first": 0, "keep_last": 0, "char": "*", "keep_separators": False, "keep_domain": False}},
}
# The more sensitive the category, the fewer characters a mask may leave visible (PCI allows at most the first 6 + last 4 of a card).
MASK_LIMITS = {"credential": 0, "national_id": 4, "payment": 10, "sensitive": 4, "birth_date": 4}

# category -> (whole words that signal it, phrases looked for in the name with separators removed, suggested method)
_RULES: list[tuple[str, set[str], tuple[str, ...], str]] = [
    ("credential", {"password", "passwd", "pwd", "passcode", "secret"},
     ("password", "apikey", "accesstoken", "authtoken", "refreshtoken", "securityanswer"), "encrypt"),
    ("payment", {"cvv", "cvc", "iban"},
     ("cardnumber", "cardno", "cardnum", "creditcard", "debitcard", "ccnumber", "bankaccount", "accountnumber",
      "accountno", "routingnumber"), "mask"),
    ("national_id", {"ssn", "sin", "passport", "aadhaar", "aadhar"},
     ("socialsecurity", "nationalid", "taxid", "taxnumber", "driverlicense", "driverslicense", "nationalinsurance"), "encrypt"),
    ("birth_date", {"dob"}, ("dateofbirth", "birthdate", "birthday", "birthdt"), "generalize"),
    ("email", {"email"}, ("emailaddress",), "mask"),
    ("phone", {"phone", "mobile", "fax", "telephone"}, ("phonenumber", "cellnumber"), "mask"),
    ("name", {"surname", "firstname", "lastname", "fullname", "fname", "lname"},
     ("firstname", "lastname", "fullname", "middlename", "givenname", "familyname", "maidenname"), "none"),
    ("address", {"address", "street", "zip", "postcode", "postal"}, ("postalcode", "zipcode"), "none"),
    ("network", set(), ("ipaddress", "ipaddr", "macaddress"), "none"),
    ("sensitive", {"salary", "income", "diagnosis", "ethnicity", "religion", "gender"}, ("medicalrecord",), "none"),
]
CATEGORIES = [r[0] for r in _RULES] + ["other"]


def _words(name: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", name)]


def detect(column: str) -> tuple[str | None, str]:
    """(category, suggested method) when the column name looks like PII, else (None, "none")."""
    words = _words(column)
    joined = "".join(words)
    for cat, singles, phrases, method in _RULES:
        if any(w in singles for w in words) or any(p in joined for p in phrases):
            return cat, method
    return None, "none"


# Fernet token length for a plaintext of n bytes: 57 + 16 * ceil((n + 1) / 16) bytes, base64 encoded.
def _token_len(n: int) -> int:
    raw = 57 + 16 * -(-(n + 1) // 16)
    return 4 * -(-raw // 3)


def _enc_len(algorithm: str, n: int) -> int:
    """Characters of the encrypted text for n bytes of plaintext."""
    return 4 * -(-(12 + n + 16) // 3) if algorithm == "aes-256-gcm" else _token_len(n)  # GCM: nonce + data + tag, base64


def allowed(src_type: str, dest_type: str, nullable: bool, generated: bool = False,
            hash_len: int = 64, enc_alg: str = "fernet") -> list[str]:
    """Methods that fit the destination column; a method whose output would not fit is not offered.

    A column of a table the copy creates (`generated`) is created as text when it is hashed or encrypted, so those fit.
    """
    fam, room = _family(dest_type or ""), _length(dest_type or "")  # room None = unbounded text
    out = ["none"]
    if fam == "str":
        out.append("mask")
        if generated or room is None or room >= hash_len:
            out.append("hash")
        src_len = _length(src_type or "")
        if generated or room is None or (src_len is not None and room >= _enc_len(enc_alg, src_len * 4)):  # 4 = UTF-8 worst case per char
            out.append("encrypt")
    elif fam in ("date", "ts"):
        out.append("generalize")
    if nullable:
        out.append("redact")
    return out


# ── stored classifications ──────────────────────────────────────────────────

def _load() -> dict:
    try:
        return json.loads(_PATH.read_text(encoding="utf-8")) if _PATH.exists() else {}
    except ValueError:
        return {}


def _save(data: dict) -> None:
    _PATH.parent.mkdir(exist_ok=True)
    tmp = _PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(_PATH)


def default_mask(category: str | None) -> dict:
    """The masking rule used until the person changes it: email keeps the first letter and the domain, the rest the last 4."""
    if category == "email":
        return dict(MASK_PRESETS["email"]["mask"])
    return dict(MASK_PRESETS["last4"]["mask"]) | {"keep_last": min(4, MASK_LIMITS.get(category or "", 4))}


def over_limit(category: str | None, mask: dict) -> bool:
    """True when the mask leaves more characters visible than the category's sensitivity allows."""
    limit = MASK_LIMITS.get(category or "")
    return limit is not None and mask["keep_first"] + mask["keep_last"] > limit


def _check_mask(o: Any) -> dict:
    """A masking rule from the request, or ValueError."""
    if not isinstance(o, dict) or not set(o) <= set(default_mask(None)):
        raise ValueError("Masking options must be keep_first, keep_last, char, keep_separators, keep_domain")
    for k in ("keep_first", "keep_last"):
        if k in o and not (isinstance(o[k], int) and not isinstance(o[k], bool) and 0 <= o[k] <= 20):
            raise ValueError(f"{k} must be a whole number from 0 to 20")
    if "char" in o and not (isinstance(o["char"], str) and len(o["char"]) == 1 and not o["char"].isspace()):
        raise ValueError("The mask character must be one visible character")
    for k in ("keep_separators", "keep_domain"):
        if k in o and not isinstance(o[k], bool):
            raise ValueError(f"{k} must be true or false")
    return dict(o)


def rows(m: PgMapping) -> list[dict]:
    """One row per mapped column of an approved table: the detection, overlaid with what the person decided."""
    saved = _load().get("columns", {})
    hash_len, enc_alg = _HASH_LEN[settings("hash")["algorithm"]], settings("encrypt")["algorithm"]
    out = []
    for t in sorted(m.tables, key=lambda x: x.source):
        if t.status != "approved" or not t.dest:
            continue
        for c in t.columns:
            if not c.dest:
                continue
            src = m.source_columns.get(t.source, {}).get(c.source, {})
            dst = m.dest_columns.get(t.dest, {}).get(c.dest)
            generated = dst is None  # no such destination column yet: the copy creates the table from the source types
            if generated:
                dst = {"type": map_type(src.get("type", "")).sql, "nullable": src.get("nullable", True)}
            cat, method = detect(c.source)
            ok = allowed(src.get("type", ""), dst["type"], dst.get("nullable", True), generated, hash_len, enc_alg)
            row = {
                "key": f"{t.source}.{c.source}", "table": t.source, "column": c.source,
                "dest_table": t.dest, "dest_column": c.dest,
                "source_type": src.get("type", ""), "dest_type": dst["type"], "generated": generated,
                "detected": cat is not None, "pii": cat is not None, "category": cat or "",
                "method": method if method in ok else "none", "allowed": ok,
            }
            mine = saved.get(row["key"], {})
            row.update({k: v for k, v in mine.items() if k in ("pii", "category", "method")})
            row["mask"] = default_mask(row["category"]) | mine.get("mask", {})
            out.append(row)
    return out


def problems(rs: list[dict]) -> list[dict]:
    """PII rows whose chosen method no longer fits the destination column, or whose mask shows too much for the category."""
    return [{"key": r["key"], "method": r["method"], "dest_type": r["dest_type"]}
            for r in rs if r["method"] not in r["allowed"] or (r["method"] == "mask" and over_limit(r["category"], r["mask"]))]


def summary(rs: list[dict]) -> dict:
    pii = [r for r in rs if r["pii"]]
    return {"columns": len(rs), "pii": len(pii), "detected": sum(1 for r in rs if r["detected"]),
            "protected": sum(1 for r in pii if r["method"] != "none"),
            "unprotected": sum(1 for r in pii if r["method"] == "none"), "invalid": len(problems(pii))}


def update(m: PgMapping, keys: list[str], pii: bool | None, category: str | None, method: str | None,
           mask: dict | None = None) -> None:
    """Record a decision for some columns. Raises ValueError (nothing saved) when a key, method or masking rule is not valid."""
    by_key = {r["key"]: r for r in rows(m)}
    if bad := [k for k in keys if k not in by_key]:
        raise ValueError(f"Unknown column(s): {', '.join(bad[:5])}")
    if method is not None and method not in METHODS:
        raise ValueError(f"Unknown method '{method}'")
    if category is not None and category not in CATEGORIES:
        raise ValueError(f"Unknown category '{category}'")
    mask = _check_mask(mask) if mask is not None else None
    data = _load()
    cols = data.setdefault("columns", {})
    for k in keys:
        r = by_key[k]
        d = {x: r[x] for x in ("pii", "category", "method")} | cols.get(k, {})
        if pii is not None:
            d["pii"] = pii
        if category is not None:
            d["category"] = category
        if method is not None:
            if method not in r["allowed"]:
                raise ValueError(f"{k}: '{method}' does not fit the destination type {r['dest_type'] or '?'}")
            d["method"] = method
            d["pii"] = d["pii"] or method != "none"
        if not d["pii"]:
            d["method"] = "none"  # a column that is not PII is never changed
        if mask is not None:
            if d["method"] != "mask":
                raise ValueError(f"{k}: masking options apply only to columns protected with Mask")
            d["mask"] = {**cols.get(k, {}).get("mask", {}), **mask}
            if over_limit(d["category"], default_mask(d["category"]) | d["mask"]):
                raise ValueError(f"{k}: a '{d['category']}' column may show at most {MASK_LIMITS[d['category']]} characters")
        cols[k] = d
    _save(data)


# ── settings of the keyed methods: algorithm and where the key comes from (the key itself is never stored here) ──

def settings(method: str) -> dict:
    return _DEFAULTS[method] | _load().get("settings", {}).get(method, {})


def _typed_keys() -> dict:
    try:
        return json.loads(_KEYS.read_text(encoding="utf-8")) if _KEYS.exists() else {}
    except ValueError:
        return {}


def _save_typed_keys(keys: dict) -> None:
    _KEYS.parent.mkdir(exist_ok=True)
    if not keys:
        _KEYS.unlink(missing_ok=True)
        return
    _KEYS.write_text(json.dumps(keys), encoding="utf-8")
    try:
        _KEYS.chmod(0o600)  # owner only where the platform honours it
    except OSError:
        pass


@functools.lru_cache(maxsize=16)
def _derive(raw: str, method: str) -> bytes:
    """32 key bytes from a base64 32-byte key as it is, or from a passphrase (scrypt, so a weak one costs an attacker time)."""
    try:
        b = base64.urlsafe_b64decode(raw.encode())
        if len(b) == 32:
            return b
    except ValueError:
        pass
    if len(raw) < 12:
        raise ValueError("A key must be a base64 32-byte key or a passphrase of at least 12 characters")
    return hashlib.scrypt(raw.encode(), salt=b"agenticdbmigrator-pii-v1:" + method.encode(), n=2**14, r=8, p=1, dklen=32)


def _vault_secret(vault_url: str, name: str) -> tuple[str, str]:
    """(value, version) of an Azure Key Vault secret, using the signed-in identity (DefaultAzureCredential: az login,
    managed identity, service principal env vars). Cached for 30 s so a screen refresh is not a network call each time.
    shortcut: needs the optional `keyvault` extra; only the secret's reference is ever stored here, never its value."""
    if not re.fullmatch(r"https://[A-Za-z0-9-]{3,24}\.vault(\.azure\.net|\.azure\.cn|\.usgovcloudapi\.net|\.microsoftazure\.de)/?", vault_url):
        raise ValueError("The vault URL must look like https://<name>.vault.azure.net")
    if not re.fullmatch(r"[A-Za-z0-9-]{1,127}", name):
        raise ValueError("The secret name may contain letters, digits and dashes only")
    return _vault_fetch(vault_url.rstrip("/"), name, int(time.time() // 30))


@functools.lru_cache(maxsize=8)
def _vault_fetch(vault_url: str, name: str, _tick: int) -> tuple[str, str]:
    try:
        from azure.identity import DefaultAzureCredential
        from azure.keyvault.secrets import SecretClient
    except ImportError:
        raise ValueError("Azure Key Vault support is not installed (run: uv sync --extra keyvault)") from None
    try:
        secret = SecretClient(vault_url=vault_url, credential=DefaultAzureCredential()).get_secret(name)
    except Exception as exc:  # the SDK's error text can include request details; keep only its type
        raise ValueError(f"Could not read the secret from Key Vault ({type(exc).__name__}); check the sign-in and access policy") from None
    if not secret.value:
        raise ValueError("The Key Vault secret is empty")
    return secret.value, secret.properties.version or ""


def _resolve(method: str, create: bool = False) -> bytes | None:
    """The 32 key bytes for a keyed method, None when a generated key does not exist yet. Raises ValueError (message
    without any key value) when the key cannot be read."""
    s = settings(method)
    src = s["key_source"]
    if src == "generated":
        if not _KEY.exists() and not create:
            return None
        return _derive(_key().decode(), method)
    if src == "entered":
        raw = _typed_keys().get(method)
        if not raw:
            raise ValueError("No key has been entered")
    elif src == "env":
        raw = os.environ.get(s.get("env") or "")
        if not raw:
            raise ValueError(f"Environment variable {s.get('env') or '(not named)'} is not set")
    elif src == "azure-keyvault":
        raw = _vault_secret(s.get("vault_url") or "", s.get("secret_name") or "")[0]
    else:
        try:
            raw = Path(s.get("file") or "").read_text(encoding="utf-8").strip()
        except OSError:
            raise ValueError(f"Cannot read the secret file {s.get('file') or '(not named)'}") from None
        if not raw:
            raise ValueError("The secret file is empty")
    return _derive(raw, method)


def fingerprint(key: bytes | None) -> str | None:
    """Short, non-reversible tag so a person can tell which key is in use (not the key)."""
    return hashlib.sha256(b"fp:" + key).hexdigest()[:8] if key else None


def status(method: str) -> dict:
    """Settings plus whether the key can be read: what the API shows. Never contains key material."""
    s = settings(method)
    try:
        key, problem = _resolve(method), None
    except ValueError as exc:
        key, problem = None, str(exc)
    return {**s, "key_set": key is not None, "fingerprint": fingerprint(key), "problem": problem}


def set_settings(method: str, changes: dict, key: str | None = None) -> None:
    """Change the algorithm, key source and key reference of 'hash' or 'encrypt', optionally storing a typed key.
    `changes` may hold algorithm, key_source, env, file, vault_url, secret_name, nonce, per_column. ValueError if invalid."""
    if method not in _DEFAULTS:
        raise ValueError("Settings exist only for hash and encrypt")
    s = settings(method) | {k: v.strip() if isinstance(v, str) else v for k, v in changes.items() if v is not None}
    if s["algorithm"] not in _ALGORITHMS[method]:
        raise ValueError(f"Unknown algorithm '{s['algorithm']}'")
    if s["key_source"] not in KEY_SOURCES:
        raise ValueError(f"Unknown key source '{s['key_source']}'")
    if s.get("nonce", "random") not in NONCE_MODES:
        raise ValueError(f"Unknown nonce mode '{s['nonce']}'")
    if s.get("env") and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s["env"]):
        raise ValueError("An environment variable name has letters, digits and underscores only")
    typed = _typed_keys()
    if key:
        if s["key_source"] != "entered":
            raise ValueError("A key can only be entered when the key source is 'Enter a key or passphrase'")
        _derive(key, method)  # rejects a weak key before anything is stored
        typed[method] = key
    elif s["key_source"] != "entered":
        typed.pop(method, None)  # do not keep a typed key that is no longer used
    own = {"env": "env", "file": "file", "azure-keyvault": None}.get(s["key_source"])
    for f in _REF_FIELDS:  # keep only the reference fields that belong to the chosen source
        if f != own and not (s["key_source"] == "azure-keyvault" and f in ("vault_url", "secret_name")):
            s.pop(f, None)
        elif isinstance(s.get(f), str):
            s[f] = s[f].strip()
    data = _load()
    data.setdefault("settings", {})[method] = {k: v for k, v in s.items() if v != _DEFAULTS[method].get(k) or k == "key_source"}
    _save(data)
    _save_typed_keys(typed)


def key_problems(m: PgMapping) -> list[dict]:
    """Keyed methods in use whose key cannot be read."""
    return [{"method": meth, "problem": st["problem"]} for meth in sorted(_keyed_in_use(rows(m)))
            if (st := status(meth))["problem"]]


def _keyed_in_use(rs: list[dict]) -> set[str]:
    return {r["method"] for r in rs if r["pii"]} & set(_DEFAULTS)


# ── approval ────────────────────────────────────────────────────────────────

def signature(m: PgMapping) -> str:
    """Changes with any mapped column or classification, so an approval cannot outlive an edit."""
    rs = rows(m)
    flat = [[r["key"], r["pii"], r["method"], r["mask"] if r["pii"] and r["method"] == "mask" else None] for r in rs]
    # the algorithm, key source and key fingerprint of every keyed method in use: a changed key undoes the approval
    keyed = {meth: status(meth) for meth in _keyed_in_use(rs)}
    return hashlib.sha1(json.dumps([flat, keyed], sort_keys=True).encode()).hexdigest()[:12]


def is_approved(m: PgMapping) -> bool:
    return _load().get("approved") == signature(m)


def approve(m: PgMapping) -> bool:
    """Record the approval; returns True when a local key file had to be created for hash/encrypt."""
    new_key = False
    for meth in _keyed_in_use(rows(m)):
        if settings(meth)["key_source"] == "generated" and not _KEY.exists():
            _resolve(meth, create=True)
            new_key = True
    data = _load()
    _save({**data, "approved": signature(m)})
    _write_manifest(m)
    return new_key


def _write_manifest(m: PgMapping) -> None:
    """Record, without any secret, which columns were protected how and where each key lives (a reference plus the
    key's fingerprint), so the data can be read back or re-hashed later."""
    rs = [r for r in rows(m) if r["pii"] and r["method"] != "none"]
    doc = {
        "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "keys": {meth: status(meth) for meth in sorted(_keyed_in_use(rs))},
        "columns": [{"source": r["key"], "destination": f"{r['dest_table']}.{r['dest_column']}", "category": r["category"],
                     "method": r["method"], **({"mask": r["mask"]} if r["method"] == "mask" else {})} for r in rs],
    }
    _MANIFEST.write_text(json.dumps(doc, indent=1), encoding="utf-8")


def manifest() -> dict | None:
    try:
        return json.loads(_MANIFEST.read_text(encoding="utf-8")) if _MANIFEST.exists() else None
    except ValueError:
        return None


# ── applying the choice while copying ───────────────────────────────────────

def _key() -> bytes:
    if not _KEY.exists():
        _KEY.parent.mkdir(exist_ok=True)
        _KEY.write_bytes(Fernet.generate_key())
        try:
            _KEY.chmod(0o600)
        except OSError:
            pass
    return _KEY.read_bytes().strip()


def _mask(v: Any, o: dict | None = None) -> str:
    """Hide characters by the rule: keep the first/last few, optionally keep separators (- . space) and an email's domain.
    A value no longer than what would be kept is hidden completely."""
    o = o or default_mask(None)
    s, tail = str(v), ""
    if o["keep_domain"] and "@" in s[1:]:
        s, _, domain = s.rpartition("@")
        tail = "@" + domain
    n, kf, kl = len(s), o["keep_first"], o["keep_last"]
    if n <= kf + kl:
        kf = kl = 0
    return "".join(c if i < kf or i >= n - kl or (o["keep_separators"] and not c.isalnum()) else o["char"]
                   for i, c in enumerate(s)) + tail


def _year(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    return v.replace(month=1, day=1) if isinstance(v, date) else None  # not a date: store nothing rather than the original


def _hasher(algorithm: str, key: bytes, column: str | None = None) -> Callable[[Any], str]:
    """`column` (set when "different key per column" is on) is mixed into the key, so equal values in two columns differ."""
    digest = hashlib.sha512 if algorithm.endswith("512") else hashlib.sha256
    if column:
        key = hashlib.sha256(key + b"|col:" + column.encode()).digest()
    if algorithm.startswith("hmac"):
        k = hashlib.sha256(b"pii-hash:" + key).digest()  # not the raw key, so hash and encrypt never share key bytes
        return lambda v: hmac.new(k, str(v).encode(), digest).hexdigest()
    return lambda v: digest(key + str(v).encode()).hexdigest()  # the key is the salt


def _encryptor(algorithm: str, key: bytes, nonce: str = "random") -> Callable[[Any], str]:
    if algorithm == "aes-256-gcm":
        g = AESGCM(key)
        nk = hashlib.sha256(b"pii-nonce:" + key).digest()

        def enc(v: Any) -> str:  # base64(nonce + ciphertext + tag)
            data = str(v).encode()
            n = hmac.new(nk, data, hashlib.sha256).digest()[:12] if nonce == "deterministic" else os.urandom(12)
            return base64.b64encode(n + g.encrypt(n, data, None)).decode()
        return enc
    f = Fernet(base64.urlsafe_b64encode(key))  # Fernet picks its own random IV for every value
    return lambda v: f.encrypt(str(v).encode()).decode()


def protector(method: str, mask: dict | None = None, column: str | None = None) -> Callable[[Any], Any] | None:
    """The function that protects one value. For hash/encrypt it reads the key as configured; ValueError if it cannot."""
    if method == "mask":
        return lambda v: _mask(v, mask)
    if method in ("hash", "encrypt"):
        key, s = _resolve(method, create=True), settings(method)
        if method == "hash":
            return _hasher(s["algorithm"], key, column if s["per_column"] else None)
        return _encryptor(s["algorithm"], key, s["nonce"])
    if method == "generalize":
        return _year
    if method == "redact":
        return lambda v: None
    return None


def text_columns(m: PgMapping) -> set[str]:
    """PII columns of generated tables that are hashed or encrypted: created as text (see ddl.generate_ddl)."""
    return {r["key"] for r in rows(m) if r["pii"] and r["generated"] and r["method"] in ("hash", "encrypt")}


def protectors(m: PgMapping) -> dict[str, Callable[[Any], Any]]:
    """{'<source table>.<source column>': function} for every PII column that has a method. Raises if not approved."""
    if not is_approved(m):
        raise RuntimeError("PII review is not approved: use the PII protection tab in the PostgreSQL panel")
    return {r["key"]: p for r in rows(m) if r["pii"] and (p := protector(r["method"], r["mask"], r["key"]))}
