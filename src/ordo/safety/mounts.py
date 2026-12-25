"""What kind of filesystem a file is on."""

from __future__ import annotations

import os
from pathlib import Path

__all__ = ["filesystem_type"]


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
