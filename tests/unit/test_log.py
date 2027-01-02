"""Tests of the log."""

import contextlib
import io
import re

import pytest

from frugal_jobs.log import Log, without_github_commands


class TestLog:
    """What reaches the screen and the file."""

    def test_writes_same_text_to_screen_and_file(self) -> None:
        """Both show raw output and our own lines, each on its own line."""
        screen, file = io.StringIO(), io.StringIO()
        log = Log(screen, file)
        log.feed(b"from the machine")
        log.say("from us")
        assert screen.getvalue() == file.getvalue() == "from the machine\nfrom us\n"

    def test_own_lines_stand_out_in_terminal_only(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Square brackets and long lines stay as they are, and the file has no colours."""
        monkeypatch.setenv("TERM", "xterm")
        monkeypatch.delenv("NO_COLOR", raising=False)
        screen, file = io.StringIO(), io.StringIO()
        screen.isatty = lambda: True
        line = "[red] " + "word " * 50 + "end"
        Log(screen, file).say(line, style="bold")
        assert screen.getvalue() == f"\x1b[1m{line}\x1b[0m\n"
        assert file.getvalue() == f"{line}\n"

    @pytest.mark.parametrize(
        ("parts", "shown"),
        [
            pytest.param(["žluť".encode()[:1], "žluť".encode()[1:] + b"\n"], "žluť\n", id="character-in-two-parts"),
            pytest.param([b"bad \xff byte\n"], "bad \ufffd byte\n", id="broken-character"),
            pytest.param([b"\x1b[3", b"1mred\x1b[0m\n"], "red\n", id="colour-in-two-parts"),
            pytest.param([b"one\r", b"\ntwo\n"], "one\ntwo\n", id="windows-line-end-in-two-parts"),
            pytest.param([b"10%\r20%\r", b"30%\n"], "10%\n20%\n30%\n", id="progress-bar"),
            pytest.param([b"a\x1b]0;title\x07b\x08\x00\n"], "ab\n", id="terminal-control"),
        ],
    )
    def test_cleans_output_of_machine(self, parts: list[bytes], shown: str) -> None:
        """Whatever a machine prints, and however it arrives, the log holds plain lines."""
        screen = io.StringIO()
        log = Log(screen, io.StringIO())
        for part in parts:
            log.feed(part)
        assert screen.getvalue() == shown

    def test_endless_line_is_shown_in_parts(self) -> None:
        """Output without a line end cannot fill the memory."""
        screen = io.StringIO()
        Log(screen, io.StringIO()).feed(b"x" * (Log.longest_line + 1))
        assert len(screen.getvalue()) == Log.longest_line + 1

    def test_accepts_print(self) -> None:
        """Libraries that print are captured."""
        screen = io.StringIO()
        with contextlib.redirect_stdout(Log(screen, io.StringIO())):
            print("printed")
        assert screen.getvalue() == "printed\n"


class TestWithoutGithubCommands:
    """GitHub must not act on lines that a tested project prints."""

    def test_wraps_output_with_secret_word(self) -> None:
        """The same random word switches commands off and on, and is new every time."""
        screens = [io.StringIO(), io.StringIO()]
        for screen in screens:
            with without_github_commands(screen, on_github=True):
                print("::error::fake", file=screen)
        words = [re.fullmatch(r"\n::stop-commands::(\w{64})\n::error::fake\n\n::\1::\n", s.getvalue()) for s in screens]
        assert words[0][1] != words[1][1]

    def test_switches_commands_on_after_error(self) -> None:
        """Later steps keep working when the job fails with an exception."""
        screen = io.StringIO()
        with pytest.raises(RuntimeError), without_github_commands(screen, on_github=True):
            raise RuntimeError
        assert screen.getvalue().count("::") == 4

    def test_changes_nothing_elsewhere(self) -> None:
        """On a developer's computer nothing is added."""
        screen = io.StringIO()
        with without_github_commands(screen, on_github=False):
            print("text", file=screen)
        assert screen.getvalue() == "text\n"
