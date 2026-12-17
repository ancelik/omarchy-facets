"""Host controller. The only values sent to Lua are checked IDs, slots and connectors."""
import base64
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import traceback

import registry
import session
import themes
from native import keyrings

STATE = session.RUNTIME / "omarchy-projects"
SPACE = re.compile(r"proj-([abc]|[a-f0-9]{16})-(\d+)-([1-9]|10)")
CONNECTOR = re.compile(r"[A-Za-z0-9_.:-]{1,96}")


def hypr(*args):
    result = subprocess.run(["/usr/bin/hyprctl", *args], capture_output=True, text=True,
                            check=True, timeout=3)
    return result.stdout.strip()


def stamp(pid):
    stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return None if stat[0] == "Z" else stat[19]


def process(project):
    if not registry.valid_id(project):
        return None
    try:
        pid, start, *_ = (STATE / project).read_text().split()
        if pid.isdecimal() and stamp(int(pid)) == start:
            return int(pid)
    except (OSError, ValueError, IndexError):
        pass
    return None


def send(project, kind, args):
    if not process(project):
        raise RuntimeError("Facet offline")
    fields = (STATE / project).read_text().split()
    if len(fields) != 3 or not re.fullmatch(re.escape(project) + r"\.[a-z0-9_]+", fields[2]):
        raise RuntimeError("Close the previous desktop before continuing")
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(3)
        conn.connect(str(STATE / fields[2] / "launch.sock"))
        conn.sendall(json.dumps(dict(kind=kind, args=args)).encode() + b"\n")
        with conn.makefile("rb") as stream:
            reply = json.loads(stream.readline(1024))
        if reply.get("ok") is not True:
            raise RuntimeError("Facet command failed")


def start(record):
    project = record["id"]
    directory = STATE / (project + ".theme")
    if process(project):
        send(project, "ping", [])
        return
    themes.update(directory, record["theme"])
    control = Path(tempfile.mkdtemp(prefix=project + ".", dir=STATE))
    cmd = session.command(project, control)
    key = keyrings.prepare(registry.DATA / project)
    if key:
        index = cmd.index("--")
        cmd[index:index] = ["--setenv", "FACETS_UNLOCK", "1"]
    # Detach from the short-lived Quickshell helper. Never forward application
    # output or possible auth URLs to the shell journal.
    proc = subprocess.Popen(cmd, cwd="/", start_new_session=True,
                            stdin=subprocess.PIPE if key else subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if key:
        # The only cleartext transfer is a short-lived pipe to this facet.
        with proc.stdin:
            proc.stdin.write(key)
        del key
    registry._write(STATE / project, f"{proc.pid} {stamp(proc.pid)} {control.name}".encode())
    for _ in range(100):
        if proc.poll() is not None:
            raise RuntimeError("Profile startup failed")
        try:
            send(project, "ping", [])
            return
        except (FileNotFoundError, ConnectionRefusedError):
            time.sleep(0.05)
    raise RuntimeError("Facet did not become ready")


def context(workspace):
    match = SPACE.fullmatch(workspace.get("name") or "")
    if match:
        return match[1], int(match[3])
    special = re.fullmatch(r"special:project-([abc]|[a-f0-9]{16})-(scratchpad|qconsole)", workspace.get("name") or "")
    if special:
        return special[1], 1
    number = workspace.get("id")
    return "main", (number - 1) % 10 + 1 if isinstance(number, int) and number > 0 else 1


def monitors():
    return [m for m in json.loads(hypr("monitors", "-j"))
            if not m.get("disabled") and m.get("mirrorOf") in (None, "", "none")]


def show(project, slots, focus):
    if (project != "main" and not registry.valid_id(project)) or focus not in slots:
        raise ValueError("Invalid view")
    fields = []
    for connector, slot in slots.items():
        if not CONNECTOR.fullmatch(connector) or type(slot) is not int or not 1 <= slot <= 10:
            raise ValueError("Invalid screen")
        fields.append(f'["{connector}"]={slot}')
    expr = f'o.projects.show("{project}",{{{",".join(fields)}}},"{focus}")'
    hypr("eval", expr)


def switch(project):
    screens = monitors()
    if not screens:
        raise RuntimeError("No active output")
    focus = next((m["name"] for m in screens if m["focused"]), screens[0]["name"])
    path = STATE / "views.json"
    views = json.loads(path.read_text()) if path.exists() else {}
    # Preserve each output's position even after an empty workspace is collected.
    for screen in screens:
        group, slot = context(screen["activeWorkspace"])
        views.setdefault(group, {})[screen["name"]] = slot
        if screen["name"] == focus:
            previous = group
    slots = {m["name"]: views.get(project, {}).get(m["name"], 1) for m in screens}
    registry._write(path, json.dumps(views).encode())
    try:
        show(project, slots, focus)
        result = {m["name"]: context(m["activeWorkspace"]) for m in monitors()}
        if result != {k: (project, n) for k, n in slots.items()}:
            raise RuntimeError("Workspace change incomplete")
    except Exception:
        show(previous, {k: views[previous].get(k, 1) for k in slots}, focus)
        raise
    registry._write(STATE / "current", project.encode())


def selected():
    marker = STATE / "current"
    return marker.read_text().strip() if marker.is_file() else "main"


def style(record=None, *, strict=False):
    directory = STATE / (record["id"] + ".theme") if record and record["theme"] else None
    marker = STATE / "pinned"
    if directory is not None or marker.exists() and marker.read_text():
        if directory is not None:
            registry._write(marker, record["id"].encode())
        try:
            themes.apply(directory)
            if directory is None:
                registry._write(marker, b"")
        except (subprocess.SubprocessError, OSError):
            with (STATE / "projects.log").open("a") as log:
                log.write("Could not refresh the shell theme.\n")
            if strict:
                raise


def update_theme(project, slug):
    if themes.update(STATE / (project + ".theme"), slug):
        try:
            send(project, "theme", [])
        except (OSError, RuntimeError):
            # Older running brokers predate live app refresh. Leave them open.
            with (STATE / "projects.log").open("a") as log:
                log.write("Reopen the facet to load updated app theme support.\n")


def pin_theme(project, args):
    """Called under the switch lock by the native picker, only outside Main."""
    if len(args) != 1 or not process(project):
        raise ValueError("No active facet or theme")
    slug = args[0].lower().replace(" ", "-")
    if slug not in themes.choices():
        raise ValueError("Unavailable theme")
    item = next((r for r in registry.records() if r["id"] == project and not r["archived"]), None)
    if not item:
        raise ValueError("Unknown facet")
    update_theme(project, slug)
    style(registry.save(dict(item, theme=slug)), strict=True)


def launch(project):
    if not registry.valid_id(project):
        raise ValueError("Invalid ID")
    record = next((r for r in registry.records() if r["id"] == project and not r["archived"]), None)
    if not record:
        raise ValueError("Unknown facet")
    start(record)
    switch(project)
    style(record)


def main_desktop():
    switch("main")
    style()


def cycle(delta):
    order = ["main", *(r["id"] for r in registry.records() if not r["archived"])]
    if len(order) == 1:
        return
    target = order[(order.index(selected()) + delta) % len(order)]
    if target == "main":
        main_desktop()
    else:
        launch(target)


def bind_shortcuts():
    # Hyprland has no Lua binding-list API. Check after the entire config
    # loads, including user binds following the Facets include.
    bindings = json.loads(hypr("binds", "-j"))
    if not isinstance(bindings, list) or not all(isinstance(b, dict) and
            {"modmask", "key", "keycode"} <= b.keys() for b in bindings):
        raise ValueError("Cannot check key bindings")
    for action, code, aliases in (
        ("previous", 112, {"pageup", "prior", "sunpageup", "0xff55", "code:112"}),
        ("next", 117, {"pagedown", "next", "sunpagedown", "0xff56", "code:117"}),
    ):
        if not any(b["modmask"] == 64 and (
                b["keycode"] == code or b.get("catch_all") or
                re.sub(r"[_ ]", "", b["key"].lower()) in aliases) for b in bindings):
            hypr("eval", f'if o and o.projects then o.projects.bind_facet("{action}") end')


def close_desktop(project):
    if selected() == project or any(context(m["activeWorkspace"])[0] == project for m in monitors()):
        main_desktop()
    if process(project):
        send(project, "stop", [])
    for _ in range(60):
        if not process(project):
            return
        time.sleep(0.08)
    raise RuntimeError("Desktop is still running")


def request(action, payload):
    if action == "bindings":
        bind_shortcuts()
        return {}
    registry.initialize()
    if action == "preview":
        return {"png": base64.b64encode(registry._image(payload["logo"])).decode("ascii")}
    if action == "style":
        for item in registry.records():
            if process(item["id"]):
                update_theme(item["id"], item["theme"])
                if selected() == item["id"]:
                    style(item)
        return {}
    if action == "save":
        if payload.get("theme") and payload["theme"] not in themes.choices():
            raise ValueError("Unavailable theme")
        item = registry.save(payload)
        if process(item["id"]):
            update_theme(item["id"], item["theme"])
            if selected() == item["id"]:
                style(item)
    elif action == "home":
        main_desktop()
    elif action in ("next", "previous"):
        cycle(1 if action == "next" else -1)
        return {}
    elif action != "list":
        project = payload.get("id")
        if not registry.valid_id(project):
            raise ValueError("Invalid facet")
        record = next((r for r in registry.records() if r["id"] == project), None)
        if not record:
            raise ValueError("Unknown facet")
        if action == "restore" and record["archived"]:
            registry.restore(project)
        elif record["archived"]:
            raise ValueError("Archived facet")
        elif action == "open":
            launch(project)
        elif action == "stop":
            close_desktop(project)
        elif action in ("remove", "archive"):
            # Never quit apps unless the user confirmed the running-facet
            # warning. A shortcut may have started it while the editor was open.
            if process(project):
                if action != "remove" or payload.get("running") is not True:
                    raise ValueError("removeRunningWarning")
                close_desktop(project)
            elif selected() == project:
                main_desktop()
            # Only hide the record once switching and shutdown have succeeded.
            registry.archive(project)
        else:
            raise ValueError("Invalid action")
    return {"themes": themes.choices(), "items": [dict(r, running=bool(process(r["id"]))) for r in registry.records()]}


def main():
    os.umask(0o077)
    STATE.mkdir(mode=0o700, exist_ok=True)
    action = sys.argv[1]
    try:
        with (STATE / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            payload = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
            print(json.dumps(request(action, payload)))
    except Exception as exc:
        with (STATE / "projects.log").open("a") as log:
            traceback.print_exc(file=log)
        if action in ("next", "previous"):
            subprocess.run(["/usr/bin/omarchy-notification-send", "Facets",
                            "Couldn’t switch facets. Check the Facets log."], timeout=5, check=False)
        error = str(exc) if str(exc) in ("invalid", "badLogo", "removeRunningWarning") else (
            "error" if action in ("open", "home") else "failed")
        print(json.dumps({"error": error}))
        sys.exit(1)


if __name__ == "__main__":
    main()
