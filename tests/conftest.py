"""Shared fixtures."""

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def machine_path(tmp_path: Path) -> str:
    """Return a `PATH` with a `setsid` command, which Linux machines have and macOS lacks."""
    if shutil.which("setsid"):
        return os.environ["PATH"]
    tools = tmp_path / "tools"
    tools.mkdir()
    code = "import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])"
    (tools / "setsid").write_text(f"#!/bin/sh\nexec {sys.executable} -c '{code}' \"$@\"\n", encoding="utf-8")
    (tools / "setsid").chmod(0o755)
    return f"{tools}{os.pathsep}{os.environ['PATH']}"


@pytest.fixture
def git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Run Git in the folder `project`, a new repository, without the personal configuration of this computer."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    project = tmp_path / "project"
    project.mkdir()

    def run(*command: str) -> None:
        subprocess.run(["git", *command], cwd=project, check=True, capture_output=True, timeout=60)  # noqa: S603, S607

    run("init", "--quiet")
    return run


@pytest.fixture
def project(git: Callable[..., None], tmp_path: Path) -> Path:
    """Create a small project with one tracked file, `data/hello.txt`."""
    folder = tmp_path / "project"
    (folder / "data").mkdir()
    (folder / "data" / "hello.txt").write_text("hello\n", encoding="utf-8")
    git("add", "data/hello.txt")
    return folder
