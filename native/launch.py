"""Translate native launcher requests to argv inside a project. Never start host UWSM."""
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit


FACETS_ROOT = "/run/user/facets"
CHROME = "/usr/bin/google-chrome-stable"
AGENTS = {"agy", "claude", "codex", "grok", "opencode", "pi"}
TUIS = AGENTS | {"btop", "cliamp", "herdr", "lazygit", "nvim", "tmux"}
DESKTOPS = {
    "chatgpt": ("codex",), "codex-desktop": ("codex",),
    "antigravity": ("antigravity",),
    "omarchy-terminal": ("terminal",), "foot": ("terminal",),
    "omarchy-browser": ("chrome",), "google-chrome": ("chrome",),
    "com.google.Chrome": ("chrome",),
    "omarchy-launch-editor": ("editor",), "omarchy-agent": ("agent",),
    "Activity Monitor": ("tui", "btop"), "Herdr": ("herdr",),
    "HEY": ("webapp", "https://app.hey.com"),
    "Zoom": ("webapp", "https://app.zoom.us/wc/home"),
}


def _terminal(*argv, app_id=None):
    cmd = ["/usr/bin/foot", f"--working-directory={Path.home() / 'Work'}"]
    if argv:
        cmd.extend([f"--app-id=org.omarchy.{app_id or argv[0]}", "--", "/usr/bin/" + argv[0], *argv[1:]])
    return cmd


def _url(value):
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname or any(c.isspace() for c in value):
        raise ValueError("Expected web URL")
    return value


def _desktop(entry):
    # Validate an ID, never an input path or an Exec line from the host.
    if not re.fullmatch(r"[\w][\w .+@-]{0,220}\.desktop", entry) or ".." in entry:
        raise ValueError("Invalid desktop ID")
    name = entry.removesuffix(".desktop")
    if name in DESKTOPS:
        kind, *args = DESKTOPS[name]
        return command(kind, args)
    if name.startswith("omarchy-agent-"):
        return command("agent", [name.removeprefix("omarchy-agent-")])
    if name in TUIS:
        return command("tui", [name])
    # Omarchy's webapp helpers require a host user manager. Map only the
    # packaged single-URL form directly, without parsing shell commands.
    packaged = Path("/usr/share/omarchy/applications") / entry
    if packaged.is_file():
        match = re.search(r"^Exec=omarchy-launch-webapp (https?://\S+)$",
                          packaged.read_text(), re.MULTILINE)
        if match:
            return command("webapp", [match[1]])
    # Let GTK handle field codes and D-Bus activation on the project's bus.
    if not any((Path(folder) / entry).is_file() for folder in (
            "/usr/share/applications", "/usr/local/share/applications",
            f"{FACETS_ROOT}/apps/applications", Path.home() / ".local/share/applications")):
        raise ValueError("Application unavailable in this project")
    return ["/usr/bin/gtk-launch", "--", entry]


def command(kind, args):
    """Build an argument vector. Unsupported launch requests fail closed."""
    if (not isinstance(kind, str) or not isinstance(args, list) or len(args) > 8
            or any(not isinstance(a, str) or not 0 < len(a) <= 4096
                   or not a.isprintable() for a in args)):
        raise ValueError("Invalid launch request")
    if kind == "desktop" and len(args) == 1:
        return _desktop(args[0])
    if kind == "terminal" and (not args or len(args) == 1 and re.fullmatch(r"--pid=\d+", args[0])):
        # A PID supplied by the host is meaningless in this PID namespace.
        return _terminal()
    if kind in ("chrome", "private") and len(args) <= 1:
        return [CHROME] + (["--incognito"] if kind == "private" else []) + [_url(a) for a in args]
    if kind == "webapp" and len(args) in (1, 2):
        return [CHROME, "--app=" + _url(args[-1])]
    if kind == "agent":
        if not args or args == ["--pick"]:
            return _terminal("python", "-IB", f"{FACETS_ROOT}/project/native/launch.py", "--pick", app_id="agent")
        if args[:1] == ["--agent"]:
            args = args[1:]
        if len(args) == 1 and args[0] in AGENTS:
            return _terminal(args[0])
    if kind in ("tui", "app") and len(args) == 1:
        name = args[0].removeprefix("/usr/bin/")
        if name in TUIS:
            return _terminal(name)
        if kind == "app":
            return _desktop(name if name.endswith(".desktop") else name + ".desktop")
    if not args:
        if kind == "theme":
            return ["/usr/bin/python", "-IB", f"{FACETS_ROOT}/project/native/app_theme.py"]
        if kind == "files":
            return ["/usr/bin/folio", str(Path.home() / "Work")]
        if kind == "editor":
            return ["/usr/bin/plain"] if os.access("/usr/bin/plain", os.X_OK) else _terminal("nvim")
        if kind == "tmux":
            return _terminal("tmux", "new-session", "-A", "-s", "Work")
        if kind == "herdr":
            return _terminal("herdr")
        if kind == "codex":
            return ["/usr/bin/codex-desktop"]
        if kind == "codex-cli":
            return _terminal("codex")
        if kind == "antigravity":
            binary = Path.home() / ".local/opt/antigravity/antigravity"
            if not os.access(binary, os.X_OK):
                binary = Path("/opt/antigravity/antigravity")
            return [str(binary), "--ozone-platform=wayland",
                    "--password-store=gnome-libsecret"]
    raise ValueError("Unsupported project launch")


if __name__ == "__main__":
    # omarchy-agent --pick usually asks the host shell. Keep the chooser
    # inside this project's terminal, with no agent permission overrides.
    if (sys.argv[1:] != ["--pick"] or not os.environ.get("PROJECT_ID")
            or Path(__file__).resolve() not in (Path(f"{FACETS_ROOT}/project/native/launch.py"),
                                                Path("/project/native/launch.py"))):
        raise SystemExit(2)
    available = sorted(a for a in AGENTS if os.access("/usr/bin/" + a, os.X_OK))
    if available:
        pick = subprocess.run(["/usr/bin/gum", "choose", *available],
                              stdout=subprocess.PIPE, text=True)
        choice = pick.stdout.strip()
        if pick.returncode == 0 and choice in available:
            os.execl("/usr/bin/" + choice, choice)
