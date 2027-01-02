"""Tests of the files that are sent to a machine and of those that come back."""

import contextlib
import sys
import tarfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from frugal_jobs.files import FilesError, SavedFile, pack, save, tracked_files

Git = Callable[..., None]
links = pytest.mark.skipif(sys.platform == "win32", reason="links need special rights on Windows")


class TestTrackedFiles:
    """Only what belongs to the project may leave this computer."""

    def test_lists_tracked_files_only(self, project: Path) -> None:
        """A file that Git does not track, such as one with keys, stays here."""
        (project / ".env").write_text("KEY=private", encoding="utf-8")
        assert tracked_files(project) == ([Path("data/hello.txt")], [])

    @links
    @pytest.mark.parametrize("target", ["private.txt", "missing.txt"])
    def test_leaves_out_link(self, project: Path, git: Git, target: str) -> None:
        """A link could send a private file of this computer to a rented machine."""
        (project.parent / "private.txt").write_text("private", encoding="utf-8")
        (project / "link").symlink_to(project.parent / target)
        git("add", "link")
        assert tracked_files(project) == ([Path("data/hello.txt")], ["link"])

    @links
    def test_leaves_out_file_below_linked_folder(self, project: Path) -> None:
        """A tracked folder that was replaced with a link does not lead outside."""
        outside = project.parent / "outside"
        (project / "data").rename(outside)
        (project / "data").symlink_to(outside)
        with pytest.raises(FilesError, match="nothing to send"):
            tracked_files(project)

    @links
    def test_keeps_unusual_name(self, project: Path, git: Git) -> None:
        """Line ends and other characters in names are neither changed nor split."""
        name = "a\r\nb ž.txt"
        (project / name).touch()
        git("add", name)
        assert Path(name) in tracked_files(project)[0]

    def test_subfolder_sends_only_itself(self, project: Path) -> None:
        """A project in a subfolder of its repository sends only that folder."""
        assert tracked_files(project / "data") == ([Path("hello.txt")], [])

    def test_folder_without_git_is_refused(self, tmp_path: Path) -> None:
        """Without Git, nothing tells which files are meant to be shared."""
        with pytest.raises(FilesError, match="not a git repository"):
            tracked_files(tmp_path)


class TestPack:
    """The archive for the machine."""

    def test_holds_project_and_own_files_without_user_names(self, project: Path, tmp_path: Path) -> None:
        """The content arrives unchanged, in two folders, and says nothing about this computer."""
        target = tmp_path / "job.tar"
        pack(target, project, [Path("data/hello.txt")], {"run.sh": b"pytest\n"})
        with tarfile.open(target) as archive:
            content = {entry.name: archive.extractfile(entry).read() for entry in archive}
            owners = {(entry.uid, entry.gid, entry.uname, entry.gname) for entry in archive}
        assert content == {"job/run.sh": b"pytest\n", "project/data/hello.txt": b"hello\n"}
        assert owners == {(0, 0, "", "")}

    @links
    def test_refuses_file_replaced_by_link(self, project: Path, tmp_path: Path) -> None:
        """A link that appears after the check is not followed."""
        (project / "data" / "hello.txt").unlink()
        (project / "data" / "hello.txt").symlink_to(tmp_path)
        with pytest.raises(OSError, match="symbolic link"):
            pack(tmp_path / "job.tar", project, [Path("data/hello.txt")], {})


class TestSave:
    """Names and sizes of files from a machine cannot be trusted."""

    def test_saves_files_in_subfolders(self, tmp_path: Path) -> None:
        """Blocks are joined, and folders are created."""
        assert save([SavedFile("junit/a.xml", [b"<a", b"/>"])], tmp_path / "out") == []
        assert (tmp_path / "out" / "junit" / "a.xml").read_bytes() == b"<a/>"

    @pytest.mark.parametrize(
        "name", ["../up", "/absolute", "a/../../up", "C:\\file", "..\\up", "", "line\nend", "::error::x", "a\x1b[1m"]
    )
    def test_refuses_suspicious_name(self, tmp_path: Path, name: str) -> None:
        """Nothing is written for a name that could leave the folder or confuse a reader."""
        refused = save([SavedFile(name, [b"x"]), SavedFile("good", [b"x"])], tmp_path / "out")
        assert refused == [f"{name!r}: suspicious name"]
        assert [path.name for path in tmp_path.rglob("*")] == ["out", "good"]

    def test_first_of_two_equal_names_is_kept(self, tmp_path: Path) -> None:
        """A second file never replaces the first one."""
        assert save([SavedFile("a", [b"1"]), SavedFile("a", [b"2"])], tmp_path / "out") == ["'a': FileExistsError"]
        assert (tmp_path / "out" / "a").read_bytes() == b"1"

    @pytest.mark.parametrize(
        ("limits", "kept"),
        [
            pytest.param({"max_files": 1}, ["a"], id="number"),
            pytest.param({"max_bytes": 5}, ["a"], id="size"),
            pytest.param({"max_files": 2, "max_bytes": 6}, ["a", "b"], id="exactly-at-limit"),
        ],
    )
    def test_stops_at_limit(self, tmp_path: Path, limits: dict[str, int], kept: list[str]) -> None:
        """Complete files before the limit are kept, and the rest is reported."""
        refused = save([SavedFile("a", [b"123"]), SavedFile("b", [b"45", b"6"])], tmp_path / "out", **limits)
        assert sorted(path.name for path in (tmp_path / "out").iterdir()) == kept
        assert len(refused) == 2 - len(kept)

    @pytest.mark.parametrize(
        ("error", "handling"),
        [
            pytest.param(RuntimeError(), pytest.raises(RuntimeError), id="lost-connection"),
            pytest.param(OSError(), contextlib.nullcontext(), id="full-disk"),
        ],
    )
    def test_half_written_file_is_not_kept(
        self, tmp_path: Path, error: Exception, handling: contextlib.AbstractContextManager[object]
    ) -> None:
        """No file stays that looks complete."""

        def broken() -> Iterator[bytes]:
            yield b"half"
            raise error

        with handling:
            assert save([SavedFile("a", broken())], tmp_path / "out") == ["'a': OSError"]
        assert list((tmp_path / "out").iterdir()) == []

    def test_refuses_folder_with_content(self, tmp_path: Path) -> None:
        """Files of an earlier job are not mixed with new ones."""
        (tmp_path / "old").touch()
        with pytest.raises(FilesError, match="not empty"):
            save([], tmp_path)
