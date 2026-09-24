"""Run: python -m unittest discover -s tests -v"""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from queue_freshness import STAMP_KEY, stamp_job, stale_job

class QueueFreshnessTests(unittest.TestCase):
    def test_stamp_does_not_mutate_input(self):
        original = {'nickname': 'viewer'}
        stamped = stamp_job('follow', original, clock=lambda: 100.)
        self.assertNotIn(STAMP_KEY, original)
        self.assertEqual(stamped[STAMP_KEY], 100.)

    def test_follow_and_batch_expire_after_45_seconds(self):
        for event in ('follow', 'follow_batch'):
            item = stamp_job(event, {}, clock=lambda: 10.)
            self.assertFalse(stale_job(event, item, clock=lambda: 55.)[0])
            self.assertTrue(stale_job(event, item, clock=lambda: 55.01)[0])

    def test_moderator_expires_after_90_seconds(self):
        item = stamp_job('moderator_join', {}, clock=lambda: 10.)
        self.assertTrue(stale_job('moderator_join', item, clock=lambda: 101.)[0])

    def test_gifts_never_expire(self):
        for event in ('gift', 'gift_batch'):
            item = stamp_job(event, {}, clock=lambda: 1.)
            self.assertFalse(stale_job(event, item, clock=lambda: 100000.)[0])

    def test_diagnostics_tests_and_unstamped_do_not_expire(self):
        for marker in ('_raphael_test', '_raphael_diag_event'):
            item = stamp_job('follow', {marker: True}, clock=lambda: 1.)
            self.assertFalse(stale_job('follow', item, clock=lambda: 1000.)[0])
        self.assertFalse(stale_job('follow', {}, clock=lambda: 1000.)[0])

    def test_malformed_stamp_does_not_crash(self):
        self.assertFalse(stale_job('follow', {STAMP_KEY: 'broken'}, clock=lambda: 100.)[0])
