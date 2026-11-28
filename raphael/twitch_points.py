"""Persistent, Twitch-only points balances and TikFinity-compatible wheel rules.

Balances are keyed by Twitch's stable numeric user ID. The store is deliberately
separate from Raphael settings and all TikTok/TikFinity state.
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets
import tempfile
import threading
import time
from pathlib import Path

_USER_ID = re.compile(r"\\A[0-9]{1,128}\\Z")
_VERSION = 1
DEFAULT_SPIN_COST = 5
DEFAULT_NORMAL_WIN_MAX = 12
DEFAULT_MAIN_WIN = 30
DEFAULT_SPIN_COOLDOWN_SECONDS = 60
DEFAULT_MAX_GAMBLE = 1_000_000


class TwitchPointsError(RuntimeError):
    """Sanitised local points-store failure."""


def _valid_user_id(value):
    return isinstance(value, str) and _USER_ID.fullmatch(value) is not None


def _integer(value, *, minimum=0, maximum=None):
    if type(value) is not int or value < minimum:
        return False
    return maximum is None or value <= maximum


class TwitchPointsStore:
    """Small atomic JSON wallet. A failed write never silently loses old data."""

    def __init__(self, path, *, clock=None):
        self.path = Path(path)
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._users = self._load()

    def _load(self):
        if not self.path.exists():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            raise TwitchPointsError("storage_failure") from None
        if (not isinstance(payload, dict) or payload.get("version") != _VERSION
                or not isinstance(payload.get("users"), dict)):
            raise TwitchPointsError("storage_failure")
        users = {}
        for user_id, entry in payload["users"].items():
            if not _valid_user_id(user_id) or not isinstance(entry, dict):
                raise TwitchPointsError("storage_failure")
            balance = entry.get("balance")
            last_spin_at = entry.get("last_spin_at")
            if not _integer(balance):
                raise TwitchPointsError("storage_failure")
            if last_spin_at is not None and (
                    isinstance(last_spin_at, bool) or
                    not isinstance(last_spin_at, (int, float)) or
                    not math.isfinite(last_spin_at) or last_spin_at < 0):
                raise TwitchPointsError("storage_failure")
            users[user_id] = {
                "balance": balance,
                "last_spin_at": float(last_spin_at) if last_spin_at is not None else None,
            }
        return users

    def _write(self, users):
        payload = {"version": _VERSION, "users": users}
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                    "w", encoding="utf-8", newline="\n",
                    dir=str(self.path.parent), prefix=self.path.name + ".",
                    suffix=".tmp", delete=False) as handle:
                temporary = handle.name
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except (OSError, TypeError, ValueError):
            if temporary:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
            raise TwitchPointsError("storage_failure") from None

    def balance(self, user_id):
        if not _valid_user_id(user_id):
            return 0
        with self._lock:
            return int(self._users.get(user_id, {}).get("balance", 0))

    def award_many(self, user_ids, amount=1, *, excluded_ids=()):
        """Award one batch and persist once; duplicate IDs never earn twice."""
        if not _integer(amount, minimum=1, maximum=1_000_000):
            raise ValueError("amount must be a positive bounded integer")
        excluded = {value for value in excluded_ids if _valid_user_id(value)}
        recipients = {
            value for value in user_ids
            if _valid_user_id(value) and value not in excluded
        }
        if not recipients:
            return 0
        with self._lock:
            updated = {key: dict(value) for key, value in self._users.items()}
            for user_id in recipients:
                record = updated.setdefault(user_id, {"balance": 0, "last_spin_at": None})
                record["balance"] += amount
            self._write(updated)
            self._users = updated
        return len(recipients)

    def spin(self, user_id, stake=DEFAULT_SPIN_COST, *, now=None, rng=None,
             cost=DEFAULT_SPIN_COST, normal_win_max=DEFAULT_NORMAL_WIN_MAX,
             main_win=DEFAULT_MAIN_WIN, cooldown_seconds=DEFAULT_SPIN_COOLDOWN_SECONDS,
             max_gamble=DEFAULT_MAX_GAMBLE):
        """Execute one 24-field spin and return a result dictionary.

        Two fields lose, 21 pay a random normal reward, and one pays the main
        prize. Gamble rewards scale by the same ratio as the wager.
        """
        if not _valid_user_id(user_id):
            return {"ok": False, "reason": "invalid_user", "balance": 0}
        if (not _integer(cost, minimum=1) or
                not _integer(normal_win_max, minimum=1) or
                not _integer(main_win, minimum=normal_win_max + 1) or
                not _integer(cooldown_seconds, minimum=0) or
                not _integer(max_gamble, minimum=cost)):
            raise ValueError("invalid wheel configuration")
        if not _integer(stake, minimum=cost, maximum=max_gamble):
            return {"ok": False, "reason": "invalid_stake",
                    "balance": self.balance(user_id)}
        current_time = self._clock() if now is None else now
        if (isinstance(current_time, bool) or
                not isinstance(current_time, (int, float)) or
                not math.isfinite(current_time) or current_time < 0):
            raise ValueError("invalid clock value")
        random_source = rng if rng is not None else secrets.SystemRandom()

        with self._lock:
            old = self._users.get(user_id, {"balance": 0, "last_spin_at": None})
            balance = int(old["balance"])
            last_spin_at = old.get("last_spin_at")
            if last_spin_at is not None and cooldown_seconds:
                remaining = cooldown_seconds - (current_time - last_spin_at)
                if remaining > 0:
                    return {"ok": False, "reason": "cooldown",
                            "remaining_seconds": max(1, math.ceil(remaining)),
                            "balance": balance}
            if balance < stake:
                return {"ok": False, "reason": "insufficient",
                        "required": stake, "balance": balance}

            slot = random_source.randrange(24)
            if slot < 2:
                outcome, base_reward = "blank", 0
            elif slot == 23:
                outcome, base_reward = "main", main_win
            else:
                outcome, base_reward = "normal", random_source.randint(1, normal_win_max)

            # TikFinity scales all wheel rewards by wager / minimum spin cost.
            # Half-up rounding keeps Twitch balances as whole points.
            payout = (2 * base_reward * stake + cost) // (2 * cost)
            new_balance = balance - stake + payout
            updated = {key: dict(value) for key, value in self._users.items()}
            updated[user_id] = {
                "balance": new_balance,
                "last_spin_at": float(current_time),
            }
            self._write(updated)
            self._users = updated

        return {
            "ok": True, "outcome": outcome, "stake": stake,
            "payout": payout, "balance": new_balance,
        }

    def user_count(self):
        with self._lock:
            return len(self._users)
