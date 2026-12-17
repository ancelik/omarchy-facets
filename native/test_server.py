"""Broker protocol tests. No applications or graphical sessions are started."""
import asyncio
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch

if __package__:
    from . import server
else:
    import server


class BrokerTests(unittest.IsolatedAsyncioTestCase):
    def test_bad_input_does_not_launch(self):
        command = Mock()
        for request in (b"\xff\n", b"[]\n", b'{"kind":"stop"}', b'{"kind":1}\n',
                        b'{"kind":"ping","args":["bad"]}\n', b'{"kind":"app","args":"oops"}\n',
                        b'{"kind":"app","args":[null]}\n', b'{"kind":"app","args":["\\u0000"]}\n',
                        b'{"kind":"stop","extra":1}\n', b" " * server.MAX_REQUEST + b"\n"):
            with self.assertRaises(ValueError):
                server.dispatch(request, command)
        command.assert_not_called()

    def test_launch_preserves_argument_boundaries(self):
        args = ["a b", '$(echo hello); "quoted"', "<b>safe</b>"]
        argv = ["/usr/bin/fictional-application", *args]
        command = Mock(return_value=argv)
        request = json.dumps({"kind": "app", "args": args}).encode() + b"\n"
        with patch.object(os, "posix_spawnp") as spawn:
            self.assertFalse(server.dispatch(request, command))
            command.assert_called_once_with("app", args)
            self.assertEqual(spawn.call_args.args[:2], (argv[0], argv))

    def test_reap_drains_all_exited_children(self):
        with patch.object(os, "waitpid", side_effect=[(2, 0), (3, 1), (0, 0)]) as wait:
            server.reap()
            self.assertEqual(wait.call_count, 3)
            wait.assert_called_with(-1, os.WNOHANG)
        with patch.object(os, "waitpid", side_effect=ChildProcessError):
            server.reap()

    async def test_socket_protocol_and_stop(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        path = str(Path(tmp) / "launch.sock")
        stopping = asyncio.Event()
        command = Mock(side_effect=ValueError("sensitive detail"))
        task = asyncio.create_task(server.serve(path, command, stopping))

        async def exchange(request):
            reader, writer = await asyncio.open_unix_connection(path)
            try:
                writer.write(request)
                await writer.drain()
                return json.loads(await asyncio.wait_for(reader.read(), 2))
            finally:
                writer.close()
                await writer.wait_closed()

        try:
            await asyncio.sleep(0)
            if task.done():
                await task
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(await exchange(b'{"kind":"ping"}\n'), {"ok": True})
            self.assertEqual(await exchange(b'{"kind":"unknown"}\n'),
                             {"ok": False, "error": "invalid"})
            self.assertFalse((await exchange(b"x" * 65537 + b"\n"))["ok"])
            self.assertFalse(stopping.is_set())
            self.assertEqual(await exchange(b'{"kind":"stop","args":[]}\n'), {"ok": True})
            self.assertTrue(stopping.is_set())
        finally:
            stopping.set()
            await asyncio.wait_for(task, 2)
        self.assertFalse(os.path.exists(path))


if __name__ == "__main__":
    unittest.main()
