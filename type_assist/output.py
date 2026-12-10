"""Insert dictated text into the focused application through KWin's EIS service."""

import asyncio
from contextlib import suppress
import os
from pathlib import Path
import shutil
import unicodedata


def find_typer() -> str | None:
    installed = shutil.which("kwin-type")
    if installed:
        return installed
    local = Path.home() / ".local/lib/type-assist/kwin-type"
    return str(local) if local.is_file() and os.access(local, os.X_OK) else None


async def type_text(text: str) -> None:
    # KWin can send keystrokes when a client doesn't implement text-input.
    # Keep whitespace printable so transcript formatting can't press Enter in a terminal.
    text = "".join(" " if char.isspace() else char for char in text)
    text = "".join(char for char in text if unicodedata.category(char) != "Cc")
    if not text:
        return
    helper = find_typer()
    if not helper:
        raise RuntimeError("kwin-type is missing. Run scripts/install-desktop.")

    process = await asyncio.create_subprocess_exec(
        helper,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        await asyncio.wait_for(process.communicate(text.encode("utf-8")), timeout=10)
    except TimeoutError:
        raise RuntimeError("KWin timed out while inserting text.") from None
    finally:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()

    if process.returncode:
        raise RuntimeError("KWin could not insert text. Check the KDE Wayland session and kwin-type.")
