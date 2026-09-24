"""Candidate build can never publish; publishing needs a separate manual run."""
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
            self.assertIn('Scan installer' if path == BUILD else 'Scan installer', text)

    def test_publication_requires_separate_manual_run_and_checked_source(self):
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
        self.assertIn('source_run_id', publish)
        self.assertIn('workflow_dispatch', publish)
        self.assertIn('conclusion', publish)
        self.assertIn('head_branch', publish)
        self.assertIn('windows-public-release.yml', publish)
        self.assertIn('RAPHAEL_PUBLIC_RELEASE_TOKEN', publish)
        self.assertIn('scripts.publish_release', publish)
        self.assertIn('actions/download-artifact@v4', publish)
        self.assertLess(publish.index('Verify private build run'), publish.index('scripts.publish_release'))

if __name__ == '__main__': unittest.main()
