from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class TokenEncryptionError(Exception):
    """Token encryption is unavailable or ciphertext cannot be decrypted."""


def _fernet():
    key = getattr(settings, "GOOGLE_TOKEN_ENCRYPTION_KEY", "")
    if not isinstance(key, str) or not key:
        raise TokenEncryptionError("Google token encryption is not configured.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, TypeError, UnicodeEncodeError) as exc:
        raise TokenEncryptionError("Google token encryption key is invalid.") from exc


def encrypt_secret(value):
    if not isinstance(value, str) or not value:
        raise TokenEncryptionError("Cannot encrypt an empty Google secret.")
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value):
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError, TypeError, UnicodeEncodeError) as exc:
        raise TokenEncryptionError("Stored Google credentials cannot be decrypted.") from exc
