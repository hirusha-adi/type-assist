import asyncio
import sys
import unittest
from unittest.mock import Mock, patch

from type_assist.audio import FRAME_BYTES, FRAME_MS, Segmenter, capture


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

    def test_pause_preserves_onset_and_short_gaps(self):
        self.use_known_speech()
        quiet_onset = b"\x03\x00" * (FRAME_BYTES // 2)
        frames = [SILENCE] * 100 + [quiet_onset, SPEECH] + [SILENCE] * 6 + [SPEECH]
        for frame in frames:
            self.assertEqual(self.segmenter.feed(frame), [])
        results = []
        for _ in range(30):
            results.extend(self.segmenter.feed(SILENCE))
        self.assertEqual(len(results), 1)
        self.assertIn(quiet_onset + SPEECH + SILENCE * 6 + SPEECH, results[0])
        self.assertLess(len(results[0]), FRAME_BYTES * 30)
        self.assertEqual(self.segmenter.finish(), [])

    def test_continuous_speech_is_bounded_and_flushes_exactly_once(self):
        self.use_known_speech()
        results = []
        for _ in range(1_111):
            results.extend(self.segmenter.feed(SPEECH))
        results.extend(self.segmenter.finish())
        self.assertEqual(len(results), 2)
        self.assertLessEqual(len(results[0]), 20_000 // FRAME_MS * FRAME_BYTES)
        self.assertEqual(b"".join(results), SPEECH * 1_111)
        self.assertEqual(self.segmenter.finish(), [])

    def test_long_phrase_takes_a_shorter_pause(self):
        self.use_known_speech()
        results = []
        for frame in [SPEECH] * 800 + [SILENCE] * 10:
            results.extend(self.segmenter.feed(frame))
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].startswith(SPEECH * 800))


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
