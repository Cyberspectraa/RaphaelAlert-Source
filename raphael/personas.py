"""Deterministic assistant personas for Raphael Alert.

User profiles own settings/account isolation. Assistant personas are only the
spoken identity layered on top of a user profile.
"""
from __future__ import annotations

from collections.abc import Mapping


PERSONAS = {
    "default": {
        "label": "Default",
        "voice_preferences": (),
        "pace_offset": 0,
    },
    "raphael": {
        "label": "Raphael",
        "voice_preferences": ("jenny", "aria", "zira", "hazel"),
        "pace_offset": 0,
    },
    "hyperactive_robot": {
        "label": "Hyperactive Robot",
        "voice_preferences": ("david", "mark", "guy", "george", "richard"),
        "pace_offset": 24,
    },
}

_LABEL_TO_ID = {row["label"].casefold(): key for key, row in PERSONAS.items()}


def normalize_persona(value) -> str:
    """Return a supported persona id.

    Missing/unknown values deliberately fall back to Raphael so pre-persona
    settings preserve the application's historical spoken behaviour. Fresh
    profiles explicitly persist the default persona through normal settings.
    """
    if isinstance(value, Mapping):
        value = value.get("assistant_persona")
    key = str(value or "").strip().casefold()
    return key if key in PERSONAS else "raphael"


def persona_label(value) -> str:
    return PERSONAS[normalize_persona(value)]["label"]


def persona_choices() -> tuple[str, ...]:
    return tuple(row["label"] for row in PERSONAS.values())


def persona_id_from_label(label: str) -> str:
    return _LABEL_TO_ID.get(str(label or "").strip().casefold(), "default")


def voice_preferences(value) -> tuple[str, ...]:
    return tuple(PERSONAS[normalize_persona(value)]["voice_preferences"])


def pace_offset(value) -> int:
    return int(PERSONAS[normalize_persona(value)]["pace_offset"])


def _mode(value: str) -> str:
    shown = str(value or "Balanced").strip().title()
    return shown if shown in {"Precise", "Balanced", "Characterful"} else "Balanced"


def _join(items) -> str:
    values = [str(x).strip() for x in items if str(x).strip()]
    if not values:
        return ""
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return f"{values[0]} and {values[1]}"
    return ", ".join(values[:-1]) + f", and {values[-1]}"


def compose_follow(persona, names, *, mode="Balanced", notice=True, formal=True, total=None) -> str:
    persona = normalize_persona(persona)
    mode = _mode(mode)
    names = [str(x).strip() for x in names if str(x).strip()]
    total = max(len(names), int(total or len(names) or 0))
    if total <= 0:
        return ""

    if persona == "default":
        if total == 1 and names:
            line = f"{names[0]} followed the stream."
            return line if mode == "Precise" else line + " Welcome!"
        subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} people"
        line = f"{subject} followed the stream."
        return line if mode == "Precise" else line + " Welcome!"

    if persona == "hyperactive_robot":
        if total == 1 and names:
            user = names[0]
            if mode == "Precise":
                return f"{user} followed the stream. Woo!"
            if mode == "Characterful":
                return (
                    f"Hey, {user}! New follower detected! Welcome aboard! "
                    "My popularity sensors are having a fantastic day."
                )
            return f"Hey, {user}! New follower detected! Welcome aboard!"
        subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} new people"
        if mode == "Precise":
            return f"{subject} followed the stream. Woo!"
        if mode == "Characterful":
            return f"Incoming followers! {subject} just joined us. Welcome aboard! The sensors are going wild."
        return f"Incoming followers! {subject} just joined us. Welcome aboard!"

    prefix = "Notice. " if notice else ""
    if total == 1 and names:
        user = names[0]
        subject = f"The individual known as {user}" if formal else user
        line = f"{prefix}{subject} has followed the stream."
        if mode == "Precise":
            return line
        if mode == "Characterful":
            return line + " Welcome. A sound decision."
        return line + " Welcome."
    subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} individuals"
    line = f"{prefix}{subject} have followed the stream."
    if mode == "Precise":
        return line
    if mode == "Characterful":
        return line + " Welcome. Your presence has been registered."
    return line + " Welcome."


def compose_gift(
    persona,
    names,
    gifts_text,
    *,
    mode="Balanced",
    notice=True,
    formal=True,
    total=None,
) -> str:
    persona = normalize_persona(persona)
    mode = _mode(mode)
    names = [str(x).strip() for x in names if str(x).strip()]
    total = max(len(names), int(total or len(names) or 0))
    gifts_text = str(gifts_text or "a gift").strip()

    if persona == "default":
        if total <= 1 and names:
            line = f"{names[0]} sent {gifts_text}."
            return line if mode == "Precise" else line + " Thank you!"
        subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} viewers"
        line = f"Gifts came in from {subject}."
        return line if mode == "Precise" else line + " Thank you all!"

    if persona == "hyperactive_robot":
        if total <= 1 and names:
            user = names[0]
            if mode == "Precise":
                return f"{user} sent {gifts_text}. Thanks!"
            if mode == "Characterful":
                return (
                    f"Whoa! {user} sent {gifts_text}! Thank you! "
                    "My gratitude circuits are officially overloaded."
                )
            return f"Whoa! {user} sent {gifts_text}! Thank you!"
        subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} generous viewers"
        if mode == "Precise":
            return f"Gifts received from {subject}. Thanks!"
        if mode == "Characterful":
            return f"Gift storm! Gifts came in from {subject}! Thank you all! My circuits approve."
        return f"Gift storm! Gifts came in from {subject}! Thank you all!"

    prefix = "Notice. " if notice else ""
    if total <= 1 and names:
        user = names[0]
        subject = f"The individual known as {user}" if formal else user
        line = f"{prefix}{subject} has sent {gifts_text}."
        if mode == "Precise":
            return line
        if mode == "Characterful":
            return line + " Contribution acknowledged. Thank you."
        return line + " Thank you."
    subject = _join(names) if names and len(names) == total and total <= 4 else f"{total} individuals"
    line = f"{prefix}Gifts have been received from {subject}."
    if mode == "Precise":
        return line
    if mode == "Characterful":
        return line + " Contributions acknowledged. Thank you all."
    return line + " Thank you all."


def compose_moderator_join(persona, user, mode="Balanced", *, notice=True) -> str:
    persona = normalize_persona(persona)
    mode = _mode(mode)
    user = str(user or "Moderator").strip() or "Moderator"
    if persona == "default":
        line = f"Moderator {user} joined the stream."
        return line if mode == "Precise" else line + " Welcome."
    if persona == "hyperactive_robot":
        if mode == "Precise":
            return f"Moderator {user} joined the stream."
        if mode == "Characterful":
            return f"Security bot detected! Moderator {user} just joined. Everybody act natural."
        return f"Security bot detected! Moderator {user} just joined."
    prefix = "Notice. " if notice else ""
    line = f"{prefix}Moderator {user} has joined the stream."
    return line + (" Authority confirmed." if mode == "Characterful" else "")


def compose_twitch_persona(
    persona,
    category,
    user,
    *,
    count=1,
    reward_title="",
    mode="Balanced",
    notice=True,
) -> str:
    persona = normalize_persona(persona)
    mode = _mode(mode)
    user = str(user or "Viewer").strip() or "Viewer"
    count = max(1, int(count or 1))
    title = str(reward_title or "a channel point reward").strip() or "a channel point reward"

    if persona == "hyperactive_robot":
        if category == "follow":
            return f"Twitch follower detected! {user}, welcome aboard!"
        if category == "subscription":
            return f"Subscription acquired! {user} subscribed on Twitch! Excellent!"
        if category == "gift_subscription":
            noun = "subscription" if count == 1 else "subscriptions"
            return f"Whoa! {user} gifted {count} Twitch {noun}! Heroic!"
        if category == "raid":
            noun = "viewer" if count == 1 else "viewers"
            return f"Incoming raid! {user} brought {count} {noun}! Everybody look busy!"
        if category == "cheer":
            return f"Bits detected! {user} cheered {count} Bits! My circuits approve!"
        return f"Button pressed! {user} redeemed {title} on Twitch!"

    if persona == "default":
        if category == "follow":
            return f"{user} followed on Twitch. Welcome!"
        if category == "subscription":
            return f"{user} subscribed on Twitch. Thank you!"
        if category == "gift_subscription":
            noun = "subscription" if count == 1 else "subscriptions"
            return f"{user} gifted {count} Twitch {noun}. Thank you!"
        if category == "raid":
            noun = "viewer" if count == 1 else "viewers"
            return f"{user} raided with {count} {noun}. Welcome!"
        if category == "cheer":
            return f"{user} cheered {count} Bits on Twitch. Thank you!"
        return f"{user} redeemed {title} on Twitch."

    prefix = "Notice. " if notice else ""
    if category == "follow":
        tail = f"Twitch follow from {user}."
    elif category == "subscription":
        tail = f"{user} subscribed on Twitch."
    elif category == "gift_subscription":
        tail = f"{user} gifted {count} Twitch subscription" + ("s." if count != 1 else ".")
    elif category == "raid":
        tail = f"{user} raided with {count} viewer" + ("s." if count != 1 else ".")
    elif category == "cheer":
        tail = f"{user} cheered {count} Bits on Twitch."
    else:
        tail = f"{user} redeemed {title} on Twitch."
    return prefix + tail
