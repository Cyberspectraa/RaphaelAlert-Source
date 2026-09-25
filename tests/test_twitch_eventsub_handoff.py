"""Twitch's reconnect handoff must keep reading old notifications until new welcome."""
from __future__ import annotations

import unittest
from test_twitch_eventsub import envelope
from test_twitch_eventsub_worker import WorkerLifecycleTests, await_condition


class EventSubHandoffTests(WorkerLifecycleTests):
    def test_old_session_notification_arriving_before_new_welcome_is_delivered(self):
        self.service.start()
        self.assertTrue(await_condition(lambda: len(self.sockets) == 1))
        old = self.sockets[0]
        old.frames.put(envelope('session_welcome', 'welcome'))
        self.assertTrue(await_condition(lambda: len(self.http.calls) == 6))
        old.frames.put(envelope('session_reconnect', 'handoff',
                      reconnect_url='wss://eventsub.wss.twitch.tv/ws?token=FAKE'))
        self.assertTrue(await_condition(lambda: len(self.sockets) == 2))
        old.frames.put(envelope('notification', 'during-handoff'))
        self.assertTrue(await_condition(lambda: len(self.events) == 1, seconds=2),
                        'Old-session events must be processed while the replacement awaits welcome')
        self.sockets[1].frames.put(envelope('session_welcome', 'new-welcome', session='session-B'))
        self.assertTrue(await_condition(lambda: self.service.snapshot()['session_id'] == 'session-B'))
        self.assertEqual(len(self.http.calls), 6)


if __name__ == '__main__':
    unittest.main()
