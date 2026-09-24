"""Visual-theme primitives for Raphael TTS v4.46.x.

The Great Sage renderer in this module is an original clean-room implementation.
It does not contain extracted Minecraft-mod code, textures, audio, animation data,
or other assets.  It uses ordinary 3D icosahedron mathematics and Tk Canvas
primitives so it can share Raphael's existing transparent overlay host.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

VISUAL_THEME_RAPHAEL = "raphael"
VISUAL_THEME_GREAT_SAGE = "great_sage"
VISUAL_THEMES = (VISUAL_THEME_RAPHAEL, VISUAL_THEME_GREAT_SAGE)
VISUAL_THEME_LABELS = {
    VISUAL_THEME_RAPHAEL: "Raphael",
    VISUAL_THEME_GREAT_SAGE: "Great Sage",
}


def normalize_visual_theme(value: object) -> str:
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "raphael": VISUAL_THEME_RAPHAEL,
        "classic": VISUAL_THEME_RAPHAEL,
        "classic_seal": VISUAL_THEME_RAPHAEL,
        "great_sage": VISUAL_THEME_GREAT_SAGE,
        "greatsage": VISUAL_THEME_GREAT_SAGE,
        "sage": VISUAL_THEME_GREAT_SAGE,
        "sage_core": VISUAL_THEME_GREAT_SAGE,
    }
    return aliases.get(text, VISUAL_THEME_RAPHAEL)


def visual_theme_label(value: object) -> str:
    return VISUAL_THEME_LABELS[normalize_visual_theme(value)]


@dataclass(slots=True)
class SagePalette:
    under: str = "#07151B"
    dim: str = "#3D8294"
    cyan: str = "#80E7F2"
    bright: str = "#E8FDFF"
    core: str = "#F5FFFF"
    processing: str = "#6AB8C8"


class GreatSageRenderer:
    """Original procedural Great Sage-inspired visual for a Tk Canvas.

    The renderer deliberately contains no mod assets.  Its geometry is a standard
    icosahedron plus projected circular orbit bands and radial dashes.  Speech
    amplitude changes radius/brightness/ray reach, giving the visual a real audio
    envelope rather than a looping animation.
    """

    profile = "great-sage-core-v1"

    def __init__(self, settings: dict | None = None):
        self.settings = settings or {}
        self.palette = SagePalette()
        self._vertices, self._edges = self._build_icosahedron()

    def update_settings(self, settings: dict | None) -> None:
        self.settings = settings or {}

    @staticmethod
    def _build_icosahedron():
        phi = (1.0 + math.sqrt(5.0)) / 2.0
        verts = []
        for a in (-1.0, 1.0):
            for b in (-phi, phi):
                verts.append((0.0, a, b))
                verts.append((a, b, 0.0))
                verts.append((b, 0.0, a))

        # Remove duplicates while preserving deterministic ordering.
        unique = []
        seen = set()
        for v in verts:
            key = tuple(round(x, 8) for x in v)
            if key not in seen:
                seen.add(key)
                unique.append(v)

        # Every icosahedron vertex has five neighbours at the shortest non-zero
        # pairwise distance.  Derive edges from geometry instead of embedding a
        # copied topology table.
        distances = []
        for i in range(len(unique)):
            for j in range(i + 1, len(unique)):
                a, b = unique[i], unique[j]
                d2 = sum((a[k] - b[k]) ** 2 for k in range(3))
                if d2 > 1e-9:
                    distances.append(d2)
        edge_d2 = min(distances)
        edges = []
        for i in range(len(unique)):
            for j in range(i + 1, len(unique)):
                a, b = unique[i], unique[j]
                d2 = sum((a[k] - b[k]) ** 2 for k in range(3))
                if abs(d2 - edge_d2) < 1e-6:
                    edges.append((i, j))
        return tuple(unique), tuple(edges)

    @staticmethod
    def _rotate(v, ax, ay, az):
        x, y, z = v
        cx, sx = math.cos(ax), math.sin(ax)
        cy, sy = math.cos(ay), math.sin(ay)
        cz, sz = math.cos(az), math.sin(az)

        y, z = y * cx - z * sx, y * sx + z * cx
        x, z = x * cy + z * sy, -x * sy + z * cy
        x, y = x * cz - y * sz, x * sz + y * cz
        return x, y, z

    @staticmethod
    def _project(v, cx, cy, radius):
        x, y, z = v
        perspective = 1.0 / max(0.58, 1.0 + z * 0.14)
        return cx + x * radius * perspective, cy + y * radius * perspective, z

    @staticmethod
    def _clamp01(value):
        return max(0.0, min(1.0, float(value)))

    @staticmethod
    def _blend(a: str, b: str, t: float) -> str:
        t = max(0.0, min(1.0, float(t)))
        ar, ag, ab = (int(a[i:i+2], 16) for i in (1, 3, 5))
        br, bg, bb = (int(b[i:i+2], 16) for i in (1, 3, 5))
        return "#%02X%02X%02X" % (
            int(ar + (br - ar) * t),
            int(ag + (bg - ag) * t),
            int(ab + (bb - ab) * t),
        )

    def _draw_projected_ring(self, canvas, cx, cy, radius, tilt_x, tilt_y, spin, color, width, reveal):
        segments = 48
        reveal = self._clamp01(reveal)
        shown = max(3, int(segments * reveal))
        points = []
        for i in range(shown + 1):
            t = (i / segments) * math.tau + spin
            v = (math.cos(t), math.sin(t), 0.0)
            v = self._rotate(v, tilt_x, tilt_y, 0.0)
            x, y, _ = self._project(v, cx, cy, radius)
            points.extend((x, y))
        if len(points) >= 4:
            canvas.create_line(*points, fill=self.palette.under, width=width + 4, smooth=True, tags="frame")
            canvas.create_line(*points, fill=color, width=width, smooth=True, tags="frame")

    def _draw_rays(self, canvas, cx, cy, radius, angle, intensity, reveal, scale):
        reveal = self._clamp01(reveal)
        intensity = self._clamp01(intensity)
        ray_count = max(4, int(12 * reveal))
        ray_color = self._blend(self.palette.dim, self.palette.bright, intensity)
        for i in range(ray_count):
            a = math.radians(angle * 0.72 + i * (360.0 / 12.0))
            wobble = 0.88 + 0.12 * math.sin(i * 2.17 + angle * 0.035)
            inner = radius * (1.08 + 0.03 * math.sin(i + angle * 0.02))
            outer = radius * (1.32 + 0.42 * intensity) * wobble
            # Three short dashes instead of one solid ray.
            for dash in range(3):
                f0 = dash / 3.0
                f1 = min(1.0, f0 + 0.16 + 0.05 * intensity)
                r0 = inner + (outer - inner) * f0
                r1 = inner + (outer - inner) * f1
                x0, y0 = cx + math.cos(a) * r0, cy + math.sin(a) * r0
                x1, y1 = cx + math.cos(a) * r1, cy + math.sin(a) * r1
                canvas.create_line(x0, y0, x1, y1, fill=self.palette.under, width=max(2, int(4 * scale)), tags="frame")
                canvas.create_line(x0, y0, x1, y1, fill=ray_color, width=max(1, int(1.5 * scale)), tags="frame")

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
        reveal = self._clamp01(reveal)
        level = self._clamp01(audio_level)
        if speaking_mix is None:
            speaking_mix = 1.0 if state == "speaking" else 0.0
        speaking_mix = self._clamp01(speaking_mix)

        cx = cy = size / 2.0
        base_radius = size * 0.235 * scale
        # Speech causes a restrained breathing response; processing still has a
        # tiny autonomous pulse so it never appears frozen.
        processing_breath = 0.025 * (0.5 + 0.5 * math.sin(now * 2.1))
        response = processing_breath * (1.0 - speaking_mix) + (0.03 + 0.13 * level) * speaking_mix
        radius = base_radius * (1.0 + response)
        brightness = self._clamp01(0.22 + 0.22 * speaking_mix + 0.56 * level * speaking_mix)

        ax = math.radians(17.0 + math.sin(now * 0.31) * 3.5)
        ay = math.radians(angle_degrees * 0.72)
        az = math.radians(inner_angle_degrees * 0.34)

        rotated = [self._rotate(v, ax, ay, az) for v in self._vertices]
        projected = [self._project(v, cx, cy, radius / 1.90) for v in rotated]

        edge_color = self._blend(self.palette.processing, self.palette.bright, brightness)
        # Draw back-facing edges first for a little natural depth variation.
        ordered_edges = sorted(self._edges, key=lambda e: (projected[e[0]][2] + projected[e[1]][2]))
        for i, j in ordered_edges:
            x0, y0, z0 = projected[i]
            x1, y1, z1 = projected[j]
            depth = self._clamp01(0.5 + 0.14 * ((z0 + z1) / 2.0))
            col = self._blend(self.palette.dim, edge_color, 0.35 + 0.65 * depth)
            canvas.create_line(x0, y0, x1, y1, fill=self.palette.under, width=max(3, int(5 * scale)), tags="frame")
            canvas.create_line(x0, y0, x1, y1, fill=col, width=max(1, int(1.8 * scale)), tags="frame")

        # Orbital structures are independent from the icosahedron's rotation so
        # the silhouette feels layered rather than like one rigid object.
        orbit_base = radius * 1.62
        orbit_intensity = self._clamp01(0.28 + 0.72 * (speaking_mix * (0.25 + 0.75 * level)))
        orbit_col = self._blend(self.palette.dim, self.palette.cyan, orbit_intensity)
        self._draw_projected_ring(canvas, cx, cy, orbit_base, math.radians(64), math.radians(10), math.radians(angle_degrees * 0.45), orbit_col, max(1, int(1.6 * scale)), reveal)
        self._draw_projected_ring(canvas, cx, cy, orbit_base * 1.08, math.radians(-48), math.radians(31), math.radians(-angle_degrees * 0.34), orbit_col, max(1, int(1.3 * scale)), reveal * 0.96)
        self._draw_projected_ring(canvas, cx, cy, orbit_base * 0.94, math.radians(20), math.radians(77), math.radians(inner_angle_degrees * 0.55), self._blend(self.palette.dim, self.palette.bright, orbit_intensity * 0.8), max(1, int(1.2 * scale)), reveal * 0.90)

        self._draw_rays(
            canvas, cx, cy, orbit_base,
            angle_degrees,
            intensity=(0.15 + 0.85 * level) * (0.35 + 0.65 * speaking_mix),
            reveal=reveal * (0.55 + 0.45 * speaking_mix),
            scale=scale,
        )

        # Small central point gives the speech envelope a crisp focal response.
        core_r = size * scale * (0.008 + 0.010 * speaking_mix + 0.020 * level * speaking_mix)
        halo_r = core_r * (2.2 + 1.4 * level)
        halo_col = self._blend(self.palette.dim, self.palette.bright, brightness)
        canvas.create_oval(cx-halo_r, cy-halo_r, cx+halo_r, cy+halo_r, outline=self.palette.under, width=max(3, int(4 * scale)), tags="frame")
        canvas.create_oval(cx-halo_r, cy-halo_r, cx+halo_r, cy+halo_r, outline=halo_col, width=max(1, int(2 * scale)), tags="frame")
        canvas.create_oval(cx-core_r, cy-core_r, cx+core_r, cy+core_r, fill=self.palette.core, outline=self.palette.bright, width=1, tags="frame")
