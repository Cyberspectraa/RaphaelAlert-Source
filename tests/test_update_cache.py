"""Standalone tests supplementing the original release-download security suite."""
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
    def __init__(self, data):
        super().__init__(data)
        self.status=200
    def geturl(self): return 'https://release-assets.githubusercontent.com/asset'
    def __enter__(self): return self
    def __exit__(self, *_): self.close()
class FakeOpener:
    def __init__(self, response): self.response=response
    def open(self, *_args, **_kwargs): return self.response

def fixture(content):
    version='4.49.1'; name=f'Raphael-Setup-{version}.exe'
    return Release(version,name,f'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v{version}/{name}',len(content),hashlib.sha256(content).hexdigest())

class VerifiedCacheTests(unittest.TestCase):
    def test_existing_good_cache_skips_network_and_bad_cache_redownloads(self):
        content=b'verified cache payload'; release=fixture(content)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); cached=root/release.name
            cached.write_bytes(content)
            self.assertTrue(verify_cached(release,cached,root))
            with patch('update_service.build_opener',side_effect=AssertionError('cache must skip network')):
                self.assertEqual(download_verified(release,root),cached)
            cached.write_bytes(b'tampered')
            self.assertFalse(verify_cached(release,cached,root))
            with patch('update_service.build_opener',return_value=FakeOpener(Response(content))):
                self.assertEqual(download_verified(release,root).read_bytes(),content)

    def test_cancelled_download_removes_partial_and_final(self):
        content=b'fixture'; release=fixture(content)
        with tempfile.TemporaryDirectory() as directory:
            with patch('update_service.build_opener',return_value=FakeOpener(Response(content))):
                with self.assertRaises(UpdateRejected): download_verified(release,Path(directory),cancel=lambda:True)
            self.assertFalse(list(Path(directory).glob('*.part')))
            self.assertFalse(list(Path(directory).glob('*.exe')))

if __name__=='__main__': unittest.main()
