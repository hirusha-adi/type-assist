import asyncio
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from type_assist.installation import Installation
from type_assist.service import request, serve, socket_path
from type_assist.session import Session
from type_assist.worker import Worker


class ServiceLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_setup_blocks_recording_and_settings_work_before_download(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, XDG_RUNTIME_DIR=root, XDG_CONFIG_HOME=root, NOTIFY_SOCKET=""
        ):
            directory = Path(root) / "models"
            session = Session(Worker(directory, 1), None)
            installation = Installation(directory)
            with (
                patch("type_assist.service.sources", new=AsyncMock(return_value=[])),
                patch("type_assist.service.probe_gpu", new=AsyncMock(return_value={"name": "Test GPU", "error": ""})),
                patch.object(installation, "start") as download,
            ):
                daemon = asyncio.create_task(serve(session, installation))
                try:
                    async with asyncio.timeout(2):
                        while not socket_path().is_socket():
                            await asyncio.sleep(0.01)
                    for command in ("status", "start", "toggle"):
                        self.assertEqual(await request(command), "setup")
                    self.assertEqual(session.sessions_started, 0)
                    stats = json.loads(await request("stats"))
                    self.assertEqual(stats["installation"]["state"], "missing")
                    download.assert_not_called()
                    self.assertTrue((await request("settings []")).startswith("error:"))
                    updated = {"source": "USB entrée", "pause_ms": 800, "idle_seconds": 0}
                    self.assertEqual(await request("settings " + json.dumps(updated, ensure_ascii=False)), "ok")
                    self.assertEqual(json.loads(await request("stats"))["settings"], updated)
                    self.assertEqual(await request("install-model"), "ok")
                    download.assert_called_once_with()
                    self.assertEqual(await request("quit"), "exiting")
                    await asyncio.wait_for(daemon, 2)
                finally:
                    daemon.cancel()
                    await asyncio.gather(daemon, return_exceptions=True)

    async def test_exit_releases_microphone_and_drains_before_shutdown(self):
        session = Session(Mock(), None)
        finish_phrase = asyncio.Event()

        async def record():
            await session.stop_requested.wait()
            await finish_phrase.wait()

        with tempfile.TemporaryDirectory() as runtime, socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
            address = str(Path(runtime) / "notify")
            notify.bind(address)
            notify.setblocking(False)
            loop = asyncio.get_running_loop()
            with patch.dict(os.environ, XDG_RUNTIME_DIR=runtime, NOTIFY_SOCKET=address), patch.object(session, "_run", record):
                installed = Mock(ready=True, close=AsyncMock())
                service = asyncio.create_task(serve(session, installed))
                try:
                    self.assertEqual(await asyncio.wait_for(loop.sock_recv(notify, 64), 2), b"READY=1")
                    self.assertEqual(await request("start"), "recording")
                    self.assertEqual(await request("quit"), "exiting")
                    self.assertEqual(await asyncio.wait_for(loop.sock_recv(notify, 64), 2), b"STOPPING=1")
                    self.assertTrue(session.stop_requested.is_set())
                    self.assertFalse(service.done())
                finally:
                    finish_phrase.set()
                    await asyncio.wait_for(service, 2)
                self.assertFalse(socket_path().exists())
                session.worker.release.assert_called_once()
