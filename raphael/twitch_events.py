"""Validate Twitch EventSub payloads into small immutable spoken-alert records.

Only supported event fields cross this boundary; no viewer-entered messages,
raw EventSub dicts, tokens, networking or GUI objects are retained.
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
# A conservative local fallback while independent adapter tests run. At live
# integration Raphael's existing speakable_username is passed in explicitly.
_BLOCKED_COMPACT = ('nigger', 'nigga', 'faggot', 'tranny', 'wetback', 'raghead',
                    'sandnigger', 'heilhitler', 'killjews', 'whitepower',
                    'motherfucker', 'fuck')
_BLOCKED_WORDS = frozenset(('fag', 'kike', 'chink', 'spic', 'coon', 'gook',
                            'cunt', 'whore', 'slut', 'bitch', 'pussy', 'cock', 'rape'))
_LEET = str.maketrans({'0': 'o', '1': 'i', '3': 'e', '4': 'a', '5': 's',
                       '7': 't', '@': 'a', '$': 's', '!': 'i', '+': 't'})


@dataclass(frozen=True)
class TwitchAlert:
    category: str
    broadcaster_id: str
    user: str
    count: int = 1
    reward_id: str = ''
    reward_title: str = ''
    anonymous: bool = False


def _valid_id(value, *, numeric=False):
    return (isinstance(value, str) and 1 <= len(value) <= 128 and
            re.fullmatch(r'[0-9]+' if numeric else r'[A-Za-z0-9_-]+', value) is not None)


def _count(value):
    return value.__class__ is int and 1 <= value <= _MAX_COUNT


def _display(value, limit):
    return isinstance(value, str) and 0 < len(value.strip()) <= limit and len(value) <= limit


def normalise_event(event_type: str, version: str, event: dict,
                    broadcaster_id: str, enabled_reward_ids) -> TwitchAlert | None:
    """Accept only the documented type/version and intended recipient channel.

    Transport-level EventSub message-ID deduplication is a separate concern.
    """
    category = (_EVENT_TYPES.get((event_type, version))
                if isinstance(event_type, str) and isinstance(version, str) else None)
    if not category or not isinstance(event, dict) or not _valid_id(broadcaster_id, numeric=True):
        return None
    recipient_key = ('to_broadcaster_user_id' if category == 'raid' else 'broadcaster_user_id')
    if event.get(recipient_key) != broadcaster_id:
        return None
    if category == 'raid':
        if (not _valid_id(event.get('from_broadcaster_user_id'), numeric=True)
                or not _display(event.get('from_broadcaster_user_name'), 80)
                or not _count(event.get('viewers'))):
            return None
        return TwitchAlert(category, broadcaster_id,
                           event['from_broadcaster_user_name'], event['viewers'])
    if category == 'subscription' and event.get('is_gift') is not False:
        # Gift recipients have separate channel.subscribe notifications. Speak
        # only the single channel.subscription.gift bundle summary.
        return None
    anonymous = False
    if category in ('gift_subscription', 'cheer'):
        anonymous = event.get('is_anonymous')
        if anonymous.__class__ is not bool:
            return None
    count = (event.get('total') if category == 'gift_subscription'
             else event.get('bits') if category == 'cheer' else 1)
    if not _count(count):
        return None
    name = 'Anonymous viewer' if anonymous else event.get('user_name')
    if not _display(name, 80) or (not anonymous and not _valid_id(event.get('user_id'), numeric=True)):
        return None
    reward_id = reward_title = ''
    if category == 'redemption':
        reward = event.get('reward')
        if not isinstance(reward, dict):
            return None
        reward_id, reward_title = reward.get('id'), reward.get('title')
        if (not _valid_id(reward_id) or not _display(reward_title, 120)
                or not isinstance(enabled_reward_ids, (set, frozenset, list, tuple))
                or reward_id not in enabled_reward_ids):
            return None
    return TwitchAlert(category, broadcaster_id, name, count,
                       reward_id, reward_title, anonymous)


def _speech_text(value: str, max_len=80) -> str:
    normalized = unicodedata.normalize('NFKD', unicodedata.normalize('NFKC', value))
    out = []
    for ch in normalized:
        cat = unicodedata.category(ch)
        if cat.startswith(('L', 'N')):
            out.append(ch)
        elif ch in "'’":
            out.append("'")
        elif cat.startswith(('P', 'Z')) or ch in '_-&+':
            out.append(' ')
    return re.sub(r'\s+', ' ', ''.join(out)).strip(" '-")[:max_len]


def _unsafe(value: str, settings: Mapping) -> bool:
    if settings.get('username_safety_filter_enabled', True) is False:
        return False
    normal = unicodedata.normalize('NFKD', unicodedata.normalize('NFKC', value))
    normal = ''.join(ch for ch in normal if not unicodedata.category(ch).startswith('M'))
    spaced = re.sub(r'[^a-z0-9]+', ' ', normal.casefold().translate(_LEET)).strip()
    compact = spaced.replace(' ', '')
    if any(term in compact for term in _BLOCKED_COMPACT):
        return True
    if any(term in spaced.split() or term == compact for term in _BLOCKED_WORDS):
        return True
    raw = settings.get('username_safety_extra_blocked_terms', '')
    entries = raw if isinstance(raw, (list, tuple, set)) else re.split(r'[,;\n]+', str(raw or ''))
    for item in entries:
        needle = re.sub(r'[^a-z0-9]+', '', _speech_text(str(item)).casefold().translate(_LEET))
        if needle and needle in compact:
            return True
    return False


def compose_twitch(alert: TwitchAlert, settings: Mapping,
                   name_formatter: Callable | None = None) -> str:
    """Fixed local wording. Caller injects app.speakable_username at integration.

    The existing speech boundary applies max_chars, voice and overlay settings.
    """
    if not isinstance(alert, TwitchAlert) or alert.category not in _EVENT_TYPES.values():
        raise ValueError('Unsupported Twitch alert')
    if alert.anonymous:
        user = 'an anonymous viewer'
    else:
        display = (name_formatter(alert.user, settings) if name_formatter
                   else _speech_text(alert.user))
        user = _speech_text(str(display or 'Viewer')) or 'Viewer'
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
