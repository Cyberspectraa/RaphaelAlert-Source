"""Neutral application UI themes for Raphael v4.50+."""
from __future__ import annotations

import os

UI_THEMES = ("light", "dark", "system", "raphael")

_PALETTES = {
    "light": {
        "bg": "#FFFFFF", "panel": "#F5F6F8", "card": "#FFFFFF",
        "text": "#171A1F", "muted": "#606773", "accent": "#2F6FED",
        "accent_text": "#FFFFFF", "footer": "#ECEFF3", "border": "#CCD2DA",
        "success_bg": "#E8F7EE", "success_text": "#176B3A",
        "warn_bg": "#FFF4DC", "warn_text": "#8A5700",
        "danger_bg": "#FCE9E7", "danger_text": "#9E2F25",
    },
    "dark": {
        "bg": "#111318", "panel": "#181B21", "card": "#20242C",
        "text": "#F2F4F7", "muted": "#AAB0BA", "accent": "#74A7FF",
        "accent_text": "#0D1420", "footer": "#0D0F13", "border": "#343A45",
        "success_bg": "#173C2A", "success_text": "#73E4AC",
        "warn_bg": "#443516", "warn_text": "#FFD37A",
        "danger_bg": "#48231F", "danger_text": "#FFAAA0",
    },
    "raphael": {
        "bg": "#0A0E14", "panel": "#111720", "card": "#171D26",
        "text": "#FFF5E8", "muted": "#B7A18C", "accent": "#FFB14D",
        "accent_text": "#241306", "footer": "#080B10", "border": "#5B371E",
        "success_bg": "#12382D", "success_text": "#54F0C0",
        "warn_bg": "#352315", "warn_text": "#FFD08A",
        "danger_bg": "#4C2118", "danger_text": "#FFAA82",
    },
}


def normalize_ui_theme(value) -> str:
    value = str(value).strip().lower() if isinstance(value, str) else ""
    return value if value in UI_THEMES else "light"


def system_prefers_dark() -> bool:
    if os.name != "nt":
        return False
    try:
        import winreg
        path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            value, _kind = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return int(value) == 0
    except Exception:
        return False


def resolve_ui_theme(value, system_dark: bool | None = None) -> str:
    mode = normalize_ui_theme(value)
    if mode != "system":
        return mode
    if system_dark is None:
        system_dark = system_prefers_dark()
    return "dark" if bool(system_dark) else "light"


def ui_palette(value, system_dark: bool | None = None) -> dict[str, str]:
    return dict(_PALETTES[resolve_ui_theme(value, system_dark=system_dark)])
