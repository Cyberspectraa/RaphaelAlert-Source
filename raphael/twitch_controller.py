"""App-side Twitch state and nonblocking UI actions for Raphael.

No network operation is run on the Tk owner thread. Worker threads never call
Tk or the existing TikFinity connector. Only a verified TwitchAlert may enter
Raphael's existing queue. All UI data is nonsecret, and tokens stay with auth.
"""
from __future__ import annotations

import queue
import threading
import webbrowser

from twitch_events import TwitchAlert
from twitch_rewards import selected_reward_ids, set_reward_enabled

_CATEGORIES = frozenset(('follow', 'subscription', 'gift_subscription', 'raid',
                         'cheer', 'redemption'))
_SCOPES = ('moderator:read:followers', 'channel:read:subscriptions',
           'bits:read', 'channel:read:redemptions')
_REQUIRED_WHEN_REWARDS_OFF = ('follow', 'subscription', 'gift_subscription',
                              'raid', 'cheer')


class TwitchController:
    def __init__(self, root, settings_provider, persist, auth, service_factory,
                 enqueue_twitch, *, on_status=None, browser_open=None):
        self.root = root
        self.settings_provider = settings_provider
        self.persist = persist
        self.auth = auth
        self.enqueue_twitch = enqueue_twitch
        self.on_status = on_status or (lambda _snapshot: None)
        self.browser_open = browser_open if browser_open is not None else webbrowser.open
        self._lock = threading.RLock()
        self._ui_jobs = queue.SimpleQueue()
        self._stopped = False
        self._login_busy = False
        self._cancel = threading.Event()
        self._status = 'disconnected' if self.auth.client_id else 'not_configured'
        self._account = ''
        self._broadcaster_id = ''
        self._code = ''
        self._error = ''
        self._rewards = []
        self._rewards_available = False
        self._service_status = {}
        self.view = None
        self.service = service_factory(self._publish, self._eventsub_status,
                                       self.settings_provider)
        # Schedule exclusively from the creating/UI thread. Worker threads only
        # put callbacks in _ui_jobs, avoiding Tk calls during shutdown.
        self.root.after(100, self._drain_ui)

    def bind_view(self, view):
        self.view = view
        self._notify()

    def snapshot(self):
        with self._lock:
            status = self._status
            account, broadcaster = self._account, self._broadcaster_id
            code, error = self._code, self._error
            rewards, available = [dict(r) for r in self._rewards], self._rewards_available
            subs = dict(self._service_status.get('subscriptions', {}))
            session_id = self._service_status.get('session_id', '')
        try:
            settings = self.settings_provider()
        except Exception:
            settings = {}
        if not isinstance(settings, dict):
            settings = {}
        # The worker reports every EventSub capability, including optional
        # redemptions, so retain its individual read-only statuses. For the
        # overall badge only, a disabled/unavailable reward feature must not
        # hide an otherwise healthy live session with all five other types
        # ACTIVE. Do not claim connected if authentication/socket is missing,
        # another type failed, or the owner enables reward alerts.
        if (status == 'degraded' and bool(session_id)
                and settings.get('twitch_enabled_redemption') is not True
                and subs.get('redemption') not in ('active', 'inactive')
                and all(subs.get(category) == 'active'
                        for category in _REQUIRED_WHEN_REWARDS_OFF)):
            status = 'connected'
        return {'status': status, 'account': account, 'broadcaster_id': broadcaster,
                'login_code': code, 'error': error,
                'enabled_categories': {category: settings.get('twitch_enabled_' + category) is True
                                       for category in _CATEGORIES},
                'enabled_rewards': sorted(selected_reward_ids(settings, broadcaster)),
                'rewards': rewards, 'rewards_available': available,
                'subscription_status': subs}

    def _notify(self):
        if self._stopped:
            return
        snapshot = self.snapshot()
        if self.view is not None:
            try:
                self.view.render(snapshot)
            except Exception:
                pass
        try:
            self.on_status(snapshot)
        except Exception:
            pass

    def on_ui(self, callback):
        with self._lock:
            if self._stopped:
                return
            self._ui_jobs.put(callback)

    def _drain_ui(self):
        if self._stopped:
            return
        for _ in range(100):
            try:
                callback = self._ui_jobs.get_nowait()
            except queue.Empty:
                break
            if self._stopped:
                return
            try:
                callback()
            except Exception:
                pass
        if not self._stopped:
            try:
                self.root.after(100, self._drain_ui)
            except Exception:
                self._stopped = True

    def _change(self, *, status=None, account=None, broadcaster=None,
                code=None, error=None, rewards=None, available=None):
        with self._lock:
            if self._stopped:
                return
            if status is not None: self._status = status
            if account is not None: self._account = account
            if broadcaster is not None: self._broadcaster_id = broadcaster
            if code is not None: self._code = code
            if error is not None: self._error = error
            if rewards is not None: self._rewards = [dict(r) for r in rewards]
            if available is not None: self._rewards_available = bool(available)
        self.on_ui(self._notify)

    def _spawn(self, name, func):
        if self._stopped:
            return
        threading.Thread(target=func, daemon=True, name='Raphael-Twitch-' + name).start()

    def _publish(self, alert):
        if self._stopped or not isinstance(alert, TwitchAlert):
            return False
        return bool(self.enqueue_twitch(alert))

    def _eventsub_status(self, snapshot):
        if self._stopped or not hasattr(snapshot, 'get'):
            return
        status = snapshot.get('status', 'disconnected')
        session = snapshot.get('session_id')
        subscriptions = snapshot.get('subscriptions', {})
        if status == 'connected' and (not session or not subscriptions or
                                      not all(value == 'active' for value in subscriptions.values())):
            status = 'degraded' if session else 'disconnected'
        if status not in ('disconnected', 'connecting', 'reconnecting', 'connected', 'degraded'):
            status = 'disconnected'
        broadcaster = snapshot.get('broadcaster_id', '')
        if not isinstance(broadcaster, str) or not broadcaster.isdigit():
            broadcaster = ''
        with self._lock:
            if self._stopped:
                return
            self._service_status = {'session_id': session if isinstance(session, str) else '',
                                    'subscriptions': dict(subscriptions)
                                    if hasattr(subscriptions, 'items') else {}}
            self._status = status
            if broadcaster and broadcaster != self._broadcaster_id:
                self._broadcaster_id = broadcaster
                self._rewards_available = False
                self._rewards.clear()
            if status == 'disconnected':
                self._rewards_available = False
                self._rewards.clear()
        self.on_ui(self._notify)

    def begin_login(self):
        with self._lock:
            if self._stopped or self._login_busy or not self.auth.client_id:
                if not self.auth.client_id:
                    self._change(status='not_configured', error='missing_client_id')
                return
            self._login_busy = True
            self._cancel = threading.Event()
            cancelled = self._cancel
        self._change(status='connecting', code='', error='')

        def run():
            try:
                flow = self.auth.begin_device_flow(_SCOPES)
                if cancelled.is_set() or self._stopped:
                    return
                self._change(status='pending', code=flow.get('user_code', ''))
                # The auth layer has validated Twitch's HTTPS activation origin
                # and path. Preserve its public-client/device-code query params:
                # opening the bare /activate page can reject a valid user code.
                self.browser_open(flow['verification_uri'])
                identity = self.auth.poll_device_flow(flow, cancelled)
                if not identity or cancelled.is_set() or self._stopped:
                    return
                self._change(status='connecting', account=identity.get('login', ''),
                             broadcaster=identity.get('broadcaster_id', ''), code='')
                self.service.start()
            except Exception as exc:
                self._change(status='disconnected', error=getattr(exc, 'code', 'authorization_failed'), code='')
            finally:
                with self._lock:
                    self._login_busy = False
                if cancelled.is_set() and not self._stopped:
                    self._change(status='disconnected', code='')

        self._spawn('Login', run)

    def cancel_login(self):
        self._cancel.set()
        self._change(status='disconnected', code='')

    def reconnect(self):
        if self._stopped or not self.auth.client_id:
            return
        self._change(status='connecting', code='', error='')
        def run():
            try:
                identity = self.auth.validate_or_refresh()
                if not identity or self._stopped:
                    self._change(status='disconnected', error='authentication_required')
                    return
                self._change(account=identity.get('login', ''),
                             broadcaster=identity.get('broadcaster_id', ''))
                self.service.reconnect()
            except Exception as exc:
                self._change(status='disconnected', error=getattr(exc, 'code', 'network_error'))
        self._spawn('Reconnect', run)

    def disconnect(self):
        if self._stopped:
            return
        self._cancel.set()
        self._change(status='disconnected', account='', broadcaster='',
                     code='', rewards=[], available=False)
        def run():
            try:
                self.service.stop()
                self.auth.disconnect()
            except Exception:
                self._change(status='disconnected', error='storage_failure')
        self._spawn('Disconnect', run)

    def refresh_rewards(self):
        if self._stopped:
            return
        with self._lock:
            self._rewards_available = False
        def run():
            try:
                rewards = self.service.refresh_rewards()
                if not isinstance(rewards, list):
                    rewards = []
                with self._lock:
                    broadcaster = self._broadcaster_id
                ids = self.service.verified_reward_ids(broadcaster)
                self._change(rewards=rewards,
                             available=bool(broadcaster) and isinstance(ids, (set, frozenset)))
            except Exception:
                self._change(rewards=[], available=False, error='reward_list_unavailable')
        self._spawn('Rewards', run)

    def set_category(self, category, enabled):
        if self._stopped or category not in _CATEGORIES or type(enabled) is not bool:
            return False
        settings = self.settings_provider()
        if not isinstance(settings, dict):
            return False
        key = 'twitch_enabled_' + category
        prior = settings.get(key)
        settings[key] = enabled
        try:
            self.persist(settings)
        except Exception:
            settings[key] = prior
            self._notify()
            return False
        self._notify()
        return True

    def set_reward(self, reward_id, enabled):
        if self._stopped:
            return False
        with self._lock:
            broadcaster = self._broadcaster_id
            available = self._rewards_available
        if not available:
            return False
        settings = self.settings_provider()
        if not isinstance(settings, dict):
            return False
        old = dict(settings.get('twitch_enabled_rewards', {}))
        if not set_reward_enabled(settings, broadcaster, reward_id, enabled,
                available_ids=self.service.verified_reward_ids(broadcaster),
                verified_broadcaster_id=broadcaster):
            return False
        try:
            self.persist(settings)
        except Exception:
            settings['twitch_enabled_rewards'] = old
            self._notify()
            return False
        self._notify()
        return True

    def test_category(self, category):
        if self._stopped or category not in _CATEGORIES:
            return False
        settings = self.settings_provider()
        if not isinstance(settings, dict) or settings.get('twitch_enabled_' + category) is not True:
            return False
        with self._lock:
            broadcaster = self._broadcaster_id or '0'
            rewards = [dict(r) for r in self._rewards]
            available = self._rewards_available
        options = [r for r in rewards if r.get('is_enabled') is True and
                   r.get('id') in selected_reward_ids(settings, broadcaster)] if available else []
        if category == 'redemption' and not options:
            return False
        chosen = options[0] if options else {}
        alert = TwitchAlert(category, broadcaster, 'Test viewer',
                            count=5 if category in ('raid', 'gift_subscription', 'cheer') else 1,
                            reward_id=chosen.get('id', ''),
                            reward_title=chosen.get('title', ''))
        return bool(self.enqueue_twitch(alert, test=True))

    def shutdown(self):
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
            self._cancel.set()
            self.view = None
        try:
            self.service.stop()
        except Exception:
            pass
