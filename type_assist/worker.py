"""Run native inference off the microphone and shortcut event loop."""

import asyncio
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from .asr import Recognizer
from .audio import AudioChunk


_recognizer: Recognizer | None = None


def _transcribe(chunk: AudioChunk | None, model_dir: Path, threads: int) -> str:
    global _recognizer
    if _recognizer is None:
        _recognizer = Recognizer(model_dir, threads)
    return _recognizer.feed(chunk.pcm, final=chunk.final) if chunk is not None else ""


class Worker:
    def __init__(self, model_dir: Path, threads: int):
        self.model_dir = model_dir
        self.threads = threads
        self.pool: ProcessPoolExecutor | None = None

    def submit(self, chunk: AudioChunk | None) -> asyncio.Future[str]:
        if self.pool is None:
            self.pool = ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn"))
        # Sending None warms the model while the first phrase is being recorded.
        return asyncio.get_running_loop().run_in_executor(
            self.pool, _transcribe, chunk, self.model_dir, self.threads
        )

    def release(self) -> None:
        if self.pool is not None:
            self.pool.shutdown(wait=False, cancel_futures=True)
            self.pool = None
