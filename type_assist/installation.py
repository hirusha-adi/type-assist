"""Track the local model and run checksum checks and transfers off the service loop."""

import asyncio
from contextlib import suppress
import json
from pathlib import Path
import sys

from . import model


class Installation:
    def __init__(self, directory: Path):
        self._directory = Path(directory).absolute()
        self._path = self._directory / model.MODEL_FILE
        self._state = "missing"
        self._stamp: model.FileStamp | None = None
        self._completed = 0
        self._error = ""
        self._stat_failed = False
        self._task: asyncio.Task | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._repair_requested = False
        self._closed = False
        self._refresh_file()

    @property
    def ready(self) -> bool:
        return self._state == "ready"

    def snapshot(self) -> dict:
        return {
            "name": "NVIDIA Parakeet Unified 0.6B",
            "language": "English",
            "format": "GGUF Q8_0",
            "size_bytes": model.MODEL_SIZE,
            "path": str(self._path),
            "state": self._state,
            "completed_bytes": self._completed,
            "error": self._error,
        }

    def _refresh_file(self) -> None:
        try:
            stamp = model.file_stamp(self._path)
        except OSError as exc:
            self._stat_failed = True
            self._completed = 0
            self._state, self._error = "error", str(exc)
            return
        if self._stat_failed or stamp != self._stamp:
            self._stat_failed = False
            self._stamp = stamp
            self._state = model.initial_state(stamp)
            self._completed = 0
            self._error = ""

    def inspect(self) -> None:
        """Verify an existing file offline once per file identity."""
        if self._task or self._closed:
            return
        self._refresh_file()
        if self._state == "checking":
            self._task = asyncio.create_task(self._run("inspect"))

    def start(self) -> None:
        """Verify the model and repair it if necessary."""
        if self._closed:
            return
        if self._task:
            self._repair_requested = True
            return
        self._refresh_file()
        self._state = "checking" if model.initial_state(self._stamp) == "checking" else "downloading"
        self._error = ""
        self._completed = 0
        self._task = asyncio.create_task(self._run("install"))

    def _stop_process(self) -> None:
        if self._process is not None and self._process.returncode is None:
            with suppress(ProcessLookupError):
                self._process.terminate()

    async def _run(self, operation: str) -> None:
        try:
            if self._closed:
                return
            self._process = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "type_assist.model", operation, str(self._directory),
                stdout=asyncio.subprocess.PIPE,
            )
            if self._closed:
                self._stop_process()
            assert self._process.stdout is not None
            # A third field marks the terminal result (file identity or error).
            # Publish it after exit so Retry can immediately launch a new operation.
            final = None
            async for line in self._process.stdout:
                message = json.loads(line)
                if len(message) == 2:
                    self._state, self._completed = message
                else:
                    final = message
            code = await self._process.wait()
            if self._closed:
                return
            if code or final is None:
                raise RuntimeError(f"Model operation ended unexpectedly (exit {code}).")
            self._state, self._completed, detail = final
            if self._state == "error":
                self._error = detail
            else:
                self._stamp = tuple(detail) if detail is not None else None
        except (OSError, RuntimeError, ValueError) as exc:
            self._state, self._error = "error", str(exc)
        finally:
            self._stop_process()
            if self._process is not None:
                await self._process.wait()
            self._process = None
            self._task = None
            repair_after_inspection = self._repair_requested and operation == "inspect" and not self.ready
            self._repair_requested = False
            if repair_after_inspection:
                self.start()
            else:
                self.inspect()

    async def close(self) -> None:
        self._closed = True
        self._stop_process()
        if self._task:
            await self._task
