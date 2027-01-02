"""Tests of a whole job, on a provider whose "machines" are folders and programs of this computer."""

import io
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from frugal_jobs.files import SavedFile
from frugal_jobs.job import RESERVE, Job, Outcome, Result, run_job
from frugal_jobs.log import Log
from frugal_jobs.providers.base import (
    AlreadyRunningError,
    Ending,
    Gone,
    Machine,
    NoMachineError,
    Order,
    Provider,
    ProviderError,
    SetupFailedError,
)
from frugal_jobs.settings import Settings

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the commands of a job run on Linux machines only")


@dataclass
class LocalMachine(Machine):
    """Runs commands on this computer, in the folder that stands for the machine."""

    provider: "LocalProvider"

    def copy(self, file: Path, target: str) -> None:
        """Copy a file."""
        shutil.copy(file, target)

    def execute(
        self,
        command: Sequence[str],
        output: Callable[[bytes], object],
        limit: int,
        env: Mapping[str, str] | None = None,
    ) -> int | None:
        """Run a command. A lost machine gives no exit code."""
        if command[0] == "sh" and self.provider.interrupt:
            raise self.provider.interrupt
        if self.provider.lost:
            return None
        if command[0] in self.provider.half_answers:
            output(self.provider.half_answers[command[0]])
            return None
        done = subprocess.run(  # noqa: S603
            command,
            env={"PATH": self.provider.path, **(env or {})},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=limit,
            check=False,
        )
        output(done.stdout)
        return done.returncode

    def gone(self) -> Gone | None:
        """Tell what the test wants."""
        return self.provider.lost

    def give_back(self) -> None:
        """Note that the machine was given back."""
        self.provider.events.append("give back")
        if self.provider.refuse_give_back:
            raise self.provider.refuse_give_back


@dataclass
class LocalProvider(Provider):
    """Rents out a folder."""

    root: Path
    path: str
    lost: Gone | None = None
    interrupt: BaseException | None = None
    half_answers: dict[str, bytes] = field(default_factory=dict)
    refuse_give_back: ProviderError | None = None
    refuse_setup: ProviderError | None = None
    refuse_rent: ProviderError | None = None
    refuse_remove: ProviderError | None = None
    events: list[str] = field(default_factory=list)
    order: Order | None = None

    def prepare(self, order: Order) -> None:
        """Accept or refuse the image."""
        self.events.append("prepare")
        if self.refuse_setup:
            raise self.refuse_setup

    def rent(self, order: Order) -> Machine:
        """Create the folder."""
        self.events.append("rent")
        self.order = order
        if self.refuse_rent:
            raise self.refuse_rent
        (self.root / "output").mkdir(parents=True)
        return LocalMachine(self)

    def saved_files(self, name: str) -> Iterator[SavedFile]:
        """Read the folder `output`."""
        for path in sorted((self.root / "output").rglob("*")):
            yield SavedFile(path.relative_to(self.root / "output").as_posix(), [path.read_bytes()])

    def remove(self, name: str) -> list[str]:
        """Note the removal and whether a signal could interrupt it."""
        ignored = signal.getsignal(signal.SIGTERM) == signal.getsignal(signal.SIGINT) == signal.SIG_IGN
        self.events.append(f"remove {name}{', protected' if ignored else ''}")
        if self.refuse_remove:
            raise self.refuse_remove
        return []

    def remove_old_files(self) -> list[str]:
        """Note the call."""
        self.events.append("remove old files")
        return []

    def leftovers(self) -> list[str]:
        """Not used by a job."""
        raise NotImplementedError

    def remove_all(self) -> list[str]:
        """Not used by a job."""
        raise NotImplementedError


@pytest.fixture
def provider(tmp_path: Path, machine_path: str, monkeypatch: pytest.MonkeyPatch) -> LocalProvider:
    """Offer one machine with one GPU."""
    root = tmp_path / "machine"
    monkeypatch.setattr(Machine, "root", str(root))
    gpus = tmp_path / "gpu-tools"
    gpus.mkdir()
    (gpus / "nvidia-smi").write_text("#!/bin/sh\necho 'Tesla L4, 580.1, 23034 MiB'\n", encoding="utf-8")
    (gpus / "nvidia-smi").chmod(0o755)
    return LocalProvider(root, f"{gpus}{os.pathsep}{machine_path}")


@dataclass(frozen=True)
class Run:
    """Runs a job and keeps its log."""

    project: Path
    provider: LocalProvider
    screen: io.StringIO
    output: Path

    def __call__(self, run: str, clock: Callable[[], float] = lambda: 0.0, **settings: object) -> Result:
        """Run a job with these settings."""
        job = Job(
            settings=Settings(run=run, **settings),
            name="job 1-1",
            project=self.project,
            output=self.output,
            commit="abc123",
        )
        return run_job(job, self.provider, Log(self.screen, io.StringIO()), clock)


@pytest.fixture
def run(project: Path, provider: LocalProvider, tmp_path: Path) -> Run:
    """Prepare a job of the small project."""
    return Run(project, provider, io.StringIO(), tmp_path / "results")


CLEAN_END = ["remove old files", "prepare", "rent", "give back", "remove job 1-1, protected"]


class TestRunJob:
    """From the files of a project to its result."""

    def test_runs_commands_with_files_and_settings(self, run: Run) -> None:
        """The commands see the tracked files and the variables, and their files come back."""
        result = run(
            'cat data/hello.txt; echo "$FRUGAL_JOBS_COMMIT $FRUGAL_JOBS_GPU_COUNT $FRUGAL_JOBS_ARGS $(cat installed)"; '
            'echo table > "$FRUGAL_JOBS_SUMMARY"; echo data > "$FRUGAL_JOBS_OUTPUT/file"',
            install="echo yes > installed",
            args="-k 'two words'",
        )
        assert result.passed
        assert "hello\nabc123 1 -k 'two words' yes\n" in run.screen.getvalue()
        assert {path.name: path.read_text() for path in run.output.iterdir()} == {
            "summary.md": "table\n",
            "file": "data\n",
        }
        assert run.provider.events == CLEAN_END

    @pytest.mark.parametrize(
        ("settings", "outcome"),
        [
            pytest.param({"run": "exit 5"}, Outcome.RUN_FAILED, id="run"),
            pytest.param({"run": "true", "install": "exit 5"}, Outcome.INSTALL_FAILED, id="install"),
        ],
    )
    def test_failed_commands_are_told_apart(self, run: Run, settings: dict[str, str], outcome: Outcome) -> None:
        """The result names the failed part and its exit code, and the machine is removed."""
        assert run(**settings) == Result(outcome, "Exit code 5.")
        assert run.provider.events == CLEAN_END

    def test_files_of_failed_job_are_kept(self, run: Run) -> None:
        """What a failed job saved is needed the most."""
        run('echo why > "$FRUGAL_JOBS_OUTPUT/reason"; exit 1')
        assert (run.output / "reason").read_text(encoding="utf-8") == "why\n"

    def test_time_for_preparation_is_part_of_limit(self, run: Run) -> None:
        """With 59 of 60 seconds used before the commands start, they are stopped after one second."""
        times = iter([0.0, 59.0])
        result = run("echo started; sleep 900", clock=lambda: next(times), timeout=1)
        assert result.outcome is Outcome.OUT_OF_TIME
        assert "started" in run.screen.getvalue()

    def test_machine_limit_exceeds_job_limit(self, run: Run) -> None:
        """The machine ends by itself, but only after the job had its full time and could save its files."""
        run("true", timeout=7, start_timeout=3)
        assert (run.provider.order.lifetime, run.provider.order.start_timeout) == (7 * 60 + RESERVE, 180)

    @pytest.mark.parametrize(
        ("ending", "outcome"),
        [
            (Ending.INTERRUPTED, Outcome.INTERRUPTED),
            (Ending.OUT_OF_MEMORY, Outcome.OUT_OF_MEMORY),
            (Ending.OUT_OF_TIME, Outcome.OUT_OF_TIME),
            (Ending.OTHER, Outcome.LOST),
        ],
    )
    def test_lost_machine_is_explained(self, run: Run, ending: Ending, outcome: Outcome) -> None:
        """A machine that disappears never counts as passed, and the cause of the provider is shown."""
        run.provider.lost = Gone(ending, "host failed")
        assert run("true") == Result(outcome, "host failed")
        assert run.provider.events[-1] == "remove job 1-1, protected"

    def test_saved_files_are_fetched_after_failed_end(self, run: Run) -> None:
        """A problem at the end is reported, and costs neither the result nor the earlier files."""
        run.provider.refuse_give_back = ProviderError("disk full")
        assert run('echo kept > "$FRUGAL_JOBS_OUTPUT/a"').outcome is Outcome.PASSED
        assert (run.output / "a").read_text(encoding="utf-8") == "kept\n"
        assert "disk full" in run.screen.getvalue()

    @pytest.mark.parametrize(
        ("command", "answer", "detail"),
        [
            pytest.param("nvidia-smi", b"no contact", "The GPUs could not be checked. no contact", id="gpu-check"),
            pytest.param("tar", b"no contact", "The files could not be unpacked. no contact", id="unpacking"),
            pytest.param("cat", b"run 0", "The commands ended without a result (exit code 0).", id="reading-result"),
        ],
    )
    def test_lost_contact_is_lost_machine(self, run: Run, command: str, answer: bytes, detail: str) -> None:
        """Only a complete answer counts, and nobody is sent to look for a fault in the GPU or the image."""
        run.provider.half_answers = {command: answer}
        assert run("true") == Result(Outcome.LOST, detail)

    def test_wrong_number_of_gpus_stops_before_install(self, run: Run) -> None:
        """Tests for two GPUs could pass by skipping when there is only one."""
        result = run("true", install="echo installing", gpu_count=2)
        assert result == Result(Outcome.WRONG_MACHINE, "Expected 2, found 1.")
        assert "installing" not in run.screen.getvalue()

    @pytest.mark.parametrize(
        ("attribute", "error", "outcome", "last"),
        [
            pytest.param(
                "refuse_setup", SetupFailedError("exit code 1"), Outcome.SETUP_FAILED, "prepare", id="other-job-is-safe"
            ),
            pytest.param(
                "refuse_rent",
                NoMachineError("none free"),
                Outcome.NO_MACHINE,
                "remove job 1-1, protected",
                id="half-started-machine-goes",
            ),
        ],
    )
    def test_refused_machine_is_result(
        self, run: Run, attribute: str, error: ProviderError, outcome: Outcome, last: str
    ) -> None:
        """Both happen in normal use. Before renting, a machine with this name can only belong to another job."""
        setattr(run.provider, attribute, error)
        assert run("true") == Result(outcome, str(error))
        assert run.provider.events[-1] == last

    def test_running_job_with_same_name_is_left_alone(self, run: Run) -> None:
        """The clean-up would otherwise end the machine of the other job."""
        run.provider.refuse_rent = AlreadyRunningError("running")
        with pytest.raises(AlreadyRunningError):
            run("true")
        assert run.provider.events == ["remove old files", "prepare", "rent"]

    def test_cancelled_job_removes_machine_first(self, run: Run) -> None:
        """GitHub waits only a few seconds, so nothing is fetched."""
        before = signal.getsignal(signal.SIGTERM)
        run.provider.interrupt = KeyboardInterrupt()
        with pytest.raises(KeyboardInterrupt):
            run("true")
        assert run.provider.events == ["remove old files", "prepare", "rent", "remove job 1-1, protected"]
        assert signal.getsignal(signal.SIGTERM) == before

    def test_failed_removal_keeps_result(self, run: Run) -> None:
        """The result stays, and a warning tells that money may still be spent."""
        run.provider.refuse_remove = ProviderError("no connection")
        assert run("true").passed
        assert "Warning: the clean-up failed" in run.screen.getvalue()
