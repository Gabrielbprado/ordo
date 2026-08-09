"""Shared fixtures.

The one that matters here is `other_fs`: several guarantees in ordo only hold
if the cross-filesystem code path is exercised for real, and mocking `st_dev`
would test the mock rather than the kernel.  `/dev/shm` is a tmpfs on every
Linux system we target, including GitHub's runners, so it gives us a genuine
second device without needing privileges to mount anything.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

TMPFS = Path("/dev/shm")


@pytest.fixture
def other_fs() -> Iterator[Path]:
    """Yield a directory on a different filesystem than pytest's `tmp_path`.

    Cleans up after itself, including the `.Trash-$uid` directory the trash
    code may create at the mount root — tests must not leave debris on a
    shared mount.
    """
    if not TMPFS.is_dir() or not os.access(TMPFS, os.W_OK):
        pytest.skip("no writable tmpfs at /dev/shm to act as a second filesystem")

    media_trash = TMPFS / f".Trash-{os.getuid()}"
    pre_existing = media_trash.exists()
    before: set[Path] = set()
    if pre_existing:
        before = set(media_trash.rglob("*"))

    with tempfile.TemporaryDirectory(dir=TMPFS, prefix="ordo-test-") as raw:
        directory = Path(raw)
        if directory.stat().st_dev == Path(tempfile.gettempdir()).stat().st_dev:
            pytest.skip("/dev/shm is on the same device as the temp directory")
        try:
            yield directory
        finally:
            if not pre_existing:
                shutil.rmtree(media_trash, ignore_errors=True)
            elif media_trash.exists():
                for path in sorted(media_trash.rglob("*"), reverse=True):
                    if path not in before:
                        if path.is_dir() and not path.is_symlink():
                            path.rmdir()
                        else:
                            path.unlink(missing_ok=True)
