"""Pure Twitch playback permissions for Raphael's existing event queue.

UI and network workers do not speak directly. EventPipeline must call this
on enqueue AND again immediately before speech, so disabling an event or
reward while queued is respected. No side effects or account credentials.
"""
from __future__ import annotations

from twitch_events import TwitchAlert

_CATEGORIES = frozenset(('follow', 'subscription', 'gift_subscription',
                         'raid', 'cheer', 'redemption'))
_PAID = frozenset(('gift_subscription', 'cheer'))


def twitch_queue_priority(category: str) -> int:
    if category not in _CATEGORIES:
        raise ValueError('Unsupported Twitch alert category')
    return 10 if category in _PAID else 20


def twitch_event_enabled(settings: dict, alert: TwitchAlert) -> bool:
    if not isinstance(settings, dict) or not isinstance(alert, TwitchAlert):
        return False
    if alert.category not in _CATEGORIES:
        return False
    if settings.get('twitch_enabled_' + alert.category) is not True:
        return False
    if alert.category != 'redemption':
        return True
    if not alert.reward_id or not alert.broadcaster_id:
        return False
    by_channel = settings.get('twitch_enabled_rewards')
    if not isinstance(by_channel, dict):
        return False
    enabled = by_channel.get(alert.broadcaster_id)
    return (isinstance(enabled, (list, tuple, set, frozenset))
            and alert.reward_id in enabled)
