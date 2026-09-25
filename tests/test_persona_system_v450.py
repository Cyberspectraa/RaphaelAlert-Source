"""v4.50 persona system contract: speech, voice processing and visuals stay coherent."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))

from personas import (
    PERSONA_EXPRESSIONS,
    persona_expression,
    persona_visual_profile,
    voice_effects,
    visual_motion,
)
from persona_visuals import DefaultVisualRenderer, HyperactiveRobotRenderer


class FakeCanvas:
    def __init__(self):
        self.items = []

    def _add(self, kind, *args, **kwargs):
        self.items.append((kind, args, kwargs))
        return len(self.items)

    def create_oval(self, *args, **kwargs): return self._add("oval", *args, **kwargs)
    def create_arc(self, *args, **kwargs): return self._add("arc", *args, **kwargs)
    def create_line(self, *args, **kwargs): return self._add("line", *args, **kwargs)
    def create_polygon(self, *args, **kwargs): return self._add("polygon", *args, **kwargs)
    def create_rectangle(self, *args, **kwargs): return self._add("rectangle", *args, **kwargs)
    def create_text(self, *args, **kwargs): return self._add("text", *args, **kwargs)


class PersonaSystemTests(unittest.TestCase):
    def test_expression_setting_is_persona_generic(self):
        self.assertEqual(PERSONA_EXPRESSIONS, ("Precise", "Balanced", "Characterful"))
        self.assertEqual(persona_expression({"persona_expression": "characterful"}), "Characterful")
        # Private builds before this cleanup used the old Raphael-only key.
        self.assertEqual(persona_expression({"raphael_personality_mode": "Precise"}), "Precise")

    def test_every_persona_has_its_own_visual_and_voice_processing(self):
        self.assertEqual(persona_visual_profile("default"), "clean_orb")
        self.assertEqual(persona_visual_profile("raphael"), "raphael_seal")
        self.assertEqual(persona_visual_profile("hyperactive_robot"), "clean_orb_robot")
        self.assertNotEqual(voice_effects("default"), voice_effects("raphael"))
        self.assertNotEqual(voice_effects("raphael"), voice_effects("hyperactive_robot"))
        self.assertEqual(visual_motion("default"), visual_motion("hyperactive_robot"))

    def test_robot_reuses_default_geometry_with_its_own_palette(self):
        default_canvas = FakeCanvas()
        robot_canvas = FakeCanvas()
        DefaultVisualRenderer().draw(
            default_canvas, size=420, state="speaking", now=1.0,
            angle_degrees=20, inner_angle_degrees=-6, audio_level=0.5,
            scale=1.0, reveal=1.0, speaking_mix=1.0,
        )
        HyperactiveRobotRenderer().draw(
            robot_canvas, size=420, state="speaking", now=1.0,
            angle_degrees=20, inner_angle_degrees=-6, audio_level=0.5,
            scale=1.0, reveal=1.0, speaking_mix=1.0,
        )
        self.assertGreater(len(default_canvas.items), 5)
        self.assertEqual(
            [item[0] for item in default_canvas.items],
            [item[0] for item in robot_canvas.items],
        )
        default_colours = [item[2].get("outline") or item[2].get("fill") for item in default_canvas.items]
        robot_colours = [item[2].get("outline") or item[2].get("fill") for item in robot_canvas.items]
        self.assertNotEqual(default_colours, robot_colours)


class PersonaAppCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = (ROOT / "raphael" / "app.py").read_text(encoding="utf-8")
        cls.config = (ROOT / "config" / "settings.json").read_text(encoding="utf-8")
        cls.config_data = json.loads(cls.config)

    def test_retired_independent_visual_identity_is_gone(self):
        self.assertNotIn('"visual_theme"', self.config)
        self.assertNotIn("Great Sage", self.app)
        self.assertNotIn("visual_theme_var", self.app)
        self.assertNotIn("_visual_theme_changed", self.app)

    def test_raphael_only_speech_switches_are_not_user_settings(self):
        for retired in (
            '"notice_enabled"',
            '"formal_identification"',
            '"raphael_personality_mode"',
            '"echo_enabled"',
            '"echo_delay_ms"',
            '"echo_mix"',
            '"echo_decay"',
        ):
            with self.subTest(retired=retired):
                self.assertNotIn(retired, self.config)
        self.assertNotIn("Use ‘Notice.’ introduction", self.app)
        self.assertNotIn("The individual known as", self.app)
        self.assertNotIn("Voice processing / echo", self.app)

    def test_raphael_visual_fidelity_tuning_is_preserved_but_not_exposed_as_generic_ui(self):
        for key, value in (
            ("overlay_ring_speed_dps", 10.0),
            ("overlay_inner_speed_dps", -3.5),
            ("overlay_contrast_width", 2.0),
        ):
            with self.subTest(key=key):
                self.assertIn(f'"{key}": {value}', self.app)
                self.assertEqual(float(self.config_data[key]), value)
        self.assertIn('if self.visual_persona == "raphael":', self.app)
        self.assertIn('self.settings.get("overlay_ring_speed_dps", 10.0)', self.app)
        self.assertIn('self.settings.get("overlay_inner_speed_dps", -3.5)', self.app)
        self.assertIn('self.settings.get("overlay_contrast_width", 2.0)', self.app)
        self.assertIn("settings.pre-profile-retirement.json", self.app)
        self.assertNotIn("Outer ring speed (deg/sec)", self.app)
        self.assertNotIn("Inner ring speed (deg/sec)", self.app)
        self.assertNotIn("Contrast outline width", self.app)

    def test_voice_gender_ui_and_sapi_routing_are_persona_aware(self):
        self.assertIn('"default_voice_gender": "Female"', self.app)
        self.assertIn('text="Default persona voice"', self.app)
        self.assertIn('values=DEFAULT_VOICE_GENDERS', self.app)
        self.assertIn('desired_gender = voice_gender_preference(self.settings)', self.app)
        self.assertIn('if normalize_persona(self.settings) == "default":', self.app)
        self.assertIn('if desired_gender == "Male":', self.app)
        self.assertIn('token.GetAttribute("Gender")', self.app)
        self.assertIn('"default_voice_gender": "Female"', self.config)

    def test_missing_voice_setup_is_windows_owned_and_user_confirmed(self):
        self.assertIn("install_uk_tts_capability", self.app)
        self.assertIn('text="Install UK Windows voices"', self.app)
        self.assertIn('"Windows voice required"', self.app)
        self.assertIn("Windows will show an administrator/UAC prompt", self.app)
        self.assertIn("The files come from Windows Update", self.app)
        self.assertIn("self._offer_missing_persona_voice_setup", self.app)

    def test_robot_timbre_processing_stays_in_existing_audio_pipeline(self):
        self.assertIn("def apply_voice_character(self, audio, rate):", self.app)
        self.assertIn('effects.get("pitch_factor", 1.0)', self.app)
        self.assertIn('effects.get("bass_cut_hz", 0.0)', self.app)
        self.assertIn('effects.get("presence_boost", 0.0)', self.app)
        self.assertIn('effects.get("robot_drive", 1.0)', self.app)
        self.assertIn("gentle first-order high-pass", self.app)
        character_at = self.app.index('audio = characterizer(audio, sr)')
        echo_at = self.app.index('audio = self.audio.apply_echo(audio, sr)', character_at)
        gain_at = self.app.index('audio = self.audio.apply_voice_gain(audio)', echo_at)
        self.assertLess(character_at, echo_at)
        self.assertLess(echo_at, gain_at)

    def test_persona_tts_drives_live_visual_waveform(self):
        # Regression: v4.50 renamed the TTS playback label to persona_voice while
        # AudioRouter still listened only for raphael_voice, leaving the speaking
        # visual almost static. Keep the playback label and level monitor coupled.
        self.assertIn('self.audio.play_array(audio, sr, "persona_voice")', self.app)
        self.assertGreaterEqual(
            self.app.count('description in ("raphael_voice", "persona_voice")'),
            2,
        )
        self.assertIn("self.voice_level_cb(level)", self.app)

    def test_visual_ui_is_persona_generic(self):
        self.assertIn("Enable Persona Visual", self.app)
        self.assertIn("Persona Visuals", self.app)
        self.assertNotIn('text="Enable Raphael Visuals"', self.app)
        self.assertNotIn('text="Raphael visual"', self.app)


if __name__ == "__main__":
    unittest.main()
