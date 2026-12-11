import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from dataclasses import asdict

from .audio import AudioChunk, CHUNK_MS, Segmenter, capture
from .metrics import gpu_memory_bytes
from .output import type_text
from .settings import Settings, settings_path
from .worker import Worker


class Session:
    def __init__(self, worker: Worker, source: str | None):
        self.worker = worker
        self.settings_path = settings_path()
        self.settings = Settings.load(self.settings_path, source)
        self._recording_settings = self.settings
        self._preview: Callable[[str], Awaitable[None]] | None = None
        self.state = "idle"
        self.error = ""
        self.job: asyncio.Task | None = None
        self.stop_requested = asyncio.Event()
        self.release_timer: asyncio.TimerHandle | None = None
        self._idle_since = 0.0
        self.started_at = time.monotonic()
        self.sessions_started = 0
        self.words_typed = 0

    def settings_snapshot(self) -> dict[str, str | int]:
        return asdict(self.settings)

    def configure(self, values: dict) -> dict[str, str | int]:
        settings = Settings.parse(values)
        settings.save(self.settings_path)
        old_delay = self.settings.idle_seconds
        self.settings = settings
        if self.state == "idle" and self.release_timer is not None and old_delay != settings.idle_seconds:
            self.release_timer.cancel()
            self._schedule_release()
        return self.settings_snapshot()

    def _release(self) -> None:
        self.release_timer = None
        self.worker.release()

    def _schedule_release(self) -> None:
        loop = asyncio.get_running_loop()
        deadline = self._idle_since + self.settings.idle_seconds
        if deadline <= loop.time():
            self._release()
        else:
            self.release_timer = loop.call_at(deadline, self._release)

    async def stats(self) -> dict[str, str | int | bool | None]:
        pid = self.worker.pid
        memory = None
        if pid is not None:
            memory = await asyncio.to_thread(gpu_memory_bytes, pid, self.worker.gpu_uuid)
        if self.worker.pool is None:
            memory = 0
        elif self.worker.pid != pid:
            memory = None  # A different worker is now using the GPU.
        return {
            "state": self.state,
            "error": self.error,
            "uptime_seconds": int(time.monotonic() - self.started_at),
            "words": self.words_typed,
            "sessions": self.sessions_started,
            "test_active": self._preview is not None,
            "model_loaded": self.worker.pid is not None,
            "gpu_name": self.worker.gpu_name,
            "vram_bytes": memory,
        }

    def _start(self, preview: Callable[[str], Awaitable[None]] | None = None) -> asyncio.Task:
        if self.release_timer:
            self.release_timer.cancel()
            self.release_timer = None
        self.stop_requested.clear()
        self.error = ""
        self.state = "recording"
        self._preview = preview
        if preview is None:
            self.sessions_started += 1
        self._recording_settings = self.settings
        self.job = asyncio.create_task(self._run())
        return self.job

    def start_preview(self, emit: Callable[[str], Awaitable[None]]) -> asyncio.Task:
        if self.state != "idle":
            raise RuntimeError("Finish the current dictation before starting a test.")
        return self._start(emit)

    def command(self, command: str) -> str:
        if command == "status":
            return self.state if not self.error else f"error: {self.error}"
        if command == "toggle":
            command = "stop" if self.state == "recording" else "start"
        if command == "start":
            if self.state == "finishing":
                raise RuntimeError("Finishing the previous phrase. Try again in a moment.")
            if self._preview is not None:
                raise RuntimeError("Stop the dictation test before starting regular dictation.")
            if self.state == "idle":
                self._start()
        elif command == "stop":
            if self.state == "recording":
                self.state = "finishing"
                self.stop_requested.set()
        else:
            raise ValueError("Unknown command")
        return self.state

    async def _produce(self, queue: asyncio.Queue[AudioChunk | None]) -> None:
        settings = self._recording_settings
        segmenter = Segmenter(settings.pause_ms)

        async def record() -> None:
            async with aclosing(capture(settings.source or None)) as microphone:
                async for frame in microphone:
                    for chunk in segmenter.feed(frame):
                        try:
                            queue.put_nowait(chunk)
                        except asyncio.QueueFull:
                            raise RuntimeError("Transcription fell behind the microphone.") from None

        recorder = asyncio.create_task(record())
        stop = asyncio.create_task(self.stop_requested.wait())
        try:
            await asyncio.wait((recorder, stop), return_when=asyncio.FIRST_COMPLETED)
            if recorder.done():
                await recorder  # Propagate microphone failures.
        finally:
            recorder.cancel()
            stop.cancel()
            await asyncio.gather(recorder, stop, return_exceptions=True)
        for chunk in segmenter.finish():
            await queue.put(chunk)
        await queue.put(None)

    async def _consume(self, queue: asyncio.Queue[AudioChunk | None]) -> None:
        await self.worker.submit(None)
        typed = ""
        while (chunk := await queue.get()) is not None:
            snapshot = await self.worker.submit(chunk)
            text = " ".join(snapshot.split())
            # Decoder updates can end partway through a word. Keep the last
            # word and any punctuation until another word starts or speech ends.
            if chunk.final:
                ready = text + " " if text else ""
            else:
                ready = text.rpartition(" ")[0]
            if not ready.startswith(typed):
                raise RuntimeError("The speech decoder revised words it had already committed.")
            if len(ready) > len(typed):
                addition = ready[len(typed):]
                if self._preview is not None:
                    await self._preview(addition)
                else:
                    await type_text(addition)
                    self.words_typed += len(ready.split()) - len(typed.split())
            typed = "" if chunk.final else ready

    async def _run(self) -> str:
        # One producer records continuously while one consumer inserts results in order.
        # Leave room for a cold GPU start without dropping audio; bound the
        # backlog if inference or the focused application can't keep up.
        queue: asyncio.Queue[AudioChunk | None] = asyncio.Queue(maxsize=30_000 // CHUNK_MS)
        try:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(self._produce(queue))
                tasks.create_task(self._consume(queue))
        except ExceptionGroup as errors:
            self.error = str(errors.exceptions[0]) or type(errors.exceptions[0]).__name__
            logging.error("Dictation stopped: %s", self.error)
        finally:
            self._preview = None
            self.state = "idle"
            if self.error:
                self.worker.release()
            else:
                self._idle_since = asyncio.get_running_loop().time()
                self._schedule_release()
        return self.error

    async def close(self) -> None:
        if self.job and not self.job.done():
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
        if self.release_timer:
            self.release_timer.cancel()
        self.worker.release()
