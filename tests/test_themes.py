from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import themes


class ThemeTests(unittest.TestCase):
    def test_live_and_fixed_themes_are_independent(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(themes, "CURRENT", root / "system"))
        self.enterContext(patch.object(themes, "USER", root / "settings"))
        palette = themes.CURRENT / "theme/colors.toml"
        palette.parent.mkdir(parents=True)
        palette.write_text('accent = "#010203"')
        a, b = root / "a", root / "b"
        themes.update(a, "")
        themes.update(b, "catppuccin-latte")
        original = (b / "colors.toml").read_bytes()
        self.assertIn(b'#eff1f5', original)
        self.assertIn(b'#eff1f5', (b / "shell.toml").read_bytes())
        self.assertNotIn(b"{{", (b / "shell.toml").read_bytes())
        rev = (a / "revision").read_bytes()
        palette.write_text('accent = "#050607"')
        themes.update(a, "")
        themes.update(b, "catppuccin-latte")
        self.assertNotEqual(rev, (a / "revision").read_bytes())
        self.assertEqual(palette.read_bytes(), (a / "colors.toml").read_bytes())
        self.assertEqual(original, (b / "colors.toml").read_bytes())
        themes.update(b, "")
        self.assertEqual(palette.read_bytes(), (b / "colors.toml").read_bytes())
        with self.assertRaises(ValueError):
            themes.update(b, "../system")

    def test_project_theme_and_return_use_ipc_only(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(themes, "CURRENT", root / "system"))
        palette = themes.CURRENT / "theme"
        palette.mkdir(parents=True)
        (palette / "colors.toml").write_bytes(b"main")
        (themes.CURRENT / "background").write_bytes(b"original")
        project = root / "pinned"
        project.mkdir()
        (project / "colors.toml").write_bytes(b"project")
        (project / "wallpaper").write_bytes(b"preview")
        with patch.object(themes.subprocess, "run") as send:
            themes.apply(project)
            themes.apply(None)
        self.assertEqual([call.args[0][1:] for call in send.call_args_list], [
            ["shell", "applyTheme", "cHJvamVjdA==", ""],
            ["background", "setInstant", str(project / "wallpaper")],
            ["shell", "applyTheme", "bWFpbg==", ""],
            ["background", "setInstant", str(themes.CURRENT / "background")],
        ])
        self.assertEqual((themes.CURRENT / "background").read_bytes(), b"original")
        self.assertEqual((palette / "colors.toml").read_bytes(), b"main")

    def test_switch_uses_one_native_wallpaper_reveal_with_fallback(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(themes, "CURRENT", root / "system"))
        palette = themes.CURRENT / "theme"
        palette.mkdir(parents=True)
        (palette / "colors.toml").write_bytes(b"main")
        (themes.CURRENT / "background").write_bytes(b"original")
        pinned = root / "pinned"
        pinned.mkdir()
        (pinned / "colors.toml").write_bytes(b"project")
        (pinned / "wallpaper").write_bytes(b"preview")
        with patch.object(themes.subprocess, "run") as send:
            send.return_value.returncode = 0
            themes.apply(pinned, transition=True)
            themes.apply(None, transition=True)
            for call, path, encoded in zip(send.call_args_list,
                    (pinned / "wallpaper", themes.CURRENT / "background"),
                    ("cHJvamVjdA==", "bWFpbg=="), strict=True):
                self.assertEqual(call.args[0][1:], ["background", "themeTransition", "",
                                                     str(path), str(path), encoded, ""])
            send.reset_mock()
            send.return_value.returncode = 1
            themes.apply(pinned, transition=True)
            self.assertEqual([c.args[0][2] for c in send.call_args_list],
                             ["themeTransition", "applyTheme", "setInstant"])
