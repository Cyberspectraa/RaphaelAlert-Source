"""v4.50 single-user state: retire temporary user profiles without losing test data."""
import json
from pathlib import Path
import tempfile
import unittest

from raphael.single_user_state import SingleUserState, AppStateError


class SingleUserStateTests(unittest.TestCase):
    def test_fresh_install_is_single_user_light_and_creates_no_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = SingleUserState(root)
            state.initialize()
            self.assertEqual(state.ui_theme(), "light")
            self.assertEqual(
                json.loads((root / "app_state.json").read_text(encoding="utf-8")),
                {"schema_version": 2, "ui_theme": "light"},
            )
            self.assertFalse((root / "profiles").exists())

    def test_existing_v4492_single_user_data_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = {"speech_rate": 181}
            (root / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
            (root / "twitch_oauth.dpapi").write_bytes(b"legacy-token")

            state = SingleUserState(root)
            state.initialize()

            self.assertEqual(state.ui_theme(), "raphael")
            self.assertEqual(json.loads((root / "settings.json").read_text(encoding="utf-8")), settings)
            self.assertEqual((root / "twitch_oauth.dpapi").read_bytes(), b"legacy-token")
            self.assertFalse((root / "profiles").exists())

    def test_v450_active_profile_is_folded_back_into_single_user_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.json").write_text(json.dumps({"speech_rate": 172}), encoding="utf-8")
            (root / "twitch_oauth.dpapi").write_bytes(b"old-token")
            profile = root / "profiles" / "p_friend"
            profile.mkdir(parents=True)
            active_settings = {
                "speech_rate": 196,
                "assistant_persona": "hyperactive_robot",
            }
            (profile / "settings.json").write_text(json.dumps(active_settings), encoding="utf-8")
            (profile / "twitch_oauth.dpapi").write_bytes(b"active-token")
            (root / "app_state.json").write_text(json.dumps({
                "schema_version": 1,
                "active_profile": "p_friend",
                "ui_theme": "dark",
                "profiles": [
                    {"id": "raphael", "name": "Raphael"},
                    {"id": "p_friend", "name": "Friend"},
                ],
            }), encoding="utf-8")

            state = SingleUserState(root)
            state.initialize()

            self.assertEqual(json.loads((root / "settings.json").read_text(encoding="utf-8")), active_settings)
            self.assertEqual((root / "twitch_oauth.dpapi").read_bytes(), b"active-token")
            self.assertEqual(
                json.loads((root / "settings.pre-profile-retirement.json").read_text(encoding="utf-8")),
                {"speech_rate": 172},
            )
            self.assertEqual((root / "twitch_oauth.pre-profile-retirement.dpapi").read_bytes(), b"old-token")
            self.assertTrue(profile.exists(), "Retired profile data remains available as rollback data")
            self.assertEqual(state.ui_theme(), "dark")
            self.assertEqual(
                json.loads((root / "app_state.json").read_text(encoding="utf-8")),
                {"schema_version": 2, "ui_theme": "dark"},
            )

    def test_active_profile_without_twitch_login_becomes_signed_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.json").write_text("{}", encoding="utf-8")
            (root / "twitch_oauth.dpapi").write_bytes(b"old-token")
            profile = root / "profiles" / "default"
            profile.mkdir(parents=True)
            (profile / "settings.json").write_text(json.dumps({"assistant_persona": "default"}), encoding="utf-8")
            (root / "app_state.json").write_text(json.dumps({
                "schema_version": 1,
                "active_profile": "default",
                "ui_theme": "light",
                "profiles": [{"id": "default", "name": "Default"}],
            }), encoding="utf-8")

            SingleUserState(root).initialize()

            self.assertFalse((root / "twitch_oauth.dpapi").exists())
            self.assertEqual((root / "twitch_oauth.pre-profile-retirement.dpapi").read_bytes(), b"old-token")

    def test_theme_is_global_and_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = SingleUserState(Path(tmp))
            state.initialize()
            state.set_ui_theme("system")
            self.assertEqual(state.ui_theme(), "system")
            self.assertEqual(SingleUserState(Path(tmp)).ui_theme(), "system")
            with self.assertRaises(AppStateError):
                state.set_ui_theme("neon")

    def test_invalid_old_profile_metadata_never_traverses_outside_data_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root.parent / "should-not-be-read-by-raphael"
            outside.mkdir(exist_ok=True)
            try:
                (outside / "settings.json").write_text(json.dumps({"speech_rate": 999}), encoding="utf-8")
                (root / "settings.json").write_text(json.dumps({"speech_rate": 180}), encoding="utf-8")
                (root / "app_state.json").write_text(json.dumps({
                    "schema_version": 1,
                    "active_profile": "../should-not-be-read-by-raphael",
                    "ui_theme": "raphael",
                    "profiles": [],
                }), encoding="utf-8")

                state = SingleUserState(root)
                state.initialize()

                self.assertEqual(
                    json.loads((root / "settings.json").read_text(encoding="utf-8")),
                    {"speech_rate": 180},
                )
                self.assertEqual(state.ui_theme(), "raphael")
                self.assertTrue((root / "app_state.profile-retirement-invalid.json").exists())
            finally:
                try:
                    (outside / "settings.json").unlink()
                    outside.rmdir()
                except OSError:
                    pass


if __name__ == "__main__":
    unittest.main()
