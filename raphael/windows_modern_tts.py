"""Modern Windows (OneCore/WinRT) text-to-speech adapter.

Windows' current Text-to-Speech capabilities expose the complete Microsoft voice
set through Windows.Media.SpeechSynthesis. Legacy SAPI.SpVoice can expose only a
subset of those installed voices, so Default and Hyperactive Robot use this
adapter while Raphael keeps its established SAPI behavior.

Imports are lazy so source/unit-test environments without PyWinRT still import
Raphael safely; packaged Windows builds install the required projections.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Iterable


def _voice_name(voice) -> str:
    return str(
        getattr(voice, "display_name", "")
        or getattr(voice, "description", "")
        or getattr(voice, "id", "")
        or "Unknown"
    )


def _voice_language(voice) -> str:
    return str(getattr(voice, "language", "") or "")


def _voice_gender(voice) -> str:
    raw = getattr(voice, "gender", None)
    name = str(getattr(raw, "name", "") or "").strip().casefold()
    shown = str(raw or "").strip().casefold()

    if "female" in name or "female" in shown:
        return "Female"
    if "male" in name or "male" in shown:
        return "Male"

    # Windows.Media.SpeechSynthesis.VoiceGender defines Male=0, Female=1.
    try:
        numeric = int(raw)
    except Exception:
        return "Unknown"
    if numeric == 0:
        return "Male"
    if numeric == 1:
        return "Female"
    return "Unknown"


def select_voice(
    voices: Iterable,
    desired_gender: str | None = None,
    preferred_names: Iterable[str] = (),
    preferred_language: str = "en-GB",
):
    """Choose one installed modern Windows voice deterministically."""
    rows = list(voices)
    if not rows:
        return None

    desired = str(desired_gender or "").strip().title()
    if desired in {"Male", "Female"}:
        gender_rows = [voice for voice in rows if _voice_gender(voice) == desired]
        if gender_rows:
            rows = gender_rows
        else:
            return None

    preferences = tuple(str(name).strip().casefold() for name in preferred_names if str(name).strip())
    preferred_language = str(preferred_language or "").strip().casefold()

    def score(voice):
        name = _voice_name(voice).casefold()
        language = _voice_language(voice).casefold()
        name_rank = len(preferences) + 1
        for index, wanted in enumerate(preferences):
            if wanted in name:
                name_rank = index
                break
        if preferred_language and language == preferred_language:
            language_rank = 0
        elif preferred_language and language.split("-")[0:1] == preferred_language.split("-")[0:1]:
            language_rank = 1
        else:
            language_rank = 2
        return (name_rank, language_rank, name)

    return min(rows, key=score)


def pace_to_speaking_rate(pace: int) -> float:
    """Map Raphael's familiar 120-220 pace scale onto WinRT's relative rate."""
    try:
        pace = int(pace)
    except Exception:
        pace = 172
    pace = max(120, min(220, pace))
    # 172 remains the neutral baseline; robot's +24 offset becomes ~1.2x.
    return max(0.5, min(2.0, 1.0 + (pace - 172) / 120.0))


def _imports():
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader

    return SpeechSynthesizer, DataReader


def available() -> bool:
    try:
        _imports()
        return True
    except Exception:
        return False


def installed_voices() -> list:
    SpeechSynthesizer, _DataReader = _imports()
    return list(SpeechSynthesizer.all_voices)


def inventory() -> dict[str, list[str]]:
    result = {"Female": [], "Male": [], "Unknown": []}
    for voice in installed_voices():
        result.setdefault(_voice_gender(voice), []).append(_voice_name(voice))
    return result


def choose_installed_voice(
    desired_gender: str | None,
    preferred_names: Iterable[str] = (),
    preferred_language: str = "en-GB",
):
    voices = installed_voices()
    return select_voice(
        voices,
        desired_gender=desired_gender,
        preferred_names=preferred_names,
        preferred_language=preferred_language,
    )


async def _synthesize_async(
    text: str,
    target: Path,
    *,
    desired_gender: str | None,
    preferred_names: Iterable[str],
    pace: int,
    volume: float,
    preferred_language: str,
) -> dict[str, str]:
    SpeechSynthesizer, DataReader = _imports()
    synth = SpeechSynthesizer()
    stream = None
    reader = None
    input_stream = None
    try:
        voices = list(SpeechSynthesizer.all_voices)
        voice = select_voice(
            voices,
            desired_gender=desired_gender,
            preferred_names=preferred_names,
            preferred_language=preferred_language,
        )
        if voice is None:
            wanted = desired_gender or "requested"
            raise RuntimeError(f"No modern Windows {wanted} text-to-speech voice is installed")

        synth.voice = voice
        options = synth.options
        options.speaking_rate = pace_to_speaking_rate(pace)
        options.audio_volume = max(0.0, min(1.0, float(volume)))

        stream = await synth.synthesize_text_to_stream_async(str(text))
        size = int(stream.size)
        if size < 128:
            raise RuntimeError("Windows modern TTS produced no usable WAV data")

        input_stream = stream.get_input_stream_at(0)
        reader = DataReader(input_stream)
        loaded = int(await reader.load_async(size))
        if loaded < 128:
            raise RuntimeError("Windows modern TTS returned an empty audio stream")
        data = bytearray(loaded)
        reader.read_bytes(data)
        target.write_bytes(data)

        if not target.is_file() or target.stat().st_size < 128:
            raise RuntimeError("Windows modern TTS WAV output could not be written")

        return {
            "name": _voice_name(voice),
            "gender": _voice_gender(voice),
            "language": _voice_language(voice),
            "engine": "Windows.Media.SpeechSynthesis",
        }
    finally:
        for obj in (reader, input_stream, stream, synth):
            if obj is None:
                continue
            try:
                obj.close()
            except Exception:
                pass


def synthesize_to_wav(
    text: str,
    target: Path,
    *,
    desired_gender: str | None,
    preferred_names: Iterable[str] = (),
    pace: int = 172,
    volume: float = 1.0,
    preferred_language: str = "en-GB",
) -> dict[str, str]:
    """Synchronously render modern Windows speech into a WAV file."""
    return asyncio.run(
        _synthesize_async(
            text,
            Path(target),
            desired_gender=desired_gender,
            preferred_names=preferred_names,
            pace=pace,
            volume=volume,
            preferred_language=preferred_language,
        )
    )
