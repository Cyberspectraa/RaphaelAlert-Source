"""Assistant persona contract: per-profile wording and voice identity stay deterministic."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "raphael"))
from personas import (
    persona_choices,
    persona_id_from_label,
    persona_label,
    normalize_persona,
    voice_preferences,
    pace_offset,
    compose_follow,
    compose_gift,
    compose_moderator_join,
    compose_twitch_persona,
)


class PersonaTests(unittest.TestCase):
    def test_three_supported_personas_have_stable_labels(self):
        self.assertEqual(persona_choices(), ("Default", "Raphael", "Hyperactive Robot"))
        self.assertEqual(persona_id_from_label("Default"), "default")
        self.assertEqual(persona_id_from_label("Raphael"), "raphael")
        self.assertEqual(persona_id_from_label("Hyperactive Robot"), "hyperactive_robot")
        self.assertEqual(persona_label("hyperactive_robot"), "Hyperactive Robot")

    def test_missing_legacy_value_preserves_raphael_behavior(self):
        self.assertEqual(normalize_persona({}), "raphael")
        self.assertEqual(normalize_persona({"assistant_persona": "unknown"}), "raphael")

    def test_personas_have_different_follow_wording(self):
        names = ["Astra"]
        default = compose_follow("default", names, mode="Balanced")
        raphael = compose_follow("raphael", names, mode="Balanced", notice=True, formal=True)
        robot = compose_follow("hyperactive_robot", names, mode="Balanced")
        self.assertEqual(default, "Astra followed the stream. Welcome!")
        self.assertIn("Notice.", raphael)
        self.assertIn("New follower detected!", robot)
        self.assertEqual(len({default, raphael, robot}), 3)

    def test_personas_have_different_gift_wording(self):
        default = compose_gift("default", ["Lumen"], "a Rose", mode="Balanced")
        raphael = compose_gift("raphael", ["Lumen"], "a Rose", mode="Balanced", notice=True, formal=True)
        robot = compose_gift("hyperactive_robot", ["Lumen"], "a Rose", mode="Balanced")
        self.assertEqual(default, "Lumen sent a Rose. Thank you!")
        self.assertIn("Notice.", raphael)
        self.assertIn("Whoa!", robot)

    def test_voice_identity_is_persona_specific(self):
        self.assertEqual(voice_preferences("default"), ())
        self.assertIn("jenny", voice_preferences("raphael"))
        self.assertIn("david", voice_preferences("hyperactive_robot"))
        self.assertEqual(pace_offset("default"), 0)
        self.assertGreater(pace_offset("hyperactive_robot"), 0)

    def test_other_alert_classes_are_persona_aware(self):
        self.assertIn("Security bot detected!", compose_moderator_join("hyperactive_robot", "Nova", "Balanced"))
        self.assertIn(
            "Incoming raid!",
            compose_twitch_persona("hyperactive_robot", "raid", "Nova", count=12, mode="Balanced"),
        )


if __name__ == "__main__":
    unittest.main()
