"""Approval cannot be bypassed by a passing candidate job or plan limitations."""
from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[1]

class PublicReleasePolicyTests(unittest.TestCase):
    def test_public_publisher_only_starts_from_a_second_manual_dispatch(self):
        text = (ROOT/'.github/workflows/windows-public-release.yml').read_text()
        self.assertIn('workflow_dispatch:', text)
        self.assertIn('candidate_run_id:', text)
        for forbidden in ('pull_request:', 'schedule:', 'push:'):
            self.assertNotIn(forbidden, text)
        self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn('RAPHAEL_PUBLIC_RELEASE_TOKEN', text)
        self.assertNotIn('secrets.RAPHAEL_PUBLIC_RELEASE_TOKEN }}\n    steps:', text)
        self.assertIn('run-id: ${{ inputs.candidate_run_id }}', text)
        self.assertIn('actions/download-artifact@v4', text)
        self.assertIn('ref: ${{ github.sha }}', text)

    def test_approved_candidate_origin_version_and_digest_checked_before_upload(self):
        text = (ROOT/'.github/workflows/windows-public-release.yml').read_text()
        for required in ('windows-installer-candidate\\.yml', 'run.head_sha',
                         'run.conclusion', 'run.head_branch', 'run.event',
                         'Start-MpScan', 'Get-FileHash', 'SHA256.txt',
                         'scripts/publish_release.py'):
            self.assertIn(required, text)
        self.assertLess(text.index('Get-FileHash'), text.index('scripts/publish_release.py'))

    def test_private_candidate_has_no_publisher_token_or_release_api(self):
        text = (ROOT/'.github/workflows/windows-installer-candidate.yml').read_text()
        self.assertNotIn('RAPHAEL_PUBLIC_RELEASE_TOKEN', text)
        self.assertNotIn('scripts/publish_release.py', text)
        self.assertIn('contents: read', text)

if __name__ == '__main__': unittest.main()
