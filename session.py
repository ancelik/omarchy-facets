"""Share the login’s files, disks and desktop hardware, with facet-local app state."""
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess

import registry

PLUGIN = Path(__file__).resolve().parent
HOME = Path.home()
RUNTIME = Path(os.environ["XDG_RUNTIME_DIR"])
FACETS_ROOT = "/run/user/facets"


# Keep the original profile paths. Never enumerate or copy documents, and never
# bind whole project homes. A directory created tomorrow is shared immediately.
APP_STATE = (".config", ".cache", ".local", ".codex", ".gemini", ".claude",
             ".pi", ".mozilla", ".pki", ".antigravity", ".antigravity-ide")
# Always mount these directories, even before first login. Otherwise the first
# app to create a credential directory would write into the shared home.
CREDENTIAL_DIRS = (".ssh", ".gnupg", ".docker", ".azure", ".aws", ".kube",
                   ".password-store", ".opencode", ".grok", ".cursor")
CREDENTIAL_FILES = (".claude.json", ".git-credentials", ".netrc", ".npmrc", ".pypirc")
# Non-account user tools and assets under ~/.local that remain shared across
# facets while keeping ~/.local/share/{keyrings,omarchy-projects,...} isolated.
SHARED_LOCAL_RW = (".local/bin", ".local/share/mise", ".local/share/uv",
                   ".local/share/pipx", ".local/share/pnpm")
SHARED_LOCAL_RO = (".local/opt", ".local/lib", ".local/libexec",
                   ".local/share/fonts", ".local/share/icons", ".local/share/themes")

DISPLAY_RE = re.compile(r":[0-9]+(?:\.[0-9]+)?")
LOCALE_RE = re.compile(r"[A-Za-z0-9_.@-]{1,64}")
TZ_RE = re.compile(r"[A-Za-z0-9_/+:.-]{1,64}")
IM_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
XMODIFIERS_RE = re.compile(r"@[A-Za-z0-9_=.,:-]{1,64}")


def _check_node(path, kind):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not kind(info.st_mode):
        raise ValueError(f"Unsafe mount point: {path.name}")
    return True


def _check_tree(root, rel):
    """Reject symlinks or non-directories along a relative path under root."""
    current = root
    for part in Path(rel).parts:
        current = current / part
        if not _check_node(current, stat.S_ISDIR):
            return False
    return True


def file_mounts(profile, user):
    # Mask .local before apps run: this isolates keyrings, app databases and
    # other facets' profiles, then re-exposes selected non-account tools.
    if not _check_node(HOME, stat.S_ISDIR) or profile.resolve() != profile:
        raise ValueError("Unsafe profile path")
    mounts = ["--bind", str(HOME), str(HOME)]
    for name in (*APP_STATE, *CREDENTIAL_DIRS):
        host, private = HOME / name, profile / name
        if not _check_node(host, stat.S_ISDIR):
            # Do not let Bubblewrap create a world-readable mount point.
            host.mkdir(mode=0o700)
        if not _check_node(private, stat.S_ISDIR):
            private.mkdir(mode=0o700)
        mounts.extend(["--bind", str(private), str(host)])
    # Do not manufacture blank host configuration files. A missing standalone
    # file in the shared home is not an account boundary (see README).
    for name in CREDENTIAL_FILES:
        host, private = HOME / name, profile / name
        if not _check_node(host, stat.S_ISREG):
            continue
        if not _check_node(private, stat.S_ISREG):
            with private.open("xb") as f:
                if name.endswith(".json"):
                    f.write(b"{}")
        mounts.extend(["--bind", str(private), str(host)])
    # File choosers should use the login's XDG folder names and destinations.
    dirs = HOME / ".config/user-dirs.dirs"
    if _check_node(dirs, stat.S_ISREG):
        _check_node(profile / ".config/user-dirs.dirs", stat.S_ISREG)
        mounts.extend(["--ro-bind", str(dirs), str(dirs)])
    for flag, entries in (("--bind", SHARED_LOCAL_RW), ("--ro-bind", SHARED_LOCAL_RO)):
        for rel in entries:
            host = HOME / rel
            if not host.is_dir() or host.is_symlink() or host.resolve() != host:
                continue
            _check_tree(profile, rel)
            mounts.extend([flag, str(host), str(host)])
    return mounts


def runtime_mounts(runtime):
    """Expose only safe desktop sockets inside the facet's private XDG_RUNTIME_DIR."""
    display = RUNTIME / os.environ["WAYLAND_DISPLAY"]
    mounts = ["--ro-bind", str(display), runtime + "/wayland-project"]
    pipewire = RUNTIME / "pipewire-0"
    try:
        if stat.S_ISSOCK(pipewire.lstat().st_mode):
            mounts.extend(["--ro-bind", str(pipewire), runtime + "/pipewire-0"])
    except OSError:
        pass
    pulse_dir = RUNTIME / "pulse"
    pulse_sock = pulse_dir / "native"
    try:
        if (stat.S_ISDIR(pulse_dir.lstat().st_mode)
                and stat.S_ISSOCK(pulse_sock.lstat().st_mode)):
            mounts.extend(["--perms", "0700", "--dir", runtime + "/pulse",
                           "--ro-bind", str(pulse_sock), runtime + "/pulse/native"])
    except OSError:
        pass
    return mounts


def x11_mounts(runtime):
    """Pass through XWayland when active on the host, keeping /tmp private."""
    display = os.environ.get("DISPLAY", "")
    if not DISPLAY_RE.fullmatch(display):
        return [], None, None
    x11_dir = Path("/tmp/.X11-unix")
    try:
        if not stat.S_ISDIR(x11_dir.lstat().st_mode):
            return [], None, None
    except OSError:
        return [], None, None
    mounts = ["--ro-bind", str(x11_dir), "/tmp/.X11-unix"]
    xauth_dest = None
    xauth = os.environ.get("XAUTHORITY", "")
    if xauth:
        xauth_path = Path(xauth)
        try:
            if xauth_path.is_absolute() and stat.S_ISREG(xauth_path.lstat().st_mode):
                xauth_dest = runtime + "/xauthority"
                mounts.extend(["--ro-bind", str(xauth_path), xauth_dest])
        except OSError:
            pass
    return mounts, display, xauth_dest


def host_env():
    """Forward only validated locale, timezone and input-method variables."""
    extra = {}
    for key, value in os.environ.items():
        if key == "LANG" or key.startswith("LC_"):
            if LOCALE_RE.fullmatch(value):
                extra[key] = value
        elif key == "TZ":
            if TZ_RE.fullmatch(value):
                extra[key] = value
        elif key in ("GTK_IM_MODULE", "QT_IM_MODULE", "SDL_IM_MODULE",
                     "GLFW_IM_MODULE", "INPUT_METHOD"):
            if IM_RE.fullmatch(value):
                extra[key] = value
        elif key == "XMODIFIERS":
            if XMODIFIERS_RE.fullmatch(value):
                extra[key] = value
    return extra


MANAGED = (Path("/etc/opt/chrome/policies/managed"), Path("/etc/chromium/policies/managed"))
OMARCHY_COLOR = re.compile(rb'{"BrowserThemeColor": "#[0-9a-fA-F]{6}", "BrowserColorScheme": "device"}\n?')


def stock_color(directory):
    # Never mask a custom policy, a symlink or a file with additional settings.
    path = directory / "color.json"
    try:
        info = path.lstat()
        return (path.resolve() == path and stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and info.st_gid == 0 and stat.S_IMODE(info.st_mode) == 0o644
                and info.st_size <= 128 and OMARCHY_COLOR.fullmatch(path.read_bytes()) is not None)
    except OSError:
        return False


def browser_mounts(theme, target):
    # Omarchy replaces the host file by name, which detaches a single file
    # bind. Merge just one symlink over the original read-only policy tree.
    # Its target lives on the theme directory mount, so atomic updates work.
    dirs = [d for d in MANAGED if stock_color(d)]
    if not dirs or not (theme / "color.json").is_file():
        return []
    layer = theme / "browser"
    if not _check_node(layer, stat.S_ISDIR):
        layer.mkdir(mode=0o700)
    link = layer / "color.json"
    if not link.is_symlink() and not link.exists():
        link.symlink_to(target / "color.json")
    if list(layer.iterdir()) != [link] or not link.is_symlink() or link.readlink() != target / "color.json":
        raise ValueError("Unexpected browser theme layer")
    mounts = []
    for directory in dirs:
        mounts += ["--overlay-src", str(directory), "--overlay-src", str(layer),
                   "--ro-overlay", str(directory)]
    # A kernel or Bubblewrap without read-only overlays can still run apps
    # with the host's unmodified policy. Probe before starting the broker.
    probe = ["/usr/bin/bwrap", "--unshare-all", "--ro-bind", "/usr", "/usr",
             "--symlink", "usr/lib", "/lib64", "--symlink", "usr/lib", "/lib",
             "--ro-bind", "/etc", "/etc", *mounts, "--", "/usr/bin/true"]
    try:
        result = subprocess.run(probe, capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return mounts if result.returncode == 0 else []


def command(project, control):
    if not registry.valid_id(project):
        raise ValueError("Invalid project")
    folder = registry.DATA / project
    home = folder / "home"
    if home.is_symlink() or not home.is_dir() or folder.is_symlink():
        raise ValueError("Missing or unsafe project home")
    user = pwd.getpwuid(os.getuid()).pw_name
    runtime = f"/run/user/{os.getuid()}"
    x11, x_display, x_auth = x11_mounts(runtime)
    path_entries = [
        f"{HOME}/.local/bin",
        f"{HOME}/.local/share/mise/shims",
        "/usr/local/sbin",
        "/usr/local/bin",
        "/usr/bin",
        "/usr/share/omarchy/bin",
    ]
    if Path("/opt/rocm/bin").is_dir():
        path_entries.append("/opt/rocm/bin")
    data_dirs = [f"{FACETS_ROOT}/apps", "/usr/local/share", "/usr/share"]
    if Path("/var/lib/flatpak/exports/share").is_dir():
        data_dirs.append("/var/lib/flatpak/exports/share")
    env = {
        "LANG": "en_US.UTF-8",
        **host_env(),
        "HOME": str(HOME), "USER": user, "LOGNAME": user, "SHELL": "/bin/bash",
        "PATH": ":".join(path_entries),
        "XDG_RUNTIME_DIR": runtime, "XDG_SESSION_TYPE": "wayland",
        "XDG_CURRENT_DESKTOP": "Hyprland", "OMARCHY_PATH": "/usr/share/omarchy",
        "CODEX_HOME": str(HOME / ".codex"),
        "CLAUDE_CONFIG_DIR": str(HOME / ".claude"),
        "HISTFILE": str(HOME / ".local/state/bash_history"),
        "PROJECT_ID": project, "BROWSER": "/usr/bin/google-chrome-stable",
        "MOZ_ENABLE_WAYLAND": "1",
        "QT_QPA_PLATFORM": "wayland;xcb" if x_display else "wayland",
        "QT_QPA_PLATFORMTHEME": "qtengine",
        "WAYLAND_DISPLAY": "wayland-project",
        "OMARCHY_PROJECT_ID": project,
        "XDG_DATA_DIRS": ":".join(data_dirs),
    }
    if x_display:
        env["DISPLAY"] = x_display
    if x_auth:
        env["XAUTHORITY"] = x_auth
    # Bind the real root with MS_SLAVE propagation so disks unlocked or mounted
    # later under /run/media, /mnt, /media, /srv or /home appear live, and all
    # /opt apps, /var, /run/dbus and /run/udev work. Re-bind /dev with devices
    # enabled for hot-plugged hardware, then isolate /dev/shm, /tmp, /run/user
    # and the facet's profile paths.
    cmd = [
        "/usr/bin/bwrap", "--unshare-all", "--share-net", "--as-pid-1", "--new-session", "--clearenv",
        "--bind", "/", "/",
        "--dev-bind", "/dev", "/dev",
        "--perms", "1777", "--tmpfs", "/dev/shm",
        "--proc", "/proc",
        "--tmpfs", "/tmp",
        *x11,
        "--tmpfs", "/run/user", "--perms", "0700", "--dir", runtime,
        "--perms", "0700", "--dir", FACETS_ROOT,
        "--ro-bind", "/usr/share/omarchy/applications", f"{FACETS_ROOT}/apps/applications",
        "--bind", str(control), f"{FACETS_ROOT}/control",
        "--ro-bind", str(PLUGIN), f"{FACETS_ROOT}/project",
        "--ro-bind", str(folder / "profile"), f"{FACETS_ROOT}/profile",
        *runtime_mounts(runtime),
        *file_mounts(home, user),
        "--chdir", str(HOME),
    ]
    theme = RUNTIME / "omarchy-projects" / (project + ".theme")
    target = HOME / ".local/state/omarchy/current/theme"
    cmd.extend(["--ro-bind", str(theme), str(target)])
    cmd.extend(browser_mounts(theme, target))
    for key, value in env.items():
        cmd.extend(["--setenv", key, value])
    return cmd + ["--", f"{FACETS_ROOT}/project/native/start"]
