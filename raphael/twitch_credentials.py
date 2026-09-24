"""Windows-user-protected Twitch OAuth tokens, separate from Raphael settings.

Never put OAuth tokens in settings.json, its backup, logs, or build assets.
An unavailable Windows DPAPI is an error, never permission to write plaintext.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Callable


class CredentialError(RuntimeError):
    """Non-sensitive credential storage failure; do not include token values."""


_FIELDS = frozenset({
    'access_token', 'refresh_token', 'expires_at', 'scopes',
    'client_id', 'broadcaster_id', 'login',
})
_MAX_BLOB_BYTES = 32768
_MAX_TOKEN_CHARS = 8192


def _dpapi_protect(data: bytes) -> bytes:
    if os.name != 'nt':
        raise CredentialError('Windows account protection unavailable')
    try:
        import win32crypt
        return win32crypt.CryptProtectData(data, 'Raphael Twitch credentials', None, None, None, 0)
    except Exception:
        raise CredentialError('Windows account protection failed') from None


def _dpapi_unprotect(data: bytes) -> bytes:
    if os.name != 'nt':
        raise CredentialError('Windows account protection unavailable')
    try:
        import win32crypt
        _description, plaintext = win32crypt.CryptUnprotectData(data, None, None, None, 0)
        return plaintext
    except Exception:
        raise CredentialError('Windows account credential decryption failed') from None


def _validated(tokens: dict) -> dict:
    if not isinstance(tokens, dict) or set(tokens) != _FIELDS:
        raise CredentialError('Invalid Twitch credential structure')
    for key in ('access_token', 'refresh_token', 'client_id', 'broadcaster_id', 'login'):
        value = tokens.get(key)
        if not isinstance(value, str) or not value or len(value) > _MAX_TOKEN_CHARS:
            raise CredentialError('Invalid Twitch credential field')
    expiry = tokens.get('expires_at')
    if isinstance(expiry, bool) or not isinstance(expiry, (int, float)) or not 0 <= expiry < 1e12:
        raise CredentialError('Invalid Twitch credential expiry')
    scopes = tokens.get('scopes')
    if not isinstance(scopes, list) or len(scopes) > 50 or any(
        not isinstance(scope, str) or not scope or len(scope) > 128 for scope in scopes
    ):
        raise CredentialError('Invalid Twitch credential permissions')
    return dict(tokens, scopes=list(scopes))


class CredentialStore:
    def __init__(self, path: Path, protect: Callable | None = _dpapi_protect,
                 unprotect: Callable | None = _dpapi_unprotect):
        self.path = Path(path)
        self._protect = protect
        self._unprotect = unprotect

    def load(self) -> dict | None:
        try:
            blob = self.path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            raise CredentialError('Could not read encrypted Twitch credentials') from None
        if not blob or len(blob) > _MAX_BLOB_BYTES or self._unprotect is None:
            raise CredentialError('Encrypted Twitch credentials unavailable or invalid')
        try:
            decoded = self._unprotect(blob)
            if not isinstance(decoded, bytes) or len(decoded) > _MAX_BLOB_BYTES:
                raise ValueError('Invalid protected payload')
            return _validated(json.loads(decoded.decode('utf-8')))
        except Exception:
            raise CredentialError('Could not decrypt Twitch credentials; sign in again if necessary') from None

    def save(self, tokens: dict) -> None:
        clean = _validated(tokens)
        if self._protect is None or self._unprotect is None:
            raise CredentialError('Windows account protection unavailable')
        try:
            encoded = json.dumps(clean, ensure_ascii=True, separators=(',', ':')).encode('utf-8')
            if len(encoded) > _MAX_BLOB_BYTES:
                raise ValueError('Credential payload too large')
            encrypted = self._protect(encoded)
            if not isinstance(encrypted, bytes) or not encrypted or len(encrypted) > _MAX_BLOB_BYTES:
                raise ValueError('Invalid protected payload')
        except Exception:
            raise CredentialError('Could not protect Twitch credentials') from None

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(prefix=self.path.name + '.', suffix='.tmp', dir=self.path.parent)
        except OSError:
            raise CredentialError('Could not prepare encrypted Twitch credentials') from None
        try:
            with os.fdopen(fd, 'wb') as out:
                os.chmod(temp_name, 0o600)
                out.write(encrypted)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp_name, self.path)
        except Exception:
            raise CredentialError('Could not save encrypted Twitch credentials') from None
        finally:
            try:
                os.unlink(temp_name)
            except FileNotFoundError:
                pass
            except OSError:
                pass

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            raise CredentialError('Could not clear encrypted Twitch credentials') from None
