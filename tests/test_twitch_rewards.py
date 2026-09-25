"""Stage 7 reward contracts. Fake HTTP only: no actual account or reward changes."""
from __future__ import annotations
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_rewards import (RewardCatalog, RewardUnavailable, selected_reward_ids,
                            set_reward_enabled)


class FakeRewardHTTP:
    def __init__(self, items=None, failure=None):
        self.items = list(items or [])
        self.failure = failure
        self.calls = []
    def get_json(self, url, headers, timeout=10):
        self.calls.append((url, dict(headers), timeout))
        if self.failure is not None:
            raise self.failure
        return {'data': list(self.items)}


def record(reward_id='reward-1', title='Hydrate', *, owner='42', enabled=True):
    return {'broadcaster_id': owner, 'id': reward_id, 'title': title,
            'is_enabled': enabled, 'prompt': 'NEVER READ THIS PROMPT'}


def identity(owner='42', scopes=None):
    return {'broadcaster_id': owner, 'access_token': 'SYNTHETIC_TOKEN',
            'client_id': 'public-client', 'scopes':
            ['channel:read:redemptions'] if scopes is None else scopes}


class RewardPreferencesTests(unittest.TestCase):
    def test_default_off_and_accounts_isolated(self):
        self.assertEqual(selected_reward_ids({}, '42'), frozenset())
        prefs = {'twitch_enabled_rewards': {'42': ['reward-1']}}
        self.assertEqual(selected_reward_ids(prefs, '42'), frozenset({'reward-1'}))
        self.assertEqual(selected_reward_ids(prefs, '99'), frozenset())

    def test_selection_requires_current_verified_reward_and_valid_channel(self):
        prefs = {}
        self.assertFalse(set_reward_enabled(prefs, '42', 'reward-1', True, available_ids=set()))
        self.assertFalse(set_reward_enabled(prefs, '99', 'reward-1', True, available_ids={'reward-1'}, verified_broadcaster_id='42'))
        self.assertTrue(set_reward_enabled(prefs, '42', 'reward-1', True,
                                           available_ids={'reward-1'}, verified_broadcaster_id='42'))
        self.assertEqual(selected_reward_ids(prefs, '42'), frozenset({'reward-1'}))
        self.assertTrue(set_reward_enabled(prefs, '42', 'reward-1', False,
                                           available_ids={'reward-1'}, verified_broadcaster_id='42'))
        self.assertEqual(selected_reward_ids(prefs, '42'), frozenset())

    def test_reject_invalid_settings_shapes_and_do_not_enable_unverified_ids(self):
        self.assertEqual(selected_reward_ids({'twitch_enabled_rewards': {'42': 'reward-1'}}, '42'), frozenset())
        self.assertEqual(selected_reward_ids({'twitch_enabled_rewards': {'42': ['reward-1', None, 'bad id']}}, '42'), frozenset({'reward-1'}))
        prefs = {'twitch_enabled_rewards': {'42': ['reward-1']}}
        self.assertFalse(set_reward_enabled(prefs, '42', 'unknown', True,
                                            available_ids={'reward-1'}, verified_broadcaster_id='42'))
        self.assertEqual(selected_reward_ids(prefs, '42'), frozenset({'reward-1'}))


class RewardDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.http = FakeRewardHTTP([record(), record('reward-2', 'Drink water', enabled=False)])
        self.catalog = RewardCatalog(self.http)

    def test_read_only_fetch_uses_exact_authenticated_channel_and_no_manageable_filter(self):
        rewards = self.catalog.refresh(identity())
        self.assertEqual(rewards, [{'id': 'reward-1', 'title': 'Hydrate', 'is_enabled': True},
                                   {'id': 'reward-2', 'title': 'Drink water', 'is_enabled': False}])
        self.assertEqual(len(self.http.calls), 1)
        url, headers, timeout = self.http.calls[0]
        self.assertEqual(url, 'https://api.twitch.tv/helix/channel_points/custom_rewards?broadcaster_id=42')
        self.assertEqual(headers['Client-Id'], 'public-client')
        self.assertEqual(headers['Authorization'], 'Bearer SYNTHETIC_TOKEN')
        self.assertTrue(self.catalog.verified_ids('42') == frozenset({'reward-1'}))
        self.assertEqual(self.catalog.verified_ids('99'), frozenset())
        self.assertNotIn('prompt', repr(rewards))

    def test_title_rename_preserves_id_preference_new_reward_stays_off(self):
        prefs = {'twitch_enabled_rewards': {'42': ['reward-1']}}
        self.catalog.refresh(identity())
        self.http.items = [record(title='Hydrate now'), record('reward-3', 'New')]
        self.catalog.refresh(identity())
        self.assertEqual(selected_reward_ids(prefs, '42') & self.catalog.verified_ids('42'), frozenset({'reward-1'}))
        self.assertNotIn('reward-3', selected_reward_ids(prefs, '42'))

    def test_missing_reward_or_failed_listing_disables_announcements_without_erasing_selection(self):
        prefs = {'twitch_enabled_rewards': {'42': ['reward-1']}}
        self.catalog.refresh(identity())
        self.http.items = [record('reward-2', 'Different')]
        self.catalog.refresh(identity())
        self.assertEqual(selected_reward_ids(prefs, '42') & self.catalog.verified_ids('42'), frozenset())
        self.http.failure = RuntimeError('HTTP 403')
        with self.assertRaises(RewardUnavailable):
            self.catalog.refresh(identity())
        self.assertEqual(self.catalog.verified_ids('42'), frozenset())
        self.assertEqual(selected_reward_ids(prefs, '42'), frozenset({'reward-1'}))

    def test_missing_scope_bad_identity_and_bad_payload_fail_closed(self):
        with self.assertRaises(RewardUnavailable):
            self.catalog.refresh(identity(scopes=[]))
        self.assertFalse(self.http.calls)
        for item in (record(owner='99'), {'id': 'not enough'}, record(title='\u0000bad')):
            self.http.items = [item]
            with self.assertRaises(RewardUnavailable):
                self.catalog.refresh(identity())
            self.assertEqual(self.catalog.verified_ids('42'), frozenset())


if __name__ == '__main__':
    unittest.main()
