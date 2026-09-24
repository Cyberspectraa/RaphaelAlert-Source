"""EventSub service variant with read-only, verified reward selection.

The adapter uses one existing EventSub worker. It never creates another worker
or exposes tokens, HTTP response bodies, or viewer-supplied text in status.
"""
from __future__ import annotations

from twitch_eventsub import EventSubHTTP, EventSubHTTPError, TwitchEventSub, _TYPES
from twitch_rewards import RewardCatalog, RewardUnavailable, selected_reward_ids


# Fixed categories only. Do not display untrusted Twitch error descriptions.
_FAILURE_CATEGORIES = {
    400: 'invalid_request',
    409: 'conflict',
    410: 'unsupported',
    429: 'rate_limited',
}


class _SubscriptionFailureProbe:
    """Remember only HTTP status codes for a single subscription attempt."""
    def __init__(self, delegate):
        self.delegate = delegate
        self.codes = {}

    def post_json(self, url, body, headers, timeout=10):
        try:
            return self.delegate.post_json(url, body, headers, timeout=timeout)
        except EventSubHTTPError as exc:
            if isinstance(body, dict) and isinstance(body.get('type'), str):
                self.codes[body['type']] = exc.status
            raise


class RewardAwareEventSub(TwitchEventSub):
    def __init__(self, auth, http, ws_factory, publish, status_cb, settings_provider,
                 *, reward_http=None, clock=None):
        self._subscription_probe = _SubscriptionFailureProbe(
            http if http is not None else EventSubHTTP())
        super().__init__(auth, self._subscription_probe, ws_factory, publish, status_cb,
                         settings_provider, clock=clock)
        self._reward_catalog = RewardCatalog(reward_http)

    def verified_reward_ids(self, broadcaster_id):
        return self._reward_catalog.verified_ids(broadcaster_id)

    def _enabled_rewards(self, broadcaster_id):
        """Require owner selection AND current validated, enabled Twitch reward."""
        try:
            settings = self.settings_provider()
        except Exception:
            return frozenset()
        return (selected_reward_ids(settings, broadcaster_id)
                & self._reward_catalog.verified_ids(broadcaster_id))

    def refresh_rewards(self):
        """Read rewards for authenticated broadcaster; never modify them.

        Run on an app/background thread, not Tk's main thread. On an HTTP,
        permission or payload failure drop only runtime verification; retain
        ordinary saved selections so they can be restored after recovery.
        """
        identity = self._ensure_identity()
        if identity is None:
            self._reward_catalog.clear()
            return []
        try:
            rewards = self._reward_catalog.refresh(identity)
        except RewardUnavailable:
            with self._lock:
                if self._subscriptions.get('redemption') == 'active':
                    self._subscriptions['redemption'] = 'unavailable'
            self._status_update('degraded')
            return []
        with self._lock:
            # Reactivate only if an EventSub subscription was actually created.
            if ('channel.channel_points_custom_reward_redemption.add', '1') in self._registered:
                self._subscriptions['redemption'] = 'active'
            current = self._subscriptions
            connected = bool(current) and all(x == 'active' for x in current.values())
        if self.snapshot()['session_id']:
            self._status_update('connected' if connected else 'degraded')
        return rewards

    def _subscribe(self, session_id):
        # A fresh session cannot reuse the previous session's failure statuses.
        self._subscription_probe.codes.clear()
        super()._subscribe(session_id)
        if self._stop.is_set() or self._stopped:
            return
        # The shared base worker labels all non-auth HTTP errors 'unavailable'.
        # Refine ONLY failures observed by this attempt's bounded HTTP adapter;
        # invalid payloads, network failures and missing scopes remain unchanged.
        refined = False
        with self._lock:
            for category, event_type, _version, _scope in _TYPES:
                code = self._subscription_probe.codes.get(event_type)
                label = _FAILURE_CATEGORIES.get(code)
                if label and self._subscriptions.get(category) == 'unavailable':
                    self._subscriptions[category] = label
                    refined = True
        if refined:
            self._status_update('degraded')
        # Fresh EventSub sessions require a fresh verified list; reconnect
        # handoffs do not call _subscribe and retain existing verification.
        if self.snapshot()['subscriptions'].get('redemption') == 'active':
            self.refresh_rewards()

    def _reset_session(self):
        self._subscription_probe.codes.clear()
        self._reward_catalog.clear()
        super()._reset_session()

    def stop(self):
        self._subscription_probe.codes.clear()
        self._reward_catalog.clear()
        return super().stop()
