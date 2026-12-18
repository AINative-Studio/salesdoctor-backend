"""SD-08: credential vault encryption — reused as-is from core.

core's CredentialVaultService (core/src/backend/app/services/
credential_vault_service.py, per this story's "Code to reuse" note) does
AES-256-GCM encryption keyed off an ENCRYPTION_SECRET env var, with a
masked-value helper that never echoes the raw secret back. That scheme is
reused here verbatim rather than reimplemented — only the storage layer
differs (this service has no Postgres `credential_vault` table yet; see
app/stores/connection_credentials.py), same as this repo's existing
companies_store/members_store in-process stores ahead of SD-04.
"""
import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings

# Nonce size for AES-GCM (96 bits recommended by NIST) — same as core.
_NONCE_SIZE = 12


def _derive_key(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def _get_aesgcm() -> AESGCM:
    secret = settings.encryption_secret or os.getenv("ENCRYPTION_SECRET", "")
    if not secret:
        raise ValueError("ENCRYPTION_SECRET environment variable is required")
    return AESGCM(_derive_key(secret))


def encrypt_value(plaintext: str) -> str:
    """Encrypt plaintext, return base64-encoded nonce+ciphertext."""
    aesgcm = _get_aesgcm()
    nonce = os.urandom(_NONCE_SIZE)
    ct = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(nonce + ct).decode("ascii")


def decrypt_value(token: str) -> str:
    """Decrypt base64-encoded nonce+ciphertext."""
    aesgcm = _get_aesgcm()
    raw = base64.b64decode(token)
    nonce = raw[:_NONCE_SIZE]
    ct = raw[_NONCE_SIZE:]
    return aesgcm.decrypt(nonce, ct, None).decode("utf-8")


def mask_value(raw: str) -> str:
    """Masked representation: first 3 and last 4 chars (e.g. sk-****abcd).
    Never sufficient to reconstruct the raw secret."""
    if len(raw) <= 8:
        return "****"
    return raw[:3] + "****" + raw[-4:]
