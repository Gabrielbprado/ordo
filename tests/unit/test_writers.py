"""The question ordo asks the kernel before it removes a file it has copied."""

from __future__ import annotations

import errno
import fcntl
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from ordo.errors import SourceInUseError
from ordo.safety.writers import no_writers


@pytest.fixture
def path(tmp_path: Path) -> Path:
    path = tmp_path / "file.bin"
    path.write_bytes(b"content")
    return path


@pytest.fixture
def fd(path: Path) -> Iterator[int]:
    fd = os.open(path, os.O_RDONLY)
    yield fd
    os.close(fd)


def test_a_file_nobody_writes_to_passes_and_the_lease_is_given_back(path: Path, fd: int) -> None:
    with no_writers(fd, path):
        assert fcntl.fcntl(fd, fcntl.F_GETLEASE) == fcntl.F_RDLCK

    assert fcntl.fcntl(fd, fcntl.F_GETLEASE) == fcntl.F_UNLCK


def test_a_program_that_only_reads_does_not_count(path: Path, fd: int) -> None:
    with path.open("rb"), no_writers(fd, path):
        pass


def test_a_file_open_for_writing_is_refused_before_the_block_runs(path: Path, fd: int) -> None:
    ran = False
    with (
        path.open("ab"),
        pytest.raises(SourceInUseError, match="may still be writing"),
        no_writers(fd, path),
    ):
        ran = True

    assert not ran


def test_the_lease_is_given_back_when_the_block_raises(path: Path, fd: int) -> None:
    with pytest.raises(KeyError), no_writers(fd, path):
        raise KeyError

    assert fcntl.fcntl(fd, fcntl.F_GETLEASE) == fcntl.F_UNLCK


@pytest.mark.parametrize("code", [errno.EACCES, errno.EINVAL])
def test_not_being_able_to_tell_is_refused_too(
    path: Path, fd: int, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    real = fcntl.fcntl

    def refuse(fd: int, command: int, *args: Any) -> Any:
        if command == fcntl.F_SETLEASE:
            raise OSError(code, os.strerror(code))
        return real(fd, command, *args)

    monkeypatch.setattr(fcntl, "fcntl", refuse)

    with pytest.raises(SourceInUseError, match=f"cannot tell.*{os.strerror(code)}"):  # noqa: SIM117
        with no_writers(fd, path):
            pass


# The lease is granted here, as it is on a real mount with a writer on the far side.
def test_a_folder_shared_by_sshfs_is_refused_although_the_lease_is_granted(
    path: Path, fd: int, mounted_as: Callable[..., None]
) -> None:
    mounted_as(path.parent, "fuse.sshfs")

    with (
        pytest.raises(SourceInUseError, match=r"cannot tell.*on another computer") as refused,
        no_writers(fd, path),
    ):
        pass

    assert str(path) in str(refused.value)
    assert fcntl.fcntl(fd, fcntl.F_GETLEASE) == fcntl.F_UNLCK


def test_a_program_on_this_computer_is_the_reason_given_there_too(
    path: Path, fd: int, mounted_as: Callable[..., None]
) -> None:
    mounted_as(path.parent, "fuse.sshfs")

    with (
        path.open("ab"),
        pytest.raises(SourceInUseError, match="another program may still be writing"),
        no_writers(fd, path),
    ):
        pass


@pytest.mark.parametrize("kind", ["ext4", "btrfs", "xfs", "tmpfs", "vfat", "exfat"])
def test_a_local_disk_is_not_a_shared_folder(
    path: Path, fd: int, mounted_as: Callable[..., None], kind: str
) -> None:
    mounted_as(path.parent, kind)

    with no_writers(fd, path):
        pass


def test_not_knowing_what_disk_it_is_is_refused(
    path: Path, fd: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_: Path) -> bytes:
        raise PermissionError(errno.EACCES, os.strerror(errno.EACCES))

    monkeypatch.setattr(Path, "read_bytes", refuse)

    with (
        pytest.raises(SourceInUseError, match=r"cannot tell.*\(Permission denied\)"),
        no_writers(fd, path),
    ):
        pass


def test_a_program_that_opens_the_file_meanwhile_is_noticed(path: Path) -> None:
    """In a process of its own: the signal this causes would otherwise kill it."""
    script = """
import os, subprocess, sys, time
from pathlib import Path
from ordo.errors import SourceInUseError
from ordo.safety.writers import no_writers

path = Path(sys.argv[1])
fd = os.open(path, os.O_RDONLY)
try:
    with no_writers(fd, path):
        append = "import sys; open(sys.argv[1], 'ab')"
        other = subprocess.Popen([sys.executable, "-c", append, path])
        # The kernel lists a lease that somebody is waiting for as "BREAKING".
        inode = f":{path.stat().st_ino} "
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            locks = Path("/proc/locks").read_text().splitlines()
            if any("BREAKING" in line and inode in line for line in locks):
                break
            time.sleep(0.01)
        else:
            sys.exit("the other program never got to the file")
except SourceInUseError:
    print("noticed")
other.wait(30)
print("the other program went on:", other.returncode)
"""
    done = subprocess.run(
        [sys.executable, "-c", script, str(path)],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["noticed", "the other program went on: 0"]
