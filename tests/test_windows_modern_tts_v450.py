"""Pure contract tests for the modern Windows TTS selector and pace mapping."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))

import windows_modern_tts as modern


class FakeGender:
    def __init__(self, value, name):
        self._value = value
        self.name = name

    def __int__(self):
        return self._value

    def __str__(self):
        return f"VoiceGender.{self.name}"


class FakeVoice:
    def __init__(self, name, language, gender):
        self.display_name = name
        self.language = language
        self.gender = gender


MALE = FakeGender(0, "MALE")
FEMALE = FakeGender(1, "FEMALE")


class ModernWindowsTtsTests(unittest.TestCase):
    def test_gender_projection_matches_windows_enum(self):
        self.assertEqual(modern._voice_gender(FakeVoice("George", "en-GB", MALE)), "Male")
        self.assertEqual(modern._voice_gender(FakeVoice("Hazel", "en-GB", FEMALE)), "Female")

    def test_default_selection_prefers_uk_voice_of_requested_gender(self):
        voices = [
            FakeVoice("Microsoft David", "en-US", MALE),
            FakeVoice("Microsoft George", "en-GB", MALE),
            FakeVoice("Microsoft Hazel", "en-GB", FEMALE),
        ]
        chosen = modern.select_voice(voices, desired_gender="Male", preferred_language="en-GB")
        self.assertEqual(chosen.display_name, "Microsoft George")

    def test_robot_named_preference_wins_within_requested_gender(self):
        voices = [
            FakeVoice("Microsoft George", "en-GB", MALE),
            FakeVoice("Microsoft David", "en-US", MALE),
            FakeVoice("Microsoft Hazel", "en-GB", FEMALE),
        ]
        chosen = modern.select_voice(
            voices,
            desired_gender="Male",
            preferred_names=("david", "george"),
            preferred_language="en-GB",
        )
        self.assertEqual(chosen.display_name, "Microsoft David")

    def test_requested_gender_never_silently_selects_other_gender(self):
        voices = [FakeVoice("Microsoft Hazel", "en-GB", FEMALE)]
        self.assertIsNone(modern.select_voice(voices, desired_gender="Male"))

    def test_robot_pace_offset_maps_to_faster_modern_rate(self):
        self.assertAlmostEqual(modern.pace_to_speaking_rate(172), 1.0)
        self.assertGreater(modern.pace_to_speaking_rate(196), 1.0)
        self.assertLessEqual(modern.pace_to_speaking_rate(220), 2.0)


if __name__ == "__main__":
    unittest.main()
