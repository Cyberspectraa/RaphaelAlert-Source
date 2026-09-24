"""Policy checks preventing an ordinary source change becoming a public release."""
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]

class PublicReleasePolicyTests(unittest.TestCase):
    def test_public_publisher_is_manual_and_explicitly_approved(self):
        text=(ROOT/'.github/workflows/windows-public-release.yml').read_text()
        self.assertIn('workflow_dispatch:',text)
        for forbidden in ('pull_request:', 'schedule:', 'push:'):
            self.assertNotIn(forbidden,text)
        self.assertIn('raphael-public-release',text)
        self.assertIn("github.ref == 'refs/heads/main'",text)
        self.assertIn('RAPHAEL_PUBLIC_RELEASE_TOKEN',text)
        self.assertIn('environment:',text)
        self.assertIn('needs: build',text)

    def test_publish_requires_same_private_artifact_as_approval(self):
        text=(ROOT/'.github/workflows/windows-public-release.yml').read_text()
        self.assertIn('actions/upload-artifact@v4',text)
        self.assertIn('actions/download-artifact@v4',text)
        self.assertIn('Update-MpSignature',text)
        self.assertGreaterEqual(text.count('Start-MpScan'),2)
        self.assertIn('scripts/publish_release.py',text)
        self.assertIn('SHA256.txt',text)
        self.assertIn('scripts/build-windows.ps1',text)

    def test_existing_candidate_workflow_remains_nonpublishing(self):
        text=(ROOT/'.github/workflows/windows-installer-candidate.yml').read_text()
        self.assertNotIn('RAPHAEL_PUBLIC_RELEASE_TOKEN',text)
        self.assertNotIn('scripts/publish_release.py',text)
        self.assertIn('contents: read',text)

if __name__=='__main__': unittest.main()
