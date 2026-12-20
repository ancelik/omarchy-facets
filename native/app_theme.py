"""Refresh only apps on this facet's private bus and in its PID namespace."""
import os
from pathlib import Path
import subprocess
import sys


BROWSERS = (
    ("google-chrome", "/opt/google/chrome/chrome", "/usr/bin/google-chrome-stable"),
    ("chromium", "/usr/lib/chromium/chromium", "/usr/bin/chromium"),
)


def running(profile, binary):
    # A renderer or another user-data-dir should never cause us to launch
    # the default browser profile. Check its live singleton socket and owner.
    try:
        pid = (profile / "SingletonLock").readlink().name.rsplit("-", 1)[-1]
        return (pid.isdecimal() and (profile / "SingletonSocket").is_socket()
                and (Path("/proc") / pid / "exe").samefile(binary))
    except OSError:
        return False


def run(*argv):
    try:
        subprocess.run(argv, timeout=3, env=dict(os.environ, PATH="/usr/bin:/usr/share/omarchy/bin"),
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        pass  # Optional app hooks must not interrupt startup or switching.


def refresh(startup=False):
    home = Path.home()
    if not (home / ".local/state/omarchy/current/theme/colors.toml").is_file():
        return
    run("/usr/bin/omarchy-theme-set-gnome")
    if not startup:
        run("/usr/bin/omarchy-theme-set-foot")
        for name, binary, launcher in BROWSERS:
            if running(home / ".config" / name, binary):
                run(launcher, "--refresh-platform-policy", "--no-startup-window")


if __name__ == "__main__":
    if (not os.environ.get("PROJECT_ID")
            or Path(__file__) not in (Path("/run/user/facets/project/native/app_theme.py"),
                                      Path("/project/native/app_theme.py"))
            or os.environ.get("DBUS_SESSION_BUS_ADDRESS") != f"unix:path={os.environ['XDG_RUNTIME_DIR']}/bus"):
        raise SystemExit("Only available inside a facet")
    refresh(startup=sys.argv[1:] == ["--startup"])
