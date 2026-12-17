"""Provision only empty facet keyrings. No app credentials cross the session boundary."""
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time

KEY = re.compile(rb"[0-9a-f]{64}")
SERVICE = "org.freedesktop.secrets"
ROOT = "/org/freedesktop/secrets"


def _crypt(action, facet, data):
    option = "--with-key=host" if action == "encrypt" else "--refuse-null"
    result = subprocess.run(["/usr/bin/systemd-creds", "--user", "--no-ask-password",
                             "--name=facets-" + facet, option, action, "-", "-"],
                            input=data, capture_output=True, check=True, timeout=5)
    return result.stdout


def _store(folder, sealed):
    # Publish the complete file without replacing an existing key.
    import tempfile
    with tempfile.NamedTemporaryFile(dir=folder) as f:
        f.write(sealed)
        f.flush()
        os.fsync(f.fileno())
        os.link(f.name, folder / "keyring.cred")
    fd = os.open(folder, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def prepare(folder):
    """Host only. The sealed key sits outside both the app home and /profile."""
    from registry import _private, _read, valid_id

    facet = folder.name
    if not valid_id(facet):
        raise ValueError("Invalid facet")
    _private(folder)
    path = folder / "keyring.cred"
    store = folder / "home/.local/share/keyrings"
    for parent in (folder / "home", folder / "home/.local", store.parent, store):
        if os.path.lexists(parent) and not stat.S_ISDIR(parent.lstat().st_mode):
            raise ValueError("Unsafe keyring directory")
    managed = os.path.lexists(path)
    if store.exists() and any(store.iterdir()):
        # Never adopt someone else's keyring, even one with no default alias.
        if not managed:
            return None
        if not (store / "login.keyring").is_file():
            raise ValueError("Managed keyring missing")
    if not managed:
        key = secrets.token_hex(32).encode("ascii")
        try:
            sealed = _crypt("encrypt", facet, key)
            if not secrets.compare_digest(_crypt("decrypt", facet, sealed), key):
                raise ValueError("Could not verify keyring credential")
        except (FileNotFoundError, subprocess.SubprocessError):
            # A desktop without user-scoped credentials keeps normal GNOME
            # setup. Never fall back to an empty password.
            return None
        _store(folder, sealed)
        return key
    key = _crypt("decrypt", facet, _read(path, 16384))
    if not KEY.fullmatch(key):
        raise ValueError("Invalid keyring credential")
    return key


def _call(dest, path, method, *args):
    return subprocess.check_output(["/usr/bin/gdbus", "call", "--session", "--dest", dest,
                                    "--object-path", path, "--method", method, *args],
                                   text=True, timeout=2, stderr=subprocess.DEVNULL).strip()


def unlock(key):
    """Facet only. Unlock before apps or portal activation can start another daemon."""
    if not KEY.fullmatch(key):
        raise ValueError("Missing keyring credential")
    subprocess.run(["/usr/bin/gnome-keyring-daemon", "--unlock", "--components=secrets"],
                   input=key, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=3, check=True)
    # The daemon forks and may exit successfully even for a wrong password.
    # Poll D-Bus itself first so the status check cannot race service activation.
    for _ in range(50):
        if _call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                 "org.freedesktop.DBus.NameHasOwner", SERVICE) == "(true,)":
            break
        time.sleep(0.02)
    else:
        raise RuntimeError("Keyring did not start")
    if _call(SERVICE, ROOT + "/collection/login", "org.freedesktop.DBus.Properties.Get",
             "org.freedesktop.Secret.Collection", "Locked") != "(<false>,)":
        raise RuntimeError("Keyring is locked")


if __name__ == "__main__":
    if not os.environ.get("PROJECT_ID") or os.environ.get("DBUS_SESSION_BUS_ADDRESS") != (
            "unix:path=" + os.environ["XDG_RUNTIME_DIR"] + "/bus"):
        raise SystemExit(1)
    unlock(sys.stdin.buffer.read(65))
