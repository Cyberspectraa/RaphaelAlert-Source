"""Exercise EventSub's actual worker loop without network or an account."""
from __future__ import annotations

import json
from pathlib import Path
import queue
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from twitch_eventsub import TwitchEventSub
from test_twitch_eventsub import FakeAuth, FakeHTTP, envelope


class FakeSocket:
    def __init__(self):
        self.frames = queue.Queue()
        self.closed = False
    def settimeout(self, seconds):
        self.timeout = seconds
    def recv(self):
        if self.closed:
            raise OSError('socket closed')
        try:
            item = self.frames.get(timeout=.03)
        except queue.Empty:
            raise TimeoutError('mock receive timeout')
        if isinstance(item, BaseException):
            raise item
        return item
    def close(self):
        self.closed = True
    def send(self, frame):
        raise AssertionError('EventSub must never send application frames')


def await_condition(predicate, seconds=3):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        time.sleep(.01)
    return bool(predicate())


class WorkerLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.auth, self.http, self.events, self.states = FakeAuth(), FakeHTTP(), [], []
        self.sockets = []
        self.urls = []
        self.settings = {'twitch_enabled_rewards': {'42': []}}
        def factory(url):
            sock = FakeSocket()
            self.urls.append(url)
            self.sockets.append(sock)
            return sock
        self.service = TwitchEventSub(self.auth, self.http, factory,
                                      self.events.append, self.states.append,
                                      lambda: self.settings)

    def tearDown(self):
        self.service.stop()

    def test_worker_connects_after_auth_and_receives_notifications(self):
        self.service.start()
        self.assertTrue(await_condition(lambda: len(self.sockets) == 1))
        self.sockets[0].frames.put(envelope('session_welcome', 'welcome'))
        self.assertTrue(await_condition(lambda: self.service.snapshot()['status'] == 'connected'))
        self.sockets[0].frames.put(envelope('notification', 'live-follow'))
        self.assertTrue(await_condition(lambda: len(self.events) == 1))
        self.assertEqual(self.events[0].category, 'follow')
        self.assertEqual(len(self.http.calls), 6)
        self.assertEqual(self.auth.calls, 1)
        self.service.stop()
        self.assertTrue(self.sockets[0].closed)
        self.assertFalse(self.service._worker.is_alive())

    def test_lost_socket_creates_fresh_session_and_resubscribes_once(self):
        self.service.start()
        self.assertTrue(await_condition(lambda: len(self.sockets) == 1))
        self.sockets[0].frames.put(envelope('session_welcome', 'welcome'))
        self.assertTrue(await_condition(lambda: len(self.http.calls) == 6))
        self.sockets[0].frames.put(OSError('disconnected'))
        self.assertTrue(await_condition(lambda: len(self.sockets) == 2, seconds=4))
        self.sockets[1].frames.put(envelope('session_welcome', 'welcome-new', session='session-B'))
        self.assertTrue(await_condition(lambda: len(self.http.calls) == 12))
        self.assertEqual(self.service.snapshot()['session_id'], 'session-B')
        self.assertEqual(self.service.snapshot()['status'], 'connected')

    def test_handoff_keeps_old_socket_until_welcome_without_subscribing_again(self):
        self.service.start()
        self.assertTrue(await_condition(lambda: len(self.sockets) == 1))
        self.sockets[0].frames.put(envelope('session_welcome', 'welcome'))
        self.assertTrue(await_condition(lambda: len(self.http.calls) == 6))
        url = 'wss://eventsub.wss.twitch.tv/ws?token=FAKE'
        self.sockets[0].frames.put(envelope('session_reconnect', 'handoff', reconnect_url=url))
        self.assertTrue(await_condition(lambda: len(self.sockets) == 2))
        self.assertFalse(self.sockets[0].closed)
        self.sockets[1].frames.put(envelope('session_welcome', 'new-welcome', session='session-B'))
        self.assertTrue(await_condition(lambda: self.service.snapshot()['session_id'] == 'session-B'))
        self.assertTrue(await_condition(lambda: self.sockets[0].closed))
        self.assertEqual(len(self.http.calls), 6)
        self.assertEqual(self.urls[1], url)
        self.sockets[1].frames.put(envelope('notification', 'new-follow', session='session-B'))
        self.assertTrue(await_condition(lambda: len(self.events) == 1))

    def test_stop_cancels_socket_reconnect_wait_without_replaying_events(self):
        self.service.start()
        self.assertTrue(await_condition(lambda: len(self.sockets) == 1))
        self.sockets[0].frames.put(envelope('session_welcome', 'welcome'))
        self.assertTrue(await_condition(lambda: len(self.http.calls) == 6))
        self.sockets[0].frames.put(OSError('offline'))
        self.assertTrue(await_condition(lambda: self.service.snapshot()['status'] == 'reconnecting'))
        begun = time.monotonic()
        self.service.stop()
        self.assertLess(time.monotonic() - begun, 1.0)
        self.assertFalse(self.service._worker.is_alive())
        self.assertEqual(self.events, [])


if __name__ == '__main__':
    unittest.main()
