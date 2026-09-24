"""Offline UI contracts; only the Tk-specific tests need a display."""
from __future__ import annotations

from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_ui import TwitchTab


class FakeController:
    def __init__(self):
        self.begin_login = Mock()
        self.cancel_login = Mock()
        self.disconnect = Mock()
        self.reconnect = Mock()
        self.refresh_rewards = Mock()
        self.test_category = Mock()
        self.set_category = Mock()
        self.set_reward = Mock()
        self.snapshot = Mock(return_value={
            'status': 'disconnected', 'account': '', 'login_code': '',
            'login_url': '', 'error': '', 'rewards_available': False,
            'rewards': [], 'enabled_rewards': [],
            'enabled_categories': {}, 'subscription_status': {},
        })


class TwitchUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
            cls.root.withdraw()
        except tk.TclError as exc:
            raise unittest.SkipTest('Tk window display unavailable: ' + str(exc))

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'root'):
            cls.root.destroy()

    def setUp(self):
        self.controller = FakeController()
        self.tab = TwitchTab(self.root, self.controller)
        self.tab.pack()

    def tearDown(self):
        self.tab.destroy()

    def test_sign_in_cancel_disconnect_and_reconnect_are_explicit_actions(self):
        self.tab.login_button.invoke()
        self.tab.cancel_button.invoke()
        self.tab.disconnect_button.invoke()
        self.tab.reconnect_button.invoke()
        self.controller.begin_login.assert_called_once_with()
        self.controller.cancel_login.assert_called_once_with()
        self.controller.disconnect.assert_called_once_with()
        self.controller.reconnect.assert_called_once_with()

    def test_six_switches_start_off_and_reach_controller_individually(self):
        categories = ('follow', 'subscription', 'gift_subscription', 'raid', 'cheer', 'redemption')
        self.assertEqual(set(self.tab.category_vars), set(categories))
        for category in categories:
            self.assertFalse(self.tab.category_vars[category].get())
            self.tab.category_vars[category].set(True)
            self.tab.category_buttons[category].invoke()
        self.assertEqual([call.args[0] for call in self.controller.set_category.call_args_list], list(categories))

    def test_reward_choices_represent_verified_catalog_and_preserve_default_off(self):
        self.tab.render({
            **self.controller.snapshot(), 'status': 'connected',
            'rewards_available': True, 'rewards': [
                {'id': 'reward-1', 'title': 'Hydrate', 'is_enabled': True},
                {'id': 'reward-2', 'title': 'Stretch', 'is_enabled': False}],
            'enabled_rewards': [], 'broadcaster_id': '42'})
        self.assertEqual(set(self.tab.reward_vars), {'reward-1', 'reward-2'})
        self.assertFalse(self.tab.reward_vars['reward-1'].get())
        self.assertFalse(self.tab.reward_vars['reward-2'].get())
        self.tab.reward_buttons['reward-1'].invoke()
        self.controller.set_reward.assert_called_once_with('reward-1', True)
        self.assertIn('disabled', self.tab.reward_buttons['reward-2'].state())

    def test_refresh_and_local_tests_do_not_call_network_from_the_view(self):
        self.tab.refresh_button.invoke()
        self.tab.test_buttons['follow'].invoke()
        self.controller.refresh_rewards.assert_called_once_with()
        self.controller.test_category.assert_called_once_with('follow')
        self.controller.begin_login.assert_not_called()

    def test_render_never_displays_raw_authorization_data(self):
        self.tab.render({**self.controller.snapshot(), 'status': 'pending',
                         'login_code': 'VISIBLECODE', 'login_url': 'https://www.twitch.tv/activate',
                         'access_token': 'NEVER_DISPLAY_ACCESS',
                         'device_code': 'NEVER_DISPLAY_DEVICE'})
        self.assertIn('VISIBLECODE', self.tab.code_var.get())
        self.assertNotIn('NEVER_DISPLAY_ACCESS', self.tab.status_var.get() + self.tab.code_var.get())
        self.assertNotIn('NEVER_DISPLAY_DEVICE', self.tab.status_var.get() + self.tab.code_var.get())


if __name__ == '__main__':
    unittest.main()
