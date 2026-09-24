import sys
from pathlib import Path
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from release_metadata import build_release
from publish_release import publish_release

class FakeAPI:
    def __init__(self):
        self.latest = '4.49.0'; self.collision = False; self.draft_created = False
        self.published = False; self.bad_size = False; self.fail_upload = False; self.actions = []
    def latest_version(self): self.actions.append('latest'); return self.latest
    def release_exists(self, tag): self.actions.append('existing'); return self.collision
    def create_draft(self, meta):
        self.actions.append('draft'); self.draft_created = True; self.created = dict(meta)
        return 123
    def upload_asset(self, release_id, path, name):
        self.actions.append('upload')
        if self.fail_upload: raise OSError('upload failed')
        return {'name': name, 'size': path.stat().st_size + (1 if self.bad_size else 0), 'state':'uploaded'}
    def list_assets(self, release_id):
        self.actions.append('assets')
        return [dict(name=self.created['asset_name'], size=self.created['size'] + (1 if self.bad_size else 0), state='uploaded')]
    def make_public(self, release_id):
        self.actions.append('publish'); self.published = True
        return 'https://github.com/Cyberspectraa/RaphaelAlert/releases/tag/v4.49.1'

class PublishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.exe = Path(self.temp.name) / 'Raphael-Setup-4.49.1.exe'
        self.exe.write_bytes(b'not real executable, test fixture')
        self.meta = build_release('4.49.1', self.exe, '4.49.0', {})
        self.api = FakeAPI()

    def test_success_publishes_only_after_draft_upload_and_asset_recheck(self):
        url = publish_release(self.meta, self.exe, self.api)
        self.assertEqual(url,'https://github.com/Cyberspectraa/RaphaelAlert/releases/tag/v4.49.1')
        self.assertEqual(self.api.actions, ['latest','existing','draft','upload','assets','publish'])
        self.assertTrue(self.api.published)

    def test_existing_tag_never_creates_draft(self):
        self.api.collision = True
        with self.assertRaises(ValueError): publish_release(self.meta, self.exe, self.api)
        self.assertFalse(self.api.draft_created)

    def test_older_version_never_creates_draft(self):
        self.api.latest = '4.49.2'
        with self.assertRaises(ValueError): publish_release(self.meta, self.exe, self.api)
        self.assertFalse(self.api.draft_created)

    def test_uploaded_size_mismatch_leaves_private_draft(self):
        self.api.bad_size = True
        with self.assertRaises(ValueError): publish_release(self.meta, self.exe, self.api)
        self.assertTrue(self.api.draft_created); self.assertFalse(self.api.published)

    def test_failed_upload_leaves_private_draft(self):
        self.api.fail_upload = True
        with self.assertRaises(OSError): publish_release(self.meta, self.exe, self.api)
        self.assertTrue(self.api.draft_created); self.assertFalse(self.api.published)

    def test_modified_installer_never_creates_draft(self):
        self.exe.write_bytes(b'tampered test fixture')
        with self.assertRaises(ValueError): publish_release(self.meta, self.exe, self.api)
        self.assertFalse(self.api.draft_created)

if __name__ == '__main__': unittest.main()
