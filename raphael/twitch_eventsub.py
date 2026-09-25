"""Twitch EventSub WebSocket service for the existing Raphael playback pipeline.

Only validated TwitchAlert instances reach publish. The service never speaks,
updates Tk, stores OAuth secrets, opens a listener, or touches TikFinity.
All networking runs on one daemon worker, and all errors exposed to the UI
are fixed categories without credentials, URLs, raw frames, or viewer text.
"""
from __future__ import annotations

from collections import OrderedDict
import json
import re
import socket
import threading
import time
from types import MappingProxyType
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from twitch_events import normalise_event

_SOCKET_URL = 'wss://eventsub.wss.twitch.tv/ws'
_SUBSCRIPTIONS_URL = 'https://api.twitch.tv/helix/eventsub/subscriptions'
_MAX_FRAME = 65536
_MAX_API_RESPONSE = 32768
_MAX_IDS = 1024
_DEDUPE_SECONDS = 600.0
_VALIDATE_SECONDS = 3600.0
_TYPES = (
    ('follow', 'channel.follow', '2', 'moderator:read:followers'),
    ('subscription', 'channel.subscribe', '1', 'channel:read:subscriptions'),
    ('gift_subscription', 'channel.subscription.gift', '1', 'channel:read:subscriptions'),
    ('raid', 'channel.raid', '1', ''),
    ('cheer', 'channel.cheer', '1', 'bits:read'),
    ('redemption', 'channel.channel_points_custom_reward_redemption.add', '1',
     'channel:read:redemptions'),
)
_BY_TYPE = {(name, version): category for category, name, version, _ in _TYPES}
_SAFE_ID = re.compile(r'\A[A-Za-z0-9_-]{1,128}\Z')
_SAFE_USER_ID = re.compile(r'\A[0-9]{1,128}\Z')


class EventSubHTTPError(RuntimeError):
    """Fixed-category API failure; neither OAuth headers nor response bodies leak."""
    def __init__(self, status=0):
        self.status = status if type(status) is int and 0 <= status <= 599 else 0
        super().__init__('eventsub_http_error')


class EventSubHTTP:
    """Small HTTPS JSON adapter; the auth client's fixed OAuth URLs stay isolated."""
    def post_json(self, url, body, headers, timeout=10):
        if url != _SUBSCRIPTIONS_URL or not isinstance(body, dict):
            raise EventSubHTTPError()
        request = Request(url, json.dumps(body, separators=(',', ':')).encode('utf-8'),
                          headers={**headers, 'Accept': 'application/json',
                                   'Content-Type': 'application/json'}, method='POST')
        try:
            with urlopen(request, timeout=timeout) as response:
                raw = response.read(_MAX_API_RESPONSE + 1)
                if not 200 <= response.status < 300:
                    raise EventSubHTTPError(response.status)
        except HTTPError as exc:
            raise EventSubHTTPError(exc.code) from None
        except (URLError, TimeoutError, OSError):
            raise EventSubHTTPError() from None
        if len(raw) > _MAX_API_RESPONSE:
            raise EventSubHTTPError()
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise EventSubHTTPError() from None
        if not isinstance(payload, dict):
            raise EventSubHTTPError()
        return payload


def valid_reconnect_url(url):
    """Only follow genuine Twitch EventSub secure reconnect URLs unchanged."""
    if not isinstance(url, str) or not 0 < len(url) <= 4096:
        return False
    try:
        parsed = urlsplit(url)
        return (parsed.scheme == 'wss' and
                parsed.hostname == 'eventsub.wss.twitch.tv' and
                parsed.path == '/ws' and parsed.port in (None, 443) and
                parsed.username is None and parsed.password is None and
                not parsed.fragment and '\\' not in url and
                not any(ord(ch) < 33 for ch in url))
    except ValueError:
        return False


def _websocket_factory(url):
    # websocket-client is already an application dependency; import only when
    # the optional Twitch worker starts, preserving TikFinity-only startup.
    import websocket
    ws = websocket.create_connection(url, timeout=5, enable_multithread=True)
    ws.settimeout(1)
    return ws


class TwitchEventSub:
    def __init__(self, auth, http, ws_factory, publish, status_cb, settings_provider,
                 *, clock=None):
        self.auth = auth
        self.http = http if http is not None else EventSubHTTP()
        self.ws_factory = ws_factory if ws_factory is not None else _websocket_factory
        self.publish = publish
        self.status_cb = status_cb
        self.settings_provider = settings_provider
        self._clock = clock or time.monotonic
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._worker = None
        self._socket = None
        self._handoff_socket = None
        self._handoff_url = None
        self._identity = None
        self._validated_at = 0.0
        self._session_id = ''
        self._status = 'disconnected'
        self._subscriptions = {category: 'inactive' for category, _, _, _ in _TYPES}
        self._registered = {}
        self._seen = OrderedDict()
        self._last_message = 0.0
        self._keepalive_seconds = 30
        self._stopped = False

    def snapshot(self):
        with self._lock:
            return {'status': self._status, 'session_id': self._session_id,
                    'broadcaster_id': (self._identity or {}).get('broadcaster_id', ''),
                    'subscriptions': dict(self._subscriptions)}

    def _status_update(self, status=None):
        with self._lock:
            if status is not None:
                self._status = status
            snap = self.snapshot()
        try:
            # Shallow immutable copy; no token, socket or Tk object is exposed.
            snap['subscriptions'] = MappingProxyType(snap['subscriptions'])
            self.status_cb(MappingProxyType(snap))
        except Exception:
            pass  # An optional UI callback must never stop the network worker.

    def _reset_session(self):
        with self._lock:
            self._identity = None
            self._validated_at = 0
            self._session_id = ''
            self._registered.clear()
            self._handoff_url = None
            self._last_message = 0.0
            self._keepalive_seconds = 30
            self._subscriptions = {category: 'inactive' for category, _, _, _ in _TYPES}
            if not self._stopped:
                self._status = 'connecting'

    def _ensure_identity(self):
        now = self._clock()
        with self._lock:
            if self._identity is not None and now - self._validated_at < _VALIDATE_SECONDS:
                return self._identity
        try:
            identity = self.auth.validate_or_refresh()
        except Exception:
            self._status_update('reconnecting')
            return None
        if (not isinstance(identity, dict) or
                not isinstance(identity.get('access_token'), str) or
                not isinstance(identity.get('client_id'), str) or
                identity.get('client_id') != self.auth.client_id or
                not _SAFE_USER_ID.fullmatch(str(identity.get('broadcaster_id', ''))) or
                not isinstance(identity.get('scopes'), (list, tuple))):
            with self._lock:
                self._identity = None
                self._session_id = ''
            self._status_update('disconnected')
            return None
        safe = {key: identity[key] for key in ('access_token', 'client_id',
                'broadcaster_id', 'scopes')}
        with self._lock:
            if self._stopped:
                return None
            self._identity = safe
            self._validated_at = now
        return safe

    def _condition(self, category, broadcaster_id):
        if category == 'raid':
            return {'to_broadcaster_user_id': broadcaster_id}
        if category == 'follow':
            return {'broadcaster_user_id': broadcaster_id,
                    'moderator_user_id': broadcaster_id}
        return {'broadcaster_user_id': broadcaster_id}

    def _subscribe(self, session_id):
        with self._lock:
            identity = self._identity
        if not identity or not _SAFE_ID.fullmatch(session_id):
            self._status_update('disconnected')
            return
        scopes = set(identity['scopes'])
        headers = {'Client-Id': identity['client_id'],
                   'Authorization': 'Bearer ' + identity['access_token']}
        active = {}
        statuses = {}
        for category, name, version, required_scope in _TYPES:
            if self._stop.is_set() or self._stopped:
                return
            if required_scope and required_scope not in scopes:
                statuses[category] = 'permission_required'
                continue
            condition = self._condition(category, identity['broadcaster_id'])
            transport = {'method': 'websocket', 'session_id': session_id}
            request = {'type': name, 'version': version,
                       'condition': condition, 'transport': transport}
            try:
                reply = self.http.post_json(_SUBSCRIPTIONS_URL, request, headers, timeout=10)
                entries = reply.get('data') if isinstance(reply, dict) else None
                item = entries[0] if isinstance(entries, list) and len(entries) == 1 else None
                if (not isinstance(item, dict) or not isinstance(item.get('id'), str)
                        or not _SAFE_ID.fullmatch(item['id'])
                        or item.get('status') != 'enabled' or item.get('type') != name
                        or item.get('version') != version
                        or item.get('condition') != condition
                        or not isinstance(item.get('transport'), dict)
                        or item['transport'].get('method') != 'websocket'
                        or item['transport'].get('session_id') != session_id):
                    raise EventSubHTTPError()
            except EventSubHTTPError as exc:
                statuses[category] = ('permission_required' if exc.status in (401, 403)
                                      else 'unavailable')
                continue
            except Exception:
                statuses[category] = 'unavailable'
                continue
            statuses[category] = 'active'
            active[(name, version)] = condition
        with self._lock:
            if self._stopped or self._stop.is_set():
                return
            self._registered = active
            self._subscriptions = statuses
            self._session_id = session_id
        self._status_update('connected' if statuses and all(
            value == 'active' for value in statuses.values()) else 'degraded')

    def _enabled_rewards(self, broadcaster_id):
        try:
            settings = self.settings_provider()
            account = settings.get('twitch_enabled_rewards', {}).get(broadcaster_id, [])
            return frozenset(value for value in account
                             if isinstance(value, str) and _SAFE_ID.fullmatch(value))
        except (AttributeError, TypeError, ValueError):
            return frozenset()

    def _remember_message(self, message_id):
        now = self._clock()
        with self._lock:
            for key, expiry in list(self._seen.items()):
                if expiry >= now:
                    break
                self._seen.pop(key, None)
            if message_id in self._seen:
                return False
            self._seen[message_id] = now + _DEDUPE_SECONDS
            self._seen.move_to_end(message_id)
            while len(self._seen) > _MAX_IDS:
                self._seen.popitem(last=False)
            return True

    def _accept_frame(self, raw, *, handoff=False):
        """Validate one frame. Also exercised with local synthetic envelopes."""
        if self._stopped or not isinstance(raw, str) or len(raw) > _MAX_FRAME:
            return
        try:
            doc = json.loads(raw)
        except (ValueError, TypeError):
            return
        if not isinstance(doc, dict):
            return
        meta, payload = doc.get('metadata'), doc.get('payload')
        if not isinstance(meta, dict) or not isinstance(payload, dict):
            return
        kind, message_id = meta.get('message_type'), meta.get('message_id')
        if not isinstance(kind, str) or not isinstance(message_id, str) or not _SAFE_ID.fullmatch(message_id):
            return
        if kind == 'session_welcome':
            session = payload.get('session')
            if not isinstance(session, dict) or not isinstance(session.get('id'), str) or not _SAFE_ID.fullmatch(session['id']):
                return
            identity = self._ensure_identity()
            if identity is None:
                return
            timeout = session.get('keepalive_timeout_seconds', 30)
            if type(timeout) is not int or not 10 <= timeout <= 600:
                timeout = 30
            with self._lock:
                self._last_message = self._clock()
                self._keepalive_seconds = timeout
            if handoff:
                with self._lock:
                    if self._status != 'reconnecting' or not self._registered:
                        return
                    self._session_id = session['id']
                    self._handoff_url = None
                self._status_update('connected' if all(
                    value == 'active' for value in self._subscriptions.values()) else 'degraded')
                return
            with self._lock:
                if self._session_id == session['id'] and self._registered:
                    return  # Duplicate welcome must not duplicate subscriptions.
            self._subscribe(session['id'])
            return
        with self._lock:
            self._last_message = self._clock()
        if kind == 'session_keepalive':
            return
        if kind == 'session_reconnect':
            session = payload.get('session')
            url = session.get('reconnect_url') if isinstance(session, dict) else None
            if valid_reconnect_url(url) and self._session_id:
                with self._lock:
                    self._handoff_url = url
                self._status_update('reconnecting')
            return
        if kind not in ('notification', 'revocation'):
            return
        typ, version = meta.get('subscription_type'), meta.get('subscription_version')
        category = _BY_TYPE.get((typ, version)) if isinstance(typ, str) and isinstance(version, str) else None
        subscription = payload.get('subscription')
        if not category or not isinstance(subscription, dict):
            return
        with self._lock:
            identity = self._identity
            current_id = self._session_id
            allowed = self._registered.get((typ, version))
            current_status = self._subscriptions.get(category)
        if not identity or not current_id or not allowed or current_status != 'active':
            return
        if (subscription.get('type') != typ or subscription.get('version') != version
                or subscription.get('condition') != allowed
                or not isinstance(subscription.get('transport'), dict)
                or subscription['transport'].get('method') != 'websocket'
                or subscription['transport'].get('session_id') != current_id):
            return
        if kind == 'revocation':
            with self._lock:
                self._registered.pop((typ, version), None)
                self._subscriptions[category] = ('permission_required' if subscription.get('status') == 'authorization_revoked'
                                                 else 'unavailable')
            self._status_update('degraded')
            return
        if subscription.get('status') != 'enabled':
            return
        alert = normalise_event(typ, version, payload.get('event'), identity['broadcaster_id'],
                                self._enabled_rewards(identity['broadcaster_id']))
        if alert is None or not self._remember_message(message_id):
            return
        if self._stopped or self._stop.is_set():
            return
        try:
            self.publish(alert)
        except Exception:
            pass  # Existing queue and TikTok worker must not be interrupted.

    def _close_socket(self, sock):
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass

    def _connect(self, url):
        sock = self.ws_factory(url)
        if sock is None:
            raise OSError('EventSub socket unavailable')
        try:
            sock.settimeout(1)
        except AttributeError:
            pass
        return sock

    def _receive(self, sock, *, handoff=False, one_attempt=False):
        """Receive a frame, or yield after one socket timeout during handoff.

        Cooperative reads of BOTH open sockets avoid losing notifications
        delivered to the old session before the replacement welcomes us.
        """
        while not self._stop.is_set():
            with self._lock:
                timeout = self._keepalive_seconds
                last = self._last_message
            if last and self._clock() - last > timeout + 10:
                raise TimeoutError('EventSub keepalive missed')
            try:
                frame = sock.recv()
            except (TimeoutError, socket.timeout):
                if one_attempt:
                    return
                continue
            except Exception as exc:
                if exc.__class__.__name__ == 'WebSocketTimeoutException':
                    if one_attempt:
                        return
                    continue
                raise
            if frame is None or frame == '':
                raise OSError('EventSub connection closed')
            self._accept_frame(frame, handoff=handoff)
            return

    def _run(self):
        delay = 1.0
        try:
            while not self._stop.is_set():
                self._reset_session()
                if not self._ensure_identity():
                    return
                sock = None
                try:
                    sock = self._connect(_SOCKET_URL)
                    with self._lock:
                        self._socket = sock
                    while not self._stop.is_set():
                        # Yield after an idle socket timeout to keep hourly
                        # OAuth validation active even with zero live events.
                        self._receive(sock, one_attempt=True)
                        with self._lock:
                            url = self._handoff_url
                        if url:
                            new_sock = self._connect(url)
                            with self._lock:
                                self._handoff_socket = new_sock
                            try:
                                # Keep pumping the old session until the new
                                # socket welcomes us; no second worker/server.
                                deadline = self._clock() + 30.0
                                while not self._stop.is_set():
                                    self._receive(new_sock, handoff=True, one_attempt=True)
                                    with self._lock:
                                        successful = self._session_id and self._handoff_url is None
                                    if successful:
                                        break
                                    if self._clock() >= deadline:
                                        raise TimeoutError('EventSub reconnect welcome timeout')
                                    self._receive(sock, one_attempt=True)
                                if not successful:
                                    raise OSError('EventSub reconnect did not welcome')
                            except Exception:
                                self._close_socket(new_sock)
                                raise
                            self._close_socket(sock)
                            sock = new_sock
                            with self._lock:
                                self._socket = sock
                                self._handoff_socket = None
                        if self._identity and self._clock() - self._validated_at >= _VALIDATE_SECONDS:
                            if not self._ensure_identity():
                                return
                except Exception:
                    if self._stop.is_set():
                        return
                    self._status_update('reconnecting')
                    if self._stop.wait(delay):
                        return
                    delay = min(delay * 2, 30.0)
                finally:
                    self._close_socket(sock)
                    with self._lock:
                        self._socket = None
                        self._handoff_socket = None
        finally:
            self._status_update('disconnected')

    def start(self):
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return
            self._stop.clear()
            self._stopped = False
            self._status = 'connecting'
            self._worker = threading.Thread(target=self._run, name='Raphael-Twitch-EventSub', daemon=True)
            worker = self._worker
        self._status_update()
        worker.start()

    def stop(self):
        self._stop.set()
        with self._lock:
            self._stopped = True
            active, handoff = self._socket, self._handoff_socket
            worker = self._worker
            self._session_id = ''
            self._registered.clear()
            self._subscriptions = {category: 'inactive' for category, _, _, _ in _TYPES}
        self._close_socket(active)
        if handoff is not active:
            self._close_socket(handoff)
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=3)
        self._status_update('disconnected')

    def reconnect(self):
        self.stop()
        self.start()

    def refresh_rewards(self):
        """Reward listing and read-only availability are implemented in Task 7."""
        return []
