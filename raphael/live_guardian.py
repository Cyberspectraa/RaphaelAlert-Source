"""Deterministic TikTok LIVE moderation state for Raphael Live Guardian.

The engine never performs TikTok moderation actions directly. It only produces
bounded chat messages for an outbound bridge. Human moderators retain the final
decision to mute or otherwise moderate a viewer.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import re
import threading
import time


_MAX_TEXT = 300
_MAX_RULES = 50
_MAX_TERMS_PER_RULE = 30
_WARNING_LIMIT = 3


def _clean(value, limit=_MAX_TEXT) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def _norm(value) -> str:
    return _clean(value, 500).casefold()


def _bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _handle(value) -> str:
    raw = _clean(value, 80).lstrip("@")
    safe = re.sub(r"[^A-Za-z0-9._]", "", raw)
    return safe[:30] or "viewer"


@dataclass(frozen=True)
class Rule:
    name: str
    terms: tuple[str, ...]


@dataclass(frozen=True)
class ChatIdentity:
    user_id: str
    handle: str
    display_name: str
    text: str
    is_moderator: bool
    is_owner: bool


@dataclass(frozen=True)
class GuardianAction:
    kind: str
    message: str
    user_id: str = ""
    warning_count: int = 0
    rule_name: str = ""
    moderator_id: str = ""


def parse_rules(text: str) -> tuple[Rule, ...]:
    """Parse one deterministic rule per line.

    Preferred syntax:
        No self promotion :: discord.gg, follow me
        Be respectful :: phrase one, phrase two

    A line without a separator is treated as a single blocked phrase.
    """
    rules: list[Rule] = []
    for raw_line in str(text or "").splitlines():
        line = _clean(raw_line, 600)
        if not line or line.startswith("#"):
            continue
        if "::" in line:
            name, terms_text = line.split("::", 1)
            name = _clean(name, 60) or "LIVE rules"
        else:
            name, terms_text = "LIVE rules", line
        terms: list[str] = []
        for raw_term in terms_text.split(","):
            term = _norm(raw_term)
            if len(term) < 2 or term in terms:
                continue
            terms.append(term[:120])
            if len(terms) >= _MAX_TERMS_PER_RULE:
                break
        if terms:
            rules.append(Rule(name=name, terms=tuple(terms)))
        if len(rules) >= _MAX_RULES:
            break
    return tuple(rules)


def chat_identity(data: dict) -> ChatIdentity:
    d = data if isinstance(data, dict) else {}
    user = d.get("user") if isinstance(d.get("user"), dict) else {}

    def first(*values):
        for value in values:
            if value is not None and str(value).strip():
                return value
        return ""

    user_id = _clean(first(
        d.get("userId"), d.get("user_id"), d.get("userID"),
        user.get("userId"), user.get("user_id"), user.get("id"),
        d.get("uniqueId"), user.get("uniqueId"),
    ), 120)
    handle = _handle(first(
        d.get("uniqueId"), d.get("userName"), d.get("username"),
        user.get("uniqueId"), user.get("userName"), user.get("username"),
        user_id,
    ))
    display = _clean(first(
        d.get("nickname"), d.get("displayName"), d.get("display_name"),
        user.get("nickname"), user.get("displayName"), user.get("display_name"),
        handle,
    ), 80)
    message = _clean(first(
        d.get("comment"), d.get("message"), d.get("text"), d.get("content"),
    ), 500)

    is_mod = _bool(first(
        d.get("isModerator") if "isModerator" in d else None,
        d.get("is_moderator") if "is_moderator" in d else None,
        user.get("isModerator") if "isModerator" in user else None,
        user.get("is_moderator") if "is_moderator" in user else None,
    ))
    is_owner = _bool(first(
        d.get("isBroadcaster") if "isBroadcaster" in d else None,
        d.get("is_broadcaster") if "is_broadcaster" in d else None,
        d.get("isHost") if "isHost" in d else None,
        user.get("isBroadcaster") if "isBroadcaster" in user else None,
        user.get("is_broadcaster") if "is_broadcaster" in user else None,
        user.get("isHost") if "isHost" in user else None,
    ))
    stable_id = user_id or handle.casefold()
    return ChatIdentity(stable_id, handle, display, message, is_mod, is_owner)


class LiveGuardian:
    """Session-scoped three-warning moderation state."""

    def __init__(self, settings: dict | None = None):
        self.settings = dict(settings or {})
        self._lock = threading.RLock()
        self._warnings: dict[str, int] = {}
        self._last_warning_at: dict[str, float] = {}
        self._last_rule: dict[str, str] = {}
        self._last_handle: dict[str, str] = {}
        self._moderators: dict[str, dict] = {}
        self._pending: dict[str, dict] = {}
        self._recent_messages: dict[str, deque] = {}
        self._activity = deque(maxlen=200)

    def update(self, settings: dict) -> None:
        with self._lock:
            self.settings = dict(settings or {})

    def reset(self) -> None:
        with self._lock:
            self._warnings.clear()
            self._last_warning_at.clear()
            self._last_rule.clear()
            self._last_handle.clear()
            self._pending.clear()
            self._recent_messages.clear()
            self._activity.append((time.monotonic(), "Guardian session warnings reset"))

    def enabled(self) -> bool:
        return bool(self.settings.get("moderation_enabled", False))

    def _presence_seconds(self) -> float:
        try:
            return max(60.0, min(1800.0, float(self.settings.get("moderation_mod_presence_seconds", 600.0))))
        except Exception:
            return 600.0

    def _warning_cooldown(self) -> float:
        try:
            return max(2.0, min(120.0, float(self.settings.get("moderation_warning_cooldown_seconds", 8.0))))
        except Exception:
            return 8.0

    def _active_mods(self, now: float) -> list[dict]:
        cutoff = now - self._presence_seconds()
        stale = [key for key, item in self._moderators.items() if float(item.get("last_seen", 0.0)) < cutoff]
        for key in stale:
            self._moderators.pop(key, None)
        return sorted(
            self._moderators.values(),
            key=lambda item: float(item.get("last_seen", 0.0)),
            reverse=True,
        )

    def _note_mod(self, ident: ChatIdentity, now: float) -> None:
        if not ident.is_moderator or not ident.user_id:
            return
        self._moderators[ident.user_id] = {
            "user_id": ident.user_id,
            "handle": ident.handle,
            "display_name": ident.display_name,
            "last_seen": now,
        }
        self._activity.append((now, f"Moderator present: @{ident.handle}"))

    def _rule_match(self, ident: ChatIdentity, now: float) -> str:
        text = _norm(ident.text)
        if not text:
            return ""

        for rule in parse_rules(self.settings.get("moderation_rules_text", "")):
            for term in rule.terms:
                if term in text:
                    return rule.name

        if bool(self.settings.get("moderation_repeat_spam_enabled", True)):
            try:
                repeat_count = max(2, min(8, int(self.settings.get("moderation_repeat_count", 3))))
                window = max(5.0, min(120.0, float(self.settings.get("moderation_repeat_window_seconds", 20.0))))
            except Exception:
                repeat_count, window = 3, 20.0
            history = self._recent_messages.setdefault(ident.user_id, deque(maxlen=12))
            cutoff = now - window
            while history and history[0][0] < cutoff:
                history.popleft()
            history.append((now, text))
            same = sum(1 for _ts, msg in history if msg == text)
            if same >= repeat_count and len(text) >= 2:
                history.clear()
                return "No repeated spam"
        return ""

    def _warning_action(self, ident: ChatIdentity, count: int, rule_name: str, has_mod: bool) -> GuardianAction:
        if count < _WARNING_LIMIT:
            message = f'@{ident.handle} Warning {count}/{_WARNING_LIMIT}: please follow the LIVE rule "{rule_name}".'
        elif has_mod:
            message = f"@{ident.handle} Warning 3/3: repeated rule breaking has been sent to a moderator."
        else:
            message = f"@{ident.handle} Warning 3/3: please stop. A moderator will be notified when one is available."
        return GuardianAction("warning", message, ident.user_id, count, rule_name)

    def _escalation(self, offender: dict, moderator: dict) -> GuardianAction:
        user_handle = _handle(offender.get("handle"))
        mod_handle = _handle(moderator.get("handle"))
        rule = _clean(offender.get("rule") or "LIVE rules", 60)
        message = (
            f"@{mod_handle} please review @{user_handle} — they reached 3/3 warnings "
            f'for "{rule}". Please mute them if appropriate.'
        )
        return GuardianAction(
            "escalation",
            message,
            str(offender.get("user_id") or ""),
            _WARNING_LIMIT,
            rule,
            str(moderator.get("user_id") or ""),
        )

    def _flush_one_pending(self, now: float) -> list[GuardianAction]:
        mods = self._active_mods(now)
        if not mods or not self._pending:
            return []
        offender_id = next(iter(self._pending))
        offender = self._pending.pop(offender_id)
        action = self._escalation(offender, mods[0])
        self._activity.append((
            now,
            f"Escalation queued for @{offender.get('handle', 'viewer')} to @{mods[0].get('handle', 'mod')}",
        ))
        return [action]

    def handle_event(self, event: str, data: dict, *, now: float | None = None) -> list[GuardianAction]:
        with self._lock:
            return self._handle_event_locked(event, data, now=now)

    def _handle_event_locked(self, event: str, data: dict, *, now: float | None = None) -> list[GuardianAction]:
        now = float(time.monotonic() if now is None else now)
        event_name = str(event or "")
        if event_name not in {"chat", "member"}:
            return []

        ident = chat_identity(data)
        if ident.is_moderator:
            self._note_mod(ident, now)
            if self.enabled():
                return self._flush_one_pending(now)
            return []

        if event_name != "chat" or not self.enabled() or ident.is_owner or not ident.user_id:
            return []

        exempt = {
            _handle(value).casefold()
            for value in str(self.settings.get("moderation_exempt_handles", "")).split(",")
            if str(value).strip()
        }
        if ident.handle.casefold() in exempt:
            return []

        rule_name = self._rule_match(ident, now)
        if not rule_name:
            return []

        previous_at = float(self._last_warning_at.get(ident.user_id, 0.0))
        if previous_at > 0 and now - previous_at < self._warning_cooldown():
            self._activity.append((now, f"Suppressed duplicate warning for @{ident.handle}"))
            return []

        current = int(self._warnings.get(ident.user_id, 0))
        if current >= _WARNING_LIMIT:
            return []

        count = current + 1
        self._warnings[ident.user_id] = count
        self._last_warning_at[ident.user_id] = now
        self._last_rule[ident.user_id] = rule_name
        self._last_handle[ident.user_id] = ident.handle
        mods = self._active_mods(now)
        actions = [self._warning_action(ident, count, rule_name, bool(mods))]
        self._activity.append((now, f"Warning {count}/3 for @{ident.handle}: {rule_name}"))

        if count == _WARNING_LIMIT:
            offender = {
                "user_id": ident.user_id,
                "handle": ident.handle,
                "display_name": ident.display_name,
                "rule": rule_name,
                "created_at": now,
            }
            if mods:
                actions.append(self._escalation(offender, mods[0]))
                self._activity.append((
                    now,
                    f"Escalation queued for @{ident.handle} to @{mods[0].get('handle', 'mod')}",
                ))
            else:
                self._pending[ident.user_id] = offender
                self._activity.append((now, f"Escalation pending for @{ident.handle}; no active moderator"))
        return actions

    def snapshot(self, *, now: float | None = None) -> dict:
        with self._lock:
            return self._snapshot_locked(now=now)

    def _snapshot_locked(self, *, now: float | None = None) -> dict:
        now = float(time.monotonic() if now is None else now)
        mods = self._active_mods(now)
        warnings = [
            {
                "user_id": user_id,
                "count": count,
                "rule": self._last_rule.get(user_id, ""),
                "handle": self._last_handle.get(user_id, user_id),
                "pending": user_id in self._pending,
            }
            for user_id, count in self._warnings.items()
        ]
        return {
            "enabled": self.enabled(),
            "warning_limit": _WARNING_LIMIT,
            "warnings": warnings,
            "warning_users": len(warnings),
            "pending_escalations": len(self._pending),
            "moderators": [dict(item) for item in mods],
            "active_moderators": len(mods),
            "rules": [rule.name for rule in parse_rules(self.settings.get("moderation_rules_text", ""))],
            "activity": list(self._activity)[-40:],
        }
