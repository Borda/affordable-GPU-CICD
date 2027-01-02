"""Tests of the command `frugal-jobs`, without a provider."""

import signal
from argparse import Namespace
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import create_autospec

import pytest

from frugal_jobs import cli
from frugal_jobs.job import Job, Outcome, Result
from frugal_jobs.log import Log
from frugal_jobs.providers.base import Provider, ProviderError


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> Provider:
    """Replace the provider, and forget that the tests may run on GitHub."""
    for name in ("GITHUB_ACTIONS", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(name, raising=False)
    provider = create_autospec(Provider, instance=True)
    monkeypatch.setattr(cli, "_provider", create_autospec(cli._provider, return_value=provider))
    return provider


@pytest.fixture
def jobs(monkeypatch: pytest.MonkeyPatch, provider: Provider) -> Iterator[list[Job]]:
    """Collect the jobs instead of running them. They print a line, as the client of a provider does."""
    jobs: list[Job] = []

    def run_job(job: Job, provider: Provider, log: Log) -> Result:
        jobs.append(job)
        print("::error::printed by the job")
        return Result(Outcome.RUN_FAILED if job.settings.run == "false" else Outcome.PASSED)

    monkeypatch.setattr(cli, "run_job", run_job)
    before = signal.getsignal(signal.SIGTERM)
    yield jobs
    signal.signal(signal.SIGTERM, before)


class TestRun:
    """`frugal-jobs run`."""

    def test_passes_settings_on(self, jobs: list[Job], project: Path, tmp_path: Path) -> None:
        """Options with dashes become settings."""
        options = ["--run", "pytest", "--gpu-count", "2", "--run-id", "7-1", "--name", "gpu"]
        code = cli.main(["run", *options, "--project-dir", str(project), "--output", str(tmp_path / "out")])
        assert (code, jobs[0].settings.gpu_count, jobs[0].name, jobs[0].project) == (0, 2, "gpu 7-1", project)

    @pytest.mark.parametrize(("command", "code"), [("true", 0), ("false", 1)])
    def test_exit_code_follows_result(self, jobs: list[Job], tmp_path: Path, command: str, code: int) -> None:
        """GitHub shows a failed job as failed."""
        assert cli.main(["run", "--run", command, "--output", str(tmp_path / "out")]) == code

    def test_log_is_kept_and_harmless_on_github(
        self,
        jobs: list[Job],
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """Printed lines reach the file and the screen, where GitHub commands in them are switched off."""
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        cli.main(["run", "--run", "true", "--output", str(tmp_path / "out")])
        log = (tmp_path / "out" / "log.txt").read_text(encoding="utf-8")
        screen = capsys.readouterr().out
        assert "printed by the job" in log
        assert log.endswith("Passed.\n")
        assert screen.startswith("\n::stop-commands::")
        assert "stop-commands" not in log

    def test_accepts_part_of_cpu(self, jobs: list[Job], tmp_path: Path) -> None:
        """Cores and memory do not have to be whole numbers."""
        cli.main(["run", "--run", "true", "--cpu", "0.5", "--memory", "1.5", "--output", str(tmp_path / "out")])
        assert (jobs[0].settings.cpu, jobs[0].settings.memory) == (0.5, 1.5)

    def test_refuses_output_below_file(
        self, jobs: list[Job], tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A mistake in the path gives a message, not a traceback."""
        (tmp_path / "file").touch()
        assert cli.main(["run", "--run", "true", "--output", str(tmp_path / "file" / "out")]) == 2
        assert "cannot create" in capsys.readouterr().err

    def test_refuses_existing_output(self, jobs: list[Job], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        """Results of an earlier job are not overwritten."""
        assert cli.main(["run", "--run", "true", "--output", str(tmp_path)]) == 2
        assert "already exists" in capsys.readouterr().err
        assert jobs == []


class TestCleanUp:
    """`frugal-jobs clean-up`."""

    def test_only_lists_by_default(self, provider: Provider, capsys: pytest.CaptureFixture[str]) -> None:
        """Without an option nothing is removed."""
        provider.leftovers.return_value = ["machine sb-1"]
        assert cli.main(["clean-up"]) == 0
        assert capsys.readouterr().out == "Found machine sb-1.\n"
        assert [call[0] for call in provider.method_calls] == ["leftovers"]

    def test_finds_job_of_same_github_run(self, provider: Provider, monkeypatch: pytest.MonkeyPatch) -> None:
        """A later step of the same run needs only the name of the job."""
        monkeypatch.setenv("GITHUB_RUN_ID", "55")
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "3")
        provider.remove.return_value = []
        cli.main(["clean-up", "--name", "gpu"])
        provider.remove.assert_called_once_with("gpu 55-3")

    def test_job_without_run_is_refused(self, provider: Provider, capsys: pytest.CaptureFixture[str]) -> None:
        """Elsewhere a guess would silently find nothing."""
        assert cli.main(["clean-up", "--name", "gpu"]) == 2
        assert "run-id" in capsys.readouterr().err

    def test_shortened_option_is_refused(self, provider: Provider) -> None:
        """`--a` must not remove everything."""
        with pytest.raises(SystemExit, match="2"):
            cli.main(["clean-up", "--a"])
        provider.remove_all.assert_not_called()

    def test_error_of_provider_is_one_line(self, provider: Provider, capsys: pytest.CaptureFixture[str]) -> None:
        """A wrong key gives a message, not a traceback."""
        provider.remove_all.side_effect = ProviderError("wrong key")
        assert cli.main(["clean-up", "--all"]) == 2
        assert capsys.readouterr().err == "frugal-jobs: wrong key\n"


@pytest.mark.parametrize(
    "address",
    [
        "git@github.com:Some-Owner/Project.git",
        "https://github.com/some-owner/project",
        "https://user:key@github.com/some-owner/project.git/",
    ],
)
def test_project_has_same_name_everywhere(git: Callable[..., None], project: Path, address: str) -> None:
    """Clean-up on a developer's computer finds what a run on GitHub left behind."""
    git("remote", "add", "origin", address)
    assert cli.project_name(project, {}) == cli.project_name(project, {"GITHUB_REPOSITORY": "Some-Owner/Project"})


def test_folders_without_address_are_different_projects(tmp_path: Path) -> None:
    """Otherwise `clean-up --all` in one `demo` would remove the machines of the other."""
    names = {cli.project_name(tmp_path / parent / "demo", {}) for parent in ("a", "b")}
    assert len(names) == 2


def test_connects_to_chosen_environment() -> None:
    """The real connection is made with the name of the project, and needs no network yet."""
    provider = cli._provider(Namespace(project_dir=Path(), modal_environment=""))
    assert provider.app_name.startswith("frugal-jobs-")
