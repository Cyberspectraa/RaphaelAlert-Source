"""Twitch public-client OAuth for Raphael (no local server or client secret).

All network operations are synchronous: call these methods from a background
worker, never from Tk. Exceptions intentionally contain no tokens or raw HTTP
responses. A separate EventSub worker owns periodic /validate calls.
"""
from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from twitch_credentials import CredentialError

_DEVICE = 'https://id.twitch.tv/oauth2/device'
_TOKEN = 'https://id.twitch.tv/oauth2/token'
_VALIDATE = 'https://id.twitch.tv/oauth2/validate'
_REVOKE = 'https://id.twitch.tv/oauth2/revoke'
_GRANT = 'urn:ietf:params:oauth:grant-type:device_code'
_SCOPES = frozenset(('moderator:read:followers', 'channel:read:subscriptions',
                     'bits:read', 'channel:read:redemptions'))
_ERRORS = frozenset(('authorization_pending', 'slow_down', 'access_denied',
                     'expired_token', 'invalid_grant', 'invalid_token',
                     'invalid_device_code'))
_MAX_RESPONSE = 32768


class TwitchAuthError(RuntimeError):
    """Non-sensitive UI-appropriate auth failure; no API body or token."""
    def __init__(self, code: str = 'authorization_failed'):
        self.code = code if code in (_ERRORS | {
            'authorization_failed', 'missing_client_id', 'invalid_response',
            'invalid_identity', 'scope_missing', 'storage_failure',
            'network_error', 'authentication_required', 'missing_permissions',
        }) else 'authorization_failed'
        super().__init__(self.code)


class OAuthHTTPError(TwitchAuthError):
    """Sanitized HTTP error usable by the network adapter and fake transports."""
    def __init__(self, status: int, code: str = 'authorization_failed'):
        self.status = int(status) if isinstance(status, int) else 0
        super().__init__(code if code in _ERRORS else 'authorization_failed')


class HTTPSJSONClient:
    """Fixed HTTPS endpoints, form-encoded body and bounded JSON responses."""
    def _send(self, url, *, form=None, headers=None, timeout=10):
        if url not in (_DEVICE, _TOKEN, _VALIDATE, _REVOKE):
            raise TwitchAuthError('network_error')
        request_headers = {'Accept': 'application/json'}
        request_headers.update(headers or {})
        data = None
        if form is not None:
            data = urlencode(form).encode('utf-8')
            request_headers['Content-Type'] = 'application/x-www-form-urlencoded'
        request = Request(url, data=data, headers=request_headers,
                          method='POST' if form is not None else 'GET')
        try:
            with urlopen(request, timeout=timeout) as response:
                body = response.read(_MAX_RESPONSE + 1)
        except HTTPError as exc:
            try:
                body = exc.read(_MAX_RESPONSE + 1)
                payload = json.loads(body) if len(body) <= _MAX_RESPONSE else {}
                message = payload.get('message') if isinstance(payload, dict) else None
                # Only copy an exact, documented constant; never raw server text.
                code = message if isinstance(message, str) and message in _ERRORS else 'authorization_failed'
            except Exception:
                code = 'authorization_failed'
            raise OAuthHTTPError(exc.code, code) from None
        except (URLError, TimeoutError, OSError):
            raise TwitchAuthError('network_error') from None
        if len(body) > _MAX_RESPONSE:
            raise TwitchAuthError('invalid_response')
        try:
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError('JSON response must be an object')
            return payload
        except (ValueError, UnicodeDecodeError, TypeError):
            raise TwitchAuthError('invalid_response') from None

    def post_form(self, url, data, timeout=10):
        return self._send(url, form=data, timeout=timeout)

    def get_json(self, url, headers=None, timeout=10):
        return self._send(url, headers=headers, timeout=timeout)


def load_public_client_id(path: str | Path) -> str:
    """Load only nonsecret public client identification from build data."""
    try:
        payload = json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return ''
    except (OSError, ValueError, UnicodeError):
        raise TwitchAuthError('invalid_response') from None
    if not isinstance(payload, dict) or set(payload) != {'client_id'}:
        raise TwitchAuthError('invalid_response')
    value = payload['client_id']
    if not isinstance(value, str) or len(value) > 128 or (value and not value.isascii()):
        raise TwitchAuthError('invalid_response')
    return value.strip()


def _text(value, length=128):
    return isinstance(value, str) and 0 < len(value) <= length and not any(ord(c) < 32 for c in value)


def _expiry(value, *, upper=86400):
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value <= upper


class TwitchAuth:
    def __init__(self, client_id: str, http, store, *, clock=None):
        self.client_id = client_id.strip() if isinstance(client_id, str) else ''
        self.http = http
        self.store = store
        self._clock = clock or time.time
        self._lock = threading.RLock()  # one-use refresh tokens must never race

    def _require_client(self):
        if not _text(self.client_id, 128):
            raise TwitchAuthError('missing_client_id')

    def begin_device_flow(self, scopes: tuple[str, ...]):
        self._require_client()
        if (not isinstance(scopes, (tuple, list)) or
                any(scope not in _SCOPES for scope in scopes)):
            raise TwitchAuthError('missing_permissions')
        requested = tuple(sorted(set(scopes)))
        result = self.http.post_form(_DEVICE, {
            'client_id': self.client_id, 'scopes': ' '.join(requested),
        }, timeout=10)
        if not isinstance(result, dict):
            raise TwitchAuthError('invalid_response')
        uri = result.get('verification_uri')
        try:
            parsed = urlparse(uri) if isinstance(uri, str) else None
        except ValueError:
            parsed = None
        if (not parsed or parsed.scheme != 'https' or
                parsed.hostname not in ('www.twitch.tv', 'twitch.tv') or
                parsed.path != '/activate' or parsed.username or parsed.password or
                not _text(result.get('device_code'), 1024) or
                not _text(result.get('user_code'), 80) or
                not _expiry(result.get('expires_in'), upper=3600) or
                not _expiry(result.get('interval'), upper=120)):
            raise TwitchAuthError('invalid_response')
        return {'verification_uri': uri, 'user_code': result['user_code'],
                'device_code': result['device_code'], 'expires_in': result['expires_in'],
                'interval': result['interval'], 'scopes': requested,
                'started_at': self._clock()}

    def _validate(self, token: str, scopes: tuple[str, ...], *, expected_id=None):
        info = self.http.get_json(_VALIDATE,
                                  headers={'Authorization': 'OAuth ' + token}, timeout=10)
        if not isinstance(info, dict) or info.get('client_id') != self.client_id:
            raise TwitchAuthError('invalid_identity')
        user_id, login = info.get('user_id'), info.get('login')
        if not _text(user_id, 128) or not _text(login, 128):
            raise TwitchAuthError('invalid_identity')
        if expected_id is not None and user_id != expected_id:
            raise TwitchAuthError('invalid_identity')
        granted = info.get('scopes')
        if not isinstance(granted, list) or any(not _text(s) for s in granted):
            raise TwitchAuthError('invalid_response')
        if not set(scopes).issubset(set(granted)):
            raise TwitchAuthError('scope_missing')
        seconds = info.get('expires_in')
        if not _expiry(seconds, upper=31536000):
            raise TwitchAuthError('invalid_response')
        return {'scopes': list(granted), 'broadcaster_id': user_id,
                'login': login, 'expires_at': self._clock() + seconds}

    def _pair(self, pair, scopes, *, expected_id=None):
        if (not isinstance(pair, dict) or
                not _text(pair.get('access_token'), 8192) or
                not _text(pair.get('refresh_token'), 8192) or
                not _expiry(pair.get('expires_in'), upper=31536000) or
                pair.get('token_type', 'bearer').lower() != 'bearer' if
                isinstance(pair, dict) and isinstance(pair.get('token_type', 'bearer'), str)
                else True):
            raise TwitchAuthError('invalid_response')
        claimed = pair.get('scope')
        if not isinstance(claimed, list) or not set(scopes).issubset(set(claimed)):
            raise TwitchAuthError('scope_missing')
        identity = self._validate(pair['access_token'], scopes, expected_id=expected_id)
        return dict(access_token=pair['access_token'], refresh_token=pair['refresh_token'],
                    client_id=self.client_id, **identity)

    def poll_device_flow(self, flow, cancel: threading.Event):
        self._require_client()
        if not isinstance(flow, dict) or not _text(flow.get('device_code'), 1024):
            raise TwitchAuthError('invalid_response')
        interval = flow.get('interval'); expires = flow.get('expires_in')
        if not _expiry(interval, upper=120) or not _expiry(expires, upper=3600):
            raise TwitchAuthError('invalid_response')
        started = flow.get('started_at')
        if not isinstance(started, (float, int)) or isinstance(started, bool):
            raise TwitchAuthError('invalid_response')
        requested = tuple(flow.get('scopes', ()))
        if not set(requested).issubset(_SCOPES):
            raise TwitchAuthError('missing_permissions')
        deadline = started + expires
        while not cancel.is_set():
            if self._clock() >= deadline:
                raise TwitchAuthError('expired_token')
            if cancel.wait(min(interval, max(0., deadline - self._clock()))):
                return None
            if cancel.is_set(): return None
            if self._clock() >= deadline:
                raise TwitchAuthError('expired_token')
            try:
                pair = self.http.post_form(_TOKEN, {
                    'client_id': self.client_id,
                    'scopes': ' '.join(requested),
                    'device_code': flow['device_code'], 'grant_type': _GRANT,
                }, timeout=10)
            except OAuthHTTPError as exc:
                if exc.code == 'authorization_pending': continue
                if exc.code == 'slow_down':
                    interval = min(120, interval + 5)
                    continue
                if exc.code in ('access_denied', 'expired_token', 'invalid_device_code'):
                    raise TwitchAuthError(exc.code) from None
                raise TwitchAuthError('authorization_failed') from None
            if cancel.is_set(): return None
            tokens = self._pair(pair, requested)
            if cancel.is_set(): return None
            with self._lock:
                try:
                    self.store.save(tokens)
                except CredentialError:
                    raise TwitchAuthError('storage_failure') from None
            return dict(tokens)
        return None

    def validate_or_refresh(self):
        """Call at startup and hourly from the EventSub service's worker."""
        if not self.client_id: return None
        with self._lock:
            try:
                previous = self.store.load()
            except CredentialError:
                raise TwitchAuthError('storage_failure') from None
            if previous is None: return None
            if previous['client_id'] != self.client_id:
                self.store.clear()
                return None
            scopes = tuple(previous['scopes'])
            try:
                identity = self._validate(previous['access_token'], scopes,
                                          expected_id=previous['broadcaster_id'])
            except OAuthHTTPError as exc:
                if exc.status != 401: raise TwitchAuthError('network_error') from None
                # A still-valid token revoked by Twitch must terminate its session;
                # only expired/expiring access tokens may consume a refresh token.
                if previous['expires_at'] > self._clock() + 60:
                    self.store.clear()
                    return None
                identity = None
            if identity is not None and identity['expires_at'] > self._clock() + 60:
                refreshed = dict(previous, **identity)
                self.store.save(refreshed)
                return refreshed
            try:
                pair = self.http.post_form(_TOKEN, {
                    'client_id': self.client_id, 'grant_type': 'refresh_token',
                    'refresh_token': previous['refresh_token'],
                }, timeout=10)
                replacement = self._pair(pair, scopes,
                                         expected_id=previous['broadcaster_id'])
            except OAuthHTTPError as exc:
                if exc.code in ('invalid_grant', 'invalid_token') or exc.status == 401:
                    self.store.clear()
                    return None
                raise TwitchAuthError('network_error') from None
            try:
                self.store.save(replacement)  # rotate immediately: old refresh invalid
            except CredentialError:
                raise TwitchAuthError('storage_failure') from None
            return dict(replacement)

    def disconnect(self):
        """Clear local authorisation. EventSub service stops its worker separately."""
        with self._lock:
            try:
                self.store.clear()
            except CredentialError:
                raise TwitchAuthError('storage_failure') from None
