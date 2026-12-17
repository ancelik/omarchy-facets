"""Share the login’s files at their normal paths, with project-local application state."""
import os
from pathlib import Path
import pwd
import stat

import registry

PLUGIN = Path(__file__).resolve().parent
HOME = Path.home()
RUNTIME = Path(os.environ["XDG_RUNTIME_DIR"])


# Keep the original profile paths. Never enumerate or copy documents, and never
# bind whole project homes. A directory created tomorrow is shared immediately.
APP_STATE = (".config", ".cache", ".local", ".codex", ".gemini", ".claude",
             ".pi", ".mozilla", ".pki", ".antigravity", ".antigravity-ide")
# Always mount these directories, even before first login. Otherwise the first
# app to create a credential directory would write into the shared home.
CREDENTIAL_DIRS = (".ssh", ".gnupg", ".docker", ".azure", ".aws", ".kube",
                   ".password-store", ".opencode", ".grok", ".cursor")
CREDENTIAL_FILES = (".claude.json", ".git-credentials", ".netrc", ".npmrc", ".pypirc")
STORAGE_ROOTS = (Path("/mnt"), Path("/media"), Path("/srv"))


def _check_node(path, kind):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not kind(info.st_mode):
        raise ValueError(f"Unsafe mount point: {path.name}")
    return True


def file_mounts(profile, user):
    # Mask .local before apps run: this also hides all the other projects and
    # the host launcher aliases. Bubblewrap resolves sources on the host.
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
    for root in (*STORAGE_ROOTS, Path("/run/media") / user):
        if root.is_dir() and not root.is_symlink():
            mounts.extend(["--bind", str(root), str(root)])
    return mounts


def command(project, control):
    if not registry.valid_id(project):
        raise ValueError("Invalid project")
    folder = registry.DATA / project
    home = folder / "home"
    if home.is_symlink() or not home.is_dir() or folder.is_symlink():
        raise ValueError("Missing or unsafe project home")
    user = pwd.getpwuid(os.getuid()).pw_name
    runtime = f"/run/user/{os.getuid()}"
    env = {
        "HOME": str(HOME), "USER": user, "LOGNAME": user, "SHELL": "/bin/bash",
        "LANG": os.environ.get("LANG", "en_US.UTF-8"),
        "PATH": f"{HOME}/.local/bin:/usr/local/bin:/usr/bin:/usr/share/omarchy/bin",
        "XDG_RUNTIME_DIR": runtime, "XDG_SESSION_TYPE": "wayland",
        "XDG_CURRENT_DESKTOP": "Hyprland", "OMARCHY_PATH": "/usr/share/omarchy",
        "CODEX_HOME": str(HOME / ".codex"),
        "CLAUDE_CONFIG_DIR": str(HOME / ".claude"),
        "HISTFILE": str(HOME / ".local/state/bash_history"),
        "PROJECT_ID": project, "BROWSER": "/usr/bin/google-chrome-stable",
        "MOZ_ENABLE_WAYLAND": "1", "QT_QPA_PLATFORM": "wayland",
        "WAYLAND_DISPLAY": "wayland-project",
        "OMARCHY_PROJECT_ID": project,
        "XDG_DATA_DIRS": "/project-apps:/usr/local/share:/usr/share",
    }
    display = RUNTIME / os.environ["WAYLAND_DISPLAY"]
    antigravity = HOME / ".local/opt/antigravity"
    if not antigravity.is_dir():
        antigravity = Path("/opt/antigravity")
    cmd = [
        "/usr/bin/bwrap", "--unshare-all", "--share-net", "--as-pid-1", "--new-session", "--clearenv",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
        "--symlink", "usr/bin", "/sbin", "--symlink", "usr/lib", "/lib",
        "--symlink", "usr/lib", "/lib64", "--ro-bind", "/etc", "/etc",
        "--ro-bind", "/sys", "/sys", "--proc", "/proc", "--dev", "/dev",
        "--tmpfs", "/tmp", "--tmpfs", "/run", "--perms", "0700", "--dir", runtime,
        "--ro-bind-try", "/run/systemd/resolve", "/run/systemd/resolve",
        "--ro-bind-try", "/opt/google/chrome", "/opt/google/chrome",
        "--ro-bind-try", str(antigravity), "/opt/antigravity",
        "--ro-bind-try", "/opt/1Password", "/opt/1Password",
        "--ro-bind", "/usr/share/omarchy/applications", "/project-apps/applications",
        "--ro-bind", str(display), runtime + "/wayland-project",
        "--bind", str(control), "/control",
        "--ro-bind", str(PLUGIN), "/project",
        "--ro-bind", str(folder / "profile"), "/profile",
        *file_mounts(home, user), "--chdir", str(HOME),
    ]
    for gpu in Path("/dev/dri").glob("renderD*"):
        cmd.extend(["--dev-bind", str(gpu), str(gpu)])
    theme = RUNTIME / "omarchy-projects" / (project + ".theme")
    cmd.extend(["--ro-bind", str(theme), str(HOME / ".local/state/omarchy/current/theme")])
    for key, value in env.items():
        cmd.extend(["--setenv", key, value])
    return cmd + ["--", "/project/native/start"]
