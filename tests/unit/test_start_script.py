"""Tests of the start script, which really run it through a pipe, as on a rented machine."""

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[2] / "src" / "frugal_jobs" / "on_machine" / "start.sh"
HANG_LIMIT = 90  # seconds; only catches a hang
SHORT_LIMIT = 2  # seconds; the script counts whole seconds, so 1 could end before the program is ready
TOOLS = ("cat", "date", "dirname", "mkdir", "rm", "sh", "sleep")  # what the script itself needs
SHELLS = [shell for shell in ("sh", "dash", "bash") if shutil.which(shell)]


@dataclass(frozen=True)
class Ended:
    """What one run of the script left behind."""

    code: int
    output: str
    state: str


@dataclass(frozen=True)
class Start:
    """Runs the script in a temporary folder."""

    root: Path
    shell: str
    path: str

    def __call__(self, run: str, install: str = "", limit: int = HANG_LIMIT) -> Ended:
        """Start the script and read its output until the end, as the tool does."""
        (self.root / "job" / "install.sh").write_text(install, encoding="utf-8")
        (self.root / "job" / "run.sh").write_text(run, encoding="utf-8")
        done = subprocess.run(  # noqa: S603
            [self.shell, str(self.root / "job" / "start.sh"), str(limit)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**os.environ, "PATH": self.path, "ROOT": str(self.root)},
            timeout=HANG_LIMIT,
            check=False,
        )
        return Ended(done.returncode, done.stdout.decode(), (self.root / "state").read_text(encoding="utf-8").strip())

    def with_tools(self, *names: str) -> "Start":
        """Return the same machine with only these programs."""
        tools = self.root.parent / "few-tools"
        tools.mkdir()
        for name in names:
            (tools / name).symlink_to(shutil.which(name, path=self.path))
        return replace(self, shell=shutil.which(self.shell), path=str(tools))


@pytest.fixture(params=SHELLS)
def start(request: pytest.FixtureRequest, tmp_path: Path, machine_path: str) -> Start:
    """Prepare the folders of a rented machine."""
    root = tmp_path / "root"
    for folder in ("job", "project"):
        (root / folder).mkdir(parents=True)
    shutil.copy(SCRIPT, root / "job" / "start.sh")
    return Start(root, request.param, machine_path)


@pytest.mark.skipif(sys.platform == "win32", reason="the script runs on Linux machines only")
class TestStartScript:
    """How the commands of a project are run and how their end is reported."""

    def test_runs_install_before_run(self, start: Start) -> None:
        """Both phases run in the project folder, in order, and the result folder exists."""
        ended = start("cat made-by-install; touch ../output/result", install="echo ready > made-by-install")
        assert ended == Ended(0, "== install\n== run\nready\n", "run 0")
        assert (start.root / "output" / "result").exists()

    @pytest.mark.parametrize(
        ("install", "run", "code", "state"),
        [
            pytest.param("", "false; echo not-reached", 1, "run 1", id="run-stops-at-first-failure"),
            pytest.param("exit 3", "echo not-reached", 3, "install 3", id="install-failure-skips-run"),
            pytest.param("", "exit 124", 124, "run 124", id="exit-code-of-timeout-is-no-timeout"),
        ],
    )
    def test_reports_failed_phase(self, start: Start, install: str, run: str, code: int, state: str) -> None:
        """A failure ends the job with its own exit code and names the phase."""
        ended = start(run, install=install)
        assert (ended.code, ended.state) == (code, state)
        assert "not-reached" not in ended.output

    @pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
    def test_failure_left_of_pipe_counts(self, start: Start) -> None:
        """With bash, a failing test command piped into `tee` fails the job."""
        assert start("false | cat").state == "run 1"

    def test_failure_left_of_pipe_counts_without_bash(self, start: Start) -> None:
        """A shell that cannot notice this failure is refused, so the job never counts as passed."""
        assert start.with_tools(*TOOLS, "setsid")("false | cat").code != 0

    def test_image_without_setsid_is_refused(self, start: Start) -> None:
        """A program left in the background could not be stopped, and would hold the job until its time limit."""
        ended = start.with_tools(*TOOLS, "bash")("echo not-reached")
        assert ended.state == "run 127"
        assert "setsid" in ended.output
        assert "not-reached" not in ended.output

    def test_time_limit_stops_everything(self, start: Start) -> None:
        """A program started by the commands is stopped, too, so the output ends and the log is not lost."""
        ended = start(f"echo before; sh -c 'echo inner; sleep {HANG_LIMIT * 10}'; echo not-reached", limit=SHORT_LIMIT)
        assert (ended.code, ended.state) == (124, "timeout run")
        assert "before\ninner" in ended.output
        assert "not-reached" not in ended.output

    def test_program_can_save_results_at_time_limit(self, start: Start) -> None:
        """The time limit first asks a program to stop, so it can still write what it has."""
        inner = 'trap "sleep 1; echo saved > ../output/late; exit 1" TERM; while :; do sleep 0.1; done'
        assert start(f"sh -c '{inner}'", limit=SHORT_LIMIT).state == "timeout run"
        assert (start.root / "output" / "late").read_text(encoding="utf-8") == "saved\n"

    def test_install_and_run_share_time(self, start: Start) -> None:
        """Time used by `install` is missing for `run`, which alone would fit."""
        assert start("sleep 3", install="sleep 3", limit=4).state == "timeout run"

    def test_time_limit_counts_for_install(self, start: Start) -> None:
        """An endless `install` is stopped, and `run` does not start."""
        ended = start("echo not-reached", install=f"sleep {HANG_LIMIT * 10}", limit=SHORT_LIMIT)
        assert ended.state == "timeout install"
        assert "not-reached" not in ended.output

    def test_time_limit_ends_stubborn_program(self, start: Start) -> None:
        """A program that ignores the request to stop is killed. The wait before that is shortened here."""
        script = start.root / "job" / "start.sh"
        text = script.read_text(encoding="utf-8")
        assert "grace=10 " in text
        script.write_text(text.replace("grace=10 ", "grace=1 "), encoding="utf-8")
        ended = start("trap '' TERM; while :; do sleep 0.1; done", limit=SHORT_LIMIT)
        assert ended.state == "timeout run"

    def test_forgotten_background_program_does_not_hold_job(self, start: Start) -> None:
        """A server left running in the background does not keep the job alive."""
        assert start(f"sleep {HANG_LIMIT * 10} & echo done").state == "run 0"
