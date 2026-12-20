"""Exercise the updater with local Git repositories and a fake desktop."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import update


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, "-c", "user.name=Fixture",
                                    "-c", "user.email=test@example.invalid", *args],
                                   text=True, timeout=10).strip()


def commit(repo):
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "Fixture")
    return git(repo, "rev-parse", "HEAD")


class UpdateTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        commands = home / "bin"
        commands.mkdir()
        runtime = home / "run"
        runtime.mkdir(mode=0o700)
        self.enterContext(patch.dict(os.environ, clear=True, HOME=str(home), PATH=f"{commands}:/usr/bin",
                                     XDG_RUNTIME_DIR=str(runtime), OMARCHY_PATH="/usr/share/omarchy",
                                     GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1"))
        self.calls = home / "calls"
        self.calls.touch()
        omarchy = commands / "omarchy"
        omarchy.write_text("""#!/bin/sh
case "$1 $2" in
  "plugin validate") exec /usr/bin/omarchy-plugin-validate "$3" ;;
  "restart shell") echo "omarchy restart shell" >> "$HOME/calls" ;;
  *) exit 1 ;;
esac
""")
        omarchy.chmod(0o700)
        for name in ("omarchy-shell", "hyprctl"):
            stub = commands / name
            stub.write_text(f'#!/bin/sh\necho "{name} $*" >> "$HOME/calls"\n')
            stub.chmod(0o700)
        self.builder = commands / "build"
        self.builder.write_text("""#!/bin/sh
set -eu
echo build >> "$HOME/calls"
cp "$1/source" "$1/../native/facets"
chmod 700 "$1/../native/facets"
""")
        self.builder.chmod(0o700)

        self.upstream = home / "upstream.git"
        self.upstream.mkdir()
        git(self.upstream, "init", "-q", "-b", "main")
        (self.upstream / "native").mkdir()
        (self.upstream / "controller").mkdir()
        for name in (".gitignore", "manifest.json", "Facets.qml", "native/projects.lua", "native/navigate"):
            shutil.copy2(ROOT / name, self.upstream / name)
        self.source = self.upstream / "controller/source"
        self.source.write_text("original")
        self.before = commit(self.upstream)
        self.plugin = home / ".config/omarchy/plugins/io.github.ancelik.facets"
        git(home, "clone", "-q", self.upstream, self.plugin)
        self.controller = self.plugin / "native/facets"
        self.controller.write_text("original")
        self.controller.chmod(0o700)
        self.enterContext(patch.multiple(update, ROOT=self.plugin, REPOSITORY=str(self.upstream),
                                         BUILDER=self.builder))

    def assert_unchanged(self, calls=""):
        self.assertEqual(git(self.plugin, "rev-parse", "HEAD"), self.before)
        self.assertEqual(self.controller.read_text(), "original")
        self.assertEqual(self.calls.read_text(), calls)

    def test_fast_forward_uses_staged_sources_and_reloads_once(self):
        self.source.write_text("replacement")
        latest = commit(self.upstream)
        self.assertTrue(update.update())
        self.assertEqual(git(self.plugin, "rev-parse", "HEAD"), latest)
        self.assertEqual(git(self.plugin, "status", "--porcelain"), "")
        self.assertEqual(self.controller.read_text(), "replacement")
        self.assertTrue(os.access(self.controller, os.X_OK))
        self.assertEqual(self.calls.read_text().splitlines(), ["build", "omarchy-shell shell reloadPlugins"])

    def test_changed_qml_starts_a_fresh_shell_to_clear_cached_components(self):
        with (self.upstream / "Facets.qml").open("a") as widget:
            widget.write("\n// revised dropdown\n")
        commit(self.upstream)
        self.assertTrue(update.update())
        self.assertEqual(self.calls.read_text().splitlines(), ["build", "omarchy restart shell"])

    def test_changed_workspace_integration_also_reloads_hyprland(self):
        (self.upstream / "native/projects.lua").write_text("-- changed\n")
        commit(self.upstream)
        self.assertTrue(update.update())
        self.assertCountEqual(self.calls.read_text().splitlines(), [
            "build", "omarchy-shell shell reloadPlugins", "hyprctl reload", "hyprctl configerrors"])

    def test_no_change_skips_build_and_reload(self):
        self.assertFalse(update.update())
        self.assert_unchanged()

    def test_failed_build_keeps_installed_version(self):
        self.source.write_text("replacement")
        commit(self.upstream)
        self.builder.write_text('#!/bin/sh\necho partial > "$1/../native/facets"\nexit 1\n')
        with self.assertRaises(subprocess.CalledProcessError):
            update.update()
        self.assert_unchanged()
        self.assertEqual(git(self.plugin, "status", "--porcelain"), "")

    def test_missing_controller_after_build_blocks_installation(self):
        self.source.write_text("replacement")
        commit(self.upstream)
        self.builder.write_text("#!/bin/sh\nexit 0\n")
        with self.assertRaisesRegex(ValueError, "executable"):
            update.update()
        self.assert_unchanged()

    def test_invalid_qml_is_rejected_before_build(self):
        (self.upstream / "Facets.qml").write_text("import QtQuick\nItem {\n")
        commit(self.upstream)
        with self.assertRaises(subprocess.CalledProcessError):
            update.update()
        self.assert_unchanged()

    def test_symlink_in_update_never_reaches_checkout(self):
        (self.upstream / "link").symlink_to("Facets.qml")
        commit(self.upstream)
        with self.assertRaisesRegex(ValueError, "regular files"):
            update.update()
        self.assert_unchanged()

    def test_valid_manifest_for_another_plugin_never_reaches_build(self):
        manifest = self.upstream / "manifest.json"
        metadata = json.loads(manifest.read_text())
        metadata["id"] = "example.other"
        manifest.write_text(json.dumps(metadata))
        commit(self.upstream)
        with self.assertRaises(ValueError):
            update.update()
        self.assert_unchanged()

    def test_prebuilt_binary_in_upstream_is_rejected(self):
        (self.upstream / "native/facets").write_text("untrusted")
        git(self.upstream, "add", "-f", "native/facets")
        commit(self.upstream)
        with self.assertRaises(ValueError):
            update.update()
        self.assert_unchanged()

    def test_local_edits_are_preserved(self):
        self.source.write_text("replacement")
        commit(self.upstream)
        edited = self.plugin / "Facets.qml"
        edited.write_text("// local edit\n")
        with self.assertRaises(update.Blocked):
            update.update()
        self.assert_unchanged()
        self.assertEqual(edited.read_text(), "// local edit\n")

    def test_edit_during_build_blocks_installation(self):
        self.source.write_text("replacement")
        commit(self.upstream)
        edited = self.plugin / "Facets.qml"
        self.enterContext(patch.dict(os.environ, EDIT_FILE=str(edited)))
        self.builder.write_text(self.builder.read_text() + 'echo "// edit" > "$EDIT_FILE"\n')
        with self.assertRaises(update.Blocked):
            update.update()
        self.assert_unchanged(calls="build\n")
        self.assertEqual(edited.read_text(), "// edit\n")

    def test_divergent_history_is_preserved(self):
        (self.plugin / "local").write_text("customization")
        self.before = commit(self.plugin)
        self.source.write_text("replacement")
        commit(self.upstream)
        with self.assertRaises(update.Blocked):
            update.update()
        self.assert_unchanged()

    def test_wrong_origin_is_refused_before_fetch(self):
        git(self.plugin, "remote", "set-url", "origin", str(self.upstream.parent / "missing.git"))
        with self.assertRaises(update.Blocked):
            update.update()
        self.assert_unchanged()

    def test_other_branch_is_preserved(self):
        git(self.plugin, "switch", "-qc", "custom")
        with self.assertRaises(update.Blocked):
            update.update()
        self.assert_unchanged()
        self.assertEqual(git(self.plugin, "branch", "--show-current"), "custom")
