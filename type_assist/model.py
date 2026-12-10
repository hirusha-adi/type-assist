"""Install the pinned Q8 GGUF conversion of NVIDIA's English Parakeet."""

import fcntl
import hashlib
import os
import sys
from pathlib import Path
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


def fetch_model(directory: Path) -> None:
    """Download missing or damaged files, publishing only verified contents."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = directory / MODEL_FILE
        if path.is_file() and path.stat().st_size == MODEL_SIZE:
            with path.open("rb") as existing:
                if hashlib.file_digest(existing, "sha256").hexdigest() == MODEL_SHA256:
                    return
        _download(path, MODEL_SIZE, MODEL_SHA256)


def _download(path: Path, length: int, digest: str) -> None:
    # The lock serializes writers. A crash may leave a partial file, but the
    # recognizer sees only the final path after the integrity check succeeds.
    partial = path.with_suffix(path.suffix + ".part")
    checksum = hashlib.sha256()
    print(f"Downloading {path.name} ({length / 1024**2:.1f} MiB)", file=sys.stderr, flush=True)
    try:
        with urlopen(f"{_BASE_URL}/{path.name}", timeout=60) as response, partial.open("wb") as out:
            while data := response.read(1024 * 1024):
                out.write(data)
                if out.tell() > length:
                    raise RuntimeError(f"Model download exceeded the expected size for {path.name}")
                checksum.update(data)
            if out.tell() != length or checksum.hexdigest() != digest:
                raise RuntimeError(f"Model download failed the integrity check for {path.name}")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
