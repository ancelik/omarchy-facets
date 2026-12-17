"""Exercise the bar controller as a stream with an isolated state directory."""
import fcntl
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch.dict(os.environ, XDG_RUNTIME_DIR="/nonexistent"):
    import projects as controller
    import registry


class NavigationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(controller, "STATE", root))
        self.enterContext(patch.object(registry, "DATA", root / "data"))
        self.choices = self.enterContext(patch.object(controller.themes, "choices", return_value=["light"]))
        registry.initialize()
        self.item = registry.save({"name": "Example", "color": "#4369ac"})
        self.key = self.item["id"]
        self.output = StringIO()

    def run_commands(self, *commands):
        controller.serve(StringIO("".join(c + "\n" for c in commands)), self.output)
        return [json.loads(s) for s in self.output.getvalue().splitlines()]

    def test_serializes_dropdown_and_keyboard_without_rescanning_themes(self):
        visits = []
        def change(key):
            visits.append(key)
            registry._write(controller.STATE / "current", key.encode())

        with patch.object(controller, "switch", side_effect=change), \
                patch.object(controller, "start"), patch.object(controller, "style"):
            results = self.run_commands("list", self.key, "next", "previous", "main")
        self.assertEqual(visits, [self.key, "main", self.key, "main"])
        self.assertEqual(results[0]["themes"], ["light"])
        self.assertTrue(all("themes" not in result for result in results[1:]))
        self.assertTrue(all(result["items"][0]["id"] == self.key for result in results))
        self.choices.assert_called_once_with()

    def test_failures_and_invalid_commands_do_not_remove_or_replay(self):
        with patch.object(controller, "launch", side_effect=RuntimeError), \
                patch.object(controller, "main_desktop") as home, patch.object(controller, "send") as send:
            results = self.run_commands("remove", "stop", "../profile", self.key, "main")
        self.assertEqual([r.get("error") for r in results], ["error"] * 4 + [None])
        home.assert_called_once_with()
        send.assert_not_called()
        self.assertEqual(registry.records(), [self.item])

    def test_no_lock_while_waiting_for_input_or_writing_a_reply(self):
        lock = self.enterContext((controller.STATE / "lock").open("a"))
        def unlocked():
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(lock, fcntl.LOCK_UN)

        class Pipe(StringIO):
            def readline(self, size=-1):
                unlocked()
                return super().readline(size)
            def write(self, text):
                unlocked()
                return super().write(text)

        def while_switching(command):
            with self.assertRaises(BlockingIOError):
                unlocked()
            return {}
        out = Pipe()
        with patch.object(controller, "navigation", side_effect=while_switching):
            controller.serve(Pipe("main\nnext\n"), out)
        self.assertEqual(len(out.getvalue().splitlines()), 2)
        unlocked()

    def test_oversized_and_incomplete_lines_never_execute(self):
        with patch.object(controller, "navigation") as command:
            for text in ("main", "x" * 128 + "\nmain\n"):
                controller.serve(StringIO(text), self.output)
        command.assert_not_called()


class CompositorTests(unittest.TestCase):
    def test_switch_uses_the_native_protocol_for_both_heads(self):
        with patch.object(controller, "compositor", side_effect=['[]', 'ok']) as ipc, \
                patch.object(controller.subprocess, "run") as cli:
            self.assertEqual(controller.monitors(), [])
            controller.show("main", {"TEST-1": 1, "TEST-2": 4}, "TEST-2")
            self.assertEqual([c.args[0] for c in ipc.call_args_list], [
                "j/monitors", '/eval o.projects.show("main",{["TEST-1"]=1,["TEST-2"]=4},"TEST-2")'])
            cli.assert_not_called()

    def test_missing_socket_falls_back_before_dispatch_only(self):
        with patch.dict(os.environ, HYPRLAND_INSTANCE_SIGNATURE=""), \
                patch.object(controller.subprocess, "run") as cli:
            cli.return_value.stdout = "[]"
            self.assertEqual(controller.monitors(), [])
            self.assertEqual(cli.call_args.args[0], ["/usr/bin/hyprctl", "monitors", "-j"])
        with patch.object(controller, "compositor", side_effect=[TimeoutError, "rejected"]), \
                patch.object(controller.subprocess, "run") as cli:
            for exception in (TimeoutError, RuntimeError):
                with self.assertRaises(exception):
                    controller.show("main", {"TEST-1": 1}, "TEST-1")
            cli.assert_not_called()
