import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from type_assist.audio import AudioChunk
from type_assist.session import Session
from type_assist.worker import Worker


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        config_dir = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"XDG_CONFIG_HOME": config_dir}))

    async def test_saves_settings_for_the_next_recording_and_reschedules_unload(self):
        worker = Mock()
        session = Session(worker, "old-mic")
        opened = asyncio.Event()
        sources = []

        async def capture(source):
            sources.append(source)
            opened.set()
            await asyncio.Event().wait()
            yield bytes(640)

        with (
            patch("type_assist.session.capture", capture),
            patch("type_assist.session.Segmenter") as segmenter,
            patch.object(session, "_consume", new_callable=AsyncMock),
        ):
            session.command("start")
            # Updating before the recorder task starts must still preserve its original settings.
            values = {"source": "", "pause_ms": 300, "idle_seconds": 10}
            self.assertEqual(session.configure(values), values)
            await asyncio.wait_for(opened.wait(), 1)
            self.assertEqual(sources, ["old-mic"])
            segmenter.assert_called_once_with(700)
            session.command("stop")
            await asyncio.wait_for(session.job, 1)
            first_timer = session.release_timer
            session.configure({**values, "idle_seconds": 3})
            self.assertTrue(first_timer.cancelled())
            second_timer = session.release_timer
            self.assertAlmostEqual(first_timer.when() - second_timer.when(), 7)
            session.configure({**values, "idle_seconds": 0})
            self.assertTrue(second_timer.cancelled())
            self.assertIsNone(session.release_timer)
            worker.release.assert_called_once()

            opened.clear()
            session.command("start")
            await asyncio.wait_for(opened.wait(), 1)
            self.assertEqual(sources, ["old-mic", None])
            segmenter.assert_called_with(300)
            session.command("stop")
            await asyncio.wait_for(session.job, 1)
            self.assertIsNone(session.release_timer)
            self.assertEqual(worker.release.call_count, 2)
            self.assertEqual(Session(worker, "old-mic").settings_snapshot(), {**values, "idle_seconds": 0})

    async def test_stats_only_sample_a_loaded_worker(self):
        worker = Worker(Path("."), threads=1)
        session = Session(worker, None)
        with patch("type_assist.session.gpu_memory_bytes", return_value=1234) as sample:
            self.assertEqual((await session.stats())["vram_bytes"], 0)
            worker.pool = Mock()
            self.assertIsNone((await session.stats())["vram_bytes"])  # Loading
            sample.assert_not_called()
            worker.pid, worker.gpu_uuid, worker.gpu_name = 42, "gpu-id", "Test GPU"
            stats = await session.stats()
            self.assertEqual(stats["state"], "idle")
            self.assertEqual(stats["gpu_name"], "Test GPU")
            self.assertTrue(stats["model_loaded"])
            self.assertEqual(stats["vram_bytes"], 1234)
            sample.assert_called_once_with(42, "gpu-id")
            worker.release()
            self.assertFalse((await session.stats())["model_loaded"])
            self.assertEqual((await session.stats())["vram_bytes"], 0)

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
        segments.feed.return_value = [AudioChunk(b"first")]
        segments.finish.return_value = [AudioChunk(b"last", final=True)]
        worker = Mock()
        worker.submit = AsyncMock(side_effect=["", "Good mor", "Good morning!"])
        session = Session(worker, None)
        first_output = asyncio.Event()
        writer = AsyncMock(side_effect=lambda text: first_output.set())
        with (
            patch("type_assist.session.capture", microphone),
            patch("type_assist.session.Segmenter", return_value=segments),
            patch("type_assist.session.type_text", writer),
        ):
            self.assertEqual(session.command("toggle"), "recording")
            self.assertEqual(session.command("start"), "recording")
            self.assertEqual(session.sessions_started, 1)
            await asyncio.wait_for(heard.wait(), 1)
            await asyncio.wait_for(first_output.wait(), 1)
            writer.assert_awaited_once_with("Good")
            self.assertEqual(session.command("toggle"), "finishing")
            with self.assertRaisesRegex(RuntimeError, "Finishing"):
                session.command("start")
            await asyncio.wait_for(session.job, 1)
            self.assertEqual(session.command("status"), "idle")
            self.assertTrue(closed.is_set())
            self.assertEqual([call.args for call in writer.await_args_list], [("Good",), (" morning! ",)])
            self.assertEqual(session.words_typed, 2)
            self.assertIsNotNone(session.release_timer)
        await session.close()
        worker.release.assert_called_once()

    async def test_keeps_word_fragments_and_punctuation_until_stable(self):
        # The decoder can emit the same partial twice or end an update mid-word.
        snapshots = [
            ("Don", False), ("Don't go", False), ("Don't go", False),
            ("Don't go, Je", False), ("Don't go, Jen.", True),
            ("", True), ("Why", False), ("Why?", True),
        ]
        worker = Mock()
        worker.submit = AsyncMock(side_effect=["", *(text for text, _ in snapshots)])
        queue = asyncio.Queue()
        for _, final in snapshots:
            queue.put_nowait(AudioChunk(b"", final=final))
        queue.put_nowait(None)
        with patch("type_assist.session.type_text", new_callable=AsyncMock) as writer:
            await Session(worker, None)._consume(queue)
        self.assertEqual(
            [call.args[0] for call in writer.await_args_list],
            ["Don't", " go,", " Jen. ", "Why? "],
        )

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
