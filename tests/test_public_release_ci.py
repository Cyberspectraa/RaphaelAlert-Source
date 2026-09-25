"""Release boundary: only a separate manual action may publish the exact tested binary."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / '.github/workflows/windows-installer-candidate.yml'
BUILD = ROOT / '.github/workflows/windows-public-release.yml'
PUBLISH = ROOT / '.github/workflows/windows-publish-approved.yml'


class ReleaseBoundaryTests(unittest.TestCase):
    def test_candidate_stays_private(self):
        for path in (CANDIDATE, BUILD):
            text = path.read_text(encoding='utf-8')
            self.assertNotIn('RAPHAEL_PUBLIC_RELEASE_TOKEN', text)
            self.assertNotIn('scripts.publish_release', text)
            self.assertIn('contents: read', text)
            self.assertIn('Scan installer', text)

    def test_publisher_is_separate_manual_main_only_action(self):
        build = BUILD.read_text(encoding='utf-8')
        publish = PUBLISH.read_text(encoding='utf-8')
        for text in (build, publish):
            self.assertIn('workflow_dispatch:', text)
            self.assertNotRegex(text, r'(?m)^  (?:push|pull_request|schedule|workflow_run):')
            self.assertRegex(text, r'(?m)^permissions:\s*\n\s+contents: read')
            self.assertIn("github.ref == 'refs/heads/main'", text)
        self.assertIn('Scan unpacked application', build)
        self.assertIn('Scan installer', build)
        self.assertIn('Raphael-Approval-Pending-', build)
        self.assertNotIn('secrets.', build)
        self.assertIn('RAPHAEL_PUBLIC_RELEASE_TOKEN', publish)
        self.assertIn('scripts.publish_release', publish)
        self.assertIn('actions/download-artifact@v4', publish)
        self.assertLess(publish.index('Verify private build run'), publish.index('scripts.publish_release'))

    def test_v4492_publisher_accepts_only_the_owner_tested_feature_run(self):
        publish = PUBLISH.read_text(encoding='utf-8')
        for required in (
            '36078532033',  # the actual installer candidate run the owner downloaded
            'fd7e3966b5eb17fca0dbf6deb5f59bae3bfdd2a2',
            'feature/v4.49.2-twitch-integration',
            '.github/workflows/windows-installer-candidate.yml',
            'Raphael-Installer-Candidate-UNVERIFIED-4.49.2',
            "'event':'pull_request'", "'conclusion':'success'", "'status':'completed'",
            "'head_sha'", "'head_branch'", "'head_repository'", "'repository'",
            "'workflow_id'", "'run_attempt'", "'id'",
        ):
            with self.subTest(required=required):
                self.assertIn(required, publish)
        self.assertNotIn('Raphael-Approval-Pending-${{ inputs.release_version }}', publish)
        self.assertNotIn('scripts/build-windows.ps1', publish)
        self.assertNotIn('ISCC.exe', publish)

    def test_publisher_fails_closed_on_unapproved_file_and_never_rebuilds_it(self):
        publish = PUBLISH.read_text(encoding='utf-8')
        for required in ('approved_sha256', 'approved_size', 'approval_phrase',
                         'SHA256.txt', 'hashlib.sha256', 'stat().st_size',
                         'Raphael-Setup-4.49.2.exe', 'release/release.json',
                         'scripts.release_metadata', '4.49.2'):
            with self.subTest(required=required):
                self.assertIn(required, publish)
        self.assertLess(publish.index('Validate the exact owner-approved installer'),
                        publish.index('scripts.release_metadata'))
        self.assertLess(publish.index('scripts.release_metadata'),
                        publish.index('scripts.publish_release'))


if __name__ == '__main__':
    unittest.main()
