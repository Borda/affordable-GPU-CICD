"""CPU-only tests of the Modal runner, with a fake PyTorch and a fake remote call."""

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

pytest.importorskip("modal")

RUNNER_PATH = Path(__file__).parents[1] / ".modal" / "test_runner.py"


@pytest.fixture
def runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Load the runner with an empty temporary directory as the project."""
    monkeypatch.chdir(tmp_path)
    spec = importlib.util.spec_from_file_location("modal_runner", RUNNER_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "PROJECT_DIR", str(tmp_path))
    return module


@pytest.fixture
def fake_gpu(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Install a fake `torch` that reports a working GPU."""
    cuda = SimpleNamespace(
        is_available=lambda: True,
        get_device_name=lambda _: "Fake GPU",
        get_device_properties=lambda _: SimpleNamespace(total_memory=24e9),
    )
    result = SimpleNamespace(sum=lambda: SimpleNamespace(item=lambda: 1.0))
    torch = SimpleNamespace(__version__="0", cuda=cuda, ones=lambda *_, **__: result)
    monkeypatch.setitem(sys.modules, "torch", torch)
    return torch


def _track(*names: str) -> None:
    """Add files to a new git repository in the current directory."""
    subprocess.run(["git", "init", "-q"], check=True, timeout=30)  # noqa: S607
    subprocess.run(["git", "add", *names], check=True, timeout=30)  # noqa: S603, S607


def test_uploads_only_tracked_files(runner: ModuleType, tmp_path: Path) -> None:
    (tmp_path / "code.py").touch()
    (tmp_path / ".env").touch()
    _track("code.py")
    assert not runner._skip_upload(Path("code.py"))
    assert runner._skip_upload(Path(".env"))


def test_uploads_only_the_project_folder(runner: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A project in a subfolder is sent without the rest of the repository."""
    project = tmp_path / "examples" / "python"
    project.mkdir(parents=True)
    (project / "code.py").touch()
    (tmp_path / "other.py").touch()
    _track("other.py", "examples/python/code.py")
    monkeypatch.chdir(project)
    assert runner._tracked_files() == {Path("code.py")}
    assert not runner._skip_upload(Path("code.py"))


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks and control characters in file names")
def test_tracked_lookalike_does_not_expose_private_file(runner: ModuleType, tmp_path: Path) -> None:
    """A private file stays local if a tracked symlink points at it or a tracked name differs only in CR and LF."""
    (tmp_path / ".env").touch()
    (tmp_path / "link").symlink_to(".env")
    (tmp_path / "a\rb").touch()
    (tmp_path / "a\nb").touch()
    _track("link", "a\rb")
    assert runner._skip_upload(Path("link"))
    assert runner._skip_upload(Path("a\nb"))
    assert not runner._skip_upload(Path("a\rb"))


def test_missing_pytorch_fails_the_run(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "torch", None)
    returncode, output = runner.run_tests.local()
    assert returncode == 1
    assert "GPU check failed" in output


def test_missing_gpu_fails_the_run(runner: ModuleType, fake_gpu: SimpleNamespace) -> None:
    fake_gpu.cuda.is_available = lambda: False
    assert runner.run_tests.local()[0] == 1


def test_unusable_gpu_fails_the_run(runner: ModuleType, fake_gpu: SimpleNamespace) -> None:
    """A GPU that PyTorch lists but cannot compute on must not count as a GPU."""

    def fail(*_: object, **__: object) -> None:
        raise RuntimeError("no kernel image is available")

    fake_gpu.ones = fail
    assert runner.run_tests.local()[0] == 1


@pytest.mark.usefixtures("fake_gpu")
@pytest.mark.parametrize(
    ("pytest_args", "expected"),
    [
        pytest.param("-k passes", 0, id="pass"),
        pytest.param("-k fails", 1, id="failure"),
        pytest.param("-k nothing", 5, id="none-selected"),
    ],
)
def test_returns_pytest_exit_code(runner: ModuleType, tmp_path: Path, pytest_args: str, expected: int) -> None:
    (tmp_path / "test_x.py").write_text("def test_passes(): pass\ndef test_fails(): assert 0\n", encoding="utf-8")
    returncode, output = runner.run_tests.local("test_x.py", pytest_args)
    assert returncode == expected
    assert "Fake GPU" in output


def test_failed_remote_call_replaces_old_log(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(**_: object) -> None:
        raise ConnectionError

    monkeypatch.setattr(runner, "run_tests", SimpleNamespace(remote=fail))
    runner.LOG_FILE.parent.mkdir()
    runner.LOG_FILE.write_text("1 passed", encoding="utf-8")

    with pytest.raises(ConnectionError):
        runner.main("tests/", "-v")

    assert runner.LOG_FILE.read_text(encoding="utf-8").startswith("ERROR")


def test_interrupted_run_exits_nonzero(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    def interrupt(**_: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "run_tests", SimpleNamespace(remote=interrupt))
    with pytest.raises(SystemExit) as error:
        runner.main("tests/", "-v")
    assert error.value.code == 130


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_log_does_not_overwrite_symlink_target(runner: ModuleType, tmp_path: Path) -> None:
    private = tmp_path / "private"
    private.write_text("keep", encoding="utf-8")
    runner.LOG_FILE.parent.mkdir()
    runner.LOG_FILE.symlink_to(private)

    runner._save_log("new log")

    assert private.read_text(encoding="utf-8") == "keep"
    assert runner.LOG_FILE.read_text(encoding="utf-8") == "new log"


@pytest.mark.parametrize("interrupted_save", [1, 2])
def test_interrupted_log_save_exits_nonzero(
    runner: ModuleType, monkeypatch: pytest.MonkeyPatch, interrupted_save: int
) -> None:
    saved: list[str] = []

    def save(text: str) -> None:
        saved.append(text)
        if len(saved) == interrupted_save:
            raise KeyboardInterrupt

    monkeypatch.setattr(runner, "_save_log", save)
    monkeypatch.setattr(runner, "run_tests", SimpleNamespace(remote=lambda **_: (1, "1 failed")))
    with pytest.raises(SystemExit) as error:
        runner.main("tests/", "-v")
    assert error.value.code == 130


@pytest.mark.skipif(sys.platform == "win32", reason="needs symlinks")
def test_symlink_recreated_during_save_is_not_followed(
    runner: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    private = tmp_path / "private"
    private.write_text("keep", encoding="utf-8")
    unlink = Path.unlink

    def unlink_then_recreate(path: Path, missing_ok: bool = False) -> None:
        unlink(path, missing_ok=missing_ok)
        path.symlink_to(private)

    monkeypatch.setattr(Path, "unlink", unlink_then_recreate)
    with pytest.raises(FileExistsError):
        runner._save_log("new log")
    assert private.read_text(encoding="utf-8") == "keep"


def test_exits_with_remote_exit_code(runner: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "run_tests", SimpleNamespace(remote=lambda **_: (5, "no tests ran")))

    with pytest.raises(SystemExit) as error:
        runner.main("tests/", "-v")

    assert error.value.code == 5
    assert runner.LOG_FILE.read_text(encoding="utf-8") == "no tests ran"
