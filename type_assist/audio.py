"""PipeWire/PulseAudio microphone capture and speech endpoint detection."""

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass
import json
import subprocess
import time


SAMPLE_RATE = 16_000
FRAME_MS = 20
FRAME_BYTES = SAMPLE_RATE * FRAME_MS // 1000 * 2  # mono signed 16-bit little-endian
CHUNK_MS = 160  # one Parakeet streaming encoder step
CHUNK_FRAMES = CHUNK_MS // FRAME_MS
TAIL_FRAMES = 100 // FRAME_MS
DEFAULT_PAUSE_MS = 700

_source_lock = asyncio.Lock()
_source_cache: list[dict[str, str]] = []
_source_expiry = 0.0


def _list_sources() -> list[dict[str, str]]:
    try:
        reply = subprocess.run(
            ["pactl", "--format=json", "list", "sources"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=1.0, check=True,
        )
        rows = json.loads(reply.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    if not isinstance(rows, list):
        return []

    devices = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get("name")
        if isinstance(name, str) and name:
            description = row.get("description")
            if not isinstance(description, str) or not description:
                description = name
            devices.append({"name": name, "description": description})
    return devices


async def sources() -> list[dict[str, str]]:
    """List Pulse capture devices without waking the audio server on every UI poll."""
    global _source_cache, _source_expiry
    async with _source_lock:
        if time.monotonic() >= _source_expiry:
            _source_cache = await asyncio.to_thread(_list_sources)
            _source_expiry = time.monotonic() + 10.0
        return _source_cache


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


@dataclass(frozen=True, slots=True)
class AudioChunk:
    """New PCM from one phrase. A final marker may have an empty payload."""

    pcm: bytes
    final: bool = False


class Segmenter:
    """Send new speech in small chunks and mark pauses and phrase boundaries."""

    def __init__(self, pause_ms: int = DEFAULT_PAUSE_MS) -> None:
        import webrtcvad

        self._pause_ms = pause_ms
        self._vad = webrtcvad.Vad(1)
        self._leading: deque[bytes] = deque(maxlen=200 // FRAME_MS)
        self._pending: list[bytes] = []
        self._phrase_frames = 0
        self._quiet = 0

    def feed(self, frame: bytes) -> list[AudioChunk]:
        if len(frame) != FRAME_BYTES:
            raise ValueError(f"Expected a {FRAME_BYTES}-byte microphone frame.")

        speech = self._vad.is_speech(frame, SAMPLE_RATE)
        if self._phrase_frames == 0:
            if not speech:
                self._leading.append(frame)
                return []
            self._pending.extend(self._leading)
            self._phrase_frames = len(self._leading)
            self._leading.clear()
        self._pending.append(frame)
        self._phrase_frames += 1
        self._quiet = 0 if speech else self._quiet + 1

        # Prefer a shorter pause after 15 seconds, then enforce a hard limit.
        length_ms = self._phrase_frames * FRAME_MS
        pause_ms = 120 if length_ms >= 15_000 else self._pause_ms
        if self._quiet * FRAME_MS >= pause_ms or length_ms >= 20_000:
            return self.finish()

        # Send the first 100 ms of quiet to preserve word-final consonants.
        # Hold further quiet until speech resumes or an endpoint confirms a pause.
        available = len(self._pending) - max(0, self._quiet - TAIL_FRAMES)
        chunks = []
        while available >= CHUNK_FRAMES:
            chunks.append(AudioChunk(b"".join(self._pending[:CHUNK_FRAMES])))
            del self._pending[:CHUNK_FRAMES]
            available -= CHUNK_FRAMES
        return chunks

    def finish(self) -> list[AudioChunk]:
        """Close an active phrase exactly once, including when stopped mid-word."""
        self._leading.clear()
        if self._phrase_frames == 0:
            return []
        end = len(self._pending) - max(0, self._quiet - TAIL_FRAMES)
        final = AudioChunk(b"".join(self._pending[:end]), final=True)
        self._pending.clear()
        self._phrase_frames = 0
        self._quiet = 0
        return [final]
