"""Start the actual Facets bootstrap in disposable homes with no host bus, network or display."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from native import keyrings

PORTAL = ".config/xdg-desktop-portal"
CONFIG = "hyprland-portals.conf"
RINGS = ".local/share/keyrings"


@unittest.skipUnless(os.environ.get("OMARCHY_PROJECTS_TEST_BWRAP") == "1",
                     "set OMARCHY_PROJECTS_TEST_BWRAP=1 for real mounts")
class FacetDefaultsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / "home"
        self.home.mkdir(mode=0o700)

    def boot(self, check="", key=None, **env):
        # Replace only the app broker. Exercise the private settings and
        # D-Bus activation before any GUI app has been launched.
        broker = self.root / "server.py"
        broker.write_text('''import os, subprocess, sys
from pathlib import Path
def call(dest, path, method, *args):
    return subprocess.check_output(["/usr/bin/gdbus", "call", "--session",
          "--dest", dest, "--object-path", path, "--method", method, *args],
          timeout=8, text=True).strip()
def owner(name):
    return call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                "org.freedesktop.DBus.NameHasOwner", name) == "(true,)"
''' + check)
        cmd = [
            "/usr/bin/bwrap", "--unshare-all", "--as-pid-1", "--die-with-parent", "--clearenv",
            "--bind", "/", "/", "--dev-bind", "/dev", "/dev",
            "--perms", "1777", "--tmpfs", "/dev/shm", "--proc", "/proc", "--tmpfs", "/tmp",
            "--tmpfs", "/run/user", "--perms", "0700", "--dir", "/run/user/fixture",
            "--perms", "0700", "--dir", "/run/user/facets",
            "--bind", self.home, "/run/user/fixture-home",
            "--ro-bind", ROOT / "native", "/run/user/facets/project/native",
            "--ro-bind", broker, "/run/user/facets/project/native/server.py",
            "--chdir", "/run/user/fixture-home",
        ]
        if key is not None:
            env["FACETS_UNLOCK"] = "1"
        for name, value in dict(PATH="/usr/bin", LANG="C.UTF-8", HOME="/run/user/fixture-home",
                                PROJECT_ID="a", XDG_RUNTIME_DIR="/run/user/fixture",
                                XDG_CURRENT_DESKTOP="Hyprland", XDG_SESSION_TYPE="wayland",
                                QT_QPA_PLATFORM="offscreen", **env).items():
            cmd += ["--setenv", name, value]
        result = subprocess.run(cmd + ["--", "/run/user/facets/project/native/start"], capture_output=True,
                                timeout=20, text=True, input=key.decode() if key else "")
        self.assertEqual(result.returncode, 0, result.stderr[-2500:])

    def test_private_portal_activates_folio(self):
        self.boot('''
version = call("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
               "org.freedesktop.DBus.Properties.Get", "org.freedesktop.portal.FileChooser", "version")
assert "uint32" in version, version
assert owner("org.freedesktop.impl.portal.desktop.folio")
''')
        path = self.home / PORTAL / CONFIG
        self.assertIn("org.freedesktop.impl.portal.FileChooser=folio;gtk", path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_preserve_private_portal_preferences(self):
        folder = self.home / PORTAL
        folder.mkdir(parents=True)
        generic = folder / "portals.conf"
        generic.write_text("[preferred]\ndefault=gtk\n")
        self.boot()
        self.assertFalse((folder / CONFIG).exists())
        generic.rename(folder / CONFIG)
        self.boot()
        self.assertEqual((folder / CONFIG).read_text(), "[preferred]\ndefault=gtk\n")

    def test_no_writes_via_linked_portal_folder(self):
        (self.home / ".config").mkdir()
        (self.home / "custom").mkdir()
        (self.home / PORTAL).symlink_to("../custom")
        self.boot()
        self.assertFalse(list((self.home / "custom").iterdir()))

    def test_auto_unlock_survives_new_broker_and_isolates_synthetic_items(self):
        check = '''
assert "FACETS_UNLOCK" not in os.environ
assert owner("org.freedesktop.secrets")
alias = call("org.freedesktop.secrets", "/org/freedesktop/secrets",
             "org.freedesktop.Secret.Service.ReadAlias", "default")
assert "/collection/login" in alias, alias
def lookup():
    return subprocess.run(["/usr/bin/secret-tool", "lookup", "dummy", "test"],
                          capture_output=True, timeout=3).stdout
'''
        for name in ("a", "b"):
            folder = self.root / name
            folder.mkdir(mode=0o700)
            self.home = folder / "home"
            self.home.mkdir(mode=0o700)
            key = keyrings.prepare(folder)
            if key is None:
                self.skipTest("User-scoped systemd credentials unavailable")
            self.assertEqual((folder / "keyring.cred").stat().st_mode & 0o777, 0o600)
            self.assertNotIn(key, (folder / "keyring.cred").read_bytes())
            self.boot(check + '''
assert not lookup()
subprocess.run(["/usr/bin/secret-tool", "store", "--label=Test", "dummy", "test"],
               input=b"disposable", check=True, timeout=4)
assert lookup() == b"disposable"
assert lookup() == b"disposable"
''', key=key)
            self.assertNotIn(b"disposable", (self.home / RINGS / "login.keyring").read_bytes())
            restarted = keyrings.prepare(folder)
            self.assertTrue(restarted == key)
            self.boot(check + 'assert lookup() == b"disposable"\n', key=restarted)


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.root / "a"
        self.store = self.folder / "home" / RINGS
        self.store.mkdir(parents=True)
        self.folder.chmod(0o700)
        self.sealed = self.folder / "keyring.cred"
        self.crypt = self.enterContext(patch.object(keyrings, "_crypt"))

    def test_existing_user_keyrings_are_untouched(self):
        original = self.store / "login.keyring"
        original.write_bytes(b"existing")
        self.assertIsNone(keyrings.prepare(self.folder))
        self.assertEqual(original.read_bytes(), b"existing")
        self.assertFalse(self.sealed.exists())
        self.crypt.assert_not_called()

    def test_failed_decryption_never_replaces_existing_credential(self):
        self.sealed.write_bytes(b"existing")
        self.crypt.side_effect = subprocess.CalledProcessError(1, "systemd-creds")
        with self.assertRaises(subprocess.CalledProcessError):
            keyrings.prepare(self.folder)
        self.crypt.assert_called_once_with("decrypt", "a", b"existing")
        self.assertEqual(self.sealed.read_bytes(), b"existing")

    def test_unavailable_encryption_leaves_native_setup(self):
        self.crypt.side_effect = FileNotFoundError()
        self.assertIsNone(keyrings.prepare(self.folder))
        self.assertFalse(self.sealed.exists())
        self.assertFalse(list(self.store.iterdir()))

    def test_never_overwrite_on_race_or_follow_links(self):
        self.sealed.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            keyrings._store(self.folder, b"replacement")
        self.assertEqual(self.sealed.read_bytes(), b"existing")
        self.store.rename(self.root / "outside")
        self.store.symlink_to(self.root / "outside")
        with self.assertRaises(ValueError):
            keyrings.prepare(self.folder)
        self.crypt.assert_not_called()

    def test_reject_empty_password_before_running_daemon(self):
        with patch.object(subprocess, "run") as run:
            with self.assertRaises(ValueError):
                keyrings.unlock(b"")
            run.assert_not_called()
