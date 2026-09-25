"""Assistant persona contract: wording, voice, effects and visuals stay deterministic."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "raphael"))
from personas import (
    PERSONA_EXPRESSIONS,
    DEFAULT_VOICE_GENDERS,
    persona_choices,
    persona_id_from_label,
    persona_label,
    normalize_persona,
    voice_preferences,
    default_voice_gender,
    voice_gender_preference,
    pace_offset,
    persona_visual_profile,
    voice_effects,
    visual_motion,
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
        default = compose_follow("default", names, expression="Balanced")
        raphael = compose_follow("raphael", names, expression="Balanced")
        robot = compose_follow("hyperactive_robot", names, expression="Balanced")
        self.assertEqual(default, "Astra followed the stream. Welcome!")
        self.assertIn("Notice.", raphael)
        self.assertIn("New follower detected!", robot)
        self.assertEqual(len({default, raphael, robot}), 3)

    def test_personas_have_different_gift_wording(self):
        default = compose_gift("default", ["Lumen"], "a Rose", expression="Balanced")
        raphael = compose_gift("raphael", ["Lumen"], "a Rose", expression="Balanced", notice=True, formal=True)
        robot = compose_gift("hyperactive_robot", ["Lumen"], "a Rose", expression="Balanced")
        self.assertEqual(default, "Lumen sent a Rose. Thank you!")
        self.assertIn("Notice.", raphael)
        self.assertIn("Whoa!", robot)

    def test_voice_gender_contract(self):
        self.assertEqual(DEFAULT_VOICE_GENDERS, ("Female", "Male"))
        self.assertEqual(default_voice_gender({}), "Female")
        self.assertEqual(default_voice_gender({"default_voice_gender": "Male"}), "Male")
        self.assertEqual(voice_gender_preference({"assistant_persona": "default"}), "Female")
        self.assertEqual(
            voice_gender_preference({"assistant_persona": "default", "default_voice_gender": "Male"}),
            "Male",
        )
        self.assertEqual(
            voice_gender_preference({"assistant_persona": "hyperactive_robot", "default_voice_gender": "Female"}),
            "Male",
        )
        self.assertIsNone(voice_gender_preference({"assistant_persona": "raphael"}))

    def test_voice_and_visual_identity_are_persona_specific(self):
        self.assertEqual(voice_preferences("default"), ())
        self.assertIn("jenny", voice_preferences("raphael"))
        self.assertEqual(voice_preferences("hyperactive_robot")[0], "george")
        self.assertIn("david", voice_preferences("hyperactive_robot"))
        self.assertEqual(pace_offset("default"), 0)
        self.assertGreater(pace_offset("hyperactive_robot"), 0)
        self.assertEqual(persona_visual_profile("default"), "clean_orb")
        self.assertEqual(persona_visual_profile("raphael"), "raphael_seal")
        self.assertEqual(persona_visual_profile("hyperactive_robot"), "clean_orb_robot")
        self.assertFalse(voice_effects("default")["echo_enabled"])
        self.assertTrue(voice_effects("raphael")["echo_enabled"])
        self.assertTrue(voice_effects("hyperactive_robot")["echo_enabled"])
        self.assertEqual(
            visual_motion("hyperactive_robot"),
            visual_motion("default"),
        )

    def test_robot_personality_is_stable_but_more_characterful(self):
        first = compose_follow("hyperactive_robot", ["Astra"], expression="Characterful")
        second = compose_follow("hyperactive_robot", ["Astra"], expression="Characterful")
        self.assertEqual(first, second)
        self.assertIn("New follower detected!", first)
        self.assertGreater(len(first), len("Hey, Astra! New follower detected! Welcome aboard!"))

    def test_robot_voice_processing_is_brighter_without_affecting_other_personas(self):
        robot = voice_effects("hyperactive_robot")
        default = voice_effects("default")
        raphael = voice_effects("raphael")
        self.assertGreaterEqual(float(robot["pitch_factor"]), 1.13)
        self.assertGreater(float(robot["bass_cut_hz"]), 100.0)
        self.assertGreater(float(robot["presence_boost"]), 0.20)
        self.assertGreater(float(robot["robot_drive"]), 1.0)
        self.assertNotIn("pitch_factor", default)
        self.assertNotIn("pitch_factor", raphael)

    def test_other_alert_classes_are_persona_aware(self):
        self.assertIn("Security bot detected!", compose_moderator_join("hyperactive_robot", "Nova", "Balanced"))
        self.assertIn(
            "Incoming raid!",
            compose_twitch_persona("hyperactive_robot", "raid", "Nova", count=12, expression="Balanced"),
        )

    def test_twitch_alerts_respect_expression_level(self):
        precise = compose_twitch_persona(
            "hyperactive_robot", "raid", "Nova", count=12, expression="Precise"
        )
        balanced = compose_twitch_persona(
            "hyperactive_robot", "raid", "Nova", count=12, expression="Balanced"
        )
        characterful = compose_twitch_persona(
            "hyperactive_robot", "raid", "Nova", count=12, expression="Characterful"
        )
        self.assertEqual(precise, "Raid detected: Nova with 12 viewers.")
        self.assertIn("Incoming raid!", balanced)
        self.assertGreater(len(characterful), len(balanced))
        self.assertEqual(len({precise, balanced, characterful}), 3)


if __name__ == "__main__":
    unittest.main()
