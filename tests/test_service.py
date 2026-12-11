import asyncio
import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from type_assist.audio import AudioChunk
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
                    self.assertIn("Installation", json.loads(await request("test-dictation"))["error"])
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

    async def test_private_preview_stream_stops_on_request_shortcut_or_disconnect(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(
            os.environ, XDG_RUNTIME_DIR=root, XDG_CONFIG_HOME=root, NOTIFY_SOCKET=""
        ):
            async def microphone(source):
                yield b"speech"
                await asyncio.Event().wait()

            worker = Mock()
            async def decode(chunk):
                if chunk is None:
                    return ""
                return "Hello there!" if chunk.final else "Hello the"
            worker.submit = decode
            session = Session(worker, None)
            segments = Mock()
            segments.feed.return_value = [AudioChunk(b"speech")]
            segments.finish.return_value = [AudioChunk(b"end", final=True)]
            with (
                patch("type_assist.session.capture", microphone),
                patch("type_assist.session.Segmenter", return_value=segments),
                patch("type_assist.session.type_text", new_callable=AsyncMock) as output,
            ):
                daemon = asyncio.create_task(serve(session, Mock(ready=True, close=AsyncMock())))
                try:
                    async with asyncio.timeout(4):
                        while not socket_path().is_socket():
                            await asyncio.sleep(0.01)
                        for end in ("dialog", "shortcut", "disconnect"):
                            reader, writer = await asyncio.open_unix_connection(socket_path())
                            writer.write(b"test-dictation\n")
                            self.assertEqual(json.loads(await reader.readline()), {"state": "recording"})
                            self.assertEqual(json.loads(await reader.readline()), {"text": "Hello"})
                            self.assertEqual(await request("status"), "recording")
                            self.assertIn("Finish", json.loads(await request("test-dictation"))["error"])
                            self.assertTrue((await request("start")).startswith("error:"))
                            if end == "disconnect":
                                writer.close()
                                await writer.wait_closed()
                                await session.job
                            else:
                                if end == "dialog":
                                    writer.write(b"stop\n")
                                else:
                                    self.assertEqual(await request("toggle"), "finishing")
                                self.assertEqual(json.loads(await reader.readline()), {"text": " there! "})
                                self.assertEqual(json.loads(await reader.readline()), {"state": "idle"})
                                self.assertEqual(await reader.read(), b"")
                                writer.close()
                                await writer.wait_closed()
                            self.assertEqual(session.state, "idle")
                            self.assertEqual(session.sessions_started, 0)
                            self.assertEqual(session.words_typed, 0)
                            output.assert_not_awaited()
                        # A regular session started after the dialog closes gets its own output destination.
                        self.assertEqual(await request("start"), "recording")
                        while not output.await_count:
                            await asyncio.sleep(0.01)
                        self.assertEqual(await request("stop"), "finishing")
                        await session.job
                        self.assertEqual([c.args[0] for c in output.await_args_list], ["Hello", " there! "])
                        self.assertEqual(session.words_typed, 2)
                        self.assertEqual(session.sessions_started, 1)
                finally:
                    await request("quit")
                    await asyncio.wait_for(daemon, 2)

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
