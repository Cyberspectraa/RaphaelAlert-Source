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

    def test_tiktok_follow_only_renders_username_dynamically(self):
        plan = build_hybrid_plan(
            "Notice. Example Viewer has followed the stream. Welcome.",
            "follow",
            expression="Balanced",
        )
        self.assertEqual(
            plan,
            [
                ("fixed", "stitch_individual_known_as"),
                ("dynamic", "Example Viewer"),
                ("fixed", "stitch_follow_suffix"),
            ],
        )

    def test_follow_batch_is_fully_custom_voice(self):
        plan = build_hybrid_plan(
            "Notice. 8 individuals have followed the stream. Welcome.",
            "follow_batch",
            expression="Balanced",
        )
        self.assertEqual(plan, [("fixed", "tiktok_follow_batch_balanced")])

    def test_gift_keeps_only_sender_and_gift_detail_dynamic(self):
        plan = build_hybrid_plan(
            "Notice. Example Viewer has sent 3 Roses. Contribution acknowledged. Thank you.",
            "gift",
            expression="Characterful",
        )
        self.assertEqual(
            plan,
            [
                ("fixed", "stitch_individual_known_as"),
                ("dynamic", "Example Viewer"),
                ("fixed", "stitch_gift_suffix"),
                ("dynamic", "3 Roses"),
            ],
        )

    def test_gift_batch_is_fully_custom_voice(self):
        plan = build_hybrid_plan(
            "Notice. Gifts have been received from 4 individuals. Thank you all.",
            "gift_batch",
            expression="Characterful",
        )
        self.assertEqual(plan, [("fixed", "tiktok_gift_batch_characterful")])

    def test_moderator_uses_custom_sentence_around_name(self):
        plan = build_hybrid_plan(
            "Notice. Moderator Example Mod has joined the stream. Authority confirmed.",
            "moderator_join",
            expression="Balanced",
        )
        self.assertEqual(plan[0], ("fixed", "stitch_individual_known_as"))
        self.assertEqual(plan[1], ("dynamic", "Moderator Example Mod"))
        self.assertEqual(plan[2], ("fixed", "stitch_moderator_suffix"))

    def test_twitch_follow_only_renders_username_dynamically(self):
        plan = build_hybrid_plan(
            "Notice. Twitch follow from Example Viewer. Welcome.",
            "twitch_follow",
            expression="Balanced",
        )
        self.assertEqual(
            plan,
            [
                ("fixed", "stitch_individual_known_as"),
                ("dynamic", "Example Viewer"),
                ("fixed", "stitch_twitch_follow_suffix"),
            ],
        )

    def test_twitch_subscription_only_renders_username_dynamically(self):
        plan = build_hybrid_plan(
            "Notice. Example Viewer subscribed on Twitch. Contribution acknowledged.",
            "twitch_subscription",
            expression="Characterful",
        )
        self.assertEqual(
            plan,
            [
                ("fixed", "stitch_individual_known_as"),
                ("dynamic", "Example Viewer"),
                ("fixed", "stitch_twitch_sub_suffix"),
            ],
        )

    def test_twitch_gift_sub_uses_custom_event_line(self):
        plan = build_hybrid_plan(
            "Notice. Example Viewer gifted 5 Twitch subscriptions. Contribution acknowledged.",
            "twitch_gift_subscription",
            expression="Balanced",
        )
        self.assertEqual(plan[0], ("fixed", "twitch_giftsub_balanced"))
        self.assertEqual(plan[1], ("dynamic", "Example Viewer, 5 subscriptions."))

    def test_twitch_raid_uses_custom_stitching(self):
        plan = build_hybrid_plan(
            "Notice. Raider raided with 25 viewers. Incoming audience registered.",
            "twitch_raid",
            expression="Characterful",
        )
        self.assertEqual(plan[0], ("fixed", "stitch_raid_from"))
        self.assertEqual(plan[1], ("dynamic", "Raider"))
        self.assertEqual(plan[2], ("dynamic", "with 25 viewers."))
        self.assertEqual(plan[3], ("fixed", "stitch_raid_suffix"))

    def test_twitch_cheer_uses_custom_event_line(self):
        plan = build_hybrid_plan(
            "Notice. Example Viewer cheered 500 Bits on Twitch. Contribution acknowledged.",
            "twitch_cheer",
            expression="Balanced",
        )
        self.assertEqual(plan[0], ("fixed", "twitch_cheer_balanced"))
        self.assertEqual(plan[1], ("dynamic", "Example Viewer, 500 Bits."))

    def test_twitch_redemption_keeps_name_and_title_as_small_dynamic_inserts(self):
        plan = build_hybrid_plan(
            "Notice. Example Viewer redeemed Hydrate on Twitch. Request registered.",
            "twitch_redemption",
            expression="Balanced",
        )
        self.assertEqual(
            plan,
            [
                ("fixed", "stitch_individual_known_as"),
                ("dynamic", "Example Viewer"),
                ("fixed", "stitch_redeem_suffix"),
                ("dynamic", "Reward: Hydrate."),
            ],
        )

    def test_known_event_unknown_wording_still_prefers_custom_voice(self):
        plan = build_hybrid_plan(
            "Unexpected wording from an otherwise known event.",
            "twitch_cheer",
            expression="Precise",
        )
        self.assertEqual(plan, [("fixed", "twitch_cheer_precise")])

    def test_unknown_event_still_falls_back(self):
        self.assertIsNone(
            build_hybrid_plan("Something unexpected.", "unknown_event")
        )


if __name__ == "__main__":
    unittest.main()
