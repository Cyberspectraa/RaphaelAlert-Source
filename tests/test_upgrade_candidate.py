"""Safety contract for PRIVATE owner-machine installer rehearsals."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class UpgradeCandidateTests(unittest.TestCase):
    def test_installer_keeps_user_data_and_rejects_running_instance(self):
        installer = (ROOT / 'packaging' / 'Raphael.iss').read_text(encoding='utf-8')
        for required in (
            'AppId={{675E8C07-34EF-4B16-9EC9-7D9B6B29C420}',
            r'DefaultDirName={localappdata}\Programs\Raphael',
            r'AppMutex=Local\RaphaelTTS_SingleInstance_v1',
            'CloseApplications=no', 'RestartApplications=no',
            'UsePreviousAppDir=yes',
        ):
            with self.subTest(required=required):
                self.assertIn(required, installer)
        self.assertNotIn('RaphaelTTS\\settings.json', installer)

    def test_rehearsal_stages_version_only_and_requires_security_gates(self):
        workflow = (ROOT / '.github/workflows/windows-installer-candidate.yml').read_text(encoding='utf-8')
        self.assertIn('candidate_version:', workflow)
        self.assertIn("- '4.48.1'", workflow)
        self.assertIn("- '4.49.0'", workflow)
        self.assertIn('Stage version-only upgrade rehearsal', workflow)
        self.assertIn('VERSION = "4.48.0"', workflow)
        self.assertIn('VERSION = "4.48.1"', workflow)
        self.assertIn('VERSION = "4.49.0"', workflow)
        self.assertIn('Scan unpacked application', workflow)
        self.assertIn('Scan installer', workflow)
        self.assertIn('Raphael-Installer-Candidate-UNVERIFIED', workflow)
        self.assertLess(workflow.index('Scan unpacked application'), workflow.index('Compile conventional installer'))
        self.assertLess(workflow.index('Scan installer'), workflow.index('Upload private unverified installer'))
        self.assertNotIn('gh release create', workflow)
        self.assertNotIn('RaphaelAlert/releases/latest', workflow)


if __name__ == '__main__':
    unittest.main()
