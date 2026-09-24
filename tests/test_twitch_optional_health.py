"""An optional unavailable reward feature must not mask five live EventSub connections."""
from __future__ import annotations

import unittest
from test_twitch_controller import ControllerTests


class OptionalTwitchHealthTests(unittest.TestCase):
    def setUp(self):
        fixture = ControllerTests()
        fixture.setUp()
        self.fixture = fixture
        self.controller = fixture.controller
        self.settings = fixture.settings
        self.subscriptions = {
            'follow': 'active', 'subscription': 'active',
            'gift_subscription': 'active', 'raid': 'active',
            'cheer': 'active', 'redemption': 'unavailable',
        }

    def tearDown(self):
        self.fixture.tearDown()

    def notify(self, status='degraded', session='session-A', subs=None):
        self.controller.service.notify({
            'status': status, 'session_id': session,
            'broadcaster_id': '42',
            'subscriptions': dict(self.subscriptions if subs is None else subs),
        })
        self.fixture.pump()
        return self.controller.snapshot()

    def test_disabled_optional_rewards_do_not_mask_five_active_connections(self):
        result = self.notify()
        self.assertEqual(result['status'], 'connected')
        self.assertEqual(result['subscription_status']['redemption'], 'unavailable')
        self.assertEqual(self.fixture.notices[-1]['status'], 'connected')

    def test_enabling_unavailable_rewards_immediately_marks_connection_degraded(self):
        self.notify()
        self.assertTrue(self.controller.set_category('redemption', True))
        self.assertEqual(self.controller.snapshot()['status'], 'degraded')
        self.assertEqual(self.fixture.notices[-1]['status'], 'degraded')
        self.assertTrue(self.controller.set_category('redemption', False))
        self.assertEqual(self.controller.snapshot()['status'], 'connected')

    def test_other_failures_or_missing_socket_never_claim_connected(self):
        for category in ('follow', 'subscription', 'gift_subscription', 'raid', 'cheer'):
            with self.subTest(category=category):
                subs = dict(self.subscriptions)
                subs[category] = 'unavailable'
                self.assertEqual(self.notify(subs=subs)['status'], 'degraded')
        self.assertNotEqual(self.notify(session='')['status'], 'connected')
        self.assertNotEqual(self.notify(status='reconnecting')['status'], 'connected')
        self.assertNotEqual(self.notify(status='disconnected')['status'], 'connected')


if __name__ == '__main__':
    unittest.main()
