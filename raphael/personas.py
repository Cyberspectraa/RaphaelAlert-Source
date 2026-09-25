"""Deterministic assistant personas for Raphael Alert.

A persona owns its spoken identity, preferred Windows voice, voice processing
preset, motion profile and capture visual. User controls stay limited to useful
cross-persona tuning such as base pace, volume and expression level.
"""
from __future__ import annotations

from collections.abc import Mapping


PERSONA_EXPRESSIONS = ("Precise", "Balanced", "Characterful")
DEFAULT_VOICE_GENDERS = ("Female", "Male")

PERSONAS = {
    "default": {
        "label": "Default",
        "description": "Neutral stream announcer with clean wording and a minimal responsive visual.",
        "voice_preferences": (),
        "pace_offset": 0,
        "visual_profile": "clean_orb",
        "visual_motion": {"outer_speed": 7.0, "inner_speed": -2.0},
        "voice_effects": {
            "echo_enabled": False,
            "echo_delay_ms": 0,
            "echo_mix": 0.0,
            "echo_decay": 0.0,
        },
    },
    "raphael": {
        "label": "Raphael",
        "description": "Calm, precise and formal with the classic cyan/amber seal visual.",
        "voice_preferences": ("jenny", "aria", "zira", "hazel"),
        "pace_offset": 0,
        "visual_profile": "raphael_seal",
        "visual_motion": {"outer_speed": 10.0, "inner_speed": -3.5},
        "voice_effects": {
            "echo_enabled": True,
            "echo_delay_ms": 48,
            "echo_mix": 0.045,
            "echo_decay": 0.07,
        },
    },
    "hyperactive_robot": {
        "label": "Hyperactive Robot",
        "description": "Fast, excitable robot banter with a male voice and the clean orb visual recoloured in warm amber/gold.",
        "voice_preferences": ("david", "mark", "guy", "george", "richard"),
        "pace_offset": 24,
        "visual_profile": "clean_orb_robot",
        "visual_motion": {"outer_speed": 7.0, "inner_speed": -2.0},
        "voice_effects": {
            "echo_enabled": True,
            "echo_delay_ms": 24,
            "echo_mix": 0.12,
            "echo_decay": 0.20,
        },
    },
}

_LABEL_TO_ID = {row["label"].casefold(): key for key, row in PERSONAS.items()}


def normalize_persona(value) -> str:
    """Return a supported persona id.

    Missing/unknown values fall back to Raphael so upgrades from pre-persona
    public builds preserve the established voice instead of silently changing it.
    """
    if isinstance(value, Mapping):
        value = value.get("assistant_persona")
    key = str(value or "").strip().casefold()
    return key if key in PERSONAS else "raphael"


def persona_label(value) -> str:
    return PERSONAS[normalize_persona(value)]["label"]


def persona_description(value) -> str:
    return str(PERSONAS[normalize_persona(value)]["description"])


def persona_choices() -> tuple[str, ...]:
    return tuple(row["label"] for row in PERSONAS.values())


def persona_id_from_label(label: str) -> str:
    return _LABEL_TO_ID.get(str(label or "").strip().casefold(), "default")


def voice_preferences(value) -> tuple[str, ...]:
    return tuple(PERSONAS[normalize_persona(value)]["voice_preferences"])


def default_voice_gender(value) -> str:
    """Return the user's Default-persona voice choice."""
    if isinstance(value, Mapping):
        raw = value.get("default_voice_gender")
    else:
        raw = value
    shown = str(raw or "Female").strip().title()
    return shown if shown in DEFAULT_VOICE_GENDERS else "Female"


def voice_gender_preference(value) -> str | None:
    """Return a persona-owned SAPI gender requirement when one applies.

    Hyperactive Robot is intentionally male. Default is user-selectable.
    Raphael keeps its established name-based voice selection unchanged.
    """
    persona = normalize_persona(value)
    if persona == "hyperactive_robot":
        return "Male"
    if persona == "default":
        return default_voice_gender(value if isinstance(value, Mapping) else None)
    return None


def pace_offset(value) -> int:
    return int(PERSONAS[normalize_persona(value)]["pace_offset"])


def persona_visual_profile(value) -> str:
    return str(PERSONAS[normalize_persona(value)]["visual_profile"])


def visual_motion(value) -> dict:
    return dict(PERSONAS[normalize_persona(value)]["visual_motion"])


def voice_effects(value) -> dict:
    return dict(PERSONAS[normalize_persona(value)]["voice_effects"])


def persona_expression(value) -> str:
    """Return the shared persona-expression level.

    The old private/public setting name is accepted only as a migration input.
    New saves use persona_expression.
    """
    if isinstance(value, Mapping):
        raw = value.get("persona_expression")
        if raw is None:
            raw = value.get("raphael_personality_mode")
    else:
        raw = value
    shown = str(raw or "Balanced").strip().title()
    return shown if shown in PERSONA_EXPRESSIONS else "Balanced"


def _join(items) -> str:
    values = [str(x).strip() for x in items if str(x).strip()]
    if not values:
        return ""
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return f"{values[0]} and {values[1]}"
    return ", ".join(values[:-1]) + f", and {values[-1]}"


def compose_follow(persona, names, *, expression="Balanced", total=None, **_legacy) -> str:
    persona = normalize_persona(persona)
    expression = persona_expression(expression)
    names = [str(x).strip() for x in names if str(x).strip()]
    total = max(len(names), int(total or len(names) or 0))
    if total <= 0:
        return ""

    if persona == "default":
        if total == 1 and names:
            if expression == "Precise":
                return f"{names[0]} followed the stream."
            if expression == "Characterful":
                return f"{names[0]} followed the stream. Welcome, {names[0]}!"
            return f"{names[0]} followed the stream. Welcome!"
        subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} people"
        return f"{subject} followed the stream." if expression == "Precise" else f"{subject} followed the stream. Welcome!"

    if persona == "hyperactive_robot":
        if total == 1 and names:
            user = names[0]
            if expression == "Precise":
                return f"Follower detected: {user}."
            if expression == "Characterful":
                return f"Hey, {user}! New follower detected! Welcome aboard! My popularity sensors are having a fantastic day."
            return f"Hey, {user}! New follower detected! Welcome aboard!"
        subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} new people"
        if expression == "Precise":
            return f"Follower burst detected: {subject}."
        if expression == "Characterful":
            return f"Incoming followers! {subject} just joined us. Welcome aboard! The sensors are going wild."
        return f"Incoming followers! {subject} just joined us. Welcome aboard!"

    if total == 1 and names:
        user = names[0]
        if expression == "Precise":
            return f"Notice. {user} followed the stream."
        if expression == "Characterful":
            return f"Notice. The individual known as {user} has followed the stream. Welcome. A sound decision."
        return f"Notice. {user} has followed the stream. Welcome."
    subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} individuals"
    if expression == "Precise":
        return f"Notice. {subject} followed the stream."
    if expression == "Characterful":
        return f"Notice. {subject} have followed the stream. Welcome. Your presence has been registered."
    return f"Notice. {subject} have followed the stream. Welcome."


def compose_gift(persona, names, gifts_text, *, expression="Balanced", total=None, **_legacy) -> str:
    persona = normalize_persona(persona)
    expression = persona_expression(expression)
    names = [str(x).strip() for x in names if str(x).strip()]
    total = max(len(names), int(total or len(names) or 0))
    gifts_text = str(gifts_text or "a gift").strip()

    if persona == "default":
        if total <= 1 and names:
            line = f"{names[0]} sent {gifts_text}."
            return line if expression == "Precise" else line + " Thank you!"
        subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} viewers"
        line = f"Gifts came in from {subject}."
        return line if expression == "Precise" else line + " Thank you all!"

    if persona == "hyperactive_robot":
        if total <= 1 and names:
            user = names[0]
            if expression == "Precise":
                return f"Gift detected: {user} sent {gifts_text}."
            if expression == "Characterful":
                return f"Whoa! {user} sent {gifts_text}! Thank you! My gratitude circuits are officially overloaded."
            return f"Whoa! {user} sent {gifts_text}! Thank you!"
        subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} generous viewers"
        if expression == "Precise":
            return f"Gift burst detected from {subject}."
        if expression == "Characterful":
            return f"Gift storm! Gifts came in from {subject}! Thank you all! My circuits approve."
        return f"Gift storm! Gifts came in from {subject}! Thank you all!"

    if total <= 1 and names:
        user = names[0]
        if expression == "Precise":
            return f"Notice. {user} sent {gifts_text}."
        subject = f"The individual known as {user}" if expression == "Characterful" else user
        line = f"Notice. {subject} has sent {gifts_text}."
        if expression == "Characterful":
            return line + " Contribution acknowledged. Thank you."
        return line + " Thank you."
    subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} individuals"
    line = f"Notice. Gifts have been received from {subject}."
    if expression == "Precise":
        return line
    if expression == "Characterful":
        return line + " Contributions acknowledged. Thank you all."
    return line + " Thank you all."


def compose_moderator_join(persona, user, expression="Balanced", **_legacy) -> str:
    persona = normalize_persona(persona)
    expression = persona_expression(expression)
    user = str(user or "Moderator").strip() or "Moderator"
    if persona == "default":
        return f"Moderator {user} joined the stream." + ("" if expression == "Precise" else " Welcome.")
    if persona == "hyperactive_robot":
        if expression == "Precise":
            return f"Moderator detected: {user}."
        if expression == "Characterful":
            return f"Security bot detected! Moderator {user} just joined. Everybody act natural."
        return f"Security bot detected! Moderator {user} just joined."
    if expression == "Precise":
        return f"Notice. Moderator {user} joined the stream."
    if expression == "Characterful":
        return f"Notice. Moderator {user} has joined the stream. Authority confirmed."
    return f"Notice. Moderator {user} has joined the stream."


def compose_tail(persona, user, tail, expression="Balanced") -> str:
    """Wrap a trusted deterministic event clause in the active persona cadence."""
    persona = normalize_persona(persona)
    expression = persona_expression(expression)
    user = str(user or "Viewer").strip() or "Viewer"
    tail = str(tail or "").strip()
    if persona == "default":
        return f"{user} {tail}".strip()
    if persona == "hyperactive_robot":
        robot_tail = tail
        if robot_tail.lower().startswith("has "):
            robot_tail = robot_tail[4:]
            return f"Hey, {user}! You {robot_tail}".strip()
        return f"Hey, {user}! {robot_tail}".strip()
    if expression == "Characterful":
        return f"Notice. The individual known as {user} {tail}".strip()
    return f"Notice. {user} {tail}".strip()


def compose_twitch_persona(
    persona,
    category,
    user,
    *,
    count=1,
    reward_title="",
    expression="Balanced",
    **_legacy,
) -> str:
    persona = normalize_persona(persona)
    expression = persona_expression(expression)
    user = str(user or "Viewer").strip() or "Viewer"
    count = max(1, int(count or 1))
    title = str(reward_title or "a channel point reward").strip() or "a channel point reward"
    sub_noun = "subscription" if count == 1 else "subscriptions"
    viewer_noun = "viewer" if count == 1 else "viewers"

    if persona == "hyperactive_robot":
        if expression == "Precise":
            if category == "follow":
                return f"Twitch follow detected: {user}."
            if category == "subscription":
                return f"Twitch subscription: {user}."
            if category == "gift_subscription":
                return f"{user} gifted {count} Twitch {sub_noun}."
            if category == "raid":
                return f"Raid detected: {user} with {count} {viewer_noun}."
            if category == "cheer":
                return f"{user} cheered {count} Bits."
            return f"{user} redeemed {title}."
        if category == "follow":
            line = f"Twitch follower detected! {user}, welcome aboard!"
            return line + (" Popularity sensors rising!" if expression == "Characterful" else "")
        if category == "subscription":
            line = f"Subscription acquired! {user} subscribed on Twitch! Excellent!"
            return line + (" The subscription counter is extremely pleased." if expression == "Characterful" else "")
        if category == "gift_subscription":
            line = f"Whoa! {user} gifted {count} Twitch {sub_noun}! Heroic!"
            return line + (" Generosity circuits overloaded!" if expression == "Characterful" else "")
        if category == "raid":
            line = f"Incoming raid! {user} brought {count} {viewer_noun}! Everybody look busy!"
            return line + (" I was definitely prepared for this." if expression == "Characterful" else "")
        if category == "cheer":
            line = f"Bits detected! {user} cheered {count} Bits! My circuits approve!"
            return line + (" Maximum approval achieved!" if expression == "Characterful" else "")
        line = f"Button pressed! {user} redeemed {title} on Twitch!"
        return line + (" Excellent button-pressing technique." if expression == "Characterful" else "")

    if persona == "default":
        if category == "follow":
            line = f"{user} followed on Twitch."
            return line if expression == "Precise" else line + (" Great to have you here!" if expression == "Characterful" else " Welcome!")
        if category == "subscription":
            line = f"{user} subscribed on Twitch."
            return line if expression == "Precise" else line + (" Thanks for the support!" if expression == "Characterful" else " Thank you!")
        if category == "gift_subscription":
            line = f"{user} gifted {count} Twitch {sub_noun}."
            return line if expression == "Precise" else line + (" Thanks for supporting the community!" if expression == "Characterful" else " Thank you!")
        if category == "raid":
            line = f"{user} raided with {count} {viewer_noun}."
            return line if expression == "Precise" else line + (" Thanks for bringing everyone over!" if expression == "Characterful" else " Welcome!")
        if category == "cheer":
            line = f"{user} cheered {count} Bits on Twitch."
            return line if expression == "Precise" else line + " Thank you!"
        line = f"{user} redeemed {title} on Twitch."
        return line if expression != "Characterful" else line + " Enjoy!"

    if category == "follow":
        tail = f"Twitch follow from {user}."
    elif category == "subscription":
        tail = f"{user} subscribed on Twitch."
    elif category == "gift_subscription":
        tail = f"{user} gifted {count} Twitch {sub_noun}."
    elif category == "raid":
        tail = f"{user} raided with {count} {viewer_noun}."
    elif category == "cheer":
        tail = f"{user} cheered {count} Bits on Twitch."
    else:
        tail = f"{user} redeemed {title} on Twitch."

    if expression == "Characterful":
        if category in {"subscription", "gift_subscription", "cheer"}:
            tail += " Contribution acknowledged."
        elif category == "raid":
            tail += " Incoming audience registered."
        elif category == "follow":
            tail += " Welcome."
        elif category == "redemption":
            tail += " Request registered."
    return "Notice. " + tail


def diagnostic_line(persona) -> str:
    persona = normalize_persona(persona)
    if persona == "default":
        return "Speech system test successful."
    if persona == "hyperactive_robot":
        return "Voice systems online! Test successful! Woo!"
    return "Notice. Speech system test successful."
