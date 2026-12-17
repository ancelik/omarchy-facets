"""Build isolated profiles and temporarily style the existing shell through its IPC."""
import base64
from pathlib import Path
import os
import re
import subprocess
import tempfile
import time

import registry

SYSTEM = Path("/usr/share/omarchy")
USER = Path.home() / ".config/omarchy"
CURRENT = Path.home() / ".local/state/omarchy/current"
SLUG = re.compile("[a-z0-9][a-z0-9_-]{0,63}")
OUTPUTS = ("colors.toml", "shell.toml", "foot.ini", "qtengine.colors", "chromium.theme")
STILLS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def choices():
    result = subprocess.run([SYSTEM / "bin/omarchy-theme-list", "--folders"],
                            capture_output=True, timeout=3, text=True, check=True)
    return [s for s in result.stdout.splitlines() if SLUG.fullmatch(s) and
            any((d / s / "colors.toml").is_file() for d in (USER / "themes", SYSTEM / "themes"))]


def read(path, limit=256 * 1024):
    if not path.is_file() or path.stat().st_size > limit:
        return b""
    with path.open("rb") as f:
        return f.read(limit)


def render(slug):
    # Use Omarchy's own renderer in an empty temporary HOME. Only data files
    # enter the render, never theme scripts or terminal commands.
    if not SLUG.fullmatch(slug):
        raise ValueError("Invalid theme")
    roots = [USER / "themes" / slug, SYSTEM / "themes" / slug]
    with tempfile.TemporaryDirectory() as scratch:
        stage = Path(scratch) / ".local/state/omarchy/current/next-theme"
        stage.mkdir(parents=True)
        for root in roots[::-1]:
            for filename in ("colors.toml", "shell.toml", "chromium.theme", "qtengine.colors"):
                raw = read(root / filename)
                if raw:
                    (stage / filename).write_bytes(raw)
        if not (stage / "colors.toml").exists():
            return None
        subprocess.run([SYSTEM / "bin/omarchy-theme-set-templates"], check=True, timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       env={"HOME": scratch, "PATH": "/usr/share/omarchy/bin:/usr/bin",
                            "OMARCHY_PATH": str(SYSTEM), "LANG": "C.UTF-8"})
        files = {name: read(stage / name) for name in OUTPUTS}
        files["light.mode"] = b"" if any((r / "light.mode").is_file() for r in roots) else None
    folders = [USER / "backgrounds" / slug] + [r / "backgrounds" for r in roots]
    files["wallpaper"] = next((read(f, 32 << 20) for d in folders for f in sorted(d.glob("*"))
                               if f.suffix.lower() in STILLS and f.is_file()), b"")
    return files


def browser_color(rgb):
    # Match Omarchy's chromium.theme RGB triplet and its fallback. Theme
    # input never supplies JSON keys or arbitrary browser policy values.
    match = re.fullmatch(rb"\s*([0-9]{1,3})\s*,\s*([0-9]{1,3})\s*,\s*([0-9]{1,3})\s*", rgb)
    color = "1c2027"
    if match and all(int(n) < 256 for n in match.groups()):
        color = bytes(map(int, match.groups())).hex()
    return f'{{"BrowserThemeColor": "#{color}", "BrowserColorScheme": "device"}}\n'.encode()


def update(directory, slug):
    files = render(slug) if slug else None
    if not files:
        files = {name: read(CURRENT / "theme" / name) for name in OUTPUTS}
        files["light.mode"] = b"" if (CURRENT / "theme/light.mode").is_file() else None
        wallpaper = (CURRENT / "background").resolve()
        files["wallpaper"] = read(wallpaper, 32 << 20) if wallpaper.suffix.lower() in STILLS else b""
    files["color.json"] = browser_color(files["chromium.theme"])
    files["overrides.toml"] = read(USER / "shell.toml")
    files["language"] = read(USER / "language", 64)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    changed = False
    for name, data in files.items():
        target = directory / name
        if data is None:
            if target.exists():
                target.unlink()  # Only our transient legacy light-mode marker.
                changed = True
        elif not target.exists() or read(target, 32 << 20) != data:
            registry._write(target, data)
            changed = True
    if changed or not (directory / "revision").exists():
        revision = str(time.time_ns()) if files["wallpaper"] else "-" + str(time.time_ns())
        registry._write(directory / "revision", revision.encode())
    return changed


def apply(directory, *, transition=False):
    """Temporarily override the existing bar and background, never host preferences."""
    palette = directory or CURRENT / "theme"
    background = directory / "wallpaper" if directory else CURRENT / "background"
    if not background.is_file() or not background.stat().st_size:
        background = CURRENT / "background"
    colors, shell = [base64.b64encode(read(palette / f)).decode("ascii")
                     for f in ("colors.toml", "shell.toml")]
    if not colors or len(colors) + len(shell) > 120000:
        raise OSError("Theme could not be loaded")
    ipc = str(SYSTEM / "bin/omarchy-shell")
    path = str(background.resolve())
    if transition:
        # The native reveal uses the currently displayed frame as its source.
        # Omarchy starts decoding on both outputs and returns immediately.
        result = subprocess.run([ipc, "background", "themeTransition", "", path, path, colors, shell],
                                capture_output=True, timeout=4)
        if result.returncode == 0:
            return
    # Refreshing a theme in place needs a new image even at the same path.
    # This also supports older shells without the native transition method.
    for args in (["shell", "applyTheme", colors, shell], ["background", "setInstant", path]):
        subprocess.run([ipc, *args], check=True, capture_output=True, timeout=4)
