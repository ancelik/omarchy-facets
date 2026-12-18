"""Exercise the compiled controller with a private home and a fake compositor."""
import fcntl
import json
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "native/facets"


@unittest.skipUnless(WORKER.is_file(), "run ./controller/build first")
class ControllerTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = folder / "fixture"
        self.home.mkdir()
        self.runtime = folder / "run"
        self.runtime.mkdir(mode=0o700)
        self.state = self.runtime / "omarchy-projects"
        self.env = dict(HOME=str(self.home), PATH="/usr/bin:/usr/share/omarchy/bin",
                        XDG_RUNTIME_DIR=str(self.runtime), HYPRLAND_INSTANCE_SIGNATURE="fixture",
                        WAYLAND_DISPLAY="wayland-test", OMARCHY_PATH="/usr/share/omarchy")
        (self.runtime / "wayland-test").touch()

    def helper(self, action, **payload):
        return json.loads(subprocess.check_output(
            ["/usr/bin/python", "-EsB", ROOT / "projects.py", action, json.dumps(payload)],
            env=self.env, timeout=15))

    def worker(self):
        p = subprocess.Popen([ROOT / "native/navigate", "serve"], env=self.env,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        def close():
            p.stdin.close()
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            p.stdout.close()
        self.addCleanup(close)
        return p

    def receive(self, proc):
        self.assertTrue(select.select([proc.stdout], [], [], 25)[0], "missing controller reply")
        msg = json.loads(proc.stdout.readline())
        self.assertNotIn("error", msg)
        self.assertTrue(Path(f"/proc/{proc.pid}/exe").samefile(WORKER))
        with (self.state / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return msg

    def test_first_install_and_pipe(self):
        p = self.worker()
        p.stdin.write("list\n")
        p.stdin.flush()
        msg = self.receive(p)
        self.assertEqual(msg.pop("command"), "list")
        self.assertEqual(msg.pop("accents"), {"": ""})
        self.assertEqual(msg, self.helper("list"))
        self.assertEqual(msg["items"], [])
        palette = self.home / ".local/state/omarchy/current/theme/colors.toml"
        palette.parent.mkdir(parents=True)
        palette.write_text('accent = "#8D5C4A"')
        self.helper("save", name="Example", color="#5F5F5F")
        p.stdin.write("list\n")
        p.stdin.flush()
        msg = self.receive(p)
        self.assertEqual(msg["items"], self.helper("list")["items"])
        self.assertEqual(msg["accents"], {"": "#8D5C4A"})

    @unittest.skipUnless(os.environ.get("OMARCHY_PROJECTS_TEST_BWRAP") == "1", "requires real mounts")
    def test_open_and_reuse(self):
        path = self.runtime / "hypr/fixture/.socket.sock"
        path.parent.mkdir(parents=True)
        server = self.enterContext(socket.socket(socket.AF_UNIX))
        server.bind(str(path))
        server.settimeout(25)
        server.listen()
        item, = self.helper("save", name="Client", color="#5588BB")["items"]
        key = item["id"]
        p = self.worker()
        def answer(expected, result):
            with server.accept()[0] as conn:
                conn.settimeout(3)
                self.assertEqual(conn.recv(4096).decode(), expected)
                conn.sendall(result.encode())

        def monitor(group):
            return json.dumps([dict(name="TEST-1", focused=True, activeWorkspace=dict(
                id=3 if group == "main" else -1, name="3" if group == "main" else f"proj-{key}-0-1"))])

        # No real display socket, user profile or session bus is available.
        current = "main"
        broker = None
        try:
            for command, target in [(key, key), ("previous", "main"), ("next", key), ("main", "main")]:
                p.stdin.write(command + "\n")
                p.stdin.flush()
                answer("j/monitors", monitor(current))
                slot = 3 if target == "main" else 1
                answer(f'/eval o.projects.show("{target}",{{["TEST-1"]={slot}}},"TEST-1")', "ok")
                answer("j/monitors", monitor(target))
                reply = self.receive(p)
                self.assertNotIn("accents", reply)
                self.assertEqual(reply["items"], [dict(item, running=True)])
                self.assertEqual((self.state / "current").read_text(), target)
                marker = (self.state / key).read_bytes()
                if broker is not None:
                    self.assertEqual(marker, broker)
                broker, current = marker, target
        finally:
            # The isolated compositor no longer has to answer a stop request.
            (self.state / "current").write_text("main")
            if (self.state / key).exists():
                # Use the fixture's private broker directly, never a desktop action.
                folder = (self.state / key).read_text().split()[2]
                with socket.socket(socket.AF_UNIX) as stop:
                    stop.settimeout(3)
                    stop.connect(str(self.state / folder / "launch.sock"))
                    stop.sendall(b'{"kind":"stop","args":[]}\n')
                    self.assertTrue(json.loads(stop.recv(1024))["ok"])
