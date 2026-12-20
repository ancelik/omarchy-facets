"""App colors, managed-policy preservation and targeted live refresh."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch.dict(os.environ, XDG_RUNTIME_DIR="/nonexistent"):
    import projects
    import session
    import themes
from native import app_theme, launch


class AppThemeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.main = self.root / "system/theme"
        self.main.mkdir(parents=True)
        self.facet = self.root / "facet"
        self.enterContext(patch.object(themes, "CURRENT", self.main.parent))
        self.enterContext(patch.object(themes, "USER", self.root / "user"))

    def test_pin_custom_color_and_follow_main(self):
        (self.main / "chromium.theme").write_text(" 4,05, 6\n")
        (self.main / "qtengine.colors").write_text("system")
        (self.main / "light.mode").touch()
        custom = themes.USER / "themes/catppuccin-latte"
        custom.mkdir(parents=True)
        (custom / "chromium.theme").write_text("1,2,3\n")
        self.assertTrue(themes.update(self.facet, "catppuccin-latte"))
        self.assertEqual(json.loads((self.facet / "color.json").read_bytes()),
                         {"BrowserThemeColor": "#010203", "BrowserColorScheme": "device"})
        self.assertIn("ColorScheme=Omarchy", (self.facet / "qtengine.colors").read_text())
        self.assertFalse(themes.update(self.facet, "catppuccin-latte"))
        self.assertTrue(themes.update(self.facet, ""))
        self.assertEqual((self.facet / "color.json").read_bytes(), themes.browser_color(b"4,5,6"))
        self.assertEqual((self.facet / "qtengine.colors").read_text(), "system")
        self.assertTrue((self.facet / "light.mode").is_file())
        self.assertTrue(themes.update(self.facet, "catppuccin"))
        self.assertFalse((self.facet / "light.mode").exists())

    def test_reject_injected_and_unusable_color_values(self):
        for invalid in (b'', b'256,1,2', b'-1,0,0', b'1,2,3", "Other": true'):
            self.assertEqual(json.loads(themes.browser_color(invalid)),
                             {"BrowserThemeColor": "#1c2027", "BrowserColorScheme": "device"})
        self.assertIsNone(session.OMARCHY_COLOR.fullmatch(b'{"BrowserThemeColor":"#010203","Extra":1}'))
        self.assertIsNone(session.OMARCHY_COLOR.fullmatch(b'{"BrowserThemeColor":"#010203"}'))
        self.assertIsNotNone(session.OMARCHY_COLOR.fullmatch(themes.browser_color(b'1,2,3')))

    def test_notify_only_matching_broker_when_files_change(self):
        with patch.object(projects, "STATE", self.root), patch.object(projects, "send") as send:
            projects.update_theme("a", "")
            projects.update_theme("a", "")
            send.assert_called_once_with("a", "theme", [])
            send.side_effect = RuntimeError("old broker")
            projects.update_theme("b", "")
            send.assert_called_with("b", "theme", [])
        self.assertEqual(launch.command("theme", []),
                         ["/usr/bin/python", "-IB", "/run/user/facets/project/native/app_theme.py"])
        with self.assertRaises(ValueError):
            launch.command("theme", ["arbitrary"])

    def test_refresh_only_live_default_profile(self):
        settings = self.root / ".local/state/omarchy/current/theme"
        settings.mkdir(parents=True)
        (settings / "colors.toml").touch()
        profile = self.root / ".config/google-chrome"
        profile.mkdir(parents=True)
        with patch.object(Path, "home", return_value=self.root), patch.object(app_theme, "run") as run, \
                patch.object(app_theme, "BROWSERS", [("google-chrome", sys.executable, "/browser")]):
            app_theme.refresh(startup=True)
            run.assert_called_once_with("/usr/bin/omarchy-theme-set-gnome")
            (profile / "SingletonLock").symlink_to("test-" + str(os.getpid()))
            app_theme.refresh()
            self.assertFalse(any(c.args[0] == "/browser" for c in run.call_args_list))
            with socket.socket(socket.AF_UNIX) as sock:
                sock.bind(str(profile / "SingletonSocket"))
                self.assertFalse(app_theme.running(profile, "/usr/bin/true"))
                app_theme.refresh()
                run.assert_any_call("/usr/bin/omarchy-theme-set-foot")
                run.assert_called_with("/browser", "--refresh-platform-policy", "--no-startup-window")

    def test_unavailable_overlay_does_not_block_apps_or_hide_policies(self):
        themes.update(self.facet, "")
        with patch.object(session, "stock_color", return_value=False):
            self.assertFalse(session.browser_mounts(self.facet, self.facet))
        with patch.object(session, "stock_color", return_value=True), patch.object(session.subprocess, "run") as probe:
            probe.return_value.returncode = 1
            self.assertFalse(session.browser_mounts(self.facet, self.facet))
            (self.facet / "browser/extra.json").touch()
            with self.assertRaises(ValueError):
                session.browser_mounts(self.facet, self.facet)

    @unittest.skipUnless(os.environ.get("OMARCHY_PROJECTS_TEST_BWRAP") == "1",
                         "set OMARCHY_PROJECTS_TEST_BWRAP=1 for real mounts")
    def test_live_color_replacement_and_other_policies(self):
        # Simulate a system policy rewrite and a facet change in the same
        # running namespace. All inputs here are synthetic temporary files.
        self.main.joinpath("chromium.theme").write_text("1,2,3")
        themes.update(self.facet, "")
        managed = self.root / "managed"
        managed.mkdir()
        (managed / "color.json").write_text("host")
        (managed / "other.json").write_text("keep")
        with patch.object(session, "MANAGED", [managed]), patch.object(session, "stock_color", return_value=True):
            opts = session.browser_mounts(self.facet, Path("/theme"))
        self.assertIn("--ro-overlay", opts)
        script = """
from pathlib import Path
import sys
d = Path(sys.argv[1])
def report():
    print((d / 'color.json').read_text().strip(), flush=True)
assert (d / 'other.json').read_text() == 'keep'
report()
input()
assert (d / 'new.json').read_text() == 'new'
report()
input()
report()
"""
        cmd = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--ro-bind", "/usr", "/usr",
               "--symlink", "usr/lib", "/lib64", "--symlink", "usr/lib", "/lib",
               "--ro-bind", self.facet, "/theme", *opts, "--", "/usr/bin/python", "-IB", "-c", script, managed]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
            try:
                self.assertEqual(proc.stdout.readline(), themes.browser_color(b"1,2,3"))
                (managed / "replace").write_text("changed")
                (managed / "replace").replace(managed / "color.json")
                (managed / "new.json").write_text("new")
                proc.stdin.write(b"\n")
                proc.stdin.flush()
                self.assertEqual(proc.stdout.readline(), themes.browser_color(b"1,2,3"))
                (self.main / "chromium.theme").write_text("7,8,9")
                themes.update(self.facet, "")
                self.assertEqual(proc.communicate(b"\n", timeout=5)[0], themes.browser_color(b"7,8,9"))
                self.assertEqual(proc.returncode, 0)
            finally:
                if proc.poll() is None:
                    proc.terminate()
        self.assertEqual((managed / "color.json").read_text(), "changed")
