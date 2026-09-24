"""Offline packaging and release safeguards for the private Twitch candidate."""
from pathlib import Path
import json
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TwitchDistributionContracts(unittest.TestCase):
    def test_public_client_id_is_optional_and_no_secret_is_packaged(self):
        config = json.loads((ROOT / 'config' / 'twitch_public_client.json').read_text(encoding='utf-8'))
        self.assertEqual(set(config), {'client_id'})
        self.assertIsInstance(config['client_id'], str)
        self.assertNotIn('client_secret', config)

    def test_portable_candidate_includes_runtime_config_without_plaintext_python(self):
        spec = (ROOT / 'packaging' / 'Raphael.spec').read_text(encoding='utf-8')
        script = (ROOT / 'scripts' / 'build-windows.ps1').read_text(encoding='utf-8')
        self.assertIn("(str(app_root/'config'),'config')", spec)
        self.assertIn("app_root/'raphael'/'launcher.py'", spec)
        self.assertIn("Test-Path 'dist\\Raphael\\Raphael.exe'", script)
        self.assertIn("$_ .Extension".replace(' ', ''), script)
        self.assertIn("The installer is intentionally NOT produced automatically", script)

    def test_candidate_workflow_is_private_read_only_and_scanned(self):
        workflow = (ROOT / '.github' / 'workflows' / 'windows-build.yml').read_text(encoding='utf-8')
        self.assertIn('contents: read', workflow)
        self.assertIn('Start-MpScan', workflow)
        self.assertIn('Raphael-Windows-Candidate-UNVERIFIED', workflow)
        self.assertIn('dist/Raphael/', workflow)
        self.assertNotIn('gh release create', workflow)

    def test_operator_instructions_cover_device_auth_and_live_acceptance(self):
        doc = (ROOT / 'docs' / 'twitch-app-setup.md').read_text(encoding='utf-8')
        for fragment in ('Public', 'Client ID', 'client secret', 'one ZIP', 'TikFinity',
                         'Twitch', 'Sign in', 'local test', 'channel points',
                         'do not merge', 'Windows Defender'):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment.lower(), doc.lower())


if __name__ == '__main__':
    unittest.main()
