import asyncio
import fcntl
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from type_assist import model
from type_assist.installation import Installation


class InstallationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.directory / model.MODEL_FILE
        self.data = b"\x01\x02" * (512 * 1024 + 32)
        self.body = self.data
        self.release = asyncio.Event()
        self.release.set()
        self.requests = 0
        server = await asyncio.start_server(self.serve_file, "127.0.0.1", 0)
        self.addAsyncCleanup(server.wait_closed)
        self.addCleanup(server.close)
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        digest = hashlib.sha256(self.data).hexdigest()
        self.enterContext(patch.multiple(model, MODEL_SIZE=len(self.data), MODEL_SHA256=digest, _BASE_URL=url))

        # Use the production helper with a small pinned fixture on loopback.
        spawn = asyncio.create_subprocess_exec
        async def spawn_fixture(python, flag, module, operation, directory, **options):
            self.assertEqual((flag, module), ("-m", "type_assist.model"))
            bootstrap = (
                "import sys; from pathlib import Path; from type_assist import model;"
                f"model.MODEL_SIZE={len(self.data)}; model.MODEL_SHA256={digest!r}; model._BASE_URL={url!r};"
                "model._worker(sys.argv[1], Path(sys.argv[2]))"
            )
            return await spawn(python, "-c", bootstrap, operation, directory, **options)
        self.enterContext(patch("asyncio.create_subprocess_exec", spawn_fixture))
        self.installer = Installation(self.directory)
        self.addAsyncCleanup(self.installer.close)

    async def serve_file(self, reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        self.requests += 1
        body = self.body
        writer.write(f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode())
        writer.write(body[:1024 * 1024])
        await writer.drain()
        await self.release.wait()
        writer.write(body[1024 * 1024:])
        writer.close()
        await writer.wait_closed()

    async def until(self, predicate):
        async with asyncio.timeout(5):
            while not predicate():
                await asyncio.sleep(.01)

    async def state(self, name):
        await self.until(lambda: self.installer.snapshot()["state"] == name)

    async def test_inspection_detects_external_changes_without_downloading(self):
        self.assertEqual(self.installer.snapshot()["state"], "missing")
        self.path.write_bytes(b"short")
        self.assertEqual(Installation(self.directory).snapshot()["state"], "damaged")
        self.installer.inspect()
        self.assertEqual(self.installer.snapshot()["state"], "damaged")
        self.path.write_bytes(b"x" * len(self.data))
        self.installer.inspect()
        self.assertFalse(self.installer.ready)
        await self.state("damaged")
        self.path.write_bytes(self.data)
        self.installer.inspect()
        await self.state("ready")
        self.installer.inspect()
        self.assertEqual(self.installer.snapshot()["completed_bytes"], len(self.data))
        self.assertEqual(self.installer.snapshot()["path"], str(self.path))
        self.path.unlink()
        self.installer.inspect()
        await self.state("missing")
        self.assertEqual(self.requests, 0)

    async def test_failed_repair_preserves_file_and_can_be_retried(self):
        self.body = b"!" * len(self.data)
        self.path.write_bytes(b"old")
        self.installer.start()
        await self.state("error")
        self.assertIn("integrity", self.installer.snapshot()["error"])
        self.assertEqual(self.path.read_bytes(), b"old")
        self.assertFalse(Path(str(self.path) + ".part").exists())
        self.body = self.data
        self.installer.start()
        await self.state("ready")
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertEqual(self.requests, 2)

    async def test_concurrent_cli_and_desktop_only_download_once(self):
        self.release.clear()
        cli = asyncio.create_task(asyncio.to_thread(model.fetch_model, self.directory))
        try:
            await self.until(lambda: self.requests > 0)
            self.installer.start()
            self.installer.start()
            self.installer.inspect()
        finally:
            self.release.set()
            await cli
        await self.state("ready")
        self.assertEqual(self.requests, 1)

    async def test_quit_interrupts_stalled_transfer_and_releases_lock(self):
        self.release.clear()
        try:
            self.installer.start()
            await self.until(lambda: self.installer.snapshot()["completed_bytes"] > 0)
            await asyncio.wait_for(self.installer.close(), 2)
            self.assertFalse(self.path.exists())
            self.assertFalse(Path(str(self.path) + ".part").exists())
            with (self.directory / ".install.lock").open() as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            self.release.set()

    async def test_user_install_while_offline_check_is_in_progress(self):
        self.path.write_bytes(b"x" * len(self.data))
        self.installer.inspect()
        self.installer.start()
        await self.state("ready")
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertEqual(self.requests, 1)
