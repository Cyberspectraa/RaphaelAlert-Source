"""Stage 8 controller checks: fake Twitch, fake Tk dispatcher, no browser/network."""
from __future__ import annotations

from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_events import TwitchAlert
from twitch_controller import TwitchController


class FakeRoot:
    def __init__(self):
        self.owner = threading.get_ident()
        self.tasks = []
        self.destroyed = False
    def after(self, delay, callback):
        assert threading.get_ident() == self.owner, 'Tk after() must be scheduled from main thread'
        self.tasks.append(callback)
    def pump(self):
        for callback in self.tasks[:]:
            self.tasks.remove(callback)
            callback()


class FakeAuth:
    client_id = 'public-client'
    def __init__(self):
        self.flow_started = threading.Event()
        self.flow_cancelled = threading.Event()
        self.clear_count = 0
    def begin_device_flow(self, scopes):
        self.flow_started.set()
        return {'verification_uri': 'https://www.twitch.tv/activate',
                'user_code': 'DISPLAY42', 'device_code': 'SECRET_DEVICE',
                'interval': 1, 'expires_in': 120, 'scopes': tuple(scopes)}
    def poll_device_flow(self, flow, cancel):
        if cancel.wait(0.5):
            self.flow_cancelled.set()
            return None
        return {'login': 'owner', 'broadcaster_id': '42', 'access_token': 'SECRET_ACCESS'}
    def validate_or_refresh(self):
        return {'login': 'owner', 'broadcaster_id': '42', 'access_token': 'SECRET_ACCESS'}
    def disconnect(self):
        self.clear_count += 1


class FakeService:
    def __init__(self, publish, notify, settings):
        self.publish = publish
        self.notify = notify
        self.settings = settings
        self.started = 0
        self.stopped = 0
        self.catalog = []
        self.verified = set()
    def start(self):
        self.started += 1
    def stop(self):
        self.stopped += 1
    def reconnect(self):
        self.started += 1
    def refresh_rewards(self):
        return list(self.catalog)
    def verified_reward_ids(self, broadcaster):
        return frozenset(self.verified) if broadcaster == '42' else frozenset()


def until(predicate, timeout=1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate(): return True
        time.sleep(.01)
    return False


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.root = FakeRoot()
        self.settings = {'twitch_enabled_rewards': {}}
        self.persist = Mock()
        self.browser = Mock()
        self.announcements = []
        self.notices = []
        self.auth = FakeAuth()
        self.controller = TwitchController(
            self.root, lambda: self.settings, self.persist, self.auth,
            lambda publish, notify, settings: FakeService(publish, notify, settings),
            lambda alert, test=False: self.announcements.append((alert, test)) or True,
            on_status=self.notices.append, browser_open=self.browser)

    def tearDown(self):
        self.controller.shutdown()

    def pump(self):
        self.root.pump()
        self.root.pump()

    def test_connection_is_not_reported_on_cached_token_alone(self):
        self.controller.reconnect()
        self.assertTrue(until(lambda: self.controller.service.started == 1))
        self.pump()
        self.assertNotEqual(self.controller.snapshot()['status'], 'connected')
        self.controller.service.notify({'status': 'connected', 'session_id': 'session-A',
             'broadcaster_id': '42', 'subscriptions': {'follow': 'active', 'cheer': 'active'}})
        self.pump()
        self.assertEqual(self.controller.snapshot()['status'], 'connected')
        self.controller.service.notify({'status': 'connected', 'session_id': '',
             'broadcaster_id': '42', 'subscriptions': {'follow': 'active'}})
        self.pump()
        self.assertNotEqual(self.controller.snapshot()['status'], 'connected')

    def test_browser_only_after_click_and_cancel_interrupts_pending_poll(self):
        self.assertEqual(self.browser.call_count, 0)
        self.controller.begin_login()
        self.controller.begin_login()  # double click must not create a second auth worker
        self.assertTrue(self.auth.flow_started.wait(1))
        self.assertTrue(
            until(lambda: self.browser.call_count == 1),
            f"safe diagnostic: browser_calls={self.browser.call_count}; "
            f"status={self.controller.snapshot()['status']}; "
            f"error={self.controller.snapshot()['error']}; "
            f"login_busy={self.controller._login_busy}")
        self.pump()
        self.assertIn('DISPLAY42', self.controller.snapshot()['login_code'])
        self.assertNotIn('SECRET_DEVICE', repr(self.controller.snapshot()))
        self.assertNotIn('SECRET_ACCESS', repr(self.controller.snapshot()))
        self.controller.cancel_login()
        self.assertTrue(self.auth.flow_cancelled.wait(1))
        self.pump()
        self.assertNotEqual(self.controller.snapshot()['status'], 'connected')
        self.assertEqual(self.controller.service.started, 0)

    def test_category_persists_and_test_uses_existing_queue_only(self):
        self.assertFalse(self.controller.snapshot()['enabled_categories']['follow'])
        self.controller.set_category('follow', True)
        self.assertTrue(self.settings['twitch_enabled_follow'])
        self.persist.assert_called()
        self.assertTrue(self.controller.test_category('follow'))
        self.assertEqual(len(self.announcements), 1)
        self.assertEqual(self.announcements[0][0].category, 'follow')
        self.assertIs(self.announcements[0][1], True)
        self.assertFalse(self.controller.test_category('unknown'))

    def test_reward_selection_requires_verified_current_account(self):
        self.assertFalse(self.controller.set_reward('reward-1', True))
        self.controller.service.catalog = [{'id': 'reward-1', 'title': 'Hydrate', 'is_enabled': True}]
        self.controller.service.verified = {'reward-1'}
        self.controller.service.notify({'status': 'connected', 'session_id': 'session-A',
             'broadcaster_id': '42', 'subscriptions': {'redemption': 'active'}})
        self.pump()
        self.controller.refresh_rewards()
        self.assertTrue(until(lambda: self.controller.snapshot()['rewards_available']))
        self.pump()
        self.assertTrue(self.controller.set_reward('reward-1', True))
        self.assertEqual(self.settings['twitch_enabled_rewards']['42'], ['reward-1'])
        self.assertFalse(self.controller.set_reward('unverified', True))

    def test_worker_to_ui_callbacks_are_marshaled_and_shutdown_discards_them(self):
        observed = []
        self.controller.on_ui(lambda: observed.append(threading.get_ident()))
        self.pump()
        self.assertEqual(observed, [self.root.owner])
        self.controller.on_ui(lambda: observed.append('AFTER_CLOSE'))
        self.controller.shutdown()
        self.pump()
        self.assertNotIn('AFTER_CLOSE', observed)
        self.assertGreaterEqual(self.controller.service.stopped, 1)


if __name__ == '__main__':
    unittest.main()
