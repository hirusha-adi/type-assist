import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from type_assist.output import type_text


class OutputTests(unittest.IsolatedAsyncioTestCase):
    async def test_sends_literal_utf8_on_stdin_without_terminal_controls(self):
        process = Mock(returncode=0, communicate=AsyncMock())
        with (
            patch("type_assist.output.find_typer", return_value="/path/to/kwin-type"),
            patch("asyncio.create_subprocess_exec", AsyncMock(return_value=process)) as spawn,
        ):
            await type_text('café! $(hello)\n--world\x1b\t')
        self.assertEqual(spawn.call_args.args, ("/path/to/kwin-type",))
        self.assertEqual(spawn.call_args.kwargs["stdin"], asyncio.subprocess.PIPE)
        process.communicate.assert_awaited_once_with("café! $(hello) --world ".encode())

    async def test_compositor_failure_is_reported_without_transcript(self):
        process = Mock(returncode=1, communicate=AsyncMock())
        with (
            patch("type_assist.output.find_typer", return_value="/path/to/kwin-type"),
            patch("asyncio.create_subprocess_exec", AsyncMock(return_value=process)),
            self.assertRaisesRegex(RuntimeError, "KWin could not insert") as failure,
        ):
            await type_text("personal transcript")
        self.assertNotIn("personal transcript", str(failure.exception))
