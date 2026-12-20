"""Opt-in native integration for an installed Facets plugin."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from native.route import COMMANDS


ROOT = Path(__file__).resolve().parent
MENU = ("uwsm-app", "omarchy-launch-tui", "omarchy-agent", "omarchy-theme-set")


def include(plugin_id):
    # The leading newline is part of our block, even if the file ends without one.
    return f'''
-- BEGIN omarchy-projects integration
do
  local path = os.getenv("HOME") .. "/.config/omarchy/plugins/{plugin_id}/native/projects.lua"
  local file = io.open(path, "r")
  if file then
    file:close()
    if o and o.workspaces and not o.projects then dofile(path) end
  end
end
-- END omarchy-projects integration
'''.encode()


def replace_bindings(path, before, after, mode):
    # Stage in the same directory so readers see a complete Lua file.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(after)
            temp.flush()
            os.fchmod(temp.fileno(), mode)
            if path.is_symlink() or path.read_bytes() != before:
                raise ValueError(f"File changed during setup: {path}")
            staged.replace(path)
        except BaseException:
            staged.unlink(missing_ok=True)
            raise


def change_link(path, target, create):
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)
    elif path.is_symlink() and path.readlink() == target:
        path.unlink()
    else:
        raise ValueError(f"Launcher changed during setup: {path}")


def setup(install, apply, enable=False):
    home = Path.home()
    plugin_id = json.loads((ROOT / "manifest.json").read_text()).get("id")
    if not isinstance(plugin_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", plugin_id):
        raise ValueError("Invalid plugin ID in manifest.json")
    expected = home / ".config/omarchy/plugins" / plugin_id
    if ROOT != expected:
        raise ValueError(f"Run setup.py from the plugin installed at {expected}")

    # The bar can need repair even when the native integration is up to date.
    setup_native(home, plugin_id, install, apply)
    if not install:
        return
    put = ["omarchy", "bar", "put", plugin_id]
    if not enable:
        if apply:
            print(f"To show Facets on the bar, run {' '.join(put)}")
        return
    if not apply:
        print(f"With --apply, setup will run {' '.join(put)} and verify that the widget is enabled.")
        return

    # 'bar put' preserves existing placement and can exit successfully even
    # when the shell was unavailable. Confirm placement with the shell.
    try:
        subprocess.run(put, check=True, stdout=subprocess.DEVNULL)
        plugins = json.loads(subprocess.check_output(["omarchy", "plugin", "list", "--json"]))
        if not isinstance(plugins, list) or not any(
            isinstance(entry, dict) and entry.get("id") == plugin_id and entry.get("enabled") is True
            for entry in plugins
        ):
            raise ValueError(f"Omarchy did not report {plugin_id} as enabled")
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise ValueError(f"Native setup completed, but bar activation could not be verified ({error}). "
                         f"With Omarchy running, retry {' '.join(put)}") from error
    print("Facets is enabled on the bar.")


def setup_native(home, plugin_id, install, apply):
    target = ROOT / "native/route.py"
    if install and (not os.access(target, os.X_OK) or not (ROOT / "native/projects.lua").is_file()):
        raise ValueError("Installation needs an executable native/route.py and native/projects.lua")

    bindings = home / ".config/hypr/bindings.lua"
    state = home / ".local/state/omarchy-projects"
    shortcuts = state / "bin"
    menu = home / ".local/bin"
    backups = state / "backups"
    for directory in (bindings.parent, state, shortcuts, menu, backups):
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ValueError(f"Expected a regular directory: {directory}")
    info = bindings.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"Expected a regular file without symbolic or hard links: {bindings}")
    before = bindings.read_bytes()
    block = include(plugin_id)
    start, marker, end = before.partition(block)
    # Keep later additions on a fresh line when the original lacked a final newline.
    if start and end and not start.endswith(b"\n") and not end.startswith(b"\n"):
        start += b"\n"
    original = start + end
    if re.search(rb"omarchy-projects|projects\.lua|native\.projects", original, re.I):
        raise ValueError(f"Existing, modified or duplicate Facets integration in {bindings}")
    after = before if marker else before + block
    if not install:
        after = original

    links = [shortcuts / name for name in COMMANDS] + [menu / name for name in MENU]
    # This directory takes precedence on Hyprland's PATH.
    if install and shortcuts.exists() and any(p not in links for p in shortcuts.iterdir()):
        raise ValueError(f"Unexpected entries in {shortcuts}")
    changes = []
    for path in links:
        if path.is_symlink() or path.exists():
            if not marker or not path.is_symlink() or path.readlink() != target:
                raise ValueError(f"Launcher conflict, refusing to replace or remove {path}")
            if not install:
                changes.append(path)
        elif install:
            changes.append(path)
    if install:
        builder = ROOT / "controller/build"
        if not os.access(builder, os.X_OK) or not os.access(ROOT / "native/navigate", os.X_OK):
            raise ValueError("Missing executable controller/build or native/navigate")
        print(f"Build the Go controller offline at {ROOT / 'native/facets'}")
        if apply:
            # Build before making any change to launchers or personal bindings.
            subprocess.run([builder], cwd=ROOT, check=True)
    if before == after and not changes:
        if install and not apply:
            print("Preview only. Add --apply to rebuild the controller.")
            return
        print("No changes needed to launchers or bindings.")
        return

    if before != after:
        print(f"Back up {bindings} under {backups}")
        print(f"{'Append' if install else 'Remove'} the guarded include for {ROOT / 'native/projects.lua'}")
    print(f"{'Create' if install else 'Remove'} the following launcher links to {target}:")
    for path in changes:
        print(f"  {path}")
    if install:
        print("Facet apps can edit shared files. Opening a facet can create empty")
        print("mount-point directories for private app and credential storage in your home.")
        print("See session.py for the paths and README.md for the account boundaries.")
        print("On reload, Facets adds Super+Page Up/Down only where free.")
    print("These aliases route app launches and theme choices by facet. No automatic reloads.")
    if not apply:
        print("Preview only. Add --apply to approve these changes.")
        return

    if before != after:
        backups.mkdir(parents=True, mode=0o700, exist_ok=True)
        backup = Path(tempfile.mkdtemp(dir=backups)) / "bindings.lua"
        backup.write_bytes(before)
        print(f"Backup saved at {backup}")
    done = []
    try:
        for path in changes:
            change_link(path, target, install)
            done.append(path)
        if before != after:
            replace_bindings(bindings, before, after, stat.S_IMODE(info.st_mode))
    except BaseException:
        for path in reversed(done):
            change_link(path, target, not install)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "uninstall"))
    parser.add_argument("--apply", action="store_true", help="approve the changes (default is preview only)")
    parser.add_argument("--enable", action="store_true", help="also place Facets on the bar (install only)")
    options = parser.parse_args()
    if options.enable and options.action != "install":
        parser.error("--enable requires install")
    try:
        setup(options.action == "install", options.apply, options.enable)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Setup stopped: {error}\n")
