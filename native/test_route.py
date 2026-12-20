"""Exercise the native aliases without running a command or querying a session."""
import fcntl
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

if __package__:
    from . import route
else:
    import route


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.projects = MagicMock()
        self.projects.hypr.return_value = '{"name":"proj-b-2-10","id":-42}'
        self.projects.context.return_value = ("b", 10)
        self.projects.selected.return_value = "b"
        self.enterContext(patch.dict(sys.modules, projects=self.projects))
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR="/test"))
        for flag in ("HEADLESS", "OFFLINE", "SKIP_BACKGROUND"):
            os.environ.pop("OMARCHY_THEME_" + flag, None)
        self.execute = self.enterContext(patch.object(os, "execv"))
        self.notify = self.enterContext(patch.object(route.subprocess, "run"))
        self.lock = self.enterContext(patch.object(fcntl, "flock"))

    def test_launcher_aliases(self):
        cases = [
            ("uwsm-app", ["--", "gtk-launch", "--", "Google Maps.desktop"], "desktop", ["Google Maps.desktop"]),
            ("uwsm-app", ["--", "gtk-launch", "chatgpt.desktop"], "desktop", ["chatgpt.desktop"]),
            ("uwsm-app", ["--", "omawrite"], "app", ["omawrite"]),
            ("omacalc", [], "app", ["omacalc"]),
            ("omarchy-agent", ["--pick"], "agent", []),
            ("omarchy-agent", ["--agent", "codex", "--app-id=org.omarchy.codex"], "agent", ["codex"]),
            ("omarchy-launch-terminal", ["--pid=42"], "terminal", []),
            ("omarchy-launch-terminal-tmux", [], "tmux", []),
            ("omarchy-launch-terminal-herdr", [], "herdr", []),
            ("omarchy-launch-browser", [], "chrome", []),
            ("omarchy-launch-browser", ["--private"], "private", []),
            ("omarchy-launch-files", [], "files", []),
            ("omarchy-launch-files-cwd", [], "files", []),
            ("omarchy-launch-editor", [], "editor", []),
            ("omarchy-launch-tui", ["btop"], "tui", ["btop"]),
            ("omarchy-launch-or-focus-tui", ["cliamp"], "tui", ["cliamp"]),
            ("omarchy-launch-or-focus", ["^obsidian$", "uwsm-app -- obsidian"], "app", ["obsidian"]),
            ("omarchy-launch-webapp", ["https://example.org/?x=1&y=2"], "webapp", ["https://example.org/?x=1&y=2"]),
            ("omarchy-launch-or-focus-webapp", ["Example", "https://example.org"], "webapp", ["Example", "https://example.org"]),
            ("omarchy-launch-1password", [], "app", ["1password"]),
            ("omarchy-launch-signal", [], "app", ["signal-desktop"]),
            ("omarchy-launch-spotify", [], "desktop", ["Spotify.desktop"]),
        ]
        self.assertEqual({case[0] for case in cases} | {"omarchy-theme-set"}, set(route.COMMANDS))
        for name, args, kind, payload in cases:
            with self.subTest(name=name, args=args):
                self.projects.send.reset_mock()
                self.assertEqual(route.main(name, args), 0)
                self.projects.send.assert_called_once_with("b", kind, payload)
        self.execute.assert_not_called()
        self.notify.assert_not_called()

    def test_native_theme_picker_pins_only_active_facet_under_exclusive_lock(self):
        with patch.dict(os.environ, OMARCHY_THEME_WAIT="1"):
            self.assertEqual(route.main("omarchy-theme-set", ["sample-night"]), 0)
        self.assertEqual(self.lock.call_args.args[1], fcntl.LOCK_EX)
        self.projects.pin_theme.assert_called_once_with("b", ["sample-night"])
        self.projects.send.assert_not_called()
        self.execute.assert_not_called()
        self.projects.pin_theme.side_effect = ValueError("bad theme")
        self.assertEqual(route.main("omarchy-theme-set", ["unknown"]), 1)
        self.projects.selected.return_value = "main"
        self.assertEqual(route.main("omarchy-theme-set", ["daylight"]), 1)
        self.execute.assert_not_called()

    def test_main_and_maintenance_use_system_setter(self):
        cmd = "/usr/bin/omarchy-theme-set"
        self.projects.context.return_value = ("main", 3)
        self.projects.selected.return_value = "main"
        route.main("omarchy-theme-set", ["Daylight"])
        self.execute.assert_called_once_with(cmd, [cmd, "Daylight"])
        self.projects.hypr.reset_mock()
        for flag in ("HEADLESS", "OFFLINE", "SKIP_BACKGROUND"):
            self.execute.reset_mock()
            with patch.dict(os.environ, {"OMARCHY_THEME_" + flag: "1"}):
                route.main("omarchy-theme-set", ["daylight"])
                self.execute.assert_called_once_with(cmd, [cmd, "daylight"])
        self.projects.hypr.assert_not_called()
        self.projects.pin_theme.assert_not_called()

    def test_shared_lock_spans_lookup_and_delivery(self):
        lock = (self.projects.STATE / "lock").open.return_value.__enter__.return_value
        events = []
        self.lock.side_effect = lambda *_: events.append("locked")
        self.projects.hypr.side_effect = lambda *_: events.append("read") or '{"name":"proj-a-1-3"}'
        self.projects.send.side_effect = lambda *_: events.append("send")
        (self.projects.STATE / "lock").open.return_value.__exit__.side_effect = lambda *_: events.append("closed")
        route.main("omarchy-launch-terminal", [])
        self.lock.assert_called_once_with(lock, fcntl.LOCK_SH)
        self.projects.hypr.assert_called_once_with("activeworkspace", "-j")
        self.projects.context.assert_called_once_with({"name": "proj-a-1-3"})
        self.assertEqual(events, ["locked", "read", "send", "closed"])

    def test_main_preserves_argv_and_uses_absolute_path(self):
        self.projects.context.return_value = ("main", 1)
        self.projects.selected.return_value = "main"
        args = ["--", "gtk-launch", "--", "Something with spaces.desktop"]
        route.main("uwsm-app", args)
        self.execute.assert_called_once_with("/usr/bin/uwsm-app", ["/usr/bin/uwsm-app", *args])
        self.projects.send.assert_not_called()

    def test_switch_in_progress_does_not_open_a_host_app(self):
        self.projects.context.return_value = ("main", 1)
        self.assertEqual(route.main("uwsm-app", ["--", "gtk-launch", "--", "chatgpt.desktop"]), 1)
        self.execute.assert_not_called()
        self.projects.send.assert_not_called()

    def test_unrelated_tools_are_not_routed(self):
        cases = [
            ("uwsm-app", ["ping"]),
            ("uwsm-app", ["-p", "OOMPolicy=continue", "--", "foot"]),
            ("uwsm-app", ["--", "hyprsunset"]),
            ("omarchy-agent", ["--inline", "--agent", "codex"]),
            ("omarchy-launch-terminal", ["--dir=/tmp", "-e", "some-tool"]),
            ("omarchy-launch-editor", ["/path/to/host/config"]),
            ("omarchy-launch-tui", ["nvim", "--", "/path/to/host/config"]),
        ]
        for name, args in cases:
            self.execute.reset_mock()
            route.main(name, args)
            path = "/usr/bin/" + name
            self.execute.assert_called_once_with(path, [path, *args])
        self.projects.hypr.assert_not_called()
        self.projects.send.assert_not_called()

    def test_rejected_app_never_launches_outside_project(self):
        unsafe = '<img src="https://example.invalid/">'
        self.projects.send.side_effect = RuntimeError(unsafe)
        self.assertEqual(route.main("uwsm-app", ["--", "gtk-launch", "--", unsafe]), 1)
        self.execute.assert_not_called()
        self.notify.assert_called_once()
        self.assertNotIn(unsafe, str(self.notify.call_args))

    def test_inside_facet_bypasses_host_routing(self):
        with patch.dict(os.environ, PROJECT_ID="b"):
            route.main("omarchy-agent", ["--pick"])
        self.execute.assert_called_once_with("/usr/bin/omarchy-agent", ["/usr/bin/omarchy-agent", "--pick"])
        self.projects.hypr.assert_not_called()
        self.projects.send.assert_not_called()

    def test_bad_workspace_and_unknown_alias(self):
        self.projects.hypr.return_value = "{}"
        self.assertEqual(route.main("omarchy-launch-terminal", []), 1)
        self.assertEqual(route.main("../sh", ["-c", "foo"]), 2)
        self.projects.send.assert_not_called()
        self.execute.assert_not_called()
