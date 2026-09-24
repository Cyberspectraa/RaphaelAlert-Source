"""Keep the private candidate and public publisher separate."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE = ROOT / '.github/workflows/windows-installer-candidate.yml'
PUBLISH = ROOT / '.github/workflows/windows-public-release.yml'

class ReleaseBoundaryTests(unittest.TestCase):
    def test_candidate_stays_private(self):
        candidate = CANDIDATE.read_text(encoding='utf-8')
        self.assertNotIn('RAPHAEL_PUBLIC_RELEASE_TOKEN', candidate)
        self.assertNotIn('publish_release.py', candidate)
        self.assertNotIn('scripts.publish_release', candidate)
        self.assertIn('contents: read', candidate)

    def test_publication_requires_manual_approved_environment(self):
        text = PUBLISH.read_text(encoding='utf-8')
        self.assertIn('workflow_dispatch:', text)
        self.assertNotRegex(text, r'(?m)^  (?:push|pull_request|schedule):')
        self.assertIn('environment: raphael-public-release', text)
        self.assertIn('RAPHAEL_PUBLIC_RELEASE_TOKEN', text)
        self.assertIn('scripts.publish_release', text)
        self.assertIn('Scan installer', text)
        self.assertIn('Scan unpacked application', text)
        self.assertLess(text.index('Scan installer'), text.index('scripts.publish_release'))
        self.assertRegex(text, r'(?m)^permissions:\s*\n\s+contents: read')

if __name__ == '__main__':
    unittest.main()
