"""Reading the kernel's list of mounted filesystems."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import pytest

from ordo.safety.mounts import filesystem_type


# Only spaces, tabs, newlines and backslashes are escaped in the real list.
@pytest.mark.parametrize(
    "mount_point",
    [
        rb"/mnt/disk",
        rb"/mnt/my\040remote\040-\040disk",
        b"/mnt/a\rb",
        b"/mnt/a\x0cb",
        "/mnt/a\u2028b".encode(),
        b"/mnt/\xe9",
    ],
)
def test_the_name_of_the_mount_point_does_not_matter(
    tmp_path: Path, mounted_as: Callable[..., None], mount_point: bytes
) -> None:
    mounted_as(tmp_path, "fuse.sshfs", mount_point=mount_point)

    assert filesystem_type(tmp_path.stat()) == "fuse.sshfs"


def test_a_device_that_is_not_listed_has_no_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Path, "read_bytes", lambda _: b"1 1 999999:7 / / rw - ext4 x rw\n")

    assert filesystem_type(tmp_path.stat()) is None


def test_the_real_list_can_be_read() -> None:
    assert filesystem_type(os.stat("/proc")) == "proc"  # noqa: PTH116
