import asyncio
from contextlib import suppress
import fcntl
import json
import os
from pathlib import Path
import signal
import socket
import sys

from .audio import sources
from .installation import Installation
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


async def probe_gpu() -> dict[str, str | int]:
    """Probe in a short-lived process so opening setup leaves the GPU free."""
    process = None
    try:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "type_assist", "device", "--json",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        output, errors = await asyncio.wait_for(process.communicate(), timeout=8)
        if process.returncode == 0:
            return {**json.loads(output), "error": ""}
        lines = errors.decode(errors="replace").strip().splitlines()
        detail = lines[-1].removeprefix("type-assist: ") if lines else "Check your Vulkan driver."
        return {"name": "", "error": detail}
    except (OSError, ValueError, TimeoutError) as exc:
        return {"name": "", "error": str(exc) or "GPU detection timed out. Check your Vulkan driver."}
    finally:
        if process is not None and process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.communicate()


async def stream_test(session: Session, state: str, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
    """Only this connection receives the preview. Closing it releases the microphone."""
    job = None
    stop = None
    connected = True

    async def send(**event: str) -> None:
        writer.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
        await asyncio.wait_for(writer.drain(), timeout=3)

    async def emit(text: str) -> None:
        nonlocal connected
        if connected:
            try:
                await send(text=text)
            except (ConnectionError, TimeoutError):
                connected = False
                session.command("stop")

    try:
        if state == "setup":
            raise RuntimeError("Complete model and GPU setup on the Installation page before testing.")
        if state == "checking-model":
            raise RuntimeError("The speech model is being verified. Try again when it is ready.")
        job = session.start_preview(emit)
        await send(state="recording")
        stop = asyncio.create_task(reader.readline())
        await asyncio.wait((job, stop), return_when=asyncio.FIRST_COMPLETED)
        if stop.done():
            # EOF or a malformed message also ends capture. Never redirect tail words.
            connected = stop.result() == b"stop\n"
            if not job.done():
                session.command("stop")
        error = await asyncio.shield(job)
        if connected:
            if error:
                await send(error=error)
            else:
                await send(state="idle")
    except RuntimeError as exc:
        with suppress(ConnectionError, TimeoutError):
            await send(error=str(exc))
    except (ConnectionError, TimeoutError, ValueError):
        pass
    finally:
        connected = False
        if job is not None and not job.done() and session.job is job:
            session.command("stop")
        if stop is not None:
            stop.cancel()
            await asyncio.gather(stop, return_exceptions=True)
        writer.close()


async def serve(session: Session, installation: Installation) -> None:
    loop = asyncio.get_running_loop()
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
        gpu_probe = None
        gpu_info = None
        next_gpu_check = 0.0

        async def detect_gpu() -> None:
            nonlocal gpu_info, next_gpu_check
            gpu_info = await probe_gpu()
            next_gpu_check = loop.time() + 30

        def public_state() -> str:
            if session.state == "idle" and not installation.ready:
                return "checking-model" if installation.snapshot()["state"] == "checking" else "setup"
            if session.state == "idle" and gpu_info and gpu_info["error"]:
                return "setup"
            return session.state

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal drain_dictation, gpu_probe
            try:
                line = await asyncio.wait_for(reader.readline(), timeout=3)
                command = line.decode("utf-8").strip()
                installation.inspect()
                if command == "quit":
                    session.command("stop")
                    drain_dictation = True
                    # A launcher activation during the final phrase must queue a fresh start.
                    notify_systemd(b"STOPPING=1")
                    done.set()
                    response = "exiting"
                elif done.is_set():
                    response = "error: Type Assist is exiting."
                elif command == "test-dictation":
                    await stream_test(session, public_state(), reader, writer)
                    return
                elif command == "stats":
                    if gpu_probe is None or (gpu_probe.done() and gpu_info and gpu_info["error"]
                                             and loop.time() >= next_gpu_check):
                        gpu_probe = asyncio.create_task(detect_gpu())
                    devices = await sources()
                    stats = await session.stats()
                    response = json.dumps({
                        **stats, "state": public_state(), "installation": installation.snapshot(),
                        "settings": session.settings_snapshot(), "sources": devices,
                        "gpu_device": gpu_info,
                    })
                elif command == "install-model":
                    if session.state != "idle":
                        raise RuntimeError("Stop dictation before installing or verifying the model.")
                    installation.start()
                    response = "ok"
                elif command.startswith("settings "):
                    session.configure(json.loads(command.partition(" ")[2]))
                    response = "ok"
                elif command in ("start", "toggle", "status") and (state := public_state()) in ("setup", "checking-model"):
                    response = state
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

        server = await asyncio.start_unix_server(handle, path, limit=16 * 1024)
        os.chmod(path, 0o600)
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, done.set)
        try:
            async with server:
                installation.inspect()
                notify_systemd(b"READY=1")
                await done.wait()
        finally:
            path.unlink(missing_ok=True)
            if drain_dictation and session.job is not None:
                # Allow pending words to reach the editor, including a mid-phrase stop.
                await asyncio.wait({session.job}, timeout=15)
            await session.close()
            await installation.close()
            if gpu_probe is not None:
                gpu_probe.cancel()
                await asyncio.gather(gpu_probe, return_exceptions=True)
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
        writer.write((command + "\n").encode("utf-8"))
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=5)
        if not line:
            raise RuntimeError("Dictation service disconnected.")
        return line.decode().strip()
    finally:
        writer.close()
        await writer.wait_closed()
