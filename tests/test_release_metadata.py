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

    def test_v450_notes_cover_personas_voice_visuals_and_limitations(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / 'Raphael-Setup-4.50.0.exe'
            installer.write_bytes(b'v450 installer fixture only')
            metadata = build_release('4.50.0', installer, '4.49.2', {})
            for text in (
                'Default, Raphael and Hyperactive Robot',
                'Precise, Balanced and Characterful',
                'Light, Dark, System and Raphael',
                'Female/Male voice selection',
                'modern Windows voices',
                'official Raphael application icon',
                'voice-reactive visual movement',
                'single-user settings model',
                'owner tested the private v4.50 Windows candidate',
                'live Twitch event delivery remains unverified',
                'Rollback and uninstall were not re-exercised specifically for v4.50.0',
            ):
                with self.subTest(text=text):
                    self.assertIn(text, metadata['body'])
            self.assertEqual(metadata['body'].count('Installer SHA-256:'), 1)
            self.assertNotIn('RaphaelAlert-Source', metadata['body'])

    def test_v451_notes_cover_cleanup_and_autostart_retirement(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / 'Raphael-Setup-4.51.0.exe'
            installer.write_bytes(b'v451 installer fixture only')
            metadata = build_release('4.51.0', installer, '4.50.0', {})
            for text in (
                'Retired the old Windows Auto Start feature completely',
                'Run, legacy Task Scheduler and VBS Auto Start entries',
                'obsolete standalone diagnostic',
                'v4.49.2-specific release tooling',
                'current release pipeline',
                'owner tested the private v4.51 Windows cleanup candidate',
                'live Twitch event delivery remains unverified',
                'Rollback and uninstall were not re-exercised specifically for v4.51.0',
            ):
                with self.subTest(text=text):
                    self.assertIn(text, metadata['body'])
            self.assertEqual(metadata['body'].count('Installer SHA-256:'), 1)
            self.assertNotIn('RaphaelAlert-Source', metadata['body'])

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
