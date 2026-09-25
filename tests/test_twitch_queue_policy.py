"""Stage 5: Twitch uses Raphael's existing queue freshness and permissions."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from queue_freshness import stamp_job, stale_job
from twitch_events import TwitchAlert
from twitch_queue_policy import twitch_event_enabled, twitch_queue_priority


class TwitchQueuePolicyTests(unittest.TestCase):
    def test_routine_twitch_alerts_expire_on_the_existing_shared_queue(self):
        for category in ('follow', 'subscription', 'raid', 'redemption'):
            with self.subTest(category=category):
                job = stamp_job('twitch_' + category, {}, clock=lambda: 1.0)
                self.assertFalse(stale_job('twitch_' + category, job, clock=lambda: 45.0)[0])
                self.assertTrue(stale_job('twitch_' + category, job, clock=lambda: 47.0)[0])

    def test_paid_twitch_acknowledgements_are_not_silently_expired(self):
        for category in ('gift_subscription', 'cheer'):
            with self.subTest(category=category):
                job = stamp_job('twitch_' + category, {}, clock=lambda: 1.0)
                self.assertFalse(stale_job('twitch_' + category, job, clock=lambda: 10000.0)[0])

    def test_synthetic_twitch_alert_exempt_from_freshness(self):
        job = stamp_job('twitch_follow', {'_raphael_test': True}, clock=lambda: 1.0)
        self.assertFalse(stale_job('twitch_follow', job, clock=lambda: 99999.0)[0])

    def test_existing_tiktok_freshness_remains_unchanged(self):
        self.assertTrue(stale_job('follow', stamp_job('follow', {}, clock=lambda: 1.0), clock=lambda: 47.0)[0])
        self.assertFalse(stale_job('gift', stamp_job('gift', {}, clock=lambda: 1.0), clock=lambda: 10000.0)[0])

    def test_all_six_categories_require_explicit_individual_switch(self):
        categories = ('follow', 'subscription', 'gift_subscription', 'raid', 'cheer', 'redemption')
        for category in categories:
            with self.subTest(category=category):
                alert = TwitchAlert(category, '42', 'Viewer')
                self.assertFalse(twitch_event_enabled({}, alert))
                self.assertTrue(twitch_event_enabled({'twitch_enabled_' + category: True}, alert)
                                if category != 'redemption' else
                                not twitch_event_enabled({'twitch_enabled_redemption': True}, alert))
                self.assertFalse(twitch_event_enabled({'twitch_enabled_' + category: 1}, alert))
                self.assertFalse(twitch_event_enabled({'twitch_enabled_' + category: False}, alert))

    def test_redemption_requires_account_scoped_reward_id(self):
        alert = TwitchAlert('redemption', '42', 'Viewer', reward_id='reward-A', reward_title='Hydrate')
        settings = {'twitch_enabled_redemption': True,
                    'twitch_enabled_rewards': {'42': ['reward-A'], '99': ['reward-B']}}
        self.assertTrue(twitch_event_enabled(settings, alert))
        self.assertFalse(twitch_event_enabled({**settings, 'twitch_enabled_rewards': {'99': ['reward-A']}}, alert))
        self.assertFalse(twitch_event_enabled({**settings, 'twitch_enabled_rewards': {'42': ['reward-B']}}, alert))
        self.assertFalse(twitch_event_enabled({**settings, 'twitch_enabled_rewards': {'42': 'reward-A'}}, alert))
        self.assertFalse(twitch_event_enabled({**settings, 'twitch_enabled_redemption': False}, alert))

    def test_twitch_paid_priority_matches_gifts_and_follow_matches_follows(self):
        self.assertEqual(twitch_queue_priority('gift_subscription'), 10)
        self.assertEqual(twitch_queue_priority('cheer'), 10)
        self.assertEqual(twitch_queue_priority('follow'), 20)
        self.assertEqual(twitch_queue_priority('subscription'), 20)
        self.assertEqual(twitch_queue_priority('raid'), 20)
        self.assertEqual(twitch_queue_priority('redemption'), 20)
        with self.assertRaises(ValueError): twitch_queue_priority('chat')

    def test_permission_rechecks_category_after_enqueue(self):
        alert = TwitchAlert('follow', '42', 'Viewer')
        settings = {'twitch_enabled_follow': True}
        self.assertTrue(twitch_event_enabled(settings, alert))
        settings['twitch_enabled_follow'] = False
        self.assertFalse(twitch_event_enabled(settings, alert))


if __name__ == '__main__': unittest.main()
