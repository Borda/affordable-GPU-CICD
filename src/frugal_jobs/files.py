"""Which files are sent to the rented machine, and which ones may come back."""

import io
import os
import subprocess
import tarfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

#: Limits for files from the machine, which could otherwise fill the disk of the GitHub machine.
MAX_FILES = 10_000
MAX_BYTES = 2_000_000_000


class FilesError(Exception):
    """The project cannot be sent."""


@dataclass(frozen=True)
class SavedFile:
    """A file that the job saved on the machine. Nothing about it can be trusted, not even its name."""

    name: str
    content: Iterable[bytes]


def tracked_files(project: Path) -> tuple[list[Path], list[str]]:
    """List the files to send: ordinary files that Git tracks, as they are now.

    Links are left out, because a link could point to a private file on this computer.

    Returns:
        The files, relative to the project, and the names of tracked entries that are left out.
    """
    command = ["git", "ls-files", "-z"]
    try:
        listing = subprocess.run(command, cwd=project, check=True, capture_output=True, timeout=60).stdout  # noqa: S603
    except (OSError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", None) or b""
        raise FilesError(
            f"cannot list the files of {project} with Git: {detail.decode(errors='replace') or error}"
        ) from error
    root = project.resolve()
    sent, left_out = [], []
    # Split as bytes: text mode would turn a carriage return in a name into a newline.
    for name in sorted({os.fsdecode(raw) for raw in listing.split(b"\0") if raw}):
        path = root / name
        ordinary = path.is_file() and not path.is_symlink() and path.resolve() == path
        (sent.append(Path(name)) if ordinary else left_out.append(name))
    if not sent:
        raise FilesError(f"Git tracks no files in {project}, so there is nothing to send")
    return sent, left_out


def _entry(name: str, size: int, mode: int = 0o644, modified: float = 0) -> tarfile.TarInfo:
    """Describe a file for the archive, without the user names of this computer."""
    entry = tarfile.TarInfo(name)
    entry.size, entry.mode, entry.mtime = size, mode, int(modified)
    return entry


def pack(target: Path, project: Path, files: Iterable[Path], own_files: Mapping[str, bytes]) -> None:
    """Write the archive for the machine: the project in `project/` and our own files in `job/`."""
    # The GNU format is understood by every `tar`, also by the small one in BusyBox.
    with tarfile.open(target, "w", format=tarfile.GNU_FORMAT) as archive:
        for name, data in own_files.items():
            archive.addfile(_entry(f"job/{name}", len(data)), io.BytesIO(data))
        for file in files:
            # Does not follow a link, in case the file was replaced after the check.
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            with os.fdopen(os.open(project / file, flags), "rb") as content:
                info = os.fstat(content.fileno())
                entry = _entry(f"project/{file.as_posix()}", info.st_size, info.st_mode & 0o777, info.st_mtime)
                archive.addfile(entry, content)


def _safe_path(name: str) -> PurePosixPath | None:
    """Return the path of a saved file inside the result folder, or nothing if the name is suspicious."""
    path = PurePosixPath(name)
    harmless = name.isprintable() and not set(name) & set('\\:*?"<>|')
    if not harmless or not path.parts or path.is_absolute() or ".." in path.parts:
        return None
    return path


def _write(target: Path, content: Iterable[bytes], most: int) -> int:
    """Write a new file and return its size. A part of a file is removed, because it would look complete."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch(exist_ok=False)  # never replaces a file or follows a link
    size = 0
    try:
        with target.open("wb") as output:
            for block in content:
                size += len(block)
                if size > most:
                    raise FilesError("too large")
                output.write(block)
    except BaseException:
        target.unlink()
        raise
    return size


def save(files: Iterable[SavedFile], folder: Path, max_files: int = MAX_FILES, max_bytes: int = MAX_BYTES) -> list[str]:
    """Save files from the machine in a folder that is new or empty.

    Returns:
        One line for each file that was refused.
    """
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise FilesError(f"{folder} is not empty")
    refused: list[str] = []
    saved = size = 0
    for file in files:
        path = _safe_path(file.name)
        if path is None:
            refused.append(f"{file.name!r}: suspicious name")
            continue
        if saved >= max_files:
            refused.append(f"{file.name!r} and all after it: more than {max_files} files")
            break
        try:
            size += _write(folder / path, file.content, max_bytes - size)
        except FilesError:
            refused.append(f"{file.name!r} and all after it: more than {max_bytes:,} bytes in total")
            break
        except OSError as error:
            refused.append(f"{file.name!r}: {type(error).__name__}")
            continue
        saved += 1
    return refused
