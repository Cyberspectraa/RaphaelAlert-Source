"""Windows-owned Text-to-Speech capability setup for Raphael Alert.

Raphael never redistributes Microsoft voice files. When the user explicitly
chooses setup, Windows PowerShell asks for UAC elevation and
Add-WindowsCapability obtains the official en-GB Text-to-Speech feature through
Windows' normal servicing/Windows Update path.
"""
from __future__ import annotations

import base64
import os
import subprocess


UK_TTS_CAPABILITY = "Language.TextToSpeech~~~en-GB~0.0.1.0"
SPEECH_SETTINGS_URI = "ms-settings:speech"


def _creationflags() -> int:
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))


def capability_state(timeout: float = 20.0) -> str:
    """Return Installed, NotPresent or Unknown for the official UK TTS FOD."""
    if os.name != "nt":
        return "Unsupported"
    command = (
        f"(Get-WindowsCapability -Online -Name '{UK_TTS_CAPABILITY}' "
        "| Select-Object -ExpandProperty State)"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=max(5.0, float(timeout)),
            creationflags=_creationflags(),
        )
    except Exception:
        return "Unknown"
    if result.returncode != 0:
        return "Unknown"
    shown = str(result.stdout or "").strip()
    return shown or "Unknown"


def _elevated_install_script() -> str:
    """Build the outer PowerShell command used to launch the UAC-approved install."""
    inner = (
        "$ErrorActionPreference='Stop'; "
        f"Add-WindowsCapability -Online -Name '{UK_TTS_CAPABILITY}' | Out-Null"
    )
    encoded = base64.b64encode(inner.encode("utf-16le")).decode("ascii")
    return (
        "$p = Start-Process -FilePath 'powershell.exe' -Verb RunAs "
        f"-ArgumentList @('-NoProfile','-NonInteractive','-EncodedCommand','{encoded}') "
        "-Wait -PassThru; exit $p.ExitCode"
    )


def install_uk_tts_capability(timeout: float = 900.0) -> tuple[bool, str]:
    """Ask Windows to install the official UK Text-to-Speech capability.

    This intentionally triggers UAC. A rejected UAC prompt or servicing error is
    returned to the caller instead of being hidden.
    """
    if os.name != "nt":
        return False, "Windows voice setup is only available on Windows."
    if capability_state() == "Installed":
        return True, "The UK Windows Text-to-Speech capability is already installed."
    try:
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                _elevated_install_script(),
            ],
            capture_output=True,
            text=True,
            timeout=max(60.0, float(timeout)),
            creationflags=_creationflags(),
        )
    except subprocess.TimeoutExpired:
        return False, "Windows voice setup did not finish within the allowed time."
    except Exception as exc:
        return False, f"Windows voice setup could not start: {exc}"

    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        if detail:
            return False, f"Windows voice setup failed: {detail[:400]}"
        return False, "Windows voice setup was cancelled or failed."

    state = capability_state()
    if state == "Installed":
        return True, "Official UK Windows Text-to-Speech voices were installed."
    return True, "Windows completed voice setup. Restart Raphael if the modern Windows voice list does not refresh immediately."


def open_speech_settings() -> bool:
    """Open Windows Speech settings as a fallback/manual inspection path."""
    if os.name != "nt":
        return False
    try:
        os.startfile(SPEECH_SETTINGS_URI)  # type: ignore[attr-defined]
        return True
    except Exception:
        return False
