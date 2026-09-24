"""EventSub service variant with read-only, verified reward selection.

This explicit adapter is used by the later Raphael app wiring. It avoids
rewriting the existing EventSub worker and never creates a second worker.
"""
from __future__ import annotations

from twitch_eventsub import TwitchEventSub
from twitch_rewards import RewardCatalog, RewardUnavailable, selected_reward_ids


class RewardAwareEventSub(TwitchEventSub):
    def __init__(self, auth, http, ws_factory, publish, status_cb, settings_provider,
                 *, reward_http=None, clock=None):
        super().__init__(auth, http, ws_factory, publish, status_cb,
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
        super()._subscribe(session_id)
        if self._stop.is_set() or self._stopped:
            return
        # Fresh EventSub sessions require a fresh verified list; reconnect
        # handoffs do not call _subscribe and retain their existing verification.
        if self.snapshot()['subscriptions'].get('redemption') == 'active':
            self.refresh_rewards()

    def _reset_session(self):
        self._reward_catalog.clear()
        super()._reset_session()

    def stop(self):
        self._reward_catalog.clear()
        return super().stop()
