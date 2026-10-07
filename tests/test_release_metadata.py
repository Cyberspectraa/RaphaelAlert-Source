"""Release metadata must describe exactly the installer that will be uploaded."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from scripts.release_metadata import build_release, parse_version
from raphael.update_client import UpdateRejected

class ReleaseMetadataTests(unittest.TestCase):
    def test_reads_final_installer_size_hash_and_single_checksum_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / 'Raphael-Setup-5.2.1.exe'
            contents = b'only fixture bytes; not executable'
            installer.write_bytes(contents)
            metadata = build_release('5.2.1', installer, '5.2.0',
                                     {'build_date':'2026-09-24', 'test_count':'27'})
            self.assertEqual(metadata['tag'], 'v5.2.1')
            self.assertEqual(metadata['asset_name'], installer.name)
            self.assertEqual(metadata['size'], len(contents))
            checksum = hashlib.sha256(contents).hexdigest()
            self.assertEqual(metadata['sha256'], checksum)
            self.assertEqual(metadata['body'].count('Installer SHA-256:'), 1)
            self.assertIn(f'Installer SHA-256: {checksum}', metadata['body'])
            self.assertNotIn('RaphaelAlert-Source', metadata['body'])
            self.assertNotIn(str(tmp), metadata['body'])

    def test_v451_notes_describe_cleanup_without_claiming_feature_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / 'Raphael-Setup-4.51.0.exe'
            installer.write_bytes(b'v451 installer fixture only')
            metadata = build_release('4.51.0', installer, '4.50.0', {})
            for text in (
                'Cleaned obsolete v4.49-era build, test and developer scaffolding',
                'version-independent',
                'Kept the v4.49/v4.50 settings and temporary-profile migration paths',
                'No intentional changes were made to personas, Twitch alerts, voice behaviour, visuals or the verified updater flow',
                'maintenance release',
            ):
                with self.subTest(text=text):
                    self.assertIn(text, metadata['body'])
            self.assertEqual(metadata['body'].count('Installer SHA-256:'), 1)
            self.assertNotIn('RaphaelAlert-Source', metadata['body'])

    def test_disallows_duplicate_older_invalid_or_wrong_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / 'Raphael-Setup-5.2.1.exe'
            installer.write_bytes(b'fixture')
            for version in ('5.2.0', '4.48.0', '4.49.1-rc1'):
                with self.subTest(version=version), self.assertRaises(UpdateRejected):
                    build_release(version, installer, '5.2.0', {})
            with self.assertRaises(UpdateRejected):
                build_release('5.2.1', Path(tmp) / 'missing.exe', '5.2.0', {})
            with self.assertRaises(UpdateRejected):
                build_release('5.2.2', installer, '5.2.0', {})
            with self.assertRaises(UpdateRejected):
                build_release('5.2.1', installer, '5.2.0', {'build_date':'/private/path'})
        self.assertEqual(parse_version('5.2.1'), (5,2,1))

if __name__ == '__main__': unittest.main()
