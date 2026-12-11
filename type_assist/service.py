import asyncio
import fcntl
import json
import os
from pathlib import Path
import signal
import socket

from .session import Session


def socket_path() -> Path:
    runtime = os.getenv("XDG_RUNTIME_DIR")
    if not runtime:
        raise RuntimeError("XDG_RUNTIME_DIR is missing. Run type-assist in your desktop session.")
    return Path(runtime) / "type-assist" / "control.sock"


def notify_systemd(message: bytes) -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if address:
        if address.startswith("@"):
            address = "\0" + address[1:]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
            channel.sendto(message, address)


async def serve(session: Session) -> None:
    path = socket_path()
    path.parent.mkdir(mode=0o700, exist_ok=True)
    with (path.parent / "daemon.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("type-assist is already running.") from None
        path.unlink(missing_ok=True)
        done = asyncio.Event()
        drain_dictation = False

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal drain_dictation
            try:
                line = await asyncio.wait_for(reader.readline(), timeout=3)
                command = line.decode("ascii").strip()
                if command == "quit":
                    session.command("stop")
                    drain_dictation = True
                    # A launcher activation during the final phrase must queue a fresh start.
                    notify_systemd(b"STOPPING=1")
                    done.set()
                    response = "exiting"
                elif done.is_set():
                    response = "error: Type Assist is exiting."
                elif command == "stats":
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
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, done.set)
        try:
            async with server:
                notify_systemd(b"READY=1")
                await done.wait()
        finally:
            path.unlink(missing_ok=True)
            if drain_dictation and session.job is not None:
                # Allow pending words to reach the editor, including a mid-phrase stop.
                await asyncio.wait({session.job}, timeout=15)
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
