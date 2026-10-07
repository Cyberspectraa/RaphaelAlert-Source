"""Release boundary: only a separate manual action may publish the exact tested binary."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / '.github/workflows/windows-public-release.yml'
PUBLISH = ROOT / '.github/workflows/windows-publish-approved.yml'


class ReleaseBoundaryTests(unittest.TestCase):
    def test_release_candidate_stays_private(self):
        text = BUILD.read_text(encoding='utf-8')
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

    def test_defender_signature_refresh_failure_does_not_skip_scanning(self):
        build = BUILD.read_text(encoding='utf-8')
        self.assertIn('Update-MpSignature -ErrorAction Stop', build)
        self.assertIn('Defender signature refresh warning', build)
        self.assertIn('Get-MpComputerStatus', build)
        self.assertGreaterEqual(build.count('Start-MpScan'), 2)
        self.assertIn('Defender detected the app; release blocked', build)
        self.assertIn('Defender detected installer; release blocked', build)

    def test_candidate_builds_only_the_committed_requested_version(self):
        build = BUILD.read_text(encoding='utf-8')
        for required in (
            'Application source version does not exactly match requested release version',
            'Installer default version does not exactly match requested release version',
            'no version rewriting performed',
            'Raphael-Setup-$env:RELEASE_VERSION.exe',
            'release/release.json',
            'release/SHA256.txt',
        ):
            with self.subTest(required=required):
                self.assertIn(required, build)
        self.assertNotIn('.Replace($original', build)
        self.assertNotIn('VERSION = \"4.48.0\"', build)

    def test_publisher_accepts_only_successful_private_candidate_from_exact_current_main(self):
        publish = PUBLISH.read_text(encoding='utf-8')
        for required in (
            '366369838',
            "'event':'workflow_dispatch'",
            "'conclusion':'success'",
            "'status':'completed'",
            "'head_branch':'main'",
            "'.github/workflows/windows-public-release.yml'",
            "'Raphael private release candidate (no publication)'",
            "'head_sha'",
            'PUBLISH_SHA',
            "'head_repository'",
            "'repository'",
            "'workflow_id'",
            "'id'",
            'Raphael-Approval-Pending-${{ inputs.release_version }}',
        ):
            with self.subTest(required=required):
                self.assertIn(required, publish)
        self.assertNotIn('scripts/build-windows.ps1', publish)
        self.assertNotIn('ISCC.exe', publish)

    def test_publisher_fails_closed_on_unapproved_file_metadata_or_approval(self):
        publish = PUBLISH.read_text(encoding='utf-8')
        for required in (
            'approved_sha256',
            'approved_size',
            'approval_phrase',
            'PUBLISH V$RELEASE_VERSION EXACT INSTALLER',
            'SHA256.txt',
            'hashlib.sha256',
            'stat().st_size',
            'release.json',
            "metadata.get('tag')",
            "metadata.get('asset_name')",
            "metadata.get('size')",
            "metadata.get('sha256')",
            "body.count('Installer SHA-256:')",
        ):
            with self.subTest(required=required):
                self.assertIn(required, publish)
        self.assertLess(publish.index('Validate the exact owner-approved installer and metadata'),
                        publish.index('scripts.publish_release'))


if __name__ == '__main__':
    unittest.main()
