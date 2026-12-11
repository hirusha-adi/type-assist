import asyncio
import json
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from type_assist.audio import AudioChunk, CHUNK_FRAMES, FRAME_BYTES, FRAME_MS, Segmenter, capture, sources


SILENCE = bytes(FRAME_BYTES)
SPEECH = b"\x20\x00" * (FRAME_BYTES // 2)


class SegmenterTests(unittest.TestCase):
    def setUp(self):
        self.segmenter = Segmenter()

    def use_known_speech(self):
        # Isolate the endpoint timing from the classifier's internal hangover.
        self.segmenter._vad = Mock()
        self.segmenter._vad.is_speech.side_effect = lambda data, rate: data == SPEECH

    def test_real_vad_discards_silence(self):
        for _ in range(200):
            self.assertEqual(self.segmenter.feed(SILENCE), [])
        self.assertEqual(self.segmenter.finish(), [])

    def feed_frames(self, frames):
        return [chunk for frame in frames for chunk in self.segmenter.feed(frame)]

    def test_pause_preserves_onset_and_short_gaps(self):
        self.use_known_speech()
        quiet_onset = b"\x03\x00" * (FRAME_BYTES // 2)
        frames = [SILENCE] * 100 + [quiet_onset, SPEECH] + [SILENCE] * 14 + [SPEECH]
        results = self.feed_frames(frames)
        self.assertFalse(any(chunk.final for chunk in results))
        results.extend(self.feed_frames([SILENCE] * 34))
        self.assertFalse(any(chunk.final for chunk in results))
        results.extend(self.feed_frames([SILENCE] * 6))
        self.assertEqual(sum(chunk.final for chunk in results), 1)
        self.assertTrue(results[-1].final)
        self.assertEqual(b"".join(chunk.pcm for chunk in results),
                         SILENCE * 9 + quiet_onset + SPEECH + SILENCE * 14 + SPEECH + SILENCE * 5)
        self.assertEqual(self.segmenter.finish(), [])

    def test_configured_pause_marks_the_boundary_after_the_requested_frames(self):
        for pause in (300, 2000):
            with self.subTest(pause=pause):
                self.segmenter = Segmenter(pause)
                self.use_known_speech()
                result = self.feed_frames([SPEECH] + [SILENCE] * (pause // FRAME_MS - 1))
                self.assertFalse(any(chunk.final for chunk in result))
                self.assertTrue(self.segmenter.feed(SILENCE)[-1].final)

    def test_sends_only_new_frames_during_speech_and_flushes_an_empty_boundary(self):
        self.segmenter._vad = Mock()
        self.segmenter._vad.is_speech.return_value = True
        frames = [i.to_bytes(2, "little") * (FRAME_BYTES // 2) for i in range(3 * CHUNK_FRAMES)]
        for offset in range(0, len(frames), CHUNK_FRAMES):
            batch = frames[offset:offset + CHUNK_FRAMES]
            self.assertEqual(self.feed_frames(batch), [AudioChunk(b"".join(batch))])
        self.assertEqual(self.segmenter.finish(), [AudioChunk(b"", final=True)])
        self.assertEqual(self.segmenter.finish(), [])

    def test_continuous_speech_is_bounded_and_flushes_exactly_once(self):
        self.use_known_speech()
        results = self.feed_frames([SPEECH] * 1_111)
        self.assertTrue(any(chunk.final for chunk in results))
        results.extend(self.segmenter.finish())
        phrases = []
        buffered = bytearray()
        for chunk in results:
            buffered.extend(chunk.pcm)
            if chunk.final:
                phrases.append(bytes(buffered))
                buffered.clear()
        self.assertFalse(buffered)
        self.assertEqual(len(phrases), 2)
        self.assertEqual(len(phrases[0]), 20_000 // FRAME_MS * FRAME_BYTES)
        self.assertEqual(b"".join(phrases), SPEECH * 1_111)
        self.assertEqual(self.segmenter.finish(), [])

    def test_long_phrase_takes_a_shorter_pause(self):
        self.use_known_speech()
        results = self.feed_frames([SPEECH] * 800 + [SILENCE] * 10)
        self.assertEqual(sum(chunk.final for chunk in results), 1)
        self.assertTrue(results[-1].final)
        self.assertTrue(b"".join(chunk.pcm for chunk in results).startswith(SPEECH * 800))


class SourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_visible_polls_share_a_bounded_device_query(self):
        rows = [{"name": "mic", "description": "USB microphone"}, {"name": "monitor"}, {}]
        with (
            patch("type_assist.audio._source_expiry", 0.0),
            patch("type_assist.audio.subprocess.run", return_value=Mock(stdout=json.dumps(rows))) as run,
        ):
            expected = [{"name": "mic", "description": "USB microphone"},
                        {"name": "monitor", "description": "monitor"}]
            self.assertEqual(await asyncio.gather(sources(), sources()), [expected, expected])
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["pactl", "--format=json", "list", "sources"])
            self.assertLessEqual(run.call_args.kwargs["timeout"], 2.0)

    async def test_missing_or_timed_out_pulse_server_still_allows_default_source(self):
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("pactl", 1)):
            with (
                self.subTest(error=type(error)),
                patch("type_assist.audio._source_expiry", 0.0),
                patch("type_assist.audio.subprocess.run", side_effect=error),
            ):
                self.assertEqual(await sources(), [])


class CaptureTests(unittest.IsolatedAsyncioTestCase):
    async def start_fake_recorder(self, script):
        return await asyncio.create_subprocess_exec(
            sys.executable, "-c", script,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )

    async def test_cancelled_capture_reaps_the_recorder(self):
        process = await self.start_fake_recorder(
            f"import os, time; os.write(1, bytes({FRAME_BYTES})); time.sleep(30)"
        )
        with patch("type_assist.audio.asyncio.create_subprocess_exec", return_value=process) as start:
            stream = capture("usb-mic")
            self.assertEqual(await anext(stream), SILENCE)
            self.assertIn("--device=usb-mic", start.call_args.args)
            waiting = asyncio.create_task(anext(stream))
            await asyncio.sleep(0)
            waiting.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(waiting, 2)
            self.assertIsNotNone(process.returncode)

    async def test_device_loss_reports_diagnostic_and_preserves_last_samples(self):
        process = await self.start_fake_recorder(
            "import os; os.write(1, b'abcde'); os.write(2, b'No such source'); raise SystemExit(1)"
        )
        with patch("type_assist.audio.asyncio.create_subprocess_exec", return_value=process):
            stream = capture()
            self.assertEqual(await anext(stream), b"abcd".ljust(FRAME_BYTES, b"\0"))
            with self.assertRaisesRegex(RuntimeError, "No such source"):
                await anext(stream)
        self.assertEqual(process.returncode, 1)
