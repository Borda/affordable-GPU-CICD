"""What every provider of rented machines must be able to do."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from frugal_jobs.files import SavedFile


class ProviderError(Exception):
    """The provider refused something or cannot be reached."""


class SetupFailedError(ProviderError):
    """The `setup` commands failed while the machine image was prepared."""


class NoMachineError(ProviderError):
    """No machine could be rented in time."""


class AlreadyRunningError(ProviderError):
    """Another job with the same name is running."""


class Ending(str, Enum):
    """Why a machine is gone before our commands ended."""

    OUT_OF_TIME = "out of time"
    INTERRUPTED = "interrupted"
    OUT_OF_MEMORY = "out of memory"
    OTHER = "ended"


@dataclass(frozen=True)
class Gone:
    """A machine that ended by itself."""

    ending: Ending
    detail: str


@dataclass(frozen=True, kw_only=True)
class Order:
    """The machine that a job needs."""

    name: str
    image: str
    python: str
    setup: str
    gpus: tuple[str, ...]
    gpu_count: int
    cpu: float
    memory: float  # GB
    lifetime: int  # seconds from its start, after which it ends even if this computer fails
    start_timeout: int  # seconds


class Machine(ABC):
    """A rented machine that is running."""

    #: Our folder on the machine. It holds `job/`, `project/` and `output/`.
    root = "/frugal-jobs"

    @abstractmethod
    def copy(self, file: Path, target: str) -> None:
        """Copy a file from this computer to the machine."""

    @abstractmethod
    def execute(
        self,
        command: Sequence[str],
        output: Callable[[bytes], object],
        limit: int,
        env: Mapping[str, str] | None = None,
    ) -> int | None:
        """Run a command, pass on its output while it runs, and return its exit code, or nothing if it is unknown.

        After `limit` seconds the command is given up, because a lost machine may never answer.
        """

    @abstractmethod
    def gone(self) -> Gone | None:
        """Tell why the machine ended by itself, or nothing while it runs."""

    @abstractmethod
    def give_back(self) -> None:
        """Save the files in `output/` and end the machine.

        Raises:
            ProviderError: The newest files may not be saved, or the machine may still run.
        """

    def ask(self, *command: str) -> tuple[int | None, str]:
        """Run a short command and return its exit code and output."""
        parts: list[bytes] = []
        code = self.execute(command, parts.append, limit=120)
        return code, b"".join(parts).decode(errors="replace").strip()


class Provider(ABC):
    """A company that rents machines, seen through the account of one project."""

    @abstractmethod
    def prepare(self, order: Order) -> None:
        """Prepare the image, including `setup`, and print the output while it runs."""

    @abstractmethod
    def rent(self, order: Order) -> Machine:
        """Rent a machine and wait until it runs."""

    @abstractmethod
    def saved_files(self, name: str) -> Iterator[SavedFile]:
        """Read the files that a job saved in `output/`, after its machine was given back or lost."""

    @abstractmethod
    def remove(self, name: str) -> list[str]:
        """End the machine of a job and delete its files. Return what was there."""

    @abstractmethod
    def remove_old_files(self) -> list[str]:
        """Delete files of this project's jobs that are older than a day. Return what was there."""

    @abstractmethod
    def leftovers(self) -> list[str]:
        """List everything that exists for this project, without changing it."""

    @abstractmethod
    def remove_all(self) -> list[str]:
        """Remove everything of this project, including running machines. Return what was there."""
