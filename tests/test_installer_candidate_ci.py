"""Guard the private installer workflow against unscanned or public releases."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class InstallerCandidateWorkflowTests(unittest.TestCase):
    def test_private_installer_pipeline_has_security_and_manual_gates(self):
        workflow = ROOT / '.github/workflows/windows-installer-candidate.yml'
        text = workflow.read_text(encoding='utf-8')
        self.assertIn('on:\n  workflow_dispatch:\n', text)
        self.assertIn('permissions:\n  contents: read', text)
        self.assertIn('runs-on: windows-2022', text)
        names = [line.strip().split('- name: ', 1)[1] for line in text.splitlines() if '- name: ' in line]
        self.assertLess(names.index('Build candidate'), names.index('Scan unpacked application'))
        self.assertLess(names.index('Scan unpacked application'), names.index('Compile conventional installer'))
        self.assertLess(names.index('Compile conventional installer'), names.index('Scan installer'))
        self.assertLess(names.index('Scan installer'), names.index('Upload private unverified installer'))
        self.assertNotIn('softprops/action-gh-release', text)
        self.assertNotIn('release create', text)
        self.assertIn('Start-MpScan', text)
        self.assertIn('ISCC.exe', text)
        self.assertIn('if-no-files-found: error', text)


if __name__ == '__main__':
    unittest.main()
