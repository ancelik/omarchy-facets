#!/usr/bin/python -EsB
"""Launcher aliases for Hyprland shortcuts and Omarchy's native app library."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

_SHORTCUTS = {
    "omacalc": ("app", "omacalc"),
    "omarchy-launch-terminal": ("terminal",),
    "omarchy-launch-terminal-tmux": ("tmux",),
    "omarchy-launch-terminal-herdr": ("herdr",),
    "omarchy-launch-files": ("files",),
    "omarchy-launch-files-cwd": ("files",),
    "omarchy-launch-editor": ("editor",),
    "omarchy-launch-1password": ("app", "1password"),
    "omarchy-launch-signal": ("app", "signal-desktop"),
    "omarchy-launch-spotify": ("desktop", "Spotify.desktop"),
}
COMMANDS = (*_SHORTCUTS, "uwsm-app", "omarchy-agent", "omarchy-launch-browser", "omarchy-theme-set",
            "omarchy-launch-tui", "omarchy-launch-or-focus-tui", "omarchy-launch-or-focus",
            "omarchy-launch-webapp", "omarchy-launch-or-focus-webapp")


def request(name, args):
    """Only redirect known launch forms. System tools use the same helpers."""
    if name == "omarchy-theme-set":
        # The shell's image picker calls this by name. Omarchy's headless
        # installation and refresh jobs must continue to use the system setter.
        if any(os.environ.get("OMARCHY_THEME_" + flag) == "1"
               for flag in ("HEADLESS", "OFFLINE", "SKIP_BACKGROUND")):
            return None
        return "theme", args
    if name in _SHORTCUTS and not args:
        kind, *values = _SHORTCUTS[name]
        return kind, values
    if name == "uwsm-app":
        # Menu, dock and app grid. Agents panel omits the second "--".
        if args[:2] == ["--", "gtk-launch"]:
            return "desktop", args[3:] if args[2:3] == ["--"] else args[2:]
        if args in (["--", "omawrite"], ["--", "obsidian"]):
            return "app", args[1:]
    if name == "omarchy-launch-terminal" and len(args) == 1 and re.fullmatch(r"--pid=[0-9]+", args[0]):
        return "terminal", []  # Never look up a host cwd inside a project.
    if name == "omarchy-launch-browser":
        return ("private", args[1:]) if args[:1] == ["--private"] else ("chrome", args)
    if name in ("omarchy-launch-webapp", "omarchy-launch-or-focus-webapp"):
        return "webapp", args
    if name == "omarchy-launch-or-focus" and args == ["^obsidian$", "uwsm-app -- obsidian"]:
        # Match this stock binding literally. Never evaluate the command text.
        return "app", ["obsidian"]
    if name in ("omarchy-launch-tui", "omarchy-launch-or-focus-tui"):
        # Explicit editor paths and titled administrative terminals belong to the host.
        if args and not args[0].startswith("--") and args[1:2] != ["--"]:
            return "tui", args
    if name == "omarchy-agent":
        if not args or args == ["--pick"]:
            return "agent", []
        if args[:1] == ["--agent"] and len(args) >= 2 and (
                len(args) == 2 or args[2:] == ["--app-id=org.omarchy." + args[1]]):
            return "agent", [args[1]]
    return None


def deliver(kind, args):
    # Import only when needed. In particular, uwsm-app ping and non-desktop
    # callers don't need a session or even an XDG_RUNTIME_DIR.
    import projects

    projects.STATE.mkdir(mode=0o700, exist_ok=True)
    with (projects.STATE / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX if kind == "theme" else fcntl.LOCK_SH)
        workspace = json.loads(projects.hypr("activeworkspace", "-j"))
        if not isinstance(workspace, dict) or not isinstance(workspace.get("name"), str):
            raise ValueError("Could not identify current workspace")
        project, _ = projects.context(workspace)
        if project != projects.selected():
            raise RuntimeError("Workspace transition in progress")
        if project == "main":
            return False
        if kind == "theme":
            projects.pin_theme(project, args)
        else:
            projects.send(project, kind, args)
        return True


def main(name, args):
    if name not in COMMANDS:
        return 2
    if not os.environ.get("PROJECT_ID"):
        target = request(name, args)
        if target and os.environ.get("XDG_RUNTIME_DIR"):
            try:
                if deliver(*target):
                    return 0
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                # A failed project launch must never silently open the host profile.
                # No untrusted title, URL, app ID or error text in notifications.
                message = ("Couldn’t apply this theme to the active facet." if target[0] == "theme" else
                           "Couldn’t launch this app. Check that the facet is open and the app is available.")
                subprocess.run(["/usr/bin/omarchy-notification-send", "Facets", message],
                               timeout=5, check=False)
                return 1
    # Preserve the original argument vector and avoid looking up our alias again.
    executable = "/usr/bin/" + name
    os.execv(executable, [executable, *args])


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[0]).name, sys.argv[1:]))
