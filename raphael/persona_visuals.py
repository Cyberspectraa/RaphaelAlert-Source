"""Original procedural capture visuals for assistant personas.

Default and Hyperactive Robot deliberately share the same clean orb geometry.
Their identity is separated by palette; Raphael keeps its own classic seal.
"""
from __future__ import annotations

import math


def _clamp01(value):
    return max(0.0, min(1.0, float(value)))


def _blend(a: str, b: str, t: float) -> str:
    t = _clamp01(t)
    ar, ag, ab = (int(a[i:i+2], 16) for i in (1, 3, 5))
    br, bg, bb = (int(b[i:i+2], 16) for i in (1, 3, 5))
    return "#%02X%02X%02X" % (
        int(ar + (br - ar) * t),
        int(ag + (bg - ag) * t),
        int(ab + (bb - ab) * t),
    )


def _point(cx, cy, radius, degrees):
    r = math.radians(degrees)
    return cx + math.cos(r) * radius, cy + math.sin(r) * radius


class DefaultVisualRenderer:
    """Minimal voice-reactive orb/waveform used by the neutral persona."""

    profile = "clean-orb-v2"
    palette = {
        "under": "#07151B",
        "dim": "#4E8FA2",
        "accent": "#8BE9F2",
        "highlight": "#F4FEFF",
    }

    def __init__(self, settings: dict | None = None):
        self.settings = settings or {}

    def update_settings(self, settings: dict | None) -> None:
        self.settings = settings or {}

    def draw(
        self,
        canvas,
        *,
        size: int,
        state: str,
        now: float,
        angle_degrees: float,
        inner_angle_degrees: float,
        audio_level: float,
        scale: float = 1.0,
        reveal: float = 1.0,
        speaking_mix: float | None = None,
    ) -> None:
        state = str(state or "idle").lower()
        if state not in ("processing", "speaking"):
            return
        scale = max(0.05, float(scale))
        reveal = _clamp01(reveal)
        level = _clamp01(audio_level)
        if speaking_mix is None:
            speaking_mix = 1.0 if state == "speaking" else 0.0
        speaking_mix = _clamp01(speaking_mix)

        cx = cy = size / 2.0
        radius = size * 0.305 * scale
        pulse_gain = max(0.5, min(5.0, float(self.settings.get("overlay_pulse_gain", 1.9))))
        response = _clamp01(level * pulse_gain)
        breath = (0.5 + 0.5 * math.sin(now * 2.0)) * (1.0 - speaking_mix)
        radius *= 1.0 + 0.018 * breath + 0.055 * response * speaking_mix

        under = self.palette["under"]
        dim = self.palette["dim"]
        accent = self.palette["accent"]
        highlight = self.palette["highlight"]
        active = _blend(dim, highlight, 0.28 + 0.72 * response * speaking_mix)

        # Outer and inner orbit.
        canvas.create_oval(
            cx-radius, cy-radius, cx+radius, cy+radius,
            outline=under, width=max(3, int(5 * scale)), tags="frame",
        )
        canvas.create_oval(
            cx-radius, cy-radius, cx+radius, cy+radius,
            outline=active, width=max(1, int(2 * scale)), tags="frame",
        )

        inner = radius * 0.70
        canvas.create_oval(
            cx-inner, cy-inner, cx+inner, cy+inner,
            outline=under, width=max(2, int(4 * scale)), tags="frame",
        )
        canvas.create_oval(
            cx-inner, cy-inner, cx+inner, cy+inner,
            outline=_blend(dim, accent, 0.55 + 0.45 * speaking_mix),
            width=max(1, int(1.5 * scale)), tags="frame",
        )

        # Sparse rotating ticks.
        shown = max(4, int(12 * reveal))
        for i in range(shown):
            a = angle_degrees * 0.55 + i * 30.0
            r0 = radius * 1.08
            r1 = radius * (1.15 + 0.05 * speaking_mix)
            x0, y0 = _point(cx, cy, r0, a)
            x1, y1 = _point(cx, cy, r1, a)
            canvas.create_line(x0, y0, x1, y1, fill=under, width=max(3, int(4 * scale)), tags="frame")
            canvas.create_line(x0, y0, x1, y1, fill=accent, width=max(1, int(1.5 * scale)), tags="frame")

        # Central waveform driven by TTS amplitude.
        bar_count = 9
        spacing = size * 0.025 * scale
        max_h = size * (0.045 + 0.085 * response * speaking_mix) * scale
        for i in range(bar_count):
            offset = i - (bar_count - 1) / 2
            envelope = 1.0 - abs(offset) / (bar_count / 2.0)
            phase = 0.55 + 0.45 * math.sin(now * 5.2 + i * 0.82)
            height = max(size * 0.012 * scale, max_h * (0.34 + 0.66 * envelope * phase))
            x = cx + offset * spacing
            canvas.create_line(
                x, cy-height, x, cy+height,
                fill=under, width=max(4, int(5 * scale)), tags="frame",
            )
            canvas.create_line(
                x, cy-height, x, cy+height,
                fill=highlight if i == bar_count // 2 else accent,
                width=max(1, int(2 * scale)), tags="frame",
            )

        core = size * (0.012 + 0.018 * response * speaking_mix) * scale
        canvas.create_oval(
            cx-core, cy-core, cx+core, cy+core,
            fill=highlight, outline=accent, width=max(1, int(1.5 * scale)), tags="frame",
        )


class HyperactiveRobotRenderer(DefaultVisualRenderer):
    """The Default orb geometry recoloured for the energetic robot persona."""

    profile = "clean-orb-robot-v1"
    palette = {
        "under": "#241606",
        "dim": "#9B6A17",
        "accent": "#FFB62E",
        "highlight": "#FFF3B0",
    }
