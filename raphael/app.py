from __future__ import annotations

import json
import argparse
import logging
import platform
from logging.handlers import RotatingFileHandler
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import uuid
import wave
from collections import deque
from urllib.parse import urlparse
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from queue_freshness import stamp_job, stale_job
from twitch_events import TwitchAlert, compose_twitch
from twitch_queue_policy import twitch_event_enabled, twitch_queue_priority
from twitch_auth import TwitchAuth, HTTPSJSONClient, load_public_client_id
from twitch_credentials import CredentialStore
from twitch_reward_eventsub import RewardAwareEventSub
from twitch_controller import TwitchController
from twitch_ui import TwitchTab
from persona_visuals import DefaultVisualRenderer, HyperactiveRobotRenderer
from single_user_state import SingleUserState, AppStateError
from live_guardian import LiveGuardian
from streamerbot_bridge import OutboundChatBridge, BridgeError, validate_local_ws_url
from personas import (
    PERSONA_EXPRESSIONS, DEFAULT_VOICE_GENDERS,
    normalize_persona, persona_label, persona_description, persona_choices, persona_id_from_label,
    persona_expression, persona_visual_profile, voice_preferences, default_voice_gender,
    voice_gender_preference, pace_offset,
    voice_effects, visual_motion, diagnostic_line,
    compose_follow as compose_persona_follow,
    compose_gift as compose_persona_gift,
    compose_moderator_join,
)
from ui_themes import UI_THEMES, ui_palette
from windows_voice_setup import (
    UK_TTS_CAPABILITY,
    capability_state as windows_tts_capability_state,
    install_uk_tts_capability,
    open_speech_settings,
)
from windows_modern_tts import (
    available as modern_tts_available,
    inventory as modern_voice_inventory,
    choose_installed_voice as choose_modern_voice,
    synthesize_to_wav as modern_synthesize_to_wav,
)

try:
    import numpy as np
except Exception:
    np = None
try:
    import sounddevice as sd
except Exception:
    sd = None
try:
    import websocket
except Exception:
    websocket = None

from always_on import TrayController, retire_windows_autostart, tray_library_available
from runtime_paths import resource_root, user_data_root

APP_NAME = "Raphael TTS"
VERSION = "4.52.0"
BASE = resource_root()
SEED_CONFIG_PATH = BASE / "config" / "settings.json"
LOG_DIR = user_data_root() / "logs"
LOG_PATH = LOG_DIR / "raphael.log"
ALERT_PATH = BASE / "assets" / "raphael_notice.wav"
APP_ICON_PATH = BASE / "assets" / "raphael_icon.png"
APP_ICON_ICO_PATH = BASE / "assets" / "raphael.ico"


def apply_window_icon(window):
    """Apply Raphael's official icon to Tk and the native Windows title bar.

    Windows title bars prefer a real multi-resolution ICO. iconphoto is kept
    as the cross-platform/runtime fallback, while iconbitmap fixes the tiny
    top-left title-bar icon on the packaged Windows build.
    """
    applied = False

    def apply_windows_ico():
        nonlocal applied
        try:
            if APP_ICON_ICO_PATH.is_file():
                window.iconbitmap(str(APP_ICON_ICO_PATH))
                applied = True
        except Exception:
            pass

    # Apply immediately, then once more after Tk has created its native HWND.
    apply_windows_ico()
    try:
        if APP_ICON_PATH.is_file():
            icon = tk.PhotoImage(file=str(APP_ICON_PATH))
            window.iconphoto(True, icon)
            # Tk can release image resources if Python drops the last reference.
            window._raphael_icon_ref = icon
            applied = True
    except Exception:
        pass
    try:
        window.after_idle(apply_windows_ico)
    except Exception:
        pass
    return applied

def _resolve_persistent_data_dir():
    """Return Raphael's per-user data folder and make the Windows path robust.

    LOCALAPPDATA should normally be present on Windows, but some launch methods
    can omit it. In that case use the standard per-user AppData/Local path
    rather than silently saving beside the application.
    """
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local).expanduser() / "RaphaelTTS"
        user_profile = os.environ.get("USERPROFILE")
        if user_profile:
            return Path(user_profile).expanduser() / "AppData" / "Local" / "RaphaelTTS"
        return Path.home() / "AppData" / "Local" / "RaphaelTTS"
    return BASE / "data"


DATA_DIR = _resolve_persistent_data_dir()
CONFIG_PATH = DATA_DIR / "settings.json"
CONFIG_BACKUP_PATH = DATA_DIR / "settings.backup.json"
PERSISTENCE_MIGRATION = []
APP_STATE = None

# Ensure the persistent directory exists before settings/logging work begins.
# The Windows launcher/installer also creates this folder as a second safeguard.
try:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
except Exception as _data_dir_error:
    raise RuntimeError(f"Raphael could not create its local data folder: {DATA_DIR} ({_data_dir_error})") from _data_dir_error

DEFAULTS = {
    "tikfinity_ws": "ws://127.0.0.1:21213/",
    "startup_auto_prepare": True,
    "tikfinity_idle_retry_max_seconds": 30.0,
    "max_chars": 190,
    "queue_limit": 8,
    # Twitch is separate from TikTok; no Twitch events are enabled until configured.
    "twitch_enabled_follow": False,
    "twitch_enabled_subscription": False,
    "twitch_enabled_gift_subscription": False,
    "twitch_enabled_raid": False,
    "twitch_enabled_cheer": False,
    "twitch_enabled_redemption": False,
    "twitch_enabled_rewards": {},
    "cooldown_seconds": 0.35,
    "gift_batch_enabled": True,
    "gift_batch_quiet_seconds": 1.8,
    "gift_batch_max_seconds": 8.0,
    "speech_rate": 172,
    "speech_volume": 1.0,
    "speech_gain_db": 4.5,
    "tts_cycle_timeout_seconds": 30.0,
    "alert_playback_timeout_seconds": 3.0,
    "tray_enabled": True,
    "close_to_tray": True,
    "audio_output": "Default audio device",
    "alert_sound_enabled": True,
    "alert_sound_volume": 0.28,
    "assistant_persona": "default",
    "persona_expression": "Balanced",
    "default_voice_gender": "Female",
    "normalize_usernames_for_speech": True,
    "username_safety_filter_enabled": True,
    "username_safety_extra_blocked_terms": "",
    "overlay_enabled": True,
    "overlay_desktop_hidden": False,
    "overlay_processing_glow": True,
    "overlay_capture_mode": "transparent",
    "overlay_setup_mode": False,
    "overlay_x": 80,
    "overlay_y": 260,
    "overlay_size": 420,
    "overlay_pulse_gain": 1.9,
    # Raphael renderer fidelity: these historical values are intentionally kept
    # as hidden compatibility settings. They affect Raphael only; Default and
    # Hyperactive Robot use their persona-owned motion/palette.
    "overlay_ring_speed_dps": 10.0,
    "overlay_inner_speed_dps": -3.5,
    "overlay_contrast_width": 2.0,
    "overlay_animation_enabled": True,
    "overlay_enter_seconds": 0.48,
    "overlay_exit_seconds": 0.34,
    "overlay_state_transition_seconds": 0.32,
    "overlay_backdrop_enabled": False,
    "overlay_backdrop_opacity_percent": 28.0,
    "overlay_backdrop_size_percent": 112.0,
    "overlay_backdrop_softness_percent": 70.0,
    "stream_profile": "Normal",
    "auto_stream_profile_enabled": True,
    "auto_profile_normal_viewers": 15,
    "auto_profile_busy_viewers": 50,
    "auto_profile_stability_seconds": 10.0,
    # Deny-by-default reaction model: Raphael only reacts to event classes
    # explicitly enabled here. Unknown TikFinity events are always ignored.
    "allow_follow_announcements": True,
    "allow_gift_announcements": True,
    "follow_batch_enabled": True,
    "follow_batch_quiet_seconds": 2.0,
    "follow_batch_max_seconds": 3.0,
    "follow_duplicate_cooldown_minutes": 10.0,
    "announce_moderator_joins": False,
    "moderator_join_cooldown_minutes": 20.0,
    # Live Guardian moderation is explicitly opt-in and session-scoped.
    "moderation_enabled": False,
    "moderation_rules_text": "",
    "moderation_exempt_handles": "",
    "moderation_repeat_spam_enabled": True,
    "moderation_repeat_count": 3,
    "moderation_repeat_window_seconds": 20.0,
    "moderation_warning_cooldown_seconds": 8.0,
    "moderation_mod_presence_seconds": 600.0,
    "moderation_streamerbot_ws": "ws://127.0.0.1:8080/",
    "moderation_streamerbot_action": "Raphael TikFinity Chat Message",
    "moderation_outbound_gap_seconds": 15.0,
}



# Fingerprints of previous untouched stock directives. If the persistent Local AppData
# prompt still matches one of these exactly, Raphael can safely upgrade it while preserving
# genuinely customized directives.


IGNORED_TIKFINITY_EVENTS = {"config", "member", "like", "share", "subscribe", "social"}

STREAM_PRESETS = {
    "Normal": {
        "gift_batch_quiet_seconds": 1.8,
        "gift_batch_max_seconds": 8.0,
        "cooldown_seconds": 0.35,
        "max_chars": 190,
        "follow_batch_quiet_seconds": 2.0,
        "follow_batch_max_seconds": 3.0,
    },
    "Busy Stream": {
        "gift_batch_quiet_seconds": 3.0,
        "gift_batch_max_seconds": 12.0,
        "cooldown_seconds": 0.50,
        "max_chars": 150,
        "follow_batch_quiet_seconds": 4.0,
        "follow_batch_max_seconds": 5.0,
    },
    "Quiet Stream": {
        "gift_batch_quiet_seconds": 1.2,
        "gift_batch_max_seconds": 6.0,
        "cooldown_seconds": 0.25,
        "max_chars": 210,
        "follow_batch_quiet_seconds": 0.6,
        "follow_batch_max_seconds": 1.2,
    },
}


def safe_text(value, max_len=100):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.sub(r"[\x00-\x1f]", "", text)
    return text[:max_len]


# Stream-safe identity filter.  These terms are intentionally kept inside the
# speech boundary: display identities remain untouched, while the active persona never
# needs to pronounce a clearly abusive/slur-like live username.  The detector also
# checks common Unicode/font and light leetspeak obfuscation.
_USERNAME_SAFETY_COMPACT_TERMS = (
    "nigger", "nigga", "faggot", "tranny", "wetback", "raghead",
    "sandnigger", "heilhitler", "killjews", "whitepower", "motherfucker", "fuck",
)
_USERNAME_SAFETY_TOKEN_TERMS = (
    "fag", "kike", "chink", "spic", "coon", "gook", "cunt", "whore",
    "slut", "bitch", "pussy", "cock", "rape",
)
_USERNAME_LEET_TABLE = str.maketrans({
    "0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t",
    "@": "a", "$": "s", "!": "i", "+": "t",
})


def _username_safety_forms(value):
    text = unicodedata.normalize("NFKC", safe_text(value, 120)).casefold().translate(_USERNAME_LEET_TABLE)
    text = unicodedata.normalize("NFKD", text)
    chars = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat.startswith("M") or cat in ("Cc", "Cf", "Cs"):
            continue
        if cat.startswith("L") or cat.startswith("N"):
            chars.append(ch)
        else:
            chars.append(" ")
    spaced = re.sub(r"\s+", " ", "".join(chars)).strip()
    compact = re.sub(r"[^a-z0-9]+", "", spaced)
    return spaced, compact


def username_is_unsafe(value, settings=None):
    settings = settings or {}
    if not bool(settings.get("username_safety_filter_enabled", True)):
        return False
    spaced, compact = _username_safety_forms(value)
    if not compact:
        return False
    tokens = set(spaced.split())
    for term in _USERNAME_SAFETY_COMPACT_TERMS:
        _spaced, needle = _username_safety_forms(term)
        if needle and needle in compact:
            return True
    for term in _USERNAME_SAFETY_TOKEN_TERMS:
        spaced_term, compact_term = _username_safety_forms(term)
        if (spaced_term and spaced_term in tokens) or (compact_term and compact == compact_term):
            return True
    raw_extra = settings.get("username_safety_extra_blocked_terms", "")
    if isinstance(raw_extra, (list, tuple, set)):
        extras = list(raw_extra)
    else:
        extras = re.split(r"[,;\n]+", str(raw_extra or ""))
    for item in extras:
        _spaced, needle = _username_safety_forms(item)
        if needle and needle in compact:
            return True
    return False


def speakable_username(value, settings=None, fallback="Viewer"):
    """Return a TTS-friendly form of a display name without changing the displayed identity.

    TikTok names often use Unicode compatibility alphabets (mathematical italic,
    script, Fraktur, circled/full-width letters), combining decoration, zero-width
    characters, and emoji. Windows SAPI and small local language models can pronounce
    those inconsistently. NFKC/NFKD normalization recovers the underlying letters,
    while symbol/emoji and decorative marks are removed only from the spoken copy.
    """
    original = safe_text(value, 80)
    current_settings = settings or {}
    safe_fallback = safe_text(fallback, 80) or "Viewer"
    if username_is_unsafe(original, current_settings):
        return safe_fallback
    if settings is not None and not bool(current_settings.get("normalize_usernames_for_speech", True)):
        return original or safe_fallback

    text = unicodedata.normalize("NFKC", original)
    text = unicodedata.normalize("NFKD", text)
    out = []
    for ch in text:
        category = unicodedata.category(ch)
        # Invisible controls / zero-width formatting and decorative combining marks.
        if category in ("Cc", "Cf", "Cs") or category.startswith("M"):
            continue
        if category.startswith("L") or category.startswith("N"):
            out.append(ch)
            continue
        # Some TikTok "font" generators use enclosed/squared emoji letters that
        # are symbols rather than compatibility characters. Recover the Latin
        # letter from the Unicode character name when it is unambiguous.
        unicode_name = unicodedata.name(ch, "")
        symbol_letter = re.search(r"(?:LATIN(?: CAPITAL| SMALL)?|SYMBOL) LETTER ([A-Z])$", unicode_name)
        if symbol_letter:
            out.append(symbol_letter.group(1))
            continue
        if ch in ("'", "’"):
            out.append("'")
            continue
        if ch == "&":
            out.append(" and ")
            continue
        if ch == "+":
            out.append(" plus ")
            continue
        # Punctuation/separators become word boundaries; emoji and other symbols
        # are intentionally silent rather than being read as Unicode descriptions.
        if category.startswith("P") or category.startswith("Z") or ch in "_-.":
            out.append(" ")

    spoken = re.sub(r"\s+", " ", "".join(out)).strip(" '-")
    if username_is_unsafe(spoken, current_settings):
        return safe_fallback
    return safe_text(spoken, 80) or safe_fallback


def username_speech_pair(value, settings=None):
    display = safe_text(value, 80) or "Viewer"
    return display, speakable_username(display, settings=settings, fallback="Viewer")


def _atomic_write_text(path: Path, text: str):
    """Write a persistent user file without leaving a half-written file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(str(tmp), str(path))


def _legacy_config_candidates(filename: str):
    """Find settings/directive files from older extracted Raphael versions beside this one."""
    candidates = []
    try:
        parent = BASE.parent
        for folder in parent.iterdir():
            if not folder.is_dir() or folder.resolve() == BASE.resolve():
                continue
            if not folder.name.lower().startswith("raphael"):
                continue
            candidate = folder / "config" / filename
            if candidate.is_file():
                candidates.append(candidate)
    except Exception:
        pass
    try:
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        pass
    return candidates


def _migrate_persistent_file(target: Path, seed: Path, filename: str):
    """Create a Local AppData user file from the newest legacy copy or packaged seed."""
    if target.exists():
        return None
    for candidate in _legacy_config_candidates(filename):
        try:
            if filename.endswith(".json"):
                value = json.loads(candidate.read_text(encoding="utf-8"))
                if not isinstance(value, dict):
                    continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, target)
            PERSISTENCE_MIGRATION.append(f"{filename} <- {candidate}")
            return candidate
        except Exception:
            continue
    try:
        if seed.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(seed, target)
            PERSISTENCE_MIGRATION.append(f"{filename} <- packaged defaults")
            return seed
    except Exception:
        pass
    return None


def load_settings():
    global APP_STATE
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if APP_STATE is None:
        APP_STATE = SingleUserState(DATA_DIR)
    APP_STATE.initialize()
    for migration in APP_STATE.migration_messages:
        if migration not in PERSISTENCE_MIGRATION:
            PERSISTENCE_MIGRATION.append(migration)

    _migrate_persistent_file(CONFIG_PATH, SEED_CONFIG_PATH, "settings.json")
    data = dict(DEFAULTS)
    loaded = None
    try:
        if CONFIG_PATH.exists():
            loaded = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        loaded = None
    if not isinstance(loaded, dict):
        try:
            if CONFIG_BACKUP_PATH.exists():
                loaded = json.loads(CONFIG_BACKUP_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    PERSISTENCE_MIGRATION.append("settings.json recovered from settings.backup.json")
        except Exception:
            loaded = None
    if isinstance(loaded, dict):
        # Carry forward only settings the stream runtime still owns. This also
        # removes retired Discord, chat-command, model/prompt, and removed subsystem settings.
        for key in DEFAULTS:
            if key in loaded:
                data[key] = loaded[key]
        preset = STREAM_PRESETS.get(str(data.get("stream_profile", "Normal")), STREAM_PRESETS["Normal"])
        if "follow_batch_quiet_seconds" not in loaded:
            data["follow_batch_quiet_seconds"] = preset["follow_batch_quiet_seconds"]
        if "follow_batch_max_seconds" not in loaded:
            data["follow_batch_max_seconds"] = preset["follow_batch_max_seconds"]
        if float(loaded.get("speech_volume", 0.94) or 0.94) == 0.94:
            data["speech_volume"] = 1.0
        if "speech_gain_db" not in loaded:
            data["speech_gain_db"] = DEFAULTS["speech_gain_db"]
        # v4.45 refinement: move only untouched v4.44.x stock voice/visual tuning
        # to the calmer preset. Any customized value is preserved exactly.
        stock_refine = {
            "speech_rate": (175, DEFAULTS["speech_rate"]),
            "speech_gain_db": (5.0, DEFAULTS["speech_gain_db"]),
            "overlay_ring_speed_dps": (11.0, DEFAULTS["overlay_ring_speed_dps"]),
            "overlay_inner_speed_dps": (-4.0, DEFAULTS["overlay_inner_speed_dps"]),
            "overlay_pulse_gain": (2.1, DEFAULTS["overlay_pulse_gain"]),
            "overlay_enter_seconds": (0.55, DEFAULTS["overlay_enter_seconds"]),
            "overlay_exit_seconds": (0.42, DEFAULTS["overlay_exit_seconds"]),
            "overlay_state_transition_seconds": (0.45, DEFAULTS["overlay_state_transition_seconds"]),
        }
        migrated = []
        for key, (old_value, new_value) in stock_refine.items():
            try:
                if key in loaded and float(loaded[key]) == float(old_value):
                    data[key] = new_value
                    migrated.append(key)
            except Exception:
                pass
        if migrated:
            PERSISTENCE_MIGRATION.append("v4.45 refined stock tuning: " + ", ".join(migrated))

        # Early private v4.50 persona-cleanup builds mistakenly dropped three
        # Raphael renderer tuning keys. Recover them from preserved local backups
        # when the current settings file no longer contains them.
        raphael_visual_keys = (
            "overlay_ring_speed_dps",
            "overlay_inner_speed_dps",
            "overlay_contrast_width",
        )
        recovery_sources = []
        for recovery_path in (
            CONFIG_BACKUP_PATH,
            DATA_DIR / "settings.pre-profile-retirement.json",
        ):
            try:
                if recovery_path.is_file():
                    candidate = json.loads(recovery_path.read_text(encoding="utf-8"))
                    if isinstance(candidate, dict):
                        recovery_sources.append((recovery_path.name, candidate))
            except Exception:
                pass
        recovered_visual = []
        for key in raphael_visual_keys:
            if key in loaded:
                continue
            for source_name, source_data in recovery_sources:
                if key not in source_data:
                    continue
                value = source_data[key]
                try:
                    # Preserve the public v4.45 stock refinement while retaining
                    # genuinely customized owner values exactly.
                    if key == "overlay_ring_speed_dps" and float(value) == 11.0:
                        value = DEFAULTS[key]
                    elif key == "overlay_inner_speed_dps" and float(value) == -4.0:
                        value = DEFAULTS[key]
                    elif key == "overlay_contrast_width":
                        value = max(1.0, min(6.0, float(value)))
                    data[key] = value
                    recovered_visual.append(f"{key} from {source_name}")
                    break
                except Exception:
                    continue
        if recovered_visual:
            PERSISTENCE_MIGRATION.append(
                "restored Raphael visual tuning: " + ", ".join(recovered_visual)
            )

        if "assistant_persona" not in loaded:
            # Pre-persona Raphael installs retain the established Raphael voice/style.
            data["assistant_persona"] = "raphael"
        if "persona_expression" not in loaded and "raphael_personality_mode" in loaded:
            data["persona_expression"] = persona_expression(
                {"raphael_personality_mode": loaded.get("raphael_personality_mode")}
            )
            PERSISTENCE_MIGRATION.append("renamed raphael_personality_mode -> persona_expression")
        if "username_safety_filter_enabled" not in loaded:
            data["username_safety_filter_enabled"] = True
        if "username_safety_extra_blocked_terms" not in loaded:
            data["username_safety_extra_blocked_terms"] = ""
    save_settings(data, make_backup=False)
    return data

def save_settings(settings, make_backup=True):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if make_backup and CONFIG_PATH.exists():
        try:
            shutil.copy2(CONFIG_PATH, CONFIG_BACKUP_PATH)
        except Exception:
            pass
    _atomic_write_text(CONFIG_PATH, json.dumps(settings, indent=2))


def event_display_name(data, fallback="Viewer"):
    """Extract a human display name without ever stringifying nested user objects."""
    d = data if isinstance(data, dict) else {}
    user_obj = d.get("user") if isinstance(d.get("user"), dict) else {}
    raw = (
        d.get("nickname") or d.get("displayName") or d.get("uniqueId") or d.get("userName") or
        user_obj.get("nickname") or user_obj.get("displayName") or user_obj.get("uniqueId") or user_obj.get("userName") or
        (d.get("user") if isinstance(d.get("user"), str) else None) or fallback
    )
    return safe_text(raw, 80) or safe_text(fallback, 80) or "Viewer"


def parse_event(event_name, data):
    d = data if isinstance(data, dict) else {}
    user = event_display_name(d)
    if event_name == "gift":
        gift = safe_text(d.get("giftName") or d.get("gift") or d.get("gift_name") or "gift", 80)
        raw_count = d.get("repeatCount") or d.get("repeat_count") or d.get("count") or 1
        try:
            count = max(1, int(raw_count))
        except Exception:
            count = 1
        return user, gift, count
    return user, "", 1


def _bool_value(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return False


ACTION_SETTING_KEYS = {
    "follow": "allow_follow_announcements",
    "gift": "allow_gift_announcements",
    "moderator_join": "announce_moderator_joins",
    "auto_profile": "auto_stream_profile_enabled",
}

# Lower numbers are spoken first when several summaries are waiting. Sequence
# numbers preserve FIFO order within the same event class. This means a gift
# arriving while follow acknowledgements are queued is handled first without
# ever interrupting speech already in progress.
EVENT_PRIORITIES = {
    "moderator_join": 0,
    "gift": 10,
    "gift_batch": 10,
    "follow": 20,
    "follow_batch": 20,
}


def event_priority(event_name):
    name = str(event_name)
    if name.startswith("twitch_"):
        try:
            return twitch_queue_priority(name[len("twitch_"):])
        except ValueError:
            return 50
    return int(EVENT_PRIORITIES.get(name, 50))


def action_allowed(settings, action):
    """Return True only for actions the streamer has explicitly enabled.

    This is intentionally an allow-list. Adding support for a future TikFinity
    event is not enough to make Raphael react to it; it must also be mapped here
    and exposed as an explicit setting.
    """
    key = ACTION_SETTING_KEYS.get(str(action))
    return bool(key and settings.get(key, False))


def compose_follow_batch(settings, batch):
    """Compose a bounded deterministic follow acknowledgement for the active persona."""
    people = list((batch or {}).get("people", {}).values())
    if not people:
        return ""
    names = [speakable_username(p.get("user", "Viewer"), settings) for p in people]
    shown = names if len(names) <= 4 else []
    expression = persona_expression(settings)
    line = compose_persona_follow(
        normalize_persona(settings),
        shown,
        expression=expression,
        total=len(names),
    )
    max_chars = max(80, int(settings.get("max_chars", 190)))
    if len(line) <= max_chars:
        return line
    return compose_persona_follow(
        normalize_persona(settings),
        [],
        expression=expression,
        total=len(names),
    )

def gift_event_meta(data):
    """Extract gift streak metadata from TikFinity/TikTok payload variants."""
    d = data if isinstance(data, dict) else {}
    details = d.get("giftDetails") if isinstance(d.get("giftDetails"), dict) else {}
    ext = d.get("extendedGiftInfo") if isinstance(d.get("extendedGiftInfo"), dict) else {}
    user_obj = d.get("user") if isinstance(d.get("user"), dict) else {}

    repeat_end_present = "repeatEnd" in d or "repeat_end" in d
    repeat_end = _bool_value(d.get("repeatEnd") if "repeatEnd" in d else d.get("repeat_end"))
    gift_type = d.get("giftType")
    if gift_type is None:
        gift_type = details.get("giftType")
    if gift_type is None:
        gift_type = ext.get("giftType")
    try:
        gift_type = int(gift_type) if gift_type is not None else None
    except Exception:
        gift_type = None

    user_key = safe_text(
        d.get("uniqueId") or d.get("userName") or d.get("userId") or d.get("user_id") or
        user_obj.get("uniqueId") or user_obj.get("userName") or user_obj.get("userId") or
        d.get("nickname") or "Viewer",
        120,
    ).lower()
    return {
        "user_key": user_key,
        "gift_type": gift_type,
        "repeat_end": repeat_end,
        "repeat_end_present": repeat_end_present,
        "streakable": (gift_type == 1) if gift_type is not None else repeat_end_present,
    }


def event_user_key(data, fallback_user="Viewer"):
    d = data if isinstance(data, dict) else {}
    user_obj = d.get("user") if isinstance(d.get("user"), dict) else {}
    raw = (
        d.get("uniqueId") or d.get("userName") or d.get("userId") or d.get("user_id") or
        user_obj.get("uniqueId") or user_obj.get("userName") or user_obj.get("userId") or
        fallback_user
    )
    return safe_text(raw, 120).lower() or safe_text(fallback_user, 120).lower()


def plural_gift_name(name, count):
    name = safe_text(name, 80)
    if count == 1:
        article = "an" if name[:1].lower() in "aeiou" else "a"
        return f"{article} {name}"
    # Gift names are display labels; a light pluralization reads better than raw `xN`.
    low = name.lower()
    if low.endswith(("s", "x", "z", "ch", "sh")):
        shown = name + "es"
    elif low.endswith("y") and len(name) > 1 and name[-2].lower() not in "aeiou":
        shown = name[:-1] + "ies"
    else:
        shown = name + "s"
    return f"{count} {shown}"


def _join_spoken(items):
    items = [str(x) for x in items if str(x).strip()]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def compose_gift_batch(settings, batch):
    """Create one bounded deterministic acknowledgement for a completed gift burst."""
    people = list((batch or {}).get("people", {}).values())
    persona = normalize_persona(settings)
    expression = persona_expression(settings)
    if not people:
        if persona == "hyperactive_robot":
            return "Gift detected! Thank you!"
        if persona == "default":
            return "A gift was received. Thank you!"
        return "Notice. A gift has been received." + ("" if expression == "Precise" else " Thank you.")

    names = [speakable_username(p.get("user", "Viewer"), settings) for p in people]
    if len(people) == 1:
        person = people[0]
        gift_phrases = [
            plural_gift_name(name, int(info.get("count", 1)))
            for name, info in person.get("gifts", {}).items()
        ]
        gifts = _join_spoken(gift_phrases[:5])
        if len(gift_phrases) > 5:
            gifts += f", plus {len(gift_phrases)-5} other gift types"
        return compose_persona_gift(
            persona,
            names,
            gifts or "a gift",
            expression=expression,
            total=1,
        )

    max_chars = max(80, int(settings.get("max_chars", 190)))
    shown = names if len(names) <= 4 else []
    line = compose_persona_gift(
        persona,
        shown,
        "gifts",
        expression=expression,
        total=len(names),
    )
    if len(line) <= max_chars:
        return line
    return compose_persona_gift(
        persona,
        [],
        "gifts",
        expression=expression,
        total=len(names),
    )

def personality_preview_samples(settings):
    """Return stateless deterministic sample responses for UI preview and diagnostics."""
    base = dict(settings or {})
    base["persona_expression"] = persona_expression(settings)
    follow_new = compose_follow_batch(base, {"people": {"astra": {"user": "Astra"}}})
    follow_group = compose_follow_batch(base, {"people": {
        "nova": {"user": "Nova"},
        "echo": {"user": "Echo"},
    }})
    gift_single = compose_gift_batch(base, {"people": {"lumen": {
        "user": "Lumen", "gifts": {"Rose": {"count": 1}},
    }}})
    gift_multi = compose_gift_batch(base, {"people": {"orbit": {
        "user": "Orbit", "gifts": {"Galaxy": {"count": 5}},
    }}})
    return [
        ("Single follow", follow_new),
        ("Follow burst", follow_group),
        ("Single gift", gift_single),
        ("Multi gift", gift_multi),
    ]


def ensure_alert_sound():
    if ALERT_PATH.exists():
        return
    import math, struct
    ALERT_PATH.parent.mkdir(parents=True, exist_ok=True)
    sr = 44100
    duration = 0.42
    total = int(sr * duration)
    frames = []
    notes = [(740.0, 0.00, 0.17), (990.0, 0.13, 0.20)]
    for i in range(total):
        t = i / sr
        val = 0.0
        for freq, start, length in notes:
            if start <= t < start + length:
                local = t - start
                attack = min(1.0, local / 0.012)
                release = min(1.0, max(0.0, (length-local) / 0.07))
                env = attack * release
                val += 0.18 * env * math.sin(2 * math.pi * freq * local)
        frames.append(struct.pack("<h", int(max(-1, min(1, val)) * 32767)))
    with wave.open(str(ALERT_PATH), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(sr); wf.writeframes(b"".join(frames))


class AppLog:
    def __init__(self):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.gui_queue = queue.Queue()
        self._state_lock = threading.Lock()
        self.last_error_message = ""
        self.last_error_at = 0.0
        self.error_count = 0
        self.logger = logging.getLogger("raphael")
        self.logger.setLevel(logging.DEBUG)
        self.logger.handlers.clear()
        handler = RotatingFileHandler(LOG_PATH, maxBytes=2_000_000, backupCount=4, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", "%Y-%m-%d %H:%M:%S"))
        self.logger.addHandler(handler)

    def _write(self, level, message, gui=True, exc_info=False):
        getattr(self.logger, level)(message, exc_info=exc_info)
        if level == "error":
            with self._state_lock:
                self.last_error_message = safe_text(message, 500)
                self.last_error_at = time.time()
                self.error_count += 1
        if gui:
            self.gui_queue.put(message)

    def snapshot(self):
        with self._state_lock:
            return {
                "last_error": self.last_error_message,
                "last_error_at": float(self.last_error_at or 0.0),
                "error_count": int(self.error_count),
            }

    def info(self, msg, gui=True): self._write("info", msg, gui)
    def debug(self, msg, gui=False): self._write("debug", msg, gui)
    def warning(self, msg, gui=True): self._write("warning", msg, gui)
    def error(self, msg, gui=True, exc_info=False): self._write("error", msg, gui, exc_info)


class PersonaOverlay:
    """Transparent capture overlay driven by the active persona and real TTS waveform.

    Idle: invisible.
    Processing: optional persona-specific preparation state.
    Speaking: persona-specific voice-reactive manifestation.
    """
    TRANSPARENT = "#010203"

    def __init__(self, root, settings, log: AppLog):
        self.root = root
        self.settings = settings
        self.log = log
        self.state = "idle"
        self.target_level = 0.0
        self.display_level = 0.0
        self.angle = 0.0
        self.inner_angle = 0.0
        self.visual_persona = normalize_persona(settings)
        self.pending_visual_persona = None
        self.default_renderer = DefaultVisualRenderer(settings)
        self.robot_renderer = HyperactiveRobotRenderer(settings)
        self.last_tick = time.perf_counter()
        self._drag_origin = None
        self.position_cb = None
        self.draw_state = "idle"
        self.animation_mode = "none"
        self.animation_started = self.last_tick
        self.animation_scale = 1.0
        self.animation_reveal = 1.0
        self.state_transition_from = None
        self.state_transition_to = None
        self.state_transition_started = self.last_tick
        self.state_transition_blend = 1.0
        self.desktop_hidden = bool(settings.get("overlay_desktop_hidden", False))
        self._visible_geometry = None
        self.last_render_error = ""
        self.renderer_profile = self._renderer_profile_for(self.visual_persona)
        self.last_frame_items = 0
        self.peak_frame_items = 0

        # Persistent, separately-capturable surface. It remains mapped while idle
        # so OBS/TikTok Live Studio do not lose the Window Capture source.
        self.window = tk.Toplevel(root)
        self.window.title("Persona Visuals")
        apply_window_icon(self.window)
        self.window.overrideredirect(True)
        self.window.configure(bg=self.TRANSPARENT)
        try:
            self.window.attributes("-topmost", True)
        except Exception:
            pass
        try:
            self.window.wm_attributes("-transparentcolor", self.TRANSPARENT)
        except Exception as exc:
            self.log.warning(f"Overlay transparency unavailable | error={exc!r}")

        self.canvas = tk.Canvas(
            self.window,
            bg=self.TRANSPARENT,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self._drag_start)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._drag_end)

        # The only separate window is the capturable Persona Visuals surface.
        self.apply_settings(settings, log_change=False)
        self.last_tick_delay_ms = 33
        self.total_render_ticks = 0
        self.throttled_idle_ticks = 0
        self.root.after(33, self._tick)

    def _renderer_profile_for(self, persona):
        persona = normalize_persona(persona)
        if persona == "default":
            return self.default_renderer.profile
        if persona == "hyperactive_robot":
            return self.robot_renderer.profile
        return "raphael-seal-v4.20"

    def _activate_visual_persona(self, persona):
        persona = normalize_persona(persona)
        previous = getattr(self, "visual_persona", "raphael")
        self.visual_persona = persona
        self.pending_visual_persona = None
        self.renderer_profile = self._renderer_profile_for(persona)
        if previous != persona:
            self.log.info(
                f"Persona visual switched | from={persona_label(previous)!r} | "
                f"to={persona_label(persona)!r} | renderer={self.renderer_profile!r}",
                gui=False,
            )
        return persona

    def request_visual_persona(self, persona, defer_if_active=True):
        persona = normalize_persona(persona)
        current = getattr(self, "visual_persona", "raphael")
        if persona == current and not self.pending_visual_persona:
            return "unchanged"
        busy = (
            getattr(self, "state", "idle") != "idle" or
            getattr(self, "draw_state", "idle") != "idle" or
            getattr(self, "animation_mode", "none") != "none"
        )
        if defer_if_active and busy:
            self.pending_visual_persona = persona
            self.log.info(
                f"Persona visual switch deferred | current={persona_label(current)!r} | "
                f"pending={persona_label(persona)!r}",
                gui=False,
            )
            return "deferred"
        self._activate_visual_persona(persona)
        return "applied"

    def _commit_pending_visual_persona(self):
        pending = getattr(self, "pending_visual_persona", None)
        if pending:
            self._activate_visual_persona(pending)
            return True
        return False

    def visual_persona_status(self):
        current = persona_label(getattr(self, "visual_persona", "raphael"))
        pending = getattr(self, "pending_visual_persona", None)
        return current, (persona_label(pending) if pending else None)

    def _draw_persona_or_fallback(self, size, *, state, now, scale, reveal, speaking_mix):
        persona = getattr(self, "visual_persona", "raphael")
        if persona == "raphael":
            return False
        renderer = self.default_renderer if persona == "default" else self.robot_renderer
        try:
            renderer.draw(
                self.canvas,
                size=size,
                state=state,
                now=now,
                angle_degrees=self.angle,
                inner_angle_degrees=self.inner_angle,
                audio_level=self.display_level,
                scale=scale,
                reveal=reveal,
                speaking_mix=speaking_mix,
            )
            self.renderer_profile = renderer.profile
            return True
        except Exception as exc:
            # Visual failure must never affect speech. Fall back to Raphael's
            # proven procedural seal for the rest of this session.
            self.last_render_error = f"{persona_label(persona)} visual fallback: {exc!r}"
            self.log.error(
                f"Persona visual failure; falling back to Raphael seal | "
                f"persona={persona_label(persona)!r} | error={exc!r}",
                gui=False,
                exc_info=True,
            )
            self.visual_persona = "raphael"
            self.pending_visual_persona = None
            self.renderer_profile = "raphael-seal-v4.20"
            return False

    def _apply_capture_mode(self):
        mode = str(self.settings.get("overlay_capture_mode", "transparent")).lower()
        if mode == "chroma_green":
            bg = "#00FF00"
        elif mode == "chroma_magenta":
            bg = "#FF00FF"
        else:
            mode = "transparent"
            bg = self.TRANSPARENT
        try:
            # Keep a transparency key configured even in chroma modes, but choose a
            # key that is not the visible background so capture software sees the
            # green/magenta fallback normally.
            self.window.wm_attributes("-transparentcolor", self.TRANSPARENT)
        except Exception as exc:
            if mode == "transparent":
                self.log.warning(f"Overlay transparency unavailable | error={exc!r}")
        self.window.configure(bg=bg)
        self.canvas.configure(bg=bg)
        return mode, bg

    def apply_settings(self, settings, log_change=True):
        self.settings = settings
        self.default_renderer.update_settings(settings)
        self.robot_renderer.update_settings(settings)
        self.request_visual_persona(settings.get("assistant_persona", self.visual_persona), defer_if_active=True)
        self.desktop_hidden = bool(settings.get("overlay_desktop_hidden", self.desktop_hidden))
        size = max(220, min(900, int(settings.get("overlay_size", 420))))
        x = int(settings.get("overlay_x", 80))
        y = int(settings.get("overlay_y", 260))
        self._visible_geometry = f"{size}x{size}+{x}+{y}"
        if self.desktop_hidden:
            self.window.geometry(f"{size}x{size}-32000-32000")
        else:
            self.window.geometry(self._visible_geometry)
        self.canvas.configure(width=size, height=size)
        capture_mode, _ = self._apply_capture_mode()
        self._update_visibility()
        if log_change:
            motion = visual_motion(self.visual_persona)
            self.log.info(
                f"Persona visual configuration | enabled={bool(settings.get('overlay_enabled', True))} | "
                f"persona={persona_label(self.visual_persona)!r} | visual_profile={persona_visual_profile(self.visual_persona)!r} | renderer={self.renderer_profile!r} | "
                f"x={x} | y={y} | size={size} | capture={capture_mode!r} | "
                f"setup={bool(settings.get('overlay_setup_mode', False))} | motion={motion!r} | "
                f"backdrop={bool(settings.get('overlay_backdrop_enabled', False))} | "
                f"backdrop_opacity={float(settings.get('overlay_backdrop_opacity_percent', 28.0)):.1f}"
            )

    def set_state(self, state):
        state = str(state or "idle").lower()
        if state not in ("idle", "processing", "speaking"):
            state = "idle"
        now = time.perf_counter()
        animation_enabled = bool(self.settings.get("overlay_animation_enabled", True))

        # Idle is delayed visually so the manifestation can collapse/dissolve instead
        # of disappearing in a single frame. Processing -> Speaking stays on-screen.
        if state == "idle":
            # Multiple subsystems can independently report the end of the same speech
            # cycle (WindowsSpeech and EventPipeline). Do not restart an exit animation
            # that is already in progress; doing so created duplicate speaking -> idle
            # transitions in diagnostics and could make the dissolve appear to stutter.
            if self.state == "idle" and self.animation_mode == "exit":
                self._update_visibility()
                return
            if self.state != "idle" or self.draw_state != "idle":
                previous = self.draw_state if self.draw_state != "idle" else self.state
                self.state = "idle"
                self.target_level = 0.0
                self.state_transition_from = None
                self.state_transition_to = None
                self.state_transition_blend = 1.0
                if animation_enabled and previous != "idle":
                    self.draw_state = previous
                    self.animation_mode = "exit"
                    self.animation_started = now
                    self.log.info(f"Overlay transition | from={previous} | to=idle | animation=exit", gui=False)
                else:
                    self.draw_state = "idle"
                    self.animation_mode = "none"
                    self.log.info("Overlay state | state=idle", gui=False)
                    self._commit_pending_visual_persona()
            self._update_visibility()
            return

        previous_logical = self.state
        was_hidden = self.draw_state == "idle" or self.animation_mode == "exit"
        self.state = state
        if state != "speaking":
            self.target_level = 0.0

        if animation_enabled and was_hidden:
            self.draw_state = state
            self.state_transition_from = None
            self.state_transition_to = None
            self.state_transition_blend = 1.0
            self.animation_mode = "enter"
            self.animation_started = now
            self.log.info(f"Overlay transition | from=idle | to={state} | animation=manifest", gui=False)
        elif previous_logical != state:
            # Morph between the two active manifestations instead of swapping the
            # processing and speaking drawing functions on a single frame.
            if animation_enabled and previous_logical in ("processing", "speaking") and state in ("processing", "speaking"):
                self.state_transition_from = previous_logical
                self.state_transition_to = state
                self.state_transition_started = now
                self.state_transition_blend = 0.0
                self.draw_state = state
                self.log.info(
                    f"Overlay transition | from={previous_logical} | to={state} | animation=morph", gui=False
                )
            else:
                self.draw_state = state
                self.state_transition_from = None
                self.state_transition_to = None
                self.state_transition_blend = 1.0
                self.log.info(f"Overlay state | state={state}", gui=False)
        else:
            self.draw_state = state
        self._update_visibility()

    def set_voice_level(self, level):
        try:
            self.target_level = max(0.0, min(1.0, float(level)))
        except Exception:
            self.target_level = 0.0

    def _update_visibility(self):
        if not self.settings.get("overlay_enabled", True):
            self.window.withdraw()
            return
        # Never withdraw the capture surface just because it is hidden from the
        # desktop. Moving it off-screen keeps it mapped/rendering for Window Capture.
        self.window.deiconify()
        if self.desktop_hidden:
            size = max(220, min(900, int(self.settings.get("overlay_size", 420))))
            self.window.geometry(f"{size}x{size}-32000-32000")
            return
        if self._visible_geometry:
            self.window.geometry(self._visible_geometry)
        try:
            self.window.lift()
        except Exception:
            pass


    def hide_from_desktop(self):
        if not self.settings.get("overlay_enabled", True):
            return
        if not self.desktop_hidden:
            try:
                size = max(220, min(900, int(self.settings.get("overlay_size", 420))))
                x = self.window.winfo_x(); y = self.window.winfo_y()
                if x > -10000 and y > -10000:
                    self.settings["overlay_x"] = x
                    self.settings["overlay_y"] = y
                    self._visible_geometry = f"{size}x{size}+{x}+{y}"
            except Exception:
                pass
        self.desktop_hidden = True
        self.settings["overlay_desktop_hidden"] = True
        self._update_visibility()
        self.log.info("Overlay desktop visibility | hidden=true | capture_surface=active", gui=False)

    def show_on_desktop(self):
        self.desktop_hidden = False
        self.settings["overlay_desktop_hidden"] = False
        size = max(220, min(900, int(self.settings.get("overlay_size", 420))))
        x = int(self.settings.get("overlay_x", 80)); y = int(self.settings.get("overlay_y", 260))
        self._visible_geometry = f"{size}x{size}+{x}+{y}"
        self._update_visibility()
        self.log.info("Overlay desktop visibility | hidden=false | capture_surface=active", gui=False)

    def bring_to_front(self):
        self.show_on_desktop()
        try:
            self.window.lift()
        except Exception:
            pass

    def _drag_start(self, event):
        if self.desktop_hidden:
            return
        self._drag_origin = (event.x_root, event.y_root, self.window.winfo_x(), self.window.winfo_y())

    def _drag_move(self, event):
        if not self._drag_origin:
            return
        sx, sy, wx, wy = self._drag_origin
        nx = wx + event.x_root - sx
        ny = wy + event.y_root - sy
        self.window.geometry(f"+{nx}+{ny}")
        self.settings["overlay_x"] = nx
        self.settings["overlay_y"] = ny
        size = max(220, min(900, int(self.settings.get("overlay_size", 420))))
        self._visible_geometry = f"{size}x{size}+{nx}+{ny}"

    def _drag_end(self, _event=None):
        if not self._drag_origin:
            return
        self._drag_origin = None
        try:
            x = int(self.settings.get("overlay_x", self.window.winfo_x()))
            y = int(self.settings.get("overlay_y", self.window.winfo_y()))
            if callable(self.position_cb):
                self.position_cb(x, y)
        except Exception as exc:
            self.log.warning(f"Overlay position persistence callback failed | error={exc!r}", gui=False)

    @staticmethod
    def _point(cx, cy, radius, degrees):
        import math
        r = math.radians(degrees)
        return cx + math.cos(r) * radius, cy + math.sin(r) * radius

    @staticmethod
    def _blend(a, b, t):
        t = max(0.0, min(1.0, float(t)))
        def rgb(h):
            h = h.lstrip("#")
            return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))
        ar, ag, ab = rgb(a); br, bg, bb = rgb(b)
        return "#%02X%02X%02X" % (
            int(ar + (br-ar)*t), int(ag + (bg-ag)*t), int(ab + (bb-ab)*t)
        )

    def _draw_backdrop(self, size, scale=1.0, reveal=1.0):
        """Draw an optional soft, dark circular contrast bed behind Raphael.

        The capture surface uses Windows/Tk colour-key transparency, so a normal
        alpha-filled Canvas oval would become opaque. Instead this uses feathered
        stipple layers: the holes remain genuinely transparent/chroma while the
        dark pixels visually average into a translucent-looking black orb in
        stream capture. This keeps the existing no-glow renderer and capture path.
        """
        if not self.settings.get("overlay_backdrop_enabled", False):
            return
        reveal = max(0.0, min(1.0, float(reveal)))
        if reveal <= 0.01:
            return
        scale = max(0.05, float(scale))
        opacity = max(5.0, min(80.0, float(self.settings.get("overlay_backdrop_opacity_percent", 28.0))))
        size_pct = max(85.0, min(150.0, float(self.settings.get("overlay_backdrop_size_percent", 112.0))))
        softness = max(0.0, min(100.0, float(self.settings.get("overlay_backdrop_softness_percent", 70.0))))

        cx = cy = size / 2.0
        radius = size * 0.405 * (size_pct / 100.0) * scale

        # More softness means a wider feather and an extra transition layer. The
        # density is intentionally restrained; this is a contrast backdrop, not a
        # black badge or a new glow effect.
        layer_count = 1 if softness < 18 else (2 if softness < 58 else 3)
        feather = 0.04 + 0.20 * (softness / 100.0)
        if layer_count == 1:
            radii = [1.0]
        elif layer_count == 2:
            radii = [1.0, max(0.58, 1.0 - feather)]
        else:
            radii = [1.0, max(0.64, 1.0 - feather * 0.62), max(0.48, 1.0 - feather * 1.35)]

        # Built-in Tk stipples are stable on Windows and preserve transparent
        # holes. Keep low-opacity settings sparse; increase density only when the
        # user deliberately asks for a darker backdrop.
        if opacity < 42.0:
            stipples = ["gray12"] * layer_count
        elif opacity < 64.0:
            stipples = (["gray12"] * max(0, layer_count - 1)) + ["gray25"]
        else:
            stipples = (["gray12"] * max(0, layer_count - 2)) + (["gray25"] if layer_count > 1 else []) + ["gray50"]
            stipples = stipples[-layer_count:]

        # Opacity also nudges the stippled pixels between charcoal and black. Fade
        # toward charcoal during manifestation/dismissal so the backdrop arrives
        # and leaves with the seal rather than popping on/off.
        darkness = (opacity / 80.0) * self._smoothstep(reveal)
        edge_soft = softness / 100.0
        for index, (rf, stipple) in enumerate(zip(radii, stipples)):
            rr = radius * rf
            layer_t = (index + 1) / max(1, layer_count)
            # Outer feather remains slightly lighter than the centre.
            strength = darkness * (0.56 + 0.34 * layer_t + 0.10 * (1.0 - edge_soft))
            channel = int(max(0, min(24, 24 * (1.0 - strength))))
            fill = f"#{channel:02X}{channel:02X}{channel:02X}"
            self.canvas.create_oval(
                cx-rr, cy-rr, cx+rr, cy+rr,
                fill=fill, outline="", stipple=stipple, tags="frame"
            )

    def _draw_arc_ring(self, cx, cy, radius, angle, color, width=1, segments=12, coverage=0.58):
        extent = (360.0 / segments) * coverage
        step = 360.0 / segments
        box = (cx-radius, cy-radius, cx+radius, cy+radius)
        contrast = max(1, int(round(float(self.settings.get("overlay_contrast_width", 2.0)))))
        for i in range(segments):
            start = angle + i*step
            # Dark navy under-stroke keeps the luminous geometry readable over bright/busy footage.
            self.canvas.create_arc(
                *box, start=start, extent=extent,
                style=tk.ARC, outline="#061923", width=width + contrast*2, tags="frame"
            )
            self.canvas.create_arc(
                *box, start=start, extent=extent,
                style=tk.ARC, outline=color, width=width, tags="frame"
            )

    def _draw_processing(self, size, now, scale=1.0, reveal=1.0):
        import math
        if not self.settings.get("overlay_processing_glow", True):
            return
        if self._draw_persona_or_fallback(size, state="processing", now=now, scale=scale, reveal=reveal, speaking_mix=0.0):
            return
        cx = cy = size / 2
        scale = max(0.05, float(scale))
        reveal = max(0.0, min(1.0, float(reveal)))
        radius = size * 0.34 * scale
        phase = (math.sin(now * 2.2) + 1.0) / 2.0
        contrast = max(1, int(round(float(self.settings.get("overlay_contrast_width", 2.0)))))

        # Processing is deliberately dimmer than speaking, but has enough contrast
        # to remain visible while the app is collecting a burst of gifts.
        for rr, col, width in [
            (radius, "#62DCEB", 2),
            (radius*0.88, "#4FA8C4", 1),
        ]:
            self.canvas.create_oval(cx-rr, cy-rr, cx+rr, cy+rr,
                                    outline="#061923", width=width+contrast*2, tags="frame")
            self.canvas.create_oval(cx-rr, cy-rr, cx+rr, cy+rr,
                                    outline=col, width=width, tags="frame")

        self._draw_arc_ring(cx, cy, radius*1.02, self.angle*0.45, "#8CF5FF", 2, 16, max(0.05, 0.34*reveal))
        self._draw_arc_ring(cx, cy, radius*0.76, -self.angle*0.30, "#FF9D2E", 1, 10, max(0.05, 0.42*reveal))

        if reveal > 0.38:
            marker_count = max(2, int(8 * min(1.0, (reveal-0.38)/0.62)))
        else:
            marker_count = 0
        for i in range(marker_count):
            a = self.angle*0.30 + i*45
            x, y = self._point(cx, cy, radius*0.93, a)
            rr = max(1.8, size*0.0055)
            self.canvas.create_oval(x-rr-1, y-rr-1, x+rr+1, y+rr+1,
                                    outline="#061923", width=2, tags="frame")
            self.canvas.create_oval(x-rr, y-rr, x+rr, y+rr,
                                    outline="#E8FEFF", width=1, tags="frame")

        halo = size * (0.032 + phase*0.008) * scale
        core = size * (0.012 + phase*0.003) * scale
        # Cyan outer aura, orange/amber centre: visible without becoming a giant reactor.
        self.canvas.create_oval(cx-halo*2.1, cy-halo*2.1, cx+halo*2.1, cy+halo*2.1,
                                outline="#061923", width=4, tags="frame")
        self.canvas.create_oval(cx-halo*2.0, cy-halo*2.0, cx+halo*2.0, cy+halo*2.0,
                                outline="#4CA7BE", width=2, tags="frame")
        self.canvas.create_oval(cx-halo, cy-halo, cx+halo, cy+halo,
                                outline="#FFF1CF", width=3, tags="frame")
        self.canvas.create_oval(cx-core*1.8, cy-core*1.8, cx+core*1.8, cy+core*1.8,
                                fill="#FF9D2E", outline="#FFD98C", width=2, tags="frame")
        self.canvas.create_oval(cx-core*0.7, cy-core*0.7, cx+core*0.7, cy+core*0.7,
                                fill="#FFF7DF", outline="#FFFFFF", width=1, tags="frame")

    def _draw_speaking(self, size, scale=1.0, reveal=1.0):
        import math
        if self._draw_persona_or_fallback(size, state="speaking", now=time.perf_counter(), scale=scale, reveal=reveal, speaking_mix=1.0):
            return
        cx = cy = size / 2
        scale = max(0.05, float(scale))
        reveal = max(0.0, min(1.0, float(reveal)))
        radius = size * 0.405 * scale
        contrast = max(1, int(round(float(self.settings.get("overlay_contrast_width", 2.0)))))

        def outlined_oval(rr, color, width):
            self.canvas.create_oval(cx-rr, cy-rr, cx+rr, cy+rr,
                                    outline="#061923", width=width+contrast*2, tags="frame")
            self.canvas.create_oval(cx-rr, cy-rr, cx+rr, cy+rr,
                                    outline=color, width=width, tags="frame")

        # High-contrast layered skill rings. Ice-cyan/white remains the main language,
        # with orange/amber used as Raphael's active energy accent.
        outlined_oval(radius, "#F1FEFF", 2)
        outlined_oval(radius*0.94, "#59B9D2", 1)
        outlined_oval(radius*0.78, "#78E8F4", 2)
        outlined_oval(radius*0.61, "#FFD07A", 1)

        self._draw_arc_ring(cx, cy, radius*1.015, self.angle, "#FFFFFF", 2, 24, max(0.04, 0.44*reveal))
        self._draw_arc_ring(cx, cy, radius*0.90, self.inner_angle, "#89F4FF", 2, 18, max(0.04, 0.54*reveal))
        self._draw_arc_ring(cx, cy, radius*0.70, -self.inner_angle*0.65, "#FF9D2E", 2, 12, max(0.04, 0.42*reveal))

        # Rune/sigil belt: white/cyan symbols with a dark offset shadow.
        runes = ("◇", "△", "○", "□", "✦", "⋄", "⊙", "Ⅰ")
        font_size = max(7, int(size*0.024*scale))
        rune_count = 20 if reveal >= 0.72 else (12 if reveal >= 0.52 else 0)
        for i in range(rune_count):
            a = self.angle + i*15.0
            x, y = self._point(cx, cy, radius*0.855, a)
            sym = runes[i % len(runes)]
            self.canvas.create_text(
                x+1.5, y+1.5, text=sym, fill="#061923",
                font=("Segoe UI Symbol", font_size, "bold"), angle=-(a+90), tags="frame"
            )
            self.canvas.create_text(
                x, y, text=sym, fill=("#FFD07A" if i % 6 == 0 else "#E9FEFF"),
                font=("Segoe UI Symbol", font_size), angle=-(a+90), tags="frame"
            )

        # Radial spokes: dark underlay then visible cyan/orange details.
        spoke_count = 16 if reveal >= 0.35 else (8 if reveal >= 0.20 else 0)
        for i in range(spoke_count):
            a = i*22.5
            x1, y1 = self._point(cx, cy, radius*0.63, a)
            x2, y2 = self._point(cx, cy, radius*(0.70 if i%2 else 0.74), a)
            self.canvas.create_line(x1, y1, x2, y2, fill="#061923", width=3, tags="frame")
            self.canvas.create_line(x1, y1, x2, y2,
                                    fill=("#FFB347" if i % 4 == 0 else "#70CFE0"), width=1, tags="frame")

        inner = radius * 0.49
        oct_pts = []
        for i in range(8):
            oct_pts.extend(self._point(cx, cy, inner, -90 + i*45))
        self.canvas.create_polygon(*oct_pts, outline="#061923", fill="", width=4, tags="frame")
        self.canvas.create_polygon(*oct_pts, outline="#D8FCFF", fill="", width=1, tags="frame")
        diamond = []
        for i in range(4):
            diamond.extend(self._point(cx, cy, inner*0.72, 45+i*90))
        self.canvas.create_polygon(*diamond, outline="#061923", fill="", width=4, tags="frame")
        self.canvas.create_polygon(*diamond, outline="#FFD07A", fill="", width=2, tags="frame")

        # Actual TTS waveform drives a white-hot amber core surrounded by cyan energy.
        gain = max(0.5, min(5.0, float(self.settings.get("overlay_pulse_gain", 1.9))))
        level = max(0.0, min(1.0, self.display_level * gain))
        base = size * 0.020 * scale
        pulse = size * 0.050 * level * scale
        halo = base*3.25 + pulse*1.50
        aura = base*2.05 + pulse*0.96
        core = base*1.02 + pulse*0.48
        spark = base*0.42 + pulse*0.16
        halo_col = self._blend("#3F8FA8", "#C9FAFF", level)
        amber_col = self._blend("#FF8A1E", "#FFD36E", level)

        self.canvas.create_oval(cx-halo, cy-halo, cx+halo, cy+halo,
                                outline="#061923", width=5, tags="frame")
        self.canvas.create_oval(cx-halo+2, cy-halo+2, cx+halo-2, cy+halo-2,
                                outline=halo_col, width=3, tags="frame")
        self.canvas.create_oval(cx-aura, cy-aura, cx+aura, cy+aura,
                                fill="#8CEAF3", outline="#E9FEFF", width=2, tags="frame")
        self.canvas.create_oval(cx-core, cy-core, cx+core, cy+core,
                                fill=amber_col, outline="#FFE2A3", width=3, tags="frame")
        self.canvas.create_oval(cx-spark, cy-spark, cx+spark, cy+spark,
                                fill="#FFF9E7", outline="#FFFFFF", width=1, tags="frame")

    @staticmethod
    def _smoothstep(t):
        t = max(0.0, min(1.0, float(t)))
        return t*t*(3.0 - 2.0*t)

    def _draw_processing_to_speaking(self, size, now, blend, scale=1.0, reveal=1.0):
        if self._draw_persona_or_fallback(size, state="speaking", now=now, scale=scale, reveal=reveal, speaking_mix=self._smoothstep(blend)):
            return
        """Morph the live processing manifestation into the speaking one.

        This deliberately draws one evolving geometry instead of cross-cutting
        between two separate canvases, keeping the gift-wait -> voice handoff smooth.
        """
        import math
        b = self._smoothstep(blend)
        cx = cy = size / 2
        scale = max(0.05, float(scale))
        reveal = max(0.0, min(1.0, float(reveal)))
        contrast = max(1, int(round(float(self.settings.get("overlay_contrast_width", 2.0)))))

        # Processing uses a tighter circle. It expands into the full speaking seal.
        radius = size * (0.34 + 0.065*b) * scale

        def outlined(rr, color, width=1):
            self.canvas.create_oval(cx-rr, cy-rr, cx+rr, cy+rr,
                                    outline="#061923", width=width+contrast*2, tags="frame")
            self.canvas.create_oval(cx-rr, cy-rr, cx+rr, cy+rr,
                                    outline=color, width=width, tags="frame")

        outlined(radius, self._blend("#62DCEB", "#F1FEFF", b), 2)
        outlined(radius*(0.88 + 0.06*b), self._blend("#4FA8C4", "#59B9D2", b), 1)
        if b > 0.12:
            outlined(radius*(0.72 + 0.06*b), "#78E8F4", 2)
        if b > 0.30:
            outlined(radius*(0.56 + 0.05*b), "#FFD07A", 1)

        # Arc density and coverage build progressively while rotation speed is
        # interpolated separately in _tick().
        self._draw_arc_ring(cx, cy, radius*1.015, self.angle,
                            self._blend("#8CF5FF", "#FFFFFF", b), 2,
                            int(16 + 8*b), 0.34 + 0.10*b)
        self._draw_arc_ring(cx, cy, radius*(0.76 + 0.14*b), self.inner_angle,
                            "#89F4FF", 2 if b > 0.35 else 1,
                            int(10 + 8*b), 0.42 + 0.12*b)
        if b > 0.20:
            self._draw_arc_ring(cx, cy, radius*(0.62 + 0.08*b), -self.inner_angle*0.65,
                                "#FF9D2E", 2, 12, 0.28 + 0.14*b)

        # The analysis markers resolve into the full rune belt.
        rune_progress = self._smoothstep((b - 0.18) / 0.82)
        rune_count = int(24 * rune_progress)
        runes = ("◇", "△", "○", "□", "✦", "⋄", "⊙", "Ⅰ")
        font_size = max(7, int(size*0.024*scale))
        for i in range(rune_count):
            a = self.angle + i*15.0
            x, y = self._point(cx, cy, radius*0.855, a)
            sym = runes[i % len(runes)]
            self.canvas.create_text(x+1.5, y+1.5, text=sym, fill="#061923",
                                    font=("Segoe UI Symbol", font_size, "bold"), angle=-(a+90), tags="frame")
            self.canvas.create_text(x, y, text=sym,
                                    fill=("#FFD07A" if i % 6 == 0 else "#E9FEFF"),
                                    font=("Segoe UI Symbol", font_size), angle=-(a+90), tags="frame")

        spoke_progress = self._smoothstep((b - 0.26) / 0.74)
        for i in range(int(16 * spoke_progress)):
            a = i*22.5
            x1, y1 = self._point(cx, cy, radius*0.63, a)
            x2, y2 = self._point(cx, cy, radius*(0.70 if i%2 else 0.74), a)
            self.canvas.create_line(x1, y1, x2, y2, fill="#061923", width=3, tags="frame")
            self.canvas.create_line(x1, y1, x2, y2,
                                    fill=("#FFB347" if i % 4 == 0 else "#70CFE0"), width=1, tags="frame")

        if b > 0.32:
            inner = radius * (0.40 + 0.09*b)
            oct_pts = []
            for i in range(8):
                oct_pts.extend(self._point(cx, cy, inner, -90 + i*45))
            self.canvas.create_polygon(*oct_pts, outline="#061923", fill="", width=4, tags="frame")
            self.canvas.create_polygon(*oct_pts, outline="#D8FCFF", fill="", width=1, tags="frame")
            if b > 0.52:
                diamond = []
                for i in range(4):
                    diamond.extend(self._point(cx, cy, inner*0.72, 45+i*90))
                self.canvas.create_polygon(*diamond, outline="#061923", fill="", width=4, tags="frame")
                self.canvas.create_polygon(*diamond, outline="#FFD07A", fill="", width=2, tags="frame")

        # Begin with the quiet processing spark, then smoothly hand control to the
        # real TTS amplitude so the center does not suddenly jump when speech starts.
        gain = max(0.5, min(5.0, float(self.settings.get("overlay_pulse_gain", 1.9))))
        voice_level = max(0.0, min(1.0, self.display_level * gain)) * b
        quiet_phase = (math.sin(now * 2.2) + 1.0) * 0.5
        level = min(1.0, voice_level + (1.0-b)*(0.05 + quiet_phase*0.05))
        base = size * (0.015 + 0.005*b) * scale
        pulse = size * 0.050 * level * scale
        halo = base*(2.35 + 0.90*b) + pulse*1.50
        aura = base*(1.65 + 0.40*b) + pulse*0.96
        core = base*(0.90 + 0.12*b) + pulse*0.48
        spark = base*0.42 + pulse*0.16
        halo_col = self._blend("#3F8FA8", "#C9FAFF", level)
        amber_col = self._blend("#FF8A1E", "#FFD36E", level)

        self.canvas.create_oval(cx-halo, cy-halo, cx+halo, cy+halo, outline="#061923", width=5, tags="frame")
        self.canvas.create_oval(cx-halo+2, cy-halo+2, cx+halo-2, cy+halo-2, outline=halo_col, width=3, tags="frame")
        self.canvas.create_oval(cx-aura, cy-aura, cx+aura, cy+aura, fill="#8CEAF3", outline="#E9FEFF", width=2, tags="frame")
        self.canvas.create_oval(cx-core, cy-core, cx+core, cy+core, fill=amber_col, outline="#FFE2A3", width=3, tags="frame")
        self.canvas.create_oval(cx-spark, cy-spark, cx+spark, cy+spark, fill="#FFF9E7", outline="#FFFFFF", width=1, tags="frame")

    def _draw_setup_frame(self, size):
        if not self.settings.get("overlay_setup_mode", False):
            return
        pad = max(6, int(size * 0.018))
        self.canvas.create_rectangle(
            pad, pad, size-pad, size-pad, outline="#F2FEFF", width=2, dash=(7, 5), tags="frame"
        )
        self.canvas.create_text(
            size/2, max(18, size*0.055), text=f"{persona_label(self.visual_persona).upper()} VISUAL — CAPTURE THIS WINDOW",
            fill="#F2FEFF", font=("Segoe UI", max(8, int(size*0.026)), "bold"), tags="frame"
        )
        self.canvas.create_text(
            size/2, size-max(18, size*0.055), text="Turn Setup Mode off before going live",
            fill="#B8EAF1", font=("Segoe UI", max(7, int(size*0.020))), tags="frame"
        )

    @staticmethod
    def _ease_out_back(t):
        t = max(0.0, min(1.0, float(t)))
        c1 = 1.25
        c3 = c1 + 1.0
        x = t - 1.0
        return 1.0 + c3*x*x*x + c1*x*x

    @staticmethod
    def _ease_in_cubic(t):
        t = max(0.0, min(1.0, float(t)))
        return t*t*t

    def _tick(self):
        try:
            now = time.perf_counter()
            dt = min(0.1, max(0.0, now - self.last_tick))
            self.last_tick = now

            # Fast attack / smoother release keeps syllable movement readable.
            alpha = 0.48 if self.target_level > self.display_level else 0.20
            self.display_level += (self.target_level - self.display_level) * alpha

            # Manifestation animation. We animate the geometry itself rather than
            # window alpha, which keeps transparent/chroma capture modes reliable.
            self.animation_scale = 1.0
            self.animation_reveal = 1.0
            if self.animation_mode == "enter":
                duration = max(0.10, float(self.settings.get("overlay_enter_seconds", 0.48)))
                p = (now - self.animation_started) / duration
                if p >= 1.0:
                    self.animation_mode = "none"
                    self.animation_scale = 1.0
                    self.animation_reveal = 1.0
                    self.log.info(f"Overlay manifestation complete | state={self.draw_state}", gui=False)
                else:
                    eased = self._ease_out_back(p)
                    self.animation_scale = 0.42 + 0.58 * eased
                    self.animation_reveal = max(0.0, min(1.0, p * 1.18))
            elif self.animation_mode == "exit":
                duration = max(0.10, float(self.settings.get("overlay_exit_seconds", 0.34)))
                p = (now - self.animation_started) / duration
                if p >= 1.0:
                    self.animation_mode = "none"
                    self.draw_state = "idle"
                    self.animation_scale = 0.0
                    self.animation_reveal = 0.0
                    self.display_level = 0.0
                    self.log.info("Overlay dismissal complete | state=idle", gui=False)
                    self._commit_pending_visual_persona()
                else:
                    eased = self._ease_in_cubic(p)
                    self.animation_scale = 1.0 - 0.46 * eased
                    self.animation_reveal = max(0.0, 1.0 - p * 1.12)

            # Smooth active-state morph (normally Processing -> Speaking).
            transition_active = (
                self.state_transition_from in ("processing", "speaking") and
                self.state_transition_to in ("processing", "speaking")
            )
            if transition_active:
                duration = max(0.10, float(self.settings.get("overlay_state_transition_seconds", 0.32)))
                p = (now - self.state_transition_started) / duration
                if p >= 1.0:
                    self.state_transition_blend = 1.0
                    finished_from = self.state_transition_from
                    finished_to = self.state_transition_to
                    self.state_transition_from = None
                    self.state_transition_to = None
                    transition_active = False
                    self.log.info(
                        f"Overlay morph complete | from={finished_from} | to={finished_to}", gui=False
                    )
                else:
                    self.state_transition_blend = self._smoothstep(p)

            active_state = self.draw_state
            if active_state in ("processing", "speaking"):
                if self.visual_persona == "raphael":
                    base_speed = float(self.settings.get("overlay_ring_speed_dps", 10.0))
                    inner_base = float(self.settings.get("overlay_inner_speed_dps", -3.5))
                else:
                    motion = visual_motion(self.visual_persona)
                    base_speed = float(motion.get("outer_speed", 10.0))
                    inner_base = float(motion.get("inner_speed", -3.5))
                if transition_active and self.state_transition_from == "processing" and self.state_transition_to == "speaking":
                    speed_factor = 0.42 + (1.0 - 0.42) * self.state_transition_blend
                elif transition_active and self.state_transition_from == "speaking" and self.state_transition_to == "processing":
                    speed_factor = 1.0 - (1.0 - 0.42) * self.state_transition_blend
                else:
                    speed_factor = 0.42 if active_state == "processing" else 1.0
                speed = base_speed * speed_factor
                if self.animation_mode == "exit":
                    speed *= 1.75
                self.angle = (self.angle + speed * dt) % 360.0

                inner_factor = 0.62 + 0.38 * speed_factor
                self.inner_angle = (self.inner_angle + inner_base * inner_factor * dt) % 360.0

            if self.window.state() != "withdrawn":
                size = max(1, self.canvas.winfo_width())
                self.canvas.delete("frame")
                backdrop_active = (
                    active_state == "speaking" or
                    (active_state == "processing" and self.settings.get("overlay_processing_glow", True)) or
                    (transition_active and self.state_transition_to == "speaking")
                )
                if backdrop_active:
                    self._draw_backdrop(size, self.animation_scale, self.animation_reveal)
                if transition_active and self.state_transition_from == "processing" and self.state_transition_to == "speaking":
                    self._draw_processing_to_speaking(
                        size, now, self.state_transition_blend,
                        self.animation_scale, self.animation_reveal
                    )
                elif transition_active and self.state_transition_from == "speaking" and self.state_transition_to == "processing":
                    self._draw_processing_to_speaking(
                        size, now, 1.0-self.state_transition_blend,
                        self.animation_scale, self.animation_reveal
                    )
                elif active_state == "processing":
                    self._draw_processing(size, now, self.animation_scale, self.animation_reveal)
                elif active_state == "speaking":
                    self._draw_speaking(size, self.animation_scale, self.animation_reveal)
                self._draw_setup_frame(size)
                try:
                    self.last_frame_items = len(self.canvas.find_withtag("frame"))
                    self.peak_frame_items = max(self.peak_frame_items, self.last_frame_items)
                except Exception:
                    pass
        except Exception as exc:
            self.last_render_error = repr(exc)
            self.log.error(f"Overlay render failure | error={exc!r}", gui=False, exc_info=True)
        finally:
            # The visual only needs animation cadence while it is actually visible
            # or transitioning. An off-screen/transparent idle overlay redrawing ~200
            # canvas items 30 times per second was the main background CPU cost.
            active_visual = (
                self.draw_state in ("processing", "speaking") or
                self.animation_mode != "none" or
                self.state_transition_from is not None or
                self.state_transition_to is not None or
                abs(float(self.target_level)) > 0.001 or
                abs(float(self.display_level)) > 0.002 or
                bool(self.settings.get("overlay_setup_mode", False))
            )
            if active_visual:
                delay_ms = 33
                self.total_render_ticks += 1
            elif self.desktop_hidden:
                delay_ms = 1000
                self.throttled_idle_ticks += 1
            else:
                delay_ms = 250
                self.throttled_idle_ticks += 1
            self.last_tick_delay_ms = delay_ms
            self.root.after(delay_ms, self._tick)

    def demo_speaking(self, seconds=4.5):
        def worker():
            import math
            self.root.after(0, lambda: self.set_state("speaking"))
            start = time.perf_counter()
            while time.perf_counter() - start < seconds:
                t = time.perf_counter() - start
                envelope = max(0.0, math.sin(t * 8.0)) * (0.35 + 0.4 * max(0.0, math.sin(t * 2.1)))
                self.root.after(0, lambda v=envelope: self.set_voice_level(v))
                time.sleep(0.04)
            self.root.after(0, lambda: self.set_voice_level(0.0))
            self.root.after(0, lambda: self.set_state("idle"))
        threading.Thread(target=worker, daemon=True, name="Raphael-Overlay-Demo").start()

    def demo_transition(self):
        def worker():
            self.root.after(0, lambda: self.set_state("processing"))
            time.sleep(1.6)
            self.root.after(0, lambda: self.set_state("speaking"))
            import math
            start = time.perf_counter()
            while time.perf_counter() - start < 3.2:
                t = time.perf_counter() - start
                envelope = max(0.0, math.sin(t * 8.0)) * (0.32 + 0.42 * max(0.0, math.sin(t * 2.1)))
                self.root.after(0, lambda v=envelope: self.set_voice_level(v))
                time.sleep(0.04)
            self.root.after(0, lambda: self.set_voice_level(0.0))
            self.root.after(0, lambda: self.set_state("idle"))
        threading.Thread(target=worker, daemon=True).start()

    def demo_processing(self, seconds=2.5):
        self.set_state("processing")
        self.root.after(int(seconds*1000), lambda: self.set_state("idle"))

    def close(self):
        try:
            self.window.destroy()
        except Exception:
            pass


class AudioRouter:
    def __init__(self, settings, log: AppLog):
        self.settings = settings
        self.log = log
        self.device_map = {"Default audio device": None}
        self.voice_level_cb = None
        self._playback_lock = threading.Lock()
        self._playback_active = False
        self._stop_requested = False
        self._device_cache_labels = None
        self._device_cache_at = 0.0
        self.device_enumerations = 0
        ensure_alert_sound()

    def set_voice_level_callback(self, callback):
        self.voice_level_cb = callback

    def stop_playback(self, reason="operator"):
        """Stop the currently playing sound without changing the selected endpoint."""
        with self._playback_lock:
            active = bool(self._playback_active)
            self._stop_requested = True
        if sd is not None:
            try:
                sd.stop()
            except Exception as exc:
                self.log.warning(f"Audio stop request failed | reason={reason!r} | error={exc!r}", gui=False)
        self.log.info(f"Audio stop requested | reason={reason!r} | active={active}", gui=False)
        return active

    def update(self, settings):
        self.settings = settings

    def devices(self, force=False, max_age=60.0):
        """Return selectable output devices with a short-lived cache.

        PortAudio enumeration is surprisingly expensive on machines with many
        virtual endpoints. Background mode used to query all devices on every
        remote health probe; cache the result and only force a refresh when the
        operator explicitly requests one or when a configured endpoint is missing.
        """
        now = time.monotonic()
        if (
            not force and self._device_cache_labels is not None and
            (now - self._device_cache_at) < max(1.0, float(max_age))
        ):
            return list(self._device_cache_labels)

        labels = ["Default audio device"]
        self.device_map = {"Default audio device": None}
        if sd is None:
            self.log.warning("Audio enumeration unavailable | package=sounddevice")
            self._device_cache_labels = list(labels)
            self._device_cache_at = now
            return labels
        try:
            devices = sd.query_devices()
            hostapis = sd.query_hostapis()
            for idx, dev in enumerate(devices):
                if int(dev.get("max_output_channels", 0)) <= 0:
                    continue
                name = str(dev.get("name", "")).strip()
                host_idx = int(dev.get("hostapi", 0))
                host = str(hostapis[host_idx].get("name", "")) if host_idx < len(hostapis) else ""
                label = f"{name} ({host})" if host and host.lower() not in name.lower() else name
                if label in self.device_map:
                    label = f"{label} [#{idx}]"
                self.device_map[label] = idx
                labels.append(label)
            self.device_enumerations += 1
            self._device_cache_labels = list(labels)
            self._device_cache_at = time.monotonic()
            self.log.info(f"Audio devices enumerated | outputs={len(labels)-1} | cache=refreshed", gui=False)
        except Exception as exc:
            self.log.error(f"Audio enumeration failure | error={exc!r}", exc_info=True)
        return labels

    def selected_index(self):
        label = str(self.settings.get("audio_output") or "Default audio device")
        if label == "Default audio device":
            return None
        # Revalidate the real endpoint at most once per minute before playback.
        # This keeps strict routing safe after device changes without continuously
        # enumerating dozens of virtual endpoints while Raphael is idle.
        self.devices(max_age=60.0)
        if label not in self.device_map:
            self.devices(force=True)
        if label not in self.device_map:
            raise RuntimeError(
                f"Configured audio output is unavailable: {label}. "
                "Raphael will not fall back to the Windows default device."
            )
        return self.device_map[label]

    def read_wav(self, path):
        if np is None:
            raise RuntimeError("numpy is not installed")
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            width = wf.getsampwidth()
            rate = wf.getframerate()
            frames = wf.getnframes()
            raw = wf.readframes(frames)
        if width != 2:
            raise RuntimeError(f"Unsupported WAV sample width: {width}")
        arr = np.frombuffer(raw, dtype=np.int16)
        arr = arr.reshape((-1, channels)) if channels > 1 else arr.reshape((-1, 1))
        return arr, rate

    def apply_echo(self, audio, rate):
        """Apply the active persona's built-in voice-processing preset."""
        effects = voice_effects(self.settings)
        if np is None or not effects.get("echo_enabled", False):
            return audio
        delay_ms = max(1, int(effects.get("echo_delay_ms", 1)))
        mix = max(0.0, min(0.35, float(effects.get("echo_mix", 0.0))))
        decay = max(0.0, min(0.5, float(effects.get("echo_decay", 0.0))))
        if mix <= 0:
            return audio
        dry = audio.astype(np.float32)
        delay = max(1, int(rate * delay_ms / 1000.0))
        extra = delay * 2
        out = np.zeros((len(dry)+extra, dry.shape[1]), dtype=np.float32)
        out[:len(dry)] += dry
        out[delay:delay+len(dry)] += dry * mix
        out[2*delay:2*delay+len(dry)] += dry * (mix * decay)
        peak = float(np.max(np.abs(out))) if len(out) else 1.0
        if peak > 32700:
            out *= 32700.0 / peak
        return out.astype(np.int16)

    def apply_voice_character(self, audio, rate):
        """Apply subtle persona-owned timbre shaping before echo/gain.

        Hyperactive Robot gets a slightly brighter/higher comic-robot delivery
        without cloning or bundling any protected character voice. Other
        personas pass through unchanged.
        """
        if np is None:
            return audio
        effects = voice_effects(self.settings)
        try:
            pitch = max(0.96, min(1.18, float(effects.get("pitch_factor", 1.0))))
            bass_cut_hz = max(0.0, min(260.0, float(effects.get("bass_cut_hz", 0.0))))
            presence = max(0.0, min(0.35, float(effects.get("presence_boost", 0.0))))
            drive = max(1.0, min(1.30, float(effects.get("robot_drive", 1.0))))
        except Exception:
            pitch, bass_cut_hz, presence, drive = 1.0, 0.0, 0.0, 1.0

        if abs(pitch - 1.0) < 0.005 and bass_cut_hz <= 1.0 and presence <= 0.001 and drive <= 1.001:
            return audio

        source = audio.astype(np.float32, copy=False)
        if source.ndim == 1:
            source = source.reshape((-1, 1))

        # Shorten the PCM stream while keeping the playback sample rate fixed:
        # a restrained pitch/speed lift that keeps speech intelligible.
        if abs(pitch - 1.0) >= 0.005 and len(source) > 8:
            frames = max(1, int(round(len(source) / pitch)))
            positions = np.arange(frames, dtype=np.float64) * pitch
            positions = np.minimum(positions, len(source) - 1)
            old = np.arange(len(source), dtype=np.float64)
            shifted = np.empty((frames, source.shape[1]), dtype=np.float32)
            for channel in range(source.shape[1]):
                shifted[:, channel] = np.interp(positions, old, source[:, channel])
            source = shifted

        normal = source / 32768.0

        # A gentle first-order high-pass removes some chest/bass weight from the
        # male source voice. That keeps the result light and forward instead of
        # sounding like a deep announcer with a robot effect added afterwards.
        if bass_cut_hz > 1.0 and len(normal) > 1 and float(rate) > 0:
            rc = 1.0 / (2.0 * np.pi * bass_cut_hz)
            dt = 1.0 / float(rate)
            alpha = rc / (rc + dt)
            filtered = np.zeros_like(normal)
            filtered[0] = normal[0]
            for index in range(1, len(normal)):
                filtered[index] = alpha * (
                    filtered[index - 1] + normal[index] - normal[index - 1]
                )
            # Blend rather than fully high-pass so names remain natural.
            normal = normal * 0.38 + filtered * 0.82

        if presence > 0.001 and len(normal) > 1:
            delta = np.zeros_like(normal)
            delta[1:] = normal[1:] - normal[:-1]
            normal = normal + delta * (presence * 1.8)

        if drive > 1.001:
            normal = np.tanh(normal * drive) / np.tanh(drive)

        out = np.clip(normal * 32767.0, -32768.0, 32767.0).astype(np.int16)
        self.log.info(
            f"Persona timbre | persona={persona_label(self.settings)!r} | "
            f"pitch_factor={pitch:.3f} | bass_cut_hz={bass_cut_hz:.1f} | "
            f"presence={presence:.3f} | drive={drive:.3f}",
            gui=False,
        )
        return out

    def apply_voice_gain(self, audio):
        """Boost the active persona voice after SAPI/effects with a soft limiter.

        SAPI's own volume tops out at 100, so a separate digital gain stage is
        required when a virtual stream mix still sounds quiet.  tanh limiting
        preserves the boost on normal speech while avoiding hard int16 clipping.
        """
        if np is None:
            return audio
        try:
            gain_db = max(0.0, min(12.0, float(self.settings.get("speech_gain_db", 4.5))))
        except Exception:
            gain_db = 5.0
        if gain_db <= 0.01:
            return audio
        gain = 10.0 ** (gain_db / 20.0)
        source = audio.astype(np.float32, copy=False) / 32768.0
        boosted = source * gain
        limited = np.tanh(boosted)
        out = np.clip(limited * 32767.0, -32768.0, 32767.0).astype(np.int16)
        before_peak = float(np.max(np.abs(source))) if source.size else 0.0
        after_peak = float(np.max(np.abs(out.astype(np.float32) / 32768.0))) if out.size else 0.0
        self.log.info(
            f"Voice gain | boost={gain_db:.1f}dB | source_peak={before_peak:.3f} | output_peak={after_peak:.3f} | limiter=soft",
            gui=False,
        )
        return out

    def _monitor_voice_levels(self, audio, samplerate, stop_event):
        if self.voice_level_cb is None or np is None:
            return
        try:
            block = max(256, int(samplerate * 0.033))
            start = time.perf_counter()
            total = len(audio)
            pos = 0
            while pos < total and not stop_event.is_set():
                target = start + (pos / float(samplerate))
                delay = target - time.perf_counter()
                if delay > 0:
                    time.sleep(min(delay, 0.04))
                    continue
                chunk = audio[pos:min(total, pos+block)].astype(np.float32)
                if chunk.size:
                    # RMS of the exact processed TTS waveform; normalized for typical speech.
                    rms = float(np.sqrt(np.mean(np.square(chunk / 32768.0))))
                    level = max(0.0, min(1.0, (rms - 0.004) * 7.5))
                    try:
                        self.voice_level_cb(level)
                    except Exception:
                        pass
                pos += block
            try:
                self.voice_level_cb(0.0)
            except Exception:
                pass
        except Exception as exc:
            self.log.error(f"Voice level monitor failure | error={exc!r}", gui=False, exc_info=True)

    def _resample_audio(self, audio, source_rate, target_rate):
        """Resample int16 PCM using linear interpolation without extra dependencies."""
        if np is None:
            raise RuntimeError("numpy is not installed")
        source_rate = int(round(float(source_rate)))
        target_rate = int(round(float(target_rate)))
        if source_rate <= 0 or target_rate <= 0 or source_rate == target_rate or len(audio) <= 1:
            return audio
        target_frames = max(1, int(round(len(audio) * (target_rate / float(source_rate)))))
        old_pos = np.arange(len(audio), dtype=np.float64)
        new_pos = np.arange(target_frames, dtype=np.float64) * (source_rate / float(target_rate))
        new_pos = np.minimum(new_pos, max(0, len(audio) - 1))
        source = audio.astype(np.float32, copy=False)
        if source.ndim == 1:
            source = source.reshape((-1, 1))
        out = np.empty((target_frames, source.shape[1]), dtype=np.float32)
        for channel in range(source.shape[1]):
            out[:, channel] = np.interp(new_pos, old_pos, source[:, channel])
        return np.clip(out, -32768, 32767).astype(np.int16)

    def _negotiate_playback_rate(self, idx, source_rate, channels):
        """Find a sample rate accepted by the selected endpoint without changing devices."""
        source_rate = int(round(float(source_rate)))
        candidates = [source_rate]
        try:
            info = sd.query_devices(idx, "output") if idx is not None else sd.query_devices(kind="output")
            default_rate = int(round(float(info.get("default_samplerate", 0) or 0)))
            if default_rate > 0:
                candidates.append(default_rate)
        except Exception as exc:
            self.log.warning(f"Audio device format query failed | device_index={idx!r} | error={exc!r}", gui=False)
        # These cover the common Windows shared-mode endpoint formats. The selected
        # device never changes; this is sample-rate negotiation only.
        candidates.extend((48000, 44100))
        unique = []
        for rate in candidates:
            rate = int(rate)
            if rate > 0 and rate not in unique:
                unique.append(rate)
        failures = []
        for rate in unique:
            try:
                sd.check_output_settings(device=idx, channels=max(1, int(channels)), dtype="int16", samplerate=rate)
                return rate
            except Exception as exc:
                failures.append(f"{rate}:{exc}")
        raise RuntimeError(
            f"Selected audio endpoint does not accept a supported sample rate. Tried {unique}. "
            f"Details: {' | '.join(failures)}"
        )

    def play_array(self, audio, samplerate, description="audio"):
        if sd is None:
            raise RuntimeError("sounddevice is not installed")
        label = str(self.settings.get("audio_output") or "Default audio device")
        idx = self.selected_index()
        channels = int(audio.shape[1]) if getattr(audio, "ndim", 1) > 1 else 1
        source_rate = int(round(float(samplerate)))
        try:
            playback_rate = self._negotiate_playback_rate(idx, source_rate, channels)
            playback_audio = self._resample_audio(audio, source_rate, playback_rate) if playback_rate != source_rate else audio
        except Exception as exc:
            if idx is not None:
                self.log.error(f"Audio output format failure | device={label!r} | fallback=disabled | error={exc!r}")
                raise RuntimeError(
                    f"Selected audio output cannot be opened with a compatible format: {label}. "
                    "Raphael did not use the Windows default device."
                ) from exc
            raise
        self.log.info(
            f"Audio playback start | source={description!r} | device={label!r} | device_index={idx!r} | "
            f"source_samplerate={source_rate} | playback_samplerate={playback_rate} | "
            f"resampled={playback_rate != source_rate} | frames={len(playback_audio)}"
        )
        started = time.perf_counter()
        with self._playback_lock:
            self._playback_active = True
            self._stop_requested = False
        level_stop = threading.Event()
        level_thread = None
        if description in ("raphael_voice", "persona_voice") and self.voice_level_cb is not None:
            level_thread = threading.Thread(
                target=self._monitor_voice_levels,
                args=(playback_audio, playback_rate, level_stop),
                daemon=True,
                name="Raphael-Voice-Level",
            )
            level_thread.start()
        try:
            try:
                sd.play(playback_audio, samplerate=playback_rate, device=idx, blocking=True)
            except Exception as exc:
                if idx is not None:
                    self.log.error(
                        f"Audio output failure | device={label!r} | playback_samplerate={playback_rate} | fallback=disabled | error={exc!r}"
                    )
                    raise RuntimeError(
                        f"Selected audio output failed: {label}. Raphael did not use the Windows default device."
                    ) from exc
                raise
        finally:
            level_stop.set()
            with self._playback_lock:
                stopped = bool(self._stop_requested)
                self._playback_active = False
                self._stop_requested = False
            if self.voice_level_cb is not None and description in ("raphael_voice", "persona_voice"):
                try:
                    self.voice_level_cb(0.0)
                except Exception:
                    pass
        self.log.info(f"Audio playback complete | source={description!r} | seconds={time.perf_counter()-started:.2f} | stopped={stopped}", gui=False)

    def play_alert(self):
        if not self.settings.get("alert_sound_enabled", True):
            return
        audio, sr = self.read_wav(ALERT_PATH)
        vol = max(0.0, min(1.0, float(self.settings.get("alert_sound_volume", 0.28))))
        audio = (audio.astype(np.float32) * vol).astype(np.int16)
        self.play_array(audio, sr, "alert_chime")

    def play_alert_safe(self, timeout=None):
        """Play the short notice chime without letting a broken endpoint stall events.

        The selected device remains strict: this never falls back to another Windows
        output. A chime failure is non-fatal because the spoken acknowledgement is the
        important part of the event path.
        """
        if not self.settings.get("alert_sound_enabled", True):
            return True
        if timeout is None:
            try:
                timeout = float(self.settings.get("alert_playback_timeout_seconds", 3.0))
            except Exception:
                timeout = 3.0
        timeout = max(1.0, min(10.0, float(timeout)))
        done = threading.Event()
        outcome = {"success": False, "error": ""}

        def runner():
            try:
                self.play_alert()
                outcome["success"] = True
            except Exception as exc:
                outcome["error"] = repr(exc)
            finally:
                done.set()

        threading.Thread(target=runner, daemon=True, name="Raphael-Alert-Guard").start()
        if not done.wait(timeout):
            self.stop_playback("alert_timeout")
            done.wait(0.75)
            self.log.warning(f"Alert playback timeout | seconds={timeout:.1f} | speech_will_continue=true", gui=False)
            return False
        if not outcome.get("success"):
            self.log.warning(f"Alert playback skipped after failure | error={outcome.get('error') or 'unknown'} | speech_will_continue=true", gui=False)
            return False
        return True


class OperatorCancelled(RuntimeError):
    """Raised when the streamer deliberately cancels current/pending output."""


class WindowsSpeech:
    """Windows speech renderer with modern OneCore voices plus SAPI fallback."""

    def __init__(self, settings, audio: AudioRouter, log: AppLog, state_cb):
        self.settings = settings
        self.audio = audio
        self.log = log
        self.state_cb = state_cb
        self.jobs = queue.Queue()
        self.last_voice_desc = "Not tested"
        self._activity_lock = threading.Lock()
        self.current_text = ""
        self.current_started_at = 0.0
        self.last_text = ""
        self.last_completed_at = 0.0
        self.current_stage = "idle"
        self.last_stage = "none"
        self.last_error = ""
        self.last_seconds = 0.0
        self.last_success_at = 0.0
        self.last_failure_at = 0.0
        self.cycle_attempts = 0
        self.cycle_successes = 0
        self.cycle_failures = 0
        self.cycle_timeouts = 0
        self.cycle_cancellations = 0
        self.render_failures = 0
        self.playback_failures = 0
        self.watchdog_recoveries = 0
        self._cycle_seq = 0
        self._active_cycle_id = 0
        self._cancel_current = threading.Event()
        self.thread = threading.Thread(target=self._worker, daemon=True, name="Raphael-SAPI")
        self.thread.start()

    def update(self, settings):
        self.settings = settings
        self.audio.update(settings)

    def _cycle_timeout_seconds(self):
        try:
            value = float(self.settings.get("tts_cycle_timeout_seconds", 30.0))
        except Exception:
            value = 30.0
        return max(5.0, min(90.0, value))

    def speak(self, text, done_cb, result_cb=None):
        """Queue speech. result_cb, when supplied, receives a diagnostic result dict."""
        self.jobs.put((text, done_cb, result_cb))
        self.log.info(f"TTS queued | chars={len(text)} | queue={self.jobs.qsize()}", gui=False)

    def stop_current(self):
        with self._activity_lock:
            active = bool(self.current_text)
        if active:
            self._cancel_current.set()
            self.audio.stop_playback("stop_speech")
            self.log.info("TTS current speech cancellation requested", gui=False)
        return active

    def clear_pending(self):
        """Cancel queued speech jobs and release any callers waiting on their callbacks."""
        cleared = 0
        while True:
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                break
            try:
                _text, done_cb, result_cb = job
                result = {
                    "success": False,
                    "cancelled": True,
                    "timeout": False,
                    "error": "cancelled: speech queue cleared",
                    "voice": self.last_voice_desc,
                    "seconds": 0.0,
                    "stage": "queued",
                }
                if result_cb is not None:
                    try:
                        result_cb(result)
                    except Exception:
                        pass
                try:
                    done_cb()
                except Exception:
                    pass
                cleared += 1
            finally:
                self.jobs.task_done()
        if cleared:
            self.log.info(f"TTS pending queue cleared | items={cleared}")
        return cleared

    def activity_snapshot(self):
        with self._activity_lock:
            return {
                "current_text": self.current_text,
                "current_started_at": float(self.current_started_at or 0.0),
                "last_text": self.last_text,
                "last_completed_at": float(self.last_completed_at or 0.0),
                "queue": self.jobs.qsize(),
                "worker_alive": bool(self.thread.is_alive()),
                "current_stage": self.current_stage,
                "last_stage": self.last_stage,
                "last_error": self.last_error,
                "last_seconds": float(self.last_seconds or 0.0),
                "last_success_at": float(self.last_success_at or 0.0),
                "last_failure_at": float(self.last_failure_at or 0.0),
                "cycle_attempts": int(self.cycle_attempts),
                "cycle_successes": int(self.cycle_successes),
                "cycle_failures": int(self.cycle_failures),
                "cycle_timeouts": int(self.cycle_timeouts),
                "cycle_cancellations": int(self.cycle_cancellations),
                "render_failures": int(self.render_failures),
                "playback_failures": int(self.playback_failures),
                "watchdog_recoveries": int(self.watchdog_recoveries),
                "cycle_timeout_seconds": float(self._cycle_timeout_seconds()),
            }

    def _set_stage(self, cycle_id, stage):
        with self._activity_lock:
            if self._active_cycle_id == cycle_id:
                self.current_stage = str(stage or "idle")

    @staticmethod
    def _voice_gender(token):
        try:
            raw = str(token.GetAttribute("Gender") or "").strip().title()
            return raw if raw in DEFAULT_VOICE_GENDERS else ""
        except Exception:
            return ""

    @staticmethod
    def _description_matches_gender(desc, gender):
        text = str(desc or "").casefold()
        if gender == "Male":
            return any(name in text for name in ("david", "mark", "guy", "george", "richard", "james"))
        if gender == "Female":
            return any(name in text for name in ("jenny", "aria", "zira", "hazel", "susan", "heera"))
        return False

    def _choose_voice(self, speaker):
        voices = speaker.GetVoices()
        preferred = voice_preferences(self.settings)
        desired_gender = voice_gender_preference(self.settings)
        all_voices = []
        for i in range(voices.Count):
            token = voices.Item(i)
            desc = str(token.GetDescription())
            gender = self._voice_gender(token)
            all_voices.append((token, desc, gender))

        # Default is intentionally simple: Female or Male. Preserve the user's
        # current Windows voice when it already matches their selected gender.
        if normalize_persona(self.settings) == "default":
            try:
                current = speaker.Voice
                current_desc = str(current.GetDescription())
                current_gender = self._voice_gender(current)
                if current_gender == desired_gender or (
                    not current_gender and self._description_matches_gender(current_desc, desired_gender)
                ):
                    return current, current_desc
            except Exception:
                pass
            for token, desc, gender in all_voices:
                if gender == desired_gender:
                    return token, desc
            for token, desc, _gender in all_voices:
                if self._description_matches_gender(desc, desired_gender):
                    return token, desc
            # A requested gender may genuinely be absent from the Windows voice
            # installation. Fall back safely rather than breaking all alerts.
            try:
                current = speaker.Voice
                return current, str(current.GetDescription())
            except Exception:
                return (all_voices[0][0], all_voices[0][1]) if all_voices else (None, "Unknown")

        # Hyperactive Robot must use a male voice when one is installed. Prefer
        # the known natural Windows male voices before taking any other male token.
        if desired_gender == "Male":
            male_voices = [
                row for row in all_voices
                if row[2] == "Male" or self._description_matches_gender(row[1], "Male")
            ]
            for name in preferred:
                for token, desc, _gender in male_voices:
                    if name in desc.lower():
                        return token, desc
            if male_voices:
                return male_voices[0][0], male_voices[0][1]

        # Raphael retains its established name-based voice behavior.
        for name in preferred:
            for token, desc, _gender in all_voices:
                if name in desc.lower():
                    return token, desc
        return (all_voices[0][0], all_voices[0][1]) if all_voices else (None, "Unknown")

    @staticmethod
    def _sapi_rate_from_pace(pace):
        pace = max(120, min(220, int(pace)))
        # Tuned around the user's preferred midpoint: 175 => SAPI Rate +1.
        return max(-10, min(10, int(round((pace - 160) / 15.0))))

    def _uses_modern_windows_tts(self):
        return normalize_persona(self.settings) in ("default", "hyperactive_robot")

    def probe_voice(self):
        if self._uses_modern_windows_tts() and modern_tts_available():
            try:
                voice = choose_modern_voice(
                    voice_gender_preference(self.settings),
                    preferred_names=voice_preferences(self.settings),
                    preferred_language="en-GB",
                )
                if voice is None:
                    wanted = voice_gender_preference(self.settings) or "requested"
                    return False, f"No modern Windows {wanted} voice detected"
                desc = str(getattr(voice, "display_name", "") or getattr(voice, "description", "") or "Unknown")
                self.last_voice_desc = desc
                return True, desc
            except Exception as exc:
                self.log.warning(f"Modern Windows voice probe failed | error={exc!r}", gui=False)

        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            try:
                speaker = win32com.client.Dispatch("SAPI.SpVoice")
                _, desc = self._choose_voice(speaker)
                self.last_voice_desc = desc
                return True, desc
            finally:
                pythoncom.CoUninitialize()
        except Exception as exc:
            return False, repr(exc)

    def installed_voice_inventory(self):
        """Return the voice inventory Raphael can actually use for persona gender selection."""
        if modern_tts_available():
            try:
                return modern_voice_inventory()
            except Exception as exc:
                self.log.warning(f"Modern Windows voice inventory failed | error={exc!r}", gui=False)

        inventory = {"Female": [], "Male": [], "Unknown": []}
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            try:
                speaker = win32com.client.Dispatch("SAPI.SpVoice")
                voices = speaker.GetVoices()
                for i in range(voices.Count):
                    token = voices.Item(i)
                    desc = str(token.GetDescription())
                    gender = self._voice_gender(token)
                    if not gender:
                        if self._description_matches_gender(desc, "Male"):
                            gender = "Male"
                        elif self._description_matches_gender(desc, "Female"):
                            gender = "Female"
                        else:
                            gender = "Unknown"
                    inventory[gender].append(desc)
            finally:
                pythoncom.CoUninitialize()
        except Exception as exc:
            self.log.warning(f"Voice inventory failed | error={exc!r}", gui=False)
        return inventory

    def _render_wav(self, text, target):
        if self._uses_modern_windows_tts() and modern_tts_available():
            base_pace = int(self.settings.get("speech_rate", 172))
            pace = max(120, min(220, base_pace + pace_offset(self.settings)))
            volume = max(0.0, min(1.0, float(self.settings.get("speech_volume", 1.0))))
            try:
                info = modern_synthesize_to_wav(
                    text,
                    target,
                    desired_gender=voice_gender_preference(self.settings),
                    preferred_names=voice_preferences(self.settings),
                    pace=pace,
                    volume=volume,
                    preferred_language="en-GB",
                )
                self.last_voice_desc = info.get("name") or "Windows voice"
                self.log.info(
                    f"TTS render complete | engine='Windows.Media.SpeechSynthesis' | "
                    f"persona={persona_label(self.settings)!r} | voice={self.last_voice_desc!r} | "
                    f"gender={info.get('gender')!r} | language={info.get('language')!r} | "
                    f"base_pace={base_pace} | effective_pace={pace} | bytes={target.stat().st_size}",
                    gui=False,
                )
                return
            except Exception as exc:
                self.log.warning(
                    f"Modern Windows TTS failed; falling back to SAPI | persona={persona_label(self.settings)!r} | "
                    f"error={exc!r}",
                    gui=False,
                )

        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        try:
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            token, desc = self._choose_voice(speaker)
            if token is not None:
                speaker.Voice = token
            self.last_voice_desc = desc
            base_pace = int(self.settings.get("speech_rate", 172))
            pace = max(120, min(220, base_pace + pace_offset(self.settings)))
            sapi_rate = self._sapi_rate_from_pace(pace)
            volume = max(0, min(100, int(float(self.settings.get("speech_volume", 1.0)) * 100)))
            speaker.Rate = sapi_rate
            speaker.Volume = volume
            self.log.info(
                f"TTS render start | persona={persona_label(self.settings)!r} | voice={desc!r} | "
                f"base_pace={base_pace} | effective_pace={pace} | sapi_rate={sapi_rate} | "
                f"volume={volume} | chars={len(text)}"
            )
            target.unlink(missing_ok=True)
            stream = win32com.client.Dispatch("SAPI.SpFileStream")
            try:
                stream.Open(str(target), 3, False)  # SSFMCreateForWrite
                speaker.AudioOutputStream = stream
                speaker.Speak(text, 0)
            finally:
                try:
                    stream.Close()
                except Exception:
                    pass
            if not target.exists() or target.stat().st_size < 128:
                raise RuntimeError("SAPI produced no usable WAV data")
            self.log.info(f"TTS render complete | bytes={target.stat().st_size}", gui=False)
        finally:
            pythoncom.CoUninitialize()

    @staticmethod
    def _cancelled(cancel_event, operator_event):
        return bool(cancel_event.is_set() or operator_event.is_set())

    def _run_cycle(self, cycle_id, text, cancel_event):
        """Execute one speech cycle in an isolated helper so the queue worker stays bounded."""
        temp = None
        started = time.perf_counter()
        stage = "starting"
        try:
            fd, name = tempfile.mkstemp(prefix="raphael_", suffix=".wav")
            os.close(fd)
            temp = Path(name)

            stage = "render"
            self._set_stage(cycle_id, stage)
            self._render_wav(text, temp)
            if self._cancelled(cancel_event, self._cancel_current):
                raise OperatorCancelled("speech cancelled during render")

            stage = "processing"
            self._set_stage(cycle_id, stage)
            audio, sr = self.audio.read_wav(temp)
            characterizer = getattr(self.audio, "apply_voice_character", None)
            if callable(characterizer):
                audio = characterizer(audio, sr)
            audio = self.audio.apply_echo(audio, sr)
            audio = self.audio.apply_voice_gain(audio)
            effects = voice_effects(self.settings)
            self.log.info(
                f"Voice processing | persona={persona_label(self.settings)!r} | effects={effects!r} | "
                f"gain_db={float(self.settings.get('speech_gain_db', 4.5)):.1f}",
                gui=False,
            )
            if self._cancelled(cancel_event, self._cancel_current):
                raise OperatorCancelled("speech cancelled before playback")

            stage = "playback"
            self._set_stage(cycle_id, stage)
            self.state_cb("speaking")
            self.audio.play_array(audio, sr, "persona_voice")
            if self._cancelled(cancel_event, self._cancel_current):
                raise OperatorCancelled("speech cancelled during playback")

            self.log.info("TTS cycle complete", gui=False)
            return {
                "success": True,
                "cancelled": False,
                "timeout": False,
                "error": "",
                "stage": "playback",
                "voice": self.last_voice_desc,
                "seconds": time.perf_counter() - started,
            }
        except OperatorCancelled as exc:
            return {
                "success": False,
                "cancelled": True,
                "timeout": False,
                "error": str(exc),
                "stage": stage,
                "voice": self.last_voice_desc,
                "seconds": time.perf_counter() - started,
            }
        except Exception as exc:
            self.log.error(f"TTS failure | stage={stage} | error={exc!r}", exc_info=True)
            return {
                "success": False,
                "cancelled": False,
                "timeout": False,
                "error": repr(exc),
                "stage": stage,
                "voice": self.last_voice_desc,
                "seconds": time.perf_counter() - started,
            }
        finally:
            if temp:
                try:
                    temp.unlink(missing_ok=True)
                except Exception:
                    pass

    def _record_cycle_result(self, result):
        success = bool(result.get("success"))
        cancelled = bool(result.get("cancelled"))
        timed_out = bool(result.get("timeout"))
        stage = safe_text(result.get("stage") or "unknown", 40)
        error = safe_text(result.get("error") or "", 300)
        seconds = float(result.get("seconds") or 0.0)
        now = time.time()
        with self._activity_lock:
            self.last_stage = stage
            self.last_seconds = seconds
            if success:
                self.cycle_successes += 1
                self.last_success_at = now
                self.last_error = ""
            elif cancelled:
                self.cycle_cancellations += 1
                self.last_error = error
            else:
                self.cycle_failures += 1
                self.last_failure_at = now
                self.last_error = error
                if timed_out:
                    self.cycle_timeouts += 1
                    self.watchdog_recoveries += 1
                elif stage == "render":
                    self.render_failures += 1
                elif stage == "playback":
                    self.playback_failures += 1

    def _worker(self):
        while True:
            job = self.jobs.get()
            text, done_cb, result_cb = job

            started = time.perf_counter()
            self._cancel_current.clear()
            with self._activity_lock:
                self._cycle_seq += 1
                cycle_id = self._cycle_seq
                self._active_cycle_id = cycle_id
                self.current_text = safe_text(text, 500)
                self.current_started_at = time.time()
                self.current_stage = "starting"
                self.cycle_attempts += 1

            cycle_done = threading.Event()
            cycle_cancel = threading.Event()
            holder = {}

            def runner():
                holder.update(self._run_cycle(cycle_id, text, cycle_cancel))
                cycle_done.set()

            helper = threading.Thread(target=runner, daemon=True, name=f"Raphael-SAPI-Cycle-{cycle_id}")
            helper.start()
            timeout = self._cycle_timeout_seconds()
            timed_out = False
            cancelled_early = False

            while not cycle_done.wait(0.05):
                elapsed = time.perf_counter() - started
                if self._cancel_current.is_set():
                    cycle_cancel.set()
                    self.audio.stop_playback("tts_operator_cancel")
                    if not cycle_done.wait(1.0):
                        cancelled_early = True
                    break
                if elapsed >= timeout:
                    timed_out = True
                    cycle_cancel.set()
                    self.audio.stop_playback("tts_cycle_timeout")
                    # Give sounddevice/SAPI a brief chance to unwind, but do not let
                    # the queue worker inherit the original hang.
                    cycle_done.wait(0.75)
                    break

            if timed_out:
                stage = self.activity_snapshot().get("current_stage") or "unknown"
                result = {
                    "success": False,
                    "cancelled": False,
                    "timeout": True,
                    "error": f"TTS cycle exceeded {timeout:.1f}s live timeout",
                    "stage": stage,
                    "voice": self.last_voice_desc,
                    "seconds": time.perf_counter() - started,
                }
                self.log.error(
                    f"TTS watchdog timeout | stage={stage!r} | seconds={result['seconds']:.2f} | "
                    f"budget={timeout:.1f} | queue_worker_recovered=true"
                )
            elif cancelled_early:
                result = {
                    "success": False,
                    "cancelled": True,
                    "timeout": False,
                    "error": "speech cancelled by operator; helper still unwinding",
                    "stage": self.activity_snapshot().get("current_stage") or "unknown",
                    "voice": self.last_voice_desc,
                    "seconds": time.perf_counter() - started,
                }
                self.log.info(f"TTS cancelled | reason={result['error']!r}", gui=False)
            else:
                result = dict(holder)
                if result.get("cancelled"):
                    self.log.info(f"TTS cancelled | reason={result.get('error')!r}", gui=False)

            self._record_cycle_result(result)
            self.state_cb("idle")
            with self._activity_lock:
                if result.get("success"):
                    self.last_text = safe_text(text, 500)
                    self.last_completed_at = time.time()
                self.current_text = ""
                self.current_started_at = 0.0
                self.current_stage = "idle"
                self._active_cycle_id = 0

            if result_cb is not None:
                try:
                    result_cb(result)
                except Exception as exc:
                    self.log.error(f"TTS result callback failure | error={exc!r}", gui=False, exc_info=True)
            try:
                done_cb()
            except Exception:
                pass
            self.jobs.task_done()

class EventPipeline:
    def __init__(self, settings, speech, audio, log, state_cb):
        self.settings = settings
        self.speech = speech
        self.audio = audio
        self.log = log
        self.state_cb = state_cb
        self.jobs = queue.PriorityQueue(maxsize=int(settings.get("queue_limit", 8)))
        self.last_done = 0.0
        self._job_sequence = 0
        self._job_sequence_lock = threading.Lock()
        self.event_stats_lock = threading.Lock()
        self.event_stats = {
            "received": 0,
            "accepted": 0,
            "suppressed": 0,
            "dropped": 0,
            "spoken": 0,
            "failed": 0,
            "cancelled": 0,
            "expired": 0,
        }
        self._activity_lock = threading.Lock()
        self.current_event = ""
        self.current_event_started_at = 0.0
        self.last_received_event = ""
        self.last_received_at = 0.0
        self.last_completed_event = ""
        self.last_completed_at = 0.0
        self.last_spoken_text = ""
        self.last_spoken_at = 0.0
        self._username_normalization_logged = set()

        # Gift burst aggregation. TikTok streak gifts update repeatCount repeatedly and
        # finish with repeatEnd; we keep only the final streak count and wait for a
        # short quiet period before the active persona speaks once for the whole burst.
        self.gift_cv = threading.Condition()
        self.gift_people = {}
        self.gift_started_at = None
        self.gift_last_at = None
        self.gift_pending = False
        self.gift_summaries_pending = 0
        # If a very long TikTok streak exceeds the safety batch window, remember the
        # last raw repeatCount so the next batch speaks only newly-added gifts.
        self.gift_streak_carry = {}

        # Follow aggregation is preset-aware. Quiet streams are almost immediate;
        # busy streams collect a short burst so the active persona does not speak over itself.
        self.follow_cv = threading.Condition()
        self.follow_people = {}
        self.follow_started_at = None
        self.follow_last_at = None
        self.follow_summaries_pending = 0
        self.follow_recent = {}
        self.session_follows = 0

        self.worker_thread = threading.Thread(target=self._worker, daemon=True, name="Raphael-Events")
        self.gift_thread = threading.Thread(target=self._gift_coordinator, daemon=True, name="Raphael-Gift-Batcher")
        self.follow_thread = threading.Thread(target=self._follow_coordinator, daemon=True, name="Raphael-Follow-Batcher")
        self.worker_thread.start()
        self.gift_thread.start()
        self.follow_thread.start()

    def update(self, settings):
        self.settings = settings
        new_limit = max(1, min(100, int(settings.get("queue_limit", 8))))
        if self.jobs.maxsize != new_limit:
            old_limit = self.jobs.maxsize
            with self.jobs.mutex:
                self.jobs.maxsize = new_limit
                self.jobs.not_full.notify_all()
            self.log.info(f"Event queue capacity updated | from={old_limit} | to={new_limit} | queued={self.jobs.qsize()}", gui=False)
        self.speech.update(settings)
        self.audio.update(settings)
        with self.gift_cv:
            self.gift_cv.notify_all()
        with self.follow_cv:
            self.follow_cv.notify_all()

    def clear_pending(self):
        """Clear queued/batched events while leaving the currently executing event alone."""
        queued = 0
        while True:
            try:
                _priority, _sequence, event_name, data = self.jobs.get_nowait()
            except queue.Empty:
                break
            try:
                diagnostic_event = bool(isinstance(data, dict) and data.get("_raphael_diag_event"))
                synthetic = bool(diagnostic_event or (isinstance(data, dict) and data.get("_raphael_test")))
                if diagnostic_event:
                    result = data.get("_raphael_diag_result")
                    done = data.get("_raphael_diag_done")
                    if isinstance(result, dict):
                        result.update({"success": False, "cancelled": True, "error": "cancelled: event queue cleared", "completed_at": time.time()})
                    if done is not None:
                        try: done.set()
                        except Exception: pass
                elif not synthetic:
                    self._bump_event_stat("cancelled")
                queued += 1
            finally:
                self.jobs.task_done()
        with self.gift_cv:
            gift_items = len(self.gift_people) + int(self.gift_summaries_pending or 0)
            self.gift_people.clear(); self.gift_started_at = None; self.gift_last_at = None
            self.gift_pending = False; self.gift_summaries_pending = 0
            self.gift_cv.notify_all()
        with self.follow_cv:
            follow_items = len(self.follow_people) + int(self.follow_summaries_pending or 0)
            self.follow_people.clear(); self.follow_started_at = None; self.follow_last_at = None
            self.follow_summaries_pending = 0
            self.follow_cv.notify_all()
        total = queued + gift_items + follow_items
        self.log.info(f"Pending event work cleared | queue={queued} | gift_batch={gift_items} | follow_batch={follow_items} | total={total}")
        return total

    def _bump_event_stat(self, key, amount=1):
        if key not in self.event_stats:
            return
        with self.event_stats_lock:
            self.event_stats[key] = int(self.event_stats.get(key, 0)) + int(amount)

    def event_stats_snapshot(self):
        with self.event_stats_lock:
            data = dict(self.event_stats)
        return data

    def activity_snapshot(self):
        with self._activity_lock:
            data = {
                "current_event": self.current_event,
                "current_event_started_at": float(self.current_event_started_at or 0.0),
                "last_received_event": self.last_received_event,
                "last_received_at": float(self.last_received_at or 0.0),
                "last_completed_event": self.last_completed_event,
                "last_completed_at": float(self.last_completed_at or 0.0),
                "last_spoken_text": self.last_spoken_text,
                "last_spoken_at": float(self.last_spoken_at or 0.0),
            }
        data.update({
            "queue": self.jobs.qsize(),
            "queue_limit_runtime": int(self.jobs.maxsize),
            "worker_alive": bool(self.worker_thread.is_alive()),
            "gift_worker_alive": bool(self.gift_thread.is_alive()),
            "follow_worker_alive": bool(self.follow_thread.is_alive()),
        })
        return data

    def _event_summary(self, event_name, data):
        if isinstance(data, dict) and data.get("_raphael_source") == "twitch":
            alert = data.get("_raphael_twitch_alert")
            if isinstance(alert, TwitchAlert) and event_name == "twitch_" + alert.category:
                return f"Twitch {alert.category.replace('_', ' ')} • {safe_text(alert.user, 80)}"
        if event_name == "gift_batch":
            people = len((data or {}).get("people", {})) if isinstance(data, dict) else 0
            return f"Gift batch • {people} viewer{'s' if people != 1 else ''}"
        if event_name == "follow_batch":
            people = len((data or {}).get("people", {})) if isinstance(data, dict) else 0
            return f"Follow batch • {people} viewer{'s' if people != 1 else ''}"
        if event_name == "diagnostic_queue":
            return "Diagnostic queue"
        user, gift, count = parse_event(event_name, data)
        if event_name == "gift":
            return f"Gift • {user} • {count} x {gift}"
        if event_name == "moderator_join":
            return f"Moderator joined • {user}"
        if event_name == "follow":
            return f"Follow • {user}"
        return safe_text(str(event_name).replace("_", " ").title(), 100)


    def _note_received(self, event_name, data):
        summary = self._event_summary(event_name, data)
        with self._activity_lock:
            self.last_received_event = safe_text(summary, 240)
            self.last_received_at = time.time()

    def _next_job_sequence(self):
        with self._job_sequence_lock:
            self._job_sequence += 1
            return self._job_sequence

    def _queue_event_job(self, event_name, data, *, block=False):
        item = (event_priority(event_name), self._next_job_sequence(), event_name, stamp_job(event_name, data))
        if block:
            self.jobs.put(item)
        else:
            self.jobs.put_nowait(item)
        return item[0]

    def _has_pending_gifts(self):
        with self.gift_cv:
            return bool(self.gift_pending or self.gift_people or self.gift_summaries_pending > 0)

    def _buffer_gift(self, data):
        user, gift, count = parse_event("gift", data)
        meta = gift_event_meta(data)
        now = time.monotonic()
        with self.gift_cv:
            first = not self.gift_people
            if first:
                self.gift_started_at = now
                self.gift_pending = True
            self.gift_last_at = now

            person = self.gift_people.setdefault(meta["user_key"], {
                "user": user,
                "gifts": {},
                "is_test": bool(isinstance(data, dict) and data.get("_raphael_test")),
                "source": "tikfinity" if (isinstance(data, dict) and data.get("_raphael_source") == "tikfinity") else "",
                "bridge_received_at": float(data.get("_raphael_bridge_received_at") or 0.0) if isinstance(data, dict) else 0.0,
            })
            person["user"] = user
            if isinstance(data, dict) and data.get("_raphael_source") == "tikfinity":
                person["source"] = "tikfinity"
                try:
                    bridge_at = float(data.get("_raphael_bridge_received_at") or 0.0)
                    previous_at = float(person.get("bridge_received_at") or 0.0)
                    if bridge_at > 0.0 and (previous_at <= 0.0 or bridge_at < previous_at):
                        person["bridge_received_at"] = bridge_at
                except Exception:
                    pass
            rec = person["gifts"].setdefault(gift, {
                "count": 0,
                "completed_count": 0,
                "active_count": 0,
                "last_raw_count": 0,
                "streak_baseline": 0,
                "streak_open": False,
                "streakable": False,
                "repeat_end": False,
            })

            # TikTok streaks emit cumulative repeatCount updates. Track completed and
            # active streaks separately so two streaks of the same gift in one burst
            # are added (3 + 2 = 5) instead of collapsed with max().
            streak_like = bool(meta["streakable"] or count > 1 or rec.get("streak_open"))
            carry_key = (meta["user_key"], gift.casefold())
            if streak_like:
                rec["streakable"] = True
                if not rec.get("streak_open"):
                    carry = self.gift_streak_carry.get(carry_key)
                    baseline = 0
                    if carry and now - float(carry.get("ts", 0.0)) <= 45.0:
                        previous_raw = max(0, int(carry.get("last_raw", 0)))
                        if count > previous_raw:
                            baseline = previous_raw
                        else:
                            # repeatCount restarted, so this is a new streak.
                            self.gift_streak_carry.pop(carry_key, None)
                    rec["streak_baseline"] = baseline
                    rec["active_count"] = max(1, count - baseline)
                    rec["streak_open"] = True
                else:
                    baseline = max(0, int(rec.get("streak_baseline", 0)))
                    # A lower raw counter after a completed/reset signal starts a new streak.
                    if rec.get("last_raw_count") and count < int(rec.get("last_raw_count", 0)):
                        rec["completed_count"] += max(0, int(rec.get("active_count", 0)))
                        rec["streak_baseline"] = 0
                        rec["active_count"] = count
                    else:
                        rec["active_count"] = max(int(rec.get("active_count", 0)), max(1, count - baseline))
                rec["last_raw_count"] = count
                if meta["repeat_end"]:
                    rec["completed_count"] += max(0, int(rec.get("active_count", 0)))
                    rec["active_count"] = 0
                    rec["streak_open"] = False
                    rec["streak_baseline"] = 0
                    self.gift_streak_carry.pop(carry_key, None)
                rec["count"] = int(rec.get("completed_count", 0)) + int(rec.get("active_count", 0))
                rec["repeat_end"] = not bool(rec.get("streak_open"))
            else:
                # Non-streak gifts are separate sends; count each event.
                rec["count"] = int(rec["count"]) + count
                rec["last_raw_count"] = count
                rec["repeat_end"] = bool(meta["repeat_end"])

            total_people = len(self.gift_people)
            total_types = sum(len(p["gifts"]) for p in self.gift_people.values())
            self.gift_cv.notify_all()

        self.state_cb("processing")
        self.log.info(
            f"Gift burst update | user={user!r} | gift={gift!r} | count={count} | "
            f"streakable={streak_like} | repeat_end={meta['repeat_end']} | "
            f"people={total_people} | gift_types={total_types}"
        )
        if first:
            self.log.info(
                f"Gift burst started | quiet_seconds={float(self.settings.get('gift_batch_quiet_seconds', 1.8)):.2f} | "
                f"max_seconds={float(self.settings.get('gift_batch_max_seconds', 8.0)):.2f}"
            )

    def _gift_coordinator(self):
        while True:
            with self.gift_cv:
                while not self.gift_people:
                    self.gift_cv.wait()
                while self.gift_people:
                    quiet = max(0.5, min(8.0, float(self.settings.get("gift_batch_quiet_seconds", 1.8))))
                    max_wait = max(quiet, min(30.0, float(self.settings.get("gift_batch_max_seconds", 8.0))))
                    now = time.monotonic()
                    since_last = now - (self.gift_last_at or now)
                    since_start = now - (self.gift_started_at or now)
                    open_streaks = sum(
                        1 for person in self.gift_people.values() for rec in person.get("gifts", {}).values()
                        if rec.get("streakable") and rec.get("streak_open")
                    )
                    max_reached = since_start >= max_wait
                    quiet_reached = since_last >= quiet
                    # If TikTok explicitly says a streak is still open, keep the persona in
                    # processing until repeatEnd arrives (or the safety max is reached).
                    if max_reached or (quiet_reached and open_streaks == 0):
                        if max_reached and open_streaks:
                            # Safety-split very long streaks without counting the same
                            # cumulative repeatCount again in the next batch.
                            for user_key, person in self.gift_people.items():
                                for gift_name, rec in person.get("gifts", {}).items():
                                    if rec.get("streakable") and rec.get("streak_open"):
                                        self.gift_streak_carry[(user_key, gift_name.casefold())] = {
                                            "last_raw": int(rec.get("last_raw_count", 0)),
                                            "ts": now,
                                        }
                        snapshot = {"people": self.gift_people, "started_at": self.gift_started_at, "ended_at": now}
                        self.gift_people = {}
                        self.gift_started_at = None
                        self.gift_last_at = None
                        self.gift_summaries_pending += 1
                        # Keep pending true until all queued gift summaries finish speaking.
                        break
                    if open_streaks:
                        remaining = min(0.35, max_wait - since_start)
                    else:
                        remaining = min(quiet - since_last, max_wait - since_start)
                    self.gift_cv.wait(timeout=max(0.05, remaining))
                else:
                    continue

            people = snapshot.get("people", {})
            gifts = sum(len(p.get("gifts", {})) for p in people.values())
            elapsed = float(snapshot.get("ended_at", 0) - snapshot.get("started_at", 0))
            self.log.info(f"Gift burst closed | people={len(people)} | gift_types={gifts} | wait_seconds={elapsed:.2f} | summaries_pending={self.gift_summaries_pending}")
            try:
                priority = self._queue_event_job("gift_batch", snapshot, block=True)
                self.log.info(f"Gift summary queued | priority={priority} | queue={self.jobs.qsize()}")
            except Exception as exc:
                self.log.error(f"Gift summary queue failure | error={exc!r}", exc_info=True)
                with self.gift_cv:
                    self.gift_summaries_pending = max(0, self.gift_summaries_pending - 1)
                    self.gift_pending = bool(self.gift_people or self.gift_summaries_pending)

    def _buffer_follow(self, data):
        user, _, _ = parse_event("follow", data)
        key = event_user_key(data, user)
        now = time.monotonic()
        cooldown = max(0.0, float(self.settings.get("follow_duplicate_cooldown_minutes", 10.0))) * 60.0
        with self.follow_cv:
            previous = float(self.follow_recent.get(key, 0.0))
            if previous > 0.0 and now - previous < cooldown:
                self.log.info(
                    f"Follow suppressed | user={user!r} | reason=duplicate_cooldown | remaining_seconds={max(0.0, cooldown-(now-previous)):.1f}"
                )
                return False
            self.follow_recent[key] = now
            first = not self.follow_people
            if first:
                self.follow_started_at = now
            self.follow_last_at = now
            self.follow_people[key] = {
                "user": user,
                "data": data if isinstance(data, dict) else {},
                "is_test": bool(isinstance(data, dict) and data.get("_raphael_test")),
            }
            count = len(self.follow_people)
            self.follow_cv.notify_all()
        self.state_cb("processing")
        self.log.info(f"Follow burst update | user={user!r} | people={count}")
        return True

    def _follow_coordinator(self):
        while True:
            with self.follow_cv:
                while not self.follow_people:
                    self.follow_cv.wait()
                while self.follow_people:
                    quiet = max(0.15, min(10.0, float(self.settings.get("follow_batch_quiet_seconds", 2.0))))
                    max_wait = max(quiet, min(15.0, float(self.settings.get("follow_batch_max_seconds", 3.0))))
                    now = time.monotonic()
                    since_last = now - (self.follow_last_at or now)
                    since_start = now - (self.follow_started_at or now)
                    if since_last >= quiet or since_start >= max_wait:
                        snapshot = {"people": self.follow_people, "started_at": self.follow_started_at, "ended_at": now}
                        self.follow_people = {}
                        self.follow_started_at = None
                        self.follow_last_at = None
                        self.follow_summaries_pending += 1
                        break
                    self.follow_cv.wait(timeout=max(0.05, min(quiet - since_last, max_wait - since_start)))
                else:
                    continue
            try:
                priority = self._queue_event_job("follow_batch", snapshot, block=True)
                self.log.info(f"Follow summary queued | people={len(snapshot.get('people', {}))} | priority={priority} | queue={self.jobs.qsize()}")
            except Exception as exc:
                self.log.error(f"Follow summary queue failure | error={exc!r}", exc_info=True)
                with self.follow_cv:
                    self.follow_summaries_pending = max(0, self.follow_summaries_pending - 1)

    def _log_username_speech_normalization(self, event_name, data):
        user = event_display_name(data)
        display, spoken = username_speech_pair(user, self.settings)
        unsafe = username_is_unsafe(display, self.settings)
        if display == spoken and not unsafe:
            return
        if unsafe:
            token = ("unsafe", hashlib.sha256(display.encode("utf-8", errors="ignore")).hexdigest()[:12])
        else:
            token = (display, spoken)
        if token in self._username_normalization_logged:
            return
        if len(self._username_normalization_logged) > 250:
            self._username_normalization_logged.clear()
        self._username_normalization_logged.add(token)
        if unsafe:
            self.log.warning(
                f"Username speech safety filter | event={event_name!r} | replacement={spoken!r} | identity_preserved=true",
                gui=False,
            )
        else:
            self.log.info(
                f"Username speech normalization | event={event_name!r} | display={display!r} | spoken={spoken!r}",
                gui=False,
            )


    def enqueue(self, event_name, data):
        diagnostic_event = bool(isinstance(data, dict) and data.get("_raphael_diag_event"))
        test_event = bool(isinstance(data, dict) and data.get("_raphael_test"))
        synthetic_event = bool(diagnostic_event or test_event)
        if not synthetic_event:
            self._bump_event_stat("received")
            if event_name in ("follow", "gift", "moderator_join"):
                self._note_received(event_name, data)
                self._log_username_speech_normalization(event_name, data)
        if event_name not in ("follow", "gift", "moderator_join"):
            if not synthetic_event:
                self._bump_event_stat("suppressed")
            self.log.info(f"Event denied | event={event_name!r} | reason=not_in_allowed_action_set", gui=False)
            return
        action = event_name
        if not diagnostic_event and not action_allowed(self.settings, action):
            if not test_event:
                self._bump_event_stat("suppressed")
            self.log.info(f"Event denied | event={event_name!r} | reason=permission_disabled", gui=False)
            return
        if diagnostic_event:
            self.log.info(f"Diagnostic event accepted | event={event_name!r} | permission_override=true | batching_override=true", gui=False)
        if not diagnostic_event and event_name == "follow" and self.settings.get("follow_batch_enabled", True):
            accepted = self._buffer_follow(data)
            if not synthetic_event:
                if accepted:
                    self._bump_event_stat("accepted")
                else:
                    self._bump_event_stat("suppressed")
            return
        if event_name == "follow":
            user, _, _ = parse_event("follow", data)
            key = event_user_key(data, user)
            now = time.monotonic()
            cooldown = max(0.0, float(self.settings.get("follow_duplicate_cooldown_minutes", 10.0))) * 60.0
            with self.follow_cv:
                previous = float(self.follow_recent.get(key, 0.0))
                if previous > 0.0 and now - previous < cooldown:
                    if not synthetic_event:
                        self._bump_event_stat("suppressed")
                    self.log.info(f"Follow suppressed | user={user!r} | reason=duplicate_cooldown")
                    return
                self.follow_recent[key] = now
        if not diagnostic_event and event_name == "gift" and self.settings.get("gift_batch_enabled", True):
            self._buffer_gift(data)
            if not synthetic_event:
                self._bump_event_stat("accepted")
            return

        user, gift, count = parse_event(event_name, data)
        try:
            priority = self._queue_event_job(event_name, data, block=False)
            if not synthetic_event:
                self._bump_event_stat("accepted")
            if event_name == "gift":
                detail = f"gift={gift!r} count={count}"
            elif event_name == "moderator_join":
                detail = "moderator_join"
            else:
                detail = "follow"
            self.log.info(f"Event queued | event={event_name} | user={user!r} | {detail} | priority={priority} | queue={self.jobs.qsize()}")
        except queue.Full:
            if not synthetic_event:
                self._bump_event_stat("dropped")
            self.log.warning(f"Event dropped | reason=queue_full | event={event_name} | user={user!r}")
            if diagnostic_event and isinstance(data, dict):
                result = data.get("_raphael_diag_result")
                done = data.get("_raphael_diag_done")
                if isinstance(result, dict):
                    result["success"] = False
                    result["error"] = "event queue full"
                    result["completed_at"] = time.time()
                if done is not None:
                    try: done.set()
                    except Exception: pass

    def enqueue_twitch(self, alert: TwitchAlert, *, test: bool = False) -> bool:
        """Route a validated Twitch alert into the ONE existing Raphael queue.

        Keep EventPipeline.enqueue's TikTok allow-list unchanged. The worker
        rechecks permission after waiting so disabled alerts cannot speak.
        """
        if not isinstance(alert, TwitchAlert):
            return False
        try:
            priority = twitch_queue_priority(alert.category)
        except ValueError:
            return False
        is_test = test is True
        if not is_test:
            self._bump_event_stat("received")
        if not twitch_event_enabled(self.settings, alert):
            if not is_test:
                self._bump_event_stat("suppressed")
            return False
        name = "twitch_" + alert.category
        payload = {"_raphael_source": "twitch", "_raphael_twitch_alert": alert,
                   "_raphael_test": is_test}
        try:
            queued_priority = self._queue_event_job(name, payload, block=False)
        except queue.Full:
            if not is_test:
                self._bump_event_stat("dropped")
            self.log.warning(f"Twitch event dropped | reason=queue_full | event={name}", gui=False)
            return False
        if not is_test:
            self._bump_event_stat("accepted")
            self._note_received(name, payload)
        self.log.info(f"Twitch event queued | event={name} | priority={queued_priority} | queue={self.jobs.qsize()}", gui=False)
        return True

    def _speak(self, spoken, event_label, play_alert=True, track_activity=True):
        spoken = spoken[:int(self.settings.get("max_chars", 190))]
        self.log.info(f"Raphael | event={event_label} | text={spoken!r}")
        if play_alert and self.settings.get("alert_sound_enabled", True):
            self.audio.play_alert_safe()
        done = threading.Event()
        outcome = {}
        self.speech.speak(spoken, done.set, lambda result: outcome.update(result or {}))
        try:
            cycle_budget = float(self.settings.get("tts_cycle_timeout_seconds", 30.0))
        except Exception:
            cycle_budget = 30.0
        outer_timeout = max(8.0, min(100.0, cycle_budget + 8.0))
        done.wait(timeout=outer_timeout)
        if not done.is_set():
            self.speech.stop_current()
            self.log.error(f"TTS callback watchdog timeout | seconds={outer_timeout:.1f} | queue_worker_alive={self.speech.thread.is_alive()}")
            raise RuntimeError(f"TTS callback watchdog exceeded {outer_timeout:.1f} seconds")
        if outcome.get("cancelled"):
            raise OperatorCancelled(outcome.get("error") or "speech cancelled by operator")
        if not outcome.get("success"):
            stage = outcome.get("stage") or "unknown"
            timed = " timeout" if outcome.get("timeout") else ""
            raise RuntimeError(f"TTS/audio cycle failed at {stage}{timed}: {outcome.get('error') or 'unknown failure'}")
        if track_activity:
            with self._activity_lock:
                self.last_spoken_text = safe_text(spoken, 500)
                self.last_spoken_at = time.time()
        self.last_done = time.time()

    def _worker(self):
        while True:
            priority, sequence, event_name, data = self.jobs.get()
            diagnostic_event = bool(isinstance(data, dict) and data.get("_raphael_diag_event"))
            test_event = bool(isinstance(data, dict) and data.get("_raphael_test"))
            if event_name in ("follow_batch", "gift_batch") and isinstance(data, dict):
                people = list((data.get("people") or {}).values())
                if people:
                    def _person_is_test(person):
                        if not isinstance(person, dict):
                            return False
                        payload = person.get("data") if isinstance(person.get("data"), dict) else {}
                        return bool(person.get("is_test") or payload.get("_raphael_test"))
                    test_event = all(_person_is_test(person) for person in people)
            synthetic_event = bool(diagnostic_event or test_event)
            diagnostic_result = data.get("_raphael_diag_result") if diagnostic_event and isinstance(data, dict) else None
            diagnostic_done = data.get("_raphael_diag_done") if diagnostic_event and isinstance(data, dict) else None
            if isinstance(diagnostic_result, dict):
                diagnostic_result["started_at"] = time.time()
                diagnostic_result["success"] = False
            try:
                with self._activity_lock:
                    self.current_event = safe_text(self._event_summary(event_name, data), 240)
                    self.current_event_started_at = time.time()
                self.log.info(f"Queue processing | event={event_name} | priority={priority} | sequence={sequence} | queue_remaining={self.jobs.qsize()}")
                required_action = {"follow_batch": "follow", "gift_batch": "gift"}.get(event_name, event_name)
                if not diagnostic_event and required_action in ACTION_SETTING_KEYS and not action_allowed(self.settings, required_action):
                    self._bump_event_stat("suppressed")
                    self.log.info(f"Queued event denied | event={event_name!r} | reason=permission_disabled")
                    if event_name == "gift_batch":
                        with self.gift_cv:
                            self.gift_summaries_pending = max(0, self.gift_summaries_pending - 1)
                            self.gift_pending = bool(self.gift_people or self.gift_summaries_pending)
                    elif event_name == "follow_batch":
                        with self.follow_cv:
                            self.follow_summaries_pending = max(0, self.follow_summaries_pending - 1)
                    continue
                cooldown = float(self.settings.get("cooldown_seconds", 0.35))
                wait = cooldown - (time.time() - self.last_done)
                if wait > 0:
                    time.sleep(wait)
                # Skip only stale routine alerts, immediately before composing speech.
                # Gift acknowledgements, test events and diagnostic jobs are exempt.
                expired, age = stale_job(event_name, data)
                if expired:
                    if not synthetic_event:
                        self._bump_event_stat("expired")
                    self.log.info(f"Queued event expired | event={event_name} | age_seconds={age:.1f} | action=skip_speech")
                    if event_name == "follow_batch":
                        with self.follow_cv:
                            self.follow_summaries_pending = max(0, self.follow_summaries_pending - 1)
                    continue
                self.state_cb("processing")

                # Both platforms share this same worker, audio router and overlay.
                # Recheck Twitch permissions AFTER cooldown and stale pruning:
                # toggling an event or reward off while queued must stop speech.
                twitch_alert = None
                if (isinstance(data, dict) and data.get("_raphael_source") == "twitch"):
                    candidate = data.get("_raphael_twitch_alert")
                    if isinstance(candidate, TwitchAlert) and event_name == "twitch_" + candidate.category:
                        twitch_alert = candidate
                    if twitch_alert is None or not twitch_event_enabled(self.settings, twitch_alert):
                        if not synthetic_event:
                            self._bump_event_stat("suppressed")
                        self.log.info(f"Queued Twitch event denied | event={event_name!r} | reason=permission_disabled", gui=False)
                        continue

                diagnostic_spoken = None
                if diagnostic_event and isinstance(data, dict):
                    diagnostic_spoken = safe_text(data.get("_raphael_diag_spoken", ""), int(self.settings.get("max_chars", 190))).strip()

                if diagnostic_spoken:
                    self.log.info(
                        f"Diagnostic queue wording | marker={safe_text(data.get('_raphael_diag_marker', ''), 40)!r} | "
                        f"text={diagnostic_spoken!r}",
                        gui=False,
                    )
                    self._speak(
                        diagnostic_spoken,
                        "diagnostic_queue",
                        play_alert=not bool(data.get("_raphael_diag_no_alert", True)),
                        track_activity=False,
                    )

                elif twitch_alert is not None:
                    spoken = compose_twitch(twitch_alert, self.settings,
                                            name_formatter=speakable_username)
                    self._speak(spoken, event_name, track_activity=not test_event)

                elif event_name == "moderator_join":
                    user, _, _ = parse_event("member", data)
                    spoken_user = speakable_username(user, self.settings)
                    spoken = compose_moderator_join(
                        normalize_persona(self.settings),
                        spoken_user,
                        persona_expression(self.settings),
                    )
                    self.log.info(f"Moderator announcement composed | user={user!r} | chars={len(spoken)}")
                    is_test_event = bool(isinstance(data, dict) and data.get("_raphael_test"))
                    self._speak(spoken, "moderator_join", track_activity=not is_test_event)

                elif event_name == "follow_batch":
                    spoken = compose_follow_batch(self.settings, data)
                    people = list(data.get("people", {}).values())
                    self.log.info(f"Follow summary composed | people={len(people)} | chars={len(spoken)}")
                    real_people = []
                    for person in people:
                        payload = person.get("data") if isinstance(person, dict) else {}
                        is_test = bool((isinstance(person, dict) and person.get("is_test")) or (isinstance(payload, dict) and payload.get("_raphael_test")))
                        if not is_test:
                            real_people.append(person)
                    if spoken:
                        self._speak(spoken, "follow_batch", track_activity=bool(real_people))
                    if len(real_people) != len(people):
                        self.log.info(f"Synthetic follow people excluded from session count | count={len(people)-len(real_people)}", gui=False)
                    self.session_follows += len(real_people)
                    with self.follow_cv:
                        self.follow_summaries_pending = max(0, self.follow_summaries_pending - 1)

                elif event_name == "gift_batch":
                    spoken = compose_gift_batch(self.settings, data)
                    people = len(data.get("people", {}))
                    gift_types = sum(len(p.get("gifts", {})) for p in data.get("people", {}).values())
                    self.log.info(f"Gift summary composed | people={people} | gift_types={gift_types} | chars={len(spoken)}")
                    real_snapshot = dict(data)
                    real_snapshot["people"] = {
                        k: p for k, p in data.get("people", {}).items()
                        if not bool(isinstance(p, dict) and p.get("is_test"))
                    }
                    self._speak(spoken, "gift_batch", track_activity=bool(real_snapshot["people"]))
                    with self.gift_cv:
                        self.gift_summaries_pending = max(0, self.gift_summaries_pending - 1)
                        # If new gifts arrived or another gift summary is queued, remain processing.
                        self.gift_pending = bool(self.gift_people or self.gift_summaries_pending)
                else:
                    user, gift, count = parse_event(event_name, data)
                    user_key = event_user_key(data, user)
                    is_test_event = bool(isinstance(data, dict) and data.get("_raphael_test"))
                    if event_name == "follow":
                        spoken = compose_follow_batch(self.settings, {"people": {user_key: {"user": user, "data": data}}})
                        self.log.info(f"Follower acknowledgement composed | user={user!r} | chars={len(spoken)}")
                        self._speak(spoken, event_name, track_activity=not is_test_event)
                        if not is_test_event:
                            self.session_follows += 1
                    else:
                        spoken_user = speakable_username(user, self.settings)
                        gift_phrase = plural_gift_name(gift, count)
                        spoken = compose_persona_gift(
                            normalize_persona(self.settings),
                            [spoken_user],
                            gift_phrase,
                            expression=persona_expression(self.settings),
                            total=1,
                        )
                        if diagnostic_event:
                            self.log.info(
                                f"Diagnostic event wording | event={event_name!r} | text={spoken!r}",
                                gui=False,
                            )
                        self._speak(spoken, event_name, track_activity=not (diagnostic_event or is_test_event))
                if diagnostic_event:
                    if isinstance(diagnostic_result, dict):
                        diagnostic_result["success"] = True
                        diagnostic_result["completed_at"] = time.time()
                elif not test_event:
                    self._bump_event_stat("spoken")
                if not synthetic_event:
                    with self._activity_lock:
                        self.last_completed_event = safe_text(self._event_summary(event_name, data), 240)
                        self.last_completed_at = time.time()
            except OperatorCancelled as exc:
                if isinstance(diagnostic_result, dict):
                    diagnostic_result["success"] = False
                    diagnostic_result["cancelled"] = True
                    diagnostic_result["error"] = str(exc)
                    diagnostic_result["completed_at"] = time.time()
                if not synthetic_event:
                    self._bump_event_stat("cancelled")
                self.log.info(f"Pipeline cancelled | event={event_name} | reason={str(exc)!r}", gui=False)
                self.state_cb("idle")
            except Exception as exc:
                if isinstance(diagnostic_result, dict):
                    diagnostic_result["success"] = False
                    diagnostic_result["error"] = repr(exc)
                    diagnostic_result["completed_at"] = time.time()
                if not synthetic_event:
                    self._bump_event_stat("failed")
                self.log.error(f"Pipeline failure | event={event_name} | error={exc!r}", exc_info=True)
                self.state_cb("idle")
            finally:
                with self._activity_lock:
                    self.current_event = ""
                    self.current_event_started_at = 0.0
                if diagnostic_done is not None:
                    try: diagnostic_done.set()
                    except Exception: pass
                self.jobs.task_done()
                with self.follow_cv:
                    pending_follows = bool(self.follow_people or self.follow_summaries_pending)
                if self._has_pending_gifts() or pending_follows:
                    self.state_cb("processing")
                else:
                    self.state_cb("idle")



class Tikfinity:
    def __init__(self, settings, callback, log, connection_cb, viewer_count_cb=None, moderation_cb=None):
        self.settings = settings
        self.callback = callback
        self.log = log
        self.connection_cb = connection_cb
        self.viewer_count_cb = viewer_count_cb
        self.moderation_cb = moderation_cb
        self.stop_event = threading.Event()
        self.thread = None
        self.ws = None
        self.moderator_last_announced = {}
        self._activity_lock = threading.Lock()
        self.connect_attempts = 0
        self.successful_connections = 0
        self.disconnects = 0
        self.messages_received = 0
        self.reconnect_cycles = 0
        self.next_retry_seconds = 0.0
        self.last_attempt_at = 0.0
        self.last_connected_at = 0.0
        self.last_message_at = 0.0
        self.last_event_type = ""
        self.last_disconnect_error = ""

    def update(self, settings): self.settings = settings

    def activity_snapshot(self):
        with self._activity_lock:
            return {
                "url": str(self.settings.get("tikfinity_ws", "ws://127.0.0.1:21213/")),
                "thread_alive": bool(self.thread and self.thread.is_alive()),
                "connect_attempts": int(self.connect_attempts),
                "successful_connections": int(self.successful_connections),
                "disconnects": int(self.disconnects),
                "messages_received": int(self.messages_received),
                "reconnect_cycles": int(self.reconnect_cycles),
                "next_retry_seconds": float(self.next_retry_seconds or 0.0),
                "last_attempt_at": float(self.last_attempt_at or 0.0),
                "last_connected_at": float(self.last_connected_at or 0.0),
                "last_message_at": float(self.last_message_at or 0.0),
                "connected_seconds": max(0.0, time.time() - float(self.last_connected_at or 0.0)) if self.last_connected_at else 0.0,
                "idle_seconds": max(0.0, time.time() - float(self.last_message_at or self.last_connected_at or 0.0)) if (self.last_message_at or self.last_connected_at) else 0.0,
                "last_event_type": self.last_event_type,
                "last_disconnect_error": self.last_disconnect_error,
            }

    def _note_message(self, event):
        with self._activity_lock:
            self.messages_received += 1
            self.last_message_at = time.time()
            self.last_event_type = safe_text(event or "unknown", 80)

    @staticmethod
    def _retry_delay(attempt, maximum=30.0):
        schedule = (3.0, 5.0, 10.0, 20.0, 30.0)
        try:
            idx = max(0, int(attempt) - 1)
        except Exception:
            idx = 0
        return min(float(maximum), schedule[min(idx, len(schedule) - 1)])

    def start(self):
        if self.thread and self.thread.is_alive():
            self.log.info("TikFinity connect requested | already_running=true")
            return
        if websocket is None:
            self.log.error("TikFinity unavailable | package=websocket-client")
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True, name="TikFinity-WS")
        self.thread.start()

    def close(self):
        self.stop_event.set()
        try:
            if self.ws: self.ws.close()
        except Exception: pass

    def restart(self):
        """Force a genuine bridge reconnect even when the old worker is still alive."""
        previous = self.thread
        self.close()
        if previous and previous.is_alive() and previous is not threading.current_thread():
            previous.join(timeout=2.0)
        self.thread = None
        self.ws = None
        self.stop_event.clear()
        self.log.info("TikFinity reconnect requested | forced=true")
        self.start()

    @staticmethod
    def _viewer_count_from(data):
        d = data if isinstance(data, dict) else {}
        for key in ("viewerCount", "viewer_count", "memberCount", "member_count", "viewers"):
            value = d.get(key)
            if value is None:
                continue
            try:
                return max(0, int(float(value)))
            except Exception:
                continue
        return None

    def _publish_viewer_count(self, data):
        count = self._viewer_count_from(data)
        if count is None or self.viewer_count_cb is None:
            return
        try:
            self.viewer_count_cb(count)
        except Exception as exc:
            self.log.debug(f"Viewer count callback failure | error={exc!r}")

    def _run(self):
        url = str(self.settings.get("tikfinity_ws", "ws://127.0.0.1:21213/"))
        failure_streak = 0
        while not self.stop_event.is_set():
            try:
                with self._activity_lock:
                    self.connect_attempts += 1
                    self.last_attempt_at = time.time()
                self.connection_cb("CONNECTING")
                self.log.info(f"TikFinity connecting | url={url!r}")
                self.ws = websocket.create_connection(url, timeout=5)
                with self._activity_lock:
                    self.successful_connections += 1
                    self.last_connected_at = time.time()
                    self.last_disconnect_error = ""
                    self.next_retry_seconds = 0.0
                failure_streak = 0
                self.connection_cb("ONLINE")
                self.log.info("TikFinity connected")
                # create_connection(timeout=5) also applies that timeout to recv().
                # TikFinity can legitimately be silent for much longer than five seconds,
                # so an idle read timeout is NOT a disconnect. Use a short read timeout
                # only so shutdown stays responsive, and simply continue waiting when
                # no event has arrived yet. Real socket closure/errors still escape and
                # enter the reconnect path below.
                try:
                    self.ws.settimeout(1.0)
                except Exception:
                    pass
                while not self.stop_event.is_set():
                    try:
                        raw = self.ws.recv()
                    except websocket.WebSocketTimeoutException:
                        continue
                    if not raw: break
                    payload = json.loads(raw)
                    event = payload.get("event")
                    data = payload.get("data", {})
                    self._note_message(event)
                    if event in ("chat", "member") and self.moderation_cb is not None:
                        try:
                            moderation_data = dict(data) if isinstance(data, dict) else {}
                            self.moderation_cb(event, moderation_data)
                        except Exception as exc:
                            self.log.warning(
                                f"Live Guardian event handling failed | event={event!r} | error={safe_text(exc, 180)!r}",
                                gui=False,
                            )
                    if event in ("follow", "gift"):
                        if action_allowed(self.settings, event):
                            external_data = dict(data) if isinstance(data, dict) else {}
                            external_data["_raphael_source"] = "tikfinity"
                            external_data["_raphael_bridge_received_at"] = time.time()
                            external_data["_raphael_bridge_event"] = event
                            self.callback(event, external_data)
                        else:
                            self.log.info(f"TikFinity event ignored | event={event!r} | reason=permission_disabled", gui=False)
                    elif event in ("roomUser", "room_user"):
                        self._publish_viewer_count(data)
                    elif event == "member":
                        d = data if isinstance(data, dict) else {}
                        # Member events often carry memberCount too; use it as a fallback
                        # so Auto Preset still has a live count between roomUser updates.
                        self._publish_viewer_count(d)
                        user_obj = d.get("user") if isinstance(d.get("user"), dict) else {}
                        is_mod = _bool_value(
                            d.get("isModerator") if "isModerator" in d else
                            d.get("is_moderator") if "is_moderator" in d else
                            user_obj.get("isModerator") if "isModerator" in user_obj else
                            user_obj.get("is_moderator")
                        )
                        if is_mod:
                            user, _, _ = parse_event("member", d)
                            key = event_user_key(d, user)
                            self.log.info(f"Moderator member event | user={user!r} | announcements={bool(self.settings.get('announce_moderator_joins', False))}", gui=False)
                            if action_allowed(self.settings, "moderator_join"):
                                now = time.monotonic()
                                cooldown = max(0.0, float(self.settings.get("moderator_join_cooldown_minutes", 20.0))) * 60.0
                                previous = float(self.moderator_last_announced.get(key, 0.0))
                                if previous <= 0.0 or now - previous >= cooldown:
                                    self.moderator_last_announced[key] = now
                                    external_member = dict(d)
                                    external_member["_raphael_source"] = "tikfinity"
                                    external_member["_raphael_bridge_received_at"] = time.time()
                                    external_member["_raphael_bridge_event"] = "member"
                                    self.callback("moderator_join", external_member)
                                else:
                                    self.log.info(
                                        f"Moderator join suppressed | user={user!r} | reason=rejoin_cooldown | remaining_seconds={max(0.0, cooldown-(now-previous)):.1f}",
                                        gui=False,
                                    )
                    elif event not in IGNORED_TIKFINITY_EVENTS:
                        self.log.debug(f"TikFinity ignored event | event={event!r}")
            except Exception as exc:
                if not self.stop_event.is_set():
                    failure_streak += 1
                    max_retry = max(3.0, min(120.0, float(self.settings.get("tikfinity_idle_retry_max_seconds", 30.0))))
                    delay = self._retry_delay(failure_streak, max_retry)
                    with self._activity_lock:
                        self.disconnects += 1
                        self.reconnect_cycles += 1
                        self.next_retry_seconds = delay
                        self.last_disconnect_error = safe_text(repr(exc), 300)
                    self.connection_cb("OFFLINE")
                    self.log.warning(f"TikFinity disconnected | error={exc!r} | retry_seconds={delay:g}")
                    self.stop_event.wait(delay)
            finally:
                try:
                    if self.ws: self.ws.close()
                except Exception: pass
        self.connection_cb("OFFLINE")


class RaphaelApp:
    BG = "#FFFFFF"; PANEL = "#F5F6F8"; CARD = "#FFFFFF"
    CYAN = "#2F6FED"; WHITE = "#171A1F"; MUTED = "#606773"; PINK = "#2F6FED"

    def _load_application_palette(self):
        self.PALETTE = ui_palette(self.ui_theme_mode)
        self.BG = self.PALETTE["bg"]
        self.PANEL = self.PALETTE["panel"]
        self.CARD = self.PALETTE["card"]
        self.CYAN = self.PALETTE["accent"]
        self.WHITE = self.PALETTE["text"]
        self.MUTED = self.PALETTE["muted"]
        self.PINK = self.PALETTE["accent"]
        self.FOOTER = self.PALETTE["footer"]
        self.BORDER = self.PALETTE["border"]
        self.SUCCESS_BG = self.PALETTE["success_bg"]
        self.SUCCESS_TEXT = self.PALETTE["success_text"]
        self.WARN_BG = self.PALETTE["warn_bg"]
        self.WARN_TEXT = self.PALETTE["warn_text"]
        self.DANGER_BG = self.PALETTE["danger_bg"]
        self.DANGER_TEXT = self.PALETTE["danger_text"]

    def __init__(self, root, background_mode=False):
        self.root = root
        self.background_mode = bool(background_mode)
        self._force_exit = False
        self.settings = load_settings()
        self.ui_theme_mode = APP_STATE.ui_theme()
        self._load_application_palette()
        self.persona_var = tk.StringVar(value=persona_label(self.settings))
        if self.background_mode:
            # The EXE is tray-first even if an older settings file disabled it.
            # The main window remains accessible from the tray menu.
            self.settings["tray_enabled"] = True
            self.settings["close_to_tray"] = True
        self.log = AppLog()
        self.log.info(f"STARTUP | app={APP_NAME!r} | version={VERSION} | python={sys.version.split()[0]!r} | platform={sys.platform!r}")
        self.log.info(f"PERSISTENCE | data_dir={str(DATA_DIR)!r} | settings={str(CONFIG_PATH)!r} | legacy_database=not_accessed")
        for migration in PERSISTENCE_MIGRATION:
            self.log.info(f"PERSISTENCE MIGRATION | {migration}")
        self.log.info(f"CONFIG | preset={self.settings.get('stream_profile', 'Normal')!r} | wording='persona_templates' | base_speech_rate={self.settings['speech_rate']} | persona_effects={voice_effects(self.settings)!r} | output={self.settings['audio_output']!r} | gift_batch={self.settings.get('gift_batch_enabled', True)} | gift_quiet={self.settings.get('gift_batch_quiet_seconds', 1.8)} | overlay={self.settings.get('overlay_enabled', True)} | persona={persona_label(self.settings)!r} | expression={persona_expression(self.settings)!r} | username_speech={self.settings.get('normalize_usernames_for_speech', True)} | startup_auto_prepare={self.settings.get('startup_auto_prepare', True)} | tts_cycle_timeout={self.settings.get('tts_cycle_timeout_seconds', 30.0)} | stream_only_privacy=True | tray={self.settings.get('tray_enabled', True)} | allow_follow={action_allowed(self.settings, 'follow')} | allow_gift={action_allowed(self.settings, 'gift')} | allow_mod_join={action_allowed(self.settings, 'moderator_join')}")
        self.root.title(f"{APP_NAME} v{VERSION}")
        apply_window_icon(self.root)
        self.root.geometry("1220x860")
        self.root.minsize(1040, 720)
        self.root.configure(bg=self.BG)
        self.session_started_at = time.time()
        self.status_var = tk.StringVar(value="STANDBY")
        self.connection_var = tk.StringVar(value="TikFinity: OFFLINE")
        self.twitch_status_var = tk.StringVar(value="Twitch: NOT CONFIGURED")
        self.connection_state = "OFFLINE"
        self.viewer_count = None
        self._auto_preset_candidate = None
        self._auto_preset_after_id = None
        self.entries = {}
        self._health_last_probe = 0.0
        self._health_remote_running = False
        self._health_cache = {}
        self._diagnostic_running = False
        self._diagnostic_lock = threading.Lock()
        self._diagnostic_results = {}
        self._diagnostic_run_id = ""
        self._last_diagnostic_report = None
        self._voice_setup_running = False
        self._voice_setup_prompted = set()
        self._background_gui_log_buffer = deque(maxlen=500)
        self.guardian = LiveGuardian(self.settings)
        self.guardian_chat = OutboundChatBridge(self.settings, self.log)
        self.audio = AudioRouter(self.settings, self.log)
        # A Windows logon/background launch must not leave a transparent topmost
        # interaction surface sitting on the desktop all day. Keep the capture
        # window mapped off-screen for OBS/window-capture compatibility, without
        # changing the user's saved visual position/visibility preference.
        overlay_runtime_settings = dict(self.settings)
        if self.background_mode and overlay_runtime_settings.get("overlay_enabled", True):
            overlay_runtime_settings["overlay_desktop_hidden"] = True
        self.overlay = PersonaOverlay(self.root, overlay_runtime_settings, self.log)
        if self.background_mode:
            self.overlay.settings = self.settings
            self.log.info("Background launch | visual_surface=offscreen | saved_visual_position=preserved", gui=False)
        self.audio.set_voice_level_callback(self.overlay.set_voice_level)
        self.speech = WindowsSpeech(self.settings, self.audio, self.log, self.set_state)
        self.pipeline = EventPipeline(self.settings, self.speech, self.audio, self.log, self.set_state)
        self.tikfinity = Tikfinity(
            self.settings, self.pipeline.enqueue, self.log, self.set_connection,
            self.on_viewer_count, self._on_tikfinity_guardian,
        )
        self.twitch = None  # Optional: Twitch must never prevent TikFinity startup.
        self._initialize_twitch()
        # v4.51 retires the old Auto Start feature. Every normal launch performs
        # an idempotent cleanup of Raphael's historical Run/Task Scheduler/VBS
        # registrations, but there is no remaining code path that can enable it.
        try:
            retire_windows_autostart(self.log)
        except Exception as exc:
            self.log.warning(f"Retired Auto Start cleanup warning | error={exc!r}", gui=False)
        self.log.info("PRIVACY | stream_only=true | discord_code=absent | discord_messages=not_accessed | viewer_memory=absent | legacy_database=not_accessed", gui=False)
        self.tray = TrayController(self, self.log)
        self._build_style()
        self._build_ui()
        self.overlay.position_cb = self._on_overlay_position_changed
        tray_started = False
        if bool(self.settings.get("tray_enabled", True)):
            tray_started = self.tray.start()
        if self.background_mode and tray_started:
            self.root.withdraw()
            self.log.info("Background launch | main_window=hidden | tray=active | performance_mode=lightweight", gui=False)
        elif self.background_mode and not tray_started:
            try: self.root.deiconify()
            except Exception: pass
            self.log.warning("Background launch requested but system tray is unavailable; keeping main window visible", gui=False)
        self.root.after(100, self._flush_log)
        self.root.after(900, self._health_tick)
        if bool(self.settings.get("startup_auto_prepare", True)):
            self.root.after(900, self._prepare_stream_startup)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        if self.twitch is not None:
            # Validate stored credentials in a separate worker, never on Tk.
            self.twitch.reconnect()

    def _on_tikfinity_guardian(self, event, data):
        """Process TikTok chat/member events outside the speech alert pipeline."""
        for action in self.guardian.handle_event(event, data):
            self._queue_guardian_action(action)

    def _queue_guardian_action(self, action):
        def delivered(success, error, delivered_action):
            followups = self.guardian.confirm_delivery(delivered_action, bool(success))
            self.log.info(
                f"Live Guardian delivery | kind={delivered_action.kind!r} | "
                f"warning={delivered_action.warning_count} | success={bool(success)} | "
                f"error={safe_text(error, 160)!r}",
                gui=False,
            )
            for followup in followups:
                self._queue_guardian_action(followup)

        queued = self.guardian_chat.enqueue(
            action.message,
            context=action,
            callback=delivered,
        )
        self.log.info(
            f"Live Guardian action | kind={action.kind!r} | warning={action.warning_count} | "
            f"rule={action.rule_name!r} | queued={queued}",
            gui=False,
        )
    def _on_twitch_status(self, snapshot):
        """Only the TwitchController main-thread dispatcher invokes this callback."""
        if self._force_exit:
            return
        state = snapshot.get("status", "disconnected")
        labels = {"not_configured": "SETUP NEEDED", "disconnected": "OFFLINE",
                  "pending": "SIGN-IN PENDING", "connecting": "CONNECTING",
                  "reconnecting": "RECONNECTING", "connected": "CONNECTED",
                  "degraded": "PARTIAL", "permission_required": "PERMISSION NEEDED"}
        self.twitch_status_var.set("Twitch: " + labels.get(state, "OFFLINE"))

    def _initialize_twitch(self):
        """Optional in-process Twitch worker; never touches TikFinity's lifecycle."""
        try:
            client_id = load_public_client_id(BASE / "config" / "twitch_public_client.json")
            auth = TwitchAuth(client_id, HTTPSJSONClient(),
                              CredentialStore(DATA_DIR / "twitch_oauth.dpapi"))
            def service_factory(publish, status, settings_provider):
                # The reward-aware service is mandatory: the ungated base
                # EventSub class must never publish unverified redemptions.
                return RewardAwareEventSub(auth, None, None, publish,
                                           status, settings_provider)
            self.twitch = TwitchController(
                self.root, lambda: self.settings, save_settings, auth,
                service_factory, self.pipeline.enqueue_twitch,
                on_status=self._on_twitch_status)
            if not client_id:
                self.twitch_status_var.set("Twitch: SETUP NEEDED")
        except Exception:
            # No raw OAuth/HTTP exception text or token data in GUI/logs.
            self.twitch = None
            self.twitch_status_var.set("Twitch: UNAVAILABLE")
            self.log.warning("Twitch integration unavailable; TikFinity remains active", gui=False)

    def _on_overlay_position_changed(self, x, y):
        """Synchronize a drag-finished overlay position back into GUI + LocalAppData."""
        try:
            self.settings["overlay_x"] = int(x)
            self.settings["overlay_y"] = int(y)
            for key, value in (("overlay_x", x), ("overlay_y", y)):
                ent = getattr(self, "overlay_entries", {}).get(key)
                if ent is not None:
                    ent.delete(0, "end")
                    ent.insert(0, str(int(value)))
            save_settings(self.settings)
            self.log.info(f"Overlay position saved | x={int(x)} | y={int(y)}", gui=False)
        except Exception as exc:
            self.log.error(f"Overlay position save failure | error={exc!r}", gui=False, exc_info=True)

    def _build_style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        control = self.PANEL
        st.configure("TFrame", background=self.BG)
        st.configure("Panel.TFrame", background=self.PANEL)
        st.configure("Card.TFrame", background=self.CARD)
        st.configure("TLabel", background=self.BG, foreground=self.WHITE, font=("Segoe UI", 10))
        st.configure("Panel.TLabel", background=self.PANEL, foreground=self.WHITE, font=("Segoe UI", 10))
        st.configure("Card.TLabel", background=self.CARD, foreground=self.WHITE, font=("Segoe UI", 10))
        st.configure("Muted.TLabel", background=self.PANEL, foreground=self.MUTED, font=("Segoe UI", 9))
        st.configure("CardMuted.TLabel", background=self.CARD, foreground=self.MUTED, font=("Segoe UI", 9))
        st.configure("Title.TLabel", background=self.BG, foreground=self.CYAN, font=("Segoe UI Semibold", 24))
        st.configure("Subtitle.TLabel", background=self.BG, foreground=self.MUTED, font=("Segoe UI", 9))
        st.configure("PageTitle.TLabel", background=self.PANEL, foreground=self.WHITE, font=("Segoe UI Semibold", 16))
        st.configure("SectionTitle.TLabel", background=self.CARD, foreground=self.CYAN, font=("Segoe UI Semibold", 11))
        st.configure("Status.TLabel", background=self.BG, foreground=self.PINK, font=("Segoe UI Semibold", 10))
        st.configure("TButton", font=("Segoe UI Semibold", 9), padding=(10, 7), relief="flat")
        st.configure("Primary.TButton", font=("Segoe UI Semibold", 9), padding=(12, 8), foreground=self.PALETTE["accent_text"], background=self.CYAN)
        st.configure("Accent.TButton", font=("Segoe UI Semibold", 9), padding=(10, 7), foreground=self.PALETTE["accent_text"], background=self.CYAN)
        st.configure("Secondary.TButton", font=("Segoe UI Semibold", 9), padding=(10, 7), foreground=self.WHITE, background=control, borderwidth=0)
        # Clam/Windows otherwise injects a pale disabled background. Explicitly
        # map disabled Secondary buttons so "Install update" stays inside the
        # active application palette until an update is ready.
        st.map(
            "Secondary.TButton",
            background=[("disabled", control), ("active", self.CARD), ("pressed", self.CARD)],
            foreground=[("disabled", self.MUTED), ("active", self.WHITE), ("pressed", self.WHITE)],
            bordercolor=[("disabled", self.BORDER), ("active", self.BORDER), ("pressed", self.BORDER)],
            lightcolor=[("disabled", control), ("active", self.CARD), ("pressed", self.CARD)],
            darkcolor=[("disabled", control), ("active", self.CARD), ("pressed", self.CARD)],
        )
        st.configure("Ghost.TButton", font=("Segoe UI Semibold", 9), padding=(9, 6), foreground=self.MUTED, background=self.CARD)
        st.configure("Danger.TButton", font=("Segoe UI Semibold", 9), padding=(10, 7), foreground=self.DANGER_TEXT, background=self.DANGER_BG)
        st.configure("TMenubutton", font=("Segoe UI Semibold", 9), padding=(10, 7), foreground=self.WHITE, background=control, arrowcolor=self.CYAN, relief="flat")
        st.configure("Vertical.TScrollbar", background=control, troughcolor=self.PANEL, bordercolor=self.PANEL, arrowcolor=self.CYAN, relief="flat")
        st.configure("Horizontal.TScrollbar", background=control, troughcolor=self.PANEL, bordercolor=self.PANEL, arrowcolor=self.CYAN, relief="flat")
        st.configure("TNotebook", background=self.BG, borderwidth=0, tabmargins=(0, 0, 0, 0))
        st.configure("TNotebook.Tab", background=control, foreground=self.MUTED, padding=(13, 8), font=("Segoe UI Semibold", 9), borderwidth=0)
        st.map("TNotebook.Tab", background=[("selected", self.PANEL), ("active", self.CARD)], foreground=[("selected", self.CYAN), ("active", self.WHITE)])
        st.configure("TCheckbutton", background=self.CARD, foreground=self.WHITE, font=("Segoe UI", 9))
        st.map("TCheckbutton", background=[("active", self.CARD)], foreground=[("active", self.WHITE)])
        st.configure("Card.TLabelframe", background=self.CARD, bordercolor=self.BORDER, lightcolor=self.BORDER, darkcolor=self.BORDER, relief="solid", borderwidth=1)
        st.configure("Card.TLabelframe.Label", background=self.CARD, foreground=self.CYAN, font=("Segoe UI Semibold", 10))
        st.configure("TEntry", fieldbackground=self.CARD, foreground=self.WHITE, insertcolor=self.WHITE, bordercolor=self.BORDER, padding=6)
        st.configure("TCombobox", fieldbackground=self.CARD, foreground=self.WHITE, background=self.PANEL, arrowcolor=self.CYAN, padding=5)
        st.map("TCombobox", fieldbackground=[("readonly", self.CARD)], foreground=[("readonly", self.WHITE)])
        st.configure("Treeview", background=self.CARD, fieldbackground=self.CARD, foreground=self.WHITE, rowheight=29, borderwidth=0, font=("Segoe UI", 9))
        st.configure("Treeview.Heading", background=self.PANEL, foreground=self.CYAN, relief="flat", font=("Segoe UI Semibold", 9), padding=(6, 7))
        st.map("Treeview", background=[("selected", self.PANEL)], foreground=[("selected", self.WHITE)])

    def _page_header(self, parent, title, description=""):
        head = ttk.Frame(parent, style="Panel.TFrame")
        head.pack(fill="x", pady=(0, 12))
        ttk.Label(head, text=title, style="PageTitle.TLabel").pack(anchor="w")
        if description:
            ttk.Label(head, text=description, style="Muted.TLabel", wraplength=900, justify="left").pack(anchor="w", pady=(3, 0))
        return head

    def _card(self, parent, title, *, fill="x", expand=False, pady=(0, 12)):
        box = ttk.LabelFrame(parent, text=title, style="Card.TLabelframe", padding=14)
        box.pack(fill=fill, expand=expand, pady=pady)
        return box

    def _format_session_uptime(self):
        try:
            seconds = max(0, int(time.time() - float(self.session_started_at)))
        except Exception:
            seconds = 0
        hours, rem = divmod(seconds, 3600)
        minutes, secs = divmod(rem, 60)
        if hours:
            return f"{hours}h {minutes:02d}m"
        if minutes:
            return f"{minutes}m {secs:02d}s"
        return f"{secs}s"

    def _draw_dashboard_core(self):
        canvas = getattr(self, "dashboard_core_canvas", None)
        if canvas is None:
            return
        try:
            canvas.delete("all")
            width = max(120, int(canvas.winfo_width() or 150))
            height = max(120, int(canvas.winfo_height() or 150))
            cx, cy = width / 2, height / 2
            state = str(self.status_var.get()).upper()
            if state == "SPEAKING":
                accent, inner = self.WARN_TEXT, self.CYAN
            elif state == "PROCESSING":
                accent, inner = self.CYAN, self.WARN_TEXT
            else:
                accent, inner = self.CYAN, self.MUTED
            radius = min(width, height) * 0.34
            # A small procedural Raphael sigil gives the console some identity without
            # adding another image asset or affecting the OBS capture overlay.
            canvas.create_oval(cx-radius-12, cy-radius-12, cx+radius+12, cy+radius+12, outline=self.BORDER, width=2)
            canvas.create_oval(cx-radius, cy-radius, cx+radius, cy+radius, outline=accent, width=2)
            canvas.create_oval(cx-radius*0.68, cy-radius*0.68, cx+radius*0.68, cy+radius*0.68, outline=self.MUTED, width=1)
            for idx in range(12):
                angle = (idx * 30 + (8 if state == "PROCESSING" else 0)) * math.pi / 180.0
                r1, r2 = radius * 0.78, radius * 0.97
                x1, y1 = cx + math.cos(angle) * r1, cy + math.sin(angle) * r1
                x2, y2 = cx + math.cos(angle) * r2, cy + math.sin(angle) * r2
                canvas.create_line(x1, y1, x2, y2, fill=accent, width=2)
            canvas.create_oval(cx-22, cy-22, cx+22, cy+22, fill=self.PANEL, outline=inner, width=2)
            canvas.create_text(cx, cy-1, text=(persona_label(self.settings)[:1] or "R").upper(), fill=self.WHITE, font=("Segoe UI Semibold", 22))
            canvas.create_text(cx, cy+radius+28, text=state, fill=self.MUTED, font=("Segoe UI Semibold", 8))
        except Exception:
            pass

    def _toggle_collapsible(self, body, button, show_text="Show advanced options", hide_text="Hide advanced options"):
        """Show/hide infrequently used controls without removing them."""
        if body.winfo_manager():
            body.pack_forget()
            button.configure(text=show_text)
        else:
            body.pack(fill="x", pady=(8, 0))
            button.configure(text=hide_text)

    def _make_scrollable(self, parent):
        shell = ttk.Frame(parent, style="Panel.TFrame")
        shell.pack(fill="both", expand=True)
        canvas = tk.Canvas(shell, bg=self.PANEL, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(shell, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas, style="Panel.TFrame", padding=(2, 2, 10, 12))
        win = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
        def wheel(event):
            try:
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
            except Exception:
                pass
        canvas.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", wheel))
        canvas.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
        return inner

    def _build_ui(self):
        # Compact live control strip. Rare test actions live in one menu.
        header = tk.Frame(self.root, bg=self.BG, padx=18, pady=14)
        header.pack(fill="x")
        title_col = tk.Frame(header, bg=self.BG)
        title_col.pack(side="left", fill="y")
        self.persona_title_var = tk.StringVar(value=persona_label(self.settings).upper())
        ttk.Label(title_col, textvariable=self.persona_title_var, style="Title.TLabel").pack(anchor="w")
        ttk.Label(title_col, text=f"RAPHAEL ALERT  •  v{VERSION}", style="Subtitle.TLabel").pack(anchor="w", pady=(0, 1))

        live_col = tk.Frame(header, bg=self.BG)
        live_col.pack(side="right")
        self.connection_pill = tk.Label(live_col, textvariable=self.connection_var, bg=self.WARN_BG, fg=self.WARN_TEXT, font=("Segoe UI Semibold", 9), padx=10, pady=5)
        self.connection_pill.pack(side="left", padx=(0, 8))
        self.twitch_pill = tk.Label(live_col, textvariable=self.twitch_status_var,
                                    bg=self.WARN_BG, fg=self.WARN_TEXT,
                                    font=("Segoe UI Semibold", 9), padx=10, pady=5)
        self.twitch_pill.pack(side="left", padx=(0, 8))
        self.status_pill = tk.Label(live_col, textvariable=self.status_var, bg=self.WARN_BG, fg=self.WARN_TEXT, font=("Segoe UI Semibold", 9), padx=10, pady=5)
        self.status_pill.pack(side="left")

        toolbar = tk.Frame(self.root, bg=self.PANEL, padx=18, pady=9)
        self.toolbar = toolbar
        toolbar.pack(fill="x", padx=0, pady=(0, 10))
        ttk.Button(toolbar, text="Prepare Stream", style="Primary.TButton", command=self.prepare_stream).pack(side="left")
        ttk.Button(toolbar, text="Reconnect TikFinity", style="Secondary.TButton", command=self.connect).pack(side="left", padx=(8, 0))
        ttk.Button(toolbar, text="TEST ALL", style="Secondary.TButton", command=self.test_all).pack(side="left", padx=(8, 0))
        ttk.Label(toolbar, text="Detailed tests: Advanced → Diagnostics", style="Muted.TLabel").pack(side="left", padx=(12, 0))
        ttk.Button(toolbar, text="Save", style="Accent.TButton", command=self.save_config).pack(side="right")
        quick_persona = ttk.Combobox(
            toolbar, textvariable=self.persona_var, values=persona_choices(),
            state="readonly", width=20,
        )
        quick_persona.pack(side="right", padx=(8, 6))
        ttk.Button(toolbar, text="Apply Persona", style="Secondary.TButton", command=self.apply_persona).pack(side="right", padx=(8, 0))
        ttk.Label(toolbar, text="Assistant persona", style="Muted.TLabel").pack(side="right", padx=(12, 0))

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        self.tabs = {}
        # Daily-use pages stay visible; support/technical pages are grouped in Advanced.
        for key, label in (
            ("dashboard", "Dashboard"),
            ("settings", "Settings"),
            ("guardian", "Guardian"),
            ("overlay", "Visuals"),
            ("advanced", "Advanced"),
            ("twitch", "Twitch"),
        ):
            frame = ttk.Frame(self.nb, style="Panel.TFrame", padding=16)
            self.nb.add(frame, text=label)
            self.tabs[key] = frame

        self.advanced_nb = ttk.Notebook(self.tabs["advanced"])
        self.advanced_nb.pack(fill="both", expand=True)
        for key, label in (("health", "Health"), ("diagnostics", "Diagnostics")):
            frame = ttk.Frame(self.advanced_nb, style="Panel.TFrame", padding=14)
            self.advanced_nb.add(frame, text=label)
            self.tabs[key] = frame

        self._build_dashboard_tab(self.tabs["dashboard"])
        self._build_settings_tab(self.tabs["settings"])
        self._build_guardian_tab(self.tabs["guardian"])
        self._build_overlay_tab(self.tabs["overlay"])
        self._build_health_tab(self.tabs["health"])
        self._build_diagnostics_tab(self.tabs["diagnostics"])
        if self.twitch is not None:
            twitch_view = TwitchTab(self.tabs["twitch"], self.twitch)
            twitch_view.pack(fill="both", expand=True)
            self.twitch.bind_view(twitch_view)
        else:
            ttk.Label(self.tabs["twitch"], text="Twitch is unavailable. TikTok alerts remain active.",
                      style="Muted.TLabel").pack(anchor="w")

        footer = tk.Frame(self.root, bg=self.FOOTER, padx=18, pady=6)
        footer.pack(fill="x")
        self.footer_var = tk.StringVar(value=f"Persona: {persona_label(self.settings)}  •  Stream preset: {self.settings.get('stream_profile', 'Normal')}  •  Ctrl+S Save")
        tk.Label(footer, textvariable=self.footer_var, bg=self.FOOTER, fg=self.MUTED, font=("Segoe UI", 8)).pack(side="left")
        tk.Label(footer, text="Stream-only • deterministic alerts • Live Guardian is opt-in", bg=self.FOOTER, fg=self.MUTED, font=("Segoe UI", 8)).pack(side="right")

        self.root.bind("<Control-s>", lambda _e: self.save_config())
        self.root.bind("<Control-S>", lambda _e: self.save_config())
        self.root.bind("<F5>", lambda _e: self._refresh_visible_data())
        self.root.bind("<Control-1>", lambda _e: self.nb.select(self.tabs["dashboard"]))
        self.root.bind("<Control-2>", lambda _e: self.nb.select(self.tabs["settings"]))
        self.root.bind("<Control-3>", lambda _e: self.nb.select(self.tabs["overlay"]))
        self._update_dashboard()

    def _build_dashboard_tab(self, parent):
        self._page_header(parent, "STREAM CONTROL", "Stream operator console: readiness first, live activity second, recovery controls always within reach.")
        body = self._make_scrollable(parent)
        self.dashboard_vars = {
            "state": tk.StringVar(value=self.status_var.get()),
            "connection": tk.StringVar(value=self.connection_state),
            "preset": tk.StringVar(value=str(self.settings.get("stream_profile", "Normal"))),
            "visuals": tk.StringVar(value="RUNNING" if self.settings.get("overlay_enabled", True) else "DISABLED"),
            "audio": tk.StringVar(value=str(self.settings.get("audio_output", "Default audio device"))),
            "persona": tk.StringVar(value=persona_label(self.settings)),
            "wording": tk.StringVar(value="Persona templates"),
            "followers": tk.StringVar(value="0 this stream"),
            "readiness": tk.StringVar(value="CHECKING"),
            "readiness_detail": tk.StringVar(value="Checking local services and stream bridge…"),
            "current_event": tk.StringVar(value="Idle"),
            "current_speech": tk.StringVar(value="—"),
            "queue": tk.StringVar(value="0 / 8"),
            "viewers": tk.StringVar(value="—"),
            "uptime": tk.StringVar(value="0s"),
            "last_received": tk.StringVar(value="—"),
            "last_completed": tk.StringVar(value="—"),
            "last_spoken": tk.StringVar(value="—"),
            "last_error": tk.StringVar(value="None this session"),
            "session": tk.StringVar(value="0 accepted • 0 spoken • 0 suppressed • 0 dropped"),
        }

        hero = tk.Frame(body, bg=self.CARD, highlightthickness=1, highlightbackground=self.BORDER, padx=18, pady=16)
        hero.pack(fill="x", pady=(0, 12))
        hero_left = tk.Frame(hero, bg=self.CARD)
        hero_left.pack(side="left", fill="both", expand=True)
        tk.Label(hero_left, text="STREAM READINESS", bg=self.CARD, fg=self.MUTED, font=("Segoe UI Semibold", 9)).pack(anchor="w")
        self.readiness_label = tk.Label(hero_left, textvariable=self.dashboard_vars["readiness"], bg=self.CARD, fg=self.WARN_TEXT, font=("Segoe UI Semibold", 26))
        self.readiness_label.pack(anchor="w", pady=(3, 2))
        tk.Label(hero_left, textvariable=self.dashboard_vars["readiness_detail"], bg=self.CARD, fg=self.WHITE, font=("Segoe UI", 10), wraplength=720, justify="left").pack(anchor="w")
        hero_buttons = tk.Frame(hero_left, bg=self.CARD)
        hero_buttons.pack(anchor="w", pady=(13, 0))
        ttk.Button(hero_buttons, text="Prepare Stream", style="Primary.TButton", command=self.prepare_stream).pack(side="left")
        ttk.Button(hero_buttons, text="Reconnect TikFinity", style="Secondary.TButton", command=self.connect).pack(side="left", padx=(8, 0))
        ttk.Button(hero_buttons, text="Run TEST ALL", style="Secondary.TButton", command=self.test_all).pack(side="left", padx=(8, 0))
        ttk.Button(hero_buttons, text="Preview Visual", style="Ghost.TButton", command=self.preview_visual_cycle).pack(side="left", padx=(8, 0))

        core = tk.Frame(hero, bg=self.PANEL, highlightthickness=1, highlightbackground=self.BORDER, padx=8, pady=8)
        core.pack(side="right", padx=(18, 0))
        self.dashboard_core_canvas = tk.Canvas(core, width=150, height=150, bg=self.PANEL, highlightthickness=0, borderwidth=0)
        self.dashboard_core_canvas.pack()
        self.dashboard_core_canvas.bind("<Configure>", lambda _e: self._draw_dashboard_core())

        metrics = ttk.Frame(body, style="Panel.TFrame")
        metrics.pack(fill="x", pady=(0, 12))
        metric_specs = (
            ("TIKFINITY", "connection", self.CYAN),
            ("ALERTS", "state", self.WARN_TEXT),
            ("QUEUE", "queue", self.CYAN),
            ("VIEWERS", "viewers", self.SUCCESS_TEXT),
            ("SESSION", "uptime", self.MUTED),
        )
        for col, (title, key, accent) in enumerate(metric_specs):
            tile = tk.Frame(metrics, bg=self.CARD, highlightthickness=1, highlightbackground=self.BORDER, padx=12, pady=10)
            tile.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 4, 0 if col == len(metric_specs)-1 else 4))
            tk.Label(tile, text=title, bg=self.CARD, fg=self.MUTED, font=("Segoe UI Semibold", 8)).pack(anchor="w")
            tk.Label(tile, textvariable=self.dashboard_vars[key], bg=self.CARD, fg=accent, font=("Segoe UI Semibold", 11), wraplength=205, justify="left").pack(anchor="w", pady=(4, 0))
            metrics.columnconfigure(col, weight=1)

        columns = ttk.Frame(body, style="Panel.TFrame")
        columns.pack(fill="x", pady=(0, 12))
        left = ttk.LabelFrame(columns, text="LIVE NOW", style="Card.TLabelframe", padding=14)
        right = ttk.LabelFrame(columns, text="OPERATOR CONTROL", style="Card.TLabelframe", padding=14)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        columns.columnconfigure(0, weight=3)
        columns.columnconfigure(1, weight=2)

        live_fields = (
            ("Current event", "current_event"),
            ("Current speech", "current_speech"),
            ("Last spoken line", "last_spoken"),
            ("Last completed", "last_completed"),
        )
        for row, (label, key) in enumerate(live_fields):
            ttk.Label(left, text=label.upper(), style="CardMuted.TLabel").grid(row=row*2, column=0, sticky="w", pady=(0 if row == 0 else 8, 1))
            ttk.Label(left, textvariable=self.dashboard_vars[key], style="Card.TLabel", wraplength=640, justify="left").grid(row=row*2+1, column=0, sticky="w")
        left.columnconfigure(0, weight=1)

        ttk.Button(right, text="STOP SPEECH", style="Secondary.TButton", command=self.stop_speech).grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 8))
        ttk.Button(right, text="CLEAR PENDING", style="Secondary.TButton", command=self.clear_pending_work).grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=(0, 8))
        ttk.Button(right, text="RESET VISUAL", style="Ghost.TButton", command=self.reset_visual).grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=(0, 8))
        ttk.Button(right, text="REFRESH AUDIO", style="Ghost.TButton", command=self.refresh_audio).grid(row=1, column=1, sticky="ew", padx=(4, 0), pady=(0, 8))
        ttk.Button(right, text="EMERGENCY RESET", style="Danger.TButton", command=self.emergency_reset).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(2, 8))
        ttk.Label(right, text="Emergency Reset stops speech, clears queued work and returns the capture visual to idle.", style="CardMuted.TLabel", wraplength=360, justify="left").grid(row=3, column=0, columnspan=2, sticky="w", pady=(10, 0))
        right.columnconfigure(0, weight=1); right.columnconfigure(1, weight=1)

        status = ttk.LabelFrame(body, text="SESSION STATUS", style="Card.TLabelframe", padding=14)
        status.pack(fill="x", pady=(0, 12))
        status_fields = (
            ("Last received", "last_received"),
            ("Session control", "session"),
            ("Last error", "last_error"),
        )
        for idx, (label, key) in enumerate(status_fields):
            row, col = divmod(idx, 2)
            cell = ttk.Frame(status, style="Card.TFrame")
            cell.grid(row=row, column=col, sticky="nsew", padx=(0 if col == 0 else 12, 12 if col == 0 else 0), pady=(0 if row == 0 else 10, 0))
            ttk.Label(cell, text=label.upper(), style="CardMuted.TLabel").pack(anchor="w")
            ttk.Label(cell, textvariable=self.dashboard_vars[key], style="Card.TLabel", wraplength=490, justify="left").pack(anchor="w", pady=(3, 0))
        status.columnconfigure(0, weight=1); status.columnconfigure(1, weight=1)

        system = ttk.LabelFrame(body, text="CURRENT SETUP", style="Card.TLabelframe", padding=14)
        system.pack(fill="x", pady=(0, 12))
        setup_items = (("Audio", "audio"), ("Persona", "persona"), ("Alert wording", "wording"), ("Followers", "followers"))
        for col, (label, key) in enumerate(setup_items):
            cell = ttk.Frame(system, style="Card.TFrame")
            cell.grid(
                row=0, column=col, sticky="nsew",
                padx=(0 if col == 0 else 7, 0 if col == len(setup_items) - 1 else 7),
            )
            ttk.Label(cell, text=label.upper(), style="CardMuted.TLabel").pack(anchor="w")
            ttk.Label(cell, textvariable=self.dashboard_vars[key], style="Card.TLabel", wraplength=220, justify="left").pack(anchor="w", pady=(3, 0))
            system.columnconfigure(col, weight=1)
        tools = ttk.Frame(system, style="Card.TFrame")
        tools.grid(row=1, column=0, columnspan=len(setup_items), sticky="ew", pady=(13, 0))
        ttk.Button(tools, text="System Health", style="Ghost.TButton", command=lambda: (self.nb.select(self.tabs["advanced"]), self.advanced_nb.select(self.tabs["health"]))).pack(side="left")
        ttk.Button(tools, text="Visual Controls", style="Ghost.TButton", command=lambda: self.nb.select(self.tabs["overlay"])).pack(side="left", padx=(8, 0))
        ttk.Button(tools, text="Save Configuration", style="Accent.TButton", command=self.save_config).pack(side="right")

        note = tk.Frame(body, bg=self.CARD, highlightthickness=1, highlightbackground=self.BORDER, padx=12, pady=9)
        note.pack(fill="x", pady=(0, 4))
        tk.Label(note, text="STREAM TIP", bg=self.CARD, fg=self.CYAN, font=("Segoe UI Semibold", 8)).pack(side="left")
        tk.Label(note, text="  Keep this Dashboard open while live. If anything behaves strangely, Emergency Reset recovers the alert system without closing the app.", bg=self.CARD, fg=self.MUTED, font=("Segoe UI", 9), wraplength=920, justify="left").pack(side="left")

    def _build_guardian_tab(self, parent):
        self._page_header(
            parent,
            "LIVE GUARDIAN",
            "Optional TikTok LIVE warning assistant. Raphael can warn rule-breakers in chat and ask an active moderator to review them after 3 warnings.",
        )
        body = self._make_scrollable(parent)

        control = self._card(body, "MODERATION CONTROL")
        self.guardian_enabled_var = tk.BooleanVar(value=bool(self.settings.get("moderation_enabled", False)))
        self.guardian_repeat_var = tk.BooleanVar(value=bool(self.settings.get("moderation_repeat_spam_enabled", True)))
        ttk.Checkbutton(
            control,
            text="Allow Raphael to send moderation warnings to my TikTok LIVE chat",
            variable=self.guardian_enabled_var,
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 5))
        ttk.Label(
            control,
            text=(
                "Off by default. Guardian never mutes or bans anyone itself. At warning 3/3 it only asks a moderator "
                "who has been seen recently to review and mute the viewer if appropriate."
            ),
            style="CardMuted.TLabel",
            wraplength=840,
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))
        self.guardian_summary_var = tk.StringVar(value="Guardian disabled")
        self.guardian_bridge_status_var = tk.StringVar(value="Outbound bridge: not tested")
        ttk.Label(control, textvariable=self.guardian_summary_var, style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=3)
        ttk.Label(control, textvariable=self.guardian_bridge_status_var, style="CardMuted.TLabel", wraplength=650).grid(row=3, column=0, columnspan=2, sticky="w", pady=3)
        ttk.Button(control, text="Save Guardian Settings", style="Accent.TButton", command=self.save_config).grid(row=2, column=2, rowspan=2, sticky="e", padx=(10, 0))
        control.columnconfigure(0, weight=1)
        control.columnconfigure(1, weight=1)

        rules = self._card(body, "RULES")
        ttk.Label(
            rules,
            text="One rule per line. Format: Rule name :: blocked phrase, another phrase",
            style="CardMuted.TLabel",
            wraplength=840,
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        self.guardian_rules_text = tk.Text(
            rules, height=7, wrap="word", bg=self.CARD, fg=self.WHITE,
            insertbackground=self.WHITE, relief="solid", borderwidth=1,
            highlightthickness=0, font=("Segoe UI", 9),
        )
        self.guardian_rules_text.insert("1.0", str(self.settings.get("moderation_rules_text", "")))
        self.guardian_rules_text.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ttk.Checkbutton(
            rules,
            text="Also warn repeated identical-message spam",
            variable=self.guardian_repeat_var,
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 7))
        row = 3
        row = self._entry(rules, row, "Exempt TikTok handles (comma separated)", "moderation_exempt_handles")
        row = self._entry(rules, row, "Repeated messages before warning", "moderation_repeat_count")
        row = self._entry(rules, row, "Repeat spam window (seconds)", "moderation_repeat_window_seconds")
        row = self._entry(rules, row, "Per-user warning cooldown (seconds)", "moderation_warning_cooldown_seconds")
        row = self._entry(rules, row, "Moderator presence confidence window (seconds)", "moderation_mod_presence_seconds")
        rules.columnconfigure(1, weight=1)

        bridge = self._card(body, "OUTBOUND CHAT BRIDGE")
        ttk.Label(
            bridge,
            text=(
                "Raphael uses Streamer.bot only as the supported local handoff to TikFinity's chatbot. "
                "Enable Streamer.bot's WebSocket Server on localhost (default port 8080). For this preview, "
                "do not enable 'Enforce authentication for all requests'. No TikTok password or session token "
                "is stored by Raphael."
            ),
            style="CardMuted.TLabel",
            wraplength=840,
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 7))
        row = 1
        row = self._entry(bridge, row, "Streamer.bot WebSocket", "moderation_streamerbot_ws")
        row = self._entry(bridge, row, "Streamer.bot action name", "moderation_streamerbot_action")
        row = self._entry(bridge, row, "Seconds between outgoing messages (minimum 15)", "moderation_outbound_gap_seconds")
        setup = ttk.Frame(bridge, style="Card.TFrame")
        setup.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Button(setup, text="Copy Streamer.bot C# Action", command=self.copy_guardian_streamerbot_code).pack(side="left")
        ttk.Button(setup, text="Test Bridge", command=self.test_guardian_bridge).pack(side="left", padx=(8, 0))
        ttk.Button(setup, text="Send LIVE Test Message", command=self.send_guardian_live_test).pack(side="left", padx=(8, 0))
        bridge.columnconfigure(1, weight=1)

        session = self._card(body, "CURRENT GUARDIAN SESSION")
        self.guardian_mods_var = tk.StringVar(value="Active moderators: none")
        self.guardian_warnings_var = tk.StringVar(value="Warnings: none")
        ttk.Label(session, textvariable=self.guardian_mods_var, style="Card.TLabel", wraplength=840).pack(anchor="w", pady=(0, 4))
        ttk.Label(session, textvariable=self.guardian_warnings_var, style="Card.TLabel", wraplength=840).pack(anchor="w", pady=(0, 8))
        tools = ttk.Frame(session, style="Card.TFrame")
        tools.pack(fill="x", pady=(0, 8))
        ttk.Button(tools, text="Reset Session Warnings", style="Secondary.TButton", command=self.reset_guardian_session).pack(side="left")
        ttk.Label(
            session,
            text="Use Reset Session Warnings when starting a new LIVE. Raphael does not clear warning state on a brief TikFinity disconnect.",
            style="CardMuted.TLabel",
            wraplength=840,
        ).pack(anchor="w", pady=(0, 8))
        ttk.Button(tools, text="Refresh", style="Ghost.TButton", command=self._refresh_guardian_view).pack(side="left", padx=(8, 0))
        self.guardian_activity_box = tk.Text(
            session, height=9, wrap="word", state="disabled",
            bg=self.PANEL, fg=self.WHITE, insertbackground=self.WHITE,
            relief="flat", font=("Consolas", 9), padx=8, pady=8,
        )
        self.guardian_activity_box.pack(fill="x", expand=False)

        self._refresh_guardian_view()
        self.root.after(2500, self._guardian_ui_tick)

    def _guardian_ui_tick(self):
        if self._force_exit:
            return
        try:
            self._refresh_guardian_view()
            self.root.after(2500, self._guardian_ui_tick)
        except Exception:
            pass

    def _refresh_guardian_view(self):
        if not hasattr(self, "guardian_summary_var"):
            return
        snapshot = self.guardian.snapshot()
        bridge = self.guardian_chat.snapshot()
        state = "ENABLED" if snapshot.get("enabled") else "DISABLED"
        bridge_verified = bool(bridge.get("verified"))
        arm = ""
        if snapshot.get("enabled") and not bridge_verified:
            arm = " • OUTBOUND BLOCKED until Test Bridge passes"
        self.guardian_summary_var.set(
            f"Guardian {state}{arm} • {snapshot.get('warning_users', 0)} warned viewer(s) • "
            f"{snapshot.get('pending_escalations', 0)} pending escalation(s)"
        )
        mods = snapshot.get("moderators") or []
        if mods:
            self.guardian_mods_var.set("Active moderators: " + ", ".join("@" + str(item.get("handle") or "mod") for item in mods))
        else:
            self.guardian_mods_var.set("Active moderators: none confidently present")
        warning_rows = snapshot.get("warnings") or []
        if warning_rows:
            self.guardian_warnings_var.set(
                "Warnings: " + " • ".join(
                    f"@{row.get('handle', 'viewer')} {row.get('count', 0)}/3"
                    + (" PENDING MOD" if row.get("pending") else "")
                    for row in warning_rows[:8]
                )
            )
        else:
            self.guardian_warnings_var.set("Warnings: none this session")
        last_error = str(bridge.get("last_error") or "").strip()
        if last_error:
            self.guardian_bridge_status_var.set(
                f"Outbound bridge: ERROR • {last_error} • sent {bridge.get('sent', 0)} • failed {bridge.get('failed', 0)}"
            )
        elif bridge_verified:
            self.guardian_bridge_status_var.set(
                f"Outbound bridge: READY • queue {bridge.get('queue', 0)} • sent {bridge.get('sent', 0)} • failed {bridge.get('failed', 0)}"
            )
        else:
            self.guardian_bridge_status_var.set(
                f"Outbound bridge: NOT VERIFIED • click Test Bridge before Guardian can send • sent {bridge.get('sent', 0)} • failed {bridge.get('failed', 0)}"
            )
        box = getattr(self, "guardian_activity_box", None)
        if box is not None:
            lines = [str(row[1]) for row in snapshot.get("activity", [])[-30:] if isinstance(row, (list, tuple)) and len(row) >= 2]
            box.configure(state="normal")
            box.delete("1.0", "end")
            box.insert("1.0", "\n".join(lines) if lines else "No Guardian activity yet.")
            box.configure(state="disabled")

    def copy_guardian_streamerbot_code(self):
        code = (
            "using System;\n"
            "using Newtonsoft.Json;\n\n"
            "public class CPHInline\n"
            "{\n"
            "    public bool Execute()\n"
            "    {\n"
            "        CPH.WebsocketBroadcastJson(JsonConvert.SerializeObject(new { action = \"sendChatbotMessage\", args = args }));\n"
            "        return true;\n"
            "    }\n"
            "}\n"
        )
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(code)
            self.root.update_idletasks()
            messagebox.showinfo(
                "Live Guardian setup",
                "Copied the Streamer.bot C# action code.\n\n"
                "Create an action named 'Raphael TikFinity Chat Message', add Execute C# Code, paste the copied code, "
                "and enable TikFinity → Chatbot → Allow Streamer.bot to push messages to TikFinity.",
            )
        except Exception as exc:
            messagebox.showerror("Live Guardian setup", f"Could not copy the setup code.\n\n{exc}")

    def test_guardian_bridge(self):
        if not self.save_config():
            return
        self.guardian_bridge_status_var.set("Outbound bridge: testing…")
        def worker():
            try:
                result = self.guardian_chat.probe()
            except Exception as exc:
                self.root.after(0, lambda error=str(exc): self.guardian_bridge_status_var.set(f"Outbound bridge: ERROR • {error}"))
            else:
                name = result.get("action_name", "configured action")
                self.root.after(0, lambda: self.guardian_bridge_status_var.set(f"Outbound bridge: READY • {name}"))
        threading.Thread(target=worker, daemon=True, name="Raphael-Guardian-Probe").start()

    def send_guardian_live_test(self):
        if not self.save_config():
            return
        if not bool(self.settings.get("moderation_enabled", False)):
            messagebox.showwarning("Live Guardian", "Enable Live Guardian and save before sending a LIVE test message.")
            return
        if not self.guardian_chat.bridge_verified():
            messagebox.showwarning("Live Guardian", "Click Test Bridge first. Raphael will not send to LIVE until the configured Streamer.bot bridge has been verified.")
            return
        if not messagebox.askyesno(
            "Send LIVE test message?",
            "This will use your configured TikFinity chatbot route to post a real message in the current TikTok LIVE chat. Continue?",
        ):
            return
        if not self.guardian_chat.enqueue("Raphael Live Guardian test: moderation chat connection is working."):
            messagebox.showwarning("Live Guardian", "The LIVE test message could not be queued. Check the Guardian bridge status.")

    def reset_guardian_session(self):
        if not messagebox.askyesno("Reset Guardian warnings?", "Clear all warning counts and pending moderator escalations for this session?"):
            return
        self.guardian.reset()
        self._refresh_guardian_view()

    def _build_settings_tab(self, parent):
        self._page_header(parent, "SETTINGS", "Stream alerts, voice and behavior. Technical timing remains tucked away under Advanced Settings.")
        cfg = self._make_scrollable(parent)
        self.entries = {}

        persona_card = self._card(cfg, "ASSISTANT PERSONA")
        ttk.Label(persona_card, text="Spoken persona", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=5)
        self.persona_box = ttk.Combobox(
            persona_card,
            textvariable=self.persona_var,
            values=persona_choices(),
            state="readonly",
            width=28,
        )
        self.persona_box.grid(row=0, column=1, sticky="w", pady=5)
        self.persona_description_var = tk.StringVar(value=persona_description(self.settings))
        ttk.Label(
            persona_card,
            textvariable=self.persona_description_var,
            style="CardMuted.TLabel",
            wraplength=820,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(5, 0))
        self.persona_box.bind("<<ComboboxSelected>>", lambda _e: self._persona_selection_changed())
        persona_card.columnconfigure(1, weight=1)

        appearance = self._card(cfg, "APPEARANCE")
        ttk.Label(appearance, text="Application theme", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=5)
        self.application_theme_var = tk.StringVar(value=self.ui_theme_mode.title())
        self.application_theme_box = ttk.Combobox(appearance, textvariable=self.application_theme_var, values=("Light", "Dark", "System", "Raphael"), state="readonly", width=22)
        self.application_theme_box.grid(row=0, column=1, sticky="w", pady=5)
        ttk.Button(appearance, text="Apply Theme", command=self.set_application_theme).grid(row=0, column=2, sticky="w", padx=(8, 0), pady=5)
        ttk.Label(appearance, text="Light is the default for new installs. System follows Windows light/dark mode on launch. Existing users keep the Raphael look until they change it.", style="CardMuted.TLabel", wraplength=800).grid(row=1, column=0, columnspan=3, sticky="w", pady=(5, 0))

        # Primary stream mode controls.
        stream = self._card(cfg, "STREAM MODE")
        ttk.Label(stream, text="Stream preset", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=5)
        preset_row = ttk.Frame(stream, style="Card.TFrame")
        preset_row.grid(row=0, column=1, sticky="ew", pady=5)
        self.preset_var = tk.StringVar(value=str(self.settings.get("stream_profile", "Normal")))
        ttk.Combobox(preset_row, textvariable=self.preset_var, values=tuple(STREAM_PRESETS.keys()), state="readonly", width=28).pack(side="left")
        ttk.Button(preset_row, text="Apply", command=self.apply_stream_preset).pack(side="left", padx=(8, 0))
        self.auto_preset_var = tk.BooleanVar(value=bool(self.settings.get("auto_stream_profile_enabled", True)))
        self.startup_prepare_var = tk.BooleanVar(value=bool(self.settings.get("startup_auto_prepare", True)))
        ttk.Checkbutton(stream, text="Choose stream preset automatically from live viewer count", variable=self.auto_preset_var).grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 2))
        ttk.Checkbutton(stream, text="Prepare stream automatically after Raphael opens", variable=self.startup_prepare_var).grid(row=2, column=0, columnspan=2, sticky="w", pady=(3, 2))
        ttk.Label(stream, text="Recommended: starts health checks and keeps the TikFinity bridge ready/retrying until TikFinity is available. No speech or test events are generated.", style="CardMuted.TLabel", wraplength=760).grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 4))
        stream.columnconfigure(1, weight=1)

        self.personality_var = tk.StringVar(value=persona_expression(self.settings))
        self.username_speech_var = tk.BooleanVar(value=bool(self.settings.get("normalize_usernames_for_speech", True)))
        self.username_safety_var = tk.BooleanVar(value=bool(self.settings.get("username_safety_filter_enabled", True)))
        self.chime_var = tk.BooleanVar(value=bool(self.settings.get("alert_sound_enabled", True)))
        self.gift_batch_var = tk.BooleanVar(value=bool(self.settings.get("gift_batch_enabled", True)))
        self.follow_batch_var = tk.BooleanVar(value=bool(self.settings.get("follow_batch_enabled", True)))
        self.follow_allowed_var = tk.BooleanVar(value=bool(self.settings.get("allow_follow_announcements", True)))
        self.gift_allowed_var = tk.BooleanVar(value=bool(self.settings.get("allow_gift_announcements", True)))
        self.moderator_join_var = tk.BooleanVar(value=bool(self.settings.get("announce_moderator_joins", False)))

        permissions = self._card(cfg, "ALLOWED ACTIONS")
        ttk.Label(permissions, text="Alerts do nothing unless the action is explicitly enabled here.", style="CardMuted.TLabel", wraplength=820).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
        permission_items = [
            ("Announce new followers", self.follow_allowed_var),
            ("Acknowledge gifts", self.gift_allowed_var),
            ("Announce moderator joins", self.moderator_join_var),
            ("Automatic stream preset", self.auto_preset_var),
        ]
        for i, (label, var) in enumerate(permission_items):
            ttk.Checkbutton(permissions, text=label, variable=var).grid(row=1 + i // 2, column=i % 2, sticky="w", padx=(0, 20), pady=5)
        permissions.columnconfigure(0, weight=1); permissions.columnconfigure(1, weight=1)

        voice = self._card(cfg, "VOICE & OUTPUT")
        row = 0
        self.default_voice_gender_var = tk.StringVar(value=default_voice_gender(self.settings))
        ttk.Label(voice, text="Default persona voice", style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=5)
        ttk.Combobox(
            voice,
            textvariable=self.default_voice_gender_var,
            values=DEFAULT_VOICE_GENDERS,
            state="readonly",
            width=18,
        ).grid(row=row, column=1, sticky="w", pady=5)
        row += 1
        ttk.Label(
            voice,
            text="Used by Default only. Hyperactive Robot always uses a male voice; Raphael keeps its established voice.",
            style="CardMuted.TLabel",
            wraplength=760,
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 7))
        row += 1

        self.voice_availability_var = tk.StringVar(value="Windows voices: checking...")
        ttk.Label(
            voice,
            textvariable=self.voice_availability_var,
            style="CardMuted.TLabel",
            wraplength=760,
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 5))
        row += 1
        voice_tools = ttk.Frame(voice, style="Card.TFrame")
        voice_tools.grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 9))
        self.install_windows_voice_btn = ttk.Button(
            voice_tools,
            text="Install UK Windows voices",
            style="Secondary.TButton",
            command=self.install_windows_voices,
        )
        self.install_windows_voice_btn.pack(side="left")
        ttk.Button(
            voice_tools,
            text="Refresh voices",
            style="Ghost.TButton",
            command=self.refresh_voice_availability,
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            voice_tools,
            text="Windows Speech settings",
            style="Ghost.TButton",
            command=self.open_windows_speech_settings,
        ).pack(side="left", padx=(8, 0))
        row += 1
        row = self._entry(voice, row, "Speech pace", "speech_rate")
        row = self._entry(voice, row, "SAPI voice volume (0.0–1.0)", "speech_volume")
        row = self._entry(voice, row, "Extra stream voice gain (dB)", "speech_gain_db")
        ttk.Label(voice, text="Audio output", style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=5)
        audio_row = ttk.Frame(voice, style="Card.TFrame")
        audio_row.grid(row=row, column=1, sticky="ew", pady=5)
        self.audio_var = tk.StringVar(value=self.settings.get("audio_output", "Default audio device"))
        devices = self.audio.devices()
        self.audio_box = ttk.Combobox(audio_row, textvariable=self.audio_var, values=devices, state="readonly", width=52)
        self.audio_box.pack(side="left", fill="x", expand=True)
        ttk.Button(audio_row, text="Refresh", command=self.refresh_audio).pack(side="left", padx=(8, 0))
        voice.columnconfigure(1, weight=1)
        self.root.after(150, self.refresh_voice_availability)

        behavior = self._card(cfg, "ALERT STYLE")
        toggle_items = [
            ("Play alert chime", self.chime_var),
            ("Combine rapid gifts", self.gift_batch_var),
            ("Combine rapid follows", self.follow_batch_var),
            ("Make stylized usernames TTS-friendly", self.username_speech_var),
            ("Filter unsafe/offensive usernames before speech", self.username_safety_var),
        ]
        for i, (label, var) in enumerate(toggle_items):
            ttk.Checkbutton(behavior, text=label, variable=var).grid(row=i // 2, column=i % 2, sticky="w", padx=(0, 20), pady=5)
        behavior.columnconfigure(0, weight=1); behavior.columnconfigure(1, weight=1)
        expression_row = (len(toggle_items) + 1) // 2
        ttk.Label(behavior, text="Persona expression", style="Card.TLabel").grid(row=expression_row, column=0, sticky="w", pady=(10, 4))
        personality_box = ttk.Combobox(
            behavior,
            textvariable=self.personality_var,
            values=PERSONA_EXPRESSIONS,
            state="readonly",
            width=22,
        )
        personality_box.grid(row=expression_row, column=1, sticky="w", pady=(10, 4))
        ttk.Label(
            behavior,
            text="Precise keeps the persona brief; Balanced is the normal stream style; Characterful lets that persona lean further into its own speaking pattern.",
            style="CardMuted.TLabel",
            wraplength=760,
        ).grid(row=expression_row+1, column=0, columnspan=2, sticky="w", pady=(0, 2))
        ttk.Button(behavior, text="Preview Current Alert Wording", style="Ghost.TButton", command=self.preview_alert_wording).grid(row=expression_row+2, column=0, columnspan=2, sticky="w", pady=(10, 2))

        # Keep technical tuning out of the way during normal use.
        advanced_group = ttk.Frame(cfg, style="Panel.TFrame")
        advanced_group.pack(fill="x", pady=(0, 12))
        advanced_body = ttk.LabelFrame(advanced_group, text="ADVANCED SETTINGS", style="Card.TLabelframe", padding=14)
        advanced_btn = ttk.Button(advanced_group, text="Show Advanced Settings")
        advanced_btn.configure(command=lambda: self._toggle_collapsible(advanced_body, advanced_btn, "Show Advanced Settings", "Hide Advanced Settings"))
        advanced_btn.pack(anchor="w")

        row = 0
        for label, key in [
            ("Normal preset from viewers", "auto_profile_normal_viewers"),
            ("Busy preset from viewers", "auto_profile_busy_viewers"),
            ("Auto preset stability (seconds)", "auto_profile_stability_seconds"),
            ("TikFinity WebSocket", "tikfinity_ws"),
            ("TikFinity offline retry max (seconds)", "tikfinity_idle_retry_max_seconds"),
            ("Extra blocked username terms (comma separated)", "username_safety_extra_blocked_terms"),
            ("TTS cycle timeout (seconds)", "tts_cycle_timeout_seconds"),
            ("Alert playback timeout (seconds)", "alert_playback_timeout_seconds"),
            ("Alert sound volume", "alert_sound_volume"),
            ("Gift quiet wait (seconds)", "gift_batch_quiet_seconds"),
            ("Maximum gift wait (seconds)", "gift_batch_max_seconds"),
            ("Moderator rejoin cooldown (minutes)", "moderator_join_cooldown_minutes"),
            ("Follow duplicate cooldown (minutes)", "follow_duplicate_cooldown_minutes"),
        ]:
            row = self._entry(advanced_body, row, label, key)
        advanced_body.columnconfigure(1, weight=1)

        savebar = ttk.Frame(cfg, style="Panel.TFrame")
        savebar.pack(fill="x", pady=(0, 8))
        ttk.Label(savebar, text="Settings are stored locally for this Windows user and carry forward to future versions.", style="Muted.TLabel").pack(side="left")
        ttk.Button(savebar, text="Save Configuration", style="Accent.TButton", command=self.save_config).pack(side="right")

    def _mark_restart_required(self, reason):
        self.status_var.set("RESTART REQUIRED")
        self.footer_var.set(f"{reason} saved • restart Raphael to apply")
        messagebox.showinfo("Restart required", f"{reason} has been saved.\n\nRestart Raphael to apply it safely.")

    def _persona_selection_changed(self):
        selected = persona_id_from_label(self.persona_var.get())
        if hasattr(self, "persona_description_var"):
            self.persona_description_var.set(persona_description(selected))

    def apply_persona(self):
        """Apply the selected assistant persona immediately and persist it."""
        before = normalize_persona(self.settings)
        self.save_config()
        after = normalize_persona(self.settings)
        self.persona_title_var.set(persona_label(self.settings).upper())
        self.footer_var.set(
            f"Persona: {persona_label(self.settings)}  •  Stream preset: "
            f"{self.settings.get('stream_profile', 'Normal')}  •  Ctrl+S Save"
        )
        if before != after:
            self.log.info(f"Assistant persona switched | from={persona_label(before)!r} | to={persona_label(after)!r}")

    def set_application_theme(self):
        theme = self.application_theme_var.get().strip().lower()
        if theme not in UI_THEMES:
            messagebox.showwarning("Appearance", "Choose Light, Dark, System or Raphael.")
            return
        try:
            if theme == APP_STATE.ui_theme():
                return
            APP_STATE.set_ui_theme(theme)
            self._mark_restart_required(f"Appearance '{self.application_theme_var.get().strip()}'")
        except AppStateError as exc:
            messagebox.showerror("Appearance", str(exc))

    def preview_alert_wording(self):
        """Show deterministic alert samples using the controls currently visible in Settings."""
        try:
            preview = dict(self.settings)
            preview["assistant_persona"] = persona_id_from_label(self.persona_var.get())
            preview["persona_expression"] = persona_expression({"persona_expression": self.personality_var.get()})
            preview["normalize_usernames_for_speech"] = bool(self.username_speech_var.get())
            preview["username_safety_filter_enabled"] = bool(self.username_safety_var.get())
            lines = [f"{label}:\n{text}" for label, text in personality_preview_samples(preview)]
            messagebox.showinfo(f"{persona_label(preview)} Alert Preview", "\n\n".join(lines))
        except Exception as exc:
            self.log.error(f"Alert wording preview failed | error={exc!r}", exc_info=True)
            messagebox.showerror("Alert Preview", f"Could not build the alert preview.\n\n{exc}")

    def _build_diagnostics_tab(self, parent):
        self._page_header(parent, "DIAGNOSTICS & TEST ALL", "Run Raphael's real subsystems in a controlled sequence. Every run creates a shareable diagnostic log with PASS / WARN / FAIL results and timings.")

        tests = self._card(parent, "SYSTEM TESTS")
        top = ttk.Frame(tests, style="Card.TFrame")
        top.pack(fill="x")
        self.diag_summary_var = tk.StringVar(value="No system test has been run yet.")
        self.diag_run_var = tk.StringVar(value="")
        summary_col = ttk.Frame(top, style="Card.TFrame")
        summary_col.pack(side="left", fill="x", expand=True)
        ttk.Label(summary_col, textvariable=self.diag_summary_var, style="Card.TLabel", font=("Segoe UI Semibold", 11)).pack(anchor="w")
        ttk.Label(summary_col, textvariable=self.diag_run_var, style="CardMuted.TLabel").pack(anchor="w", pady=(2, 0))
        self.diag_test_all_btn = ttk.Button(top, text="TEST ALL", style="Primary.TButton", command=self.test_all)
        self.diag_test_all_btn.pack(side="right", ipadx=14, ipady=2)

        actions = ttk.Frame(tests, style="Card.TFrame")
        actions.pack(fill="x", pady=(12, 8))
        self.diag_test_buttons = []
        diagnostic_actions = (
            ("Test Privacy Boundary", self.test_privacy_diagnostic),
            ("Test Background Runtime", self.test_background_runtime_diagnostic),
            ("Test Always-On Stability", self.test_always_on_stability_diagnostic),
            ("Test Personas", self.test_personality_diagnostic),
            ("Test Username Speech", self.test_username_speech_diagnostic),
            ("Test Event Safety", self.test_event_safety_diagnostic),
            ("Test Runtime State", self.test_runtime_diagnostic),
            ("Test Stream Readiness", self.test_startup_readiness_diagnostic),
            ("Test Stream Bridge", self.test_stream_bridge_diagnostic),
            ("Test Voice", self.test_voice_diagnostic),
            ("Test TTS Resilience", self.test_tts_resilience_diagnostic),
            ("Test Audio", self.test_audio),
            ("Test Visual", self.test_visual_diagnostic),
            ("Test Event", self.test_event_pipeline),
            ("Test Queue", self.test_queue_diagnostic),
        )
        for index, (label, command) in enumerate(diagnostic_actions):
            btn = ttk.Button(actions, text=label, command=command)
            btn.grid(row=index // 4, column=index % 4, sticky="ew", padx=(0, 7), pady=(0, 6))
            self.diag_test_buttons.append(btn)
        for col in range(4):
            actions.columnconfigure(col, weight=1)

        self.diag_status_vars = {}
        self.diag_detail_vars = {}
        self.diag_status_labels = {}
        result_grid = tk.Frame(tests, bg=self.CARD)
        result_grid.pack(fill="x", pady=(4, 0))
        test_rows = (
            ("application", "Application / storage"),
            ("privacy", "Privacy boundary"),
            ("background", "Tray / background runtime"),
            ("always_on", "Reconnect / overload stability"),
            ("personality", "Persona wording"),
            ("username", "Username speech normalization"),
            ("safety", "Event safety / priority"),
            ("runtime", "Live runtime / workers"),
            ("startup", "Stream readiness automation"),
            ("bridge", "TikFinity stream bridge"),
            ("audio", "Audio output"),
            ("voice", "Windows TTS"),
            ("tts_resilience", "TTS / audio resilience"),
            ("visual", "Persona visual"),
            ("event", "Event pipeline"),
            ("queue", "Queue / serialization"),
        )
        for row, (key, label) in enumerate(test_rows):
            tk.Label(result_grid, text=label, bg=self.CARD, fg=self.MUTED, font=("Segoe UI", 9), width=22, anchor="w").grid(row=row, column=0, sticky="w", pady=3)
            self.diag_status_vars[key] = tk.StringVar(value="NOT RUN")
            self.diag_detail_vars[key] = tk.StringVar(value="")
            status_label = tk.Label(result_grid, textvariable=self.diag_status_vars[key], bg=self.CARD, fg=self.MUTED, font=("Segoe UI Semibold", 9), width=11, anchor="w")
            status_label.grid(row=row, column=1, sticky="w", padx=(8, 4), pady=3)
            self.diag_status_labels[key] = status_label
            tk.Label(result_grid, textvariable=self.diag_detail_vars[key], bg=self.CARD, fg=self.WHITE, font=("Segoe UI", 9), anchor="w").grid(row=row, column=2, sticky="ew", padx=(4, 0), pady=3)
        result_grid.columnconfigure(2, weight=1)

        ttk.Label(parent, text="LIVE LOG", style="Muted.TLabel").pack(anchor="w", pady=(0, 4))
        body = tk.Frame(parent, bg=self.PANEL, highlightthickness=1, highlightbackground=self.BORDER)
        body.pack(fill="both", expand=True)
        self.log_box = tk.Text(body, wrap="word", state="disabled", bg=self.PANEL, fg=self.WHITE, insertbackground=self.WHITE, relief="flat", font=("Consolas", 9), padx=10, pady=10)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.log_box.yview)
        self.log_box.configure(yscrollcommand=scroll.set)
        self.log_box.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        lbuttons = ttk.Frame(parent, style="Panel.TFrame")
        lbuttons.pack(fill="x", pady=(10, 0))
        ttk.Button(lbuttons, text="Open Log Folder", command=self.open_logs).pack(side="left")
        ttk.Button(lbuttons, text="Copy Latest Test Log", command=self.copy_latest_diagnostic).pack(side="left", padx=(8, 0))
        ttk.Button(lbuttons, text="Open Latest Test Log", command=self.open_latest_diagnostic).pack(side="left", padx=(8, 0))
        ttk.Button(lbuttons, text="Export Test Log…", command=self.export_latest_diagnostic).pack(side="left", padx=(8, 0))
        ttk.Button(lbuttons, text="System Snapshot", command=self.run_diagnostic).pack(side="left", padx=(8, 0))
        ttk.Button(lbuttons, text="Open Local Data", command=self.open_data_folder).pack(side="right")

    def _build_overlay_tab(self, parent):
        self._page_header(parent, "VISUALS", "Everyday visual controls first. Detailed position and animation tuning is tucked away under Advanced Visual Tuning.")
        overlay = self._make_scrollable(parent)

        live = self._card(overlay, "LIVE VISUAL")
        self.visual_state_var = tk.StringVar(value="IDLE")
        self.visual_capture_status_var = tk.StringVar(value="Checking…")
        ttk.Label(live, text="State", style="CardMuted.TLabel", width=14).grid(row=0, column=0, sticky="w", pady=4)
        ttk.Label(live, textvariable=self.visual_state_var, style="Card.TLabel").grid(row=0, column=1, sticky="w", pady=4)
        ttk.Label(live, text="Capture", style="CardMuted.TLabel", width=14).grid(row=1, column=0, sticky="w", pady=4)
        ttk.Label(live, textvariable=self.visual_capture_status_var, style="Card.TLabel").grid(row=1, column=1, sticky="w", pady=4)
        actions = ttk.Frame(live, style="Card.TFrame")
        actions.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        ttk.Button(actions, text="Show", command=self._visual_show_capture).pack(side="left")
        ttk.Button(actions, text="Hide", command=self._visual_hide_capture).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Bring To Front", command=self._visual_bring_to_front).pack(side="left", padx=(8, 0))
        demo_btn = ttk.Menubutton(actions, text="Test Visual ▾")
        demo_menu = tk.Menu(demo_btn, tearoff=False, bg=self.CARD, fg=self.WHITE, activebackground=self.PANEL, activeforeground=self.WHITE)
        demo_menu.add_command(label="Processing", command=self.overlay.demo_processing)
        demo_menu.add_command(label="Speaking", command=self.overlay.demo_speaking)
        demo_menu.add_command(label="Processing → Speaking", command=self.overlay.demo_transition)
        demo_btn["menu"] = demo_menu
        demo_btn.pack(side="right")
        live.columnconfigure(1, weight=1)

        persona_visual = self._card(overlay, "PERSONA VISUAL")
        ttk.Label(persona_visual, text="Active persona", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=5)
        self.visual_persona_var = tk.StringVar(value=persona_label(self.settings))
        ttk.Label(persona_visual, textvariable=self.visual_persona_var, style="Card.TLabel").grid(row=0, column=1, sticky="w", pady=5)
        ttk.Label(
            persona_visual,
            text="The capture visual follows the Assistant Persona automatically. Change personas in Settings or from the top toolbar.",
            style="CardMuted.TLabel",
            wraplength=800,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        persona_visual.columnconfigure(1, weight=1)

        main = self._card(overlay, "VISUAL OPTIONS — AUTO-SAVED")
        self.overlay_enabled_var = tk.BooleanVar(value=bool(self.settings.get("overlay_enabled", True)))
        self.overlay_hidden_var = tk.BooleanVar(value=bool(self.settings.get("overlay_desktop_hidden", False)))
        self.overlay_processing_var = tk.BooleanVar(value=bool(self.settings.get("overlay_processing_glow", True)))
        self.overlay_setup_var = tk.BooleanVar(value=bool(self.settings.get("overlay_setup_mode", False)))
        self.overlay_animation_var = tk.BooleanVar(value=bool(self.settings.get("overlay_animation_enabled", True)))
        self.overlay_backdrop_var = tk.BooleanVar(value=bool(self.settings.get("overlay_backdrop_enabled", False)))
        visual_toggles = [
            ("Enable Persona Visual", self.overlay_enabled_var),
            ("Keep capture hidden from desktop", self.overlay_hidden_var),
            ("Show processing visual", self.overlay_processing_var),
            ("Animate appear / disappear", self.overlay_animation_var),
            ("Setup Mode border / label", self.overlay_setup_var),
            ("Soft black circular backdrop", self.overlay_backdrop_var),
        ]
        for i, (label, var) in enumerate(visual_toggles):
            ttk.Checkbutton(main, text=label, variable=var, command=self._visual_toggle_changed).grid(row=i // 2, column=i % 2, sticky="w", padx=(0, 20), pady=6)
        main.columnconfigure(0, weight=1); main.columnconfigure(1, weight=1)

        backdrop = self._card(overlay, "SOFT BACKDROP")
        self.overlay_backdrop_entries = {}
        for brow, (label, key) in enumerate([
            ("Opacity (%)", "overlay_backdrop_opacity_percent"),
            ("Size (%)", "overlay_backdrop_size_percent"),
            ("Edge softness (%)", "overlay_backdrop_softness_percent"),
        ]):
            ttk.Label(backdrop, text=label, style="Card.TLabel").grid(row=brow, column=0, sticky="w", pady=5)
            ent = ttk.Entry(backdrop, width=32)
            ent.insert(0, str(self.settings.get(key, "")))
            ent.grid(row=brow, column=1, sticky="ew", pady=5)
            self.overlay_backdrop_entries[key] = ent
        ttk.Label(backdrop, text="Suggested: 28% opacity • 112% size • 70% softness.", style="CardMuted.TLabel").grid(row=3, column=0, columnspan=2, sticky="w", pady=(5, 0))
        backdrop.columnconfigure(1, weight=1)

        advanced_group = ttk.Frame(overlay, style="Panel.TFrame")
        advanced_group.pack(fill="x", pady=(0, 12))
        advanced_body = ttk.LabelFrame(advanced_group, text="ADVANCED VISUAL TUNING", style="Card.TLabelframe", padding=14)
        advanced_btn = ttk.Button(advanced_group, text="Show Advanced Visual Tuning")
        advanced_btn.configure(command=lambda: self._toggle_collapsible(advanced_body, advanced_btn, "Show Advanced Visual Tuning", "Hide Advanced Visual Tuning"))
        advanced_btn.pack(anchor="w")

        ttk.Label(advanced_body, text="Capture background", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=5)
        self.overlay_capture_var = tk.StringVar(value=str(self.settings.get("overlay_capture_mode", "transparent")))
        capture_box = ttk.Combobox(advanced_body, textvariable=self.overlay_capture_var, state="readonly", width=36, values=("transparent", "chroma_green", "chroma_magenta"))
        capture_box.grid(row=0, column=1, sticky="ew", pady=5)
        capture_box.bind("<<ComboboxSelected>>", lambda _e: self._visual_toggle_changed())
        self.overlay_entries = {}
        orow = 1
        for label, key in [
            ("Overlay X", "overlay_x"),
            ("Overlay Y", "overlay_y"),
            ("Overlay size", "overlay_size"),
            ("Voice pulse sensitivity", "overlay_pulse_gain"),
            ("Manifestation time (seconds)", "overlay_enter_seconds"),
            ("Dismissal time (seconds)", "overlay_exit_seconds"),
            ("Processing → speaking transition (seconds)", "overlay_state_transition_seconds"),
        ]:
            ttk.Label(advanced_body, text=label, style="Card.TLabel").grid(row=orow, column=0, sticky="w", pady=5)
            ent = ttk.Entry(advanced_body, width=36)
            ent.insert(0, str(self.settings.get(key, "")))
            ent.grid(row=orow, column=1, sticky="ew", pady=5)
            self.overlay_entries[key] = ent
            orow += 1
        advanced_body.columnconfigure(1, weight=1)

        savebar = self._card(overlay, "SAVE VISUAL TUNING")
        ttk.Label(savebar, text="On/off switches save instantly. Numeric tuning is applied when you save.", style="CardMuted.TLabel").pack(side="left")
        ttk.Button(savebar, text="Apply & Save", style="Accent.TButton", command=self.apply_overlay).pack(side="right")
        self._update_visual_controls_status()

    def _visual_toggle_changed(self):
        """Immediately persist the visual switches without changing unrelated settings."""
        try:
            updated = dict(self.settings)
            updated["overlay_enabled"] = bool(self.overlay_enabled_var.get())
            updated["overlay_desktop_hidden"] = bool(self.overlay_hidden_var.get())
            updated["overlay_processing_glow"] = bool(self.overlay_processing_var.get())
            updated["overlay_setup_mode"] = bool(self.overlay_setup_var.get())
            updated["overlay_animation_enabled"] = bool(self.overlay_animation_var.get())
            updated["overlay_backdrop_enabled"] = bool(self.overlay_backdrop_var.get())
            updated["overlay_capture_mode"] = self.overlay_capture_var.get().strip() or "transparent"
            save_settings(updated)
            self.settings = updated
            self.overlay.apply_settings(updated)
            self._update_dashboard()
            self._update_visual_controls_status()
            self.log.info(
                f"Visual switches auto-saved | enabled={updated['overlay_enabled']} | hidden={updated['overlay_desktop_hidden']} | "
                f"processing={updated['overlay_processing_glow']} | animation={updated['overlay_animation_enabled']} | "
                f"setup={updated['overlay_setup_mode']} | backdrop={updated['overlay_backdrop_enabled']} | capture={updated['overlay_capture_mode']!r}",
                gui=False,
            )
        except Exception as exc:
            self.log.error(f"Visual quick-save failure | error={exc!r}", exc_info=True)

    def _visual_show_capture(self):
        self.overlay_hidden_var.set(False)
        self._visual_toggle_changed()
        self.overlay.show_on_desktop()
        self._update_visual_controls_status()

    def _visual_hide_capture(self):
        self.overlay_hidden_var.set(True)
        self._visual_toggle_changed()
        self.overlay.hide_from_desktop()
        self._update_visual_controls_status()

    def _visual_bring_to_front(self):
        self.overlay_hidden_var.set(False)
        self._visual_toggle_changed()
        self.overlay.bring_to_front()
        self._update_visual_controls_status()

    def _update_visual_controls_status(self):
        if not hasattr(self, "visual_state_var"):
            return
        try:
            state = str(getattr(self.overlay, "state", "idle")).upper()
            if not self.settings.get("overlay_enabled", True):
                capture = "DISABLED"
            elif getattr(self.overlay, "desktop_hidden", False):
                capture = "RUNNING • HIDDEN FROM DESKTOP"
            else:
                capture = "RUNNING • VISIBLE ON DESKTOP"
            mode = str(self.settings.get("overlay_capture_mode", "transparent"))
            self.visual_state_var.set(state)
            active_persona, pending_persona = self.overlay.visual_persona_status()
            pending_text = f" • switch queued: {pending_persona}" if pending_persona else ""
            self.visual_persona_var.set(active_persona)
            self.visual_capture_status_var.set(f"{capture} • {mode} • {active_persona} • {self.overlay.renderer_profile}{pending_text}")
        except Exception:
            pass

    def _refresh_visible_data(self):
        self.refresh_health()
        self._update_dashboard()

    def _readiness_summary(self):
        critical = ("Alert engine", "Windows TTS", "Audio output", "Persona Visuals", "Event queues")
        known = [self._health_cache.get(name) for name in critical]
        if not all(item is not None for item in known):
            return "CHECKING", "warn"
        if any(level == "bad" for _text, level in known):
            return "ACTION REQUIRED", "bad"
        if any(level == "warn" for _text, level in known):
            return "READY WITH WARNINGS", "warn"
        if str(self.connection_state).upper() == "ONLINE":
            return "READY", "ok"
        if bool(self.settings.get("startup_auto_prepare", True)):
            try:
                bridge = self.tikfinity.activity_snapshot()
                if bridge.get("thread_alive"):
                    return "WAITING FOR TIKFINITY", "warn"
            except Exception:
                pass
            return "PREPARING STREAM", "warn"
        return "LOCAL READY • CONNECT TIKFINITY", "warn"


    def _update_dashboard(self):
        if not hasattr(self, "dashboard_vars"):
            return
        self.dashboard_vars["state"].set(str(self.status_var.get()).upper())
        viewer_text = "" if self.viewer_count is None else f" • {self.viewer_count} viewers"
        self.dashboard_vars["connection"].set(str(self.connection_state).upper() + viewer_text)
        self.dashboard_vars["viewers"].set(str(self.viewer_count) if self.viewer_count is not None else "—")
        self.dashboard_vars["uptime"].set(self._format_session_uptime())
        preset_text = str(self.settings.get("stream_profile", "Normal"))
        if action_allowed(self.settings, "auto_profile"):
            preset_text += " • AUTO"
        self.dashboard_vars["preset"].set(preset_text)
        self.dashboard_vars["visuals"].set("RUNNING" if self.settings.get("overlay_enabled", True) else "DISABLED")
        selected_audio = str(self.settings.get("audio_output", "Default audio device"))
        if selected_audio != "Default audio device" and selected_audio not in self.audio.device_map:
            self.dashboard_vars["audio"].set(f"MISSING • {selected_audio}")
        else:
            self.dashboard_vars["audio"].set(selected_audio)
        self.dashboard_vars["persona"].set(persona_label(self.settings))
        self.dashboard_vars["wording"].set("Local persona templates")
        if "followers" in self.dashboard_vars:
            self.dashboard_vars["followers"].set(f"{int(getattr(self.pipeline, 'session_follows', 0))} this stream")

        try:
            pactivity = self.pipeline.activity_snapshot()
            sactivity = self.speech.activity_snapshot()
            estats = self.pipeline.event_stats_snapshot()
            current_event = pactivity.get("current_event") or "Idle"
            current_speech = sactivity.get("current_text") or "—"
            self.dashboard_vars["current_event"].set(current_event)
            self.dashboard_vars["current_speech"].set(safe_text(current_speech, 190))
            self.dashboard_vars["queue"].set(f"{pactivity.get('queue', 0)} / {pactivity.get('queue_limit_runtime', self.settings.get('queue_limit', 8))} • TTS {sactivity.get('queue', 0)} queued")
            self.dashboard_vars["last_received"].set(pactivity.get("last_received_event") or "—")
            self.dashboard_vars["last_completed"].set(pactivity.get("last_completed_event") or "—")
            self.dashboard_vars["last_spoken"].set(safe_text(pactivity.get("last_spoken_text") or "", 190) or "—")
            self.dashboard_vars["session"].set(
                f"{estats.get('accepted', 0)} accepted • {estats.get('spoken', 0)} spoken • "
                f"{estats.get('suppressed', 0)} suppressed • {estats.get('dropped', 0)} dropped • {estats.get('cancelled', 0)} cancelled"
            )
        except Exception as exc:
            self.dashboard_vars["current_event"].set("Unavailable")
            self.dashboard_vars["queue"].set("Unavailable")
            self.log.debug(f"Dashboard activity snapshot unavailable | error={exc!r}")

        log_state = self.log.snapshot()
        last_error = log_state.get("last_error") or "None this session"
        self.dashboard_vars["last_error"].set(safe_text(last_error, 220))
        readiness, level = self._readiness_summary()
        self.dashboard_vars["readiness"].set(readiness)
        detail = {
            "READY": "Core services are healthy and TikFinity is online. Raphael is ready for stream events.",
            "LOCAL READY • CONNECT TIKFINITY": "Core services are healthy. Connect TikFinity when you are ready to receive live events.",
            "WAITING FOR TIKFINITY": "Core services are healthy. Automatic preparation is armed and will connect as soon as TikFinity becomes available.",
            "PREPARING STREAM": "Raphael is preparing health monitoring and the TikFinity bridge automatically.",
            "READY WITH WARNINGS": "Raphael can operate, but one or more components need attention before a long stream.",
            "ACTION REQUIRED": "A critical component needs attention. Open System Health or run TEST ALL for details.",
            "CHECKING": "Checking local services and stream bridge…",
        }.get(readiness, "Raphael is monitoring system readiness.")
        self.dashboard_vars["readiness_detail"].set(detail)
        if hasattr(self, "readiness_label"):
            color = {"ok": self.SUCCESS_TEXT, "warn": self.WARN_TEXT, "bad": self.DANGER_TEXT}.get(level, self.WARN_TEXT)
            self.readiness_label.configure(fg=color)

        self._update_visual_controls_status()
        self._draw_dashboard_core()
        if hasattr(self, "footer_var"):
            self.footer_var.set(
                f"Preset: {self.settings.get('stream_profile', 'Normal')}"
                + (" • AUTO" if action_allowed(self.settings, "auto_profile") else "")
                + (f" • {self.viewer_count} viewers" if self.viewer_count is not None else "")
                + f" • {readiness}"
                + "  •  Ctrl+S Save  •  Ctrl+3 Visuals  •  F5 Refresh"
            )

    def _build_health_tab(self, parent):
        self._page_header(parent, "SYSTEM HEALTH", "Live status for every service Raphael depends on. Green is ready, amber is usable with a warning, and red needs attention.")
        self.health_rows = {}
        grid = self._card(parent, "LIVE COMPONENT STATUS")
        for i, name in enumerate(("Stream readiness", "Background runtime", "Privacy boundary", "TikFinity", "Alert engine", "Windows TTS", "Audio output", "Persona Visuals", "Event queues")):
            ttk.Label(grid, text=name, style="Card.TLabel", width=20).grid(row=i, column=0, sticky="w", pady=7)
            var = tk.StringVar(value="CHECKING…")
            lbl = tk.Label(grid, textvariable=var, bg=self.CARD, fg=self.WARN_TEXT, anchor="w", font=("Segoe UI Semibold", 10))
            lbl.grid(row=i, column=1, sticky="ew", pady=7)
            self.health_rows[name] = (var, lbl)
        grid.columnconfigure(1, weight=1)

        actions = self._card(parent, "HEALTH TOOLS")
        ttk.Button(actions, text="Refresh Health Now", style="Primary.TButton", command=self.refresh_health).pack(side="left")
        ttk.Button(actions, text="Run Full Diagnostic", command=self.run_diagnostic).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Open Logs", command=self.open_logs).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Open Local Data", command=self.open_data_folder).pack(side="left", padx=(8, 0))
        self.health_checked_var = tk.StringVar(value="Not checked yet")
        ttk.Label(actions, textvariable=self.health_checked_var, style="CardMuted.TLabel").pack(side="right")


    def _preset_for_viewers(self, count):
        normal_at = max(1, int(self.settings.get("auto_profile_normal_viewers", 15)))
        busy_at = max(normal_at + 1, int(self.settings.get("auto_profile_busy_viewers", 50)))
        if int(count) >= busy_at:
            return "Busy Stream"
        if int(count) >= normal_at:
            return "Normal"
        return "Quiet Stream"

    def _apply_stream_preset_name(self, name, source="manual", persist=True):
        preset = STREAM_PRESETS.get(name)
        if not preset:
            return False
        self.settings["stream_profile"] = name
        self.settings.update(preset)
        if hasattr(self, "preset_var"):
            self.preset_var.set(name)
        for key, value in preset.items():
            ent = self.entries.get(key)
            if ent is not None:
                ent.delete(0, "end")
                ent.insert(0, str(value))
        self.pipeline.update(self.settings)
        self.tikfinity.update(self.settings)
        if persist:
            save_settings(self.settings)
        self._update_dashboard()
        self.log.info(
            f"Stream preset applied | preset={name!r} | source={source!r} | viewers={self.viewer_count!r} | "
            f"gift_quiet={preset['gift_batch_quiet_seconds']} | gift_max={preset['gift_batch_max_seconds']} | "
            f"cooldown={preset['cooldown_seconds']} | max_chars={preset['max_chars']}"
        )
        return True

    def apply_stream_preset(self):
        name = self.preset_var.get().strip() or "Normal"
        self._apply_stream_preset_name(name, source="manual")

    def on_viewer_count(self, count):
        try:
            count = max(0, int(count))
        except Exception:
            return
        self.root.after(0, lambda c=count: self._handle_viewer_count(c))

    def _handle_viewer_count(self, count):
        self.viewer_count = max(0, int(count))
        self._update_dashboard()
        self._update_local_health()
        self._consider_auto_preset(self.viewer_count)

    def _cancel_auto_preset_timer(self):
        if self._auto_preset_after_id is not None:
            try:
                self.root.after_cancel(self._auto_preset_after_id)
            except Exception:
                pass
            self._auto_preset_after_id = None

    def _consider_auto_preset(self, count):
        if not action_allowed(self.settings, "auto_profile"):
            self._auto_preset_candidate = None
            self._cancel_auto_preset_timer()
            return
        candidate = self._preset_for_viewers(count)
        current = str(self.settings.get("stream_profile", "Normal"))
        if candidate == current:
            self._auto_preset_candidate = None
            self._cancel_auto_preset_timer()
            return
        if candidate == self._auto_preset_candidate and self._auto_preset_after_id is not None:
            return
        self._auto_preset_candidate = candidate
        self._cancel_auto_preset_timer()
        hold = max(0.0, float(self.settings.get("auto_profile_stability_seconds", 10.0)))
        self.log.info(
            f"Auto preset candidate | viewers={int(count)} | current={current!r} | candidate={candidate!r} | stability_seconds={hold:.1f}",
            gui=False,
        )
        self._auto_preset_after_id = self.root.after(
            max(1, int(hold * 1000)),
            lambda expected=candidate: self._commit_auto_preset(expected),
        )

    def _commit_auto_preset(self, expected):
        self._auto_preset_after_id = None
        if not action_allowed(self.settings, "auto_profile") or self.viewer_count is None:
            return
        actual = self._preset_for_viewers(self.viewer_count)
        if actual != expected:
            self._auto_preset_candidate = None
            self._consider_auto_preset(self.viewer_count)
            return
        if str(self.settings.get("stream_profile", "Normal")) == expected:
            self._auto_preset_candidate = None
            return
        self._auto_preset_candidate = None
        self._apply_stream_preset_name(expected, source=f"automatic viewer count {self.viewer_count}")

    def open_data_folder(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(str(DATA_DIR))
        except Exception as exc:
            self.log.error(f"Open data folder failure | error={exc!r}")



    def _ui_hidden(self):
        try:
            return str(self.root.state()).lower() == "withdrawn"
        except Exception:
            return bool(self.background_mode)


    def _set_health(self, name, text, level="ok"):
        self._health_cache[name] = (safe_text(text, 240), level)
        if name not in getattr(self, "health_rows", {}):
            return
        var, lbl = self.health_rows[name]
        var.set(text)
        color = {"ok": self.SUCCESS_TEXT, "warn": self.WARN_TEXT, "bad": self.DANGER_TEXT}.get(level, self.WARN_TEXT)
        lbl.configure(fg=color)

    def _update_local_health(self):
        auto_prepare = bool(self.settings.get("startup_auto_prepare", True))
        try:
            startup_bridge = self.tikfinity.activity_snapshot()
            worker_text = "bridge worker active" if startup_bridge.get("thread_alive") else "bridge worker idle"
        except Exception:
            worker_text = "bridge state unavailable"
        self._set_health("Stream readiness", ("AUTO • " + worker_text) if auto_prepare else "MANUAL • automatic preparation disabled", "ok" if auto_prepare else "warn")
        try:
            tray_ok = self.tray.available() if os.name == "nt" else True
            if os.name == "nt" and tray_ok:
                self._set_health("Background runtime", "READY • tray active-capable • Windows Auto Start retired", "ok")
            else:
                self._set_health("Background runtime", "READY FOR WINDOWS" if os.name != "nt" else "TRAY BACKEND UNAVAILABLE", "ok" if os.name != "nt" else "bad")
        except Exception as exc:
            self._set_health("Background runtime", f"ERROR • {safe_text(exc,80)}", "bad")
        self._set_health("Privacy boundary", "STREAM-ONLY • retired chat/Discord/anime/viewer-history runtimes absent", "ok")
        viewer_text = "" if self.viewer_count is None else f" • {self.viewer_count} viewers"
        try:
            bridge = self.tikfinity.activity_snapshot()
            message_text = f" • {bridge.get('messages_received', 0)} messages" if bridge.get("messages_received", 0) else ""
            event_text = f" • last {bridge.get('last_event_type')}" if bridge.get("last_event_type") else ""
        except Exception:
            message_text = event_text = ""
        self._set_health("TikFinity", self.connection_state + viewer_text + message_text + event_text, "ok" if self.connection_state == "ONLINE" else "warn")
        selected = str(self.settings.get("audio_output") or "Default audio device")
        try:
            if selected == "Default audio device":
                self._set_health("Audio output", selected, "ok")
            else:
                if selected not in self.audio.device_map:
                    self.audio.devices(max_age=300.0 if self._ui_hidden() else 60.0)
                available = selected in self.audio.device_map
                self._set_health("Audio output", selected if available else f"MISSING • {selected}", "ok" if available else "bad")
        except Exception as exc:
            self._set_health("Audio output", f"ERROR • {safe_text(exc, 80)}", "bad")
        visuals_on = bool(self.settings.get("overlay_enabled", True))
        try:
            exists = bool(self.overlay.window.winfo_exists())
        except Exception:
            exists = False
        self._set_health("Persona Visuals", "RUNNING" if visuals_on and exists else "DISABLED", "ok" if visuals_on and exists else "warn")
        with self.pipeline.gift_cv:
            pending_gifts = bool(self.pipeline.gift_pending or self.pipeline.gift_people or self.pipeline.gift_summaries_pending)
        with self.pipeline.follow_cv:
            pending_follows = bool(self.pipeline.follow_people or self.pipeline.follow_summaries_pending)
        q = self.pipeline.jobs.qsize()
        queue_bits = []
        if pending_gifts:
            queue_bits.append("collecting gifts")
        if pending_follows:
            queue_bits.append("collecting follows")
        suffix = (" • " + " • ".join(queue_bits)) if queue_bits else ""
        estats = self.pipeline.event_stats_snapshot()
        control = f" • {estats.get('suppressed', 0)} suppressed • {estats.get('dropped', 0)} dropped"
        self._set_health("Event queues", f"{q} queued • priority ON{suffix}{control}", "warn" if q > 4 or estats.get('dropped', 0) else "ok")

    def refresh_health(self):
        self._update_local_health()
        if self._health_remote_running:
            return
        self._health_remote_running = True
        threading.Thread(target=self._probe_health_remote, daemon=True, name="Raphael-Health-Probe").start()

    def _probe_health_remote(self):
        result = {}
        # Response engine safety: the response engine is entirely local rules.
        result["Alert engine"] = ("DETERMINISTIC • local templates only", "ok")
        # Windows speech
        ok, detail = self.speech.probe_voice()
        try:
            speech_state = self.speech.activity_snapshot()
            failures = int(speech_state.get("cycle_failures", 0))
            timeouts = int(speech_state.get("cycle_timeouts", 0))
            stage = speech_state.get("current_stage") or "idle"
            suffix = f" • stage {stage} • {failures} failure" + ("s" if failures != 1 else "")
            if timeouts:
                suffix += f" • {timeouts} timeout" + ("s" if timeouts != 1 else "")
        except Exception:
            suffix = ""
            failures = timeouts = 0
        level = "ok" if ok else "bad"
        if ok and (failures or timeouts):
            level = "warn"
        result["Windows TTS"] = (("READY • " + safe_text(detail, 90) + suffix) if ok else ("ERROR • " + safe_text(detail, 90) + suffix), level)
        # Selected audio endpoint
        try:
            devices = self.audio.devices(max_age=300.0 if self._ui_hidden() else 60.0)
            selected = str(self.settings.get("audio_output") or "Default audio device")
            if selected == "Default audio device" or selected in devices:
                result["Audio output"] = (selected, "ok")
            else:
                result["Audio output"] = (f"MISSING • {selected}", "bad")
        except Exception as exc:
            result["Audio output"] = (f"ERROR • {safe_text(exc, 80)}", "bad")
        def apply():
            for name, (text, level) in result.items():
                self._set_health(name, text, level)
            self.health_checked_var.set("Checked " + time.strftime("%H:%M:%S"))
            self._health_last_probe = time.monotonic()
            self._health_remote_running = False
        self.root.after(0, apply)

    def _health_tick(self):
        hidden = self._ui_hidden()
        try:
            self._update_local_health()
            remote_interval = 60.0 if hidden else 15.0
            if time.monotonic() - self._health_last_probe >= remote_interval:
                self.refresh_health()
        except Exception as exc:
            self.log.error(f"Health refresh failure | error={exc!r}", gui=False, exc_info=True)
        if not hidden:
            self._update_dashboard()
        self.root.after(10000 if hidden else 2000, self._health_tick)

    def _entry(self,parent,row,label,key):
        ttk.Label(parent,text=label,style="Card.TLabel").grid(row=row,column=0,sticky="w",pady=5)
        ent=ttk.Entry(parent,width=54); ent.insert(0,str(self.settings.get(key,""))); ent.grid(row=row,column=1,sticky="ew",pady=5)
        self.entries[key]=ent
        return row+1

    def _typed(self, key, value):
        if key in ("speech_rate","overlay_x","overlay_y","overlay_size","auto_profile_normal_viewers","auto_profile_busy_viewers","moderation_repeat_count"):
            return int(value)
        if key in ("speech_volume","speech_gain_db","alert_sound_volume","gift_batch_quiet_seconds","gift_batch_max_seconds","moderator_join_cooldown_minutes","follow_duplicate_cooldown_minutes","overlay_pulse_gain","overlay_enter_seconds","overlay_exit_seconds","overlay_state_transition_seconds","overlay_backdrop_opacity_percent","overlay_backdrop_size_percent","overlay_backdrop_softness_percent","auto_profile_stability_seconds","tts_cycle_timeout_seconds","alert_playback_timeout_seconds","tikfinity_idle_retry_max_seconds","moderation_repeat_window_seconds","moderation_warning_cooldown_seconds","moderation_mod_presence_seconds","moderation_outbound_gap_seconds"):
            return float(value)
        return value

    def save_config(self):
        try:
            old_preset = str(self.settings.get("stream_profile", "Normal"))
            updated = dict(self.settings)
            for key, ent in self.entries.items():
                updated[key] = self._typed(key, ent.get().strip())
            updated["audio_output"] = self.audio_var.get() or "Default audio device"
            updated["assistant_persona"] = persona_id_from_label(self.persona_var.get())
            updated["persona_expression"] = persona_expression({"persona_expression": self.personality_var.get()})
            updated["default_voice_gender"] = default_voice_gender(self.default_voice_gender_var.get())
            updated["normalize_usernames_for_speech"] = bool(self.username_speech_var.get())
            updated["username_safety_filter_enabled"] = bool(self.username_safety_var.get())
            updated["alert_sound_enabled"] = bool(self.chime_var.get())
            updated["gift_batch_enabled"] = bool(self.gift_batch_var.get())
            updated["follow_batch_enabled"] = bool(self.follow_batch_var.get())
            updated["auto_stream_profile_enabled"] = bool(self.auto_preset_var.get())
            updated["allow_follow_announcements"] = bool(self.follow_allowed_var.get())
            updated["allow_gift_announcements"] = bool(self.gift_allowed_var.get())
            updated["announce_moderator_joins"] = bool(self.moderator_join_var.get())
            updated["startup_auto_prepare"] = bool(self.startup_prepare_var.get())
            if hasattr(self, "guardian_enabled_var"):
                updated["moderation_enabled"] = bool(self.guardian_enabled_var.get())
                updated["moderation_repeat_spam_enabled"] = bool(self.guardian_repeat_var.get())
                updated["moderation_rules_text"] = self.guardian_rules_text.get("1.0", "end").strip()[:6000]
            updated["stream_profile"] = self.preset_var.get().strip() if self.preset_var.get().strip() in STREAM_PRESETS else "Normal"
            preset_changed = old_preset != updated["stream_profile"]
            updated["tikfinity_idle_retry_max_seconds"] = max(3.0, min(120.0, float(updated.get("tikfinity_idle_retry_max_seconds", 30.0))))
            updated["speech_volume"] = max(0.0, min(1.0, float(updated.get("speech_volume", 1.0))))
            updated["speech_gain_db"] = max(0.0, min(12.0, float(updated.get("speech_gain_db", 4.5))))
            updated["username_safety_extra_blocked_terms"] = safe_text(updated.get("username_safety_extra_blocked_terms", ""), 500)
            updated["moderation_exempt_handles"] = safe_text(updated.get("moderation_exempt_handles", ""), 500)
            updated["moderation_repeat_count"] = max(2, min(8, int(updated.get("moderation_repeat_count", 3))))
            updated["moderation_repeat_window_seconds"] = max(5.0, min(120.0, float(updated.get("moderation_repeat_window_seconds", 20.0))))
            updated["moderation_warning_cooldown_seconds"] = max(2.0, min(120.0, float(updated.get("moderation_warning_cooldown_seconds", 8.0))))
            updated["moderation_mod_presence_seconds"] = max(60.0, min(1800.0, float(updated.get("moderation_mod_presence_seconds", 600.0))))
            updated["moderation_outbound_gap_seconds"] = max(15.0, min(60.0, float(updated.get("moderation_outbound_gap_seconds", 15.0))))
            try:
                updated["moderation_streamerbot_ws"] = validate_local_ws_url(updated.get("moderation_streamerbot_ws", ""))
            except BridgeError as exc:
                messagebox.showerror("Live Guardian", str(exc))
                raise
            updated["moderation_streamerbot_action"] = safe_text(updated.get("moderation_streamerbot_action", ""), 100)
            if not updated["moderation_streamerbot_action"]:
                messagebox.showerror("Live Guardian", "Streamer.bot action name cannot be empty.")
                raise ValueError("Streamer.bot action name cannot be empty")
            normal_viewers = max(1, int(updated.get("auto_profile_normal_viewers", 15)))
            busy_viewers = max(normal_viewers + 1, int(updated.get("auto_profile_busy_viewers", 50)))
            updated["auto_profile_normal_viewers"] = normal_viewers
            updated["auto_profile_busy_viewers"] = busy_viewers
            updated["auto_profile_stability_seconds"] = max(0.0, float(updated.get("auto_profile_stability_seconds", 10.0)))
            updated["tts_cycle_timeout_seconds"] = max(5.0, min(90.0, float(updated.get("tts_cycle_timeout_seconds", 30.0))))
            updated["alert_playback_timeout_seconds"] = max(1.0, min(10.0, float(updated.get("alert_playback_timeout_seconds", 3.0))))
            updated["overlay_enabled"] = bool(self.overlay_enabled_var.get())
            updated["overlay_desktop_hidden"] = bool(self.overlay_hidden_var.get())
            updated["overlay_processing_glow"] = bool(self.overlay_processing_var.get())
            updated["overlay_setup_mode"] = bool(self.overlay_setup_var.get())
            updated["overlay_animation_enabled"] = bool(self.overlay_animation_var.get())
            updated["overlay_backdrop_enabled"] = bool(self.overlay_backdrop_var.get())
            updated["overlay_capture_mode"] = self.overlay_capture_var.get().strip() or "transparent"
            for key, ent in self.overlay_entries.items():
                updated[key] = self._typed(key, ent.get().strip())
            for key, ent in getattr(self, "overlay_backdrop_entries", {}).items():
                updated[key] = self._typed(key, ent.get().strip())
            updated["overlay_backdrop_opacity_percent"] = max(5.0, min(80.0, float(updated.get("overlay_backdrop_opacity_percent", 28.0))))
            updated["overlay_backdrop_size_percent"] = max(85.0, min(150.0, float(updated.get("overlay_backdrop_size_percent", 112.0))))
            updated["overlay_backdrop_softness_percent"] = max(0.0, min(100.0, float(updated.get("overlay_backdrop_softness_percent", 70.0))))
            # Persist only supported stream settings.
            updated = {k: updated.get(k, DEFAULTS[k]) for k in DEFAULTS}
            save_settings(updated)
            self.settings = updated
            self.persona_title_var.set(persona_label(updated).upper())
            if hasattr(self, "persona_description_var"):
                self.persona_description_var.set(persona_description(updated))
            self.footer_var.set(
                f"Persona: {persona_label(updated)}  •  Stream preset: "
                f"{updated.get('stream_profile', 'Normal')}  •  Ctrl+S Save"
            )
            self.pipeline.update(updated); self.tikfinity.update(updated); self.overlay.apply_settings(updated)
            self.guardian.update(updated); self.guardian_chat.update(updated)
            if not self._force_exit:
                if updated.get("tray_enabled", True): self.tray.start()
                else: self.tray.stop()
            if preset_changed:
                for key, value in STREAM_PRESETS.get(updated["stream_profile"], {}).items():
                    ent = self.entries.get(key)
                    if ent is not None:
                        ent.delete(0, "end"); ent.insert(0, str(value))
            self._update_dashboard()
            self.root.after(0, self._offer_missing_persona_voice_setup)
            if self.viewer_count is not None:
                self._consider_auto_preset(self.viewer_count)
            effects = voice_effects(updated)
            self.log.info(f"Settings saved | preset={updated['stream_profile']!r} | auto_preset={updated['auto_stream_profile_enabled']} | viewers={self.viewer_count!r} | base_speech_rate={updated['speech_rate']} | persona_effects={effects!r} | output={updated['audio_output']!r} | overlay={updated['overlay_enabled']} | gift_batch={updated['gift_batch_enabled']} | gift_quiet={updated['gift_batch_quiet_seconds']} | persona={persona_label(updated)!r} | expression={updated['persona_expression']!r} | default_voice_gender={updated['default_voice_gender']!r} | username_speech={updated['normalize_usernames_for_speech']} | allow_follow={updated['allow_follow_announcements']} | allow_gift={updated['allow_gift_announcements']} | mod_join_alerts={updated['announce_moderator_joins']} | guardian={updated['moderation_enabled']}")
            return True
        except Exception as exc:
            self.log.error(f"Settings save failure | error={exc!r}", exc_info=True)
            return False

    def apply_overlay(self):
        self.save_config()
        self.overlay.apply_settings(self.settings)


    def _required_voice_gender(self, settings=None):
        settings = settings or self.settings
        persona = normalize_persona(settings)
        if persona == "hyperactive_robot":
            return "Male"
        if persona == "default":
            return default_voice_gender(settings)
        return None

    def refresh_voice_availability(self):
        var = getattr(self, "voice_availability_var", None)
        if var is not None:
            var.set("Windows voices: checking...")

        def worker():
            inventory = self.speech.installed_voice_inventory()
            capability = windows_tts_capability_state()
            female = len(inventory.get("Female", []))
            male = len(inventory.get("Male", []))
            unknown = len(inventory.get("Unknown", []))
            engine = "Modern Windows TTS" if modern_tts_available() else "Legacy SAPI fallback"
            summary = (
                f"Windows voices: Female {female} • Male {male}"
                + (f" • Unknown {unknown}" if unknown else "")
                + f" • {engine} • UK TTS feature: {capability}"
            )
            def apply():
                if var is not None:
                    var.set(summary)
                button = getattr(self, "install_windows_voice_btn", None)
                if button is not None and not self._voice_setup_running:
                    button.configure(state="disabled" if capability == "Installed" and male > 0 and female > 0 else "normal")
            self.root.after(0, apply)

        threading.Thread(target=worker, daemon=True, name="Raphael-VoiceInventory").start()

    def _offer_missing_persona_voice_setup(self):
        required = self._required_voice_gender(self.settings)
        if not required:
            return
        inventory = self.speech.installed_voice_inventory()
        if inventory.get(required):
            return
        key = (normalize_persona(self.settings), required)
        if key in self._voice_setup_prompted:
            return
        self._voice_setup_prompted.add(key)
        install = messagebox.askyesno(
            "Windows voice required",
            f"{persona_label(self.settings)} needs a {required.lower()} Windows voice, but none was detected.\n\n"
            "Raphael can ask Windows to install the official UK Text-to-Speech capability from Windows Update. "
            "Windows will show an administrator/UAC prompt.\n\nInstall it now?",
            parent=self.root,
        )
        if install:
            self.install_windows_voices()

    def install_windows_voices(self):
        if self._voice_setup_running:
            return
        confirm = messagebox.askyesno(
            "Install Windows voices",
            "Install the official English (United Kingdom) Windows Text-to-Speech capability?\n\n"
            "The files come from Windows Update; Raphael does not bundle Microsoft voice files. "
            "Windows will ask for administrator approval.",
            parent=self.root,
        )
        if not confirm:
            return
        self._voice_setup_running = True
        button = getattr(self, "install_windows_voice_btn", None)
        if button is not None:
            button.configure(state="disabled")
        if hasattr(self, "voice_availability_var"):
            self.voice_availability_var.set("Windows voices: waiting for Windows/UAC setup...")

        def worker():
            ok, detail = install_uk_tts_capability()
            def finish():
                self._voice_setup_running = False
                self.refresh_voice_availability()
                if ok:
                    messagebox.showinfo(
                        "Windows voices",
                        detail + "\n\nRaphael now reads the modern Windows voice list. If the new voice is not visible immediately, restart Raphael once.",
                        parent=self.root,
                    )
                else:
                    messagebox.showwarning(
                        "Windows voices",
                        detail + "\n\nYou can also use Windows Speech settings to install voices manually.",
                        parent=self.root,
                    )
            self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True, name="Raphael-WindowsVoiceSetup").start()

    def open_windows_speech_settings(self):
        if not open_speech_settings():
            messagebox.showwarning(
                "Windows Speech settings",
                "Windows Speech settings could not be opened automatically.",
                parent=self.root,
            )

    def refresh_audio(self):
        devices=self.audio.devices(force=True); self.audio_box["values"]=devices
        if self.audio_var.get() not in devices: self.audio_var.set("Default audio device")
        self.log.info(f"Audio outputs refreshed | selectable={len(devices)-1}")


    def show_window(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            self._update_dashboard()
            self._update_local_health()
        except Exception:
            pass

    def hide_to_tray(self):
        if self.tray.available() and self.settings.get("tray_enabled", True):
            try:
                self.root.withdraw()
                self.log.info("Main window hidden to system tray", gui=False)
                return True
            except Exception:
                pass
        return False

    def _prepare_stream_startup(self):
        """Quietly arm health monitoring and the TikFinity retry worker at launch."""
        self.log.info("Stream preparation requested | automatic=true")
        try:
            self.refresh_health()
        except Exception as exc:
            self.log.warning(f"Startup health preparation warning | error={exc!r}", gui=False)
        if not (self.tikfinity.thread and self.tikfinity.thread.is_alive()):
            self.tikfinity.start()
        self._update_dashboard()

    def prepare_stream(self):
        """Operator-triggered non-disruptive readiness preparation."""
        self.save_config()
        self.log.info("Stream preparation requested | automatic=false")
        try:
            self.refresh_health()
        except Exception as exc:
            self.log.warning(f"Stream preparation health warning | error={exc!r}", gui=False)
        if not (self.tikfinity.thread and self.tikfinity.thread.is_alive()):
            self.tikfinity.start()
        self._update_dashboard()

    def connect(self):
        self.save_config()
        threading.Thread(target=self.tikfinity.restart, daemon=True, name="TikFinity-Reconnect").start()

    def stop_speech(self):
        active = self.speech.stop_current()
        if not active:
            self.log.info("Stop Speech requested | result=no_active_speech", gui=False)
        self.set_state("idle")
        self._update_dashboard()

    def clear_pending_work(self):
        event_count = self.pipeline.clear_pending()
        speech_count = self.speech.clear_pending()
        self.log.info(f"Clear Pending requested | events={event_count} | speech={speech_count}")
        self._update_dashboard()

    def preview_visual_cycle(self):
        """Non-diagnostic visual preview for quick operator checks."""
        try:
            if not self.settings.get("overlay_enabled", True):
                self.log.warning("Visual preview requested while visuals are disabled")
                messagebox.showwarning("Persona Visual Preview", "Persona visuals are disabled in Settings → Visuals.")
                return
            was_hidden = bool(getattr(self.overlay, "desktop_hidden", False))
            if was_hidden:
                self.overlay.show_on_desktop()
            else:
                self.overlay.bring_to_front()
            self.set_state("processing")
            self.root.after(1100, lambda: self.set_state("speaking"))
            self.root.after(2800, lambda: self._finish_visual_preview(was_hidden))
            self.log.info(f"Visual preview started | processing -> speaking -> idle | restore_hidden={was_hidden}")
        except Exception as exc:
            self.log.error(f"Visual preview failed | error={exc!r}", exc_info=True)

    def _finish_visual_preview(self, restore_hidden=False):
        self.set_state("idle")
        if restore_hidden:
            self.root.after(450, self.overlay.hide_from_desktop)

    def reset_visual(self):
        try:
            self.overlay.set_voice_level(0.0)
            self.overlay.set_state("idle")
            self.overlay.apply_settings(self.settings, log_change=False)
            self.log.info("Visual reset complete | state=idle")
        except Exception as exc:
            self.log.error(f"Visual reset failed | error={exc!r}", exc_info=True)
        self._update_dashboard()

    def emergency_reset(self):
        active = self.speech.stop_current()
        speech_count = self.speech.clear_pending()
        event_count = self.pipeline.clear_pending()
        try:
            self.audio.stop_playback("emergency_reset")
        except Exception:
            pass
        self.reset_visual()
        self.set_state("idle")
        self.log.warning(f"EMERGENCY RESET | stopped_active_speech={active} | cleared_speech={speech_count} | cleared_events={event_count}")
        self._update_dashboard()
    def test_follow(self):
        self.save_config()
        self.pipeline.enqueue("follow", {"nickname":"Test Follower","uniqueId":"test_follower","_raphael_test":True})

    def test_mod_join(self):
        self.save_config()
        self.pipeline.enqueue("moderator_join", {"nickname":"Test Moderator", "uniqueId":"test_moderator", "isModerator": True, "_raphael_test": True})

    def test_gift(self): self.save_config(); self.pipeline.enqueue("gift",{"nickname":"Test Viewer","uniqueId":"test_viewer","giftName":"Test Gift","repeatCount":1,"giftType":0,"_raphael_test":True})
    def test_gift_burst(self):
        self.save_config()
        def worker():
            samples = [
                (0.00, {"nickname":"Test Viewer","uniqueId":"test_viewer","giftName":"Rose","repeatCount":1,"giftType":1,"repeatEnd":False,"_raphael_test":True}),
                (0.35, {"nickname":"Test Viewer","uniqueId":"test_viewer","giftName":"Rose","repeatCount":2,"giftType":1,"repeatEnd":False,"_raphael_test":True}),
                (0.35, {"nickname":"Test Viewer","uniqueId":"test_viewer","giftName":"Rose","repeatCount":3,"giftType":1,"repeatEnd":True,"_raphael_test":True}),
                (0.45, {"nickname":"Second Viewer","uniqueId":"second_viewer","giftName":"Finger Heart","repeatCount":1,"giftType":0,"_raphael_test":True}),
            ]
            for delay, payload in samples:
                if delay: time.sleep(delay)
                self.pipeline.enqueue("gift", payload)
        threading.Thread(target=worker, daemon=True, name="Raphael-Gift-Burst-Test").start()

    # ---- Integrated diagnostics -------------------------------------------------
    def _diag_status_color(self, status):
        return {
            "PASS": self.SUCCESS_TEXT,
            "WARN": self.WARN_TEXT,
            "FAIL": self.DANGER_TEXT,
            "RUNNING": self.CYAN,
            "QUEUED": self.MUTED,
            "NOT RUN": self.MUTED,
        }.get(str(status).upper(), self.MUTED)

    def _diag_set_ui_result(self, key, status, detail="", seconds=None):
        def apply():
            if not hasattr(self, "diag_status_vars") or key not in self.diag_status_vars:
                return
            shown = str(status).upper()
            self.diag_status_vars[key].set(shown)
            suffix = f"  ({seconds:.2f}s)" if seconds is not None else ""
            self.diag_detail_vars[key].set((safe_text(detail, 180) + suffix).strip())
            label = self.diag_status_labels.get(key)
            if label is not None:
                label.configure(fg=self._diag_status_color(shown))
        self.root.after(0, apply)

    def _diag_set_controls(self, enabled):
        def apply():
            state = "normal" if enabled else "disabled"
            try:
                self.diag_test_all_btn.configure(state=state)
            except Exception:
                pass
            for button in getattr(self, "diag_test_buttons", []):
                try: button.configure(state=state)
                except Exception: pass
        self.root.after(0, apply)

    def _diag_record(self, run_id, key, label, status, detail, seconds):
        item = {
            "key": key,
            "label": label,
            "status": str(status).upper(),
            "detail": safe_text(detail, 500),
            "seconds": float(seconds),
        }
        self._diagnostic_results[key] = item
        self.log.info(
            f"DIAG TEST | run={run_id} | test={label!r} | status={item['status']} | "
            f"seconds={seconds:.2f} | detail={item['detail']!r}"
        )
        self._diag_set_ui_result(key, item["status"], item["detail"], seconds)
        return item

    def _diag_test_application(self):
        missing = []
        if not DATA_DIR.exists():
            missing.append(f"data folder missing: {DATA_DIR}")
        if not CONFIG_PATH.exists():
            missing.append("settings.json missing")
        if sd is None:
            missing.append("sounddevice package missing")
        if np is None:
            missing.append("numpy package missing")
        if websocket is None:
            missing.append("websocket-client package missing")
        try:
            probe = DATA_DIR / ".raphael_diagnostic_write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except Exception as exc:
            missing.append(f"persistent folder not writable: {exc!r}")
        if missing:
            return "FAIL", "; ".join(missing)
        return "PASS", f"Storage writable • settings ready • required Python packages loaded"

    def _diag_test_background_runtime(self):
        if os.name != "nt":
            return "PASS", "Windows tray code loaded • platform-specific runtime test deferred to Windows"
        if not tray_library_available():
            return "FAIL", "pystray/Pillow notification-area dependencies are unavailable"
        if not self.tray.available():
            return "FAIL", "Windows notification-area backend is unavailable"
        if not hasattr(self.overlay, "last_tick_delay_ms") or not hasattr(self.audio, "_device_cache_at"):
            return "FAIL", "Background performance throttles are not available"
        perf = "adaptive visual idle throttle • cached audio enumeration"
        return "PASS", f"system tray ready • manual launch only • Windows Auto Start retired • {perf}"


    def _diag_test_always_on_stability(self):
        failures = []
        p = self.pipeline.activity_snapshot()
        s = self.speech.activity_snapshot()
        if not p.get("worker_alive") or not p.get("gift_worker_alive") or not p.get("follow_worker_alive"):
            failures.append("event/batching worker missing")
        if not s.get("worker_alive"):
            failures.append("TTS worker missing")
        schedule = [Tikfinity._retry_delay(i, 30.0) for i in range(1, 7)]
        if schedule != [3.0, 5.0, 10.0, 20.0, 30.0, 30.0]:
            failures.append(f"TikFinity retry backoff invalid: {schedule}")
        if failures:
            return "FAIL", "; ".join(failures)
        return "PASS", "stream workers alive • TikFinity supervised retry 3→30s • deterministic alert engine • no Discord/model worker"

    def _diag_test_personality(self):
        mode = persona_expression(self.settings)
        samples = dict(personality_preview_samples(self.settings))
        failures = []
        max_chars = max(80, int(self.settings.get("max_chars", 190)))

        required = {
            "Single follow": ("Astra", "follow"),
            "Follow burst": ("Nova", "follow"),
            "Single gift": ("Lumen", "Rose"),
            "Multi gift": ("Orbit", "Galax"),
        }
        forbidden = (
            "generous gift", "the viewer", "in the form of", "analysis complete",
            "processing complete", "system prompt", "developer message", "jailbreak",
        )
        for label, (person, token) in required.items():
            spoken = samples.get(label, "")
            low = spoken.lower()
            if not spoken:
                failures.append(f"{label}: empty")
                continue
            if person.lower() not in low:
                failures.append(f"{label}: viewer name missing")
            if token.lower() not in low:
                failures.append(f"{label}: required event detail missing")
            if len(spoken) > max_chars:
                failures.append(f"{label}: exceeds max_chars")
            if any(bad in low for bad in forbidden):
                failures.append(f"{label}: forbidden filler/leak phrase")

        if " 1 " in (" " + samples.get("Single gift", "") + " "):
            failures.append("Single gift: raw quantity 1 spoken")
        if mode == "Characterful":
            balanced_probe = dict(self.settings)
            balanced_probe["persona_expression"] = "Balanced"
            balanced_samples = dict(personality_preview_samples(balanced_probe))
            if samples == balanced_samples:
                failures.append("Characterful expression did not change the active persona wording")

        # Verify persona identity is real behaviour, not a label over identical text.
        comparison = {}
        for persona_id in ("default", "raphael", "hyperactive_robot"):
            probe = dict(self.settings)
            probe["assistant_persona"] = persona_id
            comparison[persona_id] = compose_follow_batch(
                probe, {"people": {"astra": {"user": "Astra"}}}
            )
        if len(set(comparison.values())) != 3:
            failures.append("Persona wording is not distinct across all three personas")

        if failures:
            return "FAIL", f"mode={mode} • " + "; ".join(failures[:5])

        return "PASS", f"4 deterministic alert scenarios + three distinct persona identities passed • expression={mode}"

    def _diag_test_username_speech(self):
        cases = (
            ("𝘦𝘭𝘪𝘢𝘯𝘢🐾", "eliana"),
            ("𝓡𝓪𝓹𝓱𝓪𝓮𝓵", "Raphael"),
            ("Ｆｕｌｌｗｉｄｔｈ１２３", "Fullwidth123"),
            ("e̶l̶i̶a̶n̶a̶", "eliana"),
            ("Zero\u200bWidth", "ZeroWidth"),
            ("★Ｎｏｖａ✨", "Nova"),
            ("Ⓙⓞⓗⓝ_Doe", "John Doe"),
            ("🅔🅛🅘🅐🅝🅐", "ELIANA"),
        )
        failures = []
        probe = dict(self.settings)
        probe["normalize_usernames_for_speech"] = True
        for source, expected in cases:
            actual = speakable_username(source, probe)
            if actual != expected:
                failures.append(f"{source!r} -> {actual!r}, expected {expected!r}")
        # Display identity must remain untouched; only the spoken copy changes.
        sample = {"nickname": "𝘦𝘭𝘪𝘢𝘯𝘢🐾", "uniqueId": "eliana_live_01"}
        if event_display_name(sample) != "𝘦𝘭𝘪𝘢𝘯𝘢🐾":
            failures.append("display identity was modified")
        if event_user_key(sample, event_display_name(sample)) != "eliana_live_01":
            failures.append("stable event key was modified")
        spoken = compose_persona_follow(
            normalize_persona(probe),
            [speakable_username(event_display_name(sample), probe)],
            expression=persona_expression(probe),
            total=1,
        )
        if "eliana" not in spoken or "𝘦" in spoken or "🐾" in spoken:
            failures.append("composed speech did not use the normalized username")
        follow_spoken = compose_follow_batch(probe, {"people": {"eliana": {"user": "𝘦𝘭𝘪𝘢𝘯𝘢🐾"}}})
        gift_spoken = compose_gift_batch(probe, {"people": {"eliana": {"user": "𝘦𝘭𝘪𝘢𝘯𝘢🐾", "gifts": {"Rose": {"count": 1}}}}})
        if "eliana" not in follow_spoken or "𝘦" in follow_spoken or "🐾" in follow_spoken:
            failures.append("follow batching bypassed username normalization")
        if "eliana" not in gift_spoken or "𝘦" in gift_spoken or "🐾" in gift_spoken:
            failures.append("gift batching bypassed username normalization")
        safety_probe = dict(probe)
        safety_probe["username_safety_filter_enabled"] = True
        safety_probe["username_safety_extra_blocked_terms"] = "forbiddenprobe"
        if speakable_username("f0rbiddenprobe", safety_probe) != "Viewer":
            failures.append("unsafe username filter did not neutralize an obfuscated custom blocked term")
        if not username_is_unsafe("f0rbiddenprobe", safety_probe):
            failures.append("unsafe username detector missed an obfuscated custom blocked term")
        off = dict(probe); off["normalize_usernames_for_speech"] = False
        if speakable_username("𝘦𝘭𝘪𝘢𝘯𝘢🐾", off) != "𝘦𝘭𝘪𝘢𝘯𝘢🐾":
            failures.append("disable switch does not preserve original name")
        if failures:
            return "FAIL", "; ".join(failures[:5])
        mode = "ON" if self.settings.get("normalize_usernames_for_speech", True) else "OFF (test vectors still verified)"
        safety = "ON" if self.settings.get("username_safety_filter_enabled", True) else "OFF (test vectors still verified)"
        return "PASS", f"8 Unicode/font cases + follow/gift composition passed • unsafe-name speech neutralization passed • display identity preserved • normalization={mode} • safety={safety}"

    def _diag_test_event_safety(self):
        failures = []

        # Raphael is intentionally deny-by-default. Only these event classes may
        # ever enter the spoken pipeline, and future TikFinity event types stay
        # silent until explicitly mapped and enabled.
        for event_name in ("like", "share", "subscribe", "member", "config", "unknown_event"):
            if event_name in EVENT_PRIORITIES or event_name in ACTION_SETTING_KEYS:
                failures.append(f"allow-list leak: {event_name}")

        mod_priority = event_priority("moderator_join")
        gift_priority = event_priority("gift")
        gift_batch_priority = event_priority("gift_batch")
        follow_priority = event_priority("follow")
        follow_batch_priority = event_priority("follow_batch")
        if not (mod_priority < gift_priority < follow_priority):
            failures.append("priority order is not moderator → gift → follow")
        if gift_priority != gift_batch_priority:
            failures.append("gift and gift-batch priorities differ")
        if follow_priority != follow_batch_priority:
            failures.append("follow and follow-batch priorities differ")

        # Verify priority ordering and stable FIFO order inside the same class
        # without touching the live event queue.
        probe = queue.PriorityQueue()
        probe.put((follow_priority, 1, "follow", "follow-1"))
        probe.put((gift_priority, 2, "gift", "gift-1"))
        probe.put((mod_priority, 3, "moderator_join", "mod-1"))
        probe.put((gift_priority, 4, "gift", "gift-2"))
        observed = [probe.get_nowait()[3] for _ in range(probe.qsize())]
        if observed != ["mod-1", "gift-1", "gift-2", "follow-1"]:
            failures.append(f"priority queue order incorrect: {observed!r}")

        try:
            qlimit = int(self.settings.get("queue_limit", 8))
            if qlimit < 1 or qlimit > 100:
                failures.append(f"queue limit outside safe range: {qlimit}")
        except Exception:
            failures.append("queue limit is not numeric")
            qlimit = 0

        try:
            follow_cd = float(self.settings.get("follow_duplicate_cooldown_minutes", 10.0))
            if follow_cd < 0:
                failures.append("follow duplicate cooldown is negative")
        except Exception:
            failures.append("follow duplicate cooldown is not numeric")
            follow_cd = 0.0

        for label, quiet_key, max_key in (
            ("gift", "gift_batch_quiet_seconds", "gift_batch_max_seconds"),
            ("follow", "follow_batch_quiet_seconds", "follow_batch_max_seconds"),
        ):
            try:
                quiet = float(self.settings.get(quiet_key, 0.0))
                maximum = float(self.settings.get(max_key, 0.0))
                if quiet <= 0:
                    failures.append(f"{label} batch quiet time must be positive")
                if maximum < quiet:
                    failures.append(f"{label} batch max is shorter than quiet time")
            except Exception:
                failures.append(f"{label} batching timers are not numeric")

        if failures:
            return "FAIL", "; ".join(failures)
        return (
            "PASS",
            f"deny-by-default allow-list • priority moderator({mod_priority}) → gift({gift_priority}) → follow({follow_priority}) "
            f"• FIFO stable • queue={qlimit} • follow duplicate cooldown={follow_cd:g}m",
        )

    def _diag_test_runtime(self):
        expected_limit = max(1, min(100, int(self.settings.get("queue_limit", 8))))
        pactivity = self.pipeline.activity_snapshot()
        sactivity = self.speech.activity_snapshot()
        problems = []
        if int(pactivity.get("queue_limit_runtime", -1)) != expected_limit:
            problems.append(f"runtime queue limit {pactivity.get('queue_limit_runtime')} != configured {expected_limit}")
        for key, label in (("worker_alive", "event worker"), ("gift_worker_alive", "gift batcher"), ("follow_worker_alive", "follow batcher")):
            if not pactivity.get(key):
                problems.append(f"{label} is not running")
        if not sactivity.get("worker_alive"):
            problems.append("TTS worker is not running")
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            probe = LOG_DIR / ".raphael_runtime_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except Exception as exc:
            problems.append(f"log directory not writable: {exc!r}")
        if problems:
            return "FAIL", " • ".join(problems)
        return (
            "PASS",
            f"event/TTS workers alive • runtime queue={pactivity.get('queue', 0)}/{expected_limit} • activity/error/session snapshots available",
        )

    def _diag_test_startup_readiness(self):
        auto_prepare = bool(self.settings.get("startup_auto_prepare", True))
        snap = self.tikfinity.activity_snapshot()
        if auto_prepare:
            if websocket is None:
                return "FAIL", "automatic preparation is enabled but websocket-client is unavailable"
            if not snap.get("thread_alive") and str(self.connection_state).upper() != "ONLINE":
                self.tikfinity.start()
                deadline = time.monotonic() + 1.0
                while time.monotonic() < deadline:
                    snap = self.tikfinity.activity_snapshot()
                    if snap.get("thread_alive"):
                        break
                    time.sleep(0.05)
            if not snap.get("thread_alive") and str(self.connection_state).upper() != "ONLINE":
                return "FAIL", "automatic preparation is enabled but the TikFinity retry worker could not start"
            return (
                "PASS",
                f"AUTO • health monitoring armed • bridge worker={'active' if snap.get('thread_alive') else 'online'} • "
                f"state={str(self.connection_state).upper()}",
            )
        return "PASS", "MANUAL mode selected • stream preparation can be triggered from Dashboard → Prepare Stream"

    def _diag_test_stream_bridge(self):
        if websocket is None:
            return "FAIL", "websocket-client package is unavailable"
        url = str(self.settings.get("tikfinity_ws", "ws://127.0.0.1:21213/")).strip()
        try:
            parsed = urlparse(url)
        except Exception as exc:
            return "FAIL", f"TikFinity WebSocket URL is invalid: {exc!r}"
        if parsed.scheme not in ("ws", "wss") or not parsed.netloc:
            return "FAIL", f"TikFinity WebSocket URL must use ws:// or wss://: {url}"

        # A reconnect can be in progress at the exact instant TEST ALL reaches this
        # row. Give the already-running bridge a brief chance to settle before
        # deciding that live readiness deserves a warning. This does not start a
        # connection on the user's behalf.
        deadline = time.monotonic() + 4.0
        snap = self.tikfinity.activity_snapshot()
        state = str(self.connection_state).upper()
        while state in ("CONNECTING", "OFFLINE") and snap.get("thread_alive") and time.monotonic() < deadline:
            time.sleep(0.20)
            snap = self.tikfinity.activity_snapshot()
            state = str(self.connection_state).upper()
            if state == "ONLINE":
                break

        if state == "ONLINE":
            if not snap.get("thread_alive"):
                return "FAIL", "UI reports ONLINE but the TikFinity worker is not alive"
            return (
                "PASS",
                f"ONLINE • {url} • uptime={snap.get('connected_seconds', 0.0):.1f}s • "
                f"messages={snap.get('messages_received', 0)} • last event={snap.get('last_event_type') or 'none yet'}",
            )
        if snap.get("thread_alive"):
            return (
                "WARN",
                f"{state} • connection worker active • attempts={snap.get('connect_attempts', 0)} • "
                f"last error={safe_text(snap.get('last_disconnect_error') or 'waiting for endpoint', 120)}",
            )
        return (
            "WARN",
            f"OFFLINE • bridge configuration valid at {url} • start TikFinity and press Connect / Reconnect to validate live readiness",
        )


    def _diag_test_audio(self):
        if sd is None or np is None:
            return "FAIL", "sounddevice or numpy is unavailable"
        selected = str(self.settings.get("audio_output") or "Default audio device")
        devices = self.audio.devices()
        if selected != "Default audio device" and selected not in devices:
            return "FAIL", f"Selected endpoint is missing: {selected}"
        audio, sr = self.audio.read_wav(ALERT_PATH)
        # Keep the diagnostic tone audible without making it unnecessarily loud.
        audio = (audio.astype(np.float32) * 0.32).astype(np.int16)
        self.audio.play_array(audio, sr, "diagnostic_audio")
        return "PASS", f"Playback completed on {selected}"

    def _diag_test_voice(self):
        done = threading.Event()
        outcome = {}
        def receive(result):
            outcome.update(result or {})
        self.speech.speak(
            diagnostic_line(self.settings),
            done.set,
            receive,
        )
        try:
            timeout = max(10.0, min(100.0, float(self.settings.get("tts_cycle_timeout_seconds", 30.0)) + 8.0))
        except Exception:
            timeout = 38.0
        if not done.wait(timeout=timeout):
            return "FAIL", f"TTS/audio test timed out after {timeout:.1f} seconds"
        if not outcome.get("success"):
            return "FAIL", f"{outcome.get('error') or 'TTS cycle reported failure'}"
        voice = outcome.get("voice") or self.speech.last_voice_desc
        return "PASS", f"{safe_text(voice, 100)} • rendered and played successfully • post-TTS gain={float(self.settings.get('speech_gain_db', 4.5)):.1f}dB"

    def _diag_test_tts_resilience(self):
        if np is None:
            return "FAIL", "numpy is unavailable for the isolated TTS resilience probe"

        class _SilentDiagnosticLog:
            def info(self, *args, **kwargs): pass
            def debug(self, *args, **kwargs): pass
            def warning(self, *args, **kwargs): pass
            def error(self, *args, **kwargs): pass

        class _FakeAudio:
            def __init__(self):
                self.mode = "ok"
                self.stop_calls = 0
            def update(self, _settings): pass
            def read_wav(self, _path):
                return np.zeros((512, 1), dtype=np.int16), 22050
            def apply_echo(self, audio, _rate):
                return audio
            def apply_voice_gain(self, audio):
                return audio
            def play_array(self, _audio, _rate, _description="audio"):
                if self.mode == "playback_fail":
                    raise RuntimeError("diagnostic playback failure")
            def stop_playback(self, _reason="diagnostic"):
                self.stop_calls += 1
                return True

        probe_settings = dict(self.settings)
        probe_settings["tts_cycle_timeout_seconds"] = 5.0
        fake_audio = _FakeAudio()
        probe = WindowsSpeech(probe_settings, fake_audio, _SilentDiagnosticLog(), lambda _state: None)
        # Diagnostics should finish quickly; production remains clamped to >=5 seconds.
        probe._cycle_timeout_seconds = lambda: 0.15

        def render_ok(_text, target):
            target.write_bytes(b"RIFF" + (b"\x00" * 256))

        def run_once(render_fn, timeout=2.0):
            probe._render_wav = render_fn
            done = threading.Event()
            result = {}
            probe.speak("Diagnostic speech resilience probe.", done.set, lambda value: result.update(value or {}))
            if not done.wait(timeout):
                return None
            return result

        first = run_once(render_ok)
        if not first or not first.get("success"):
            return "FAIL", "Isolated TTS success cycle did not complete"

        def render_fail(_text, _target):
            raise RuntimeError("diagnostic render failure")

        failed = run_once(render_fail)
        if not failed or failed.get("success") or failed.get("stage") != "render":
            return "FAIL", "Render failure was not isolated and reported at the render stage"

        recovered = run_once(render_ok)
        if not recovered or not recovered.get("success"):
            return "FAIL", "TTS queue worker did not recover after a render failure"

        def render_hang(_text, target):
            time.sleep(0.35)
            target.write_bytes(b"RIFF" + (b"\x00" * 256))

        timed = run_once(render_hang)
        if not timed or not timed.get("timeout") or timed.get("success"):
            return "FAIL", "TTS watchdog did not bound a simulated stuck render"

        final = run_once(render_ok)
        if not final or not final.get("success"):
            return "FAIL", "TTS queue worker did not accept speech after watchdog recovery"

        state = probe.activity_snapshot()
        if not state.get("worker_alive"):
            return "FAIL", "TTS queue worker stopped after resilience probes"
        if int(state.get("cycle_timeouts", 0)) < 1 or int(state.get("watchdog_recoveries", 0)) < 1:
            return "FAIL", "TTS watchdog telemetry did not record the simulated timeout"
        if int(state.get("render_failures", 0)) < 1:
            return "FAIL", "TTS render-failure telemetry did not increment"

        try:
            budget = max(5.0, min(90.0, float(self.settings.get("tts_cycle_timeout_seconds", 30.0))))
        except Exception:
            budget = 30.0
        return (
            "PASS",
            f"live cycle budget={budget:.0f}s • voice gain stage={float(self.settings.get('speech_gain_db', 4.5)):.1f}dB • render failure isolated • watchdog timeout recovered • "
            "subsequent speech accepted • strict audio routing preserved",
        )

    def _diag_test_visual(self):
        invoked = threading.Event()
        outcome = {}
        def launch():
            try:
                exists = bool(self.overlay.window.winfo_exists())
                outcome["exists"] = exists
                if not exists:
                    raise RuntimeError("Persona visual window does not exist")
                self.overlay.last_render_error = ""
                self.overlay.peak_frame_items = 0
                self.overlay.demo_transition()
            except Exception as exc:
                outcome["error"] = repr(exc)
            finally:
                invoked.set()
        self.root.after(0, launch)
        if not invoked.wait(timeout=3):
            return "FAIL", "Visual renderer did not respond to the GUI thread"
        if outcome.get("error"):
            return "FAIL", outcome["error"]
        # demo_transition runs for ~4.8s and exercises processing -> speaking -> idle.
        time.sleep(5.1)
        if self.overlay.last_render_error:
            return "FAIL", f"Renderer reported: {safe_text(self.overlay.last_render_error, 140)}"
        if not self.settings.get("overlay_enabled", True):
            return "WARN", "Renderer responded, but Persona visuals are disabled in Settings"
        peak = int(getattr(self.overlay, "peak_frame_items", 0))
        if peak < 40:
            return "FAIL", f"Renderer produced too little geometry (peak items={peak})"
        return "PASS", (
            f"{getattr(self.overlay, 'renderer_profile', 'renderer')} • Processing → speaking → idle completed "
            f"• peak geometry={peak}"
        )

    def _diag_test_event(self):
        with self.pipeline.follow_cv:
            pending_follows = bool(self.pipeline.follow_people or self.pipeline.follow_summaries_pending)
        if self.pipeline.jobs.qsize() > 0 or self.pipeline._has_pending_gifts() or pending_follows:
            return "WARN", "Event queue is already busy; pipeline test skipped to avoid interrupting live activity"
        done = threading.Event()
        outcome = {}
        payload = {
            "nickname": "Diagnostic Viewer",
            "uniqueId": "raphael_diagnostic_viewer",
            "giftName": "Diagnostic Gift",
            "repeatCount": 1,
            "giftType": 0,
            "_raphael_test": True,
            "_raphael_diag_event": True,
            "_raphael_diag_done": done,
            "_raphael_diag_result": outcome,
        }
        self.pipeline.enqueue("gift", payload)
        if not done.wait(timeout=75):
            return "FAIL", "Diagnostic event did not complete within 75 seconds"
        if not outcome.get("success"):
            return "FAIL", f"Pipeline reported failure: {outcome.get('error') or 'unknown error'}"
        return "PASS", "Synthetic gift completed queue → compose → TTS → audio → visual"

    def _diag_test_queue(self):
        with self.pipeline.follow_cv:
            pending_follows = bool(self.pipeline.follow_people or self.pipeline.follow_summaries_pending)
        if self.pipeline.jobs.qsize() > 0 or self.pipeline._has_pending_gifts() or pending_follows:
            return "WARN", "Event queue is already busy; queue serialization test skipped to avoid interrupting live activity"

        tests = []
        phrases = (
            "Queue test one.",
            "Queue test two.",
            "Queue test three.",
        )
        for index, phrase in enumerate(phrases, 1):
            done = threading.Event()
            outcome = {}
            payload = {
                "nickname": f"Diagnostic Queue {index}",
                "uniqueId": f"raphael_diagnostic_queue_{index}",
                "giftName": "Diagnostic Queue Gift",
                "repeatCount": 1,
                "giftType": 0,
                "_raphael_test": True,
                "_raphael_diag_event": True,
                "_raphael_diag_done": done,
                "_raphael_diag_result": outcome,
                "_raphael_diag_spoken": phrase,
                "_raphael_diag_marker": f"queue-{index}",
                "_raphael_diag_no_alert": True,
            }
            tests.append((done, outcome))
            self.pipeline.enqueue("gift", payload)

        deadline = time.monotonic() + 60.0
        for index, (done, outcome) in enumerate(tests, 1):
            remaining = max(0.0, deadline - time.monotonic())
            if not done.wait(timeout=remaining):
                return "FAIL", f"Queue item {index} did not complete within the shared 60 second timeout"
            if not outcome.get("success"):
                return "FAIL", f"Queue item {index} failed: {outcome.get('error') or 'unknown error'}"

        for index in range(1, len(tests)):
            prev = tests[index - 1][1]
            current = tests[index][1]
            prev_end = float(prev.get("completed_at") or 0.0)
            current_start = float(current.get("started_at") or 0.0)
            if not prev_end or not current_start:
                return "FAIL", "Queue timing markers were incomplete"
            if current_start + 0.01 < prev_end:
                return "FAIL", f"Queue overlap detected between items {index} and {index + 1}"

        return "PASS", "3 queued speech items completed in order with no overlap"


    def test_background_runtime_diagnostic(self):
        self._start_diagnostic(("background",), "BACKGROUND RUNTIME TEST")


    def test_tts_resilience_diagnostic(self):
        self._start_diagnostic(("tts_resilience",), "TTS RESILIENCE TEST")

    def test_always_on_stability_diagnostic(self):
        self._start_diagnostic(("always_on",), "ALWAYS-ON STABILITY TEST")

    def test_personality_diagnostic(self):
        self._start_diagnostic(("personality",), "PERSONALITY TEST")

    def test_username_speech_diagnostic(self):
        self._start_diagnostic(("username",), "USERNAME SPEECH TEST")

    def test_event_safety_diagnostic(self):
        self._start_diagnostic(("safety",), "EVENT SAFETY TEST")

    def test_runtime_diagnostic(self):
        self._start_diagnostic(("runtime",), "RUNTIME STATE TEST")

    def test_startup_readiness_diagnostic(self):
        self._start_diagnostic(("startup",), "STREAM READINESS TEST")

    def test_stream_bridge_diagnostic(self):
        self._start_diagnostic(("bridge",), "STREAM BRIDGE TEST")


    def test_audio(self):
        self._start_diagnostic(("audio",), "AUDIO TEST")

    def test_voice_diagnostic(self):
        self._start_diagnostic(("voice",), "VOICE TEST")

    def test_visual_diagnostic(self):
        self._start_diagnostic(("visual",), "VISUAL TEST")

    def test_event_pipeline(self):
        self._start_diagnostic(("event",), "EVENT PIPELINE TEST")

    def test_queue_diagnostic(self):
        self._start_diagnostic(("queue",), "QUEUE TEST")

    def _latest_diagnostic_path(self):
        # Prefer the most recent full-suite report for Copy/Open/Export so a
        # later single-test run cannot accidentally replace the support log.
        test_all_latest = LOG_DIR / "Raphael_Test_All_Latest.log"
        if test_all_latest.exists():
            return test_all_latest
        path = self._last_diagnostic_report
        if path is not None and Path(path).exists():
            return Path(path)
        latest = LOG_DIR / "Raphael_Test_Latest.log"
        if latest.exists():
            return latest
        candidates = sorted(LOG_DIR.glob("Raphael_Test_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        return candidates[0] if candidates else None

    def copy_latest_diagnostic(self):
        path = self._latest_diagnostic_path()
        if path is None:
            messagebox.showinfo("Raphael Diagnostics", "No Test All diagnostic log exists yet.")
            return
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            self.log.info(f"Diagnostic copied to clipboard | path={str(path)!r}")
        except Exception as exc:
            self.log.error(f"Copy diagnostic failure | error={exc!r}", exc_info=True)

    def open_latest_diagnostic(self):
        path = self._latest_diagnostic_path()
        if path is None:
            messagebox.showinfo("Raphael Diagnostics", "No Test All diagnostic log exists yet.")
            return
        try:
            if os.name == "nt":
                os.startfile(str(path))
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except Exception as exc:
            self.log.error(f"Open diagnostic failure | error={exc!r}", exc_info=True)

    def export_latest_diagnostic(self):
        path = self._latest_diagnostic_path()
        if path is None:
            messagebox.showinfo("Raphael Diagnostics", "No diagnostic log exists yet. Run TEST ALL first.")
            return
        stamp = time.strftime("%Y-%m-%d_%H%M%S")
        target = filedialog.asksaveasfilename(
            title="Export Raphael Diagnostic Log",
            defaultextension=".log",
            initialfile=f"Raphael_Test_Export_{stamp}.log",
            filetypes=(("Log files", "*.log"), ("Text files", "*.txt"), ("All files", "*.*")),
        )
        if not target:
            return
        try:
            shutil.copy2(path, target)
            self.log.info(f"Diagnostic exported | source={str(path)!r} | target={str(target)!r}")
            messagebox.showinfo("Raphael Diagnostics", f"Diagnostic log exported successfully.\n\n{target}")
        except Exception as exc:
            self.log.error(f"Export diagnostic failure | error={exc!r}", exc_info=True)
            messagebox.showerror("Raphael Diagnostics", f"Could not export the diagnostic log.\n\n{exc}")

    def set_state(self,state):
        def apply():
            value = str(state).upper()
            self.status_var.set(value)
            if hasattr(self, "status_pill"):
                palette = {
                    "STANDBY": (self.WARN_BG, self.WARN_TEXT),
                    "PROCESSING": (self.WARN_BG, self.WARN_TEXT),
                    "SPEAKING": (self.SUCCESS_BG, self.SUCCESS_TEXT),
                }
                bg, fg = palette.get(value, (self.PANEL, self.WHITE))
                self.status_pill.configure(bg=bg, fg=fg)
            self.overlay.set_state(state)
            self._update_dashboard()
        self.root.after(0, apply)
    def set_connection(self,state):
        self.connection_state = str(state)
        def apply():
            value = str(state).upper()
            if value == "OFFLINE":
                self.viewer_count = None
                self._auto_preset_candidate = None
                self._cancel_auto_preset_timer()
            self.connection_var.set(f"TikFinity: {value}")
            if hasattr(self, "connection_pill"):
                if value == "ONLINE":
                    self.connection_pill.configure(bg=self.SUCCESS_BG, fg=self.SUCCESS_TEXT)
                elif value in ("CONNECTING", "RETRYING"):
                    self.connection_pill.configure(bg=self.WARN_BG, fg=self.WARN_TEXT)
                else:
                    self.connection_pill.configure(bg=self.DANGER_BG, fg=self.DANGER_TEXT)
            self._update_dashboard()
        self.root.after(0, apply)

    def _flush_log(self):
        hidden = self._ui_hidden()
        batch = []
        while True:
            try:
                msg = self.log.gui_queue.get_nowait()
            except queue.Empty:
                break
            if hidden:
                self._background_gui_log_buffer.append(msg)
            else:
                batch.append(msg)
        if not hidden:
            if self._background_gui_log_buffer:
                batch = list(self._background_gui_log_buffer) + batch
                self._background_gui_log_buffer.clear()
            if batch:
                self.log_box.configure(state="normal")
                self.log_box.insert("end", "\n".join(batch) + "\n")
                self.log_box.see("end")
                self.log_box.configure(state="disabled")
        self.root.after(1000 if hidden else 100, self._flush_log)

    def open_logs(self):
        LOG_DIR.mkdir(parents=True,exist_ok=True)
        try: os.startfile(str(LOG_DIR))
        except Exception as exc: self.log.error(f"Open log folder failure | error={exc!r}")

    def run_diagnostic(self):
        try:
            report=BASE/"logs"/"diagnostic.txt"
            lines=[f"Raphael TTS v{VERSION}",f"Python: {sys.version}",f"Platform: {sys.platform}","Alert engine: DETERMINISTIC / LOCAL TEMPLATES", "Model/LLM client: ABSENT"]
            lines.append(f"Persistent data folder: {DATA_DIR}")
            lines.append(f"Persistent settings: {CONFIG_PATH}")
            lines.append(f"Overlay enabled: {self.settings.get('overlay_enabled', True)}")
            lines.append(f"Stream preset: {self.settings.get('stream_profile', 'Normal')}")
            lines.append(f"Auto stream preset: {self.settings.get('auto_stream_profile_enabled', True)} | viewers={self.viewer_count!r} | normal_at={self.settings.get('auto_profile_normal_viewers', 15)} | busy_at={self.settings.get('auto_profile_busy_viewers', 50)} | stability={self.settings.get('auto_profile_stability_seconds', 10.0)}s")
            lines.append(f"Allowed actions: follow={action_allowed(self.settings, 'follow')} | gift={action_allowed(self.settings, 'gift')} | moderator_join={action_allowed(self.settings, 'moderator_join')} | auto_profile={action_allowed(self.settings, 'auto_profile')}")
            lines.append(f"Follower system: batching={self.settings.get('follow_batch_enabled', True)} | session_follows={getattr(self.pipeline, 'session_follows', 0)} | duplicate_cooldown={self.settings.get('follow_duplicate_cooldown_minutes', 10.0)}m")
            lines.append(f"Gift batching: {self.settings.get('gift_batch_enabled', True)} | quiet={self.settings.get('gift_batch_quiet_seconds', 1.8)}s | max={self.settings.get('gift_batch_max_seconds', 8.0)}s")
            estats = self.pipeline.event_stats_snapshot()
            lines.append(f"Event control: priority=moderator>gift>follow | received={estats.get('received',0)} | accepted={estats.get('accepted',0)} | suppressed={estats.get('suppressed',0)} | dropped={estats.get('dropped',0)} | spoken={estats.get('spoken',0)} | failed={estats.get('failed',0)} | cancelled={estats.get('cancelled',0)}")
            lines.append("Single-instance protection: enabled on Windows")
            lines.append("Overlay mode: procedural-only (no image assets required)")
            try: lines.append(f"Audio outputs: {len(self.audio.devices())-1}")
            except Exception as exc: lines.append(f"Audio enumeration error: {exc!r}")
            try:
                import win32com.client, pythoncom
                pythoncom.CoInitialize(); sp=win32com.client.Dispatch("SAPI.SpVoice"); voices=[str(sp.GetVoices().Item(i).GetDescription()) for i in range(sp.GetVoices().Count)]; pythoncom.CoUninitialize()
                lines.append("SAPI voices: "+" | ".join(voices))
            except Exception as exc: lines.append(f"SAPI error: {exc!r}")
            report.write_text("\n".join(lines),encoding="utf-8")
            self.log.info(f"Diagnostic written | path={str(report)!r}")
            os.startfile(str(report))
        except Exception as exc:
            self.log.error(f"Diagnostic failure | error={exc!r}",exc_info=True)


    # ------------------------------------------------------------------
    # v4.45.0 stream-only deterministic diagnostic surface.
    # ------------------------------------------------------------------
    def _diag_test_privacy_boundary(self):
        failures = []
        retired_model_keys = [
            k for k in self.settings
            if k == "generative_ai_enabled" or k.startswith("ollama_") or k in {
                "temperature", "ai_live_http_timeout_seconds", "ai_diagnostic_timeout_seconds",
                "ai_failure_threshold", "ai_circuit_cooldown_seconds", "ai_cli_fallback_enabled",
            }
        ]
        if retired_model_keys:
            failures.append("retired model settings remain active: " + ", ".join(sorted(retired_model_keys)))
        if hasattr(self, "discord"):
            failures.append("Discord runtime object exists")
        if any(str(k).startswith("discord_") for k in self.settings):
            failures.append("Discord settings remain in active configuration")
        if any("anime_memory" in str(k).casefold() or "canon_memory" in str(k).casefold() for k in self.settings):
            failures.append("retired anime/canon memory settings remain in active configuration")
        retired_viewer_keys = {"viewer_memory_enabled", "short_term_memory_minutes", "regular_viewer_threshold", "memory_return_days", "event_history_limit", "event_history_retention_days", "event_history_max_rows", "moderator_hierarchy"}
        if retired_viewer_keys.intersection(self.settings):
            failures.append("retired viewer-memory/event-history settings remain in active configuration")
        # The portable EXE excludes plaintext Python source by design. On an
        # installed build verify active runtime state and excluded artifacts;
        # during source runs retain both source-code audits (including failures
        # when expected source is missing). Build tests audit source before
        # packaging, so a missing packaged .py is not evidence of a privacy leak.
        frozen = bool(getattr(sys, "frozen", False))
        if frozen:
            retired_modules = ("discord", "anime_memory", "canon_memory", "viewer_memory")
            if any(name == prefix or name.startswith(prefix + ".")
                   for name in tuple(sys.modules) for prefix in retired_modules):
                failures.append("retired Discord/viewer-memory module loaded")
            if hasattr(self, "memory"):
                failures.append("retired viewer-memory runtime object exists")
        else:
            try:
                app_text = (BASE / "raphael" / "app.py").read_text(
                    encoding="utf-8", errors="replace").casefold()
                retired_tokens = (
                    "class " + "viewer" + "memory",
                    "import " + "sqlite3",
                    "self." + "memory",
                    "create table if not exists " + "viewers",
                    "create table if not exists " + "events",
                )
                for token in retired_tokens:
                    if token in app_text:
                        failures.append(f"retired viewer-memory runtime token remains: {token}")
                        break
            except Exception as exc:
                failures.append(f"could not audit viewer-memory boundary: {exc!r}")
        retired_artifacts = [BASE / "raphael" / "anime_memory.py", BASE / "anime_memory_seed.zip", BASE / "Open-Anime-Memory.bat"]
        if any(path.exists() for path in retired_artifacts):
            failures.append("retired anime/canon memory package artifacts are still present")
        if not frozen:
            try:
                always_on_text = (BASE / "raphael" / "always_on.py").read_text(
                    encoding="utf-8", errors="replace").casefold()
                if "discordbridge" in always_on_text or "discord.py" in always_on_text:
                    failures.append("Discord bridge/runtime code remains in always_on.py")
            except Exception as exc:
                failures.append(f"could not audit always_on.py: {exc!r}")
        if failures:
            return "FAIL", "; ".join(failures[:8])
        return "PASS", ("stream-only runtime boundary checks passed • no retired subsystem settings or loaded modules • packaged Python source intentionally absent" if frozen else "stream-only source and runtime boundary checks passed • no retired subsystem settings • legacy local files left untouched")

    def _diag_build_report(self, run_id, run_kind, started_wall, finished_wall):
        order = ("application", "privacy", "background", "always_on", "personality", "username", "safety", "runtime", "startup", "bridge", "audio", "voice", "tts_resilience", "visual", "event", "queue")
        lines = [
            "RAPHAEL SYSTEM DIAGNOSTIC", "=" * 72,
            f"Run ID: {run_id}", f"Run type: {run_kind}", f"Application: {APP_NAME} v{VERSION}",
            f"Started: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(started_wall))}",
            f"Finished: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(finished_wall))}",
            f"Python: {sys.version}", f"Platform: {platform.platform()}", "",
            "PRIVACY MODE", "-" * 72,
            "Build mode: STREAM-ONLY",
            "Discord bot integration: REMOVED",
            "Discord message access: NONE",
            "Discord generative-AI replies: NONE",
            "Discord People Memory access: NONE",
            "Stream generative AI: DISABLED",
            "Model/LLM client access: NONE",
            "Alert wording: deterministic local templates",
            "Legacy Discord credentials/files: not read or deleted by this build",
            "", "PERSISTENCE", "-" * 72,
            f"Application folder: {BASE}", f"Local data folder: {DATA_DIR}",
            f"Settings: {CONFIG_PATH} | exists={CONFIG_PATH.exists()}",
            "Legacy viewer database: NOT ACCESSED",
            "", "ACTIVE CONFIGURATION (SAFE FIELDS)", "-" * 72,
            f"Stream preset: {self.settings.get('stream_profile','Normal')}",
            f"Prepare stream after open: {self.settings.get('startup_auto_prepare',True)}",
            f"TikFinity offline retry max: {float(self.settings.get('tikfinity_idle_retry_max_seconds',30.0)):.0f}s",
            "Alert engine: LOCAL DETERMINISTIC / NO GENERATIVE AI",
            "Model/LLM client required: False",
            f"Speech rate: {self.settings.get('speech_rate','')}",
            f"Speech volume: {self.settings.get('speech_volume','')} + {float(self.settings.get('speech_gain_db',4.5)):.1f}dB digital gain",
            f"Unsafe username speech filter: {bool(self.settings.get('username_safety_filter_enabled',True))}",
            f"System tray enabled: {bool(self.settings.get('tray_enabled',True))}",
            f"Close to tray: {bool(self.settings.get('close_to_tray',True))}",
            f"Selected audio output: {self.settings.get('audio_output','')}",
            f"Visual enabled: {self.settings.get('overlay_enabled',True)}", f"Visual renderer: {getattr(self.overlay,'renderer_profile','unknown')}",
            "", "TEST RESULTS", "-" * 72,
        ]
        passed = failed = warned = 0
        for key in order:
            item = self._diagnostic_results.get(key)
            if item is None:
                if run_kind == "TEST ALL": lines.append(f"{key.upper():18} NOT RUN")
                continue
            status = item["status"]
            passed += status == "PASS"; failed += status == "FAIL"; warned += status == "WARN"
            lines.append(f"{item['label'][:18]:18} {status:5} {item['seconds']:7.2f}s  {item['detail']}")
        if run_kind == "TEST ALL":
            system_status = "ACTION REQUIRED" if failed else ("OPERATIONAL WITH WARNINGS" if warned else "OPERATIONAL")
        else:
            system_status = "SELECTED TEST FAILED" if failed else ("SELECTED TEST PASSED WITH WARNING" if warned else "SELECTED TEST PASSED")
        lines += ["", f"SYSTEM STATUS: {system_status}", f"Tests passed: {passed}", f"Tests failed: {failed}", f"Warnings: {warned}"]
        try:
            p = self.pipeline.activity_snapshot(); s = self.speech.activity_snapshot(); l = self.log.snapshot()
            lines += ["", "STREAM RUNTIME SNAPSHOT", "-" * 72,
                      f"Raphael state: {self.status_var.get()}", f"TikFinity: {self.connection_state}",
                      f"Viewer count: {self.viewer_count if self.viewer_count is not None else 'unknown'}",
                      f"Event queue: {p.get('queue',0)} / {p.get('queue_limit_runtime',self.settings.get('queue_limit',8))}",
                      f"TTS queue: {s.get('queue',0)}", f"Current event: {p.get('current_event') or 'idle'}",
                      f"Current speech: {safe_text(s.get('current_text') or '',240) or 'none'}",
                      f"Last received: {p.get('last_received_event') or 'none'}", f"Last completed: {p.get('last_completed_event') or 'none'}",
                      f"Last real Raphael line: {safe_text(p.get('last_spoken_text') or '',300) or 'none'}",
                      f"Last error: {safe_text(l.get('last_error') or '',300) or 'none'}", f"Session error count: {l.get('error_count',0)}"]
        except Exception as exc: lines += ["", "STREAM RUNTIME SNAPSHOT", "-"*72, f"Snapshot failed: {exc!r}"]
        try:
            b = self.tikfinity.activity_snapshot(); e = self.pipeline.event_stats_snapshot()
            lines += ["", "TIKFINITY BRIDGE SNAPSHOT", "-"*72, f"Configured URL: {b.get('url')}", f"Connection state: {self.connection_state}",
                      f"Worker alive: {b.get('thread_alive')}", f"Messages received: {b.get('messages_received',0)}",
                      "", "SESSION EVENT CONTROL", "-"*72, f"Received: {e.get('received',0)}", f"Accepted: {e.get('accepted',0)}",
                      f"Suppressed: {e.get('suppressed',0)}", f"Dropped: {e.get('dropped',0)}", f"Spoken summaries/events: {e.get('spoken',0)}"]
        except Exception as exc: lines += ["", "STREAM BRIDGE SNAPSHOT", "-"*72, f"Snapshot failed: {exc!r}"]
        lines += ["", "RECENT APPLICATION LOG", "-"*72]
        try: lines += LOG_PATH.read_text(encoding='utf-8', errors='replace').splitlines()[-120:]
        except Exception as exc: lines.append(f"Could not read application log: {exc!r}")
        lines += ["", "="*72, "Diagnostic report complete.", "This stream-only report contains no chat/Discord/viewer-memory content. Alerts are deterministic and local; no prompt/model endpoint, viewer-history database, or live-event proof file is used. Password/API-secret fields are excluded."]
        return "\n".join(lines), system_status, int(passed), int(failed), int(warned)

    def _start_diagnostic(self, selected, run_kind):
        if not self._diagnostic_lock.acquire(blocking=False):
            messagebox.showinfo("Raphael Diagnostics", "A diagnostic test is already running."); return
        try: self.save_config()
        except Exception:
            self._diagnostic_lock.release(); raise
        self._diagnostic_running = True; self._diagnostic_results = {}
        self._diagnostic_run_id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6].upper()
        run_id = self._diagnostic_run_id; selected = tuple(selected)
        labels = {"application":"Application", "privacy":"Privacy Boundary", "background":"Background Runtime", "always_on":"Always-On Stability", "personality":"Persona Wording", "username":"Username Speech", "safety":"Event Safety", "runtime":"Runtime State", "startup":"Stream Readiness", "bridge":"Stream Bridge", "audio":"Audio", "voice":"Voice", "tts_resilience":"TTS Resilience", "visual":"Visual", "event":"Event Pipeline", "queue":"Queue"}
        functions = {"application":self._diag_test_application, "privacy":self._diag_test_privacy_boundary, "background":self._diag_test_background_runtime, "always_on":self._diag_test_always_on_stability, "personality":self._diag_test_personality, "username":self._diag_test_username_speech, "safety":self._diag_test_event_safety, "runtime":self._diag_test_runtime, "startup":self._diag_test_startup_readiness, "bridge":self._diag_test_stream_bridge, "audio":self._diag_test_audio, "voice":self._diag_test_voice, "tts_resilience":self._diag_test_tts_resilience, "visual":self._diag_test_visual, "event":self._diag_test_event, "queue":self._diag_test_queue}
        safe_selected = tuple(k for k in selected if k in functions)
        for key in labels:
            self._diag_set_ui_result(key, "QUEUED" if key in safe_selected else "NOT RUN", "")
        self._diag_set_controls(False)
        if hasattr(self, "diag_summary_var"):
            self.diag_summary_var.set(f"{run_kind} running…")
        if hasattr(self, "diag_run_var"):
            self.diag_run_var.set(f"Run ID: {run_id}")
        started_wall = time.time()
        self.log.info(f"DIAG START | run={run_id} | type={run_kind!r} | tests={safe_selected!r}", gui=False)
        def worker():
            try:
                for key in safe_selected:
                    started = time.perf_counter()
                    try: status, detail = functions[key]()
                    except Exception as exc:
                        status, detail = "FAIL", f"Unhandled diagnostic exception: {safe_text(exc,220)}"
                        self.log.error(f"DIAG exception | run={run_id} | test={key!r} | error={exc!r}", gui=False, exc_info=True)
                    seconds = time.perf_counter() - started
                    self._diag_record(run_id, key, labels[key], status, detail, seconds)
                finished_wall = time.time()
                report_text, system_status, passed, failed, warned = self._diag_build_report(run_id, run_kind, started_wall, finished_wall)
                LOG_DIR.mkdir(parents=True, exist_ok=True)
                path = LOG_DIR / ("Raphael_Test_All_Latest.log" if run_kind == "TEST ALL" else "Raphael_Test_Latest.log")
                path.write_text(report_text, encoding="utf-8")
                self._last_diagnostic_report = path
                summary = f"{system_status} • {passed} passed • {failed} failed • {warned} warning(s)"
                self.root.after(0, lambda: self._diagnostic_complete(summary, path, failed, warned))
            finally:
                self._diagnostic_running = False
                self._diag_set_controls(True)
                self._diagnostic_lock.release()
        threading.Thread(target=worker, daemon=True, name="Raphael-Diagnostic").start()

    def _diagnostic_complete(self, summary, path, failed, warned):
        try:
            if hasattr(self, "diag_summary_var"):
                self.diag_summary_var.set(summary)
            if hasattr(self, "diag_run_var"):
                passed = sum(1 for item in self._diagnostic_results.values() if str(item.get("status", "")).upper() == "PASS")
                self.diag_run_var.set(f"Run ID: {self._diagnostic_run_id}  •  PASS {passed}  •  FAIL {failed}  •  WARN {warned}")
            self.log.info(f"DIAG COMPLETE | run={self._diagnostic_run_id} | summary={summary!r} | report={str(path)!r}", gui=False)
        except Exception as exc:
            self.log.warning(f"Diagnostic completion UI warning | error={exc!r}", gui=False)

    def test_all(self):
        self._start_diagnostic(("application", "privacy", "background", "always_on", "personality", "username", "safety", "runtime", "startup", "bridge", "audio", "voice", "tts_resilience", "visual", "event", "queue"), "TEST ALL")

    def test_privacy_diagnostic(self): self._start_diagnostic(("privacy",), "STREAM-ONLY PRIVACY TEST")

    def close(self):
        if not self._force_exit and os.name == "nt" and self.settings.get("close_to_tray", True) and self.settings.get("tray_enabled", True):
            if self.hide_to_tray():
                return
        self.quit_app()

    def quit_app(self):
        if self._force_exit:
            return
        self._force_exit = True
        if self.twitch is not None:
            self.twitch.shutdown()
        self.log.info("SHUTDOWN | requested=true")
        try:
            self.save_config()
            self.log.info("PERSISTENCE | configuration auto-saved on exit")
        except Exception as exc:
            self.log.error(f"Exit auto-save failure | error={exc!r}", exc_info=True)
        try: self.tray.stop()
        except Exception: pass
        try: self.guardian_chat.close()
        except Exception: pass
        self.tikfinity.close(); self.overlay.close(); self.root.destroy()


_SINGLE_INSTANCE_MUTEX = None

def acquire_single_instance():
    """Prevent duplicate Raphael processes from announcing the same live events."""
    global _SINGLE_INSTANCE_MUTEX
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, "Local\\RaphaelTTS_SingleInstance_v1")
        if not handle:
            return True
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            try:
                ctypes.windll.user32.MessageBoxW(
                    None,
                    "Raphael TTS is already running.\n\nOnly one copy can be active at a time.",
                    "Raphael TTS",
                    0x40,
                )
            except Exception:
                pass
            kernel32.CloseHandle(handle)
            return False
        _SINGLE_INSTANCE_MUTEX = handle
    except Exception:
        # Never prevent startup solely because the guard itself is unavailable.
        return True
    return True

def main():
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--background", action="store_true", default=bool(getattr(sys, "frozen", False)), help="Start Raphael hidden in the Windows system tray")
    args = parser.parse_args()

    if not acquire_single_instance():
        return
    root = tk.Tk()
    if args.background:
        root.withdraw()
    RaphaelApp(root, background_mode=args.background)
    root.mainloop()

if __name__=="__main__": main()
