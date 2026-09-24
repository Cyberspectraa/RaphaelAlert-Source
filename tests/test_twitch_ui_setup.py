"""A missing public Twitch client ID must not masquerade as an offline account."""
from __future__ import annotations
from pathlib import Path
import sys
import tkinter as tk
import unittest
from unittest.mock import Mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_ui import TwitchTab

class SetupTests(unittest.TestCase):
    def test_missing_public_client_id_is_explained_without_broken_login_button(self):
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as exc:
            self.skipTest('Tk display unavailable: ' + str(exc))
        try:
            controller = Mock()
            controller.snapshot.return_value = {
                'status': 'not_configured', 'error': 'missing_client_id',
                'enabled_categories': {}, 'rewards': [], 'enabled_rewards': []}
            tab = TwitchTab(root, controller)
            self.assertIn('client ID', tab.status_var.get())
            self.assertIn('disabled', tab.login_button.state())
            tab.login_button.invoke()
            controller.begin_login.assert_not_called()
            tab.destroy()
        finally:
            root.destroy()
