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
        # A trained Parakeet streaming configuration: 160 ms encoder steps,
        # with 320 ms of future audio to help resolve sounds and punctuation.
        self._stream_options = transcribe_cpp.ParakeetBufferedStreamOptions(
            left_ms=5600, chunk_ms=160, right_ms=320
        )
        self._stream = None

    def feed(self, pcm: bytes, *, final: bool) -> str:
        """Consume fresh 16 kHz PCM and return the committed text of this phrase."""
        import numpy as np

        if self._stream is None:
            if not pcm:
                return ""
            self._stream = self.session.stream(language="en", family=self._stream_options)
        try:
            if pcm:
                waveform = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
                waveform *= 1.0 / 32768.0
                self._stream.feed(waveform)
            if final:
                self._stream.finalize()
            text = self._stream.text().committed
        except Exception:
            self._reset_stream()
            raise
        if final:
            self._reset_stream()
        return text

    def _reset_stream(self) -> None:
        stream = self._stream
        self._stream = None
        stream.reset()
