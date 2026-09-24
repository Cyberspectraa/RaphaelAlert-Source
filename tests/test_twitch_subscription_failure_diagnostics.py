"""Twitch diagnostics must distinguish API and response failures without exposing bodies."""
from __future__ import annotations

import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_eventsub import EventSubHTTPError
from twitch_reward_eventsub import RewardAwareEventSub
from twitch_ui import _SUBSCRIPTION_LABELS


class Auth:
    client_id = 'public-test-client'
    def validate_or_refresh(self):
        return {'client_id': self.client_id, 'access_token': 'TEST_ONLY',
                'broadcaster_id': '42', 'scopes': ['moderator:read:followers',
                 'channel:read:subscriptions', 'bits:read', 'channel:read:redemptions']}


class HTTP:
    def __init__(self, status=None, failure=None):
        self.status, self.failure = status, failure
    def post_json(self, url, body, headers, timeout=10):
        if body['type'] == 'channel.raid':
            if self.status is not None:
                raise EventSubHTTPError(self.status)
            if self.failure == 'invalid_response':
                return {'data': [{'id': 'sub-id-1', 'status': 'enabled',
                    'type': body['type'], 'version': body['version'],
                    'condition': {'from_broadcaster_user_id': '99'},
                    'transport': body['transport']}]}
            if self.failure == 'unexpected_exception':
                raise RuntimeError('RAW_PROVIDER_RESPONSE_NEVER_SHOW')
        return {'data': [{'id': 'sub-id-1', 'status': 'enabled',
            'type': body['type'], 'version': body['version'],
            'condition': body['condition'], 'transport': body['transport']}]}


class RewardsHTTP:
    def get_json(self, url, headers, timeout=10):
        return {'data': []}


class FailureDiagnosticsTests(unittest.TestCase):
    def status_for(self, error_status=None, failure=None):
        service = RewardAwareEventSub(Auth(), HTTP(error_status, failure), lambda url: None,
                   lambda alert: None, lambda snap: None, lambda: {},
                   reward_http=RewardsHTTP())
        service._ensure_identity()
        service._subscribe('session-1')
        return service.snapshot()

    def test_known_twitch_errors_have_safe_fixed_labels(self):
        cases = {400: ('invalid_request', 'Invalid request (HTTP 400)'),
                 409: ('conflict', 'Already registered (HTTP 409)'),
                 410: ('unsupported', 'Unsupported event version (HTTP 410)'),
                 429: ('rate_limited', 'Rate limited (HTTP 429)')}
        for code, (state, label) in cases.items():
            with self.subTest(code=code):
                result = self.status_for(code)
                self.assertEqual(result['subscriptions']['raid'], state)
                self.assertEqual(result['status'], 'degraded')
                self.assertEqual(_SUBSCRIPTION_LABELS[state], label)
                self.assertEqual(result['subscriptions']['follow'], 'active')

    def test_http_and_response_failures_have_distinct_nonsecret_states(self):
        cases = ((422, 'api_rejected', 'Twitch rejected request'),
                 (502, 'service_unavailable', 'Twitch service error'),
                 (0, 'request_failed', 'Request failed'))
        for code, state, label in cases:
            with self.subTest(code=code):
                result = self.status_for(code)
                self.assertEqual(result['subscriptions']['raid'], state)
                self.assertEqual(_SUBSCRIPTION_LABELS[state], label)
                self.assertEqual(result['subscriptions']['follow'], 'active')
        self.assertEqual(self.status_for(failure='invalid_response')['subscriptions']['raid'],
                         'response_rejected')
        self.assertEqual(_SUBSCRIPTION_LABELS['response_rejected'], 'Response not accepted')
        self.assertEqual(self.status_for(failure='unexpected_exception')['subscriptions']['raid'],
                         'request_failed')

    def test_auth_errors_keep_existing_safe_states(self):
        for code in (401, 403):
            with self.subTest(code=code):
                self.assertEqual(self.status_for(code)['subscriptions']['raid'], 'permission_required')

    def test_unknown_api_categories_cannot_be_displayed_verbatim(self):
        self.assertNotIn('Bearer TEST_ONLY', repr(_SUBSCRIPTION_LABELS))
        self.assertNotIn('RAW_PROVIDER_RESPONSE_NEVER_SHOW', repr(_SUBSCRIPTION_LABELS))
        self.assertNotIn('token', ''.join(_SUBSCRIPTION_LABELS.values()).lower())
        self.assertEqual(self.status_for(499)['subscriptions']['raid'], 'api_rejected')


if __name__ == '__main__':
    unittest.main()
