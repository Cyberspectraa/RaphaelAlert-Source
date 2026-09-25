"""Single-user application state and one-time retirement of v4.50 test profiles."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import tempfile


_THEMES = {"light", "dark", "system", "raphael"}
_VALID_PROFILE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class AppStateError(RuntimeError):
    pass


class SingleUserState:
    """Own global UI state while keeping Raphael's runtime single-user.

    Early private v4.50 builds briefly introduced multiple local user profiles.
    When one of those builds has been used, the active profile is folded back
    into the normal root settings/credential files exactly once. The profiles
    directory itself is deliberately left untouched as rollback data.
    """

    def __init__(self, data_dir: Path):
        self.data_dir = Path(data_dir)
        self.state_path = self.data_dir / "app_state.json"
        self.settings_path = self.data_dir / "settings.json"
        self.credentials_path = self.data_dir / "twitch_oauth.dpapi"
        self.settings_retirement_backup = self.data_dir / "settings.pre-profile-retirement.json"
        self.credentials_retirement_backup = self.data_dir / "twitch_oauth.pre-profile-retirement.dpapi"
        self.invalid_state_backup = self.data_dir / "app_state.profile-retirement-invalid.json"
        self.migration_messages: list[str] = []
        self._state: dict | None = None

    @staticmethod
    def _atomic_text(path: Path, value: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=path.name + ".",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        )
        temp_path = Path(handle.name)
        try:
            with handle:
                handle.write(value)
                handle.flush()
            temp_path.replace(path)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    @staticmethod
    def _atomic_bytes(path: Path, value: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=path.name + ".",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        )
        temp_path = Path(handle.name)
        try:
            with handle:
                handle.write(value)
                handle.flush()
            temp_path.replace(path)
        except Exception:
            temp_path.unlink(missing_ok=True)
            raise

    @staticmethod
    def _theme(value, fallback="light") -> str:
        value = str(value or "").strip().lower()
        return value if value in _THEMES else fallback

    def _single_user_default_theme(self) -> str:
        return "raphael" if (self.settings_path.is_file() or self.credentials_path.is_file()) else "light"

    def _write_v2(self, theme: str) -> None:
        self._state = {"schema_version": 2, "ui_theme": self._theme(theme, self._single_user_default_theme())}
        self._atomic_text(self.state_path, json.dumps(self._state, indent=2))

    def _read_json_dict(self, path: Path) -> dict | None:
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else None
        except Exception:
            return None

    def _backup_once(self, source: Path, target: Path) -> None:
        if source.is_file() and not target.exists():
            shutil.copy2(source, target)

    def _retire_profile_state(self, state: dict) -> None:
        active = state.get("active_profile")
        if not isinstance(active, str) or not _VALID_PROFILE_ID.fullmatch(active):
            raise AppStateError("Invalid active profile in retired v4.50 state")
        rows = state.get("profiles")
        if not isinstance(rows, list) or active not in {
            row.get("id") for row in rows if isinstance(row, dict)
        }:
            raise AppStateError("Retired v4.50 active profile is unavailable")

        theme = self._theme(state.get("ui_theme"), self._single_user_default_theme())
        profile_dir = self.data_dir / "profiles" / active
        profile_settings = profile_dir / "settings.json"
        profile_credentials = profile_dir / "twitch_oauth.dpapi"

        active_settings = self._read_json_dict(profile_settings)
        if active_settings is not None:
            self._backup_once(self.settings_path, self.settings_retirement_backup)
            self._atomic_text(self.settings_path, json.dumps(active_settings, indent=2))
            self.migration_messages.append(
                f"retired v4.50 profiles: active settings '{active}' restored to single-user storage"
            )
        else:
            self.migration_messages.append(
                f"retired v4.50 profiles: active settings '{active}' unavailable; existing single-user settings preserved"
            )

        # Match the active profile's sign-in state. Preserve the previous root
        # credential once so rollback remains possible.
        self._backup_once(self.credentials_path, self.credentials_retirement_backup)
        if profile_credentials.is_file():
            self._atomic_bytes(self.credentials_path, profile_credentials.read_bytes())
            self.migration_messages.append(
                f"retired v4.50 profiles: active Twitch sign-in '{active}' restored to single-user storage"
            )
        else:
            self.credentials_path.unlink(missing_ok=True)
            self.migration_messages.append(
                f"retired v4.50 profiles: active profile '{active}' had no Twitch sign-in; single-user Twitch is signed out"
            )

        self._write_v2(theme)
        self.migration_messages.append(
            "retired v4.50 profiles: profiles directory preserved as rollback data and is no longer used"
        )

    def _recover_invalid_state(self, raw_text: str | None) -> None:
        if raw_text is not None and not self.invalid_state_backup.exists():
            try:
                self._atomic_text(self.invalid_state_backup, raw_text)
            except Exception:
                pass
        theme = self._single_user_default_theme()
        try:
            parsed = json.loads(raw_text) if raw_text is not None else {}
            if isinstance(parsed, dict):
                theme = self._theme(parsed.get("ui_theme"), theme)
        except Exception:
            pass
        self._write_v2(theme)
        self.migration_messages.append(
            "retired v4.50 profiles: invalid profile metadata ignored; existing single-user data preserved"
        )

    def initialize(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.state_path.is_file():
            self._write_v2(self._single_user_default_theme())
            return

        raw_text = None
        try:
            raw_text = self.state_path.read_text(encoding="utf-8")
            state = json.loads(raw_text)
        except Exception:
            self._recover_invalid_state(raw_text)
            return

        if not isinstance(state, dict):
            self._recover_invalid_state(raw_text)
            return

        if state.get("schema_version") == 2:
            theme = state.get("ui_theme")
            if theme not in _THEMES or set(state) != {"schema_version", "ui_theme"}:
                self._recover_invalid_state(raw_text)
                return
            self._state = {"schema_version": 2, "ui_theme": theme}
            return

        if state.get("schema_version") == 1:
            try:
                self._retire_profile_state(state)
            except Exception:
                self._recover_invalid_state(raw_text)
            return

        self._recover_invalid_state(raw_text)

    def _ready(self) -> None:
        if self._state is None:
            self.initialize()

    def ui_theme(self) -> str:
        self._ready()
        return str(self._state["ui_theme"])

    def set_ui_theme(self, theme: str) -> None:
        self._ready()
        theme = str(theme or "").strip().lower()
        if theme not in _THEMES:
            raise AppStateError("Unsupported application theme")
        self._write_v2(theme)
