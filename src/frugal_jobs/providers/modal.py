"""Modal: every job gets its own Sandbox, in one lasting app for each project."""

import asyncio
import contextlib
import functools
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

# An older account can still default to an image builder that this client refuses. Modal reads this on import.
os.environ["MODAL_IMAGE_BUILDER_VERSION"] = "2025.06"

import modal  # noqa: E402
from grpclib.exceptions import StreamTerminatedError  # noqa: E402

from frugal_jobs.files import SavedFile  # noqa: E402
from frugal_jobs.providers.base import (  # noqa: E402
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

#: Images with Python and `uv`, published by the authors of `uv`.
DEFAULT_IMAGE = "ghcr.io/astral-sh/uv:python{python}-bookworm-slim"
DEFAULT_TOOLS = "apt-get update -qq && apt-get install -y -qq --no-install-recommends ca-certificates git make"
# Without `pipefail`, a failure left of a pipe would not count. A shell that lacks it ends with an error.
RUN_SETUP = (
    "if command -v bash >/dev/null 2>&1; then bash -eo pipefail /frugal-jobs-setup.sh; "
    "else sh -eo pipefail /frugal-jobs-setup.sh; fi"
)
#: Seconds to wait before trying again when Modal refuses a new machine.
PAUSES = (5, 10, 20, 40, 60)
OLD = timedelta(days=1)
JOB_TAG = "frugal-jobs"

_ENDINGS = {
    modal.types.SandboxTerminationReason.TIMEOUT: Ending.OUT_OF_TIME,
    modal.types.SandboxTerminationReason.EXITED: Ending.OUT_OF_TIME,  # its `sleep` is over
    modal.types.SandboxTerminationReason.PREEMPTED: Ending.INTERRUPTED,
    modal.types.SandboxTerminationReason.MEMORY_CONTENTION: Ending.OUT_OF_MEMORY,
    modal.types.SandboxTerminationReason.MEMORY_THRASHING: Ending.OUT_OF_MEMORY,
    modal.types.SandboxTerminationReason.MEMORY_LIMIT: Ending.OUT_OF_MEMORY,
}


def _short_hash(text: str, length: int) -> str:
    """Return letters and digits that stand for the text."""
    return hashlib.sha256(text.encode()).hexdigest()[:length]


def _readable(text: str, length: int) -> str:
    """Return the text with only the characters that Modal allows in names."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower())[:length].strip("-")


@contextlib.contextmanager
def _clear_errors() -> Iterator[None]:
    """Turn errors of the Modal client into one line that says what to do."""
    try:
        yield
    except modal.exception.AuthError as error:
        raise ProviderError(
            "Modal did not accept the key. Check MODAL_TOKEN_ID and MODAL_TOKEN_SECRET, "
            f"or sign in on your own computer with `modal setup`. Modal says: {error}"
        ) from error
    # The second one is a lost connection that the client gave up on, in its own words.
    except (modal.exception.Error, StreamTerminatedError) as error:
        raise ProviderError(f"Modal reports {type(error).__name__}: {error}") from error


class ModalMachine(Machine):
    """A running Sandbox."""

    def __init__(self, sandbox: modal.Sandbox) -> None:
        """Use a Sandbox that was created by `ModalProvider`."""
        self._sandbox = sandbox

    def copy(self, file: Path, target: str) -> None:
        """Copy a file from this computer to the machine."""
        with _clear_errors():
            self._sandbox.filesystem.copy_from_local(file, target)

    def execute(
        self,
        command: Sequence[str],
        output: Callable[[bytes], object],
        limit: int,
        env: Mapping[str, str] | None = None,
    ) -> int | None:
        """Run a command, pass on its output while it runs, and return its exit code, or nothing if it is unknown."""
        try:
            process = self._sandbox.exec(
                *("sh", "-c", 'exec "$@" 2>&1', "sh", *command),
                env=dict(env or {}),
                text=False,  # the client's own decoding stops at the first broken character
                timeout=limit,  # without it, the client asks a lost machine for the exit code forever
            )
            for block in process.stdout:
                output(block)
            code = process.wait()
        except Exception as error:  # noqa: BLE001 - a lost machine shows up as many kinds of errors
            output(f"\nlost contact with the machine: {type(error).__name__}: {error}\n".encode())
            return None
        return None if code < 0 else code

    def gone(self) -> Gone | None:
        """Tell why the machine ended by itself, or nothing while it runs."""
        with _clear_errors():
            status = self._sandbox.status()
        if status.termination_reason is None:
            return None
        ending = _ENDINGS.get(status.termination_reason, Ending.OTHER)
        return Gone(ending, status.message or status.termination_reason_name or "")

    def give_back(self) -> None:
        """Save the files in `output/` and end the machine."""
        # Saves at once. Without it, files from the last seconds would depend on Modal's own rhythm.
        code, answer = self.ask("sync", f"{self.root}/output")
        # Both suppressed errors mean that it ended by itself in the meantime.
        ended = (modal.exception.SandboxTimeoutError, modal.exception.SandboxTerminatedError)
        with _clear_errors(), contextlib.suppress(*ended):
            self._sandbox.terminate(wait=True)
        if code != 0:
            raise ProviderError(f"the newest files may be missing, because saving them failed: {answer or 'no answer'}")


class ModalProvider(Provider):
    """One project's machines and files at Modal."""

    def __init__(
        self,
        project: str,
        environment: str = "",
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Use the Modal account whose key is set on this computer.

        Args:
            project: Name of the project, such as `owner/repository`. It decides what belongs together.
            environment: Part of the Modal workspace to use; empty means Modal's default.
            sleep: Waits for a number of seconds.
            clock: Tells the time in seconds.
        """
        # The hash keeps projects with similar names apart, so that cleaning up can never touch another one.
        self.app_name = f"frugal-jobs-{_readable(project, 28)}-{_short_hash(project, 8)}"
        self._environment = environment or None
        self._sleep = sleep
        self._clock = clock
        self._image_id = ""
        if environment:
            os.environ["MODAL_ENVIRONMENT"] = environment  # for calls that have no argument for it

    def _storage_name(self, name: str) -> str:
        return f"{self.app_name}.{_short_hash(name, 12)}"

    def _app(self, create: bool) -> modal.App:
        return modal.App.lookup(self.app_name, environment_name=self._environment, create_if_missing=create)

    def _create(self, create: Callable[[], Awaitable[modal.Sandbox]], deadline: float) -> modal.Sandbox:
        """Create a machine. Try again when Modal refuses because too much is started at once.

        Raises:
            TimeoutError: No machine was free before the deadline.
        """

        async def once() -> modal.Sandbox:
            # Modal itself waits 21 minutes for a free GPU. When this is cancelled, it withdraws the order.
            return await asyncio.wait_for(create(), deadline - self._clock())

        attempt = 0
        while True:
            try:
                return asyncio.run(once())
            except modal.exception.AlreadyExistsError as error:
                raise AlreadyRunningError("A job with this name is running. Give each job its own `name`.") from error
            except modal.exception.ResourceExhaustedError as error:
                pause = PAUSES[min(attempt, len(PAUSES) - 1)]
                if self._clock() + pause >= deadline:
                    raise NoMachineError(
                        f"Modal refused new machines for the whole `start-timeout`: {error}"
                    ) from error
                print(f"Modal refuses new machines at the moment, trying again in {pause} seconds: {error}")
                self._sleep(pause)
                attempt += 1

    def prepare(self, order: Order) -> None:
        """Prepare the image, including `setup`, and print the output while it runs."""
        image = modal.Image.from_registry(order.image or DEFAULT_IMAGE.format(python=order.python))
        if not order.image:
            image = image.run_commands(DEFAULT_TOOLS)
        with tempfile.TemporaryDirectory() as folder, _clear_errors(), modal.enable_output():
            if order.setup.strip():
                script = Path(folder) / "setup.sh"
                script.write_text(f"{order.setup}\n", encoding="utf-8", newline="\n")
                image = image.add_local_file(script, "/frugal-jobs-setup.sh", copy=True).run_commands(RUN_SETUP)
            try:
                image.build(self._app(create=True))
            except modal.exception.ImageBuildError as error:
                raise SetupFailedError(" ".join(str(error).split())) from error
        self._image_id = image.object_id

    def rent(self, order: Order) -> Machine:
        """Rent a machine and wait until it runs."""
        deadline = self._clock() + order.start_timeout
        with _clear_errors():
            app = self._app(create=True)
            storage = modal.Volume.from_name(
                self._storage_name(order.name), environment_name=self._environment, create_if_missing=True, version=2
            )
            megabytes = int(order.memory * 1024)
            create = functools.partial(
                modal.Sandbox.create.aio,
                # The machine ends with this command, so its life is counted without the waiting before.
                "sleep",
                str(order.lifetime),
                app=app,
                name=f"{_readable(order.name, 48)}-{_short_hash(order.name, 12)}",
                tags={JOB_TAG: _short_hash(order.name, 12)},
                image=modal.Image.from_id(self._image_id),
                gpu=[f"{gpu}:{order.gpu_count}" for gpu in order.gpus],
                cpu=(min(1.0, order.cpu), order.cpu),
                memory=(min(2048, megabytes), megabytes),
                timeout=order.start_timeout + order.lifetime,
                volumes={f"{Machine.root}/output": storage},
            )
            with contextlib.suppress(TimeoutError):
                sandbox = self._create(create, deadline)
                # Not `wait_until_ready`, because its own limit starts only when the machine has a place.
                while self._clock() < deadline:
                    status = sandbox.status()
                    if status.termination_reason is not None:
                        raise NoMachineError(
                            f"Modal ended the machine before it was ready ({status.termination_reason_name}). "
                            f"{status.message or ''}".strip()
                        )
                    if status.is_running:
                        return ModalMachine(sandbox)
                    self._sleep(1)
        minutes = order.start_timeout // 60
        raise NoMachineError(f"No {' or '.join(order.gpus)} was free within {minutes} minutes. A longer list helps.")

    def saved_files(self, name: str) -> Iterator[SavedFile]:
        """Read the files that a job saved in `output/`, after its machine was given back or lost."""
        with _clear_errors():
            storage = modal.Volume.from_name(self._storage_name(name), environment_name=self._environment)
            for entry in storage.iterdir("/", recursive=True):
                if entry.type == modal.types.FileEntryType.FILE:
                    yield SavedFile(entry.path, self._content(storage, entry.path))

    @staticmethod
    def _content(storage: modal.Volume, path: str) -> Iterator[bytes]:
        """Read one file, when the caller asks for its content."""
        with _clear_errors():
            yield from storage.read_file(path)

    def _machines(self, tags: dict[str, str] | None = None) -> list[modal.Sandbox]:
        try:
            app = self._app(create=False)
        except modal.exception.NotFoundError:
            return []
        found = modal.Sandbox.list(app_id=app.app_id, tags=tags)
        return [machine for machine in found if machine.poll() is None]

    def _storage_names(self, created_before: datetime | None = None) -> list[str]:
        found = modal.Volume.objects.list(created_before=created_before, environment_name=self._environment or "")
        ours = re.compile(re.escape(self.app_name) + r"\.[0-9a-f]{12}")
        return [volume.name for volume in found if volume.name and ours.fullmatch(volume.name)]

    def _delete_storage(self, name: str) -> None:
        modal.Volume.objects.delete(name, allow_missing=True, environment_name=self._environment)

    def remove(self, name: str) -> list[str]:
        """End the machine of a job and delete its files. Return what was there."""
        removed = []
        with _clear_errors():
            # The machine first: it costs money, and GitHub gives a cancelled job only a few seconds.
            for machine in self._machines({JOB_TAG: _short_hash(name, 12)}):
                machine.terminate()
                removed.append(f"machine {machine.object_id}")
            storage = self._storage_name(name)
            if storage in self._storage_names():
                self._delete_storage(storage)
                removed.append(f"storage folder {storage}")
        return removed

    def remove_old_files(self) -> list[str]:
        """Delete files of this project's jobs that are older than a day. Return what was there."""
        with _clear_errors():
            names = self._storage_names(created_before=datetime.now(UTC) - OLD)
            for name in names:
                self._delete_storage(name)
        return [f"storage folder {name}" for name in names]

    def leftovers(self) -> list[str]:
        """List everything that exists for this project, without changing it."""
        with _clear_errors():
            machines = [f"machine {machine.object_id}, still running" for machine in self._machines()]
            return machines + [f"storage folder {name}" for name in self._storage_names()]

    def remove_all(self) -> list[str]:
        """Remove everything of this project, including running machines. Return what was there."""
        removed = []
        with _clear_errors():
            for machine in self._machines():
                machine.terminate()
                removed.append(f"machine {machine.object_id}")
            for name in self._storage_names():
                self._delete_storage(name)
                removed.append(f"storage folder {name}")
            try:
                self._app(create=False)
            except modal.exception.NotFoundError:
                return removed
        # The client library has no function for this, only the command. `-I` ignores files in the current folder.
        command = [sys.executable, "-I", "-m", "modal", "app", "stop", self.app_name, "--yes"]
        command += ["--env", self._environment] if self._environment else []
        try:
            done = subprocess.run(command, capture_output=True, timeout=120, check=False)  # noqa: S603
        except subprocess.TimeoutExpired as error:
            raise ProviderError(f"cannot remove the app {self.app_name}: no answer within 2 minutes") from error
        if done.returncode:
            raise ProviderError(f"cannot remove the app {self.app_name}: {done.stderr.decode(errors='replace')}")
        return [*removed, f"app {self.app_name}"]
