"""Install the pinned Q8 GGUF conversion of NVIDIA's English Parakeet."""

import fcntl
import hashlib
from http.client import HTTPException
import json
import os
import signal
import stat
import sys
from pathlib import Path
from typing import Callable
from urllib.request import urlopen


MODEL_NAME = "parakeet-unified-en-0.6b-Q8_0"
MODEL_FILE = MODEL_NAME + ".gguf"
_BASE_URL = (
    "https://huggingface.co/memoravox/parakeet-unified-en-0.6b-gguf"
    "/resolve/17cf15519695fed7891fe1e81bfc512f3a58cc7b"
)
MODEL_SIZE = 731_357_568
MODEL_SHA256 = "4b50b6dd862bf6e346929aaf4f5eaacec003bfa3f56462d6c874b41ef2f38795"


def default_model_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not base.is_absolute():
        base = Path.home() / ".local" / "share"
    return base / "type-assist" / "models" / MODEL_NAME


Progress = Callable[[str, int], None]
# Device, inode, file type, size, modification and status-change timestamps.
FileStamp = tuple[int, int, int, int, int, int]
_BLOCK_SIZE = 1024 * 1024


def _stamp(info: os.stat_result) -> FileStamp:
    return (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode), info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def file_stamp(path: Path) -> FileStamp | None:
    try:
        return _stamp(path.stat())
    except FileNotFoundError:
        return None


def initial_state(stamp: FileStamp | None) -> str:
    if stamp is None:
        return "missing"
    if stamp[2] != stat.S_IFREG or stamp[3] != MODEL_SIZE:
        return "damaged"
    return "checking"


def _verify(path: Path, progress: Progress) -> tuple[str, FileStamp | None]:
    stamp = file_stamp(path)
    state = initial_state(stamp)
    if state != "checking":
        return state, stamp
    checksum = hashlib.sha256()
    completed = 0
    progress("checking", completed)
    with path.open("rb") as existing:
        stamp = _stamp(os.fstat(existing.fileno()))
        while data := existing.read(_BLOCK_SIZE):
            checksum.update(data)
            completed += len(data)
            progress("checking", completed)
        valid = (completed == MODEL_SIZE and checksum.hexdigest() == MODEL_SHA256
                 and _stamp(os.fstat(existing.fileno())) == stamp)
    return ("ready" if valid else "damaged"), stamp


def _download(path: Path, progress: Progress) -> FileStamp:
    # Only the holder of .install.lock may create, publish or remove this partial.
    partial = path.with_suffix(path.suffix + ".part")
    checksum = hashlib.sha256()
    completed = 0
    progress("downloading", completed)
    try:
        with urlopen(f"{_BASE_URL}/{path.name}", timeout=60) as response, partial.open("wb") as out:
            while data := response.read(_BLOCK_SIZE):
                completed += len(data)
                if completed > MODEL_SIZE:
                    raise RuntimeError(f"Model download exceeded the expected size for {path.name}")
                out.write(data)
                checksum.update(data)
                progress("downloading", completed)
            if completed != MODEL_SIZE or checksum.hexdigest() != MODEL_SHA256:
                raise RuntimeError(f"Model download failed the integrity check for {path.name}")
            out.flush()
            os.fsync(out.fileno())
            partial.replace(path)
            directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
            return _stamp(os.fstat(out.fileno()))
    except HTTPException as exc:
        raise RuntimeError(f"Model download interrupted: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)


def _install(directory: Path, progress: Progress) -> FileStamp:
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = directory / MODEL_FILE
        state, stamp = _verify(path, progress)
        if state == "ready" and stamp is not None:
            return stamp
        return _download(path, progress)


def fetch_model(directory: Path) -> None:
    """Download missing or damaged files, publishing only verified contents."""
    def announce(state: str, completed: int) -> None:
        if state == "downloading" and completed == 0:
            print(f"Downloading {MODEL_FILE} ({MODEL_SIZE / 1024**2:.1f} MiB)", file=sys.stderr, flush=True)

    _install(directory, announce)


def _worker(operation: str, directory: Path) -> None:
    # The service can interrupt a blocking network read or a contended flock.
    # Unwind the download's finally block before releasing the writer lock.
    def stop(signum, frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)

    def progress(state: str, completed: int) -> None:
        print(json.dumps([state, completed]), flush=True)

    try:
        if operation == "install":
            state, stamp = "ready", _install(directory, progress)
        else:
            state, stamp = _verify(directory / MODEL_FILE, progress)
        print(json.dumps([state, MODEL_SIZE if state == "ready" else 0, stamp]), flush=True)
    except (OSError, RuntimeError) as exc:
        print(json.dumps(["error", 0, str(exc)]), flush=True)


if __name__ == "__main__":
    _worker(sys.argv[1], Path(sys.argv[2]))
