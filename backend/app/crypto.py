"""Encryption at rest, tamper seals for the audit log, and one-time codes for two-factor sign-in.

Keys are layered (envelope encryption):
- The master key (KEK) never goes in the database. It comes from TRUSTICU_MASTER_KEY or a key file
  (backend/keys/master.key by default, created on first run). A big hospital keeps it on its own server
  or in its key vault; on a shared clinic server only the operator's secret store holds it.
- Every hospital or clinic has its own data key (DEK), stored in the database only wrapped (encrypted)
  by the master key. Patient identifiers are encrypted with their own hospital's data key, so one
  clinic's key can never open another clinic's rows, and destroying a clinic's data key makes its
  copies (including old backups) unreadable.

Run `python -m app.crypto status` to see the key setup, or `python -m app.crypto rotate` to move every
hospital to a new master key (only the small wrapped keys are rewritten, not the patient rows).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import BACKEND_DIR

ALGORITHM = "AES-256-GCM"
PREFIX = "enc1:"
KEY_FILE = Path(os.getenv("TRUSTICU_KEY_FILE", BACKEND_DIR / "keys" / "master.key"))

_lock = threading.RLock()
_master: bytes | None = None
_deks: dict[int, bytes] = {}


# --------------------------------------------------------------------------- master key
def _load_master() -> bytes:
    env = os.getenv("TRUSTICU_MASTER_KEY")
    if env:
        key = base64.urlsafe_b64decode(env.strip())
    elif KEY_FILE.exists():
        key = base64.urlsafe_b64decode(KEY_FILE.read_text().strip())
    else:
        key = AESGCM.generate_key(bit_length=256)
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        KEY_FILE.write_text(base64.urlsafe_b64encode(key).decode())
        try:
            os.chmod(KEY_FILE, 0o600)
        except OSError:
            pass
    if len(key) != 32:
        raise RuntimeError("The TrustICU master key must be 32 bytes (base64).")
    return key


def master_key() -> bytes:
    global _master
    if _master is None:
        with _lock:
            if _master is None:
                _master = _load_master()
    return _master


def master_key_id(key: bytes | None = None) -> str:
    """A short fingerprint that names the key without revealing it."""
    return hashlib.sha256(b"trusticu-kid" + (key or master_key())).hexdigest()[:12]


def master_key_source() -> str:
    return "environment variable" if os.getenv("TRUSTICU_MASTER_KEY") else "key file"


def _derived(purpose: str) -> bytes:
    return hmac.new(master_key(), purpose.encode(), hashlib.sha256).digest()


# --------------------------------------------------------------------------- per-hospital data keys
def _wrap(dek: bytes, hospital_id: int, kek: bytes | None = None) -> str:
    nonce = os.urandom(12)
    ct = AESGCM(kek or master_key()).encrypt(nonce, dek, f"dek:{hospital_id}".encode())
    return base64.b64encode(nonce + ct).decode()


def _unwrap(wrapped: str, hospital_id: int, kek: bytes | None = None) -> bytes:
    raw = base64.b64decode(wrapped)
    return AESGCM(kek or master_key()).decrypt(raw[:12], raw[12:], f"dek:{hospital_id}".encode())


def hospital_key(hospital_id: int) -> bytes:
    """The hospital's data key, created on first use. Uses its own short DB session."""
    if hospital_id in _deks:
        return _deks[hospital_id]
    from .db import SessionLocal
    from .models import HospitalKey

    with _lock:
        if hospital_id in _deks:
            return _deks[hospital_id]
        with SessionLocal() as db:
            row = db.get(HospitalKey, hospital_id)
            if row is None:
                dek = AESGCM.generate_key(bit_length=256)
                row = HospitalKey(
                    hospital_id=hospital_id,
                    wrapped_key=_wrap(dek, hospital_id),
                    master_key_id=master_key_id(),
                    created_at=datetime.now(timezone.utc).replace(tzinfo=None),
                )
                db.add(row)
                db.commit()
            else:
                dek = _unwrap(row.wrapped_key, hospital_id)
        _deks[hospital_id] = dek
        return dek


def forget_cached_keys() -> None:
    _deks.clear()


# --------------------------------------------------------------------------- field encryption
def encrypt(value: str | None, hospital_id: int, field: str) -> str | None:
    if value is None:
        return None
    nonce = os.urandom(12)
    # The hospital and field are bound in as associated data: a ciphertext copied to another
    # clinic's row or another column will not decrypt.
    ct = AESGCM(hospital_key(hospital_id)).encrypt(nonce, value.encode(), f"{hospital_id}:{field}".encode())
    return PREFIX + base64.b64encode(nonce + ct).decode()


def decrypt(value: str | None, hospital_id: int, field: str) -> str | None:
    if value is None or not value.startswith(PREFIX):
        return value  # rows written before encryption was switched on
    raw = base64.b64decode(value[len(PREFIX):])
    return AESGCM(hospital_key(hospital_id)).decrypt(raw[:12], raw[12:], f"{hospital_id}:{field}".encode()).decode()


def is_encrypted(value: str | None) -> bool:
    return bool(value) and value.startswith(PREFIX)


# --------------------------------------------------------------------------- audit seals
def seal(*parts: object) -> str:
    """HMAC over an audit row. Editing any field of the row afterwards breaks the seal."""
    msg = "\x1f".join("" if p is None else str(p) for p in parts).encode()
    return hmac.new(_derived("audit-seal"), msg, hashlib.sha256).hexdigest()


def seal_ok(expected: str | None, *parts: object) -> bool:
    return expected is not None and hmac.compare_digest(expected, seal(*parts))


# --------------------------------------------------------------------------- secrets that are only compared
def token_hash(token: str) -> str:
    return hmac.new(_derived("token-hash"), token.encode(), hashlib.sha256).hexdigest()


# --------------------------------------------------------------------------- TOTP (RFC 6238), as used by authenticator apps
def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _hotp(secret_b32: str, counter: int) -> str:
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code:06d}"


def totp_step(now: float | None = None) -> int:
    return int((now if now is not None else time.time()) // 30)


def totp_now(secret_b32: str) -> str:
    return _hotp(secret_b32, totp_step())


def totp_match(secret_b32: str, code: str, last_step: int | None = None) -> int | None:
    """The time step the code belongs to (allowing one step of clock drift), or None.

    A step at or before last_step is refused so a code cannot be replayed."""
    code = "".join(ch for ch in code if ch.isdigit())
    if len(code) != 6:
        return None
    now = totp_step()
    for step in (now, now - 1, now + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(_hotp(secret_b32, step), code):
            return step
    return None


def totp_uri(secret_b32: str, account: str, issuer: str = "TrustICU") -> str:
    from urllib.parse import quote

    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret_b32}&issuer={quote(issuer)}&digits=6&period=30"


# --------------------------------------------------------------------------- command line
def _rotate() -> None:
    """Re-wrap every hospital's data key under a new master key and write the new key file."""
    from .db import SessionLocal
    from .models import HospitalKey

    if os.getenv("TRUSTICU_MASTER_KEY"):
        raise SystemExit("The master key comes from TRUSTICU_MASTER_KEY. Rotate it in your secret store instead.")
    old = master_key()
    new = AESGCM.generate_key(bit_length=256)
    with SessionLocal() as db:
        rows = db.query(HospitalKey).all()
        for r in rows:
            dek = _unwrap(r.wrapped_key, r.hospital_id, old)
            r.wrapped_key = _wrap(dek, r.hospital_id, new)
            r.master_key_id = master_key_id(new)
        backup = KEY_FILE.with_suffix(".key.old")
        backup.write_text(KEY_FILE.read_text())
        KEY_FILE.write_text(base64.urlsafe_b64encode(new).decode())
        db.commit()
    print(f"Re-wrapped {len(rows)} hospital keys. New master key {master_key_id(new)} written to {KEY_FILE}.")
    print(f"The old key was saved to {backup}; delete it once you have a backup of the new one.")


def main() -> None:
    import sys

    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "rotate":
        _rotate()
    else:
        print(f"Master key {master_key_id()} from the {master_key_source()} ({KEY_FILE if master_key_source() == 'key file' else 'TRUSTICU_MASTER_KEY'})")


if __name__ == "__main__":
    main()
