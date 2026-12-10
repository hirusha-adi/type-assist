import asyncio
import logging
from contextlib import aclosing

from .audio import Segmenter, capture
from .output import type_text
from .worker import Worker


class Session:
    def __init__(self, worker: Worker, source: str | None):
        self.worker = worker
        self.source = source
        self.state = "idle"
        self.error = ""
        self.job: asyncio.Task | None = None
        self.stop_requested = asyncio.Event()
        self.release_timer: asyncio.TimerHandle | None = None

    def command(self, command: str) -> str:
        if command == "status":
            return self.state if not self.error else f"error: {self.error}"
        if command == "toggle":
            command = "stop" if self.state == "recording" else "start"
        if command == "start":
            if self.state == "finishing":
                raise RuntimeError("Finishing the previous phrase. Try again in a moment.")
            if self.state == "idle":
                if self.release_timer:
                    self.release_timer.cancel()
                self.stop_requested.clear()
                self.error = ""
                self.state = "recording"
                self.job = asyncio.create_task(self._run())
        elif command == "stop":
            if self.state == "recording":
                self.state = "finishing"
                self.stop_requested.set()
        else:
            raise ValueError("Unknown command")
        return self.state

    async def _produce(self, queue: asyncio.Queue) -> None:
        segmenter = Segmenter()

        async def record() -> None:
            async with aclosing(capture(self.source)) as microphone:
                async for frame in microphone:
                    for phrase in segmenter.feed(frame):
                        try:
                            queue.put_nowait(phrase)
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
        for phrase in segmenter.finish():
            await queue.put(phrase)
        await queue.put(None)

    async def _consume(self, queue: asyncio.Queue) -> None:
        await self.worker.submit(None)
        while (phrase := await queue.get()) is not None:
            text = (await self.worker.submit(phrase)).strip()
            if text:
                await type_text(text + " ")

    async def _run(self) -> None:
        # One producer records continuously while one consumer inserts results in order.
        queue: asyncio.Queue = asyncio.Queue(maxsize=6)
        try:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(self._produce(queue))
                tasks.create_task(self._consume(queue))
        except ExceptionGroup as errors:
            self.error = str(errors.exceptions[0]) or type(errors.exceptions[0]).__name__
            logging.error("Dictation stopped: %s", self.error)
        finally:
            self.state = "idle"
            if self.error:
                self.worker.release()
            else:
                self.release_timer = asyncio.get_running_loop().call_later(90, self.worker.release)

    async def close(self) -> None:
        if self.job and not self.job.done():
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
        if self.release_timer:
            self.release_timer.cancel()
        self.worker.release()
