import unittest

from raphael.custom_voice_pack import build_hybrid_plan


class CustomVoicePlanTests(unittest.TestCase):
    def test_exact_pack_line_wins(self):
        plan = build_hybrid_plan(
            "Notice. Speech system test successful.",
            "diagnostic_queue",
            exact_text_to_id={
                "Notice. Speech system test successful.": "system_test_success",
            },
        )
        self.assertEqual(plan, [("fixed", "system_test_success")])

    def test_twitch_follow_keeps_dynamic_username(self):
        plan = build_hybrid_plan(
            "Notice. Twitch follow from Example Viewer. Welcome.",
            "twitch_follow",
        )
        self.assertEqual(plan[0], ("fixed", "core_notice"))
        self.assertEqual(plan[1], ("dynamic", "Example Viewer followed on Twitch."))
        self.assertEqual(plan[2], ("fixed", "core_welcome"))

    def test_twitch_raid_uses_custom_stitching(self):
        plan = build_hybrid_plan(
            "Notice. Raider raided with 25 viewers. Incoming audience registered.",
            "twitch_raid",
        )
        self.assertEqual(plan[0], ("fixed", "stitch_raid_from"))
        self.assertEqual(plan[1], ("dynamic", "Raider, with 25 viewers."))
        self.assertEqual(plan[2], ("fixed", "stitch_raid_suffix"))

    def test_unknown_wording_falls_back(self):
        self.assertIsNone(
            build_hybrid_plan("Something unexpected.", "unknown_event")
        )


if __name__ == "__main__":
    unittest.main()
