"""Private candidate workflow may be unverified; public release scanning stays strict."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".github" / "workflows" / "windows-build.yml"
PUBLIC = ROOT / ".github" / "workflows" / "windows-public-release.yml"


class PrivateCandidateWorkflowTests(unittest.TestCase):
    def test_private_candidate_can_upload_when_github_defender_is_unavailable(self):
        text = PRIVATE.read_text(encoding="utf-8")
        self.assertIn("Raphael-Windows-Candidate-UNVERIFIED", text)
        self.assertIn("if (-not $defender.AntivirusEnabled)", text)
        self.assertIn("malware scan is INCONCLUSIVE", text)
        self.assertIn("This private artifact remains UNVERIFIED", text)
        self.assertIn("exit 0", text)
        self.assertNotIn("RAPHAEL_PUBLIC_RELEASE_TOKEN", text)
        self.assertNotIn("scripts.publish_release", text)

    def test_private_candidate_still_blocks_real_raphael_detections(self):
        text = PRIVATE.read_text(encoding="utf-8")
        self.assertIn("Start-MpScan", text)
        self.assertIn("Get-MpThreatDetection", text)
        self.assertIn("Defender detection: candidate blocked", text)

    def test_public_release_workflow_does_not_inherit_private_inconclusive_bypass(self):
        text = PUBLIC.read_text(encoding="utf-8")
        self.assertNotIn("This private artifact remains UNVERIFIED", text)
        self.assertNotIn("malware scan is INCONCLUSIVE", text)
        self.assertIn("Start-MpScan", text)
        self.assertIn("Defender detected the app; release blocked", text)
        self.assertIn("Defender detected installer; release blocked", text)


if __name__ == "__main__":
    unittest.main()
