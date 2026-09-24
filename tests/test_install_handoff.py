"""A cached EXE is never executed without a fresh integrity check."""
import hashlib
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from update_client import Release, UpdateRejected
from install_handoff import prepare_install, launch_installer

class InstallHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.updates = Path(self.temp.name)
        self.content = b'expected verified fixture'
        self.release = Release('4.49.1', 'Raphael-Setup-4.49.1.exe', 'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.49.1/Raphael-Setup-4.49.1.exe', len(self.content), hashlib.sha256(self.content).hexdigest())
        self.path = self.updates / self.release.name
        self.path.write_bytes(self.content)

    def test_prepare_accepts_matching_expected_file(self):
        self.assertEqual(prepare_install(self.release, self.path, self.updates), self.path.resolve())

    def test_prepare_rejects_modified_file(self):
        self.path.write_bytes(b'tampered')
        with self.assertRaises(UpdateRejected): prepare_install(self.release, self.path, self.updates)

    def test_prepare_rejects_path_outside_cache(self):
        with tempfile.TemporaryDirectory() as elsewhere:
            target = Path(elsewhere) / self.release.name
            target.write_bytes(self.content)
            with self.assertRaises(UpdateRejected): prepare_install(self.release, target, self.updates)

    def test_prepare_rejects_symlink(self):
        other = self.updates / 'other.exe'
        self.path.rename(other)
        try: self.path.symlink_to(other)
        except OSError: self.skipTest('Symlinks not supported')
        with self.assertRaises(UpdateRejected): prepare_install(self.release, self.path, self.updates)

    def test_launch_uses_direct_process_only_on_windows(self):
        with patch('install_handoff.os.name', 'nt'), patch('install_handoff.subprocess.Popen') as launch:
            launch_installer(self.path)
            launch.assert_called_once()
            self.assertEqual(launch.call_args.args[0], [str(self.path)])
            self.assertFalse(launch.call_args.kwargs['shell'])

    def test_launch_refuses_other_platforms(self):
        with patch('install_handoff.os.name', 'posix'):
            with self.assertRaises(UpdateRejected): launch_installer(self.path)

if __name__ == '__main__': unittest.main()
