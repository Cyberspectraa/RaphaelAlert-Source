"""Optional offline-generated, full-sentence personalised Raphael recordings.

Character Voice Lab exports a normal .voicepack.zip. Speech is matched against
manifest line text (not filenames) after safe case/spacing normalization.
This deliberately has no runtime speech synthesis or AI dependency.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import unicodedata
import zipfile
from pathlib import Path


def speech_key(value) -> str:
    return unicodedata.normalize(
        "NFKC", re.sub(r"\s+", " ", str(value or "")).strip()
    ).casefold()


class PersonalizedVoicePack:
    def __init__(self):
        self.close()

    def close(self):
        previous = getattr(self, "archive", None)
        if previous is not None:
            try:
                previous.close()
            except Exception:
                pass
        self.archive = None
        self.signature = None
        self.lines = {}
        self.by_text = {}
        self.cache_key = ""

    def load(self, path_value, validate):
        """Load on first use; revalidate whenever the source zip changes."""
        raw = str(path_value or "").strip()
        if not raw:
            self.close()
            return
        path = Path(raw).expanduser()
        try:
            stat = path.stat()
            signature = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
        except OSError:
            self.close()
            return
        if self.archive and self.signature == signature:
            return

        self.close()
        verdict = validate(path)
        if not verdict.get("valid"):
            return

        archive = zipfile.ZipFile(path, "r")
        try:
            manifest_bytes = archive.read("manifest.json")
            manifest = json.loads(manifest_bytes.decode("utf-8"))
            if str(manifest.get("character", {}).get("id", "")).casefold() != "raphael":
                raise ValueError("The personalized voice pack must belong to Raphael")
            lines = {}
            by_text = {}
            for row in manifest["lines"]:
                line_id = str(row.get("id") or "").strip()
                text = speech_key(row.get("text"))
                if not line_id or not text:
                    continue
                if text in by_text:
                    raise ValueError("Duplicate personalized announcement text")
                lines[line_id] = row
                by_text[text] = line_id
            self.archive = archive
            self.signature = signature
            self.lines = lines
            self.by_text = by_text
            self.cache_key = hashlib.sha256(
                manifest_bytes + str(stat.st_size).encode("ascii")
            ).hexdigest()[:16]
        except Exception:
            archive.close()
            raise

    def match(self, spoken):
        """Find a complete, exact pre-generated sentence or None."""
        return self.by_text.get(speech_key(spoken))

    def wav(self, line_id, ffmpeg, cache_root):
        if not self.archive or line_id not in self.lines:
            raise ValueError("Personalized recording is not available")

        folder = Path(cache_root) / ("personalized_" + self.cache_key)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / (str(line_id) + ".wav")
        if target.is_file() and target.stat().st_size > 128:
            return target

        fd, name = tempfile.mkstemp(prefix="raphael_personal_", suffix=".wav")
        os.close(fd)
        temp = Path(name)
        try:
            proc = subprocess.run(
                [
                    ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", "pipe:0", "-vn", "-ac", "1",
                    "-ar", "48000", "-c:a", "pcm_s16le", str(temp),
                ],
                input=self.archive.read(str(self.lines[line_id]["file"])),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=30,
            )
            if proc.returncode != 0 or not temp.is_file() or temp.stat().st_size < 128:
                detail = proc.stderr.decode("utf-8", errors="replace")[:250]
                raise RuntimeError("Could not decode personalised recording: " + detail)
            folder.mkdir(parents=True, exist_ok=True)
            os.replace(temp, target)
            return target
        finally:
            temp.unlink(missing_ok=True)
