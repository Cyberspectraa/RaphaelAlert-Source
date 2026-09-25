"""Release-candidate contract: private installer must package the tested v4.49.2 source."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github' / 'workflows' / 'windows-installer-candidate.yml'


class V4492InstallerCandidateTests(unittest.TestCase):
    def test_candidate_builds_exact_version_from_feature_branch_without_legacy_staging(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn('feature/v4.49.2-twitch-integration', text)
        self.assertIn('VERSION = "4.49.2"', text)
        self.assertIn('Raphael-Setup-4.49.2.exe', text)
        self.assertNotIn('VERSION = "4.48.0"', text)
        self.assertNotIn('4.48.1', text)
        self.assertNotIn('4.49.0', text)
        self.assertNotIn('Stage version-only upgrade rehearsal', text)
        self.assertNotIn('WriteAllText', text)

    def test_private_pr_build_is_pinned_read_only_and_never_publishes(self):
        text = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn('  pull_request:', text)
        self.assertIn('github.event.pull_request.head.repo.full_name == github.repository', text)
        self.assertIn('github.event.pull_request.head.sha', text)
        self.assertIn('permissions:\n  contents: read', text)
        self.assertIn('Start-MpScan', text)
        self.assertIn('Get-FileHash', text)
        self.assertIn('Upload private unverified installer', text)
        self.assertIn('retention-days: 3', text)
        self.assertNotIn('RAPHAEL_PUBLIC_RELEASE_TOKEN', text)
        self.assertNotIn('scripts.publish_release', text)
        self.assertNotIn('gh release', text)


if __name__ == '__main__':
    unittest.main()
