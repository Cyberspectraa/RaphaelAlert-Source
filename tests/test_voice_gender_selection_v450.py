"""Behavioral tests for v4.50 persona-aware Windows SAPI voice selection."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))

from app import WindowsSpeech


class FakeVoice:
    def __init__(self, description, gender=""):
        self.description = description
        self.gender = gender

    def GetDescription(self):
        return self.description

    def GetAttribute(self, name):
        if name == "Gender":
            return self.gender
        return ""


class FakeVoices:
    def __init__(self, voices):
        self._voices = list(voices)
        self.Count = len(self._voices)

    def Item(self, index):
        return self._voices[index]


class FakeSpeaker:
    def __init__(self, voices, current_index=0):
        self._voices = list(voices)
        self.Voice = self._voices[current_index]

    def GetVoices(self):
        return FakeVoices(self._voices)


def selector(settings):
    speech = WindowsSpeech.__new__(WindowsSpeech)
    speech.settings = dict(settings)
    return speech


class VoiceGenderSelectionTests(unittest.TestCase):
    def setUp(self):
        self.female = FakeVoice("Microsoft Zira Desktop", "Female")
        self.male = FakeVoice("Microsoft David Desktop", "Male")
        self.other_male = FakeVoice("Microsoft Mark Desktop", "Male")

    def test_robot_chooses_male_even_when_windows_default_is_female(self):
        speaker = FakeSpeaker([self.female, self.male], current_index=0)
        _token, desc = selector({"assistant_persona": "hyperactive_robot"})._choose_voice(speaker)
        self.assertIn("David", desc)

    def test_default_can_switch_from_female_windows_default_to_male(self):
        speaker = FakeSpeaker([self.female, self.male], current_index=0)
        _token, desc = selector({
            "assistant_persona": "default",
            "default_voice_gender": "Male",
        })._choose_voice(speaker)
        self.assertIn("David", desc)

    def test_default_preserves_matching_windows_female_voice(self):
        speaker = FakeSpeaker([self.female, self.male], current_index=0)
        token, desc = selector({
            "assistant_persona": "default",
            "default_voice_gender": "Female",
        })._choose_voice(speaker)
        self.assertIs(token, self.female)
        self.assertIn("Zira", desc)

    def test_robot_uses_any_available_male_when_named_preference_is_missing(self):
        custom_male = FakeVoice("Acme Narrator", "Male")
        speaker = FakeSpeaker([self.female, custom_male], current_index=0)
        token, desc = selector({"assistant_persona": "hyperactive_robot"})._choose_voice(speaker)
        self.assertIs(token, custom_male)
        self.assertEqual(desc, "Acme Narrator")

    def test_raphael_keeps_existing_name_preference_behavior(self):
        speaker = FakeSpeaker([self.male, self.female], current_index=0)
        _token, desc = selector({"assistant_persona": "raphael"})._choose_voice(speaker)
        self.assertIn("Zira", desc)


if __name__ == "__main__":
    unittest.main()
