"""Offline EventSub conversion fixtures: never use a real Twitch account."""
import sys
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_events import TwitchAlert, normalise_event, compose_twitch

BROADCASTER = '42'
REWARD_TYPE = 'channel.channel_points_custom_reward_redemption.add'


def event(kind, **changes):
    base = {'broadcaster_user_id': BROADCASTER, 'user_id': '7',
            'user_name': 'FriendlyViewer'}
    if kind == 'channel.raid':
        base = {'to_broadcaster_user_id': BROADCASTER,
                'from_broadcaster_user_id': '19',
                'from_broadcaster_user_name': 'OtherStreamer', 'viewers': 12}
    elif kind == 'channel.subscribe':
        base['is_gift'] = False
    elif kind == 'channel.subscription.gift':
        base.update(total=5, is_anonymous=False)
    elif kind == 'channel.cheer':
        base.update(bits=250, is_anonymous=False, message='NEVER SPEAK THE CHEER MESSAGE')
    elif kind == REWARD_TYPE:
        base.update(reward={'id': 'reward-1', 'title': 'Hydrate'},
                    user_input='NEVER SPEAK REDEMPTION INPUT')
    return {**base, **changes}


class TwitchEventAdapterTests(unittest.TestCase):
    def convert(self, kind, *, version=None, enabled=frozenset(), **changes):
        return normalise_event(kind, version or ('2' if kind == 'channel.follow' else '1'),
                               event(kind, **changes), BROADCASTER, enabled)

    def test_all_six_supported_types_have_explicit_categories(self):
        expected = {
            'channel.follow': ('follow', 1),
            'channel.subscribe': ('subscription', 1),
            'channel.subscription.gift': ('gift_subscription', 5),
            'channel.raid': ('raid', 12),
            'channel.cheer': ('cheer', 250),
            REWARD_TYPE: ('redemption', 1),
        }
        for kind, (category, count) in expected.items():
            with self.subTest(kind=kind):
                alert = self.convert(kind, enabled={'reward-1'})
                self.assertIsInstance(alert, TwitchAlert)
                self.assertEqual((alert.category, alert.count, alert.broadcaster_id),
                                 (category, count, BROADCASTER))
                self.assertTrue(compose_twitch(alert, {}).strip())

    def test_unknown_version_type_and_malformed_payload_rejected(self):
        for kind in ('channel.follow', 'channel.subscribe', 'channel.cheer',
                     'channel.raid', 'channel.subscription.gift', REWARD_TYPE):
            with self.subTest(kind=kind):
                self.assertIsNone(normalise_event(kind, '99', event(kind), BROADCASTER,
                                                 {'reward-1'}))
        self.assertIsNone(normalise_event('channel.chat.message', '1',
                                         event('channel.follow'), BROADCASTER, set()))
        self.assertIsNone(normalise_event('channel.follow', '2', [], BROADCASTER, set()))
        self.assertIsNone(normalise_event('channel.follow', '2', {}, BROADCASTER, set()))
        self.assertIsNone(normalise_event('channel.follow', '2', event('channel.follow'),
                                         '', set()))

    def test_different_broadcaster_is_rejected_for_all_six_categories(self):
        for kind in ('channel.follow', 'channel.subscribe', 'channel.subscription.gift',
                     'channel.raid', 'channel.cheer', REWARD_TYPE):
            with self.subTest(kind=kind):
                payload = event(kind)
                key = ('to_broadcaster_user_id' if kind == 'channel.raid'
                       else 'broadcaster_user_id')
                payload[key] = 'someone-else'
                self.assertIsNone(normalise_event(kind,
                    '2' if kind == 'channel.follow' else '1', payload, BROADCASTER,
                    {'reward-1'}))

    def test_gift_subscription_recipients_are_not_announced_twice(self):
        self.assertIsNone(self.convert('channel.subscribe', is_gift=True))
        self.assertIsNone(self.convert('channel.subscribe', is_gift='true'))
        alert = self.convert('channel.subscription.gift')
        self.assertEqual(alert.count, 5)
        self.assertIn('5', compose_twitch(alert, {}))
        self.assertNotIn('recipient', compose_twitch(alert, {}).lower())

    def test_incoming_raids_only_and_safe_raid_count(self):
        self.assertIsNone(self.convert('channel.raid', to_broadcaster_user_id='other'))
        self.assertIsNone(self.convert('channel.raid', viewers=0))
        self.assertIsNone(self.convert('channel.raid', viewers=True))
        self.assertIsNone(self.convert('channel.raid', viewers='9000'))
        self.assertIsNone(self.convert('channel.raid', viewers=10**10))
        self.assertIn('OtherStreamer', compose_twitch(self.convert('channel.raid'), {}))

    def test_anonymous_gifts_and_cheers_never_expose_user(self):
        for kind in ('channel.subscription.gift', 'channel.cheer'):
            with self.subTest(kind=kind):
                payload = event(kind, user_name='PRIVATE_CANARY', is_anonymous=True)
                alert = normalise_event(kind, '1', payload, BROADCASTER, set())
                spoken = compose_twitch(alert, {})
                self.assertTrue(alert.anonymous)
                self.assertNotIn('PRIVATE_CANARY', spoken)
                self.assertIn('anonymous', spoken.lower())
                self.assertIsNone(normalise_event(kind, '1', event(kind,
                                  is_anonymous='yes'), BROADCASTER, set()))

    def test_cheer_and_redemption_user_messages_are_never_read(self):
        cheer = self.convert('channel.cheer')
        spoken_cheer = compose_twitch(cheer, {})
        self.assertIn('250', spoken_cheer)
        self.assertNotIn('NEVER SPEAK', spoken_cheer)
        self.assertNotIn('message', vars(cheer))
        reward = self.convert(REWARD_TYPE, enabled={'reward-1'})
        spoken_reward = compose_twitch(reward, {})
        self.assertIn('Hydrate', spoken_reward)
        self.assertNotIn('NEVER SPEAK', spoken_reward)
        self.assertNotIn('user_input', vars(reward))

    def test_rewards_are_disabled_by_default_and_checked_by_stable_id(self):
        self.assertIsNone(self.convert(REWARD_TYPE))
        self.assertIsNone(self.convert(REWARD_TYPE, enabled={'Hydrate'}))
        first = self.convert(REWARD_TYPE, enabled={'reward-1'})
        renamed = self.convert(REWARD_TYPE, enabled={'reward-1'},
                               reward={'id': 'reward-1', 'title': 'Drink Water'})
        self.assertEqual((first.reward_id, renamed.reward_id), ('reward-1', 'reward-1'))
        self.assertIn('Drink Water', compose_twitch(renamed, {}))
        self.assertIsNone(self.convert(REWARD_TYPE, enabled={'reward-1'},
                                       reward={'id': 'reward-2', 'title': 'Hydrate'}))
        self.assertIsNone(self.convert(REWARD_TYPE, enabled={'reward-1'}, reward=[]))

    def test_counts_names_titles_and_identity_are_bounded_and_typed(self):
        for kind, key in (('channel.subscription.gift', 'total'),
                          ('channel.cheer', 'bits'), ('channel.raid', 'viewers')):
            for invalid in (0, -1, 1.0, '50', True, 10**10):
                with self.subTest(kind=kind, invalid=invalid):
                    self.assertIsNone(self.convert(kind, **{key: invalid}))
        self.assertIsNone(self.convert('channel.follow', user_name=None))
        self.assertIsNone(self.convert('channel.follow', user_name='x' * 10000))
        self.assertIsNone(self.convert(REWARD_TYPE, enabled={'reward-1'},
                                       reward={'id': 'reward-1', 'title': 'a' * 10000}))
        self.assertIsNone(self.convert('channel.follow', broadcaster_user_id=42))

    def test_speech_formatter_is_compatible_with_raphael_username_filter(self):
        alert = self.convert('channel.follow', user_name='BadDisplay')
        self.assertEqual(compose_twitch(alert, {}, name_formatter=lambda value, settings:
                                        'Viewer' if value == 'BadDisplay' else value),
                         'Notice. Twitch follow from Viewer.')
        self.assertNotIn('\n', compose_twitch(alert, {}))
        unsafe = self.convert('channel.follow', user_name='NFKC\u200bName\n')
        self.assertIsNotNone(unsafe)
        self.assertNotIn('\u200b', compose_twitch(unsafe, {}))
        self.assertNotIn('\n', compose_twitch(unsafe, {}))

    def test_hyperactive_robot_persona_changes_twitch_wording(self):
        alert = self.convert('channel.raid')
        spoken = compose_twitch(alert, {
            'assistant_persona': 'hyperactive_robot',
            'raphael_personality_mode': 'Balanced',
        })
        self.assertIn('Incoming raid!', spoken)
        self.assertIn('12 viewers', spoken)
        self.assertNotIn('Notice.', spoken)

    def test_alert_is_immutable_and_not_a_raw_event_payload(self):
        alert = self.convert('channel.cheer')
        with self.assertRaises(FrozenInstanceError):
            alert.count = 10
        self.assertNotIn('message', vars(alert))
        self.assertNotIn('access_token', vars(alert))


if __name__ == '__main__': unittest.main()
