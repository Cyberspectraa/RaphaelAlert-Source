"""Read-only Twitch reward discovery and fail-closed, per-broadcaster opt-in.

Keep API response prompts, viewer messages and OAuth values away from settings,
logs, UI snapshots and Raphael's speech queue. No Twitch API write endpoints.
"""
from __future__ import annotations

import json
import re
import threading
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

_BASE = 'https://api.twitch.tv/helix/channel_points/custom_rewards?broadcaster_id='
_ID = re.compile(r'\A[A-Za-z0-9_-]{1,128}\Z')
_USER_ID = re.compile(r'\A[0-9]{1,128}\Z')
_MAX_BODY = 65536


class RewardUnavailable(RuntimeError):
    """Fixed non-sensitive failure; no raw API response, token or viewer text."""
    def __init__(self):
        super().__init__('reward_list_unavailable')


def _id(value, *, broadcaster=False):
    return isinstance(value, str) and (bool(_USER_ID.fullmatch(value)) if broadcaster
                                       else bool(_ID.fullmatch(value)))


def selected_reward_ids(settings, broadcaster_id) -> frozenset[str]:
    """Nonsecret saved selections only; does not imply current API verification."""
    if not isinstance(settings, dict) or not _id(broadcaster_id, broadcaster=True):
        return frozenset()
    by_broadcaster = settings.get('twitch_enabled_rewards')
    if not isinstance(by_broadcaster, dict):
        return frozenset()
    values = by_broadcaster.get(broadcaster_id)
    if not isinstance(values, (list, tuple, set, frozenset)):
        return frozenset()
    return frozenset(v for v in values if _id(v))


def set_reward_enabled(settings, broadcaster_id, reward_id, enabled, *,
                       available_ids, verified_broadcaster_id='') -> bool:
    """Modify only a reward ID verified for this broadcaster in a successful list.

    The caller persists changed ordinary settings through Raphael.save_settings;
    an unavailable catalog must not remove previously saved choices.
    """
    if (not isinstance(settings, dict) or type(enabled) is not bool or
            not _id(broadcaster_id, broadcaster=True) or
            broadcaster_id != verified_broadcaster_id or not _id(reward_id) or
            not isinstance(available_ids, (set, frozenset)) or
            reward_id not in available_ids):
        return False
    existing = settings.get('twitch_enabled_rewards')
    if existing is not None and not isinstance(existing, dict):
        return False
    by_broadcaster = dict(existing or {})
    ids = set(selected_reward_ids(settings, broadcaster_id))
    if enabled:
        ids.add(reward_id)
    else:
        ids.discard(reward_id)
    by_broadcaster[broadcaster_id] = sorted(ids)
    settings['twitch_enabled_rewards'] = by_broadcaster
    return True


class RewardsHTTP:
    """Bounded HTTPS GET solely for Get Custom Reward (no mutation API)."""
    def get_json(self, url, headers, timeout=10):
        if (not isinstance(url, str) or not url.startswith(_BASE) or
                not _id(url[len(_BASE):], broadcaster=True)):
            raise RewardUnavailable()
        try:
            request = Request(url, headers={'Accept': 'application/json', **headers},
                              method='GET')
            with urlopen(request, timeout=timeout) as reply:
                if reply.status != 200:
                    raise RewardUnavailable()
                raw = reply.read(_MAX_BODY + 1)
            if len(raw) > _MAX_BODY:
                raise RewardUnavailable()
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise RewardUnavailable()
            return result
        except RewardUnavailable:
            raise
        except (HTTPError, URLError, OSError, TimeoutError, ValueError,
                UnicodeError, TypeError):
            raise RewardUnavailable() from None


class RewardCatalog:
    """In-memory verified enabled rewards for one currently authenticated channel.

    Refresh failure clears verification, *not* ordinary saved preferences.
    Only a successful GET authorizes a listed, currently enabled reward ID.
    """
    def __init__(self, http=None):
        self.http = http if http is not None else RewardsHTTP()
        self._lock = threading.RLock()
        self._broadcaster_id = ''
        self._rewards = []
        self._valid = False

    def clear(self):
        with self._lock:
            self._broadcaster_id = ''
            self._rewards = []
            self._valid = False

    def verified_ids(self, broadcaster_id) -> frozenset[str]:
        with self._lock:
            if not self._valid or broadcaster_id != self._broadcaster_id:
                return frozenset()
            return frozenset(item['id'] for item in self._rewards
                             if item['is_enabled'])

    def refresh(self, identity) -> list[dict]:
        # Invalidate the previous verification before any attempted refresh.
        self.clear()
        if not isinstance(identity, dict):
            raise RewardUnavailable()
        broadcaster = identity.get('broadcaster_id')
        token, client = identity.get('access_token'), identity.get('client_id')
        scopes = identity.get('scopes')
        if (not _id(broadcaster, broadcaster=True) or
                not isinstance(token, str) or not 0 < len(token) <= 8192 or
                not isinstance(client, str) or not _id(client) or
                not isinstance(scopes, (tuple, list)) or
                'channel:read:redemptions' not in scopes and
                'channel:manage:redemptions' not in scopes):
            raise RewardUnavailable()
        try:
            response = self.http.get_json(_BASE + broadcaster, {
                'Authorization': 'Bearer ' + token, 'Client-Id': client}, timeout=10)
        except Exception:
            raise RewardUnavailable() from None
        entries = response.get('data') if isinstance(response, dict) else None
        if not isinstance(entries, list) or len(entries) > 50:
            raise RewardUnavailable()
        checked = []
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise RewardUnavailable()
            reward_id, title = entry.get('id'), entry.get('title')
            active = entry.get('is_enabled')
            if (entry.get('broadcaster_id') != broadcaster or not _id(reward_id) or
                    reward_id in seen or not isinstance(title, str) or
                    not 0 < len(title.strip()) <= 120 or len(title) > 120 or
                    any(ord(ch) < 32 for ch in title) or type(active) is not bool):
                raise RewardUnavailable()
            seen.add(reward_id)
            checked.append({'id': reward_id, 'title': title, 'is_enabled': active})
        with self._lock:
            self._rewards = checked
            self._broadcaster_id = broadcaster
            self._valid = True
        return [dict(item) for item in checked]
