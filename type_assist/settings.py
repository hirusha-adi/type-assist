"""Persistent dictation settings shared by the service and desktop app."""

from contextlib import suppress
from dataclasses import asdict, dataclass
import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .audio import DEFAULT_PAUSE_MS, FRAME_MS


def settings_path() -> Path:
    config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not config.is_absolute():
        config = Path.home() / ".config"
    return config / "type-assist/settings.json"


@dataclass(frozen=True)
class Settings:
    source: str = ""
    pause_ms: int = DEFAULT_PAUSE_MS
    idle_seconds: int = 90

    @classmethod
    def parse(cls, data: object) -> "Settings":
        if not isinstance(data, dict) or data.keys() != {"source", "pause_ms", "idle_seconds"}:
            raise ValueError("Settings require source, pause_ms and idle_seconds.")
        source, pause, idle = data["source"], data["pause_ms"], data["idle_seconds"]
        if not isinstance(source, str) or (source and not source.isprintable()):
            raise ValueError("Microphone source must be a printable source name or an empty string.")
        if type(pause) is not int or not 300 <= pause <= 2000 or pause % FRAME_MS:
            raise ValueError(f"Pause must be 300–2000 ms in {FRAME_MS} ms steps.")
        if type(idle) is not int or not 0 <= idle <= 600:
            raise ValueError("Idle unload delay must be 0–600 seconds.")
        return cls(source=source, pause_ms=pause, idle_seconds=idle)

    @classmethod
    def load(cls, path: Path, default_source: str | None) -> "Settings":
        defaults = cls(source=default_source or "")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls.parse(data)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            logging.warning("Could not read dictation settings from %s: %s", path, exc)
        return defaults

    def save(self, path: Path) -> None:
        pending = None
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
                pending = Path(handle.name)
                json.dump(asdict(self), handle, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(pending, path)
        except OSError as exc:
            raise RuntimeError(f"Could not save dictation settings: {exc}") from exc
        finally:
            if pending is not None:
                with suppress(OSError):
                    pending.unlink(missing_ok=True)
