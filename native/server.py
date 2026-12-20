"""PID 1 for one project. Serve local launch requests and reap adopted children."""
import asyncio
import json
import os
from pathlib import Path
import signal
import socket


SOCKET = "/run/user/facets/control/launch.sock"
MAX_REQUEST = 64 * 1024


def reap():
    """Reap direct children and orphans, even when several exit on the same signal."""
    try:
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass
    except ChildProcessError:
        pass


def dispatch(line, command):
    if not line.endswith(b"\n") or len(line) > MAX_REQUEST:
        raise ValueError
    obj = json.loads(line.decode("utf-8"))
    if not isinstance(obj, dict) or obj.keys() - {"kind", "args"}:
        raise ValueError
    kind, args = obj.get("kind"), obj.get("args", [])
    if (not isinstance(kind, str) or not kind or not isinstance(args, list)
            or any(not isinstance(arg, str) or "\0" in arg for arg in args)):
        raise ValueError
    if kind in ("ping", "stop"):
        if args:
            raise ValueError
        return kind == "stop"

    argv = command(kind, args)
    if not isinstance(argv, list) or not argv or not all(isinstance(v, str) for v in argv):
        raise ValueError
    # No shell, no inherited IPC descriptors, and no app output sent to the host.
    os.posix_spawnp(argv[0], argv, os.environ, setsid=True, setsigdef=(signal.SIGPIPE,))
    return False


async def handle(reader, writer, command, stopping):
    stop = False
    try:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=3)
            if stopping.is_set():
                raise ValueError
            stop = dispatch(line, command)
            reply = {"ok": True}
        except (ValueError, TypeError, RecursionError, TimeoutError):
            reply = {"ok": False, "error": "invalid"}
        except OSError:
            reply = {"ok": False, "error": "failed"}
        writer.write(json.dumps(reply).encode() + b"\n")
        await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()
        if stop:
            stopping.set()


async def serve(path, command, stopping):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        # A pre-existing endpoint is an error. Never displace another broker.
        sock.bind(path)
        os.chmod(path, 0o600)
        server = await asyncio.start_unix_server(
            lambda r, w: handle(r, w, command, stopping), sock=sock, limit=MAX_REQUEST)
        async with server:
            await stopping.wait()
            server.close()
            server.close_clients()


async def main():
    if os.getpid() != 1 or not os.environ.get("PROJECT_ID"):
        raise SystemExit("Run only as PID 1 inside an Omarchy project")
    import launch

    os.umask(0o077)
    with open(os.devnull, "r+b") as sink:
        for fd in (0, 1, 2):
            os.dup2(sink.fileno(), fd)
    loop = asyncio.get_running_loop()
    stopping = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        loop.add_signal_handler(sig, stopping.set)
    loop.add_signal_handler(signal.SIGCHLD, reap)
    reap()
    await serve(SOCKET, launch.command, stopping)

    # Give processes in this PID namespace a chance to flush their state before
    # PID 1 exits. Only direct children (including adopted orphans) are signaled.
    children = Path("/proc/1/task/1/children")
    for child in children.read_text().split():
        try:
            os.kill(int(child), signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = loop.time() + 2
    while children.read_text().strip() and loop.time() < deadline:
        await asyncio.sleep(0.05)


if __name__ == "__main__":
    asyncio.run(main())
