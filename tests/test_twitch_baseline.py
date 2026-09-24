"""Baseline contracts to preserve while adding Twitch to the existing app.

These are deliberately dependency-free: they must run without a live stream,
Windows SAPI or a Twitch account. More detailed runtime queue tests follow in
the integration stages.
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))
from queue_freshness import stamp_job, stale_job


class ExistingStreamContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_source = (ROOT / "raphael" / "app.py").read_text(encoding="utf-8")
        cls.launcher_source = (ROOT / "raphael" / "launcher.py").read_text(encoding="utf-8")

    def test_original_freshness_and_paid_gift_exemption(self):
        self.assertTrue(stale_job("follow", stamp_job("follow", {}, clock=lambda: 1.0), clock=lambda: 47.0)[0])
        self.assertFalse(stale_job("gift", stamp_job("gift", {}, clock=lambda: 1.0), clock=lambda: 10000.0)[0])
        self.assertFalse(stale_job("gift_batch", stamp_job("gift_batch", {}, clock=lambda: 1.0), clock=lambda: 10000.0)[0])

    def test_existing_tiktok_allow_list_is_explicit(self):
        source = self.app_source
        self.assertIn('APP_NAME = "Raphael TTS"', source)
        self.assertIn('if event_name not in ("follow", "gift", "moderator_join"):', source)
        self.assertIn('reason=not_in_allowed_action_set', source)
        self.assertIn('"announce_moderator_joins": False', source)

    def test_one_bounded_priority_queue_and_existing_batching(self):
        source = self.app_source
        self.assertIn('self.jobs = queue.PriorityQueue(maxsize=int(settings.get("queue_limit", 8)))', source)
        self.assertIn('self.jobs.get_nowait()', source)
        self.assertIn('self.jobs.task_done()', source)
        self.assertIn('self._buffer_follow(data)', source)
        self.assertIn('self._buffer_gift(data)', source)
        self.assertIn('stale_job(event_name, data)', source)
        self.assertIn('class Tikfinity:', source)

    def test_launcher_retains_existing_app_and_opt_in_updater(self):
        source = self.launcher_source
        self.assertIn('class UpdatableRaphaelApp(app.RaphaelApp)', source)
        self.assertIn('download_verified(', source)
        self.assertIn('def install_update(', source)
        self.assertIn('Install update', source)


if __name__ == "__main__":
    unittest.main()
