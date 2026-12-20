"""Native switching with a fake compositor, temporary homes and no live sockets."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch.dict(os.environ, XDG_RUNTIME_DIR="/nonexistent"):
    import projects
    import registry
    import session


class ProjectSessionTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.host = tmp / "host"
        self.data = self.host / ".local/share/omarchy-projects"
        self.runtime = tmp / "runtime"
        self.state = self.runtime / "omarchy-projects"
        self.state.mkdir(mode=0o700, parents=True)
        self.display = self.runtime / "wayland-fixture"
        self.display.touch()
        self.enterContext(patch.dict(os.environ, HOME=str(self.host),
                                     XDG_RUNTIME_DIR=str(self.runtime), WAYLAND_DISPLAY=self.display.name))
        for key in ("a", "b", "c"):
            (self.state / (key + ".theme")).mkdir(mode=0o700)
            self.control(key).mkdir(mode=0o700)
        self.enterContext(patch.object(registry, "DATA", self.data))
        self.enterContext(patch.object(session, "HOME", self.host))
        self.enterContext(patch.object(session, "RUNTIME", self.runtime))
        self.enterContext(patch.object(projects, "STATE", self.state))
        self.start = self.enterContext(patch.object(projects, "start"))
        self.real_show = projects.show
        self.show = self.enterContext(patch.object(projects, "show", side_effect=self.fake_show))
        self.enterContext(patch.object(projects.themes, "choices", return_value=[]))
        self.enterContext(patch.object(projects.themes, "update", return_value=False))
        self.monitors = [
            {"id": 0, "name": "TEST-1", "focused": True, "activeWorkspace": {"id": 7, "name": "7"}},
            {"id": 1, "name": "TEST-2", "focused": False, "activeWorkspace": {"id": 13, "name": "13"}},
        ]
        self.enterContext(patch.object(projects, "hypr", self.fake_hypr))
        registry.initialize()

    def seed_legacy(self, keys):
        for key in keys:
            registry._commit(registry._new(key, "Facet " + key.upper(), "#3F9EDA"))

    def control(self, key):
        return self.state / (key + ".control")

    def fake_hypr(self, action, *args):
        if action == "monitors":
            return json.dumps(self.monitors)
        if action == "activeworkspace":
            return json.dumps(next(m["activeWorkspace"] for m in self.monitors if m["focused"]))
        self.fail(f"Unexpected compositor request {action}")

    def fake_show(self, project, slots, focus):
        for monitor in self.monitors:
            block = monitor["id"]
            slot = slots.get(monitor["name"], 1)
            number = block * 10 + slot
            monitor["focused"] = monitor["name"] == focus
            monitor["activeWorkspace"] = (
                {"id": number, "name": str(number)} if project == "main" else
                {"id": -1000 - number, "name": f"proj-{project}-{block}-{slot}"})

    def contexts(self):
        return [projects.context(m["activeWorkspace"]) for m in self.monitors]

    def mark_running(self, project):
        # A real start time for this test process, without ever signaling a process.
        pid = os.getpid()
        (self.state / project).write_text(f"{pid} {projects.stamp(pid)} {self.control(project).name}")
        return pid

    def test_login_home_with_only_selected_project_app_profile(self):
        self.seed_legacy("abc")
        injected = {"OPENAI_API_KEY": "host-key", "CODEX_HOME": "/host/codex",
                    "DBUS_SESSION_BUS_ADDRESS": "host-bus", "SSH_AUTH_SOCK": "/host/ssh"}
        with patch.dict(os.environ, {**injected, "QT_IM_MODULE": "fcitx",
                                     "XMODIFIERS": "@im=fcitx", "TZ": "America/Chicago",
                                     "LC_TIME": "C.UTF-8"}):
            cmd = session.command("b", self.control("b"))
        self.assertIn("--clearenv", cmd)
        self.assertEqual(cmd[cmd.index("QT_QPA_PLATFORMTHEME") + 1], "qtengine")
        self.assertIn("--unshare-all", cmd)
        self.assertIn("--new-session", cmd)
        self.assertNotIn(str(self.state), cmd)
        self.assertNotIn(str(self.runtime), cmd)
        for key, value in injected.items():
            if key != "CODEX_HOME":
                self.assertNotIn(key, cmd)
            self.assertNotIn(value, cmd)
        binds = {cmd[i+2]: cmd[i+1] for i, arg in enumerate(cmd) if arg == "--bind"}
        dev_binds = {cmd[i+2]: cmd[i+1] for i, arg in enumerate(cmd) if arg == "--dev-bind"}
        self.assertEqual(binds["/"], "/")
        self.assertEqual(dev_binds["/dev"], "/dev")
        self.assertEqual(binds[str(self.host)], str(self.host))
        self.assertEqual(binds[f"{session.FACETS_ROOT}/control"], str(self.control("b")))
        for name in session.APP_STATE:
            self.assertEqual(binds[str(self.host / name)], str(self.data / "b/home" / name))
        self.assertNotIn(str(self.host / "Work"), binds)
        self.assertIn("--share-net", cmd)
        self.assertFalse(any(p.startswith(str(self.data / "a")) or p.startswith(str(self.data / "c"))
                             for p in cmd))
        env = {cmd[i+1]: cmd[i+2] for i, arg in enumerate(cmd) if arg == "--setenv"}
        self.assertEqual(env["HOME"], str(self.host))
        self.assertEqual(env["CODEX_HOME"], str(self.host / ".codex"))
        self.assertEqual(env["PROJECT_ID"], "b")
        self.assertEqual(env["OMARCHY_PROJECT_ID"], "b")
        self.assertEqual(env["WAYLAND_DISPLAY"], "wayland-project")
        self.assertEqual(env["QT_IM_MODULE"], "fcitx")
        self.assertEqual(env["XMODIFIERS"], "@im=fcitx")
        self.assertEqual(env["TZ"], "America/Chicago")
        self.assertEqual(env["LC_TIME"], "C.UTF-8")
        self.assertIn(str(self.host / ".local/share/mise/shims"), env["PATH"].split(":"))
        self.assertNotIn("WAYLAND_SOCKET", env)
        readonly = {cmd[i+2]: cmd[i+1] for i, arg in enumerate(cmd) if arg == "--ro-bind"}
        self.assertEqual(readonly[f"{session.FACETS_ROOT}/profile"], str(self.data / "b/profile"))
        self.assertEqual(readonly[env["XDG_RUNTIME_DIR"] + "/wayland-project"], str(self.display))

    def test_runtime_sockets_x11_and_shared_local_tools(self):
        import socket as sockmod
        self.seed_legacy("b")
        pw = self.runtime / "pipewire-0"
        pulse_dir = self.runtime / "pulse"
        pulse_dir.mkdir(mode=0o700)
        pulse = pulse_dir / "native"
        s1 = sockmod.socket(sockmod.AF_UNIX)
        s2 = sockmod.socket(sockmod.AF_UNIX)
        self.addCleanup(s1.close)
        self.addCleanup(s2.close)
        s1.bind(str(pw))
        s2.bind(str(pulse))
        for rel in (".local/bin", ".local/opt", ".local/share/mise", ".local/share/fonts"):
            (self.host / rel).mkdir(parents=True, exist_ok=True)
        with patch.dict(os.environ, DISPLAY=":0", XMODIFIERS="bad value", TZ="bad;tz"):
            cmd = session.command("b", self.control("b"))
        binds = {cmd[i+2]: cmd[i+1] for i, arg in enumerate(cmd) if arg == "--bind"}
        readonly = {cmd[i+2]: cmd[i+1] for i, arg in enumerate(cmd) if arg == "--ro-bind"}
        env = {cmd[i+1]: cmd[i+2] for i, arg in enumerate(cmd) if arg == "--setenv"}
        rt = env["XDG_RUNTIME_DIR"]
        self.assertEqual(readonly[rt + "/pipewire-0"], str(pw))
        self.assertEqual(readonly[rt + "/pulse/native"], str(pulse))
        self.assertEqual(binds[str(self.host / ".local/bin")], str(self.host / ".local/bin"))
        self.assertEqual(binds[str(self.host / ".local/share/mise")], str(self.host / ".local/share/mise"))
        self.assertEqual(readonly[str(self.host / ".local/opt")], str(self.host / ".local/opt"))
        self.assertEqual(readonly[str(self.host / ".local/share/fonts")], str(self.host / ".local/share/fonts"))
        self.assertNotIn("XMODIFIERS", env)
        self.assertNotIn("TZ", env)
        if Path("/tmp/.X11-unix").is_dir():
            self.assertEqual(readonly["/tmp/.X11-unix"], "/tmp/.X11-unix")
            self.assertEqual(env["DISPLAY"], ":0")
            self.assertEqual(env["QT_QPA_PLATFORM"], "wayland;xcb")
        with patch.dict(os.environ, DISPLAY="bad:0"):
            bad_cmd = session.command("b", self.control("b"))
            bad_env = {bad_cmd[i+1]: bad_cmd[i+2] for i, arg in enumerate(bad_cmd) if arg == "--setenv"}
            self.assertNotIn("DISPLAY", bad_env)
            self.assertEqual(bad_env["QT_QPA_PLATFORM"], "wayland")

    def test_reject_symlinked_shared_local_target_in_profile(self):
        self.seed_legacy("b")
        (self.host / ".local/share/mise").mkdir(parents=True)
        (self.data / "b/home/.local/share").mkdir(parents=True)
        (self.data / "b/home/.local/share/mise").symlink_to(self.host)
        with self.assertRaises(ValueError):
            session.command("b", self.control("b"))

    def test_reject_invalid_and_unknown_projects_before_connecting(self):
        for value in ["../b", "a\n", "a b", 'x", "bad', "", None, "ABC", "0000000000000000"]:
            for fn in [projects.launch, lambda key: session.command(key, self.control("a"))]:
                with self.subTest(value=value, fn=fn), self.assertRaises(ValueError):
                    fn(value)
        self.start.assert_not_called()
        self.show.assert_not_called()

    def test_reject_symlinked_desktop_home(self):
        self.seed_legacy("a")
        link = self.data / "a/home"
        link.rename(link.with_name("unused"))
        link.symlink_to(self.host)
        with self.assertRaises(ValueError):
            session.command("a", self.control("a"))

    def test_main_is_the_only_initial_choice_and_cannot_be_removed(self):
        self.assertEqual(projects.request("list", {})["items"], [])
        for action in ("next", "previous"):
            projects.request(action, {})
            self.assertEqual(projects.selected(), "main")
        for key in ("main", "../main", "a", "0000000000000000"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                projects.request("remove", {"id": key, "running": True})
        self.start.assert_not_called()
        self.show.assert_not_called()
        self.assertEqual(registry.records(), [])

    def test_add_remove_restore_preserves_user_files_and_app_data(self):
        item, = projects.request("save", {"name": "Studio", "color": "#112233"})["items"]
        key = item["id"]
        app = self.data / key / "home" / "settings"
        document = self.host / "notes"
        app.write_text("app data")
        document.write_text("shared file")
        with patch.object(projects, "send") as send:
            removed = projects.request("remove", {"id": key})["items"]
            self.assertEqual(removed, [dict(item, archived=True)])
            self.assertEqual(projects.request("list", {})["items"], removed)
            projects.request("next", {})
            self.show.assert_not_called()
            self.start.assert_not_called()
            self.assertEqual(app.read_text(), "app data")
            self.assertEqual(document.read_text(), "shared file")
            self.assertEqual(projects.request("restore", {"id": key})["items"], [item])
            send.assert_not_called()
        self.assertEqual(app.read_text(), "app data")
        self.assertEqual(document.read_text(), "shared file")

    def test_running_removal_requires_confirmation_before_quitting_and_hiding(self):
        item = registry.save({"name": "Studio", "color": "#112233"})
        key = item["id"]
        self.mark_running(key)
        projects.switch(key)

        def quit_apps(*_):
            self.assertEqual(self.contexts(), [("main", 7), ("main", 3)])
            self.assertEqual(registry.records(), [item])
            (self.state / key).write_text("stopped")

        with patch.object(projects, "send", side_effect=quit_apps) as send:
            for flags in ({}, {"running": False}, {"running": 1}, {"running": "true"}):
                with self.subTest(flags=flags), self.assertRaisesRegex(ValueError, "^removeRunningWarning$"):
                    projects.request("remove", {"id": key, **flags})
            self.assertEqual(projects.selected(), key)
            self.assertEqual(registry.records(), [item])
            send.assert_not_called()
            removed = projects.request("remove", {"id": key, "running": True})
            send.assert_called_once_with(key, "stop", [])
        self.assertEqual(removed["items"], [dict(item, running=False, archived=True)])
        self.assertTrue((self.data / key / "home").is_dir())

    def test_failure_to_quit_preserves_the_running_facet(self):
        self.seed_legacy("a")
        self.mark_running("a")
        with patch.object(projects, "send"), patch.object(projects.time, "sleep"):
            with self.assertRaises(RuntimeError):
                projects.request("remove", {"id": "a", "running": True})
        self.assertTrue(projects.process("a"))
        self.assertFalse(registry.records()[0]["archived"])

    def test_new_project_dispatch_uses_only_id(self):
        name = 'M&A <b>Example</b> "name"'
        item = registry.save({"name": name, "color": "#ffffff", "logo": ""})
        with patch.object(projects, "switch") as switch:
            projects.request("open", {"id": item["id"]})
            self.start.assert_called_once_with(item)
            switch.assert_called_once_with(item["id"])

    def test_workspace_context(self):
        self.assertEqual(self.contexts(), [("main", 7), ("main", 3)])
        self.assertEqual(projects.context({"id": 20, "name": "20"}), ("main", 10))
        self.assertEqual(projects.context({"id": -101, "name": "proj-a-0-10"}), ("a", 10))
        key = "fcda0123aaccffee"
        self.assertEqual(projects.context({"id": -102, "name": f"proj-{key}-1-4"}), (key, 4))
        for name in ("proj-a-1-11", "proj-aa-0-1", "proj-b-0-2/extra", "special:scratchpad"):
            self.assertEqual(projects.context({"id": -100, "name": name})[0], "main")

    def test_only_validated_values_reach_workspace_dispatch(self):
        for key, monitor, number in (("../a", "TEST-1", 2), ("b", 'TEST-1"]', 3),
                                     ("a", "TEST-2", 11), ("main", "TEST-2", True)):
            with self.assertRaises(ValueError):
                self.real_show(key, {monitor: number}, monitor)

    def test_facet_shortcuts_match_menu_order_wrap_and_skip_archived(self):
        self.seed_legacy("abc")
        registry.archive("b")
        for action, target in [("next", "a"), ("next", "c"), ("next", "main"),
                               ("previous", "c"), ("previous", "a"), ("previous", "main")]:
            projects.request(action, {})
            self.assertEqual(projects.selected(), target)
            self.assertEqual([group for group, slot in self.contexts()], [target] * 2)
        self.assertEqual(self.contexts(), [("main", 7), ("main", 3)])
        registry.archive("a")
        registry.archive("c")
        self.show.reset_mock()
        projects.request("next", {})
        self.show.assert_not_called()

    def test_shortcuts_skip_existing_symbols_codes_and_ambiguous_bindings(self):
        for key, code, mask, free in [
            ("Prior", 0, 64, ["next"]), ("PAGE_UP", 0, 64, ["next"]),
            ("Next", 0, 64, ["previous"]), ("Page_Down", 0, 64, ["previous"]),
            ("", 112, 64, ["next"]), ("", 117, 64, ["previous"]),
            ("Next", 0, 65, ["previous", "next"]),
        ]:
            with patch.object(projects, "hypr", return_value=json.dumps([
                    dict(key=key, keycode=code, modmask=mask)])) as hypr:
                projects.bind_shortcuts()
                self.assertEqual(hypr.call_args_list[0].args, ("binds", "-j"))
                self.assertEqual([c.args for c in hypr.call_args_list[1:]], [
                    ("eval", f'if o and o.projects then o.projects.bind_facet("{a}") end') for a in free])
        with patch.object(projects, "hypr", return_value='[{}]') as hypr:
            with self.assertRaises(ValueError):
                projects.bind_shortcuts()
            self.assertEqual(hypr.call_count, 1)

    def test_picker_then_keyboard_preserves_main_and_inheritance(self):
        self.seed_legacy("ab")
        self.mark_running("a")
        self.mark_running("b")
        projects.request("next", {})
        before = registry.records()
        with patch.object(projects.themes, "choices", return_value=["sample-night"]), \
             patch.object(projects.themes, "apply") as apply:
            projects.pin_theme("a", ["Sample Night"])
            self.assertEqual(registry.records(), [dict(before[0], theme="sample-night"), *before[1:]])
            apply.assert_called_once_with(self.state / "a.theme", transition=False)
            projects.request("next", {})
            apply.assert_called_with(None, transition=True)
            projects.request("previous", {})
            apply.assert_called_with(self.state / "a.theme", transition=True)
            projects.request("previous", {})
            apply.assert_called_with(None, transition=True)
            self.assertEqual(projects.selected(), "main")
            projects.request("style", {})
            self.assertEqual(projects.themes.update.call_args_list[-2].args, (self.state / "a.theme", "sample-night"))
            self.assertEqual(projects.themes.update.call_args_list[-1].args, (self.state / "b.theme", ""))
            projects.request("next", {})
            projects.request("save", before[0])
            apply.assert_called_with(None, transition=False)
            self.assertEqual(registry.records(), before)
            for args in (["bad-theme"], [], ["sample-night", "daylight"]):
                with self.assertRaises(ValueError):
                    projects.pin_theme("a", args)
            self.assertEqual(registry.records(), before)

    def test_switch_restores_separate_slots_across_both_monitors(self):
        projects.switch("a")
        self.assertEqual(self.contexts(), [("a", 1), ("a", 1)])
        self.fake_show("a", {"TEST-1": 2, "TEST-2": 10}, "TEST-2")
        projects.switch("b")
        self.assertEqual(self.contexts(), [("b", 1), ("b", 1)])
        self.assertTrue(self.monitors[1]["focused"])
        self.fake_show("b", {"TEST-1": 6, "TEST-2": 1}, "TEST-1")
        projects.switch("main")
        self.assertEqual(self.contexts(), [("main", 7), ("main", 3)])
        projects.switch("a")
        self.assertEqual(self.contexts(), [("a", 2), ("a", 10)])
        projects.switch("b")
        self.assertEqual(self.contexts(), [("b", 6), ("b", 1)])

    def test_partial_switch_rolls_back_both_screens(self):
        def partial_switch(project, slots, focus):
            self.fake_show(project, slots, focus)
            if project == "b":
                self.monitors[1]["activeWorkspace"] = {"name": "13", "id": 13}

        self.show.side_effect = partial_switch
        with self.assertRaises(RuntimeError):
            projects.switch("b")
        self.assertEqual(self.contexts(), [("main", 7), ("main", 3)])
        self.assertEqual(projects.selected(), "main")

    def test_stop_active_project_returns_home_before_sending_stop(self):
        self.seed_legacy("a")
        self.mark_running("a")
        projects.switch("a")

        def mock_stop(*_):
            self.assertEqual(self.contexts(), [("main", 7), ("main", 3)])
            (self.state / "a").write_text("stopped")

        with patch.object(projects, "send", side_effect=mock_stop) as send:
            items = projects.request("stop", {"id": "a"})["items"]
            send.assert_called_once_with("a", "stop", [])
        self.assertFalse(items[0]["running"])
        self.assertFalse(items[0]["archived"])
        self.assertTrue((self.data / "a/home").is_dir())

    def test_running_cannot_be_archived_and_stale_pid_is_not_running(self):
        self.seed_legacy("a")
        pid = self.mark_running("a")
        self.assertEqual([x["id"] for x in projects.request("list", {})["items"] if x["running"]], ["a"])
        with self.assertRaises(ValueError):
            projects.request("archive", {"id": "a"})
        self.assertFalse(registry.records()[0]["archived"])
        (self.state / "a").write_text(f"{pid} stale {self.control('a').name}")
        self.assertIsNone(projects.process("a"))
        archived = projects.request("archive", {"id": "a"})
        self.assertTrue(archived["items"][0]["archived"])
        with self.assertRaises(ValueError):
            projects.request("open", {"id": "a"})
        with self.assertRaises(ValueError):
            projects.launch("a")
        self.start.assert_not_called()
        self.show.assert_not_called()
        restored = projects.request("restore", {"id": "a"})
        self.assertFalse(restored["items"][0]["archived"])

    def test_initially_absent_credential_store_stays_in_its_project(self):
        self.seed_legacy("ab")
        host = self.host / ".aws"
        self.assertFalse(host.exists())
        for key in ("a", "b", "a"):
            cmd = session.command(key, self.control(key))
            mounts = {cmd[i+2]: Path(cmd[i+1]) for i,v in enumerate(cmd) if v == "--bind"}
            store = mounts[str(host)]
            self.assertEqual(store, self.data / key / "home/.aws")
            if key == "a":
                (store / "marker").write_text("a")
            else:
                self.assertFalse((store / "marker").exists())
        self.assertFalse((host / "marker").exists())
        self.assertEqual(host.stat().st_mode & 0o777, 0o700)

    def test_reject_symlinked_app_state_mounts(self):
        self.seed_legacy("b")
        for parent, name in ((self.host, ".config"), (self.data/"b/home", ".codex")):
            with self.subTest(name=name):
                dest = parent / name
                dest.symlink_to(self.host)
                try:
                    with self.assertRaises(ValueError):
                        session.command("b", self.control("b"))
                finally:
                    dest.unlink()

    @unittest.skipUnless(os.environ.get("OMARCHY_PROJECTS_TEST_BWRAP") == "1",
                         "set OMARCHY_PROJECTS_TEST_BWRAP=1 for real mounts")
    def test_shared_files_and_separate_app_state(self):
        self.seed_legacy("bc")
        for name in ["Work", "Documents", "Downloads", "new folder", ".config", ".codex", ".ssh",
                     ".local/bin", ".local/share/mise", ".local/share/fonts"]:
            (self.host / name).mkdir(parents=True, exist_ok=True)
        tool_bin = self.host / ".local/bin/sample-user-tool"
        tool_bin.write_text("#!/bin/sh\necho ok\n")
        tool_bin.chmod(0o755)
        (self.host / ".local/bin/uwsm-app").symlink_to(self.host / ".config/omarchy/plugins/fake/native/route.py")
        (self.host / ".local/share/mise/marker").write_text("shared-mise")
        (self.host / ".local/share/fonts/marker").write_text("shared-font")
        (self.host / ".config/user-dirs.dirs").write_text("folders")
        (self.host / ".claude.json").write_text("host")
        (self.host / ".ssh/marker").write_text("host")
        (self.host / ".codex/marker").write_text("host")
        (self.host / ".config/marker").write_text("host")
        (self.runtime / "host-secret").write_text("hidden")
        shared = self.host / "Work/example"
        shared.write_text("host")
        for key in ("b", "c"):
            old = self.data / key / "home/Work"
            old.mkdir()
            (old / "example").write_text("old")
            (self.control(key) / "marker").touch()
            cmd = session.command(key, self.control(key))
            tool = cmd[:cmd.index("--") + 1] + ["/usr/bin/python", "-IB", "-c"]
            source = """
import os, shutil, sys
from pathlib import Path
h = Path.home()
key = os.environ['PROJECT_ID']
assert Path('/run/user/facets/profile/profile.json').is_file()
assert Path('/run/user/facets/control/marker').is_file()
assert (Path(os.environ['XDG_RUNTIME_DIR'])/'wayland-project').is_file()
assert not (Path(os.environ['XDG_RUNTIME_DIR'])/'host-secret').exists()
assert not (h/'.local/share/omarchy-projects').exists()
assert (h/'.config/user-dirs.dirs').read_text() == 'folders'
assert (h/'.claude.json').read_text() == '{}'
assert (h/'.local/share/mise/marker').read_text() == 'shared-mise'
assert (h/'.local/share/fonts/marker').read_text() == 'shared-font'
assert shutil.which('sample-user-tool') == str(h/'.local/bin/sample-user-tool')
assert shutil.which('uwsm-app') != str(h/'.local/bin/uwsm-app')
mountinfo = Path('/proc/self/mountinfo').read_text()
assert any(' /run ' in line and 'master:' in line for line in mountinfo.splitlines()), 'host /run must propagate'
assert any(' /dev ' in line and 'nodev' not in line.split(' - ')[0] for line in mountinfo.splitlines()), '/dev must allow devices'
for name in ('.config', '.codex', '.ssh'):
    private = h / name / 'marker'
    assert not private.exists()
    private.write_text(key)
f = h / 'Work/example'
assert f.stat().st_ino == int(sys.argv[1])
assert f.read_text() == ('host' if key=='b' else 'hostb')
with f.open('a') as out: out.write(key)
for d in (h, h/'new folder', h/'Documents', h/'Downloads'):
    file = d/'shared'
    if key == 'b': file.write_text(key)
    else: assert file.read_text() == 'b'
"""
            subprocess.run(tool + [source, str(shared.stat().st_ino)], check=True, timeout=6)
            self.assertEqual((old / "example").read_text(), "old")
        self.assertEqual(shared.read_text(), "hostbc")
        self.assertEqual((self.host / ".claude.json").read_text(), "host")
        for name in (".config", ".codex", ".ssh"):
            self.assertEqual((self.host / name / "marker").read_text(), "host")
            for key in ("b", "c"):
                self.assertEqual((self.data / key / "home" / name / "marker").read_text(), key)


if __name__ == "__main__":
    unittest.main()
