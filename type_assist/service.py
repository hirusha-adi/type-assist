import asyncio
import fcntl
import json
import os
from pathlib import Path
import signal

from .session import Session


def socket_path() -> Path:
    runtime = os.getenv("XDG_RUNTIME_DIR")
    if not runtime:
        raise RuntimeError("XDG_RUNTIME_DIR is missing. Run type-assist in your desktop session.")
    return Path(runtime) / "type-assist" / "control.sock"


async def serve(session: Session) -> None:
    path = socket_path()
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with (path.parent / "daemon.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("type-assist is already running.") from None
        path.unlink(missing_ok=True)

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                line = await asyncio.wait_for(reader.readline(), timeout=3)
                command = line.decode("ascii").strip()
                if command == "stats":
                    response = json.dumps(await session.stats())
                else:
                    response = session.command(command)
            except (ValueError, RuntimeError, TimeoutError) as exc:
                response = f"error: {exc}"
            try:
                writer.write((response + "\n").encode())
                await writer.drain()
            except ConnectionError:
                pass
            finally:
                writer.close()

        server = await asyncio.start_unix_server(handle, path, limit=128)
        os.chmod(path, 0o600)
        done = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, done.set)
        try:
            async with server:
                await done.wait()
        finally:
            path.unlink(missing_ok=True)
            await session.close()
            for sig in (signal.SIGTERM, signal.SIGINT):
                loop.remove_signal_handler(sig)


async def request(command: str) -> str:
    try:
        reader, writer = await asyncio.open_unix_connection(socket_path())
    except (FileNotFoundError, ConnectionRefusedError):
        raise RuntimeError(
            "Dictation service is offline. Run systemctl --user start type-assist.service."
        ) from None
    try:
        writer.write((command + "\n").encode("ascii"))
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=5)
        if not line:
            raise RuntimeError("Dictation service disconnected.")
        return line.decode().strip()
    finally:
        writer.close()
        await writer.wait_closed()
