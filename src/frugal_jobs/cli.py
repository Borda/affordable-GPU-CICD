"""The command `frugal-jobs`."""

import argparse
import contextlib
import os
import re
import secrets
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import fields
from pathlib import Path
from typing import TextIO, cast

from frugal_jobs import __version__
from frugal_jobs.files import FilesError
from frugal_jobs.job import Job, run_job
from frugal_jobs.log import Log, without_github_commands
from frugal_jobs.providers.base import Provider, ProviderError
from frugal_jobs.settings import SettingError, Settings

#: Exit codes: 1 means the job did not pass, 2 that it could not be started as asked.
FAILED, WRONG_USE, CANCELLED = 1, 2, 130

_HELP = {
    "run": "commands to run; the job passes if they succeed",
    "name": "name of the job, unique within one workflow run",
    "install": "commands that install the project, before `run`",
    "setup": "commands that prepare the image as root; kept between runs while they stay the same",
    "image": "public Docker image to use instead of the default one with Python and uv",
    "python": "Python version of the default image",
    "gpu": "kinds of GPU, separated by commas, in order of preference",
    "gpu_count": "number of GPUs",
    "cpu": "most CPU cores that the job may use",
    "memory": "most memory that the job may use, in GB",
    "timeout": "minutes for `install` and `run` together",
    "start_timeout": "minutes to wait for a GPU",
    "args": "extra text for the commands, available as $FRUGAL_JOBS_ARGS",
    "modal_environment": "environment of the Modal workspace; empty for its default",
}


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


def _parser() -> argparse.ArgumentParser:
    """Describe the command line. The defaults come from `Settings`."""
    parser = argparse.ArgumentParser(
        prog="frugal-jobs", description="Run CI jobs on affordable rented machines.", allow_abbrev=False
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--project-dir", type=Path, default=Path(), help="folder of the project")
    shared.add_argument("--run-id", default="", help="name of this run; on GitHub the number of the run")

    run = commands.add_parser("run", parents=[shared], allow_abbrev=False, help="run one job on a rented machine")
    for field in fields(Settings):
        option = f"--{field.name.replace('_', '-')}"
        if field.name == "run":
            run.add_argument(option, required=True, help=_HELP[field.name])
        else:
            kind = type(field.default)
            run.add_argument(option, type=kind, default=field.default, help=f"{_HELP[field.name]} (%(default)r)")
    run.add_argument("--output", type=Path, default=Path("frugal-jobs-output"), help="new folder for log and files")

    # No short forms: `--a` must not remove everything.
    clean_up = commands.add_parser(
        "clean-up", parents=[shared], allow_abbrev=False, help="list or remove what this project left behind"
    )
    clean_up.add_argument("--modal-environment", default="", help=_HELP["modal_environment"])
    what = clean_up.add_mutually_exclusive_group()
    what.add_argument("--name", default="", help="remove the machine and files of this job; needs --run-id or GitHub")
    what.add_argument("--all", action="store_true", help="remove everything of this project, also running jobs")
    return parser


def _provider(arguments: argparse.Namespace) -> Provider:
    """Connect to the provider. Imported late, because the import is slow and not needed for `--help`."""
    from frugal_jobs.providers.modal import ModalProvider

    return ModalProvider(project_name(arguments.project_dir, os.environ), arguments.modal_environment)


def _run(arguments: argparse.Namespace) -> int:
    """Run one job, with its log on the screen and in a file."""
    settings = Settings(**{field.name: getattr(arguments, field.name) for field in fields(Settings)})
    if arguments.output.exists():
        raise SettingError(f"output: {str(arguments.output)!r} already exists. Expected a new folder.")
    run_id = arguments.run_id or default_run_id(os.environ)
    job = Job(
        settings=settings,
        name=job_name(settings.name, run_id),
        project=arguments.project_dir.resolve(),
        output=arguments.output / "files",
        commit=_git(arguments.project_dir, "rev-parse", "HEAD"),
    )
    provider = _provider(arguments)
    try:
        arguments.output.mkdir(parents=True)
    except OSError as error:
        raise SettingError(f"output: cannot create {str(arguments.output)!r}: {error.strerror}") from error
    screen = sys.stdout
    # When GitHub asks this program to end, the machine must be removed first.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    with (arguments.output / "log.txt").open("w", encoding="utf-8") as file:
        log = Log(screen, file)
        # One stream for everything, because the client of the provider prints, too.
        with (
            without_github_commands(screen, bool(os.environ.get("GITHUB_ACTIONS"))),
            contextlib.redirect_stdout(cast(TextIO, log)),
        ):
            log.say(f"Job {settings.name!r}, run {run_id!r}.")
            try:
                result = run_job(job, provider, log)
            finally:
                log.finish_line()
            log.say(str(result))
    return 0 if result.passed else FAILED


def _clean_up(arguments: argparse.Namespace) -> int:
    """List or remove what is left of this project."""
    if arguments.name and not arguments.run_id and not os.environ.get("GITHUB_RUN_ID"):
        raise SettingError("run-id: needed together with --name. The first line of the job's log shows it.")
    provider = _provider(arguments)
    if arguments.all:
        found = [f"Removed {item}." for item in provider.remove_all()]
    elif arguments.name:
        run_id = arguments.run_id or default_run_id(os.environ)
        found = [f"Removed {item}." for item in provider.remove(job_name(arguments.name, run_id))]
    else:
        found = [f"Found {item}." for item in provider.leftovers()]
    print("\n".join(found or ["Nothing is left."]))
    return 0


def main(arguments: Sequence[str] | None = None) -> int:
    """Run the command and return its exit code.

    Examples:
        >>> main(["run", "--run", "pytest", "--gpu-count", "0"])
        2
    """
    parsed = _parser().parse_args(arguments)
    try:
        return {"run": _run, "clean-up": _clean_up}[parsed.command](parsed)
    except (SettingError, FilesError, ProviderError) as error:
        print(f"frugal-jobs: {error}", file=sys.stderr)
        return WRONG_USE
    except KeyboardInterrupt:
        print("frugal-jobs: cancelled", file=sys.stderr)
        return CANCELLED
