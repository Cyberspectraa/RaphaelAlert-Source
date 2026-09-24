"""Offline security tests for explicit GitHub release downloads."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'raphael'))
from update_client import Release, UpdateRejected


class Response(io.BytesIO):
    def __init__(self, payload, url, status=200):
        super().__init__(payload)
        self.url = url
        self.status = status
    def geturl(self): return self.url
    def __enter__(self): return self
    def __exit__(self, *_): self.close()


class FakeOpener:
    def __init__(self, response): self.response = response
    def open(self, *_args, **_kwargs): return self.response


class UpdateServiceTests(unittest.TestCase):
    def test_update_check_requires_expected_api_origin_and_bounded_json(self):
        from update_service import fetch_latest
        with patch('update_service.build_opener', return_value=FakeOpener(Response(b'{}', 'https://elsewhere.example/release'))):
            with self.assertRaises(UpdateRejected): fetch_latest('4.48.1')
        with patch('update_service.build_opener', return_value=FakeOpener(Response(b'x' * 131073, 'https://api.github.com/repos/Cyberspectraa/RaphaelAlert/releases/latest'))):
            with self.assertRaises(UpdateRejected): fetch_latest('4.48.1')

    def test_download_rejects_modified_content_and_leaves_no_executable(self):
        from update_service import download_verified
        content = b'ordinary fixture, not an executable'
        release = Release('4.48.2', 'Raphael-Setup-4.48.2.exe', 'https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.48.2/Raphael-Setup-4.48.2.exe', len(content), '0'*64)
        with tempfile.TemporaryDirectory() as folder:
            with patch('update_service.build_opener', return_value=FakeOpener(Response(content, 'https://release-assets.githubusercontent.com/download/asset'))):
                with self.assertRaises(UpdateRejected): download_verified(release, Path(folder))
            self.assertEqual(list(Path(folder).glob('*.exe')), [])
            self.assertEqual(list(Path(folder).glob('*.part')), [])

    def test_download_checks_size_and_rejects_unknown_final_origin(self):
        from update_service import download_verified
        content = b'test'
        release = Release('4.48.2','Raphael-Setup-4.48.2.exe','https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.48.2/Raphael-Setup-4.48.2.exe', len(content), hashlib.sha256(content).hexdigest())
        with tempfile.TemporaryDirectory() as folder:
            with patch('update_service.build_opener', return_value=FakeOpener(Response(content, 'https://attacker.example/install'))):
                with self.assertRaises(UpdateRejected): download_verified(release, Path(folder))
            wrong = Release(release.version, release.name, release.url, len(content)+1, release.sha256)
            with patch('update_service.build_opener', return_value=FakeOpener(Response(content, 'https://release-assets.githubusercontent.com/asset'))):
                with self.assertRaises(UpdateRejected): download_verified(wrong, Path(folder))

    def test_download_validates_name_origin_hash_and_creates_exact_file(self):
        from update_service import download_verified
        content = b'fixture content'
        release = Release('4.48.2','Raphael-Setup-4.48.2.exe','https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.48.2/Raphael-Setup-4.48.2.exe',len(content),hashlib.sha256(content).hexdigest())
        with tempfile.TemporaryDirectory() as folder:
            with patch('update_service.build_opener', return_value=FakeOpener(Response(content, 'https://release-assets.githubusercontent.com/asset'))):
                dest = download_verified(release, Path(folder))
            self.assertEqual(dest.name, release.name)
            self.assertEqual(dest.read_bytes(), content)
            with self.assertRaises(UpdateRejected):
                download_verified(Release(release.version, '../other.exe', release.url,release.size,release.sha256), Path(folder))

    def test_redirect_handler_fails_closed(self):
        from update_service import StrictReleaseRedirect
        h = StrictReleaseRedirect()
        req = __import__('urllib.request', fromlist=['Request']).Request('https://github.com/Cyberspectraa/RaphaelAlert/releases/download/v4.48.2/Raphael-Setup-4.48.2.exe')
        with self.assertRaises(UpdateRejected):
            h.redirect_request(req, None, 302, '', {}, 'https://evil.example/setup.exe')
        with self.assertRaises(UpdateRejected):
            h.redirect_request(req, None, 302, '', {}, 'http://release-assets.githubusercontent.com/download/asset')

if __name__ == '__main__': unittest.main()
