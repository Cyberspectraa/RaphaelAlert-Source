"""Queue freshness rules for non-gift livestream announcements.

Keep this module dependency-free so its decisions can be regression-tested
without Windows audio, TikFinity or a running GUI.
"""

import time

# Gifts and Twitch paid acknowledgements are deliberately excluded: dropping
# a paid acknowledgement silently is worse than announcing it late.
# Tests/diagnostics are never expired.
DEFAULT_EXPIRY_SECONDS = {
    "follow": 45.0,
    "follow_batch": 45.0,
    "moderator_join": 90.0,
    "twitch_follow": 45.0,
    "twitch_subscription": 45.0,
    "twitch_raid": 45.0,
    "twitch_redemption": 45.0,
}
STAMP_KEY = "_raphael_queued_monotonic"


def stamp_job(event_name, data, *, clock=time.monotonic):
    """Return an independent queued payload with a monotonic enqueue stamp."""
    if not isinstance(data, dict):
        return data
    result = dict(data)
    result[STAMP_KEY] = clock()
    return result


def stale_job(event_name, data, *, clock=time.monotonic, limits=None):
    """Return (expired, age_seconds); missing stamps remain backwards-compatible."""
    if not isinstance(data, dict) or data.get("_raphael_test") or data.get("_raphael_diag_event"):
        return False, 0.0
    max_age = (DEFAULT_EXPIRY_SECONDS if limits is None else limits).get(event_name)
    if max_age is None:
        return False, 0.0
    try:
        stamped_at = float(data.get(STAMP_KEY) or 0.0)
        if stamped_at <= 0:
            return False, 0.0
        age = max(0.0, clock() - stamped_at)
        return age > max_age, age
    except (ValueError, TypeError, OverflowError):
        return False, 0.0
