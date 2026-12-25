"""Tests for giving a file its name without replacing another one.

The rename is the kernel's own, on the filesystem of `tmp_path` and on a tmpfs.
Only what these have and FAT does not, or the other way round, is made up.
"""

from __future__ import annotations

import errno
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from ordo.errors import FileSystemError
from ordo.safety import naming
from ordo.safety.naming import flush_name, link_or_rename, rename_without_replacing


@pytest.fixture(params=["disk", "tmpfs"])
def folder(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    if request.param == "disk":
        return tmp_path
    root: Path = request.getfixturevalue("other_fs")
    return root


@pytest.fixture(params=["hard links", "no hard links"])
def links(request: pytest.FixtureRequest) -> bool:
    if request.param == "no hard links":
        request.getfixturevalue("no_hard_links")
    return bool(request.param == "hard links")


def answer(monkeypatch: pytest.MonkeyPatch, code: int) -> None:
    def refuse(*_: object) -> None:
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(naming, "_renameat2", refuse)


def test_the_file_itself_gets_the_new_name(folder: Path) -> None:
    source, destination = folder / "a", folder / "sub" / "b"
    destination.parent.mkdir()
    source.write_text("ours", encoding="utf-8")
    inode = source.stat().st_ino

    rename_without_replacing(source, destination)

    assert not source.exists()
    assert destination.stat().st_ino == inode


@pytest.mark.parametrize("taken_by", ["file", "folder", "broken link"])
def test_a_taken_name_is_left_alone(folder: Path, taken_by: str) -> None:
    source, destination = folder / "a", folder / "b"
    source.write_text("ours", encoding="utf-8")
    if taken_by == "file":
        destination.write_text("theirs", encoding="utf-8")
    elif taken_by == "folder":
        destination.mkdir()
    else:
        destination.symlink_to(folder / "nowhere")
    before = destination.lstat()

    with pytest.raises(FileExistsError):
        rename_without_replacing(source, destination)

    assert destination.lstat() == before
    assert source.read_text(encoding="utf-8") == "ours"


def test_names_are_relative_to_the_open_folders(tmp_path: Path) -> None:
    folders = [tmp_path / "one", tmp_path / "two"]
    for path in folders:
        path.mkdir()
    (folders[0] / "a").write_text("ours", encoding="utf-8")
    one, two = (os.open(path, os.O_RDONLY | os.O_DIRECTORY) for path in folders)
    try:
        rename_without_replacing("a", "b", src_dir_fd=one, dst_dir_fd=two)
    finally:
        os.close(one)
        os.close(two)

    assert (folders[1] / "b").read_text(encoding="utf-8") == "ours"


def test_a_name_that_is_not_utf_8_survives(tmp_path: Path) -> None:
    source = tmp_path / os.fsdecode(b"caf\xe9")
    source.write_text("ours", encoding="utf-8")

    rename_without_replacing(source, tmp_path / os.fsdecode(b"ch\xe1"))

    assert [os.fsencode(path.name) for path in tmp_path.iterdir()] == [b"ch\xe1"]


@pytest.mark.parametrize("code", [errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP])
def test_a_disk_without_the_guarantee_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    answer(monkeypatch, code)

    with pytest.raises(FileSystemError, match="cannot guarantee") as refusal:
        rename_without_replacing(tmp_path / "a", tmp_path / "b")

    assert "\n" not in str(refusal.value)
    assert ". " not in str(refusal.value), "one sentence"


def test_a_c_library_without_the_call_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a").write_text("ours", encoding="utf-8")
    monkeypatch.setattr("ctypes.CDLL", lambda *_args, **_kwargs: object())

    with pytest.raises(FileSystemError, match="cannot guarantee"):
        rename_without_replacing(tmp_path / "a", tmp_path / "b")

    assert list(tmp_path.iterdir()) == [tmp_path / "a"]


def test_other_errors_come_through(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        rename_without_replacing(tmp_path / "missing", tmp_path / "b")


class TestLinkOrRename:
    def test_gives_the_name(self, folder: Path, links: bool) -> None:
        temporary, name = folder / "tmp", folder / "nota.pdf"
        temporary.write_text("ours", encoding="utf-8")

        assert link_or_rename(temporary, name) is not links

        assert name.read_text(encoding="utf-8") == "ours"
        assert temporary.exists() is links

    @pytest.mark.usefixtures("links")
    def test_leaves_a_taken_name_alone(self, folder: Path) -> None:
        temporary, name = folder / "tmp", folder / "nota.pdf"
        temporary.write_text("ours", encoding="utf-8")
        name.write_text("theirs", encoding="utf-8")

        with pytest.raises(FileExistsError):
            link_or_rename(temporary, name)

        assert name.read_text(encoding="utf-8") == "theirs"
        assert temporary.read_text(encoding="utf-8") == "ours"

    def test_a_failure_of_the_disk_is_not_a_reason_to_rename(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail(*_args: Any, **_kwargs: Any) -> None:
            raise OSError(errno.EIO, os.strerror(errno.EIO))

        (tmp_path / "tmp").write_text("ours", encoding="utf-8")
        monkeypatch.setattr(os, "link", fail)

        with pytest.raises(OSError, match="Input/output"):
            link_or_rename(tmp_path / "tmp", tmp_path / "nota.pdf")

        assert list(tmp_path.iterdir()) == [tmp_path / "tmp"]


class TestFlushName:
    @pytest.fixture
    def directory(self, folder: Path) -> Iterator[int]:
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        yield fd
        os.close(fd)

    @pytest.mark.parametrize("renamed", [True, False])
    def test_only_a_rename_needs_the_whole_disk_flushed(
        self, directory: int, monkeypatch: pytest.MonkeyPatch, renamed: bool
    ) -> None:
        flushed: list[tuple[str, int]] = []
        for module, name in ((os, "fsync"), (naming, "_syncfs")):
            monkeypatch.setattr(module, name, lambda fd, name=name: flushed.append((name, fd)))

        flush_name(directory, renamed=renamed)

        assert flushed == [("fsync", directory), ("_syncfs", directory)][: 1 + renamed]

    def test_the_kernel_takes_the_call(self, directory: int) -> None:
        flush_name(directory, renamed=True)

    def test_a_failure_is_not_silent(self, tmp_path: Path) -> None:
        closed = os.open(tmp_path, os.O_RDONLY)
        os.close(closed)

        with pytest.raises(OSError, match="Bad file descriptor"):
            naming._syncfs(closed)

    def test_a_c_library_without_the_call_is_a_failure(
        self, directory: int, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("ctypes.CDLL", lambda *_args, **_kwargs: object())

        with pytest.raises(OSError, match="not implemented"):
            flush_name(directory, renamed=True)
