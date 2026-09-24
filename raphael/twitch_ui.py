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

_SUBSCRIPTION_LABELS = {
    'active': 'Active',
    'inactive': 'Inactive',
    'unavailable': 'Unavailable',
    'permission_required': 'Permission needed',
}


class TwitchTab(ttk.Frame):
    """Small, passive view. All controller methods must return without blocking Tk."""

    def __init__(self, parent, controller):
        super().__init__(parent, style='Panel.TFrame')
        self.controller = controller
        self.status_var = tk.StringVar(master=self, value='Twitch: disconnected')
        self.code_var = tk.StringVar(master=self, value='')
        self.category_vars = {}
        self.category_buttons = {}
        self.reward_vars = {}
        self.reward_buttons = {}
        self.subscription_vars = {}

        account = ttk.LabelFrame(self, text='Twitch account', style='Card.TLabelframe', padding=10)
        account.pack(fill='x', pady=(0, 10))
        ttk.Label(account, textvariable=self.status_var, style='Card.TLabel').pack(anchor='w', pady=(0, 6))
        ttk.Label(account, textvariable=self.code_var, style='Card.TLabel', wraplength=640).pack(anchor='w')
        account_buttons = ttk.Frame(account, style='Card.TFrame')
        account_buttons.pack(anchor='w', pady=(8, 0))
        self.login_button = ttk.Button(account_buttons, text='Sign in with Twitch',
                                       style='Secondary.TButton', command=self.controller.begin_login)
        self.login_button.pack(side='left', padx=(0, 7))
        self.cancel_button = ttk.Button(account_buttons, text='Cancel sign-in',
                                        style='Secondary.TButton', command=self.controller.cancel_login)
        self.cancel_button.pack(side='left', padx=(0, 7))
        self.disconnect_button = ttk.Button(account_buttons, text='Disconnect',
                                            style='Secondary.TButton', command=self.controller.disconnect)
        self.disconnect_button.pack(side='left', padx=(0, 7))
        self.reconnect_button = ttk.Button(account_buttons, text='Reconnect',
                                           style='Secondary.TButton', command=self.controller.reconnect)
        self.reconnect_button.pack(side='left')

        alert_frame = ttk.LabelFrame(self, text='Twitch alert types', style='Card.TLabelframe', padding=10)
        alert_frame.pack(fill='x', pady=(0, 10))
        for category, label in _CATEGORIES:
            var = tk.BooleanVar(master=self, value=False)
            button = ttk.Checkbutton(
                alert_frame, text=label, variable=var, style='TCheckbutton',
                command=lambda name=category, selection=var: self.controller.set_category(
                    name, bool(selection.get())))
            button.pack(anchor='w')
            self.category_vars[category] = var
            self.category_buttons[category] = button

        # Read-only EventSub status. These are existing controller snapshot values,
        # not fresh API requests. Never display unknown raw text or credentials.
        status_frame = ttk.LabelFrame(self, text='Twitch connection diagnostics',
                                      style='Card.TLabelframe', padding=10)
        status_frame.pack(fill='x', pady=(0, 10))
        ttk.Label(status_frame, text='Connection status for each Twitch event (independent of alert checkboxes).',
                  style='CardMuted.TLabel').grid(row=0, column=0, columnspan=3, sticky='w', pady=(0, 5))
        for index, (category, label) in enumerate(_CATEGORIES):
            row, col = divmod(index, 3)
            slot = ttk.Frame(status_frame, style='Card.TFrame')
            slot.grid(row=row + 1, column=col, sticky='w', padx=(0, 20), pady=2)
            ttk.Label(slot, text=label + ': ', style='CardMuted.TLabel').pack(side='left')
            value = tk.StringVar(master=self, value='Not connected')
            ttk.Label(slot, textvariable=value, style='Card.TLabel').pack(side='left')
            self.subscription_vars[category] = value
        for column in range(3):
            status_frame.columnconfigure(column, weight=1)

        rewards_frame = ttk.LabelFrame(self, text='Channel point rewards', style='Card.TLabelframe', padding=10)
        rewards_frame.pack(fill='x', pady=(0, 10))
        ttk.Label(rewards_frame, style='Card.TLabel', wraplength=700,
                  text='Only rewards you explicitly select will be announced. Viewer messages are never read.').pack(anchor='w')
        self.refresh_button = ttk.Button(rewards_frame, text='Refresh rewards',
                                          style='Secondary.TButton', command=self.controller.refresh_rewards)
        self.refresh_button.pack(anchor='w', pady=(6, 5))
        self.reward_list = ttk.Frame(rewards_frame, style='Card.TFrame')
        self.reward_list.pack(fill='x')

        tests = ttk.LabelFrame(self, text='Local Twitch alert tests (no Twitch activity)',
                               style='Card.TLabelframe', padding=10)
        tests.pack(fill='x')
        self.test_buttons = {}
        for index, (category, label) in enumerate(_CATEGORIES):
            button = ttk.Button(tests, text='Test ' + label, style='Secondary.TButton',
                                command=lambda name=category: self.controller.test_category(name))
            button.grid(row=index // 3, column=index % 3, padx=(0, 7), pady=3, sticky='w')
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
            self.code_var.set('Your one-time Twitch activation code (NOT your Client ID): ' + code)
        else:
            self.code_var.set('')

        # The controller gives only subscription categories/states; this layer
        # additionally restricts all displayed values to fixed, nonsecret labels.
        subscriptions = snapshot.get('subscription_status', {})
        subscriptions = subscriptions if isinstance(subscriptions, dict) else {}
        for category, _ in _CATEGORIES:
            if status in ('connected', 'degraded', 'reconnecting'):
                state = subscriptions.get(category)
                label = _SUBSCRIPTION_LABELS.get(state, 'Unknown') if isinstance(state, str) else 'Unknown'
            else:
                label = 'Not connected'
            self.subscription_vars[category].set(label)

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
            ttk.Label(self.reward_list, style='Card.TLabel',
                      text='Sign in and refresh your rewards to enable selection.').pack(anchor='w')
            return
        if not isinstance(rewards, list) or not rewards:
            ttk.Label(self.reward_list, style='Card.TLabel',
                      text='No available custom rewards were returned.').pack(anchor='w')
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
                style='TCheckbutton', command=lambda ident=reward_id, selection=var: self.controller.set_reward(
                    ident, bool(selection.get())))
            button.pack(anchor='w')
            if item.get('is_enabled') is not True:
                button.state(['disabled'])
            self.reward_vars[reward_id] = var
            self.reward_buttons[reward_id] = button
