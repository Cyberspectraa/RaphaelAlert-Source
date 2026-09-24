"""An idle, connected Twitch socket must not postpone periodic OAuth validation."""
from __future__ import annotations

import time
import unittest
from unittest.mock import patch

import twitch_eventsub
from test_twitch_eventsub import envelope
from test_twitch_eventsub_worker import WorkerLifecycleTests, await_condition


class IdleValidationTests(WorkerLifecycleTests):
    def test_idle_connected_socket_revalidates_without_inbound_frames(self):
        with patch.object(twitch_eventsub, '_VALIDATE_SECONDS', 0.15):
            self.service.start()
            self.assertTrue(await_condition(lambda: len(self.sockets) == 1))
            self.sockets[0].frames.put(envelope('session_welcome', 'welcome'))
            self.assertTrue(await_condition(lambda: self.service.snapshot()['status'] == 'connected'))
            self.assertTrue(await_condition(lambda: self.auth.calls >= 2, seconds=1.5),
                            'No notifications must not block scheduled token revalidation')
            self.assertEqual(self.service.snapshot()['status'], 'connected')
            self.assertEqual(len(self.http.calls), 6)  # validation is not re-subscription


if __name__ == '__main__':
    unittest.main()
