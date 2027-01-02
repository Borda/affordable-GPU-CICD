"""Tests of the Modal provider against a small stand-in for Modal. No account and no network is used."""

import asyncio
import contextlib
import functools
import importlib
import inspect
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import create_autospec

import modal
import pytest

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


def status(running: bool = False, reason: Reason | None = None, message: str | None = None) -> SimpleNamespace:
    """Describe a machine the way Modal does."""
    name = reason.value if reason else None
    return SimpleNamespace(is_running=running, termination_reason=reason, termination_reason_name=name, message=message)


@dataclass
class FakeSandbox:
    """A machine that answers as the test wants."""

    object_id: str
    app_id: str
    tags: dict[str, str]
    states: list[SimpleNamespace] = field(default_factory=lambda: [status(), status(running=True)])
    exit_codes: list[int | Exception] = field(default_factory=list)
    commands: list[tuple[str, ...]] = field(default_factory=list)
    limits: list[int] = field(default_factory=list)
    ended: bool = False

    def status(self) -> SimpleNamespace:
        """Return the next state, and keep the last one."""
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def poll(self) -> int | None:
        """Tell whether the machine ended."""
        return 137 if self.ended else None

    def terminate(self, *, wait: bool = False) -> int | None:
        """End the machine."""
        self.commands.append(("terminate", str(wait)))
        self.ended = True
        return 137 if wait else None

    def exec(self, *command: str, env: dict[str, str], text: bool, timeout: int) -> SimpleNamespace:
        """Run a command that prints two parts."""
        assert not text
        self.commands.append(command)
        self.limits.append(timeout)
        code = self.exit_codes.pop(0) if self.exit_codes else 0
        if isinstance(code, Exception):
            raise code
        return SimpleNamespace(stdout=iter([b"one ", b"two"]), wait=lambda: code)


@dataclass
class FakeModal:
    """One Modal workspace."""

    environment: str | None = None
    apps: dict[str, str] = field(default_factory=dict)
    machines: list[FakeSandbox] = field(default_factory=list)
    storage: dict[str, datetime] = field(default_factory=dict)
    orders: list[dict[str, object]] = field(default_factory=list)
    image_steps: list[object] = field(default_factory=list)
    refusals: list[Exception] = field(default_factory=list)
    build_error: Exception | None = None
    busy: bool = False
    withdrawn: int = 0

    def lookup(self, name: str, *, environment_name: str | None, create_if_missing: bool) -> SimpleNamespace:
        """Stand in for `App.lookup`."""
        assert environment_name == self.environment
        if name not in self.apps and not create_if_missing:
            raise modal.exception.NotFoundError(name)
        return SimpleNamespace(app_id=self.apps.setdefault(name, f"ap-{len(self.apps)}"))

    async def create(self, *command: str, app: SimpleNamespace, tags: dict[str, str], **order: object) -> FakeSandbox:
        """Stand in for `Sandbox.create`, which waits while no GPU is free."""
        if self.busy:
            try:
                await asyncio.sleep(60)
            finally:
                self.withdrawn += 1
        if self.refusals:
            raise self.refusals.pop(0)
        self.orders.append({"command": command, **order})
        self.machines.append(FakeSandbox(f"sb-{len(self.machines)}", app.app_id, tags))
        return self.machines[-1]

    def list_machines(self, *, app_id: str, tags: dict[str, str] | None) -> list[FakeSandbox]:
        """Stand in for `Sandbox.list`."""
        return [m for m in self.machines if m.app_id == app_id and (tags or {}).items() <= m.tags.items()]

    def storage_folder(
        self, name: str, *, environment_name: str | None, create_if_missing: bool = False, version: int | None = None
    ) -> SimpleNamespace:
        """Stand in for `Volume.from_name`."""
        assert environment_name == self.environment
        if create_if_missing:
            assert version == 2  # only this version saves at once on request
            self.storage.setdefault(name, datetime.now(UTC))
        entries = [SimpleNamespace(path="junit", type=FOLDER), SimpleNamespace(path="junit/a.xml", type=FILE)]
        return SimpleNamespace(
            name=name, iterdir=lambda path, recursive: entries, read_file=lambda path: iter([path.encode()])
        )

    def list_storage(self, *, created_before: datetime | None, environment_name: str) -> list[SimpleNamespace]:
        """Stand in for `Volume.objects.list`."""
        assert environment_name == (self.environment or "")
        found = [name for name, made in self.storage.items() if created_before is None or made < created_before]
        return [SimpleNamespace(name=name) for name in found]

    def delete_storage(self, name: str, *, allow_missing: bool, environment_name: str | None) -> None:
        """Stand in for `Volume.objects.delete`."""
        assert (allow_missing, environment_name) == (True, self.environment)
        del self.storage[name]

    def image(self, source: str) -> SimpleNamespace:
        """Stand in for an `Image`, which notes its steps."""
        self.image_steps.append(source)

        def build(app: SimpleNamespace) -> None:
            if self.build_error:
                raise self.build_error

        image = SimpleNamespace(object_id="im-1", build=build)
        image.run_commands = lambda command: self.image_steps.append(command) or image
        image.add_local_file = lambda local, remote, copy: (
            self.image_steps.append((Path(local).read_bytes(), remote, copy)) or image
        )
        return image


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeModal:
    """Replace every function of Modal that the provider uses. Calls must fit the real signatures."""
    fake = FakeModal()

    def stand_in(owner: object, name: str, function: Callable[..., object]) -> None:
        original = getattr(owner, name)
        signature = inspect.signature(original, **LAZY)
        # Some functions of the client are bound in a way that leaves `self` in their signature.
        bound = original.args if isinstance(original, functools.partial) else ()

        def checked(*args: object, **kwargs: object) -> object:
            signature.bind(*bound, *args, **kwargs)
            return function(*args, **kwargs)

        monkeypatch.setattr(owner, name, checked)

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
def provider(fake: FakeModal, pauses: list[float]) -> ModalProvider:
    """Connect a project to the stand-in."""
    return ModalProvider("owner/project", sleep=pauses.append, clock=lambda: sum(pauses))


class TestNames:
    """Names decide what the clean-up may touch."""

    @pytest.mark.parametrize("other", ["owner-project", "owner/project2", "Owner/project"])
    def test_similar_projects_differ(self, fake: FakeModal, other: str) -> None:
        """Two projects never share an app, even when their readable names are equal."""
        assert ModalProvider(other).app_name != ModalProvider("owner/project").app_name

    def test_long_names_fit_limit_of_modal(self, fake: FakeModal) -> None:
        """Modal refuses names of 64 characters and more."""
        provider = ModalProvider("o" * 50 + "/" + "p" * 100)
        provider.rent(replace(ORDER, name="ž job " * 40))
        names = [provider.app_name, fake.orders[0]["name"], *fake.storage]
        assert [name for name in names if len(name) >= 64 or not name.isascii()] == []


class TestPrepare:
    """The image, which is made before a GPU is paid."""

    def test_default_image_has_python_and_tools(self, provider: ModalProvider, fake: FakeModal) -> None:
        """Without an own image, the chosen Python, Git and Make are there."""
        provider.prepare(ORDER)
        assert fake.image_steps[0] == "ghcr.io/astral-sh/uv:python3.12-bookworm-slim"
        assert "git make" in fake.image_steps[1]

    def test_own_image_is_changed_by_setup_only(self, provider: ModalProvider, fake: FakeModal) -> None:
        """The commands travel as a file, so quotes and line ends in them cannot break anything."""
        provider.prepare(replace(ORDER, image="rust:1", setup="apt-get install 'x'\necho \"$HOME\""))
        assert fake.image_steps[:2] == [
            "rust:1",
            (b"apt-get install 'x'\necho \"$HOME\"\n", "/frugal-jobs-setup.sh", True),
        ]

    def test_failed_setup_is_told_apart(self, provider: ModalProvider, fake: FakeModal) -> None:
        """A failing command of the project is not a problem with Modal, whose reason starts in the second line."""
        fake.build_error = modal.exception.ImageBuildError("failed with the exception:\nno space", "im-1")
        with pytest.raises(SetupFailedError, match=r"^failed with the exception: no space$"):
            provider.prepare(ORDER)

    def test_refused_key_says_what_to_check(self, provider: ModalProvider, fake: FakeModal) -> None:
        """The most common mistake of a new project gets a helpful message."""
        fake.build_error = modal.exception.AuthError("token missing")
        with pytest.raises(ProviderError, match="MODAL_TOKEN_ID"):
            provider.prepare(ORDER)


class TestRent:
    """Renting a machine."""

    def test_order_has_gpus_and_limits(self, provider: ModalProvider, fake: FakeModal) -> None:
        """Every kind of GPU gets the full number, and the machine ends by itself in any case."""
        provider.rent(ORDER)
        order = fake.orders[0]
        assert order["gpu"] == ["L4:2", "A10:2"]
        assert (order["cpu"], order["memory"]) == ((1.0, 4), (2048, 16384))
        assert (order["command"], order["timeout"]) == (("sleep", "3720"), 3780)

    def test_waits_while_modal_refuses(self, provider: ModalProvider, fake: FakeModal, pauses: list[float]) -> None:
        """A short rush does not fail the job."""
        fake.refusals = [modal.exception.ResourceExhaustedError("busy")] * 2
        provider.rent(ORDER)
        assert pauses[:2] == [5, 10]

    def test_gives_up_when_modal_keeps_refusing(
        self, provider: ModalProvider, fake: FakeModal, pauses: list[float]
    ) -> None:
        """Waiting for Modal counts as waiting for a GPU."""
        fake.refusals = [modal.exception.ResourceExhaustedError("busy")] * 100
        with pytest.raises(NoMachineError, match="busy"):
            provider.rent(ORDER)
        assert sum(pauses) < ORDER.start_timeout

    def test_order_is_withdrawn_when_no_gpu_is_free(self, fake: FakeModal) -> None:
        """Modal would wait for 21 minutes, whatever `start-timeout` says."""
        fake.busy = True
        with pytest.raises(NoMachineError, match="L4 or A10"):
            ModalProvider("owner/project").rent(replace(ORDER, start_timeout=1))
        assert fake.withdrawn == 1

    def test_gives_up_when_no_gpu_is_free(
        self, provider: ModalProvider, monkeypatch: pytest.MonkeyPatch, pauses: list[float]
    ) -> None:
        """After `start-timeout`, the job ends instead of waiting for an hour."""
        monkeypatch.setattr(FakeSandbox, "status", lambda self: status())
        with pytest.raises(NoMachineError, match="L4 or A10"):
            provider.rent(ORDER)
        assert sum(pauses) == ORDER.start_timeout

    def test_reports_machine_that_never_started(self, provider: ModalProvider, monkeypatch: pytest.MonkeyPatch) -> None:
        """The reason of Modal is shown."""
        ended = status(reason=Reason.SCHEDULING_TIMEOUT, message="no capacity")
        monkeypatch.setattr(FakeSandbox, "status", lambda self: ended)
        with pytest.raises(NoMachineError, match="no capacity"):
            provider.rent(ORDER)

    def test_name_in_use_is_another_job(self, provider: ModalProvider, fake: FakeModal) -> None:
        """The caller must know this case, so that it leaves the other machine alone."""
        fake.refusals = [modal.exception.AlreadyExistsError("name")]
        with pytest.raises(AlreadyRunningError):
            provider.rent(ORDER)


class TestModalMachine:
    """Working on a machine."""

    @pytest.fixture
    def sandbox(self) -> FakeSandbox:
        """Create a running machine."""
        return FakeSandbox("sb-1", "ap-1", {}, states=[status(running=True)])

    def test_passes_on_output_and_exit_code(self, sandbox: FakeSandbox) -> None:
        """Output arrives in the parts in which it was sent."""
        sandbox.exit_codes = [3]
        parts: list[bytes] = []
        assert ModalMachine(sandbox).execute(["make"], parts.append, limit=7) == 3
        assert parts == [b"one ", b"two"]
        assert sandbox.limits == [7]

    @pytest.mark.parametrize("end", [-1, modal.exception.ConflictError("gone"), OSError("network")])
    def test_lost_contact_gives_no_exit_code(self, sandbox: FakeSandbox, end: int | Exception) -> None:
        """An unknown end is never mistaken for an exit code."""
        sandbox.exit_codes = [end]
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
    def test_explains_end(self, sandbox: FakeSandbox, reason: Reason, ending: Ending) -> None:
        """Modal's reasons become ours, and its message is kept."""
        sandbox.states = [status(reason=reason, message="why")]
        assert ModalMachine(sandbox).gone() == Gone(ending, "why")

    def test_running_machine_is_not_gone(self, sandbox: FakeSandbox) -> None:
        """No reason means that it still runs."""
        assert ModalMachine(sandbox).gone() is None

    def test_saves_files_before_end(self, sandbox: FakeSandbox) -> None:
        """Files of the last seconds are saved, and the end is complete before they are read."""
        ModalMachine(sandbox).give_back()
        assert sandbox.commands[0][-2:] == ("sync", "/frugal-jobs/output")
        assert sandbox.commands[1] == ("terminate", "True")

    def test_failed_saving_is_reported_after_end(self, sandbox: FakeSandbox) -> None:
        """The machine ends in any case, because it costs money."""
        sandbox.exit_codes = [1]
        with pytest.raises(ProviderError, match="newest files"):
            ModalMachine(sandbox).give_back()
        assert sandbox.ended


class TestCleanUp:
    """Nothing of this project stays, and nothing else is touched."""

    @pytest.fixture
    def workspace(self, fake: FakeModal, provider: ModalProvider) -> FakeModal:
        """Fill the workspace with two jobs of this project, one of another and foreign storage."""
        provider.rent(ORDER)
        provider.rent(replace(ORDER, name="other job 1-1"))
        ModalProvider("owner/project-2").rent(ORDER)
        fake.storage["datasets"] = datetime.now(UTC)
        fake.storage[f"{provider.app_name}.my-own-data"] = datetime.now(UTC)
        return fake

    def test_removes_one_job(self, provider: ModalProvider, workspace: FakeModal) -> None:
        """Only the machine and the files of this job go."""
        assert len(provider.remove(ORDER.name)) == 2
        assert [machine.ended for machine in workspace.machines] == [True, False, False]
        assert len(workspace.storage) == 4

    def test_lost_connection_while_reading_is_clear(
        self, provider: ModalProvider, workspace: FakeModal, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The content is read late, but its errors are still ours, so that the job can go on."""

        def broken(path: str) -> Iterator[bytes]:
            yield b"half"
            raise modal.exception.ConnectionError("lost")

        entry = SimpleNamespace(path="a", type=FILE)
        folder = SimpleNamespace(iterdir=lambda path, recursive: [entry], read_file=broken)
        monkeypatch.setattr(modal.Volume, "from_name", lambda *args, **kwargs: folder)
        content = next(provider.saved_files(ORDER.name)).content
        with pytest.raises(ProviderError, match="lost"):
            list(content)

    def test_second_removal_finds_nothing(self, provider: ModalProvider, workspace: FakeModal) -> None:
        """The step after a normal job can always run."""
        provider.remove(ORDER.name)
        assert provider.remove(ORDER.name) == []

    def test_lists_without_changing(self, provider: ModalProvider, workspace: FakeModal) -> None:
        """Two machines and two folders belong to this project."""
        assert len(provider.leftovers()) == 4
        assert not any(machine.ended for machine in workspace.machines)

    def test_old_files_go_and_new_ones_stay(self, provider: ModalProvider, workspace: FakeModal) -> None:
        """Files older than a day were forgotten; newer ones may belong to a running job."""
        old = datetime.now(UTC) - timedelta(hours=25)
        first, second = [name for name in workspace.storage if name.startswith(provider.app_name + ".")][:2]
        workspace.storage.update({first: old, "datasets": old})
        assert provider.remove_old_files() == [f"storage folder {first}"]
        assert {second, "datasets"} <= workspace.storage.keys()

    def test_removes_everything_of_project(
        self, provider: ModalProvider, workspace: FakeModal, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Another project and data with other names survive, and the app is stopped by its exact name."""
        commands = []

        def run(command: list[str], **_: object) -> SimpleNamespace:
            commands.append(command)
            return SimpleNamespace(returncode=0, stderr=b"")

        monkeypatch.setattr(subprocess, "run", run)
        assert len(provider.remove_all()) == 5
        assert [machine.ended for machine in workspace.machines] == [True, True, False]
        assert len(workspace.storage) == 3
        assert commands[0][1:] == ["-I", "-m", "modal", "app", "stop", provider.app_name, "--yes"]

    def test_silent_stop_of_app_is_clear(
        self, provider: ModalProvider, workspace: FakeModal, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A command that never answers gives a message, not a traceback."""
        silent = create_autospec(subprocess.run, side_effect=subprocess.TimeoutExpired("modal", 1))
        monkeypatch.setattr(subprocess, "run", silent)
        with pytest.raises(ProviderError, match="no answer"):
            provider.remove_all()

    def test_unused_project_has_nothing(self, provider: ModalProvider) -> None:
        """Without an app there is nothing to list or remove."""
        assert provider.leftovers() == provider.remove_all() == provider.remove("any") == []


def test_every_call_uses_chosen_environment(fake: FakeModal, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in refuses a call that forgets the environment."""
    monkeypatch.setenv("MODAL_ENVIRONMENT", "before")
    fake.environment = "ci"
    provider = ModalProvider("owner/project", "ci", sleep=lambda seconds: None)
    provider.prepare(ORDER)
    provider.rent(ORDER)
    provider.remove_old_files()
    assert [file.name for file in provider.saved_files(ORDER.name)] == ["junit/a.xml"]
    assert len(provider.remove(ORDER.name)) == 2
