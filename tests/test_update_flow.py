"""Pure update-state transitions independent of Tk and networking."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from update_client import Release
from update_flow import UpdateFlow

class UpdateFlowTests(unittest.TestCase):
    def setUp(self):
        self.flow = UpdateFlow()
        self.release = Release('4.49.1', 'Raphael-Setup-4.49.1.exe', 'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.49.1/Raphael-Setup-4.49.1.exe', 4, '0'*64)

    def test_busy_checks_cannot_overlap(self):
        self.assertTrue(self.flow.begin())
        self.assertFalse(self.flow.begin())
        self.flow.start_download()
        self.assertFalse(self.flow.begin())

    def test_only_completed_verified_download_is_ready(self):
        self.flow.begin()
        self.flow.start_download()
        self.assertFalse(self.flow.can_install)
        self.flow.set_ready(self.release, Path('update.exe'))
        self.assertTrue(self.flow.can_install)
        self.assertEqual(self.flow.release, self.release)

    def test_failure_and_no_newer_release_clear_ready(self):
        self.flow.begin()
        self.flow.start_download()
        self.flow.set_ready(self.release, Path('update.exe'))
        self.flow.fail('network error')
        self.assertFalse(self.flow.can_install)
        self.assertEqual(self.flow.status, 'error')
        self.assertTrue(self.flow.begin())
        self.flow.reset()
        self.assertEqual(self.flow.status, 'idle')
        self.assertFalse(self.flow.can_install)

    def test_ready_state_rechecks_without_duplicate_download(self):
        self.flow.begin()
        self.flow.start_download()
        self.flow.set_ready(self.release, Path('update.exe'))
        self.assertTrue(self.flow.begin())
        self.assertFalse(self.flow.can_install)
        self.assertFalse(self.flow.begin())

if __name__ == '__main__': unittest.main()
