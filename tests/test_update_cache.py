"""Offline behavioral tests for verified reuse and cancelled downloads."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from update_client import Release, UpdateRejected
from update_service import download_verified, verify_cached

class Response(io.BytesIO):
    status = 200
    def __init__(self, payload):
        super().__init__(payload)
    def geturl(self):
        return 'https://release-assets.githubusercontent.com/download/asset'
    def __enter__(self):
        return self
    def __exit__(self, *_):
        self.close()

class Opener:
    def __init__(self, payload):
        self.payload = payload
        self.calls = 0
    def open(self, *_args, **_kwargs):
        self.calls += 1
        return Response(self.payload)

def release_for(payload):
    version = '4.49.1'
    name = f'Raphael-Setup-{version}.exe'
    return Release(version, name,
                   f'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v{version}/{name}',
                   len(payload), hashlib.sha256(payload).hexdigest())

class CachedUpdateTests(unittest.TestCase):
    def test_verifies_existing_cache_without_network(self):
        payload = b'fixture for cache'
        release = release_for(payload)
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / release.name
            destination.write_bytes(payload)
            self.assertTrue(verify_cached(release, destination, Path(tmp)))
            with patch('update_service.build_opener', side_effect=AssertionError('network should not be used')):
                self.assertEqual(download_verified(release, Path(tmp)).resolve(), destination.resolve())

    def test_replaces_corrupted_cache_with_verified_bytes(self):
        payload = b'good fixture'
        release = release_for(payload)
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / release.name
            destination.write_bytes(b'bad content')
            self.assertFalse(verify_cached(release, destination, Path(tmp)))
            opener = Opener(payload)
            with patch('update_service.build_opener', return_value=opener):
                self.assertEqual(download_verified(release, Path(tmp)).resolve(), destination.resolve())
            self.assertEqual(opener.calls, 1)
            self.assertEqual(destination.read_bytes(), payload)
            self.assertEqual(list(Path(tmp).glob('*.part')), [])

    def test_refuses_outside_path_and_symlink(self):
        payload = b'good fixture'
        release = release_for(payload)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / 'outside.exe'
            outside.write_bytes(payload)
            with self.assertRaises(UpdateRejected):
                verify_cached(release, outside, root)
            linked = root / release.name
            try:
                linked.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest('symlink creation unavailable')
            with self.assertRaises(UpdateRejected):
                verify_cached(release, linked, root)

    def test_cancelled_download_never_exposes_installer(self):
        payload = b'good fixture'
        release = release_for(payload)
        with tempfile.TemporaryDirectory() as tmp:
            opener = Opener(payload)
            with patch('update_service.build_opener', return_value=opener):
                with self.assertRaises(UpdateRejected):
                    download_verified(release, Path(tmp), cancel=lambda: True)
            self.assertEqual(list(Path(tmp).glob('*.exe')), [])
            self.assertEqual(list(Path(tmp).glob('*.part')), [])

    def test_bad_redownload_does_not_preserve_corrupted_executable(self):
        payload = b'good fixture'
        release = release_for(payload)
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / release.name
            destination.write_bytes(b'bad content')
            opener = Opener(b'bad content')
            with patch('update_service.build_opener', return_value=opener):
                with self.assertRaises(UpdateRejected):
                    download_verified(release, Path(tmp))
            self.assertFalse(destination.exists())
            self.assertEqual(list(Path(tmp).glob('*.part')), [])

if __name__ == '__main__':
    unittest.main()
