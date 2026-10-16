from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "raphael"))

from live_guardian import LiveGuardian, chat_identity, parse_rules


def chat(user_id="u1", handle="viewer", text="hello", *, mod=False, owner=False):
    return {
        "userId": user_id,
        "uniqueId": handle,
        "nickname": handle.title(),
        "comment": text,
        "isModerator": mod,
        "isBroadcaster": owner,
    }


class LiveGuardianTests(unittest.TestCase):
    def settings(self, **extra):
        base = {
            "moderation_enabled": True,
            "moderation_rules_text": "No self promo :: discord.gg, follow me",
            "moderation_exempt_handles": "",
            "moderation_repeat_spam_enabled": True,
            "moderation_repeat_count": 3,
            "moderation_repeat_window_seconds": 20.0,
            "moderation_warning_cooldown_seconds": 2.0,
            "moderation_mod_presence_seconds": 600.0,
        }
        base.update(extra)
        return base

    def test_rules_are_named_and_bounded(self):
        rules = parse_rules("No links :: discord.gg, example.com\nplain blocked phrase")
        self.assertEqual(rules[0].name, "No links")
        self.assertIn("discord.gg", rules[0].terms)
        self.assertEqual(rules[1].name, "LIVE rules")

    def test_identity_reads_nested_and_top_level_tikfinity_shapes(self):
        ident = chat_identity({
            "comment": "hello",
            "user": {"userId": "22", "uniqueId": "Mod.Name", "nickname": "Mod", "isModerator": True},
        })
        self.assertEqual(ident.user_id, "22")
        self.assertEqual(ident.handle, "Mod.Name")
        self.assertTrue(ident.is_moderator)

    def test_three_warnings_then_pending_escalation_without_mod(self):
        guardian = LiveGuardian(self.settings())
        one = guardian.handle_event("chat", chat(text="join discord.gg/test"), now=10)
        two = guardian.handle_event("chat", chat(text="discord.gg again"), now=13)
        three = guardian.handle_event("chat", chat(text="discord.gg third"), now=16)
        self.assertEqual([a.warning_count for a in one + two + three if a.kind == "warning"], [1, 2, 3])
        self.assertEqual(len([a for a in three if a.kind == "escalation"]), 0)
        self.assertEqual(guardian.snapshot(now=16)["pending_escalations"], 1)

    def test_pending_escalation_waits_for_a_real_moderator_event(self):
        guardian = LiveGuardian(self.settings())
        for i, now in enumerate((10, 13, 16)):
            guardian.handle_event("chat", chat(text=f"discord.gg/{i}"), now=now)
        self.assertEqual(guardian.handle_event("member", chat("x", "normal", mod=False), now=20), [])
        actions = guardian.handle_event("member", chat("m1", "goodmod", mod=True), now=21)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].kind, "escalation")
        self.assertIn("@goodmod", actions[0].message)
        self.assertIn("@viewer", actions[0].message)
        self.assertEqual(guardian.snapshot(now=21)["pending_escalations"], 0)

    def test_recent_mod_gets_immediate_third_warning_escalation(self):
        guardian = LiveGuardian(self.settings())
        guardian.handle_event("member", chat("m1", "active_mod", mod=True), now=5)
        guardian.handle_event("chat", chat(text="follow me please"), now=10)
        guardian.handle_event("chat", chat(text="follow me now"), now=13)
        actions = guardian.handle_event("chat", chat(text="follow me again"), now=16)
        self.assertEqual([a.kind for a in actions], ["warning", "escalation"])
        self.assertIn("Please mute them if appropriate", actions[1].message)

    def test_expired_mod_is_not_tagged(self):
        guardian = LiveGuardian(self.settings(moderation_mod_presence_seconds=60))
        guardian.handle_event("member", chat("m1", "oldmod", mod=True), now=1)
        guardian.handle_event("chat", chat(text="follow me"), now=100)
        guardian.handle_event("chat", chat(text="follow me"), now=103)
        actions = guardian.handle_event("chat", chat(text="follow me"), now=106)
        self.assertEqual([a.kind for a in actions], ["warning"])
        self.assertEqual(guardian.snapshot(now=106)["pending_escalations"], 1)

    def test_mods_owner_and_explicit_handles_are_exempt(self):
        guardian = LiveGuardian(self.settings(moderation_exempt_handles="trusted.bot"))
        self.assertEqual(guardian.handle_event("chat", chat("m", "mod", "discord.gg", mod=True), now=10), [])
        self.assertEqual(guardian.handle_event("chat", chat("o", "owner", "discord.gg", owner=True), now=20), [])
        self.assertEqual(guardian.handle_event("chat", chat("e", "trusted.bot", "discord.gg"), now=30), [])
        self.assertEqual(guardian.snapshot(now=30)["warning_users"], 0)

    def test_warning_cooldown_prevents_rapid_double_count(self):
        guardian = LiveGuardian(self.settings(moderation_warning_cooldown_seconds=10))
        self.assertEqual(len(guardian.handle_event("chat", chat(text="discord.gg"), now=10)), 1)
        self.assertEqual(guardian.handle_event("chat", chat(text="discord.gg"), now=12), [])
        self.assertEqual(guardian.snapshot(now=12)["warnings"][0]["count"], 1)

    def test_repeat_spam_is_a_rule_without_custom_terms(self):
        guardian = LiveGuardian(self.settings(moderation_rules_text="", moderation_warning_cooldown_seconds=2))
        self.assertEqual(guardian.handle_event("chat", chat(text="same"), now=10), [])
        self.assertEqual(guardian.handle_event("chat", chat(text="same"), now=11), [])
        actions = guardian.handle_event("chat", chat(text="same"), now=12)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].rule_name, "No repeated spam")

    def test_disabled_guardian_never_warns(self):
        guardian = LiveGuardian(self.settings(moderation_enabled=False))
        self.assertEqual(guardian.handle_event("chat", chat(text="discord.gg"), now=10), [])


if __name__ == "__main__":
    unittest.main()
