"""Updater state must never offer an unverified installer."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from update_flow import UpdateFlow

class UpdateFlowTests(unittest.TestCase):
    def test_no_release_and_failure_leave_no_install_button(self):
        flow = UpdateFlow()
        self.assertTrue(flow.begin())
        self.assertEqual(flow.state, 'checking')
        flow.reset()
        self.assertEqual(flow.state, 'idle')
        self.assertIsNone(flow.ready_path)
        self.assertTrue(flow.begin())
        flow.fail('network error')
        self.assertEqual(flow.state, 'error')
        self.assertIsNone(flow.ready_path)

    def test_only_verified_download_sets_ready(self):
        flow = UpdateFlow()
        self.assertTrue(flow.begin())
        self.assertFalse(flow.begin())
        flow.start_download()
        self.assertFalse(flow.begin())
        self.assertIsNone(flow.ready_path)
        path = Path('Raphael-Setup-4.49.1.exe')
        flow.set_ready('4.49.1', path)
        self.assertEqual(flow.state, 'ready')
        self.assertEqual(flow.ready_path, path)
        self.assertEqual(flow.ready_version, '4.49.1')
        self.assertTrue(flow.begin())
        self.assertIsNone(flow.ready_path)

    def test_cancellation_clears_ready_state(self):
        flow = UpdateFlow()
        flow.begin()
        flow.start_download()
        flow.reset()
        self.assertEqual(flow.state, 'idle')
        self.assertIsNone(flow.ready_path)

if __name__ == '__main__': unittest.main()
