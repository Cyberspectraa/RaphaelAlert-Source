"""Deterministic TikTok LIVE moderation state for Raphael Live Guardian.

The engine never performs TikTok moderation actions directly. It only produces
bounded chat messages for an outbound bridge. Human moderators retain the final
decision to mute or otherwise moderate a viewer.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import difflib
import re
import threading
import time
import unicodedata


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


def _spam_signature(value: str) -> str:
    """Normalize cosmetic changes so trivial spam variants still compare alike."""
    text = _norm(value)
    text = re.sub(r"(\w)\1{2,}", r"\1\1", text)
    text = re.sub(r"[^\w@#]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _similarity(left: str, right: str) -> float:
    a, b = _spam_signature(left), _spam_signature(right)
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _symbol_count(value: str) -> int:
    total = 0
    for ch in str(value or ""):
        category = unicodedata.category(ch)
        code = ord(ch)
        if category in {"So", "Sk"} or 0x1F000 <= code <= 0x1FAFF:
            total += 1
    return total


def _spam_profile(value: str) -> dict:
    name = str(value or "Balanced").strip().title()
    profiles = {
        "Relaxed": {
            "flood_count": 8, "flood_window": 10.0,
            "similar_count": 4, "similar_window": 25.0, "similarity": 0.88,
            "mention_limit": 7, "symbol_limit": 14,
            "repeat_char_limit": 12, "caps_letters": 24, "caps_ratio": 0.92,
        },
        "Balanced": {
            "flood_count": 6, "flood_window": 8.0,
            "similar_count": 3, "similar_window": 20.0, "similarity": 0.84,
            "mention_limit": 5, "symbol_limit": 10,
            "repeat_char_limit": 9, "caps_letters": 18, "caps_ratio": 0.86,
        },
        "Strict": {
            "flood_count": 5, "flood_window": 8.0,
            "similar_count": 3, "similar_window": 15.0, "similarity": 0.78,
            "mention_limit": 4, "symbol_limit": 8,
            "repeat_char_limit": 7, "caps_letters": 14, "caps_ratio": 0.80,
        },
    }
    return profiles.get(name, profiles["Balanced"])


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
    handle: str = ""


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
    """Session-scoped three-warning moderation state.

    Warning counts are committed only after the outbound chat bridge confirms
    successful delivery. Failed warnings do not silently advance the ladder,
    and failed moderator escalations remain pending for a later moderator event.
    """

    def __init__(self, settings: dict | None = None):
        self.settings = dict(settings or {})
        self._lock = threading.RLock()
        self._warnings: dict[str, int] = {}
        self._last_warning_at: dict[str, float] = {}
        self._last_rule: dict[str, str] = {}
        self._last_handle: dict[str, str] = {}
        self._warning_inflight: dict[str, GuardianAction] = {}
        self._moderators: dict[str, dict] = {}
        self._pending: dict[str, dict] = {}
        self._escalation_inflight: set[str] = set()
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
            self._warning_inflight.clear()
            self._pending.clear()
            self._escalation_inflight.clear()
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
        previous = self._moderators.get(ident.user_id)
        was_stale = True
        if isinstance(previous, dict):
            try:
                was_stale = now - float(previous.get("last_seen", 0.0)) >= self._presence_seconds()
            except Exception:
                was_stale = True
        self._moderators[ident.user_id] = {
            "user_id": ident.user_id,
            "handle": ident.handle,
            "display_name": ident.display_name,
            "last_seen": now,
        }
        if previous is None or was_stale:
            self._activity.append((now, f"Moderator present: @{ident.handle}"))

    def _rule_match(self, ident: ChatIdentity, now: float) -> str:
        text = _norm(ident.text)
        if not text:
            return ""

        # Keep a bounded behavioural history for every chat message. This is
        # intentionally independent from custom phrase rules so changing one
        # character or punctuation mark cannot reset anti-spam state.
        history = self._recent_messages.setdefault(ident.user_id, deque(maxlen=40))
        history.append((now, text))
        while history and history[0][0] < now - 120.0:
            history.popleft()

        # Explicit owner-configured rules win because they give the most useful
        # reason when both a content rule and a spam detector match.
        for rule in parse_rules(self.settings.get("moderation_rules_text", "")):
            for term in rule.terms:
                if term in text:
                    return rule.name

        if bool(self.settings.get("moderation_behavior_spam_enabled", True)):
            profile = _spam_profile(self.settings.get("moderation_spam_sensitivity", "Balanced"))

            recent_flood = [row for row in history if row[0] >= now - profile["flood_window"]]
            if len(recent_flood) >= profile["flood_count"]:
                history.clear()
                return "No chat flooding"

            signature = _spam_signature(text)
            if len(signature) >= 6:
                similar = 0
                for ts, previous in history:
                    if ts < now - profile["similar_window"]:
                        continue
                    if _similarity(text, previous) >= profile["similarity"]:
                        similar += 1
                if similar >= profile["similar_count"]:
                    history.clear()
                    return "No copy-paste spam"

            mentions = re.findall(r"(?<!\w)@[A-Za-z0-9._]{2,30}", ident.text)
            if len(mentions) >= profile["mention_limit"]:
                history.clear()
                return "No mass mentions"

            symbols = _symbol_count(ident.text)
            visible = max(1, len(re.sub(r"\s+", "", ident.text)))
            if symbols >= profile["symbol_limit"] and symbols / visible >= 0.45:
                history.clear()
                return "No emoji/symbol walls"

            longest_repeat = max(
                (len(match.group(0)) for match in re.finditer(r"(.)\1+", text)),
                default=0,
            )
            if longest_repeat >= profile["repeat_char_limit"]:
                history.clear()
                return "No repeated-character spam"

            letters = [ch for ch in ident.text if ch.isalpha()]
            if len(letters) >= profile["caps_letters"]:
                upper = sum(1 for ch in letters if ch.isupper())
                if upper / len(letters) >= profile["caps_ratio"]:
                    history.clear()
                    return "No caps flooding"

        if bool(self.settings.get("moderation_repeat_spam_enabled", True)):
            try:
                repeat_count = max(2, min(8, int(self.settings.get("moderation_repeat_count", 3))))
                window = max(5.0, min(120.0, float(self.settings.get("moderation_repeat_window_seconds", 20.0))))
            except Exception:
                repeat_count, window = 3, 20.0
            same = sum(1 for ts, msg in history if ts >= now - window and msg == text)
            if same >= repeat_count and len(text) >= 2:
                history.clear()
                return "No repeated spam"
        return ""

    def _warning_action(self, ident: ChatIdentity, count: int, rule_name: str) -> GuardianAction:
        if count < _WARNING_LIMIT:
            message = f'@{ident.handle} Warning {count}/{_WARNING_LIMIT}: please follow the LIVE rule "{rule_name}".'
        else:
            message = f"@{ident.handle} Warning 3/3: repeated rule breaking has been flagged for moderator review."
        return GuardianAction(
            "warning", message, ident.user_id, count, rule_name, "", ident.handle
        )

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
            user_handle,
        )

    def _propose_one_pending_escalation(self, now: float) -> list[GuardianAction]:
        mods = self._active_mods(now)
        if not mods or not self._pending:
            return []
        offender_id = next(
            (key for key in self._pending if key not in self._escalation_inflight),
            None,
        )
        if offender_id is None:
            return []
        offender = self._pending[offender_id]
        self._escalation_inflight.add(offender_id)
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
                return self._propose_one_pending_escalation(now)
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

        if ident.user_id in self._warning_inflight:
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
        action = self._warning_action(ident, count, rule_name)
        self._warning_inflight[ident.user_id] = action
        self._activity.append((now, f"Warning {count}/3 queued for @{ident.handle}: {rule_name}"))
        return [action]

    def confirm_delivery(
        self,
        action: GuardianAction,
        success: bool,
        *,
        now: float | None = None,
    ) -> list[GuardianAction]:
        """Commit or roll back Guardian state after the chat bridge reports delivery."""
        now = float(time.monotonic() if now is None else now)
        with self._lock:
            if not isinstance(action, GuardianAction):
                return []

            if action.kind == "warning":
                expected = self._warning_inflight.get(action.user_id)
                if expected != action:
                    return []
                self._warning_inflight.pop(action.user_id, None)
                if not success:
                    self._activity.append((
                        now,
                        f"Warning delivery failed for @{action.handle or 'viewer'}; count unchanged",
                    ))
                    return []

                previous = int(self._warnings.get(action.user_id, 0))
                if action.warning_count != previous + 1 or action.warning_count > _WARNING_LIMIT:
                    self._activity.append((now, "Ignored stale Guardian warning delivery confirmation"))
                    return []

                self._warnings[action.user_id] = action.warning_count
                self._last_warning_at[action.user_id] = now
                self._last_rule[action.user_id] = action.rule_name
                self._last_handle[action.user_id] = action.handle
                self._activity.append((
                    now,
                    f"Warning {action.warning_count}/3 delivered to @{action.handle or 'viewer'}",
                ))

                if action.warning_count == _WARNING_LIMIT:
                    self._pending[action.user_id] = {
                        "user_id": action.user_id,
                        "handle": action.handle,
                        "display_name": action.handle,
                        "rule": action.rule_name,
                        "created_at": now,
                    }
                    followups = self._propose_one_pending_escalation(now)
                    if not followups:
                        self._activity.append((
                            now,
                            f"Escalation pending for @{action.handle or 'viewer'}; no active moderator",
                        ))
                    return followups
                return []

            if action.kind == "escalation":
                self._escalation_inflight.discard(action.user_id)
                if success:
                    self._pending.pop(action.user_id, None)
                    self._activity.append((
                        now,
                        f"Moderator escalation delivered for @{action.handle or 'viewer'}",
                    ))
                else:
                    self._activity.append((
                        now,
                        f"Moderator escalation delivery failed for @{action.handle or 'viewer'}; still pending",
                    ))
                return []

            return []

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
            "warnings_inflight": len(self._warning_inflight),
            "pending_escalations": len(self._pending),
            "escalations_inflight": len(self._escalation_inflight),
            "moderators": [dict(item) for item in mods],
            "active_moderators": len(mods),
            "rules": [rule.name for rule in parse_rules(self.settings.get("moderation_rules_text", ""))],
            "behavior_spam_enabled": bool(self.settings.get("moderation_behavior_spam_enabled", True)),
            "spam_sensitivity": str(self.settings.get("moderation_spam_sensitivity", "Balanced")),
            "activity": list(self._activity)[-40:],
        }
