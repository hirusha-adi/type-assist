import asyncio
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from type_assist.service import request, serve, socket_path
from type_assist.session import Session


class ServiceLifecycleTests(unittest.IsolatedAsyncioTestCase):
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
                service = asyncio.create_task(serve(session))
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
