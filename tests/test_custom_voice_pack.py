import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from raphael.custom_voice_pack import build_hybrid_plan
from raphael.personalized_voice import PersonalizedVoicePack, speech_key


EVENT_IDS = {
    "follow": "tiktok_follow",
    "follow_batch": "tiktok_follow_batch",
    "gift": "tiktok_gift",
    "gift_batch": "tiktok_gift_batch",
    "moderator_join": "moderator",
    "twitch_follow": "twitch_follow",
    "twitch_subscription": "twitch_sub",
    "twitch_gift_subscription": "twitch_giftsub",
    "twitch_raid": "twitch_raid",
    "twitch_cheer": "twitch_cheer",
    "twitch_redemption": "twitch_redeem",
}


class CompleteRecordingPlanTests(unittest.TestCase):
    def test_all_supported_live_events_use_only_a_fixed_recording(self):
        for label, stem in EVENT_IDS.items():
            for expression in ("Precise", "Balanced", "Characterful"):
                with self.subTest(event=label, expression=expression):
                    plan = build_hybrid_plan(
                        "Notice. Alice has done a stream thing.",
                        label,
                        expression=expression,
                    )
                    self.assertEqual(
                        plan, [("fixed", stem + "_" + expression.lower())]
                    )
                    self.assertNotIn("dynamic", [segment[0] for segment in plan])

    def test_exact_main_pack_line_preferred(self):
        plan = build_hybrid_plan(
            " NOTICE. Speech system TEST successful. ",
            "diagnostic_queue",
            exact_text_to_id={
                speech_key("Notice. Speech system test successful."): "system_test_success",
            },
        )
        self.assertEqual(plan, [("fixed", "system_test_success")])

    def test_full_personalized_clip_overrides_generic(self):
        text = "Notice. Alice has followed the stream. Welcome."
        plan = build_hybrid_plan(
            text,
            "follow_batch",
            expression="Balanced",
            personalized_text_to_id={speech_key(text): "personal_alice_follow"},
        )
        self.assertEqual(plan, [("personalized", "personal_alice_follow")])

    def test_unknown_event_uses_existing_fallback(self):
        self.assertIsNone(
            build_hybrid_plan("Queue test one.", "diagnostic_queue")
        )


class PersonalizedVoicePackTests(unittest.TestCase):
    def test_full_line_matches_ignoring_spacing_and_case(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "personalized.voicepack.zip"
            audio = b"RIFF" + b"\0" * 140
            line = "Notice. Alice has followed the stream. Welcome."
            manifest = {
                "format": "CharacterVoiceLabVoicePack",
                "format_version": 1,
                "character": {"id": "raphael", "name": "Raphael"},
                "lines": [{
                    "id": "personal_alice_follow",
                    "text": line,
                    "file": "audio/personal_alice_follow.wav",
                    "bytes": len(audio),
                    "sha256": hashlib.sha256(audio).hexdigest(),
                }],
            }
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("manifest.json", json.dumps(manifest))
                archive.writestr("audio/personal_alice_follow.wav", audio)

            instance = PersonalizedVoicePack()
            instance.load(path, lambda _path: {"valid": True})
            self.assertEqual(
                instance.match(" NOTICE.   alice HAS followed the stream. Welcome. "),
                "personal_alice_follow",
            )
            self.assertIsNone(instance.match("Notice. Bob has followed the stream. Welcome."))
            instance.close()

    def test_personalized_pack_refuses_other_character(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "personalized.voicepack.zip"
            manifest = {
                "format": "CharacterVoiceLabVoicePack",
                "format_version": 1,
                "character": {"id": "other_persona", "name": "Other"},
                "lines": [],
            }
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("manifest.json", json.dumps(manifest))
            instance = PersonalizedVoicePack()
            with self.assertRaises(ValueError):
                instance.load(path, lambda _path: {"valid": True})


if __name__ == "__main__":
    unittest.main()
