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


def deliver(guardian, actions, *, success=True, now=100):
    followups = []
    for action in actions:
        followups.extend(guardian.confirm_delivery(action, success, now=now))
    return followups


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

    def warn_and_deliver(self, guardian, text, event_now, delivery_now):
        actions = guardian.handle_event("chat", chat(text=text), now=event_now)
        self.assertEqual(len(actions), 1)
        followups = deliver(guardian, actions, now=delivery_now)
        return actions[0], followups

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

    def test_three_delivered_warnings_then_pending_escalation_without_mod(self):
        guardian = LiveGuardian(self.settings())
        a1, f1 = self.warn_and_deliver(guardian, "discord.gg/1", 10, 10.5)
        a2, f2 = self.warn_and_deliver(guardian, "discord.gg/2", 13, 13.5)
        a3, f3 = self.warn_and_deliver(guardian, "discord.gg/3", 16, 16.5)
        self.assertEqual([a1.warning_count, a2.warning_count, a3.warning_count], [1, 2, 3])
        self.assertEqual(f1 + f2 + f3, [])
        snap = guardian.snapshot(now=17)
        self.assertEqual(snap["warnings"][0]["count"], 3)
        self.assertEqual(snap["pending_escalations"], 1)

    def test_failed_warning_delivery_does_not_advance_count(self):
        guardian = LiveGuardian(self.settings())
        actions = guardian.handle_event("chat", chat(text="discord.gg"), now=10)
        self.assertEqual(actions[0].warning_count, 1)
        deliver(guardian, actions, success=False, now=11)
        snap = guardian.snapshot(now=12)
        self.assertEqual(snap["warning_users"], 0)
        self.assertEqual(snap["warnings_inflight"], 0)
        again = guardian.handle_event("chat", chat(text="discord.gg again"), now=13)
        self.assertEqual(again[0].warning_count, 1)

    def test_pending_escalation_waits_for_a_real_moderator_event(self):
        guardian = LiveGuardian(self.settings())
        for i, now in enumerate((10, 13, 16)):
            action, followups = self.warn_and_deliver(guardian, f"discord.gg/{i}", now, now + 0.5)
            self.assertEqual(followups, [])
        self.assertEqual(guardian.handle_event("member", chat("x", "normal", mod=False), now=20), [])
        actions = guardian.handle_event("member", chat("m1", "goodmod", mod=True), now=21)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0].kind, "escalation")
        self.assertIn("@goodmod", actions[0].message)
        self.assertIn("@viewer", actions[0].message)
        self.assertEqual(guardian.snapshot(now=21)["pending_escalations"], 1)
        deliver(guardian, actions, success=True, now=22)
        self.assertEqual(guardian.snapshot(now=22)["pending_escalations"], 0)

    def test_failed_escalation_remains_pending(self):
        guardian = LiveGuardian(self.settings())
        for i, now in enumerate((10, 13, 16)):
            self.warn_and_deliver(guardian, f"follow me {i}", now, now + 0.5)
        escalation = guardian.handle_event("member", chat("m1", "goodmod", mod=True), now=20)
        deliver(guardian, escalation, success=False, now=21)
        self.assertEqual(guardian.snapshot(now=21)["pending_escalations"], 1)
        retry = guardian.handle_event("chat", chat("m1", "goodmod", "checking", mod=True), now=22)
        self.assertEqual(len(retry), 1)
        self.assertEqual(retry[0].kind, "escalation")

    def test_recent_mod_gets_escalation_only_after_third_warning_delivers(self):
        guardian = LiveGuardian(self.settings())
        guardian.handle_event("member", chat("m1", "active_mod", mod=True), now=5)
        self.warn_and_deliver(guardian, "follow me please", 10, 10.5)
        self.warn_and_deliver(guardian, "follow me now", 13, 13.5)
        third = guardian.handle_event("chat", chat(text="follow me again"), now=16)
        self.assertEqual([a.kind for a in third], ["warning"])
        followups = deliver(guardian, third, now=16.5)
        self.assertEqual([a.kind for a in followups], ["escalation"])
        self.assertIn("Please mute them if appropriate", followups[0].message)

    def test_repeated_moderator_activity_refreshes_presence_without_log_spam(self):
        guardian = LiveGuardian(self.settings())
        guardian.handle_event("member", chat("m1", "goodmod", mod=True), now=10)
        guardian.handle_event("chat", chat("m1", "goodmod", "hello", mod=True), now=20)
        snapshot = guardian.snapshot(now=20)
        self.assertEqual(snapshot["active_moderators"], 1)
        mentions = [row for row in snapshot["activity"] if "Moderator present: @goodmod" in row[1]]
        self.assertEqual(len(mentions), 1)

    def test_expired_mod_is_not_tagged(self):
        guardian = LiveGuardian(self.settings(moderation_mod_presence_seconds=60))
        guardian.handle_event("member", chat("m1", "oldmod", mod=True), now=1)
        self.warn_and_deliver(guardian, "follow me one", 100, 100.5)
        self.warn_and_deliver(guardian, "follow me two", 103, 103.5)
        third = guardian.handle_event("chat", chat(text="follow me three"), now=106)
        followups = deliver(guardian, third, now=106.5)
        self.assertEqual(followups, [])
        self.assertEqual(guardian.snapshot(now=107)["pending_escalations"], 1)

    def test_mods_owner_and_explicit_handles_are_exempt(self):
        guardian = LiveGuardian(self.settings(moderation_exempt_handles="trusted.bot"))
        self.assertEqual(guardian.handle_event("chat", chat("m", "mod", "discord.gg", mod=True), now=10), [])
        self.assertEqual(guardian.handle_event("chat", chat("o", "owner", "discord.gg", owner=True), now=20), [])
        self.assertEqual(guardian.handle_event("chat", chat("e", "trusted.bot", "discord.gg"), now=30), [])
        self.assertEqual(guardian.snapshot(now=30)["warning_users"], 0)

    def test_warning_cooldown_starts_after_successful_delivery(self):
        guardian = LiveGuardian(self.settings(moderation_warning_cooldown_seconds=10))
        actions = guardian.handle_event("chat", chat(text="discord.gg"), now=10)
        deliver(guardian, actions, now=11)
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
