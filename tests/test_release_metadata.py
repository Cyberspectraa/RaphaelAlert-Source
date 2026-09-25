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
            installer = Path(tmp) / 'Raphael-Setup-4.49.1.exe'
            contents = b'only fixture bytes; not executable'
            installer.write_bytes(contents)
            metadata = build_release('4.49.1', installer, '4.49.0',
                                     {'build_date':'2026-09-24', 'test_count':'27'})
            self.assertEqual(metadata['tag'], 'v4.49.1')
            self.assertEqual(metadata['asset_name'], installer.name)
            self.assertEqual(metadata['size'], len(contents))
            checksum = hashlib.sha256(contents).hexdigest()
            self.assertEqual(metadata['sha256'], checksum)
            self.assertEqual(metadata['body'].count('Installer SHA-256:'), 1)
            self.assertIn(f'Installer SHA-256: {checksum}', metadata['body'])
            self.assertNotIn('RaphaelAlert-Source', metadata['body'])
            self.assertNotIn(str(tmp), metadata['body'])

    def test_v4492_notes_disclose_features_and_unverified_live_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / 'Raphael-Setup-4.49.2.exe'
            installer.write_bytes(b'installer fixture only')
            metadata = build_release('4.49.2', installer, '4.49.1', {})
            for text in ('Twitch', 'TikFinity', 'follows', 'subscriptions',
                         'gifted subscriptions', 'incoming raids', 'Cheers/Bits',
                         'live Twitch event delivery remains unverified',
                         'channel-point rewards', 'Rollback and uninstall were not exercised'):
                with self.subTest(text=text):
                    self.assertIn(text, metadata['body'])
            self.assertEqual(metadata['body'].count('Installer SHA-256:'), 1)

    def test_disallows_duplicate_older_invalid_or_wrong_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / 'Raphael-Setup-4.49.1.exe'
            installer.write_bytes(b'fixture')
            for version in ('4.49.0', '4.48.0', '4.49.1-rc1'):
                with self.subTest(version=version), self.assertRaises(UpdateRejected):
                    build_release(version, installer, '4.49.0', {})
            with self.assertRaises(UpdateRejected):
                build_release('4.49.1', Path(tmp) / 'missing.exe', '4.49.0', {})
            with self.assertRaises(UpdateRejected):
                build_release('4.49.2', installer, '4.49.0', {})
            with self.assertRaises(UpdateRejected):
                build_release('4.49.1', installer, '4.49.0', {'build_date':'/private/path'})
        self.assertEqual(parse_version('4.49.1'), (4,49,1))

if __name__ == '__main__': unittest.main()
