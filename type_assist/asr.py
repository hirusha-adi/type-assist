"""English speech recognition on a hardware Vulkan device."""

from pathlib import Path

from .model import MODEL_FILE, MODEL_SIZE


def gpu_device():
    import transcribe_cpp

    transcribe_cpp.set_log_callback(None)
    devices = transcribe_cpp.backends()
    # Prefer a discrete GPU on hybrid laptops. Passing an exact device to
    # Model makes a driver or allocation failure visible to the caller.
    for device_type in ("gpu", "igpu"):
        for device in devices:
            if device.kind == "vulkan" and device.device_type == device_type:
                return device
    raise RuntimeError("No hardware Vulkan GPU is available. Check the GPU driver with vulkaninfo --summary.")


class Recognizer:
    def __init__(self, directory: Path, threads: int = 1):
        path = directory / MODEL_FILE
        if not path.is_file() or path.stat().st_size != MODEL_SIZE:
            raise FileNotFoundError(f"Missing or incomplete model file {path}. Run 'type-assist download'.")

        import transcribe_cpp

        self.model = transcribe_cpp.Model(path, device=gpu_device())
        self.session = self.model.session(n_threads=threads)

    def transcribe(self, pcm: bytes) -> str:
        import numpy as np

        samples = np.frombuffer(pcm, dtype="<i2")
        if samples.size == 0 or samples.min() == samples.max():
            return ""
        waveform = samples.astype(np.float32)
        waveform *= 1.0 / 32768.0
        result = self.session.run(waveform, language="en", timestamps="none")
        return result.text.strip()
