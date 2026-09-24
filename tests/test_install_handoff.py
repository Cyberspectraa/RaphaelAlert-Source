"""No installer may launch without a fresh verification and user decision."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from update_client import Release, UpdateRejected
from install_handoff import prepare_install, launch_installer

class InstallerHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.content = b'test-only fixture, not an EXE'
        version = '4.49.1'
        name = f'Raphael-Setup-{version}.exe'
        self.release = Release(version, name, f'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v{version}/{name}', len(self.content), hashlib.sha256(self.content).hexdigest())
        self.path = self.root / name
        self.path.write_bytes(self.content)

    def test_blocks_active_stream_and_unknown_stream_without_confirmation(self):
        with self.assertRaises(UpdateRejected):
            prepare_install(self.release, self.path, self.root, is_stream_active=True)
        with self.assertRaises(UpdateRejected):
            prepare_install(self.release, self.path, self.root, is_stream_active=None)
        self.assertEqual(prepare_install(self.release, self.path, self.root, is_stream_active=None, user_confirmed_unknown=True), self.path)

    def test_refuses_tampered_file_and_wrong_path(self):
        self.path.write_bytes(b'tampered')
        with self.assertRaises(UpdateRejected):
            prepare_install(self.release, self.path, self.root, is_stream_active=False)
        other = self.root / 'other.exe'
        other.write_bytes(self.content)
        with self.assertRaises(UpdateRejected):
            prepare_install(self.release, other, self.root, is_stream_active=False)

    def test_launch_reverifies_and_never_uses_a_shell(self):
        with patch('install_handoff._is_windows', return_value=True), patch('install_handoff.subprocess.Popen') as popen:
            launch_installer(self.release, self.path, self.root, is_stream_active=False)
            popen.assert_called_once()
            args, kwargs = popen.call_args
            self.assertEqual(args[0], [str(self.path)])
            self.assertFalse(kwargs['shell'])
            self.path.write_bytes(b'altered after download')
            with self.assertRaises(UpdateRejected):
                launch_installer(self.release, self.path, self.root, is_stream_active=False)
            self.assertEqual(popen.call_count, 1)

    def test_cannot_run_on_other_platforms(self):
        with patch('install_handoff._is_windows', return_value=False):
            with self.assertRaises(UpdateRejected):
                launch_installer(self.release, self.path, self.root, is_stream_active=False)

if __name__ == '__main__': unittest.main()
