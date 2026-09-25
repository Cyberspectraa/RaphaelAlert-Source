"""Live-owner regression: device activation URL and visible Twitch tab must be usable."""
from pathlib import Path
import gc
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_controller import TwitchController
from twitch_ui import TwitchTab


class Root:
    def after(self, delay, callback):
        return None


class Auth:
    client_id = 'PUBLIC_TEST_ID'
    def __init__(self):
        self.cancelled = threading.Event()
    def begin_device_flow(self, scopes):
        return {'verification_uri': 'https://www.twitch.tv/activate?public=true&device-code=FRESH123',
                'user_code': 'FRESH123'}
    def poll_device_flow(self, flow, cancel):
        cancel.wait(.3)
        self.cancelled.set()
        return None


class Service:
    def stop(self):
        pass


class ActivationURLRegression(unittest.TestCase):
    def test_login_opens_server_verified_activation_url_not_generic_page(self):
        auth = Auth()
        browser = Mock()
        controller = TwitchController(Root(), lambda: {}, lambda _settings: None, auth,
                                      lambda *_args: Service(), lambda _alert, test=False: True,
                                      browser_open=browser)
        try:
            controller.begin_login()
            deadline = time.monotonic() + 2
            while not browser.called and time.monotonic() < deadline:
                time.sleep(.01)
            browser.assert_called_once_with('https://www.twitch.tv/activate?public=true&device-code=FRESH123')
        finally:
            controller.shutdown()


class TwitchTabThemeRegression(unittest.TestCase):
    def test_widgets_use_raphael_dark_panel_and_card_styles(self):
        try:
            root = tk.Tk()
            root.withdraw()
        except tk.TclError as exc:
            raise unittest.SkipTest('Tk display unavailable: ' + str(exc))
        controller = Mock()
        controller.snapshot.return_value = {'status': 'disconnected', 'enabled_categories': {},
             'rewards_available': False, 'rewards': [], 'enabled_rewards': [], 'subscription_status': {}}
        tab = None
        sections = None
        try:
            tab = TwitchTab(root, controller)
            self.assertEqual(tab.cget('style'), 'Panel.TFrame')
            sections = [widget for widget in tab.winfo_children() if isinstance(widget, ttk.LabelFrame)]
            self.assertGreaterEqual(len(sections), 4)
            for section in sections:
                self.assertEqual(section.cget('style'), 'Card.TLabelframe')
            self.assertEqual(tab.login_button.cget('style'), 'Secondary.TButton')
            self.assertEqual(tab.category_buttons['follow'].cget('style'), 'TCheckbutton')
        finally:
            # Tcl variables can be held in Python reference cycles even after
            # destroy(). Collect while still on the Tk owner thread, before
            # the following controller test starts a background login worker.
            if tab is not None:
                tab.destroy()
            root.destroy()
            sections = None
            tab = None
            controller = None
            gc.collect()


if __name__ == '__main__':
    unittest.main()
