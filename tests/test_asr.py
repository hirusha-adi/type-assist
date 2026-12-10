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
