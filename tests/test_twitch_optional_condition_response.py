"""Twitch can echo unset optional EventSub condition fields as empty strings."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_reward_eventsub import RewardAwareEventSub
from test_twitch_eventsub import FakeAuth, FakeHTTP, CHANNEL, envelope


OPTIONAL = {
    'channel.raid': ('from_broadcaster_user_id', 'raid'),
    'channel.channel_points_custom_reward_redemption.add': ('reward_id', 'redemption'),
}


class EchoingHTTP(FakeHTTP):
    def __init__(self, optional_value=''):
        super().__init__()
        self.optional_value = optional_value

    def post_json(self, url, body, headers, timeout=10):
        result = super().post_json(url, body, headers, timeout)
        if body['type'] in OPTIONAL:
            optional_key, _ = OPTIONAL[body['type']]
            result['data'][0]['condition'] = {**body['condition'], optional_key: self.optional_value}
        return result


class RewardHTTP:
    def get_json(self, url, headers, timeout=10):
        return {'data': []}


class OptionalConditionTests(unittest.TestCase):
    def make_service(self, optional_value=''):
        received = []
        service = RewardAwareEventSub(FakeAuth(), EchoingHTTP(optional_value),
            lambda url: None, received.append, lambda snap: None,
            lambda: {'twitch_enabled_rewards': {CHANNEL: []}}, reward_http=RewardHTTP())
        service._ensure_identity()
        service._subscribe('session-A')
        return service, received

    def test_blank_optional_response_fields_are_accepted_for_both_types(self):
        service, _ = self.make_service()
        self.assertEqual(service.snapshot()['subscriptions']['raid'], 'active')
        self.assertEqual(service.snapshot()['subscriptions']['redemption'], 'active')

    def test_nonempty_unrequested_condition_cannot_enable_a_subscription(self):
        service, _ = self.make_service('different-channel-or-reward')
        self.assertNotEqual(service.snapshot()['subscriptions']['raid'], 'active')
        self.assertNotEqual(service.snapshot()['subscriptions']['redemption'], 'active')

    def test_notification_blank_optional_condition_accepts_only_current_incoming_raid(self):
        service, received = self.make_service()
        msg = json.loads(envelope('notification', 'raid-1', typ='channel.raid', version='1',
             event={'to_broadcaster_user_id': CHANNEL, 'from_broadcaster_user_id': '7',
                    'from_broadcaster_user_name': 'Visitor', 'viewers': 5}))
        msg['payload']['subscription']['condition']['from_broadcaster_user_id'] = ''
        service._accept_frame(json.dumps(msg))
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0].event_name, 'raid')
        msg['metadata']['message_id'] = 'raid-2'
        msg['payload']['subscription']['condition']['from_broadcaster_user_id'] = '99'
        service._accept_frame(json.dumps(msg))
        self.assertEqual(len(received), 1)


if __name__ == '__main__':
    unittest.main()
