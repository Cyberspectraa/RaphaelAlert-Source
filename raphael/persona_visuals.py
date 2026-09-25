"""Original procedural capture visuals for assistant personas.

These renderers use only Tk Canvas primitives and deterministic mathematics.
They contain no extracted game art, textures, logos or character assets.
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
    """Minimal neutral orb with a voice-reactive waveform and orbit marks."""

    profile = "clean-orb-v1"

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

        under = "#07151B"
        dim = "#4E8FA2"
        cyan = "#8BE9F2"
        white = "#F4FEFF"
        active = _blend(dim, white, 0.28 + 0.72 * response * speaking_mix)

        # Quiet outer orbit.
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
            outline=_blend(dim, cyan, 0.55 + 0.45 * speaking_mix),
            width=max(1, int(1.5 * scale)), tags="frame",
        )

        # Sparse rotating ticks make the neutral visual feel alive without
        # becoming a character-specific magic seal.
        shown = max(4, int(12 * reveal))
        for i in range(shown):
            a = angle_degrees * 0.55 + i * 30.0
            r0 = radius * 1.08
            r1 = radius * (1.15 + 0.05 * speaking_mix)
            x0, y0 = _point(cx, cy, r0, a)
            x1, y1 = _point(cx, cy, r1, a)
            canvas.create_line(x0, y0, x1, y1, fill=under, width=max(3, int(4 * scale)), tags="frame")
            canvas.create_line(x0, y0, x1, y1, fill=cyan, width=max(1, int(1.5 * scale)), tags="frame")

        # Central waveform is driven by the actual TTS amplitude.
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
                fill=white if i == bar_count // 2 else cyan,
                width=max(1, int(2 * scale)), tags="frame",
            )

        core = size * (0.012 + 0.018 * response * speaking_mix) * scale
        canvas.create_oval(
            cx-core, cy-core, cx+core, cy+core,
            fill=white, outline=cyan, width=max(1, int(1.5 * scale)), tags="frame",
        )


class HyperactiveRobotRenderer:
    """Angular amber/cyan HUD with a central expressive robot eye."""

    profile = "robot-hud-v1"

    def __init__(self, settings: dict | None = None):
        self.settings = settings or {}

    def update_settings(self, settings: dict | None) -> None:
        self.settings = settings or {}

    def _bracket(self, canvas, cx, cy, radius, angle, color, width, scale):
        tangent = 11.0
        p0 = _point(cx, cy, radius, angle - tangent)
        p1 = _point(cx, cy, radius, angle)
        p2 = _point(cx, cy, radius * 0.88, angle)
        p3 = _point(cx, cy, radius, angle + tangent)
        canvas.create_line(*p0, *p1, *p2, fill="#1D1203", width=width + max(2, int(3*scale)), tags="frame")
        canvas.create_line(*p1, *p3, fill="#1D1203", width=width + max(2, int(3*scale)), tags="frame")
        canvas.create_line(*p0, *p1, *p2, fill=color, width=width, tags="frame")
        canvas.create_line(*p1, *p3, fill=color, width=width, tags="frame")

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
        pulse_gain = max(0.5, min(5.0, float(self.settings.get("overlay_pulse_gain", 1.9))))
        response = _clamp01(level * pulse_gain)
        jitter = math.sin(now * 17.0) * size * 0.0025 * response * speaking_mix
        cx += jitter

        under = "#1D1203"
        amber = "#FFB52E"
        yellow = "#FFE47A"
        cyan = "#77E6EE"
        white = "#FFFBEF"
        radius = size * (0.31 + 0.025 * response * speaking_mix) * scale

        # Four rotating targeting brackets.
        bracket_count = max(1, int(4 * reveal))
        for i in range(bracket_count):
            self._bracket(
                canvas, cx, cy, radius * 1.12,
                angle_degrees * 0.9 + i * 90.0,
                yellow if i % 2 == 0 else amber,
                max(1, int(2 * scale)),
                scale,
            )

        # Broken gear ring.
        teeth = max(6, int(20 * reveal))
        for i in range(teeth):
            a = inner_angle_degrees + i * 18.0
            long_tooth = i % 5 == 0
            r0 = radius * (0.84 if long_tooth else 0.90)
            r1 = radius * (1.01 if long_tooth else 0.97)
            x0, y0 = _point(cx, cy, r0, a)
            x1, y1 = _point(cx, cy, r1, a)
            canvas.create_line(x0, y0, x1, y1, fill=under, width=max(3, int(5 * scale)), tags="frame")
            canvas.create_line(x0, y0, x1, y1, fill=amber, width=max(1, int(2 * scale)), tags="frame")

        # Offset diamond frame keeps the silhouette mechanical rather than magical.
        diamond_r = radius * 0.69
        diamond = []
        for i in range(4):
            diamond.extend(_point(cx, cy, diamond_r, 45 + i * 90))
        canvas.create_polygon(*diamond, outline=under, fill="", width=max(4, int(6 * scale)), tags="frame")
        canvas.create_polygon(*diamond, outline=cyan, fill="", width=max(1, int(2 * scale)), tags="frame")

        # Central robot eye: wide while speaking, narrow while processing.
        eye_w = size * (0.17 + 0.06 * response * speaking_mix) * scale
        eye_h = size * (0.050 + 0.020 * speaking_mix + 0.020 * response) * scale
        canvas.create_rectangle(
            cx-eye_w, cy-eye_h, cx+eye_w, cy+eye_h,
            fill="#2B1A04", outline=under, width=max(4, int(6 * scale)), tags="frame",
        )
        canvas.create_rectangle(
            cx-eye_w+2, cy-eye_h+2, cx+eye_w-2, cy+eye_h-2,
            outline=yellow, width=max(1, int(2 * scale)), tags="frame",
        )
        iris = eye_h * (0.72 + 0.25 * response)
        canvas.create_oval(
            cx-iris, cy-iris, cx+iris, cy+iris,
            fill=white, outline=amber, width=max(1, int(2 * scale)), tags="frame",
        )

        # Voice meter below the eye.
        segments = 7
        active = max(1, int(round(segments * (0.18 + 0.82 * response * speaking_mix))))
        bar_y = cy + eye_h + size * 0.045 * scale
        bar_w = size * 0.026 * scale
        gap = size * 0.010 * scale
        start_x = cx - ((segments * bar_w + (segments - 1) * gap) / 2.0)
        for i in range(segments):
            x0 = start_x + i * (bar_w + gap)
            x1 = x0 + bar_w
            h = size * (0.018 + 0.012 * ((i % 3) / 2.0)) * scale
            fill = yellow if i < active else "#6B4A15"
            canvas.create_rectangle(x0, bar_y-h, x1, bar_y+h, fill=fill, outline=under, width=1, tags="frame")

        # Small antenna-like markers bounce with speech to sell the energetic motion.
        if reveal > 0.45:
            bounce = size * 0.025 * response * speaking_mix
            for side in (-1, 1):
                x0 = cx + side * radius * 0.48
                y0 = cy - radius * 0.74
                x1 = cx + side * radius * 0.64
                y1 = cy - radius * 0.98 - bounce
                canvas.create_line(x0, y0, x1, y1, fill=under, width=max(3, int(4 * scale)), tags="frame")
                canvas.create_line(x0, y0, x1, y1, fill=cyan, width=max(1, int(2 * scale)), tags="frame")
