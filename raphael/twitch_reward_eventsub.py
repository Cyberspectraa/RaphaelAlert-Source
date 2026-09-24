"""EventSub service variant with read-only, verified reward selection.

The adapter uses one existing EventSub worker. It never creates another worker
or exposes tokens, HTTP response bodies, or viewer-supplied text in status.
"""
from __future__ import annotations

import json

from twitch_eventsub import EventSubHTTP, EventSubHTTPError, TwitchEventSub, _TYPES
from twitch_rewards import RewardCatalog, RewardUnavailable, selected_reward_ids


# Fixed categories only. Do not display untrusted Twitch error descriptions.
_FAILURE_CATEGORIES = {
    400: 'invalid_request',
    409: 'conflict',
    410: 'unsupported',
    429: 'rate_limited',
}

# Twitch may echo an unused optional condition as an empty string. These are
# the ONLY additional fields permitted: never drop a meaningful filter,
# broadcaster ID, unknown field, or non-empty unrequested reward ID.
_OPTIONAL_CONDITIONS = {
    'channel.raid': 'from_broadcaster_user_id',
    'channel.channel_points_custom_reward_redemption.add': 'reward_id',
}


def _normalise_optional_condition(event_type, actual, expected):
    if not isinstance(actual, dict) or not isinstance(expected, dict):
        return actual
    optional = _OPTIONAL_CONDITIONS.get(event_type)
    if (optional and optional not in expected and
            actual.get(optional) == '' and
            set(actual) == set(expected) | {optional} and
            all(actual.get(key) == value for key, value in expected.items())):
        return dict(expected)
    return actual


def _failure_category(code):
    if code in _FAILURE_CATEGORIES:
        return _FAILURE_CATEGORIES[code]
    if code in (401, 403):
        return 'permission_required'
    if type(code) is not int or code == 0:
        return 'request_failed'
    if 500 <= code <= 599:
        return 'service_unavailable'
    return 'api_rejected'


class _SubscriptionFailureProbe:
    """Remember only bounded result categories for a single subscription attempt."""
    def __init__(self, delegate):
        self.delegate = delegate
        self.codes = {}
        self.outcomes = {}

    def post_json(self, url, body, headers, timeout=10):
        event_type = body.get('type') if isinstance(body, dict) else None
        try:
            response = self.delegate.post_json(url, body, headers, timeout=timeout)
        except EventSubHTTPError as exc:
            if isinstance(event_type, str):
                self.codes[event_type] = exc.status
            raise
        except Exception:
            if isinstance(event_type, str):
                self.outcomes[event_type] = 'request_failed'
            raise
        if isinstance(event_type, str):
            # Base worker validates the complete response. If it rejects the
            # response, report only that fact; never retain the raw payload.
            self.outcomes[event_type] = 'received'
            if (event_type in _OPTIONAL_CONDITIONS and
                    isinstance(response, dict) and isinstance(response.get('data'), list)
                    and len(response['data']) == 1 and isinstance(response['data'][0], dict)
                    and isinstance(body.get('condition'), dict)):
                entry = response['data'][0]
                condition = _normalise_optional_condition(
                    event_type, entry.get('condition'), body['condition'])
                if condition is not entry.get('condition'):
                    # The base worker still verifies every other field, the
                    # exact authenticated condition, and the socket session.
                    response = {**response, 'data': [{**entry, 'condition': condition}]}
        return response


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
        # Fresh sessions cannot reuse an earlier session's failure categories.
        self._subscription_probe.codes.clear()
        self._subscription_probe.outcomes.clear()
        super()._subscribe(session_id)
        if self._stop.is_set() or self._stopped:
            return
        refined = False
        with self._lock:
            for category, event_type, _version, _scope in _TYPES:
                if self._subscriptions.get(category) != 'unavailable':
                    continue
                if event_type in self._subscription_probe.codes:
                    label = _failure_category(self._subscription_probe.codes[event_type])
                else:
                    outcome = self._subscription_probe.outcomes.get(event_type)
                    label = ('response_rejected' if outcome == 'received' else
                             'request_failed' if outcome == 'request_failed' else None)
                if label:
                    self._subscriptions[category] = label
                    refined = True
        if refined:
            self._status_update('degraded')
        # A reconnect handoff does not call _subscribe, preserving verified IDs.
        if self.snapshot()['subscriptions'].get('redemption') == 'active':
            self.refresh_rewards()

    def _accept_frame(self, raw, *, handoff=False):
        # The base worker compares subscription conditions exactly to the
        # registered channel. Strip only the same documented blank optional
        # echo from notifications; never change event data or bearer tokens.
        if isinstance(raw, str) and len(raw) <= 65536:
            try:
                doc = json.loads(raw)
            except (ValueError, TypeError):
                doc = None
            if isinstance(doc, dict) and isinstance(doc.get('metadata'), dict):
                metadata = doc['metadata']
                event_type = metadata.get('subscription_type')
                version = metadata.get('subscription_version')
                payload = doc.get('payload')
                if (metadata.get('message_type') in ('notification', 'revocation')
                        and event_type in _OPTIONAL_CONDITIONS
                        and isinstance(version, str) and isinstance(payload, dict)
                        and isinstance(payload.get('subscription'), dict)):
                    subscription = payload['subscription']
                    with self._lock:
                        expected = self._registered.get((event_type, version))
                    actual = subscription.get('condition')
                    normalised = _normalise_optional_condition(event_type, actual, expected)
                    if normalised is not actual:
                        subscription = {**subscription, 'condition': normalised}
                        doc = {**doc, 'payload': {**payload, 'subscription': subscription}}
                        raw = json.dumps(doc, separators=(',', ':'))
        return super()._accept_frame(raw, handoff=handoff)

    def _reset_session(self):
        self._subscription_probe.codes.clear()
        self._subscription_probe.outcomes.clear()
        self._reward_catalog.clear()
        super()._reset_session()

    def stop(self):
        self._subscription_probe.codes.clear()
        self._subscription_probe.outcomes.clear()
        self._reward_catalog.clear()
        return super().stop()
