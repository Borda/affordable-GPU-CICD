"""Tests of the Modal provider with mocks made from the classes of Modal. No account and no network is used."""

import asyncio
import contextlib
import functools
import importlib
import inspect
import subprocess
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import NonCallableMagicMock, call, create_autospec

import modal
import pytest
from modal.container_process import ContainerProcess
from modal.types import FileEntry, SandboxState, SandboxStatus

from frugal_jobs.providers.base import (
    AlreadyRunningError,
    Ending,
    Gone,
    NoMachineError,
    Order,
    ProviderError,
    SetupFailedError,
)
from frugal_jobs.providers.modal import ModalMachine, ModalProvider

# Python 3.14 evaluates annotations late, which fails for those of Modal: its classes have a method called `list`.
LAZY = {}
if sys.version_info >= (3, 14):
    LAZY["annotation_format"] = importlib.import_module("annotationlib").Format.STRING

Reason = modal.types.SandboxTerminationReason
FILE, FOLDER = modal.types.FileEntryType.FILE, modal.types.FileEntryType.DIRECTORY
ORDER = Order(
    name="gpu tests 1-1",
    image="",
    python="3.12",
    setup="",
    gpus=("L4", "A10"),
    gpu_count=2,
    cpu=4,
    memory=16,
    lifetime=3720,
    start_timeout=60,
)


def _status(running: bool = False, reason: Reason | None = None, message: str | None = None) -> SandboxStatus:
    """Describe a machine in Modal's own class."""
    state = SandboxState.TERMINATED if reason else SandboxState.READY if running else SandboxState.SCHEDULED
    return SandboxStatus(
        state=state,
        state_name=state.value,
        termination_reason=reason,
        termination_reason_name=reason.value if reason else None,
        exit_code=None,
        message=message,
        since=datetime.now(UTC),
        deadline=None,
        is_running=running,
        terminated_with_error=None,
    )


def _checked(original: Callable[..., object], function: Callable[..., object], *bound: object) -> Callable[..., object]:
    """Let a function answer for one of Modal, but only to calls that fit the real signature.

    Mocks cannot check this themselves, because Modal wraps its functions.
    """
    signature = inspect.signature(original, **LAZY)

    def answer(*args: object, **kwargs: object) -> object:
        signature.bind(*bound, *args, **kwargs)
        return function(*args, **kwargs)

    return answer


def _mock_of(cls: type, **members: object) -> NonCallableMagicMock:
    """Mock an object of a class of Modal. Names that the real class does not have are refused."""
    mock = create_autospec(cls, instance=True, spec_set=True)
    for name, member in members.items():
        original = getattr(cls, name)
        if callable(original):
            getattr(mock, name).side_effect = _checked(original, member, mock)
        else:
            setattr(mock, name, member)
    return mock


def _machine(
    object_id: str = "sb-1",
    states: Sequence[SandboxStatus] = (_status(running=True),),
    exit_codes: Sequence[int | Exception] = (),
) -> NonCallableMagicMock:
    """Mock a machine with these states, whose commands print two parts and end with these codes, then with 0."""
    left, codes = list(states), list(exit_codes)

    def execute(*command: str, text: bool, **_: object) -> NonCallableMagicMock:
        assert not text
        code = codes.pop(0) if codes else 0
        if isinstance(code, Exception):
            raise code
        return _mock_of(ContainerProcess, stdout=iter([b"one ", b"two"]), wait=lambda: code)

    sandbox = _mock_of(
        modal.Sandbox,
        object_id=object_id,
        status=lambda: left.pop(0) if len(left) > 1 else left[0],
        poll=lambda: 137 if sandbox.terminate.called else None,
        terminate=lambda wait=False: 137 if wait else None,
        exec=execute,
    )
    return sandbox


@dataclass
class Workspace:
    """What exists in one Modal workspace. Everything it hands out is a mock or a data class of Modal."""

    environment: str | None = None
    apps: dict[str, str] = field(default_factory=dict)
    machines: list[NonCallableMagicMock] = field(default_factory=list)
    states: list[SandboxStatus] = field(default_factory=lambda: [_status(), _status(running=True)])
    storage: dict[str, datetime] = field(default_factory=dict)
    orders: list[dict[str, Any]] = field(default_factory=list)
    image_steps: list[object] = field(default_factory=list)
    refusals: list[Exception] = field(default_factory=list)
    build_error: Exception | None = None
    busy: bool = False
    withdrawn: int = 0

    def lookup(self, name: str, *, environment_name: str | None, create_if_missing: bool) -> NonCallableMagicMock:
        """Answer `App.lookup`."""
        assert environment_name == self.environment
        if name not in self.apps and not create_if_missing:
            raise modal.exception.NotFoundError(name)
        return _mock_of(modal.App, app_id=self.apps.setdefault(name, f"ap-{len(self.apps)}"))

    async def create(self, *command: str, **order: object) -> NonCallableMagicMock:
        """Answer `Sandbox.create`, which waits while no GPU is free."""
        if self.busy:
            try:
                await asyncio.sleep(60)
            finally:
                self.withdrawn += 1
        if self.refusals:
            raise self.refusals.pop(0)
        self.orders.append({"command": command, **order})
        self.machines.append(_machine(f"sb-{len(self.machines)}", self.states))
        return self.machines[-1]

    def list_machines(self, *, app_id: str, tags: dict[str, str] | None) -> list[NonCallableMagicMock]:
        """Answer `Sandbox.list`."""
        return [
            sandbox
            for sandbox, order in zip(self.machines, self.orders, strict=True)
            if order["app"].app_id == app_id and (tags or {}).items() <= order["tags"].items()
        ]

    def storage_folder(
        self, name: str, *, environment_name: str | None, create_if_missing: bool = False, version: int | None = None
    ) -> NonCallableMagicMock:
        """Answer `Volume.from_name`."""
        assert environment_name == self.environment
        if create_if_missing:
            assert version == 2  # only this version saves at once on request
            self.storage.setdefault(name, datetime.now(UTC))
        entries = [FileEntry("junit", FOLDER, 0, 0), FileEntry("junit/a.xml", FILE, 0, 11)]
        return _mock_of(
            modal.Volume,
            name=name,
            iterdir=lambda path, recursive: iter(entries),
            read_file=lambda path: iter([path.encode()]),
        )

    def list_storage(self, *, created_before: datetime | None, environment_name: str) -> list[NonCallableMagicMock]:
        """Answer `Volume.objects.list`."""
        assert environment_name == (self.environment or "")
        found = [name for name, made in self.storage.items() if created_before is None or made < created_before]
        return [_mock_of(modal.Volume, name=name) for name in found]

    def delete_storage(self, name: str, *, allow_missing: bool, environment_name: str | None) -> None:
        """Answer `Volume.objects.delete`."""
        assert (allow_missing, environment_name) == (True, self.environment)
        del self.storage[name]

    def image(self, source: str) -> NonCallableMagicMock:
        """Answer `Image.from_registry` with an image that notes its steps."""
        self.image_steps.append(source)

        def build(app: NonCallableMagicMock) -> None:
            if self.build_error:
                raise self.build_error

        image = _mock_of(
            modal.Image,
            object_id="im-1",
            build=build,
            run_commands=lambda command: self.image_steps.append(command) or image,
            add_local_file=lambda local, remote, copy: (
                self.image_steps.append((Path(local).read_bytes(), remote, copy)) or image
            ),
        )
        return image


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Workspace:
    """Replace every function of Modal that the provider uses. Calls must fit the real signatures."""
    fake = Workspace()

    def stand_in(owner: object, name: str, function: Callable[..., object]) -> None:
        original = getattr(owner, name)
        # Some functions of the client are bound in a way that leaves `self` in their signature.
        bound = original.args if isinstance(original, functools.partial) else ()
        monkeypatch.setattr(owner, name, _checked(original, function, *bound))

    @contextlib.contextmanager
    def enable_output() -> Iterator[None]:
        yield

    stand_in(modal.App, "lookup", fake.lookup)
    create = SimpleNamespace(aio=modal.Sandbox.create)
    stand_in(create, "aio", fake.create)
    monkeypatch.setattr(modal.Sandbox, "create", create)
    stand_in(modal.Sandbox, "list", fake.list_machines)
    stand_in(modal.Volume, "from_name", fake.storage_folder)
    stand_in(modal.Image, "from_registry", fake.image)
    stand_in(modal.Image, "from_id", lambda image_id: image_id)
    monkeypatch.setattr(modal, "enable_output", enable_output)
    objects = SimpleNamespace(list=modal.Volume.objects.list, delete=modal.Volume.objects.delete)
    stand_in(objects, "list", fake.list_storage)
    stand_in(objects, "delete", fake.delete_storage)
    monkeypatch.setattr(modal.Volume, "objects", objects)
    return fake


@pytest.fixture
def pauses() -> list[float]:
    """Collect the waiting times, without waiting."""
    return []


@pytest.fixture
def provider(fake: Workspace, pauses: list[float]) -> ModalProvider:
    """Connect a project to the workspace of the test."""
    return ModalProvider("owner/project", sleep=pauses.append, clock=lambda: sum(pauses))


class TestNames:
    """Names decide what the clean-up may touch."""

    @pytest.mark.parametrize("other", ["owner-project", "owner/project2", "Owner/project"])
    def test_similar_projects_differ(self, fake: Workspace, other: str) -> None:
        """Two projects never share an app, even when their readable names are equal."""
        assert ModalProvider(other).app_name != ModalProvider("owner/project").app_name

    def test_long_names_fit_limit_of_modal(self, fake: Workspace) -> None:
        """Modal refuses names of 64 characters and more."""
        provider = ModalProvider("o" * 50 + "/" + "p" * 100)
        provider.rent(replace(ORDER, name="ž job " * 40))
        names = [provider.app_name, fake.orders[0]["name"], *fake.storage]
        assert [name for name in names if len(name) >= 64 or not name.isascii()] == []


class TestPrepare:
    """The image, which is made before a GPU is paid."""

    def test_default_image_has_python_and_tools(self, provider: ModalProvider, fake: Workspace) -> None:
        """Without an own image, the chosen Python, Git and Make are there."""
        provider.prepare(ORDER)
        assert fake.image_steps[0] == "ghcr.io/astral-sh/uv:python3.12-bookworm-slim"
        assert "git make" in fake.image_steps[1]

    def test_own_image_is_changed_by_setup_only(self, provider: ModalProvider, fake: Workspace) -> None:
        """The commands travel as a file, so quotes and line ends in them cannot break anything."""
        provider.prepare(replace(ORDER, image="rust:1", setup="apt-get install 'x'\necho \"$HOME\""))
        assert fake.image_steps[:2] == [
            "rust:1",
            (b"apt-get install 'x'\necho \"$HOME\"\n", "/frugal-jobs-setup.sh", True),
        ]

    def test_failed_setup_is_told_apart(self, provider: ModalProvider, fake: Workspace) -> None:
        """A failing command of the project is not a problem with Modal, whose reason starts in the second line."""
        fake.build_error = modal.exception.ImageBuildError("failed with the exception:\nno space", "im-1")
        with pytest.raises(SetupFailedError, match=r"^failed with the exception: no space$"):
            provider.prepare(ORDER)

    def test_refused_key_says_what_to_check(self, provider: ModalProvider, fake: Workspace) -> None:
        """The most common mistake of a new project gets a helpful message."""
        fake.build_error = modal.exception.AuthError("token missing")
        with pytest.raises(ProviderError, match="MODAL_TOKEN_ID"):
            provider.prepare(ORDER)


class TestRent:
    """Renting a machine."""

    def test_order_has_gpus_and_limits(self, provider: ModalProvider, fake: Workspace) -> None:
        """Every kind of GPU gets the full number, and the machine ends by itself in any case."""
        provider.rent(ORDER)
        order = fake.orders[0]
        assert order["gpu"] == ["L4:2", "A10:2"]
        assert (order["cpu"], order["memory"]) == ((1.0, 4), (2048, 16384))
        assert (order["command"], order["timeout"]) == (("sleep", "3720"), 3780)

    def test_waits_while_modal_refuses(self, provider: ModalProvider, fake: Workspace, pauses: list[float]) -> None:
        """A short rush does not fail the job."""
        fake.refusals = [modal.exception.ResourceExhaustedError("busy")] * 2
        provider.rent(ORDER)
        assert pauses[:2] == [5, 10]

    def test_gives_up_when_modal_keeps_refusing(
        self, provider: ModalProvider, fake: Workspace, pauses: list[float]
    ) -> None:
        """Waiting for Modal counts as waiting for a GPU."""
        fake.refusals = [modal.exception.ResourceExhaustedError("busy")] * 100
        with pytest.raises(NoMachineError, match="busy"):
            provider.rent(ORDER)
        assert sum(pauses) < ORDER.start_timeout

    def test_order_is_withdrawn_when_no_gpu_is_free(self, fake: Workspace) -> None:
        """Modal would wait for 21 minutes, whatever `start-timeout` says."""
        fake.busy = True
        with pytest.raises(NoMachineError, match="L4 or A10"):
            ModalProvider("owner/project").rent(replace(ORDER, start_timeout=1))
        assert fake.withdrawn == 1

    def test_gives_up_when_no_gpu_is_free(self, provider: ModalProvider, fake: Workspace, pauses: list[float]) -> None:
        """After `start-timeout`, the job ends instead of waiting for an hour."""
        fake.states = [_status()]
        with pytest.raises(NoMachineError, match="L4 or A10"):
            provider.rent(ORDER)
        assert sum(pauses) == ORDER.start_timeout

    def test_reports_machine_that_never_started(self, provider: ModalProvider, fake: Workspace) -> None:
        """The reason of Modal is shown."""
        fake.states = [_status(reason=Reason.SCHEDULING_TIMEOUT, message="no capacity")]
        with pytest.raises(NoMachineError, match="no capacity"):
            provider.rent(ORDER)

    def test_name_in_use_is_another_job(self, provider: ModalProvider, fake: Workspace) -> None:
        """The caller must know this case, so that it leaves the other machine alone."""
        fake.refusals = [modal.exception.AlreadyExistsError("name")]
        with pytest.raises(AlreadyRunningError):
            provider.rent(ORDER)


class TestModalMachine:
    """Working on a machine."""

    def test_passes_on_output_and_exit_code(self) -> None:
        """Output arrives in the parts in which it was sent."""
        sandbox = _machine(exit_codes=[3])
        parts: list[bytes] = []
        assert ModalMachine(sandbox).execute(["make"], parts.append, limit=7) == 3
        assert parts == [b"one ", b"two"]
        assert sandbox.exec.call_args.kwargs["timeout"] == 7

    @pytest.mark.parametrize("end", [-1, modal.exception.ConflictError("gone"), OSError("network")])
    def test_lost_contact_gives_no_exit_code(self, end: int | Exception) -> None:
        """An unknown end is never mistaken for an exit code."""
        sandbox = _machine(exit_codes=[end])
        assert ModalMachine(sandbox).execute(["make"], lambda part: None, limit=7) is None

    @pytest.mark.parametrize(
        ("reason", "ending"),
        [
            (Reason.PREEMPTED, Ending.INTERRUPTED),
            (Reason.TIMEOUT, Ending.OUT_OF_TIME),
            (Reason.EXITED, Ending.OUT_OF_TIME),
            (Reason.MEMORY_LIMIT, Ending.OUT_OF_MEMORY),
            (Reason.PLATFORM_ERROR, Ending.OTHER),
        ],
    )
    def test_explains_end(self, reason: Reason, ending: Ending) -> None:
        """Modal's reasons become ours, and its message is kept."""
        sandbox = _machine(states=[_status(reason=reason, message="why")])
        assert ModalMachine(sandbox).gone() == Gone(ending, "why")

    def test_running_machine_is_not_gone(self) -> None:
        """No reason means that it still runs."""
        assert ModalMachine(_machine()).gone() is None

    def test_saves_files_before_end(self) -> None:
        """Files of the last seconds are saved, and the end is complete before they are read."""
        sandbox = _machine()
        ModalMachine(sandbox).give_back()
        save, end = sandbox.method_calls
        assert (save[0], save.args[-2:]) == ("exec", ("sync", "/frugal-jobs/output"))
        assert end == call.terminate(wait=True)

    def test_failed_saving_is_reported_after_end(self) -> None:
        """The machine ends in any case, because it costs money."""
        sandbox = _machine(exit_codes=[1])
        with pytest.raises(ProviderError, match="newest files"):
            ModalMachine(sandbox).give_back()
        sandbox.terminate.assert_called_once_with(wait=True)


class TestCleanUp:
    """Nothing of this project stays, and nothing else is touched."""

    @pytest.fixture
    def workspace(self, fake: Workspace, provider: ModalProvider) -> Workspace:
        """Fill the workspace with two jobs of this project, one of another and foreign storage."""
        provider.rent(ORDER)
        provider.rent(replace(ORDER, name="other job 1-1"))
        ModalProvider("owner/project-2").rent(ORDER)
        fake.storage["datasets"] = datetime.now(UTC)
        fake.storage[f"{provider.app_name}.my-own-data"] = datetime.now(UTC)
        return fake

    def test_removes_one_job(self, provider: ModalProvider, workspace: Workspace) -> None:
        """Only the machine and the files of this job go."""
        assert len(provider.remove(ORDER.name)) == 2
        assert [machine.terminate.called for machine in workspace.machines] == [True, False, False]
        assert len(workspace.storage) == 4

    def test_lost_connection_while_reading_is_clear(
        self, provider: ModalProvider, workspace: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The content is read late, but its errors are still ours, so that the job can go on."""

        def broken(path: str) -> Iterator[bytes]:
            yield b"half"
            raise modal.exception.ConnectionError("lost")

        entries = iter([FileEntry("a", FILE, 0, 4)])
        folder = _mock_of(modal.Volume, iterdir=lambda path, recursive: entries, read_file=broken)
        monkeypatch.setattr(modal.Volume, "from_name", lambda *args, **kwargs: folder)
        content = next(provider.saved_files(ORDER.name)).content
        with pytest.raises(ProviderError, match="lost"):
            list(content)

    def test_second_removal_finds_nothing(self, provider: ModalProvider, workspace: Workspace) -> None:
        """The step after a normal job can always run."""
        provider.remove(ORDER.name)
        assert provider.remove(ORDER.name) == []

    def test_lists_without_changing(self, provider: ModalProvider, workspace: Workspace) -> None:
        """Two machines and two folders belong to this project."""
        assert len(provider.leftovers()) == 4
        assert not any(machine.terminate.called for machine in workspace.machines)

    def test_old_files_go_and_new_ones_stay(self, provider: ModalProvider, workspace: Workspace) -> None:
        """Files older than a day were forgotten; newer ones may belong to a running job."""
        old = datetime.now(UTC) - timedelta(hours=25)
        first, second = [name for name in workspace.storage if name.startswith(provider.app_name + ".")][:2]
        workspace.storage.update({first: old, "datasets": old})
        assert provider.remove_old_files() == [f"storage folder {first}"]
        assert {second, "datasets"} <= workspace.storage.keys()

    def test_removes_everything_of_project(
        self, provider: ModalProvider, workspace: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Another project and data with other names survive, and the app is stopped by its exact name."""
        run = create_autospec(subprocess.run, return_value=subprocess.CompletedProcess([], 0, b"", b""))
        monkeypatch.setattr(subprocess, "run", run)
        assert len(provider.remove_all()) == 5
        assert [machine.terminate.called for machine in workspace.machines] == [True, True, False]
        assert len(workspace.storage) == 3
        assert run.call_args.args[0][1:] == ["-I", "-m", "modal", "app", "stop", provider.app_name, "--yes"]

    def test_silent_stop_of_app_is_clear(
        self, provider: ModalProvider, workspace: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A command that never answers gives a message, not a traceback."""
        silent = create_autospec(subprocess.run, side_effect=subprocess.TimeoutExpired("modal", 1))
        monkeypatch.setattr(subprocess, "run", silent)
        with pytest.raises(ProviderError, match="no answer"):
            provider.remove_all()

    def test_unused_project_has_nothing(self, provider: ModalProvider) -> None:
        """Without an app there is nothing to list or remove."""
        assert provider.leftovers() == provider.remove_all() == provider.remove("any") == []


def test_every_call_uses_chosen_environment(fake: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """The workspace refuses a call that forgets the environment."""
    monkeypatch.setenv("MODAL_ENVIRONMENT", "before")
    fake.environment = "ci"
    provider = ModalProvider("owner/project", "ci", sleep=lambda seconds: None)
    provider.prepare(ORDER)
    provider.rent(ORDER)
    provider.remove_old_files()
    assert [file.name for file in provider.saved_files(ORDER.name)] == ["junit/a.xml"]
    assert len(provider.remove(ORDER.name)) == 2
