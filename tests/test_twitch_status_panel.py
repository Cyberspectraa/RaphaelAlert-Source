"""Twitch's nonsecret, per-event subscription state must be visible during live tests."""
from __future__ import annotations

from pathlib import Path
import sys
import tkinter as tk
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_ui import TwitchTab


class TwitchStatusPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
            cls.root.withdraw()
        except tk.TclError as exc:
            raise unittest.SkipTest('Tk display unavailable: ' + str(exc))

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'root'):
            cls.root.destroy()

    def test_each_subscription_status_is_visible_without_secrets(self):
        controller = Mock()
        controller.snapshot.return_value = {
            'status': 'degraded', 'account': '', 'login_code': '',
            'rewards_available': False, 'rewards': [], 'enabled_rewards': [],
            'enabled_categories': {},
            'subscription_status': {'follow': 'active', 'subscription': 'unavailable',
                'gift_subscription': 'active', 'raid': 'permission_required',
                'cheer': 'inactive', 'redemption': 'unavailable'},
        }
        tab = TwitchTab(self.root, controller)
        try:
            self.assertEqual(set(tab.subscription_vars), {
                'follow', 'subscription', 'gift_subscription', 'raid', 'cheer', 'redemption'})
            self.assertEqual(tab.subscription_vars['follow'].get(), 'Active')
            self.assertEqual(tab.subscription_vars['subscription'].get(), 'Unavailable')
            self.assertEqual(tab.subscription_vars['raid'].get(), 'Permission needed')
            self.assertEqual(tab.subscription_vars['redemption'].get(), 'Unavailable')
            secret = 'SECRET_ACCESS_TOKEN_NEVER_SHOW'
            tab.render({**controller.snapshot(), 'subscription_status': {
                'follow': secret, 'raid': {'access_token': secret}}})
            self.assertTrue(all(secret not in value.get() for value in tab.subscription_vars.values()))
            self.assertEqual(tab.subscription_vars['follow'].get(), 'Unknown')
        finally:
            tab.destroy()

    def test_disconnected_status_does_not_claim_any_active_subscription(self):
        controller = Mock()
        controller.snapshot.return_value = {
            'status': 'disconnected', 'subscription_status': {'follow': 'active'},
            'enabled_categories': {}, 'rewards': [], 'rewards_available': False,
        }
        tab = TwitchTab(self.root, controller)
        try:
            self.assertEqual(tab.subscription_vars['follow'].get(), 'Not connected')
        finally:
            tab.destroy()


if __name__ == '__main__':
    unittest.main()
