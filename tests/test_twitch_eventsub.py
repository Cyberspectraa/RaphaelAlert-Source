"""Offline EventSub lifecycle tests: no Twitch account, network, or Tk required."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_events import TwitchAlert
from twitch_eventsub import TwitchEventSub, EventSubHTTPError, valid_reconnect_url

CHANNEL = '42'
TYPE_VERSION = (
    ('channel.follow', '2'), ('channel.subscribe', '1'),
    ('channel.subscription.gift', '1'), ('channel.raid', '1'),
    ('channel.cheer', '1'),
    ('channel.channel_points_custom_reward_redemption.add', '1'),
)


class FakeAuth:
    client_id = 'public-app'
    def __init__(self):
        self.session = dict(access_token='TEST_ONLY', broadcaster_id=CHANNEL,
                            scopes=['moderator:read:followers', 'channel:read:subscriptions',
                                    'bits:read', 'channel:read:redemptions'], client_id=self.client_id)
        self.calls = 0
    def validate_or_refresh(self):
        self.calls += 1
        return dict(self.session) if self.session else None


class FakeHTTP:
    def __init__(self):
        self.calls = []
        self.fail = {}
    def post_json(self, url, body, headers, timeout=10):
        self.calls.append((url, body, headers))
        if body['type'] in self.fail:
            raise EventSubHTTPError(self.fail[body['type']])
        return {'data': [{'id': 'sub-' + str(len(self.calls)), 'status': 'enabled',
                          'type': body['type'], 'version': body['version'],
                          'condition': body['condition'], 'transport': body['transport']}]}


def envelope(kind, message_id, *, typ='channel.follow', version='2',
             session='session-A', event=None, status='enabled', reconnect_url=None):
    payload = {'session': {'id': session, 'keepalive_timeout_seconds': 10,
                           'reconnect_url': reconnect_url}} if kind in ('session_welcome', 'session_reconnect') else {}
    if kind in ('notification', 'revocation'):
        condition = ({'to_broadcaster_user_id': CHANNEL} if typ == 'channel.raid'
                     else {'broadcaster_user_id': CHANNEL,
                           'moderator_user_id': CHANNEL} if typ == 'channel.follow'
                     else {'broadcaster_user_id': CHANNEL})
        payload = {'subscription': {'type': typ, 'version': version,
                    'status': status, 'condition': condition,
                    'transport': {'method': 'websocket', 'session_id': session}},
                   'event': event or {'user_name': 'Viewer', 'user_id': '7',
                                      'broadcaster_user_id': CHANNEL}}
    return json.dumps({'metadata': {'message_type': kind, 'message_id': message_id,
                        'subscription_type': typ, 'subscription_version': version},
                       'payload': payload})


class EventSubTests(unittest.TestCase):
    def setUp(self):
        self.auth, self.http, self.received, self.states = FakeAuth(), FakeHTTP(), [], []
        self.settings = {'twitch_enabled_rewards': {CHANNEL: []}}
        self.client = TwitchEventSub(self.auth, self.http, lambda url: None,
                                      self.received.append, self.states.append,
                                      lambda: self.settings)

    def welcome(self, session='session-A'):
        self.client._accept_frame(envelope('session_welcome', 'welcome-' + session,
                                            session=session))

    def test_welcome_validates_user_before_six_correct_subscriptions(self):
        self.welcome()
        self.assertEqual(self.auth.calls, 1)
        self.assertEqual([(call[1]['type'], call[1]['version']) for call in self.http.calls], list(TYPE_VERSION))
        self.assertTrue(all(call[1]['transport'] == {'method': 'websocket', 'session_id': 'session-A'}
                            for call in self.http.calls))
        self.assertEqual(self.http.calls[0][1]['condition'], {'broadcaster_user_id': CHANNEL,
                                                              'moderator_user_id': CHANNEL})
        self.assertEqual(self.http.calls[3][1]['condition'], {'to_broadcaster_user_id': CHANNEL})
        self.assertTrue(all(call[2]['Client-Id'] == self.auth.client_id and
                            call[2]['Authorization'] == 'Bearer TEST_ONLY' for call in self.http.calls))
        self.assertEqual(self.client.snapshot()['status'], 'connected')

    def test_failed_subscription_and_missing_scope_are_not_connected(self):
        self.http.fail['channel.cheer'] = 403
        self.welcome()
        self.assertEqual(self.client.snapshot()['status'], 'degraded')
        self.assertEqual(self.client.snapshot()['subscriptions']['cheer'], 'permission_required')
        self.auth.session['scopes'] = ['moderator:read:followers']
        self.client._reset_session()
        self.http.calls.clear()
        self.welcome('session-B')
        self.assertEqual(len(self.http.calls), 2)  # follows and scope-free incoming raids
        self.assertEqual(self.client.snapshot()['subscriptions']['subscription'], 'permission_required')

    def test_notification_validated_and_deduplicated(self):
        self.welcome()
        message = envelope('notification', 'unique-id')
        self.client._accept_frame(message)
        self.client._accept_frame(message)
        self.assertEqual(self.received, [TwitchAlert('follow', CHANNEL, 'Viewer')])
        self.client._accept_frame(envelope('session_keepalive', 'heartbeat'))
        self.client._accept_frame(envelope('notification', 'wrong-channel',
                            event={'user_name': 'Viewer', 'user_id': '7',
                                   'broadcaster_user_id': '99'}))
        self.client._accept_frame(envelope('notification', 'wrong-version', version='99'))
        self.client._accept_frame(envelope('notification', 'wrong-type', typ='channel.chat.message'))
        self.assertEqual(len(self.received), 1)

    def test_wrong_subscription_condition_or_transport_never_dispatches(self):
        self.welcome()
        message = json.loads(envelope('notification', 'cross-channel'))
        message['payload']['subscription']['condition']['broadcaster_user_id'] = '99'
        self.client._accept_frame(json.dumps(message))
        message['payload']['subscription']['condition']['broadcaster_user_id'] = CHANNEL
        message['payload']['subscription']['transport']['session_id'] = 'unrelated'
        self.client._accept_frame(json.dumps(message))
        self.assertEqual(self.received, [])

    def test_bad_frames_and_oversized_input_fail_closed(self):
        self.welcome()
        for bad in ('{broken', '[]', 'x' * 70000, json.dumps({'payload': {}})):
            self.client._accept_frame(bad)
        self.assertEqual(self.received, [])
        self.assertEqual(self.client.snapshot()['status'], 'connected')

    def test_reconnect_url_is_strict_and_handoff_does_not_resubscribe(self):
        self.assertTrue(valid_reconnect_url('wss://eventsub.wss.twitch.tv/ws?token=TEST'))
        for url in ('ws://eventsub.wss.twitch.tv/ws', 'wss://evil.example/ws',
                    'wss://eventsub.wss.twitch.tv.evil.example/ws',
                    'wss://example@eventsub.wss.twitch.tv/ws',
                    'wss://eventsub.wss.twitch.tv/not-ws'):
            self.assertFalse(valid_reconnect_url(url))
        self.welcome()
        self.client._accept_frame(envelope('session_reconnect', 'handoff',
                      reconnect_url='wss://eventsub.wss.twitch.tv/ws?token=TEST'))
        self.assertEqual(self.client.snapshot()['status'], 'reconnecting')
        self.client._accept_frame(envelope('session_welcome', 'next', session='session-B'), handoff=True)
        self.assertEqual(len(self.http.calls), 6)
        self.assertEqual(self.client.snapshot()['status'], 'connected')
        self.assertEqual(self.client.snapshot()['session_id'], 'session-B')
        self.client._accept_frame(envelope('notification', 'old-session', session='session-A'))
        self.assertEqual(self.received, [])

    def test_revocation_marks_only_specific_feature(self):
        self.welcome()
        self.client._accept_frame(envelope('revocation', 'revoked', typ='channel.cheer',
                                            version='1', status='authorization_revoked'))
        self.assertEqual(self.client.snapshot()['subscriptions']['cheer'], 'permission_required')
        self.assertEqual(self.client.snapshot()['subscriptions']['follow'], 'active')
        self.assertEqual(self.client.snapshot()['status'], 'degraded')

    def test_stop_and_offline_auth_do_not_publish(self):
        self.welcome()
        self.client.stop()
        self.client._accept_frame(envelope('notification', 'after-stop'))
        self.assertEqual(self.received, [])
        self.auth.session = None
        self.client._reset_session()
        self.welcome('session-C')
        self.assertEqual(self.client.snapshot()['status'], 'disconnected')

    def test_network_failure_never_calls_pipeline_or_tiktok(self):
        def offline(_url):
            raise OSError('offline')
        client = TwitchEventSub(self.auth, self.http, offline, self.received.append,
                                self.states.append, lambda: self.settings)
        client.start()
        end = time.monotonic() + 3
        while client.snapshot()['status'] == 'connecting' and time.monotonic() < end:
            time.sleep(.01)
        client.stop()
        self.assertEqual(self.received, [])
        self.assertEqual(client.snapshot()['status'], 'disconnected')


if __name__ == '__main__':
    unittest.main()
