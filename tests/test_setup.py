"""Run the setup CLI against an installed fixture in a temporary HOME."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.plugin = self.home / ".config/omarchy/plugins/example.projects"
        (self.plugin / "native").mkdir(parents=True)
        for name in ("setup.py", "native/route.py", "native/projects.lua", "native/navigate"):
            shutil.copy2(ROOT / name, self.plugin / name)
        (self.plugin / "controller").mkdir()
        self.builder = self.plugin / "controller/build"
        self.builder.write_text('#!/bin/sh\n: > native/facets\n')
        self.builder.chmod(0o700)
        (self.plugin / "manifest.json").write_text(json.dumps({"id": self.plugin.name}))
        self.bindings = self.home / ".config/hypr/bindings.lua"
        self.bindings.parent.mkdir()
        self.before = b"-- Original bindings\r\n-- No final newline"
        self.bindings.write_bytes(self.before)
        self.bindings.chmod(0o640)
        self.state = self.home / ".local/state/omarchy-projects"
        self.menu = self.home / ".local/bin"
        # Only our stub is on PATH, so no test can reach the desktop's bar.
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.calls = self.home / "calls"
        self.plugins = self.home / "plugins.json"
        self.plugins.write_text(json.dumps([{"id": self.plugin.name, "enabled": True}]))
        omarchy = self.bin / "omarchy"
        omarchy.write_text("""#!/bin/sh
echo "$*" >> "$HOME/calls"
case "$*" in
    "bar put example.projects") [ -L "$HOME/.local/bin/uwsm-app" ] ;;
    "plugin list --json") /usr/bin/cat "$HOME/plugins.json" ;;
    *) exit 1 ;;
esac
""")
        omarchy.chmod(0o700)

    def cli(self, *args, success=True):
        result = subprocess.run([sys.executable, "-EsB", self.plugin / "setup.py", *args],
                                env={"HOME": str(self.home), "PATH": str(self.bin)},
                                cwd=self.home, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout + result.stderr

    def test_default_does_not_write_and_wrong_location_is_refused(self):
        self.assertIn("--apply", self.cli("install"))
        self.assertFalse((self.plugin / "native/facets").exists())
        self.assertEqual(self.bindings.read_bytes(), self.before)
        self.assertFalse((self.home / ".local").exists())
        (self.plugin / "manifest.json").write_text('{"id":"different.plugin"}')
        self.assertIn("different.plugin", self.cli("install", "--apply", success=False))
        self.assertFalse((self.home / ".local").exists())

    def test_build_failure_leaves_launchers_and_config_alone(self):
        self.builder.write_text("#!/bin/sh\nexit 1\n")
        self.cli("install", "--enable", "--apply", success=False)
        self.assertFalse(self.calls.exists())
        self.assertEqual(self.bindings.read_bytes(), self.before)
        self.assertFalse(self.state.exists())
        self.assertFalse(self.menu.exists())

    def test_bar_placement_is_opt_in(self):
        hint = "omarchy bar put example.projects"
        self.assertIn(hint, self.cli("install", "--enable"))
        self.assertEqual(self.bindings.read_bytes(), self.before)
        self.assertFalse(self.menu.exists())
        for _ in range(2):
            self.assertIn(hint, self.cli("install", "--apply"))
        self.assertIn(hint, self.cli("install", "--enable"))
        installed = self.bindings.read_bytes()
        self.assertIn("--enable requires install", self.cli("uninstall", "--enable", "--apply", success=False))
        self.assertEqual(self.bindings.read_bytes(), installed)
        self.assertFalse(self.calls.exists())

    def test_enable_places_and_verifies_on_first_and_repeat_install(self):
        for _ in range(2):
            self.assertIn("enabled on the bar", self.cli("install", "--enable", "--apply"))
        self.assertEqual(self.calls.read_text().splitlines(), ["bar put example.projects", "plugin list --json"] * 2)

    def test_enable_reports_failed_placement_before_checking_status(self):
        (self.bin / "omarchy").write_text("#!/bin/sh\necho \"$*\" >> \"$HOME/calls\"\nexit 1\n")
        failure = self.cli("install", "--enable", "--apply", success=False)
        self.assertIn("omarchy bar put example.projects", failure)
        self.assertEqual(self.calls.read_text().splitlines(), ["bar put example.projects"])

    def test_enable_detects_silent_failure_and_can_retry(self):
        for reply in ['[{"id":"example.projects","enabled":false},{"id":"other","enabled":true}]',
                      '[]', 'invalid JSON']:
            with self.subTest(reply=reply):
                self.plugins.write_text(reply)
                failure = self.cli("install", "--enable", "--apply", success=False)
                self.assertIn("Native setup completed", failure)
                self.assertIn("omarchy bar put example.projects", failure)
                self.assertTrue((self.menu / "uwsm-app").is_symlink())
        self.plugins.write_text(json.dumps([{"id": self.plugin.name, "enabled": True}]))
        self.assertIn("enabled on the bar", self.cli("install", "--enable", "--apply"))

    def test_round_trip_preserves_edits_modes_and_backups(self):
        self.cli("install", "--apply")
        self.assertTrue((self.plugin / "native/facets").exists())
        installed = self.bindings.read_bytes()
        self.assertTrue(installed.startswith(self.before))
        self.assertIn(b"/example.projects/native/projects.lua", installed)
        self.assertIn(b"io.open", installed)
        self.assertEqual(self.bindings.stat().st_mode & 0o777, 0o640)
        self.assertEqual({f.name for f in self.menu.iterdir()},
                         {"uwsm-app", "omarchy-launch-tui", "omarchy-agent", "omarchy-theme-set"})
        links = list((self.state / "bin").iterdir()) + list(self.menu.iterdir())
        self.assertIn(self.state / "bin/omarchy-launch-terminal", links)
        self.assertIn(self.state / "bin/omarchy-theme-set", links)
        self.assertTrue(all(p.readlink() == self.plugin / "native/route.py" for p in links))
        self.assertIn("No changes", self.cli("install", "--apply"))
        self.assertIn("Preview", self.cli("uninstall"))
        self.assertEqual(self.bindings.read_bytes(), installed)
        extra = b"-- More personal bindings\n"
        self.bindings.write_bytes(installed + extra)
        other = self.menu / "personal"
        other.write_text("untouched")
        self.cli("uninstall", "--apply")
        self.assertEqual(self.bindings.read_bytes(), self.before + b"\n" + extra)
        self.assertTrue(all(not p.is_symlink() for p in links))
        self.assertEqual(other.read_text(), "untouched")
        self.assertIn("No changes", self.cli("uninstall", "--apply"))
        self.assertCountEqual([p.read_bytes() for p in self.state.glob("backups/*/bindings.lua")],
                              [self.before, installed + extra])

    def test_unmodified_bindings_are_restored_byte_for_byte(self):
        self.cli("install", "--apply")
        self.cli("uninstall", "--apply")
        self.assertEqual(self.bindings.read_bytes(), self.before)

    def test_collision_detected_before_any_changes(self):
        self.menu.mkdir(parents=True)
        conflict = self.menu / "omarchy-agent"
        conflict.symlink_to(self.home / "missing-launcher")
        self.assertIn("conflict", self.cli("install", "--apply", success=False))
        self.assertTrue(conflict.is_symlink())
        self.assertEqual(self.bindings.read_bytes(), self.before)
        self.assertFalse(self.state.exists())

    def test_old_include_and_symlinked_config_are_refused(self):
        old = b'dofile("other/native/projects.lua")\n'
        self.bindings.write_bytes(old)
        self.cli("install", "--apply", success=False)
        self.assertEqual(self.bindings.read_bytes(), old)
        real = self.bindings.rename(self.home / "dotfile")
        self.bindings.symlink_to(real)
        self.cli("install", "--apply", success=False)
        self.assertTrue(self.bindings.is_symlink())
        self.assertEqual(real.read_bytes(), old)
        self.assertFalse(self.state.exists())

    def test_uninstall_refuses_replaced_alias_or_edited_block(self):
        self.cli("install", "--apply")
        installed = self.bindings.read_bytes()
        edited = installed.replace(b"if file then", b"if file ~= nil then")
        self.bindings.write_bytes(edited)
        self.cli("uninstall", "--apply", success=False)
        self.assertEqual(self.bindings.read_bytes(), edited)
        self.bindings.write_bytes(installed)
        alias = self.menu / "uwsm-app"
        alias.unlink()
        alias.write_text("personal wrapper")
        self.cli("uninstall", "--apply", success=False)
        self.assertEqual(alias.read_text(), "personal wrapper")
        self.assertEqual(self.bindings.read_bytes(), installed)
        self.assertTrue((self.menu / "omarchy-agent").is_symlink())
