"""The log of a job: shown live, saved to a file, and harmless whatever the rented machine prints."""

import codecs
import contextlib
import io
import re
import secrets
from collections.abc import Iterator
from typing import TextIO

from rich.console import Console
from rich.text import Text

_ESCAPE_SEQUENCE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_CONTROL_CHARACTER = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def plain(text: str) -> str:
    r"""Remove colours and everything else that could control a terminal, and keep tabs and line ends.

    Examples:
        >>> plain("\x1b[31mred\x1b[0m\r\n10%\r20%")
        'red\n10%\n20%'
    """
    # `Text.from_ansi` of `rich` keeps some control characters and drops the text before a `\r`.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return _CONTROL_CHARACTER.sub("", _ESCAPE_SEQUENCE.sub("", text))


class Log(io.TextIOBase):
    """Writes complete lines to the screen and to a file. Accepts text and the raw bytes of a machine."""

    #: An endless line is shown in parts of this length, so that it cannot fill the memory.
    longest_line = 100_000

    def __init__(self, screen: TextIO, file: TextIO) -> None:
        """Send everything to both targets."""
        self._targets = (screen, file)
        self._console = Console(file=screen)
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._rest = ""

    def feed(self, data: bytes) -> None:
        """Add raw output. A broken character is replaced, because it must not end the log."""
        self.write(self._decoder.decode(data))

    def write(self, text: str) -> int:
        """Add text. An unfinished line waits for its end, so that cleaning always sees whole lines."""
        waiting = self._rest + text
        # A carriage return also ends a line (progress bars), except as the last character: a newline may follow.
        end = max(waiting.rfind("\n"), waiting.rfind("\r", 0, -1)) + 1
        if len(waiting) - end > self.longest_line:
            end = len(waiting)
        shown, self._rest = plain(waiting[:end]), waiting[end:]
        if shown:
            for target in self._targets:
                target.write(shown)
                target.flush()
        return len(text)

    def say(self, text: str, style: str = "bold") -> None:
        """Add a line of our own. A terminal shows it in this style, apart from the output of the machine."""
        self.finish_line()
        line = plain(text)
        self._console.print(Text(line, style=style), soft_wrap=True)
        self._targets[1].write(f"{line}\n")
        self._targets[1].flush()

    def finish_line(self) -> None:
        """Show an unfinished last line."""
        self._rest += self._decoder.decode(b"", final=True)
        self._decoder.reset()
        if self._rest:
            self.write("\n")

    def writable(self) -> bool:
        """Tell libraries that print into the log that they may."""
        return True


@contextlib.contextmanager
def without_github_commands(screen: TextIO, on_github: bool) -> Iterator[None]:
    """Make GitHub ignore commands such as `::error::` in everything printed inside this block.

    The word that switches commands on again is random and never leaves this process.
    """
    if not on_github:
        yield
        return
    word = secrets.token_hex(32)
    # The newline is for output of an earlier program that did not end its line: a command must start one.
    print(f"\n::stop-commands::{word}", file=screen, flush=True)
    try:
        yield
    finally:
        print(f"\n::{word}::", file=screen, flush=True)
