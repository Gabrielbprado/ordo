"""What kind of filesystem a file is on, and what else shows the same folder."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

__all__ = ["filesystem_type", "is_same_folder"]


def filesystem_type(info: os.stat_result) -> str | None:
    """The type the kernel lists for the filesystem of the file `info` describes.

    Such as `ext4`, `vfat` or `fuse.sshfs`.  `None` if it lists none, as for a
    btrfs subvolume, which has a device number of its own.  Raises `OSError` if
    the list cannot be read.

    It is looked up by device number, so the name of the mount point does not
    matter.  Nor is it decoded or split into lines the way text is: the kernel
    escapes only spaces, tabs, newlines and backslashes in that name.  See
    proc_pid_mountinfo(5).

    Not remembered, because a number is given out again after an unmount.
    """
    device = f"{os.major(info.st_dev)}:{os.minor(info.st_dev)}".encode()
    for line in Path("/proc/self/mountinfo").read_bytes().split(b"\n"):
        mount, _, filesystem = line.partition(b" - ")
        if mount.split(b" ")[2:3] == [device]:
            return os.fsdecode(filesystem.split(b" ")[0])
    return None


def is_same_folder(folder: Path, other: Path) -> bool:
    """Whether what is put in `folder` also shows up in `other`.

    An overlay or a network mount shows a folder again, on a device of its own.
    Looking at a file that is known already does not reveal that: the kernel or
    the mount may remember the answer, even for a file that has gone since.  So
    on two devices an empty file is put in `folder` for a moment, under a name
    that nobody has ever asked for, which leaves nothing to remember.

    `False` is not a proof.  A mount that remembers whole folders, such as
    `fuse-overlayfs`, does not show the new name.  Raises `OSError` if `folder`
    cannot be written to or `other` cannot be read.
    """
    here, there = folder.stat(), other.stat()
    if here.st_dev == there.st_dev:
        return here.st_ino == there.st_ino
    name = f".ordo-tmp-{uuid.uuid4().hex}"
    os.close(os.open(folder / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o600))
    try:
        (other / name).lstat()
    except FileNotFoundError:
        return False
    finally:
        (folder / name).unlink(missing_ok=True)
    return True
