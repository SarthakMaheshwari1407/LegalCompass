"""Envelope encryption for raw_submissions.extracted_text.

Each value gets its own random 256-bit data key (DEK). The text is
encrypted with the DEK (AES-256-GCM), and the DEK itself is encrypted
("wrapped") with the master key. Only the wrapped DEK is stored, next to the
ciphertext:

    enc:v1:<key id>:<wrapped DEK>:<ciphertext>      (base64url parts)

Why envelope encryption instead of encrypting everything with the master key:

  * The master key never touches the data directly. In production it lives
    in a cloud KMS (AWS KMS, GCP Cloud KMS, Azure Key Vault) and never
    leaves it: "wrap" and "unwrap" become KMS API calls (Encrypt/Decrypt or
    GenerateDataKey), and every use of the key is logged by the KMS.
  * Rotating the master key means re-wrapping the small DEKs, not
    re-encrypting every document. The key id says which master key wrapped
    a value, so old and new can coexist during a rotation.
  * One leaked DEK exposes one document, not all of them.

Both layers use the submission id as associated data: a ciphertext copied
onto another row fails to decrypt, so values can't be swapped between rows
unnoticed. GCM also authenticates, so any edit to the stored value fails
loudly instead of decrypting to garbage.

Locally the master key comes from EXTRACTED_TEXT_MASTER_KEY in
agent-service/.env. Only the worker has it: the web app never decrypts.
"""

from __future__ import annotations

import base64
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings

PREFIX = "enc:v1:"
_NONCE_BYTES = 12


class EnvelopeError(Exception):
    """The value can't be decrypted: wrong key, wrong row, or tampered."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _master_key() -> bytes:
    if not settings.extracted_text_master_key:
        raise EnvelopeError(
            "EXTRACTED_TEXT_MASTER_KEY is not set; the worker can't store or read extracted text."
        )
    key = _unb64(settings.extracted_text_master_key)
    if len(key) != 32:
        raise EnvelopeError("EXTRACTED_TEXT_MASTER_KEY must be 32 bytes, base64url-encoded.")
    return key


def generate_master_key() -> str:
    """A new master key in the format EXTRACTED_TEXT_MASTER_KEY expects."""
    return _b64(AESGCM.generate_key(bit_length=256))


def _seal(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(_NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def _open(key: bytes, sealed: bytes, aad: bytes) -> bytes:
    return AESGCM(key).decrypt(sealed[:_NONCE_BYTES], sealed[_NONCE_BYTES:], aad)


def is_encrypted(value: str | None) -> bool:
    return bool(value) and value.startswith(PREFIX)


def encrypt_text(plaintext: str, row_id: str) -> str:
    aad = row_id.encode("utf-8")
    data_key = AESGCM.generate_key(bit_length=256)
    wrapped = _seal(_master_key(), data_key, aad)
    ciphertext = _seal(data_key, plaintext.encode("utf-8"), aad)
    return f"{PREFIX}{settings.extracted_text_key_id}:{_b64(wrapped)}:{_b64(ciphertext)}"


def decrypt_text(value: str, row_id: str) -> str:
    if not is_encrypted(value):
        raise EnvelopeError("The value is not an encrypted envelope.")
    try:
        key_id, wrapped, ciphertext = value[len(PREFIX):].split(":")
    except ValueError as exc:
        raise EnvelopeError("Malformed envelope.") from exc
    if key_id != settings.extracted_text_key_id:
        raise EnvelopeError(f"Encrypted with master key '{key_id}', which this worker doesn't have.")

    aad = row_id.encode("utf-8")
    try:
        data_key = _open(_master_key(), _unb64(wrapped), aad)
        return _open(data_key, _unb64(ciphertext), aad).decode("utf-8")
    except EnvelopeError:
        raise
    except Exception as exc:  # cryptography raises InvalidTag
        raise EnvelopeError("Decryption failed: wrong key, wrong row, or the value was changed.") from exc
