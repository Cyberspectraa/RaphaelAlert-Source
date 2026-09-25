"""Local profile storage for v4.50+."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import tempfile
import uuid


class ProfileError(RuntimeError):
    pass


_VALID_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_THEMES = {"light", "dark", "system", "raphael"}


class ProfileStore:
    def __init__(self, data_dir: Path, defaults: dict):
        self.data_dir = Path(data_dir)
        self.defaults = dict(defaults) if isinstance(defaults, dict) else {}
        self.state_path = self.data_dir / "app_state.json"
        self.profiles_dir = self.data_dir / "profiles"
        self.legacy_settings_path = self.data_dir / "settings.json"
        self.legacy_backup_path = self.data_dir / "settings.backup.json"
        self.legacy_credentials_path = self.data_dir / "twitch_oauth.dpapi"
        self._state = None
        if self.state_path.is_file():
            self._state = self._read_state()

    @staticmethod
    def _name(value) -> str:
        if not isinstance(value, str):
            raise ProfileError("Invalid profile name")
        value = " ".join(value.strip().split())
        if not value or len(value) > 64 or any(ord(ch) < 32 for ch in value):
            raise ProfileError("Invalid profile name")
        return value

    @staticmethod
    def _id(value) -> str:
        if not isinstance(value, str) or not _VALID_ID.fullmatch(value):
            raise ProfileError("Unknown or invalid profile")
        return value

    def _dir(self, profile_id: str) -> Path:
        return self.profiles_dir / self._id(profile_id)

    def settings_path(self, profile_id: str) -> Path:
        return self._dir(profile_id) / "settings.json"

    def backup_path(self, profile_id: str) -> Path:
        return self._dir(profile_id) / "settings.backup.json"

    def credentials_path(self, profile_id: str) -> Path:
        return self._dir(profile_id) / "twitch_oauth.dpapi"

    @staticmethod
    def _atomic(path: Path, value: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", prefix=path.name + ".", suffix=".tmp",
            dir=path.parent, delete=False,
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

    def _validate(self, state) -> dict:
        if not isinstance(state, dict) or state.get("schema_version") != 1:
            raise ProfileError("Unsupported profile state")
        if state.get("ui_theme") not in _THEMES:
            raise ProfileError("Invalid application theme")
        rows = state.get("profiles")
        if not isinstance(rows, list) or not rows or len(rows) > 100:
            raise ProfileError("Invalid profile list")
        clean = []
        ids = set()
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"id", "name"}:
                raise ProfileError("Invalid profile entry")
            pid = self._id(row.get("id"))
            if pid in ids:
                raise ProfileError("Duplicate profile")
            ids.add(pid)
            clean.append({"id": pid, "name": self._name(row.get("name"))})
        active = self._id(state.get("active_profile"))
        if active not in ids:
            raise ProfileError("Active profile does not exist")
        return {
            "schema_version": 1,
            "active_profile": active,
            "ui_theme": state["ui_theme"],
            "profiles": clean,
        }

    def _read_state(self) -> dict:
        try:
            return self._validate(json.loads(self.state_path.read_text(encoding="utf-8")))
        except ProfileError:
            raise
        except Exception as exc:
            raise ProfileError("Profile state could not be read") from exc

    def _save(self) -> None:
        self._state = self._validate(self._state)
        self._atomic(self.state_path, json.dumps(self._state, indent=2))

    def _write_settings(self, profile_id: str, settings: dict) -> None:
        if not isinstance(settings, dict):
            raise ProfileError("Invalid profile settings")
        self._atomic(self.settings_path(profile_id), json.dumps(settings, indent=2))

    def initialize(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.profiles_dir.mkdir(parents=True, exist_ok=True)
        if self._state is not None:
            profile_id = self._state["active_profile"]
            self._dir(profile_id).mkdir(parents=True, exist_ok=True)
            if not self.settings_path(profile_id).exists():
                self._write_settings(profile_id, self.defaults)
            return

        existing = self.legacy_settings_path.is_file() or self.legacy_credentials_path.is_file()
        profile_id = "raphael" if existing else "default"
        profile_name = "Raphael" if existing else "Default"
        theme = "raphael" if existing else "light"
        self._dir(profile_id).mkdir(parents=True, exist_ok=True)

        settings = dict(self.defaults)
        for source in (self.legacy_settings_path, self.legacy_backup_path):
            if not source.is_file():
                continue
            try:
                loaded = json.loads(source.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    settings = loaded
                    break
            except Exception:
                continue
        self._write_settings(profile_id, settings)

        if existing and self.legacy_backup_path.is_file():
            try:
                shutil.copy2(self.legacy_backup_path, self.backup_path(profile_id))
            except OSError:
                pass
        if existing and self.legacy_credentials_path.is_file():
            try:
                shutil.copy2(self.legacy_credentials_path, self.credentials_path(profile_id))
            except OSError as exc:
                raise ProfileError("Could not migrate protected Twitch sign-in") from exc

        self._state = {
            "schema_version": 1,
            "active_profile": profile_id,
            "ui_theme": theme,
            "profiles": [{"id": profile_id, "name": profile_name}],
        }
        self._save()

    def _ready(self) -> None:
        if self._state is None:
            self.initialize()

    def list_profiles(self) -> list[dict]:
        self._ready()
        return [dict(row) for row in self._state["profiles"]]

    def active_profile(self) -> dict:
        self._ready()
        active = self._state["active_profile"]
        for row in self._state["profiles"]:
            if row["id"] == active:
                return dict(row)
        raise ProfileError("Active profile is unavailable")

    def active_settings_path(self) -> Path:
        return self.settings_path(self.active_profile()["id"])

    def active_backup_path(self) -> Path:
        return self.backup_path(self.active_profile()["id"])

    def active_credentials_path(self) -> Path:
        return self.credentials_path(self.active_profile()["id"])

    def ui_theme(self) -> str:
        self._ready()
        return self._state["ui_theme"]

    def set_ui_theme(self, theme: str) -> None:
        self._ready()
        if theme not in _THEMES:
            raise ProfileError("Unsupported application theme")
        self._state["ui_theme"] = theme
        self._save()

    def create_profile(self, name: str, copy_from: str | None = None) -> dict:
        self._ready()
        name = self._name(name)
        settings = dict(self.defaults)
        if copy_from is not None:
            source = self._id(copy_from)
            if source not in {p["id"] for p in self._state["profiles"]}:
                raise ProfileError("Source profile does not exist")
            try:
                loaded = json.loads(self.settings_path(source).read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    settings = loaded
            except Exception as exc:
                raise ProfileError("Could not copy profile settings") from exc
        profile_id = "p_" + uuid.uuid4().hex[:20]
        self._dir(profile_id).mkdir(parents=True, exist_ok=False)
        try:
            self._write_settings(profile_id, settings)
            row = {"id": profile_id, "name": name}
            self._state["profiles"].append(row)
            self._save()
            return dict(row)
        except Exception:
            shutil.rmtree(self._dir(profile_id), ignore_errors=True)
            raise

    def rename_profile(self, profile_id: str, name: str) -> dict:
        self._ready()
        profile_id = self._id(profile_id)
        name = self._name(name)
        for row in self._state["profiles"]:
            if row["id"] == profile_id:
                row["name"] = name
                self._save()
                return dict(row)
        raise ProfileError("Profile does not exist")

    def set_active(self, profile_id: str) -> None:
        self._ready()
        profile_id = self._id(profile_id)
        if profile_id not in {p["id"] for p in self._state["profiles"]}:
            raise ProfileError("Profile does not exist")
        self._state["active_profile"] = profile_id
        self._save()

    def delete_profile(self, profile_id: str) -> None:
        self._ready()
        profile_id = self._id(profile_id)
        if profile_id == self._state["active_profile"]:
            raise ProfileError("Switch profiles before deleting the active profile")
        if profile_id not in {p["id"] for p in self._state["profiles"]}:
            raise ProfileError("Profile does not exist")
        if len(self._state["profiles"]) <= 1:
            raise ProfileError("At least one profile is required")
        self._state["profiles"] = [p for p in self._state["profiles"] if p["id"] != profile_id]
        self._save()
        shutil.rmtree(self._dir(profile_id), ignore_errors=True)
