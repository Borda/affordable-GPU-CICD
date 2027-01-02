"""One job from start to clean-up."""

import contextlib
import signal
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import Enum
from importlib import resources
from pathlib import Path

from frugal_jobs.files import pack, save, tracked_files
from frugal_jobs.log import Log
from frugal_jobs.providers.base import (
    AlreadyRunningError,
    Ending,
    Machine,
    NoMachineError,
    Order,
    Provider,
    ProviderError,
    SetupFailedError,
)
from frugal_jobs.settings import Settings

#: Seconds a machine may live longer than the job, to save its files. Afterwards it ends by itself.
RESERVE = 120


class Outcome(Enum):
    """How a job ended, with what to do next."""

    PASSED = "Passed."
    RUN_FAILED = "`run` failed. The log above shows the reason."
    INSTALL_FAILED = "`install` failed, so `run` did not start. The log above shows the reason."
    SETUP_FAILED = "`setup` failed, so no GPU was rented. The log above shows the reason."
    OUT_OF_TIME = "Out of time. Raise `timeout` or run less."
    OUT_OF_MEMORY = "Out of memory. Raise `memory`."
    INTERRUPTED = "The provider took the machine away. This is not a fault of the project: start the job again."
    NO_MACHINE = "No machine. Start the job again later, allow more kinds of `gpu`, or raise `start-timeout`."
    WRONG_MACHINE = "The machine has no working GPU, or not the ordered number. Start the job again."
    LOST = "The machine was lost. Start the job again."


_LOST_BECAUSE = {
    Ending.OUT_OF_TIME: Outcome.OUT_OF_TIME,
    Ending.OUT_OF_MEMORY: Outcome.OUT_OF_MEMORY,
    Ending.INTERRUPTED: Outcome.INTERRUPTED,
}


@dataclass(frozen=True)
class Result:
    """The end of a job."""

    outcome: Outcome
    detail: str = ""

    @property
    def passed(self) -> bool:
        """Whether the commands of the project succeeded."""
        return self.outcome is Outcome.PASSED

    def __str__(self) -> str:
        """Name the cause and the next step in one line.

        Examples:
            >>> print(Result(Outcome.OUT_OF_TIME, "Stopped during `run`."))
            Out of time. Raise `timeout` or run less. Stopped during `run`.
        """
        return f"{self.outcome.value} {self.detail}".strip()


@dataclass(frozen=True, kw_only=True)
class Job:
    """What to run, for which project, and where its files go."""

    settings: Settings
    name: str  # unique for every run and attempt; clean-up finds the machine by it
    project: Path
    output: Path
    commit: str = ""

    def order(self) -> Order:
        """Describe the machine that the job needs."""
        settings = self.settings
        return Order(
            name=self.name,
            image=settings.image,
            python=settings.python,
            setup=settings.setup,
            gpus=settings.gpus,
            gpu_count=settings.gpu_count,
            cpu=settings.cpu,
            memory=settings.memory,
            lifetime=settings.timeout * 60 + RESERVE,
            start_timeout=settings.start_timeout * 60,
        )

    def environment(self) -> dict[str, str]:
        """List the variables that the commands of the project can use."""
        output = f"{Machine.root}/output"
        return {
            "FRUGAL_JOBS_OUTPUT": output,
            "FRUGAL_JOBS_SUMMARY": f"{output}/summary.md",
            "FRUGAL_JOBS_COMMIT": self.commit,
            "FRUGAL_JOBS_GPU_COUNT": str(self.settings.gpu_count),
            "FRUGAL_JOBS_ARGS": self.settings.args,
        }

    def own_files(self) -> dict[str, bytes]:
        """Collect the files of `job/` on the machine."""
        return {
            "start.sh": resources.files("frugal_jobs").joinpath("on_machine/start.sh").read_bytes(),
            "install.sh": _script(self.settings.install),
            "run.sh": _script(self.settings.run),
        }


def _script(commands: str) -> bytes:
    """Return commands as a shell script, or an empty one that is skipped."""
    return f"{commands.strip()}\n".replace("\r\n", "\n").encode() if commands.strip() else b""


@contextlib.contextmanager
def _uninterrupted() -> Iterator[None]:
    """Let nothing interrupt the removal of a machine. Python allows this only in the main thread."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    before = {number: signal.signal(number, signal.SIG_IGN) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


def _remove(job: Job, provider: Provider, log: Log) -> None:
    """End the machine and delete its files. A failure is reported, but does not hide the result of the job."""
    with _uninterrupted():
        try:
            provider.remove(job.name)
        except ProviderError as error:
            log.say(
                f"Warning: the clean-up failed, so a machine may run for up to {job.settings.timeout} more minutes. "
                f"`frugal-jobs clean-up` shows what is left. {error}"
            )


def run_job(job: Job, provider: Provider, log: Log, clock: Callable[[], float] = time.monotonic) -> Result:
    """Run one job on a rented machine, and leave nothing behind, however it ends.

    The caller sends everything that is printed to the log.

    Raises:
        FilesError: The project cannot be sent. Nothing was rented.
        ProviderError: The provider cannot be used.
    """
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / "job.tar"
        files, left_out = tracked_files(job.project)
        pack(archive, job.project, files, job.own_files())
        log.say(f"Sending {len(files)} files that Git tracks ({archive.stat().st_size / 1e6:.1f} MB).")
        if left_out:
            shown = ", ".join(repr(name) for name in left_out[:10])
            log.say(f"Not sent, because they are missing, links or submodules: {shown} ({len(left_out)} in total)")
        order = job.order()
        provider.remove_old_files()
        remove = False  # until something is rented, a machine with this name belongs to another job
        try:
            log.say("Preparing the image.")
            provider.prepare(order)
            log.say(f"Waiting for {order.gpu_count} x {' or '.join(order.gpus)}.")
            remove = True
            return _use_machine(job, provider, provider.rent(order), archive, log, clock)
        except SetupFailedError as error:
            return Result(Outcome.SETUP_FAILED, str(error))
        except NoMachineError as error:
            return Result(Outcome.NO_MACHINE, str(error))
        except AlreadyRunningError:
            remove = False  # that job must go on
            raise
        finally:
            if remove:
                _remove(job, provider, log)


def _use_machine(
    job: Job, provider: Provider, machine: Machine, archive: Path, log: Log, clock: Callable[[], float]
) -> Result:
    """Run the commands, give the machine back and fetch the files."""
    end = clock() + job.settings.timeout * 60
    result = _check_gpus(machine, job.settings.gpu_count, log) or _send(machine, archive, log)
    if result is None:
        left = max(1, int(end - clock()))
        command = ("sh", f"{machine.root}/job/start.sh", str(left))
        # The script ends by itself. The longer limit is for a machine that no longer answers.
        code = machine.execute(command, log.feed, left + RESERVE // 2, job.environment())
        log.finish_line()
        result = _result(machine, code, job.settings.timeout)
    try:
        machine.give_back()
    except ProviderError as error:
        log.say(f"Warning: {error}")  # files that were saved earlier are still there
    try:
        for refused in save(provider.saved_files(job.name), job.output):
            log.say(f"Not saved: {refused}")
    except ProviderError as error:
        # The commands decide the result. Lost files are reported, but do not turn it around.
        log.say(f"Warning: files of the job could not be fetched: {error}")
    return result


def _check_gpus(machine: Machine, expected: int, log: Log) -> Result | None:
    """Compare the GPUs with the order, before anything is installed."""
    code, text = machine.ask("nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader")
    if code is None:
        return _gone(machine) or Result(Outcome.LOST, f"The GPUs could not be checked. {text[:300]}")
    found = [line.strip() for line in text.splitlines() if line.strip()] if code == 0 else []
    for gpu in found:
        log.say(f"GPU: {gpu}")
    if len(found) == expected:
        return None
    problem = f"Expected {expected}, found {len(found)}."
    return _gone(machine) or Result(Outcome.WRONG_MACHINE, problem if found else f"{problem} {text[:300]}")


def _send(machine: Machine, archive: Path, log: Log) -> Result | None:
    """Copy the files to the machine and unpack them."""
    target = f"{machine.root}/job.tar"
    try:
        machine.copy(archive, target)
    except ProviderError as error:
        return _gone(machine) or Result(Outcome.LOST, str(error))
    code, text = machine.ask("tar", "-x", "-f", target, "-C", machine.root)
    if code == 0:
        return None
    if code is None:
        return _gone(machine) or Result(Outcome.LOST, f"The files could not be unpacked. {text[:300]}")
    log.say(text)
    return _gone(machine) or Result(Outcome.LOST, "The files could not be unpacked. The image needs the program `tar`.")


def _gone(machine: Machine) -> Result | None:
    """Explain why the machine ended by itself, or return nothing while it runs."""
    try:
        gone = machine.gone()
    except ProviderError as error:
        return Result(Outcome.LOST, str(error))
    if gone is None:
        return None
    return Result(_LOST_BECAUSE.get(gone.ending, Outcome.LOST), gone.detail)


def _result(machine: Machine, code: int | None, minutes: int) -> Result:
    """Find out how the commands ended. Only a clear success counts as passed."""
    asked, state = machine.ask("cat", f"{machine.root}/state")
    word, _, rest = state.partition(" ") if asked == 0 else ("", "", "")
    if word == "timeout":
        return Result(Outcome.OUT_OF_TIME, f"Stopped during `{rest}`; the limit for all commands is {minutes} minutes.")
    if code == 0 and (word, rest) == ("run", "0"):
        return Result(Outcome.PASSED)
    if word == "install" and rest != "0":
        return Result(Outcome.INSTALL_FAILED, f"Exit code {rest}.")
    if word == "run" and rest != "0":
        return Result(Outcome.RUN_FAILED, f"Exit code {rest}.")
    return _gone(machine) or Result(Outcome.LOST, f"The commands ended without a result (exit code {code}).")
