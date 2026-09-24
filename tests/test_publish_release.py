"""Offline publisher tests; never call public GitHub or use credentials."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from scripts.publish_release import publish_release, ReleasePublishError
from scripts.release_metadata import build_release

class FakeAPI:
    def __init__(self):
        self.latest = '4.49.0'
        self.tag_present = False
        self.release_present = False
        self.asset_size_delta = 0
        self.fail_upload = False
        self.calls = []
        self.draft = None
        self.asset = None

    def latest_version(self): return self.latest
    def tag_exists(self, tag): self.calls.append(('tag_exists', tag)); return self.tag_present
    def release_exists(self, tag): self.calls.append(('release_exists', tag)); return self.release_present
    def create_draft(self, metadata):
        self.calls.append(('create_draft', metadata['tag']))
        self.draft = {'id':42, 'draft':True}
        return self.draft
    def upload_asset(self, release_id, installer, name):
        self.calls.append(('upload', release_id, name))
        if self.fail_upload: raise ReleasePublishError('Upload failed')
        self.asset = {'name':name, 'size':installer.stat().st_size + self.asset_size_delta, 'state':'uploaded'}
        return self.asset
    def list_assets(self, release_id):
        self.calls.append(('assets', release_id))
        return [self.asset] if self.asset else []
    def publish(self, release_id):
        self.calls.append(('publish', release_id))
        self.draft['draft'] = False
        return {'html_url':'https://github.com/Cyberspectraa/RaphaelAlert/releases/tag/v4.49.1', 'draft':False, 'prerelease':False}

class PublisherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.installer = Path(self.temp.name) / 'Raphael-Setup-4.49.1.exe'
        self.installer.write_bytes(b'fixture bytes')
        self.metadata = build_release('4.49.1', self.installer, '4.49.0', {})

    def test_draft_upload_asset_check_then_publish(self):
        api = FakeAPI()
        url = publish_release(self.metadata, self.installer, api)
        self.assertEqual(url, 'https://github.com/Cyberspectraa/RaphaelAlert/releases/tag/v4.49.1')
        self.assertEqual([c[0] for c in api.calls][-4:], ['create_draft','upload','assets','publish'])
        self.assertFalse(api.draft['draft'])

    def test_refuses_existing_tag_or_release_or_older_version_before_writes(self):
        for changed in ('tag_present', 'release_present'):
            api = FakeAPI()
            setattr(api, changed, True)
            with self.subTest(changed=changed), self.assertRaises(ReleasePublishError):
                publish_release(self.metadata, self.installer, api)
            self.assertNotIn('create_draft', [call[0] for call in api.calls])
        api = FakeAPI()
        api.latest = '4.49.2'
        with self.assertRaises(ReleasePublishError):
            publish_release(self.metadata, self.installer, api)
        self.assertEqual(api.calls, [])

    def test_upload_failure_or_mismatched_reported_size_never_publishes(self):
        for changed, value in [('fail_upload', True), ('asset_size_delta',1)]:
            api = FakeAPI()
            setattr(api, changed, value)
            with self.subTest(changed=changed), self.assertRaises(ReleasePublishError):
                publish_release(self.metadata, self.installer, api)
            self.assertTrue(api.draft['draft'])
            self.assertNotIn('publish', [call[0] for call in api.calls])

    def test_tampered_installer_never_creates_draft(self):
        self.installer.write_bytes(b'tampered fixture')
        api = FakeAPI()
        with self.assertRaises(ReleasePublishError):
            publish_release(self.metadata, self.installer, api)
        self.assertNotIn('create_draft', [call[0] for call in api.calls])

if __name__ == '__main__': unittest.main()
