"""Facet metadata lives outside the writable desktop homes. Caller holds the lock."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import tempfile
import time
import tomllib
import unicodedata
from urllib.parse import unquote, urlsplit


DATA = Path.home() / ".local/share/omarchy-projects"
THEME_COLORS = Path.home() / ".local/state/omarchy/current/theme/colors.toml"
DEFAULTS = {"a": ("blue", "#7AA2F7"), "b": ("green", "#9ECE6A"), "c": ("magenta", "#BB9AF7")}
MAX_IMAGE = 4 * 1024 * 1024
PNG = b"\x89PNG\r\n\x1a\n"


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[abc]|[0-9a-f]{16}", value))


def _private(directory, create=False):
    if create:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("unsafe project directory")
    return directory


def _profile(project_id):
    if not valid_id(project_id):
        raise ValueError("invalid")
    return _private(_private(DATA / project_id) / "profile")


def _write(path, contents):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(contents)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def _read(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("invalid file")
        data = f.read(limit + 1)
        if len(data) > limit:
            raise ValueError("invalid file")
        return data


def _name(value):
    if not isinstance(value, str) or any(
        unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Zl", "Zp"} and ch not in "\u200c\u200d"
        for ch in value
    ):
        raise ValueError("invalid")
    value = unicodedata.normalize("NFC", value.strip())
    if not 1 <= len(value) <= 40:
        raise ValueError("invalid")
    return value


def _color(value):
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("invalid")
    return value.upper()


def _theme(value):
    if not isinstance(value, str) or (value and not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", value)):
        raise ValueError("invalid")
    return value


def _default_colors():
    try:
        palette = tomllib.loads(_read(THEME_COLORS, 65536).decode())
    except (OSError, ValueError):
        palette = {}
    for project_id, (key, fallback) in DEFAULTS.items():
        try:
            color = _color(palette.get(key))
        except ValueError:
            color = fallback
        yield project_id, color


def _image(url):
    """Never pass a user filename, URL or autodetected document to the decoder."""
    try:
        if not isinstance(url, str) or len(url) > 16384 or not url.startswith("file:///"):
            raise ValueError
        parts = urlsplit(url)
        path = Path(unquote(parts.path, errors="strict"))
        if (parts.netloc or parts.query or parts.fragment or not path.is_absolute()
                or ".." in path.parts or path.is_relative_to(DATA)
                or any(p.is_symlink() for p in reversed(path.parents))):
            raise ValueError
        raw = _read(path, MAX_IMAGE)
        if raw.startswith(PNG):
            kind = "png"
        elif raw.startswith(b"\xff\xd8\xff"):
            kind = "jpeg"
        elif raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
            kind = "webp"
        else:
            raise ValueError
        result = subprocess.run([
            "/usr/bin/magick", "-limit", "width", "4096", "-limit", "height", "4096",
            "-limit", "thread", "1", "-limit", "memory", "384MiB", "-limit", "map", "0",
            "-limit", "disk", "0", "-limit", "time", "8", f"{kind}:-[0]",
            "-auto-orient", "-thumbnail", "256x256>", "-strip", "png32:-",
        ], input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=10)
        if not result.stdout.startswith(PNG) or len(result.stdout) > 300_000:
            raise ValueError
        return result.stdout
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("badLogo") from exc


def _load(project_id):
    folder = _profile(project_id)
    obj = json.loads(_read(folder / "profile.json", 4096))
    if (not isinstance(obj, dict) or obj.get("id") != project_id
            or not isinstance(obj.get("archived"), bool)
            or not isinstance(obj.get("created"), int)
            or not isinstance(obj.get("logo"), str)):
        raise ValueError("invalid")
    logo = obj["logo"]
    if logo and (not re.fullmatch(r"logo-[0-9a-f]{64}\.png", logo)
                 or not stat.S_ISREG((folder / logo).lstat().st_mode)):
        raise ValueError("badLogo")
    obj["name"] = _name(obj.get("name"))
    obj["color"] = _color(obj.get("color"))
    obj["theme"] = _theme(obj.get("theme", ""))
    return obj


def _commit(obj):
    folder = _profile(obj["id"])
    _write(folder / "profile.json", json.dumps(obj, ensure_ascii=False).encode())
    return _record(obj)


def _record(obj):
    record = {key: obj[key] for key in ("id", "name", "color", "theme", "logo", "archived")}
    if obj["logo"]:
        record["logo"] = (_profile(obj["id"]) / obj["logo"]).as_uri()
    return record


def _new(project_id, name, color):
    root = DATA / project_id
    root.mkdir(mode=0o700)
    (root / "profile").mkdir(mode=0o700)
    (root / "home").mkdir(mode=0o700)
    return {"id": project_id, "created": time.time_ns(), "name": name,
            "color": color, "theme": "", "logo": "", "archived": False}


def initialize():
    _private(DATA, create=True)
    marker = DATA / ".initialized"
    if not marker.exists():
        for project_id, color in _default_colors():
            if not (DATA / project_id).exists():
                _commit(_new(project_id, "Facet " + project_id.upper(), color))
        _write(marker, b"2\n")
    elif _read(marker, 16) == b"1\n":
        # Upgrade only the original example names. Preserve custom names and
        # never take a name that belongs to another (even archived) facet.
        items = records()
        taken = {item["name"].casefold() for item in items}
        for item in items:
            key = item["id"]
            name = "Facet " + key.upper()
            if (key in DEFAULTS and item["name"] == "Project " + key.upper()
                    and name.casefold() not in taken):
                _commit(dict(_load(key), name=name))
        _write(marker, b"2\n")


def records():
    items = []
    for path in _private(DATA).iterdir():
        if valid_id(path.name):
            try:
                items.append(_load(path.name))
            except (OSError, ValueError):
                # One incomplete profile must not hide the other desktops.
                continue
    return [_record(obj) for obj in sorted(items, key=lambda obj: obj["created"])]


def save(payload):
    if not isinstance(payload, dict):
        raise ValueError("invalid")
    project_id = payload.get("id", "")
    name = _name(payload.get("name"))
    color = _color(payload.get("color"))
    for row in records():
        if row["id"] != project_id and row["name"].casefold() == name.casefold():
            raise ValueError("invalid")
    obj = _load(project_id) if project_id != "" else None
    theme = _theme(payload.get("theme", obj["theme"] if obj else ""))
    old_url = _record(obj)["logo"] if obj else ""
    url = payload.get("logo", old_url)
    image = _image(url) if url != "" and url != old_url else None
    if obj is None:
        obj = _new(secrets.token_hex(8), name, color)
    obj.update(name=name, color=color, theme=theme)
    if image:
        obj["logo"] = f"logo-{hashlib.sha256(image).hexdigest()}.png"
        dest = _profile(obj["id"]) / obj["logo"]
        if not dest.exists():
            _write(dest, image)
        elif _read(dest, 300_000) != image:
            raise ValueError("badLogo")
    elif url == "":
        obj["logo"] = ""
    return _commit(obj)


def archive(project_id):
    obj = _load(project_id)
    obj["archived"] = True
    return _commit(obj)


def restore(project_id):
    obj = _load(project_id)
    obj["archived"] = False
    return _commit(obj)
