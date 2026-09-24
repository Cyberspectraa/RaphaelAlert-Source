"""Pure, source-aware Twitch EventSub adapter.

Only the six explicitly supported event types can become immutable internal
alerts. Viewer-entered messages, raw EventSub dicts and credentials never reach
Raphael's speech pipeline. This module has no Tk, networking or app imports.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Callable, Mapping


_EVENT_TYPES = {
    ('channel.follow', '2'): 'follow',
    ('channel.subscribe', '1'): 'subscription',
    ('channel.subscription.gift', '1'): 'gift_subscription',
    ('channel.raid', '1'): 'raid',
    ('channel.cheer', '1'): 'cheer',
    ('channel.channel_points_custom_reward_redemption.add', '1'): 'redemption',
}
_MAX_COUNT = 1_000_000
# Used only if Raphael's existing speakable_username formatter is not injected.
# The integration passes that existing formatter to avoid diverging live rules.
_SPEECH_BLOCKED = (
    'nigger', 'nigga', 'faggot', 'tranny', 'wetback', 'raghead',
    'sandnigger', 'heilhitler', 'killjews', 'whitepower', 'motherfucker', 'fuck',
)
_SPEECH_BLOCKED_WORDS = {
    'fag', 'kike', 'chink', 'spic', 'coon', 'gook', 'cunt', 'whore',
    'slut', 'bitch', 'pussy', 'cock', 'rape',
}
_LEET = str.maketrans({'0': 'o', '1': 'i', '3': 'e', '4': 'a',
                       '5': 's', '7': 't', '@': 'a', '$': 's', '!': 'i', '+': 't'})


@dataclass(frozen=True)
class TwitchAlert:
    category: str
    broadcaster_id: str
    user: str
    count: int = 1
    reward_id: str = ''
    reward_title: str = ''
    anonymous: bool = False


def _id(value: object, *, numeric: bool = False) -> bool:
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        return False
    return bool(re.fullmatch(r'[0-9]+' if numeric else r'[A-Za-z0-9_-]+', value))


def _count(value: object) -> bool:
    return type(value) is int and 1 <= value <= _MAX_COUNT


def _display(value: object, limit: int) -> bool:
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def normalise_event(type: str, version: str, event: dict,
                    broadcaster_id: str, enabled_reward_ids) -> TwitchAlert | None:
    """Validate a Twitch event and drop all fields except approved alert data.

    The EventSub transport is responsible for verifying message/subscription IDs
    and deduplicating delivery envelopes before calling this adapter.
    """
    category = _EVENT_TYPES.get((type, version)) if isinstance(type, str) and isinstance(version, str) else None
    if not category or not isinstance(event, dict) or not _id(broadcaster_id, numeric=True):
        return None
    recipient = ('to_broadcaster_user_id' if category == 'raid'
                 else 'broadcaster_user_id')
    if event.get(recipient) != broadcaster_id or not _id(event.get(recipient), numeric=True):
        return None

    if category == 'raid':
        if not _id(event.get('from_broadcaster_user_id'), numeric=True):
            return None
        name = event.get('from_broadcaster_user_name')
        if not _display(name, 80) or not _count(event.get('viewers')):
            return None
        return TwitchAlert(category, broadcaster_id, name, event['viewers'])

    if category == 'subscription' and event.get('is_gift') is not False:
        # A gift generates recipient channel.subscribe events; only the separate
        # channel.subscription.gift summary should be announced.
        return None
    anonymous = False
    if category in ('gift_subscription', 'cheer'):
        anonymous = event.get('is_anonymous')
        if type(anonymous) is not bool:
            return None
    count = 1
    if category == 'gift_subscription':
        count = event.get('total')
    elif category == 'cheer':
        count = event.get('bits')
    if not _count(count):
        return None

    name = 'Anonymous viewer' if anonymous else event.get('user_name')
    if not _display(name, 80):
        return None
    if not anonymous and not _id(event.get('user_id'), numeric=True):
        return None

    reward_id = reward_title = ''
    if category == 'redemption':
        reward = event.get('reward')
        if not isinstance(reward, dict):
            return None
        reward_id, reward_title = reward.get('id'), reward.get('title')
        if (not _id(reward_id) or not _display(reward_title, 120)
                or not isinstance(enabled_reward_ids, (set, frozenset, list, tuple))
                or reward_id not in enabled_reward_ids):
            return None
    return TwitchAlert(category, broadcaster_id, name, count,
                       reward_id, reward_title, anonymous)


def _speech_text(value: str, max_len: int = 80) -> str:
    normal = unicodedata.normalize('NFKD', unicodedata.normalize('NFKC', value))
    letters = []
    for char in normal:
        kind = unicodedata.category(char)
        if kind.startswith(('L', 'N')):
            letters.append(char)
        elif char in "'’":
            letters.append("'")
        elif kind.startswith(('P', 'Z')) or char in '_-&+':
            letters.append(' ')
    return re.sub(r'\s+', ' ', ''.join(letters)).strip(" '-")[:max_len]


def _unsafe(value: str, settings: Mapping) -> bool:
    if settings.get('username_safety_filter_enabled', True) is False:
        return False
    normalized = unicodedata.normalize('NFKD', unicodedata.normalize('NFKC', value)).casefold().translate(_LEET)
    normalized = ''.join(ch for ch in normalized if not unicodedata.category(ch).startswith('M'))
    spaced = re.sub(r'[^a-z0-9]+', ' ', normalized).strip()
    compact = spaced.replace(' ', '')
    if any(term in compact for term in _SPEECH_BLOCKED):
        return True
    words = set(spaced.split())
    if any(term in words or term == compact for term in _SPEECH_BLOCKED_WORDS):
        return True
    extra = settings.get('username_safety_extra_blocked_terms', '')
    entries = extra if isinstance(extra, (list, tuple, set)) else re.split(r'[,;\n]+', str(extra or ''))
    for item in entries:
        needle = re.sub(r'[^a-z0-9]+', '', _speech_text(str(item)).casefold().translate(_LEET))
        if needle and needle in compact:
            return True
    return False


def compose_twitch(alert: TwitchAlert, settings: Mapping,
                   name_formatter: Callable | None = None) -> str:
    """Deterministic local wording; stage 5 injects app.speakable_username.

    The only viewer-derived input read here is the validated name and, for an
    explicitly selected redemption, its bounded reward title. No chat/user_input.
    """
    if not isinstance(alert, TwitchAlert) or alert.category not in _EVENT_TYPES.values():
        raise ValueError('Unsupported Twitch alert')
    if alert.anonymous:
        user = 'an anonymous viewer'
    else:
        proposed = (name_formatter(alert.user, settings) if name_formatter
                    else _speech_text(alert.user))
        user = _speech_text(str(proposed or 'Viewer')) or 'Viewer'
        if _unsafe(alert.user, settings) or _unsafe(user, settings):
            user = 'Viewer'
    prefix = 'Notice. ' if settings.get('notice_enabled', True) else ''
    if alert.category == 'follow':
        tail = f'Twitch follow from {user}.'
    elif alert.category == 'subscription':
        tail = f'{user} subscribed on Twitch.'
    elif alert.category == 'gift_subscription':
        tail = f'{user} gifted {alert.count} Twitch subscription' + ('s.' if alert.count != 1 else '.')
    elif alert.category == 'raid':
        tail = f'{user} raided with {alert.count} viewer' + ('s.' if alert.count != 1 else '.')
    elif alert.category == 'cheer':
        tail = f'{user} cheered {alert.count} Bits on Twitch.'
    else:
        title = _speech_text(alert.reward_title, max_len=120)
        if not title or _unsafe(title, settings):
            title = 'a channel point reward'
        tail = f'{user} redeemed {title} on Twitch.'
    return prefix + tail
