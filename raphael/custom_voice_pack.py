"""Optional custom Raphael voice-pack runtime.

This module keeps the existing Windows TTS path untouched and adds a fail-safe
hybrid mode for the Raphael persona only. Fixed phrases come from a compact
Character Voice Lab .voicepack.zip; unpredictable values such as usernames,
counts and reward titles still use Raphael's existing Windows TTS renderer.

Any validation, decode or planning failure returns control to the normal TTS
path instead of breaking stream alerts.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import zipfile
from pathlib import Path

try:
    import numpy as np
except Exception:
    np = None


PACK_FORMAT = "CharacterVoiceLabVoicePack"
PACK_VERSION = 1


class CustomVoicePackError(RuntimeError):
    pass


def _clean_spaces(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _plan_fixed(line_id: str):
    return ("fixed", str(line_id))


def _plan_dynamic(text: str):
    return ("dynamic", _clean_spaces(text))


_GENERIC_EVENT_LINES = {
    "follow": "tiktok_follow_{expression}",
    "follow_batch": "tiktok_follow_batch_{expression}",
    "gift": "tiktok_gift_{expression}",
    "gift_batch": "tiktok_gift_batch_{expression}",
    "moderator_join": "moderator_{expression}",
    "twitch_follow": "twitch_follow_{expression}",
    "twitch_subscription": "twitch_sub_{expression}",
    "twitch_gift_subscription": "twitch_giftsub_{expression}",
    "twitch_raid": "twitch_raid_{expression}",
    "twitch_cheer": "twitch_cheer_{expression}",
    "twitch_redemption": "twitch_redeem_{expression}",
}


def _expression_key(value) -> str:
    shown = str(value or "Balanced").strip().casefold()
    return shown if shown in {"precise", "balanced", "characterful"} else "balanced"


def _generic_event_line(label: str, expression) -> str | None:
    template = _GENERIC_EVENT_LINES.get(str(label or "").strip().casefold())
    if not template:
        return None
    return template.format(expression=_expression_key(expression))


def build_hybrid_plan(spoken, event_label, *, exact_text_to_id=None, expression="Balanced"):
    """Return a custom-first speech plan for one Raphael alert.

    Fixed Raphael clips are preferred for the sentence structure. Windows TTS is
    reserved for unpredictable values such as usernames, gift details, counts,
    and reward titles. If wording changes unexpectedly for a known event, a
    generic custom Raphael event line is still preferred over falling all the
    way back to Windows TTS.
    """
    text = _clean_spaces(spoken)
    label = str(event_label or "").strip().casefold()
    exact_text_to_id = exact_text_to_id or {}

    exact = exact_text_to_id.get(text)
    if exact:
        return [_plan_fixed(exact)]

    generic = _generic_event_line(label, expression)

    if label == "moderator_join":
        match = re.search(r"Moderator\s+(.+?)\s+(?:has\s+)?joined the stream\.", text, re.I)
        if match:
            return [
                _plan_fixed("stitch_individual_known_as"),
                _plan_dynamic("Moderator " + match.group(1)),
                _plan_fixed("stitch_moderator_suffix"),
            ]

    if label == "follow":
        match = re.search(
            r"^Notice\.\s+The individual known as\s+(.+?)\s+has followed the stream\.",
            text,
            re.I,
        )
        if not match:
            match = re.search(
                r"^Notice\.\s+(.+?)\s+(?:has\s+)?followed the stream\.",
                text,
                re.I,
            )
        if match:
            return [
                _plan_fixed("stitch_individual_known_as"),
                _plan_dynamic(match.group(1)),
                _plan_fixed("stitch_follow_suffix"),
            ]

    if label == "follow_batch":
        # During bursts, names/counts can be long and rapidly changing. Prefer a
        # clean fully-custom batch acknowledgement instead of making most of the
        # line fall back to Windows TTS.
        return [_plan_fixed(generic)] if generic else None

    if label == "gift":
        match = re.search(
            r"^Notice\.\s+(?:The individual known as\s+)?(.+?)\s+(?:has\s+)?sent\s+(.+?)\.",
            text,
            re.I,
        )
        if match:
            return [
                _plan_fixed("stitch_individual_known_as"),
                _plan_dynamic(match.group(1)),
                _plan_fixed("stitch_gift_suffix"),
                _plan_dynamic(match.group(2)),
            ]

    if label == "gift_batch":
        return [_plan_fixed(generic)] if generic else None

    if label == "twitch_follow":
        match = re.search(r"^Notice\.\s+Twitch follow from\s+(.+?)\.", text, re.I)
        if match:
            return [
                _plan_fixed("stitch_individual_known_as"),
                _plan_dynamic(match.group(1)),
                _plan_fixed("stitch_twitch_follow_suffix"),
            ]

    if label == "twitch_subscription":
        match = re.search(r"^Notice\.\s+(.+?)\s+subscribed on Twitch\.", text, re.I)
        if match:
            return [
                _plan_fixed("stitch_individual_known_as"),
                _plan_dynamic(match.group(1)),
                _plan_fixed("stitch_twitch_sub_suffix"),
            ]

    if label == "twitch_gift_subscription":
        match = re.search(
            r"^Notice\.\s+(.+?)\s+gifted\s+(\d+)\s+Twitch\s+(subscription|subscriptions)\.",
            text,
            re.I,
        )
        if match and generic:
            return [
                _plan_fixed(generic),
                _plan_dynamic(f"{match.group(1)}, {match.group(2)} {match.group(3)}."),
            ]

    if label == "twitch_raid":
        match = re.search(
            r"^Notice\.\s+(.+?)\s+raided with\s+(\d+)\s+(viewer|viewers)\.",
            text,
            re.I,
        )
        if match:
            return [
                _plan_fixed("stitch_raid_from"),
                _plan_dynamic(match.group(1)),
                _plan_dynamic(f"with {match.group(2)} {match.group(3)}."),
                _plan_fixed("stitch_raid_suffix"),
            ]

    if label == "twitch_cheer":
        match = re.search(
            r"^Notice\.\s+(.+?)\s+cheered\s+(\d+)\s+Bits on Twitch\.",
            text,
            re.I,
        )
        if match and generic:
            return [
                _plan_fixed(generic),
                _plan_dynamic(f"{match.group(1)}, {match.group(2)} Bits."),
            ]

    if label == "twitch_redemption":
        match = re.search(
            r"^Notice\.\s+(.+?)\s+redeemed\s+(.+?)\s+on Twitch\.",
            text,
            re.I,
        )
        if match:
            return [
                _plan_fixed("stitch_individual_known_as"),
                _plan_dynamic(match.group(1)),
                _plan_fixed("stitch_redeem_suffix"),
                _plan_dynamic(f"Reward: {match.group(2)}."),
            ]

    if generic:
        return [_plan_fixed(generic)]

    return None


class CustomVoicePackRuntime:
    """Load, validate and play the optional Raphael custom voice pack."""

    def __init__(self, settings, speech, audio, log):
        self.settings = settings
        self.speech = speech
        self.audio = audio
        self.log = log
        self._lock = threading.RLock()
        self._loaded_path = ""
        self._zip = None
        self._lines = {}
        self._text_to_id = {}
        self._pack_key = ""
        self._ffmpeg = shutil.which("ffmpeg")

    def update(self, settings):
        with self._lock:
            old_path = str(self.settings.get("custom_voice_pack_path") or "")
            self.settings = settings
            new_path = str(settings.get("custom_voice_pack_path") or "")
            if old_path != new_path:
                self._close_pack()

    def _close_pack(self):
        if self._zip is not None:
            try:
                self._zip.close()
            except Exception:
                pass
        self._zip = None
        self._loaded_path = ""
        self._lines = {}
        self._text_to_id = {}
        self._pack_key = ""

    @staticmethod
    def _cache_root():
        local = os.environ.get("LOCALAPPDATA")
        if local:
            root = Path(local).expanduser() / "RaphaelTTSDev" / "custom_voice_cache"
        else:
            root = Path.home() / ".raphael_tts_dev" / "custom_voice_cache"
        root.mkdir(parents=True, exist_ok=True)
        return root

    @staticmethod
    def validate_candidate(path_value):
        path = Path(str(path_value or "")).expanduser()
        if not path.is_file():
            return {
                "valid": False,
                "error": "Voice pack file was not found.",
                "lines": 0,
                "character": "",
                "ffmpeg": bool(shutil.which("ffmpeg")),
            }

        try:
            with zipfile.ZipFile(path, "r") as zf:
                try:
                    manifest_raw = zf.read("manifest.json")
                except KeyError as exc:
                    raise CustomVoicePackError("Voice pack is missing manifest.json") from exc
                manifest = json.loads(manifest_raw.decode("utf-8"))
                if manifest.get("format") != PACK_FORMAT:
                    raise CustomVoicePackError("Unsupported voice pack format")
                if int(manifest.get("format_version", -1)) != PACK_VERSION:
                    raise CustomVoicePackError("Unsupported voice pack version")
                character = manifest.get("character")
                lines = manifest.get("lines")
                if not isinstance(character, dict) or not isinstance(lines, list):
                    raise CustomVoicePackError("Voice pack manifest is incomplete")
                seen = set()
                names = set(zf.namelist())
                for row in lines:
                    if not isinstance(row, dict):
                        raise CustomVoicePackError("Voice pack contains an invalid line entry")
                    line_id = str(row.get("id") or "").strip()
                    rel = str(row.get("file") or "").strip()
                    if not line_id or line_id in seen:
                        raise CustomVoicePackError("Voice pack contains duplicate/empty line IDs")
                    seen.add(line_id)
                    if rel not in names:
                        raise CustomVoicePackError(f"Missing audio file for {line_id}")
                    data = zf.read(rel)
                    expected = str(row.get("sha256") or "").strip().casefold()
                    if expected and hashlib.sha256(data).hexdigest() != expected:
                        raise CustomVoicePackError(f"Audio hash mismatch for {line_id}")
                return {
                    "valid": True,
                    "error": "",
                    "lines": len(lines),
                    "character": str(character.get("name") or character.get("id") or "Unknown"),
                    "ffmpeg": bool(shutil.which("ffmpeg")),
                }
        except Exception as exc:
            return {
                "valid": False,
                "error": str(exc),
                "lines": 0,
                "character": "",
                "ffmpeg": bool(shutil.which("ffmpeg")),
            }

    def status(self):
        enabled = bool(self.settings.get("custom_voice_enabled", False))
        path = str(self.settings.get("custom_voice_pack_path") or "").strip()
        result = self.validate_candidate(path) if path else {
            "valid": False,
            "error": "No voice pack selected.",
            "lines": 0,
            "character": "",
            "ffmpeg": bool(self._ffmpeg),
        }
        result["enabled"] = enabled
        return result

    def _enabled(self):
        return (
            bool(self.settings.get("custom_voice_enabled", False))
            and str(self.settings.get("assistant_persona") or "").strip().casefold() == "raphael"
        )

    def _ensure_loaded(self):
        path = Path(str(self.settings.get("custom_voice_pack_path") or "")).expanduser()
        path_text = str(path.resolve()) if path.exists() else str(path)

        if self._zip is not None and self._loaded_path == path_text:
            return

        result = self.validate_candidate(path)
        if not result.get("valid"):
            raise CustomVoicePackError(result.get("error") or "Voice pack validation failed")
        if not self._ffmpeg:
            self._ffmpeg = shutil.which("ffmpeg")
        if not self._ffmpeg:
            raise CustomVoicePackError(
                "FFmpeg is required for custom Raphael voice packs but was not found on PATH."
            )

        self._close_pack()
        zf = zipfile.ZipFile(path, "r")
        manifest_raw = zf.read("manifest.json")
        manifest = json.loads(manifest_raw.decode("utf-8"))

        lines = {}
        text_to_id = {}
        for row in manifest.get("lines", []):
            line_id = str(row.get("id") or "").strip()
            if not line_id:
                continue
            lines[line_id] = dict(row)
            text = _clean_spaces(row.get("text") or "")
            if text and text not in text_to_id:
                text_to_id[text] = line_id

        pack_key = hashlib.sha256(
            manifest_raw + str(path.stat().st_size).encode("ascii")
        ).hexdigest()[:16]

        self._zip = zf
        self._loaded_path = path_text
        self._lines = lines
        self._text_to_id = text_to_id
        self._pack_key = pack_key

    def _line_wav(self, line_id):
        row = self._lines.get(str(line_id))
        if row is None:
            raise CustomVoicePackError(f"Voice pack is missing required line: {line_id}")

        cache = self._cache_root() / self._pack_key
        cache.mkdir(parents=True, exist_ok=True)
        target = cache / (str(line_id) + ".wav")
        if target.is_file() and target.stat().st_size > 128:
            return target

        rel = str(row.get("file") or "")
        data = self._zip.read(rel)
        fd, tmp_name = tempfile.mkstemp(prefix="raphael_custom_", suffix=".wav")
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            proc = subprocess.run(
                [
                    self._ffmpeg,
                    "-hide_banner",
                    "-loglevel", "error",
                    "-y",
                    "-i", "pipe:0",
                    "-vn",
                    "-ac", "1",
                    "-ar", "48000",
                    "-c:a", "pcm_s16le",
                    str(tmp),
                ],
                input=data,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 128:
                detail = proc.stderr.decode("utf-8", errors="replace").strip()
                raise CustomVoicePackError(
                    f"FFmpeg could not decode {line_id}: {detail or 'unknown error'}"
                )
            os.replace(str(tmp), str(target))
            return target
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass

    def _dynamic_wav(self, text):
        fd, name = tempfile.mkstemp(prefix="raphael_dynamic_", suffix=".wav")
        os.close(fd)
        path = Path(name)
        try:
            self.speech.render_to_wav(str(text), path)
            if not path.is_file() or path.stat().st_size < 128:
                raise CustomVoicePackError("Windows TTS produced no dynamic speech audio")
            return path
        except Exception:
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass
            raise

    def _read_segment(self, kind, value):
        cleanup = None
        if kind == "fixed":
            path = self._line_wav(value)
        elif kind == "dynamic":
            path = self._dynamic_wav(value)
            cleanup = path
        else:
            raise CustomVoicePackError(f"Unknown custom voice segment type: {kind}")

        try:
            audio, rate = self.audio.read_wav(path)
            if int(rate) != 48000:
                audio = self.audio._resample_audio(audio, rate, 48000)
            if getattr(audio, "ndim", 1) == 1:
                audio = audio.reshape((-1, 1))
            if getattr(audio, "shape", (0, 0))[1] > 1:
                audio = np.mean(audio.astype(np.float32), axis=1, keepdims=True).astype(np.int16)
            return audio
        finally:
            if cleanup is not None:
                try:
                    cleanup.unlink(missing_ok=True)
                except Exception:
                    pass

    def try_speak(self, spoken, event_label):
        """Play a hybrid custom voice cycle; return False for normal TTS fallback."""
        if not self._enabled():
            return False
        if np is None:
            self.log.warning(
                "Custom Raphael voice unavailable; numpy is missing. Falling back to Windows TTS.",
                gui=False,
            )
            return False

        with self._lock:
            try:
                self._ensure_loaded()
                plan = build_hybrid_plan(
                    spoken,
                    event_label,
                    exact_text_to_id=self._text_to_id,
                    expression=self.settings.get("persona_expression", "Balanced"),
                )
                if not plan:
                    self.log.info(
                        f"Custom Raphael voice fallback | event={event_label!r} | reason=no_safe_plan",
                        gui=False,
                    )
                    return False

                for kind, value in plan:
                    if kind == "fixed" and value not in self._lines:
                        self.log.info(
                            f"Custom Raphael voice fallback | event={event_label!r} | "
                            f"reason=missing_line | line_id={value!r}",
                            gui=False,
                        )
                        return False

                chunks = []
                silence = np.zeros((int(48000 * 0.055), 1), dtype=np.int16)
                for index, (kind, value) in enumerate(plan):
                    chunks.append(self._read_segment(kind, value))
                    if index < len(plan) - 1:
                        chunks.append(silence)

                audio = np.concatenate(chunks, axis=0) if len(chunks) > 1 else chunks[0]
                characterizer = getattr(self.audio, "apply_voice_character", None)
                if callable(characterizer):
                    audio = characterizer(audio, 48000)
                audio = self.audio.apply_echo(audio, 48000)
                audio = self.audio.apply_voice_gain(audio)

                fixed_segments = sum(1 for kind, _value in plan if kind == "fixed")
                dynamic_segments = len(plan) - fixed_segments
                self.speech.last_voice_desc = (
                    f"Raphael Custom Voice Pack ({fixed_segments} fixed / {dynamic_segments} dynamic)"
                )
                self.speech.state_cb("speaking")
                self.audio.play_array(audio, 48000, "persona_voice")
                self.log.info(
                    f"Custom Raphael voice complete | event={event_label!r} | "
                    f"segments={len(plan)} | chars={len(str(spoken))}",
                    gui=False,
                )
                return True
            except Exception as exc:
                self.log.warning(
                    f"Custom Raphael voice failed; falling back to Windows TTS | "
                    f"event={event_label!r} | error={exc!r}",
                    gui=False,
                )
                return False
