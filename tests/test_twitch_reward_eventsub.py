"""Offline test of real EventSub notification to verified reward gate."""
from __future__ import annotations
import json
import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_reward_eventsub import RewardAwareEventSub
from twitch_events import TwitchAlert
from test_twitch_eventsub import FakeAuth, FakeHTTP, envelope
from test_twitch_rewards import FakeRewardHTTP, identity, record


def redemption(message_id='r-1', reward_id='reward-1', *, broadcaster='42'):
    return envelope('notification', message_id,
                    typ='channel.channel_points_custom_reward_redemption.add', version='1',
                    event={'broadcaster_user_id': broadcaster, 'user_id': '7',
                           'user_name': 'Viewer', 'reward': {'id': reward_id, 'title': 'Hydrate'},
                           'user_input': 'DO NOT ANNOUNCE'})


class RewardEventSubTests(unittest.TestCase):
    def setUp(self):
        self.auth = FakeAuth()
        self.http = FakeHTTP()
        self.reward_http = FakeRewardHTTP([record()])
        self.received = []
        self.settings = {'twitch_enabled_rewards': {'42': ['reward-1']},
                         'twitch_enabled_redemption': True}
        self.client = RewardAwareEventSub(self.auth, self.http, lambda url: None,
                    self.received.append, lambda snap: None, lambda: self.settings,
                    reward_http=self.reward_http)

    def welcome(self, session='session-A'):
        self.client._accept_frame(envelope('session_welcome', 'welcome-' + session,
                                            session=session))

    def test_verified_selected_reward_is_announced_but_new_reward_is_off(self):
        self.welcome()
        self.assertEqual(len(self.reward_http.calls), 1)
        self.client._accept_frame(redemption('reward-first'))
        self.client._accept_frame(redemption('reward-new', 'reward-2'))
        self.assertEqual(self.received, [TwitchAlert('redemption', '42', 'Viewer',
                              1, 'reward-1', 'Hydrate')])
        self.assertEqual(self.client.verified_reward_ids('42'), frozenset({'reward-1'}))
        self.assertNotIn('DO NOT ANNOUNCE', repr(self.received))

    def test_missing_reward_or_failed_refresh_stops_delivery_preserving_saved_selection(self):
        self.welcome()
        self.reward_http.items = [record('reward-2', 'New reward')]
        self.client.refresh_rewards()
        self.client._accept_frame(redemption('missing'))
        self.assertFalse(self.received)
        self.reward_http.failure = RuntimeError('403')
        self.assertEqual(self.client.refresh_rewards(), [])
        self.client._accept_frame(redemption('after-failure'))
        self.assertFalse(self.received)
        self.assertEqual(self.settings['twitch_enabled_rewards']['42'], ['reward-1'])
        self.assertEqual(self.client.verified_reward_ids('42'), frozenset())

    def test_wrong_channel_and_disabled_reward_cannot_publish(self):
        self.welcome()
        self.client._accept_frame(redemption('wrong-channel', broadcaster='99'))
        self.settings['twitch_enabled_rewards']['42'] = []
        self.client._accept_frame(redemption('disabled'))
        self.assertFalse(self.received)

    def test_disconnected_and_new_session_require_verification_again(self):
        self.welcome()
        self.client._reset_session()
        self.assertEqual(self.client.verified_reward_ids('42'), frozenset())
        self.reward_http.failure = RuntimeError('offline')
        self.welcome('session-B')
        self.client._accept_frame(redemption('after-reconnect', broadcaster='42'))
        self.assertFalse(self.received)


if __name__ == '__main__':
    unittest.main()
