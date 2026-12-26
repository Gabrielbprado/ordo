"""Shared fixtures.

Five matter here.  `other_fs`: several guarantees in ordo only hold if the
cross-filesystem code path is exercised for real, and mocking `st_dev` would
test the mock rather than the kernel.  `/dev/shm` is a tmpfs on every Linux
system we target, including GitHub's runners, so it gives us a genuine second
device without needing privileges to mount anything.

`no_hard_links` is the exception: a FAT disk cannot be had without mounting one,
so the one call that it refuses is made to fail the way it fails there.
`phrases_alone` leaves out the weighing of the whole page, for the tests of what the
phrases say by themselves.

And two that every test gets.  `trash_mounts`: the trash code under test is the
real one, and whoever runs the tests has a real trash too.  It keeps the two
apart.  `an_hour_later`: `ordo scan` leaves out a file that was just written, and
every file here was.
"""

from __future__ import annotations

import errno
import os
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import NoReturn

import pytest

from ordo import trash
from ordo.classify.learned import NOTHING, Opinion
from ordo.pipeline import router

TMPFS = Path("/dev/shm")


@pytest.fixture(autouse=True)
def trash_mounts(tmp_path: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[list[Path]]:
    """Fail a test that would use a trash outside its temporary folders.

    The home trash is under `tmp_path` unless the test says otherwise.  The
    directories in the list this yields stand for the top of a mount, which is
    where the trash of another filesystem goes.  Anything else fails before a
    file or a directory is created, so there is never anything to clean up in
    a trash that the tests did not make.
    """
    mounts: list[Path] = []
    top_directory, reserve = trash._top_directory, trash._reserve

    def refuse(where: Path) -> NoReturn:
        pytest.fail(
            f"this test would use the trash in {where}, outside its temporary folders; "
            "keep its files under `tmp_path` or `other_fs`, and XDG_DATA_HOME under `tmp_path`"
        )

    def top_of_a_test_mount(path: Path) -> Path:
        for mount in mounts:
            if path.resolve().is_relative_to(mount):
                return mount
        refuse(top_directory(path))

    def reserve_in_a_test_trash(trash_root: Path, name: str) -> tuple[Path, Path]:
        temporary = [tmp_path_factory.getbasetemp().resolve(), *mounts]
        if not any(trash_root.resolve().is_relative_to(folder) for folder in temporary):
            refuse(trash_root)
        return reserve(trash_root, name)

    # Its own patcher, so that a test undoing its patches keeps these.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg-data-home"))
        patch.setattr(trash, "_top_directory", top_of_a_test_mount)
        patch.setattr(trash, "_reserve", reserve_in_a_test_trash)
        yield mounts


@pytest.fixture(autouse=True)
def an_hour_later(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let `ordo scan` see the files of a test as finished.

    A test can set the mtime of a file, but nothing sets a ctime.  So it is the
    clock that moves, for this one check.
    """
    monkeypatch.setattr(router, "time_ns", lambda: time.time_ns() + 3600 * 10**9)


@pytest.fixture
def phrases_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the phrases ordo knows decide, with no weighing of the whole page after them."""
    unsure = Opinion(NOTHING, 0.0, False, {}, ())
    monkeypatch.setattr("ordo.classify.keywords.read_likeness", lambda _text: unsure)


@pytest.fixture
def no_hard_links(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse hard links, as FAT and exFAT do.  The rename that is left is real."""

    def refuse(*_args: object, **_kwargs: object) -> NoReturn:
        raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))

    monkeypatch.setattr(os, "link", refuse)


@pytest.fixture
def mounted_as(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Let the kernel's list of mounts name another type for the disk of a folder.

    For a filesystem that CI does not have.  Everything else about it is real.
    """
    mounts = Path("/proc/self/mountinfo")
    real = Path.read_bytes

    def pretend(folder: Path, kind: str, *, mount_point: bytes = rb"/mnt/my\040disk") -> None:
        device = folder.stat().st_dev
        number = f"{os.major(device)}:{os.minor(device)}".encode()
        line = b"900 1 %b / %b rw,nosuid,nodev shared:1 - %b x: rw\n"

        def read_bytes(path: Path) -> bytes:
            if path != mounts:
                return real(path)
            return line % (number, mount_point, kind.encode()) + real(path)

        monkeypatch.setattr(Path, "read_bytes", read_bytes)

    return pretend


def _no_second_filesystem(reason: str) -> NoReturn:
    """Skip on somebody's machine, and fail in CI, where nobody would notice."""
    if os.environ.get("CI"):
        pytest.fail(f"CI has to test moves between filesystems: {reason}")
    pytest.skip(reason)


@pytest.fixture
def other_fs(trash_mounts: list[Path], tmp_path: Path) -> Iterator[Path]:
    """Yield a directory on a different filesystem than pytest's `tmp_path`.

    For the trash code it is the top of that filesystem, so a trash made there
    is inside it and goes away with it.
    """
    if not TMPFS.is_dir() or not os.access(TMPFS, os.W_OK):
        _no_second_filesystem("no writable tmpfs at /dev/shm to act as a second filesystem")

    with tempfile.TemporaryDirectory(dir=TMPFS, prefix="ordo-test-") as raw:
        directory = Path(raw).resolve()
        if directory.stat().st_dev == tmp_path.stat().st_dev:
            _no_second_filesystem("/dev/shm is on the same device as the temp directory")
        trash_mounts.append(directory)
        yield directory
