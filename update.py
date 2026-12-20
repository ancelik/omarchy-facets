"""Update the installed Facets checkout on demand from the bar."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


PLUGIN = "io.github.ancelik.facets"
ROOT = Path.home() / ".config/omarchy/plugins" / PLUGIN
REPOSITORY = "https://github.com/ancelik/omarchy-facets"
BUILDER = Path(__file__).resolve().parent / "controller/build"


class Blocked(Exception):
    """A local checkout that needs manual attention."""


def run(*command, timeout=15, **env):
    return subprocess.run(command, cwd=ROOT, check=True, timeout=timeout, stdout=subprocess.PIPE,
                          env=dict(os.environ, GIT_TERMINAL_PROMPT="0", **env)).stdout.strip()


def git(*args, **options):
    return run("git", "-c", "core.hooksPath=/dev/null", "-c", "http.followRedirects=false",
               "-c", "submodule.recurse=false", *args, **options)


def check_local():
    if ROOT.is_symlink() or not (ROOT / ".git").is_dir():
        raise Blocked("Expected a git installation in the Omarchy plugins directory")
    if git("remote", "get-url", "origin").decode() not in (REPOSITORY, REPOSITORY + ".git"):
        raise Blocked("Unexpected Facets origin")
    if git("branch", "--show-current") != b"main" or git("status", "--porcelain"):
        raise Blocked("Expected a clean main branch")
    return git("rev-parse", "HEAD")


def stage_update(directory, target):
    # Use a private index so the live plugin and its controller stay together
    # until the candidate passes validation and the offline build succeeds.
    stage = directory / "plugin"
    stage.mkdir()
    index = directory / "index"
    tree = git("ls-tree", "-rl", target).splitlines()
    if any(not row.startswith((b"100644 blob ", b"100755 blob ")) for row in tree):
        raise ValueError("Expected regular files in the Facets source tree")
    if len(tree) > 2000 or sum(int(row.split()[3]) for row in tree) > 32 * 1024 * 1024:
        raise ValueError("Unexpected Facets source size")
    git("read-tree", target, GIT_INDEX_FILE=index)
    git("checkout-index", "--all", f"--prefix={stage}/", GIT_INDEX_FILE=index)
    run("omarchy", "plugin", "validate", stage)
    manifest = json.loads((stage / "manifest.json").read_text())
    if manifest["id"] != PLUGIN or manifest["entryPoints"].get("barWidget") != "Facets.qml":
        raise ValueError("Update does not provide the Facets bar widget")
    if (stage / "native/facets").exists() or not os.access(stage / "native/navigate", os.X_OK):
        raise ValueError("Unexpected native controller layout")
    run("luac", "-p", stage / "native/projects.lua")
    for qml in stage.glob("*.qml"):
        run("/usr/lib/qt6/bin/qmlformat", qml)
    run(BUILDER, stage / "controller", timeout=180)
    binary = stage / "native/facets"
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError("Controller build did not produce an executable")
    return stage


def update():
    before = check_local()
    git("fetch", "--quiet", "--no-tags", "--no-recurse-submodules", "origin",
        "refs/heads/main:refs/remotes/origin/main", timeout=45)
    target = git("rev-parse", "--verify", "refs/remotes/origin/main^{commit}")
    if before == target:
        return False
    if git("merge-base", before, target) != before:
        raise Blocked("Local commits prevent a fast-forward")

    # Omarchy ignores hidden siblings of plugins. Staging here also keeps
    # the final controller rename on the same filesystem.
    with tempfile.TemporaryDirectory(dir=ROOT.parent, prefix=".facets-update-") as tmp:
        stage = stage_update(Path(tmp), target)
        if check_local() != before:
            raise Blocked("Checkout changed during update")
        changed = git("diff", "--name-only", "--no-renames", "-z", before, target).split(b"\0")
        git("merge", "--quiet", "--ff-only", "--no-overwrite-ignore", target)
        (stage / "native/facets").replace(ROOT / "native/facets")

    # reloadPlugins can reuse compiled components at the same QML URLs.
    # Only a fresh shell is guaranteed to pick up changed interface code.
    if any(path.endswith((b".qml", b".js", b".mjs")) for path in changed):
        run("omarchy", "restart", "shell", timeout=180)
    else:
        run("omarchy-shell", "shell", "reloadPlugins")
    if b"native/projects.lua" in changed:
        run("hyprctl", "reload")
        if run("hyprctl", "configerrors"):
            raise ValueError("Hyprland reported configuration errors after the update")
    return True


if __name__ == "__main__":
    os.umask(0o077)
    state = Path(os.environ["XDG_RUNTIME_DIR"]) / "omarchy-projects"
    state.mkdir(mode=0o700, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
    with os.fdopen(os.open(state / "projects.log", flags, 0o600), "a") as log:
        os.dup2(log.fileno(), sys.stderr.fileno())
        try:
            print("Updated Facets." if update() else "Facets is up to date.")
        except Blocked as error:
            print(f"Facets update blocked: {error}", file=log)
            sys.exit(3)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            print(f"Facets update failed: {error}", file=log)
            sys.exit(1)
