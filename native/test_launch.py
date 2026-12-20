"""Check project launch routing without opening windows or running any apps."""
from pathlib import Path
import unittest
from unittest.mock import patch

if __package__:
    from . import launch
else:
    import launch


class LaunchTest(unittest.TestCase):
    def desktop(self, name):
        return launch.command("desktop", [name + ".desktop"])

    def test_browser_and_native_desktop_are_different(self):
        self.assertEqual(self.desktop("ChatGPT"), [launch.CHROME, "--app=https://chatgpt.com"])
        self.assertEqual(self.desktop("chatgpt"), ["/usr/bin/codex-desktop"])
        self.assertEqual(self.desktop("Google Maps"), [launch.CHROME, "--app=https://maps.google.com"])
        with patch.object(launch.os, "access", return_value=False):
            self.assertEqual(self.desktop("antigravity")[0], "/opt/antigravity/antigravity")
        with patch.object(launch.os, "access", return_value=True):
            self.assertEqual(self.desktop("antigravity")[0],
                             str(Path.home() / ".local/opt/antigravity/antigravity"))
        for name in ("omarchy-browser", "google-chrome", "com.google.Chrome"):
            self.assertEqual(self.desktop(name), [launch.CHROME])
        self.assertEqual(launch.command("private", []), [launch.CHROME, "--incognito"])

    def test_desktop_and_tui(self):
        self.assertEqual(self.desktop("chromium"), ["/usr/bin/gtk-launch", "--", "chromium.desktop"])
        self.assertEqual(launch.command("app", ["omacalc"]), self.desktop("omacalc"))
        self.assertEqual(self.desktop("Activity Monitor"), launch.command("tui", ["btop"]))
        self.assertEqual(self.desktop("Herdr")[-1], "/usr/bin/herdr")
        self.assertEqual(launch.command("tmux", [])[-5:], ["/usr/bin/tmux", "new-session", "-A", "-s", "Work"])

    def test_project_working_directory(self):
        work = str(Path.home() / "Work")
        self.assertEqual(self.desktop("omarchy-terminal"), ["/usr/bin/foot", "--working-directory=" + work])
        self.assertEqual(launch.command("terminal", ["--pid=42"]), self.desktop("omarchy-terminal"))
        self.assertEqual(launch.command("files", []), ["/usr/bin/folio", work])
        with patch.object(launch.os, "access", return_value=False):
            self.assertEqual(launch.command("editor", [])[-1], "/usr/bin/nvim")
        with patch.object(launch.os, "access", return_value=True):
            self.assertEqual(launch.command("editor", []), ["/usr/bin/plain"])

    def test_agents(self):
        for agent in ("codex", "agy", "claude", "pi"):
            cmd = self.desktop("omarchy-agent-" + agent)
            self.assertEqual(cmd[0], "/usr/bin/foot")
            self.assertIn("--app-id=org.omarchy." + agent, cmd)
            self.assertEqual(cmd[-1], "/usr/bin/" + agent)
            self.assertEqual(cmd, launch.command("agent", ["--agent", agent]))
        self.assertEqual(self.desktop("omarchy-agent-codex"), launch.command("codex-cli", []))
        self.assertEqual(self.desktop("omarchy-agent")[-2:],
                         ["/run/user/facets/project/native/launch.py", "--pick"])

    def test_webapp_url_is_one_argument(self):
        url = "https://example.org/?x=1&y=$(ignored)"
        self.assertEqual(launch.command("webapp", ["example", url]), [launch.CHROME, "--app=" + url])
        self.assertEqual(launch.command("chrome", [url]), [launch.CHROME, url])

    def test_invalid_requests_never_fall_back_to_host(self):
        for kind, args in [
                ("desktop", [x]) for x in ("../a.desktop", "-a.desktop", "x\n.desktop",
                                           "no-file-here-99.desktop", "x;cmd.desktop", "foo")
        ] + [
            ("webapp", ["file:///etc/passwd"]), ("webapp", ["--new-window"]),
            ("chrome", ["--user-data-dir=/tmp"]), ("app", ["bash", "-c", "foo"]),
            ("terminal", ["-e", "sh"]), ("tui", ["/tmp/btop"]),
            ("agent", ["bogus"]), ("desktop", []), ("unknown", []),
            ("files", [None]), ("codex", "x"), ("tui", ["x" * 4097])
        ]:
            with self.subTest(kind=kind, args=args), self.assertRaises(ValueError):
                launch.command(kind, args)


if __name__ == "__main__":
    unittest.main()
