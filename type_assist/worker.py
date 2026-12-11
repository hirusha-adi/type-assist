"""Run native inference off the microphone and shortcut event loop."""

import asyncio
import os
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from .asr import Recognizer
from .audio import AudioChunk


_recognizer: Recognizer | None = None


def _load_model(model_dir: Path, threads: int) -> tuple[int, str, str | None]:
    global _recognizer
    if _recognizer is None:
        _recognizer = Recognizer(model_dir, threads)
    device = _recognizer.model.device
    return os.getpid(), device.description, device.device_uuid


def _transcribe(chunk: AudioChunk) -> str:
    assert _recognizer is not None
    return _recognizer.feed(chunk.pcm, final=chunk.final)


class Worker:
    def __init__(self, model_dir: Path, threads: int):
        self.model_dir = model_dir
        self.threads = threads
        self.pool: ProcessPoolExecutor | None = None
        self.pid: int | None = None
        self.gpu_name: str | None = None
        self.gpu_uuid: str | None = None

    async def submit(self, chunk: AudioChunk | None) -> str:
        if self.pool is None:
            self.pool = ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn"))
        loop = asyncio.get_running_loop()
        if self.pid is None:
            self.pid, self.gpu_name, self.gpu_uuid = await loop.run_in_executor(
                self.pool, _load_model, self.model_dir, self.threads
            )
        # Sending None warms the model while the first phrase is being recorded.
        if chunk is None:
            return ""
        return await loop.run_in_executor(self.pool, _transcribe, chunk)

    def release(self) -> None:
        if self.pool is not None:
            self.pool.shutdown(wait=False, cancel_futures=True)
            self.pool = None
            self.pid = None
