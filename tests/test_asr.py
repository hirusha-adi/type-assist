import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from type_assist.asr import Recognizer, gpu_device
from type_assist.model import MODEL_FILE


class DeviceTests(unittest.TestCase):
    def test_loads_model_on_exact_discrete_gpu_with_one_host_thread(self):
        gpu = SimpleNamespace(kind="vulkan", device_type="gpu")
        integrated = SimpleNamespace(kind="vulkan", device_type="igpu")
        runtime = Mock()
        runtime.backends.return_value = [integrated, gpu]
        with (
            patch.dict(sys.modules, transcribe_cpp=runtime),
            patch("type_assist.asr.MODEL_SIZE", 1),
            TemporaryDirectory() as directory,
        ):
            path = Path(directory) / MODEL_FILE
            path.write_bytes(b"x")
            Recognizer(path.parent)
        runtime.Model.assert_called_once_with(path, device=gpu)
        runtime.Model.return_value.session.assert_called_once_with(n_threads=1)

    def test_cpu_devices_cannot_be_selected_for_inference(self):
        runtime = Mock()
        runtime.backends.return_value = [SimpleNamespace(kind="cpu", device_type="cpu")]
        with patch.dict(sys.modules, transcribe_cpp=runtime), self.assertRaisesRegex(RuntimeError, "GPU"):
            gpu_device()


class StreamingTests(unittest.TestCase):
    def setUp(self):
        self.recognizer = Recognizer.__new__(Recognizer)
        self.recognizer.session = Mock()
        self.recognizer._stream = None
        self.recognizer._stream_options = object()
        self.stream = self.recognizer.session.stream.return_value
        self.pcm = b"\x00\x40\x00\xc0"

    def test_append_audio_once_and_finalize_without_another_feed(self):
        self.stream.text.return_value = SimpleNamespace(committed="Hel", tentative="lo?")
        self.assertEqual(self.recognizer.feed(self.pcm, final=False), "Hel")
        self.assertEqual(self.recognizer.feed(bytes(8), final=False), "Hel")
        self.stream.text.return_value = SimpleNamespace(committed="Hello!", tentative="")
        self.assertEqual(self.recognizer.feed(b"", final=True), "Hello!")
        chunks = [call.args[0].tolist() for call in self.stream.feed.call_args_list]
        self.assertEqual(chunks, [[0.5, -0.5], [0.0] * 4])
        self.stream.finalize.assert_called_once_with()
        self.stream.reset.assert_called_once_with()
        self.recognizer.session.stream.assert_called_once()
        self.assertEqual(self.recognizer.feed(b"", final=True), "")
        self.recognizer.feed(self.pcm, final=True)
        self.assertEqual(self.recognizer.session.stream.call_count, 2)

    def test_feed_failure_releases_stream_for_next_phrase(self):
        self.stream.feed.side_effect = RuntimeError("GPU failed")
        with self.assertRaisesRegex(RuntimeError, "GPU failed"):
            self.recognizer.feed(self.pcm, final=False)
        self.stream.reset.assert_called_once_with()
        self.stream.feed.side_effect = None
        self.recognizer.feed(self.pcm, final=True)
        self.assertEqual(self.recognizer.session.stream.call_count, 2)
