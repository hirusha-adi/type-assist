"""PipeWire/PulseAudio microphone capture and speech endpoint detection."""

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import suppress


SAMPLE_RATE = 16_000
FRAME_MS = 20
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * 2  # mono signed 16-bit little-endian


async def capture(source: str | None = None) -> AsyncIterator[bytes]:
    """Yield 20 ms PCM frames. Closing this generator releases the microphone."""
    args = [
        "parec", "--raw", "--format=s16le", f"--rate={SAMPLE_RATE}", "--channels=1",
        "--latency-msec=40", "--process-time-msec=20", "--client-name=Type Assist",
    ]
    if source:
        args.append(f"--device={source}")
    try:
        process = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Install libpulse to provide the parec microphone recorder.") from exc

    assert process.stdout is not None and process.stderr is not None
    stderr = asyncio.create_task(process.stderr.read())
    try:
        while True:
            try:
                frame = await process.stdout.readexactly(FRAME_BYTES)
            except asyncio.IncompleteReadError as exc:
                # A disappearing source can close between frame boundaries.
                samples = exc.partial[:len(exc.partial) // 2 * 2]
                if samples:
                    yield samples.ljust(FRAME_BYTES, b"\0")
                break
            yield frame
        code = await process.wait()
        detail = (await stderr).decode(errors="replace").strip()
        raise RuntimeError(
            f"Microphone capture stopped ({detail or f'parec exit {code}'}). "
            "Check the input device with 'pactl list short sources'."
        )
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.terminate()
        # Draining stdout also unblocks wait() if a slow consumer filled its pipe.
        drain = asyncio.create_task(process.stdout.read())
        try:
            await asyncio.wait_for(process.wait(), timeout=1)
        except TimeoutError:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()
        finally:
            await asyncio.gather(drain, stderr)


class Segmenter:
    """Split microphone frames at speech pauses and bound ASR input lengths."""

    def __init__(self) -> None:
        import webrtcvad

        self._vad = webrtcvad.Vad(1)
        self._leading: deque[bytes] = deque(maxlen=200 // FRAME_MS)
        self._frames: list[bytes] = []
        self._quiet = 0

    def feed(self, frame: bytes) -> list[bytes]:
        if len(frame) != FRAME_BYTES:
            raise ValueError(f"Expected a {FRAME_BYTES}-byte microphone frame.")

        speech = self._vad.is_speech(frame, SAMPLE_RATE)
        if not self._frames:
            if not speech:
                self._leading.append(frame)
                return []
            self._frames.extend(self._leading)
            self._leading.clear()
        self._frames.append(frame)
        self._quiet = 0 if speech else self._quiet + 1

        # Prefer a shorter pause after 15 seconds, then enforce a hard limit.
        # WebRTC already holds the speech decision briefly at the end of a word.
        length_ms = len(self._frames) * FRAME_MS
        pause_ms = 120 if length_ms >= 15_000 else 500
        if self._quiet * FRAME_MS >= pause_ms or length_ms >= 20_000:
            return self.finish()
        return []

    def finish(self) -> list[bytes]:
        """Flush speech immediately, including a phrase cut short by the user."""
        self._leading.clear()
        if not self._frames:
            return []
        # Retain 100 ms after the detected endpoint for word-final consonants.
        end = len(self._frames) - max(0, self._quiet - 100 // FRAME_MS)
        utterance = b"".join(self._frames[:end])
        self._frames.clear()
        self._quiet = 0
        return [utterance]
