"""Run the project's pytest suite on a Modal GPU.

Usage, from the repository root:
    modal run .modal/test_runner.py
    MODAL_GPU=A100 modal run .modal/test_runner.py --test-path tests/ --pytest-args "-v -k power"
"""

import os
import shlex
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import modal

GPU_TYPE = os.environ.get("MODAL_GPU", "L4")
PROJECT_DIR = "/root/project"
LOG_FILE = Path("test-outputs/pytest-output.log")

app = modal.App("ci-gpu-tests")


@lru_cache(maxsize=1)
def _tracked_files() -> frozenset[Path]:
    """List the files git tracks below the current directory."""
    command = ["git", "ls-files", "-z"]
    listing = subprocess.run(command, check=True, capture_output=True, timeout=60).stdout  # noqa: S603
    # Split as bytes: text mode would turn a carriage return in a name into a newline.
    return frozenset(Path(os.fsdecode(name)) for name in listing.split(b"\0") if name)


def _skip_upload(path: Path) -> bool:
    """Upload only files that git tracks, and no symlinks, which could point at a private file such as `.env`."""
    return path not in _tracked_files() or path.resolve() != Path.cwd().resolve() / path


image = (
    modal.Image.from_registry(
        "nvcr.io/nvidia/pytorch:25.01-py3",  # Python 3.12, PyTorch 2.6 (pre-release), CUDA 12.8
        # Install into the image's own Python, the one that has PyTorch, even if the OS marks it as managed.
        setup_dockerfile_commands=["ENV PIP_BREAK_SYSTEM_PACKAGES=1 UV_BREAK_SYSTEM_PACKAGES=1"],
    )
    .apt_install("git")
    .pip_install("uv")
    # copy=True makes the files available to the build commands below.
    .add_local_dir(".", remote_path=PROJECT_DIR, copy=True, ignore=_skip_upload)
    .workdir(PROJECT_DIR)
    .run_commands("uv pip install -e . --group tests --system")
)


def _check_gpu() -> str:
    """Describe the GPU, or raise if PyTorch is missing or cannot use one."""
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("PyTorch is installed but cannot use a GPU.")
    torch.ones(1, device="cuda").sum().item()  # a listed GPU can still be unsupported, so compute on it
    memory = torch.cuda.get_device_properties(0).total_memory / 1e9
    return f"GPU: {torch.cuda.get_device_name(0)} ({memory:.1f} GB), PyTorch {torch.__version__}\n"


@app.function(image=image, gpu=GPU_TYPE, timeout=3600)
def run_tests(test_path: str = "tests/", pytest_args: str = "-v") -> tuple[int, str]:
    """Run pytest in the container and return its exit code and output."""
    try:
        gpu_info = _check_gpu()
    except Exception as error:  # a CUDA setup can fail in many ways; every one of them must fail the run
        message = f"ERROR: GPU check failed: {error!r}\n"
        print(message)
        return 1, message
    print(gpu_info)

    command = [sys.executable, "-m", "pytest", test_path, *shlex.split(pytest_args), "--color=no"]
    process = subprocess.Popen(  # noqa: S603
        command,
        cwd=PROJECT_DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    output = [gpu_info]
    for line in process.stdout or ():
        print(line, end="")
        output.append(line)
    return process.wait(), "".join(output)


def _save_log(text: str) -> None:
    """Replace the log without following a symlink, which could point at another file of the user."""
    if LOG_FILE.parent.is_symlink():
        sys.exit(f"{LOG_FILE.parent} must not be a symlink.")
    LOG_FILE.parent.mkdir(exist_ok=True)
    LOG_FILE.unlink(missing_ok=True)
    # Mode "x" creates the file or fails, so a symlink that reappears here is not followed either.
    with LOG_FILE.open("x", encoding="utf-8") as file:
        file.write(text)


@app.local_entrypoint()
def main(test_path: str = "tests/", pytest_args: str = "-v") -> None:
    """Start the remote run, save its log and exit with pytest's exit code."""
    try:
        # Replaced below. It stays if the remote call raises, so a log from an earlier run is never reported.
        _save_log("ERROR: the Modal run did not finish, so it returned no test output.\n")
        returncode, output = run_tests.remote(test_path=test_path, pytest_args=pytest_args)
        _save_log(output)
        print(f"Exit code {returncode}, log saved to {LOG_FILE}")
        if returncode:
            sys.exit(returncode)
    except KeyboardInterrupt:
        sys.exit(130)  # Modal would end with a success code
