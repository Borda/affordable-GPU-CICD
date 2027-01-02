"""The command `frugal-jobs`."""

import contextlib
import os
import re
import secrets
import signal
import subprocess
import sys
from argparse import Action
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TextIO, cast

from jsonargparse import ArgumentParser, auto_cli
from rich.console import Console
from rich.text import Text

from frugal_jobs import __version__
from frugal_jobs.files import FilesError
from frugal_jobs.job import Job, run_job
from frugal_jobs.log import Log, without_github_commands
from frugal_jobs.providers.base import Provider, ProviderError
from frugal_jobs.settings import NotBlank, SettingError, Settings

#: Exit codes: 1 means the job did not pass, 2 that it could not be started as asked.
FAILED, WRONG_USE, CANCELLED = 1, 2, 130


def _git(project: Path, *command: str) -> str:
    """Return the answer of Git, or nothing if it has none."""
    try:
        done = subprocess.run(  # noqa: S603
            ["git", *command],  # noqa: S607
            cwd=project,
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.decode(errors="replace").strip() if done.returncode == 0 else ""


def project_name(project: Path, env: Mapping[str, str]) -> str:
    """Name the project as `owner/repository`, the same way on GitHub and on a developer's computer.

    Examples:
        >>> project_name(Path(), {"GITHUB_REPOSITORY": "Some-Owner/project"})
        'some-owner/project'
    """
    if env.get("GITHUB_REPOSITORY"):
        return env["GITHUB_REPOSITORY"].lower()
    address = _git(project, "remote", "get-url", "origin").rstrip("/").removesuffix(".git")
    found = re.search(r"[^/:]+/[^/]+$", address)
    # Without an address, the whole path keeps two folders with the same name apart.
    return (found.group() if found else str(project.resolve())).lower()


def job_name(name: str, run_id: str) -> str:
    """Name one job of one run.

    Examples:
        >>> job_name("gpu-tests", "123-1")
        'gpu-tests 123-1'
    """
    return f"{name} {run_id}"


def default_run_id(env: Mapping[str, str]) -> str:
    """Name this run: on GitHub its number and attempt, elsewhere something random.

    Examples:
        >>> default_run_id({"GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "2"})
        '123-2'
    """
    if env.get("GITHUB_RUN_ID"):
        return f"{env['GITHUB_RUN_ID']}-{env.get('GITHUB_RUN_ATTEMPT', '1')}"
    return f"local-{secrets.token_hex(4)}"


class _Parser(ArgumentParser):
    """Spells options with dashes, like the inputs of a workflow."""

    def add_argument(self, *names: str, **options: Any) -> Action:  # noqa: ANN401 - passed on unchanged
        """Add an option."""
        return super().add_argument(*(name.replace("_", "-") for name in names), **options)


def _provider(project_dir: Path, modal_environment: str) -> Provider:
    """Connect to the provider. Imported late, because the import is slow and not needed for `--help`."""
    try:
        from frugal_jobs.providers.modal import ModalProvider
    except ModuleNotFoundError as error:
        if error.name != "modal":
            raise
        raise ProviderError("the package for Modal is missing. Install `frugal-jobs[modal]`.") from error
    return ModalProvider(project_name(project_dir, os.environ), modal_environment)


def run(
    *,
    output: Path = Path("frugal-jobs-output"),
    project_dir: Path = Path(),
    run_id: str = "",
    **settings: Any,  # noqa: ANN401 - the command line takes the options and their types from `Settings`
) -> int:
    """Run one job on a rented machine.

    Args:
        output: new folder for log and files
        project_dir: folder of the project
        run_id: name of this run; on GitHub the number of the run
        settings: what to run and where
    """
    chosen = Settings(**settings)
    if output.exists():
        raise SettingError(f"output: {str(output)!r} already exists. Expected a new folder.")
    run_id = run_id or default_run_id(os.environ)
    job = Job(
        settings=chosen,
        name=job_name(chosen.name, run_id),
        project=project_dir.resolve(),
        output=output / "files",
        commit=_git(project_dir, "rev-parse", "HEAD"),
    )
    provider = _provider(project_dir, chosen.modal_environment)
    try:
        output.mkdir(parents=True)
    except OSError as error:
        raise SettingError(f"output: cannot create {str(output)!r}: {error.strerror}") from error
    screen = sys.stdout
    # When GitHub asks this program to end, the machine must be removed first.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with (output / "log.txt").open("w", encoding="utf-8") as file:
        log = Log(screen, file)
        # One stream for everything, because the client of the provider prints, too.
        with (
            without_github_commands(screen, bool(os.environ.get("GITHUB_ACTIONS"))),
            contextlib.redirect_stdout(cast(TextIO, log)),
        ):
            log.say(f"Job {chosen.name!r}, run {run_id!r}.")
            try:
                result = run_job(job, provider, log)
            finally:
                log.finish_line()
            log.say(str(result), style="bold green" if result.passed else "bold red")
    return 0 if result.passed else FAILED


def _show(word: str, items: list[str]) -> int:
    """Print what was found or removed."""
    print("\n".join(f"{word} {item}." for item in items) or "Nothing is left.")
    return 0


def list_leftovers(*, project_dir: Path = Path(), modal_environment: str = "") -> int:
    """List what this project left behind, without changing it.

    Args:
        project_dir: folder of the project
        modal_environment: environment of the Modal workspace; empty for its default
    """
    return _show("Found", _provider(project_dir, modal_environment).leftovers())


def remove(*, name: NotBlank, run_id: str = "", project_dir: Path = Path(), modal_environment: str = "") -> int:
    """Remove the machine and files of one job.

    Args:
        name: name of the job
        run_id: name of its run, needed outside GitHub; the first line of the job's log shows it
        project_dir: folder of the project
        modal_environment: environment of the Modal workspace; empty for its default
    """
    if not run_id and not os.environ.get("GITHUB_RUN_ID"):
        raise SettingError("run-id: needed outside GitHub. The first line of the job's log shows it.")
    job = job_name(name, run_id or default_run_id(os.environ))
    return _show("Removed", _provider(project_dir, modal_environment).remove(job))


def remove_all(*, project_dir: Path = Path(), modal_environment: str = "") -> int:
    """Remove everything of this project, also running jobs.

    Args:
        project_dir: folder of the project
        modal_environment: environment of the Modal workspace; empty for its default
    """
    return _show("Removed", _provider(project_dir, modal_environment).remove_all())


def main(arguments: list[str] | None = None) -> int:
    """Run the command and return its exit code.

    Examples:
        >>> main(["run", "--run", "pytest", "--timeout", "350"])
        2
    """
    try:
        return auto_cli(
            {"run": run, "list": list_leftovers, "remove": remove, "remove-all": remove_all},
            args=arguments,
            as_positional=False,
            parser_class=_Parser,
            prog="frugal-jobs",
            description="Run CI jobs on affordable rented machines.",
            version=__version__,
        )
    except (SettingError, FilesError, ProviderError) as error:
        Console(stderr=True).print(Text(f"frugal-jobs: {error}", style="red"), soft_wrap=True)
        return WRONG_USE
    except KeyboardInterrupt:
        print("frugal-jobs: cancelled", file=sys.stderr)
        return CANCELLED
