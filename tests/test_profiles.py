"""v4.50 profile storage contract: safe migration, isolation and switching."""
import json
from pathlib import Path
import tempfile
import unittest

from raphael.profiles import ProfileStore, ProfileError


class ProfileStoreTests(unittest.TestCase):
    def _store(self, root: Path, defaults=None):
        return ProfileStore(root, defaults or {"speech_rate": 172, "overlay_enabled": True})

    def test_existing_v4492_install_migrates_to_raphael_without_deleting_legacy_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy_settings = root / "settings.json"
            legacy_oauth = root / "twitch_oauth.dpapi"
            original = {"speech_rate": 181, "overlay_enabled": False}
            legacy_settings.write_text(json.dumps(original), encoding="utf-8")
            legacy_oauth.write_bytes(b"encrypted-fixture")

            store = self._store(root)
            store.initialize()

            active = store.active_profile()
            self.assertEqual(active["name"], "Raphael")
            self.assertEqual(store.ui_theme(), "raphael")
            self.assertEqual(json.loads(store.active_settings_path().read_text(encoding="utf-8")), original)
            self.assertEqual(store.active_credentials_path().read_bytes(), b"encrypted-fixture")
            self.assertTrue(legacy_settings.exists())
            self.assertTrue(legacy_oauth.exists())

            # Migration is idempotent and must not create a second Raphael profile.
            store.initialize()
            self.assertEqual([p["name"] for p in store.list_profiles()], ["Raphael"])

    def test_fresh_install_uses_default_profile_and_light_theme(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = self._store(root)
            store.initialize()
            self.assertEqual(store.active_profile()["name"], "Default")
            self.assertEqual(store.ui_theme(), "light")
            self.assertEqual(
                json.loads(store.active_settings_path().read_text(encoding="utf-8")),
                {"speech_rate": 172, "overlay_enabled": True},
            )
            self.assertFalse(store.active_credentials_path().exists())

    def test_duplicate_copies_settings_not_twitch_login_and_can_be_switched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = self._store(root)
            store.initialize()
            source = store.active_profile()["id"]
            store.active_credentials_path().write_bytes(b"encrypted-fixture")
            created = store.create_profile("Streamer Two", copy_from=source)
            self.assertEqual(created["name"], "Streamer Two")
            self.assertEqual(
                json.loads(store.settings_path(created["id"]).read_text(encoding="utf-8")),
                {"speech_rate": 172, "overlay_enabled": True},
            )
            self.assertFalse(store.credentials_path(created["id"]).exists())
            store.set_active(created["id"])
            self.assertEqual(store.active_profile()["id"], created["id"])
            self.assertEqual(ProfileStore(root, {}).active_profile()["name"], "Streamer Two")

    def test_rename_delete_and_validation_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = self._store(root)
            store.initialize()
            original = store.active_profile()["id"]
            second = store.create_profile("Second")
            renamed = store.rename_profile(second["id"], "Renamed")
            self.assertEqual(renamed["name"], "Renamed")
            with self.assertRaises(ProfileError):
                store.delete_profile(original)
            with self.assertRaises(ProfileError):
                store.create_profile("   ")
            with self.assertRaises(ProfileError):
                store.set_active("../escape")
            store.set_active(second["id"])
            store.delete_profile(original)
            self.assertEqual([p["name"] for p in store.list_profiles()], ["Renamed"])

    def test_ui_theme_is_global_and_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(Path(tmp))
            store.initialize()
            store.set_ui_theme("dark")
            self.assertEqual(store.ui_theme(), "dark")
            self.assertEqual(ProfileStore(Path(tmp), {}).ui_theme(), "dark")
            with self.assertRaises(ProfileError):
                store.set_ui_theme("neon")


if __name__ == "__main__":
    unittest.main()
