import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from type_assist.metrics import gpu_memory_bytes


class GpuMemoryTests(unittest.TestCase):
    def setUp(self):
        self.nvml = Mock(NVMLError=RuntimeError)
        self.nvml.nvmlDeviceGetGraphicsRunningProcesses.return_value = []
        self.nvml.nvmlDeviceGetComputeRunningProcesses.return_value = []
        self.enterContext(patch.dict(sys.modules, pynvml=self.nvml))

    def test_reads_only_selected_process_and_device_without_double_counting(self):
        worker = SimpleNamespace(pid=42, usedGpuMemory=700_000_000)
        desktop = SimpleNamespace(pid=157, usedGpuMemory=2_800_000_000)
        self.nvml.nvmlDeviceGetGraphicsRunningProcesses.return_value = [desktop, worker]
        self.nvml.nvmlDeviceGetComputeRunningProcesses.return_value = [worker]
        self.assertEqual(gpu_memory_bytes(42, "1234"), worker.usedGpuMemory)
        self.nvml.nvmlDeviceGetHandleByUUID.assert_called_once_with("GPU-1234")
        self.nvml.nvmlShutdown.assert_called_once_with()

    def test_absent_process_is_zero_unavailable_counter_is_unknown(self):
        self.assertEqual(gpu_memory_bytes(42, "1234"), 0)
        self.nvml.nvmlDeviceGetGraphicsRunningProcesses.side_effect = RuntimeError("not supported")
        self.assertIsNone(gpu_memory_bytes(42, "1234"))
        self.nvml.nvmlDeviceGetComputeRunningProcesses.return_value = [
            SimpleNamespace(pid=42, usedGpuMemory=123)
        ]
        self.assertEqual(gpu_memory_bytes(42, "1234"), 123)

    def test_unknown_device_and_driver_failure(self):
        self.assertIsNone(gpu_memory_bytes(42, None))
        self.nvml.nvmlInit.assert_not_called()
        self.nvml.nvmlDeviceGetHandleByUUID.side_effect = RuntimeError("device lost")
        self.assertIsNone(gpu_memory_bytes(42, "1234"))
        self.nvml.nvmlShutdown.assert_called_once_with()
