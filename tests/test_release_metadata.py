import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from release_metadata import build_release, parse_version

class ReleaseMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.installer = Path(self.temp.name) / 'Raphael-Setup-4.49.1.exe'
        self.installer.write_bytes(b'tested installer fixture')

    def test_digest_and_size_are_derived_from_final_file(self):
        manifest = build_release('4.49.1', self.installer, '4.49.0', {'run_url':'https://github.com/Cyberspectraa/RaphaelAlert-Source/actions/runs/12345'})
        self.assertEqual(manifest['size'], len(b'tested installer fixture'))
        self.assertEqual(manifest['sha256'], hashlib.sha256(self.installer.read_bytes()).hexdigest())
        self.assertEqual(manifest['body'].count('Installer SHA-256:'), 1)
        self.assertIn('Installer SHA-256: '+manifest['sha256'], manifest['body'])
        self.assertEqual(manifest['asset_name'], self.installer.name)

    def test_rejects_invalid_or_older_release(self):
        for version in ('4.49.0', '4.48.9', '4.49.1;whoami', '04.49.1', '4.49.1-rc1'):
            with self.subTest(version=version):
                with self.assertRaises(ValueError): build_release(version, self.installer, '4.49.0', {})

    def test_rejects_bad_filename_and_untrusted_provenance(self):
        with self.assertRaises(ValueError): build_release('4.49.2', self.installer, '4.49.0', {})
        with self.assertRaises(ValueError): build_release('4.49.1', self.installer, None, {'run_url':'https://attacker.invalid/runs/1'})

    def test_accepts_first_public_stable_release(self):
        self.assertEqual(parse_version('4.49.1'), (4,49,1))
        self.assertEqual(build_release('4.49.1', self.installer, None, {})['tag'], 'v4.49.1')

if __name__=='__main__': unittest.main()
