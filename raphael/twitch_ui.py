"""Dedicated Twitch controls for Raphael's existing Tk/ttk notebook.

This view only invokes controller callbacks on the Tk thread. The controller
owns background authorisation, HTTP/EventSub, persistence and playback. No
OAuth tokens, raw Twitch frames or viewer input enter a displayed widget.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

_CATEGORIES = (
    ('follow', 'Follows'),
    ('subscription', 'Subscriptions'),
    ('gift_subscription', 'Gifted subscriptions'),
    ('raid', 'Incoming raids'),
    ('cheer', 'Cheers / Bits'),
    ('redemption', 'Selected channel point rewards'),
)


class TwitchTab(ttk.Frame):
    """Small, passive view. All controller methods must return without blocking Tk."""

    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.status_var = tk.StringVar(master=self, value='Twitch: disconnected')
        self.code_var = tk.StringVar(master=self, value='')
        self.category_vars = {}
        self.category_buttons = {}
        self.reward_vars = {}
        self.reward_buttons = {}

        account = ttk.LabelFrame(self, text='Twitch account', padding=10)
        account.pack(fill='x', pady=(0, 10))
        ttk.Label(account, textvariable=self.status_var).pack(anchor='w', pady=(0, 6))
        ttk.Label(account, textvariable=self.code_var, wraplength=640).pack(anchor='w')
        account_buttons = ttk.Frame(account)
        account_buttons.pack(anchor='w', pady=(8, 0))
        self.login_button = ttk.Button(account_buttons, text='Sign in with Twitch',
                                       command=self.controller.begin_login)
        self.login_button.pack(side='left', padx=(0, 7))
        self.cancel_button = ttk.Button(account_buttons, text='Cancel sign-in',
                                        command=self.controller.cancel_login)
        self.cancel_button.pack(side='left', padx=(0, 7))
        self.disconnect_button = ttk.Button(account_buttons, text='Disconnect',
                                            command=self.controller.disconnect)
        self.disconnect_button.pack(side='left', padx=(0, 7))
        self.reconnect_button = ttk.Button(account_buttons, text='Reconnect',
                                           command=self.controller.reconnect)
        self.reconnect_button.pack(side='left')

        alert_frame = ttk.LabelFrame(self, text='Twitch alert types', padding=10)
        alert_frame.pack(fill='x', pady=(0, 10))
        for category, label in _CATEGORIES:
            var = tk.BooleanVar(master=self, value=False)
            button = ttk.Checkbutton(
                alert_frame, text=label, variable=var,
                command=lambda name=category, selection=var: self.controller.set_category(
                    name, bool(selection.get())))
            button.pack(anchor='w')
            self.category_vars[category] = var
            self.category_buttons[category] = button

        rewards_frame = ttk.LabelFrame(self, text='Channel point rewards', padding=10)
        rewards_frame.pack(fill='x', pady=(0, 10))
        ttk.Label(rewards_frame,
                  text='Only rewards you explicitly select will be announced. Viewer messages are never read.').pack(anchor='w')
        self.refresh_button = ttk.Button(rewards_frame, text='Refresh rewards',
                                          command=self.controller.refresh_rewards)
        self.refresh_button.pack(anchor='w', pady=(6, 5))
        self.reward_list = ttk.Frame(rewards_frame)
        self.reward_list.pack(fill='x')

        tests = ttk.LabelFrame(self, text='Local Twitch alert tests (no Twitch activity)', padding=10)
        tests.pack(fill='x')
        self.test_buttons = {}
        for category, label in _CATEGORIES:
            button = ttk.Button(tests, text='Test ' + label,
                                command=lambda name=category: self.controller.test_category(name))
            button.pack(side='left', padx=(0, 5), pady=3)
            self.test_buttons[category] = button

        self.render(self.controller.snapshot())

    def render(self, snapshot):
        """Controller must call from Tk's owner thread, after applying lifecycle checks."""
        if not isinstance(snapshot, dict):
            return
        status = snapshot.get('status', 'disconnected')
        if status not in ('not_configured', 'disconnected', 'connecting', 'connected',
                          'degraded', 'reconnecting', 'pending', 'permission_required'):
            status = 'disconnected'
        account = snapshot.get('account', '')
        account = account[:80] if isinstance(account, str) else ''
        if status == 'not_configured':
            self.status_var.set('Twitch setup needed: register a Twitch developer app and add its public client ID.')
            self.login_button.state(['disabled'])
        else:
            self.status_var.set('Twitch: ' + status + ((' — ' + account) if account else ''))
            self.login_button.state(['!disabled'])
        code = snapshot.get('login_code', '')
        if status == 'pending' and isinstance(code, str) and 0 < len(code) <= 32 and code.isascii():
            self.code_var.set('Open twitch.tv/activate in your browser and enter code: ' + code)
        else:
            self.code_var.set('')

        enabled = snapshot.get('enabled_categories', {})
        enabled = enabled if isinstance(enabled, dict) else {}
        for category, _ in _CATEGORIES:
            self.category_vars[category].set(enabled.get(category) is True)

        for child in self.reward_list.winfo_children():
            child.destroy()
        self.reward_vars.clear()
        self.reward_buttons.clear()
        rewards = snapshot.get('rewards', [])
        selected = snapshot.get('enabled_rewards', [])
        selected = frozenset(selected) if isinstance(selected, (list, tuple, set, frozenset)) else frozenset()
        available = snapshot.get('rewards_available') is True and status in ('connected', 'degraded')
        if not available:
            ttk.Label(self.reward_list, text='Sign in and refresh your rewards to enable selection.').pack(anchor='w')
            return
        if not isinstance(rewards, list) or not rewards:
            ttk.Label(self.reward_list, text='No available custom rewards were returned.').pack(anchor='w')
            return
        for item in rewards[:50]:
            if not isinstance(item, dict):
                continue
            reward_id, title = item.get('id'), item.get('title')
            if (not isinstance(reward_id, str) or not 0 < len(reward_id) <= 128 or
                    not isinstance(title, str) or not 0 < len(title) <= 120):
                continue
            var = tk.BooleanVar(master=self, value=reward_id in selected)
            button = ttk.Checkbutton(self.reward_list, text=title, variable=var,
                command=lambda ident=reward_id, selection=var: self.controller.set_reward(
                    ident, bool(selection.get())))
            button.pack(anchor='w')
            if item.get('is_enabled') is not True:
                button.state(['disabled'])
            self.reward_vars[reward_id] = var
            self.reward_buttons[reward_id] = button
