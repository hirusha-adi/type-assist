import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from type_assist.session import Session


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_closes_mic_and_drains_phrases_in_order(self):
        heard = asyncio.Event()
        closed = asyncio.Event()

        async def microphone(source):
            try:
                yield b"first"
                heard.set()
                await asyncio.Event().wait()
            finally:
                closed.set()

        segments = Mock()
        segments.feed.side_effect = lambda frame: [frame]
        segments.finish.return_value = [b"last"]
        worker = Mock()
        worker.submit = AsyncMock(side_effect=lambda pcm: pcm.decode() if pcm else "")
        session = Session(worker, None)
        writer = AsyncMock()
        with (
            patch("type_assist.session.capture", microphone),
            patch("type_assist.session.Segmenter", return_value=segments),
            patch("type_assist.session.type_text", writer),
        ):
            self.assertEqual(session.command("toggle"), "recording")
            await asyncio.wait_for(heard.wait(), 1)
            self.assertEqual(session.command("toggle"), "finishing")
            with self.assertRaisesRegex(RuntimeError, "Finishing"):
                session.command("start")
            await asyncio.wait_for(session.job, 1)
            self.assertEqual(session.command("status"), "idle")
            self.assertTrue(closed.is_set())
            self.assertEqual([call.args for call in writer.await_args_list], [("first ",), ("last ",)])
            self.assertIsNotNone(session.release_timer)
        await session.close()
        worker.release.assert_called_once()

    async def test_model_failure_closes_capture_and_allows_retry(self):
        closed = asyncio.Event()

        async def microphone(source):
            try:
                yield bytes(640)
                await asyncio.Event().wait()
            finally:
                closed.set()

        async def fail_load(pcm):
            await asyncio.sleep(0.01)
            raise RuntimeError("No GPU available.")

        worker = Mock()
        worker.submit = fail_load
        session = Session(worker, None)
        with patch("type_assist.session.capture", microphone):
            session.command("start")
            with self.assertLogs(level="ERROR"):
                await asyncio.wait_for(session.job, 1)
            self.assertTrue(closed.is_set())
            self.assertEqual(session.command("status"), "error: No GPU available.")
            self.assertEqual(session.command("start"), "recording")
            self.assertEqual(session.command("status"), "recording")
        await session.close()
