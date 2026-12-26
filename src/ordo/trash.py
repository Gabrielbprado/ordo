"""XDG Trash implementation.

A file that ordo sends here ends up somewhere the user's file manager can list
and restore, which is what makes the rest of the system safe to run unattended:
the worst outcome of a bad decision is an extra step to undo it, never a lost
file.

This follows the freedesktop.org Trash specification v1.0:

* the home trash lives at `$XDG_DATA_HOME/Trash`, with `files/` and `info/`;
* a file on another mount goes to `$topdir/.Trash/$uid` when that directory
  exists, is a real sticky directory, and is not a symlink, otherwise to
  `$topdir/.Trash-$uid`;
* each trashed file gets a `.trashinfo` sibling recording where it came from,
  with the path percent-encoded, absolute for the home trash and relative to
  the top directory otherwise.

Names inside the trash are reserved by creating the `.trashinfo` file with
`O_EXCL`, so two processes trashing files with the same name cannot collide.
"""

from __future__ import annotations

import errno
import os
import shutil
import stat as stat_module
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote

from ordo.errors import FileSystemError, OrdoError, SourceChangedError, TrashError
from ordo.safety.naming import CANNOT_LINK, flush_name, link_or_rename
from ordo.safety.paths import numbered_variants
from ordo.safety.writers import no_writers

__all__ = [
    "TrashEntry",
    "info_path_for",
    "read_trash_info",
    "restore_from_trash",
    "trash_file",
    "trash_root_for",
]

_INFO_SUFFIX = ".trashinfo"
_STICKY = 0o1000


@dataclass(frozen=True, slots=True)
class TrashEntry:
    """A file that has been moved to the trash, and how to put it back."""

    original_path: Path
    trashed_path: Path
    info_path: Path
    deleted_at: datetime


def _xdg_data_home() -> Path:
    raw = os.environ.get("XDG_DATA_HOME")
    if raw:
        return Path(raw)
    return Path(os.path.expanduser("~")) / ".local" / "share"  # noqa: PTH111 — honours $HOME


def _top_directory(path: Path) -> Path:
    """Return the mount point containing `path`.

    Walks up while the device number stays the same.  `path` must exist.
    """
    current = path if path.is_dir() else path.parent
    current = current.resolve()
    device = current.stat().st_dev
    while current.parent != current:
        parent = current.parent
        try:
            if parent.stat().st_dev != device:
                return current
        except OSError:
            return current
        current = parent
    return current


def _admin_trash(topdir: Path, uid: int) -> Path | None:
    """Return `$topdir/.Trash/$uid` if the administrator set it up correctly."""
    shared = topdir / ".Trash"
    try:
        info = shared.lstat()
    except OSError:
        return None

    # The specification is explicit: a symlink here, or a missing sticky bit,
    # means another user could have planted it.  Refuse and fall through.
    if not stat_module.S_ISDIR(info.st_mode) or not info.st_mode & _STICKY:
        return None

    candidate = shared / str(uid)
    try:
        candidate.mkdir(mode=0o700, exist_ok=True)
    except OSError:
        return None
    return candidate


def trash_root_for(path: Path, *, data_home: Path | None = None) -> Path:
    """Return the trash directory that should receive `path`.

    Prefers a trash on the same filesystem, so trashing is an atomic rename
    rather than a copy.  Falls back to the home trash when the file's mount
    has no usable trash directory.
    """
    data_home = data_home or _xdg_data_home()
    home_trash = data_home / "Trash"

    try:
        file_device = path.parent.resolve().stat().st_dev
        home_device = _nearest_existing(home_trash).stat().st_dev
    except OSError as exc:  # pragma: no cover — only on a broken filesystem
        msg = f"cannot determine which trash directory to use for {path}: {exc}"
        raise TrashError(msg) from exc

    if file_device == home_device:
        return home_trash

    topdir = _top_directory(path)
    uid = os.getuid()

    admin = _admin_trash(topdir, uid)
    if admin is not None:
        return admin

    candidate = topdir / f".Trash-{uid}"
    try:
        candidate.mkdir(mode=0o700, exist_ok=True)
    except OSError:
        # Read-only or otherwise unwritable mount: the home trash still keeps
        # the promise that the file is recoverable, at the cost of a copy.
        return home_trash
    return candidate


def _nearest_existing(path: Path) -> Path:
    current = path
    while not current.exists() and current.parent != current:
        current = current.parent
    return current


def _encode_original(original: Path, trash_root: Path, data_home: Path) -> str:
    """Percent-encode the original path as the spec requires.

    Absolute for the home trash; relative to the top directory for a trash
    that lives on the media itself, so the entry survives the mount point
    changing.
    """
    if trash_root == data_home / "Trash":
        return quote(str(original), safe="/")

    topdir = trash_root.parent
    if trash_root.name.isdigit():  # $topdir/.Trash/$uid
        topdir = trash_root.parent.parent
    try:
        relative = original.relative_to(topdir)
    except ValueError:
        return quote(str(original), safe="/")
    return quote(str(relative), safe="/")


def _reserve(trash_root: Path, name: str) -> tuple[Path, Path]:
    """Atomically claim a name in the trash, returning (file path, info path).

    The info file is created with `O_EXCL`; a name whose `files/` entry already
    exists is skipped, which covers orphaned entries left by other tools.
    """
    files_dir = trash_root / "files"
    info_dir = trash_root / "info"
    files_dir.mkdir(parents=True, exist_ok=True)
    info_dir.mkdir(parents=True, exist_ok=True)

    for candidate in numbered_variants(name):
        info_path = info_dir / (candidate + _INFO_SUFFIX)
        try:
            fd = os.open(info_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            continue
        os.close(fd)

        file_path = files_dir / candidate
        if file_path.exists() or file_path.is_symlink():
            info_path.unlink(missing_ok=True)
            continue
        return file_path, info_path

    msg = f"no free name for {name!r} in {trash_root}"
    raise TrashError(msg)


def trash_file(
    path: Path,
    *,
    data_home: Path | None = None,
    now: datetime | None = None,
    before_move: Callable[[Path], None] | None = None,
    confirm: Callable[[], None] | None = None,
) -> TrashEntry:
    """Move `path` to the trash and return the entry describing it.

    `before_move` is told where the file is about to go, while it is still
    where it was, so a caller keeping a journal can write that down first.

    `confirm` is called right before `path` is taken away, and stops it by
    raising.  It is how a caller that already inspected the file makes sure
    the name still leads to that file.

    Raises `TrashError` if the file cannot be trashed, and `SourceChangedError`
    if that takes a copy and another program changes the file or may still write
    to it.  On failure the original file is left exactly where it was.
    """
    if not path.is_absolute():
        msg = f"trash_file() requires an absolute path, got {path}"
        raise TrashError(msg)
    if not path.exists() and not path.is_symlink():
        msg = f"cannot trash {path}: it does not exist"
        raise TrashError(msg)

    data_home = data_home or _xdg_data_home()
    trash_root = trash_root_for(path, data_home=data_home)
    deleted_at = now or datetime.now().astimezone()

    info = (
        "[Trash Info]\n"
        f"Path={_encode_original(path, trash_root, data_home)}\n"
        f"DeletionDate={deleted_at.strftime('%Y-%m-%dT%H:%M:%S')}\n"
    )
    try:
        file_path, info_path = _reserve(trash_root, path.name)
        try:
            info_path.write_text(info, encoding="utf-8")
        except OSError:
            info_path.unlink(missing_ok=True)
            raise
    except OSError as exc:
        msg = f"cannot trash {path}: {exc}"
        raise TrashError(msg) from exc

    if before_move is not None:
        try:
            before_move(file_path)
        except BaseException:
            info_path.unlink(missing_ok=True)
            raise

    try:
        _move_into_trash(path, file_path, confirm)
    except OSError as exc:
        info_path.unlink(missing_ok=True)
        msg = f"cannot trash {path}: {exc}"
        raise TrashError(msg) from exc
    except OrdoError:
        info_path.unlink(missing_ok=True)
        raise

    return TrashEntry(
        original_path=path,
        trashed_path=file_path,
        info_path=info_path,
        deleted_at=deleted_at,
    )


def _move_into_trash(
    source: Path, destination: Path, confirm: Callable[[], None] | None = None
) -> None:
    """Rename when possible, copy-then-remove when the trash is on another mount.

    The copy is on the disk, with its name and its `.trashinfo`, before the file
    is removed.  That can take a while, so the file is looked at again after it,
    and `confirm` is asked again: a file that changed in the meantime, or that a
    program may still be writing to, stays, and the copy goes.  So it does if
    the disk cannot be flushed, or if the file may not be removed.
    """
    if confirm is not None:
        confirm()
    try:
        source.rename(destination)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        before = source.lstat()
        _check_unused(source, before)
        placed, renamed = _place(source, destination)
        try:
            _flush_entry(destination, renamed=renamed)
            if confirm is not None:
                confirm()
            _check_unused(source, before)
            if (
                not _is_still(source, before, unedited=True)
                # Catches a write that put the old mtime back.
                or source.lstat().st_ctime_ns != before.st_ctime_ns
            ):
                msg = f"{source} was changed by another program and was left in place"
                raise SourceChangedError(msg)
        except (OSError, OrdoError):
            if _is_still(destination, placed, unedited=False):
                destination.unlink()
            raise
        try:
            source.unlink()
        except OSError as exc:
            # If it was not allowed, nothing was done to the file.
            if isinstance(exc, PermissionError) and _is_still(source, before, unedited=True):
                destination.unlink()
                raise
            msg = f"cannot trash {source}: {exc.strerror}; there is a copy of it at {destination}"
            raise TrashError(msg) from exc


def _flush_entry(trashed_path: Path, *, renamed: bool) -> None:
    """Wait until a file in the trash and its `.trashinfo` are on the disk.

    `renamed` is what `_place` returned.
    """
    info_path = info_path_for(trashed_path)
    fd = os.open(info_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    _sync_directory(info_path.parent, renamed=False)
    # Last, because without hard links this one flushes the whole disk.
    _sync_directory(trashed_path.parent, renamed=renamed)


def _check_unused(path: Path, info: os.stat_result) -> None:
    """Raise `SourceInUseError` if a program may still write to the file `info` describes."""
    if stat_module.S_ISLNK(info.st_mode):
        return
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        with no_writers(fd, path):
            pass
    finally:
        os.close(fd)


def _is_unused(path: Path, info: os.stat_result) -> bool:
    try:
        _check_unused(path, info)
    except (OSError, OrdoError):
        return False
    return True


def info_path_for(trashed_path: Path) -> Path:
    """Return the `.trashinfo` that belongs to a file in `Trash/files`."""
    return trashed_path.parent.parent / "info" / (trashed_path.name + _INFO_SUFFIX)


def restore_from_trash(trashed_path: Path, *, destination: Path) -> Path:
    """Move a trashed file back to `destination` and drop its `.trashinfo`.

    Refuses to overwrite: if something already occupies the target, the caller
    gets a `TrashError` that says where the trashed file still is, and nothing
    is changed.  Takes the path rather than a `TrashEntry` so that `ordo undo`
    can restore a file trashed by an earlier run, using only what the journal
    recorded.

    The trash entry stays as well if restoring took a copy and the trashed file
    was changed meanwhile, or a program may still be writing to it.
    """
    if not trashed_path.exists() and not trashed_path.is_symlink():
        msg = f"cannot restore {trashed_path}: it is no longer in the trash"
        raise TrashError(msg)
    taken = (
        f"cannot restore to {destination}: something is already there; "
        f"the file is still in the trash, at {trashed_path}"
    )
    if destination.exists() or destination.is_symlink():
        raise TrashError(taken)

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        trashed = trashed_path.lstat()
        unused = _is_unused(trashed_path, trashed)
    except OSError as exc:
        msg = f"cannot restore {trashed_path} to {destination}: {exc}"
        raise TrashError(msg) from exc
    try:
        placed, renamed = _place(trashed_path, destination)
    except FileExistsError as exc:
        raise TrashError(taken) from exc
    except (OSError, FileSystemError) as exc:
        msg = f"cannot restore {trashed_path} to {destination}: {exc}"
        raise TrashError(msg) from exc

    # The file is back.  If its new name cannot be made durable, or the trash
    # cannot be written to, the entry there stays whole: a spare copy is
    # harmless, and a missing one is not.
    with suppress(OSError):
        _sync_directory(destination.parent, renamed=renamed)
        # Checked right before the removal, as `confirm_removable` does for a
        # move, and with the same limit: a program that saves its own file here
        # after this look is not seen.
        linked = os.path.samestat(placed, trashed)
        removable = linked or (unused and _is_unused(trashed_path, trashed))
        same_entry = _is_still(trashed_path, trashed, unedited=not linked)
        if not _is_still(destination, placed, unedited=not linked):
            raise TrashError(taken)
        if removable and same_entry:
            trashed_path.unlink()
            info_path_for(trashed_path).unlink(missing_ok=True)
    return destination


def _is_still(path: Path, expected: os.stat_result, *, unedited: bool) -> bool:
    """Whether `path` leads to the file `expected` describes, and as it was then."""
    try:
        found = path.lstat()
    except FileNotFoundError:
        return False
    return os.path.samestat(found, expected) and (
        not unedited
        or (found.st_size, found.st_mtime_ns) == (expected.st_size, expected.st_mtime_ns)
    )


def _place(source: Path, destination: Path) -> tuple[os.stat_result, bool]:
    """Give `source`'s content the name `destination`, leaving `source` there.

    Returns what was put there, so that it can be recognised later, and whether
    that took a rename, for `flush_name`.

    Raises `FileExistsError` if the name is taken.  Every way of creating it
    here fails on an existing name, so the answer comes from the kernel and not
    from an earlier look.  See `ordo.safety.naming`.
    """
    before = source.lstat()
    if _link(source, destination):
        return before, False

    temporary = destination.parent / f".ordo-tmp-{uuid.uuid4().hex}"
    if source.is_symlink():
        temporary.symlink_to(source.readlink())
    else:
        _copy_to_new_file(source, temporary)
    try:
        copied = temporary.lstat()
        return copied, link_or_rename(temporary, destination)
    finally:
        with suppress(OSError):
            temporary.unlink()


def _link(source: Path, destination: Path) -> bool:
    """Hard-link `source` at `destination`; `False` if that is not possible here."""
    try:
        os.link(source, destination, follow_symlinks=False)
    except OSError as exc:
        if exc.errno in CANNOT_LINK:
            return False
        raise
    return True


def _copy_to_new_file(source: Path, target: Path) -> None:
    """Copy `source` with its metadata to `target`, which must not exist yet."""
    with source.open("rb") as reader:
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "wb") as writer:
            created = os.fstat(fd)
            try:
                shutil.copyfileobj(reader, writer)
                writer.flush()
                # Through the descriptor, in case the name leads elsewhere by now.
                shutil.copystat(source, f"/proc/self/fd/{fd}")
                os.fsync(fd)
            except BaseException:
                with suppress(OSError):
                    if os.path.samestat(target.lstat(), created):
                        target.unlink()
                raise


def _sync_directory(directory: Path, *, renamed: bool) -> None:
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        flush_name(fd, renamed=renamed)
    finally:
        os.close(fd)


def read_trash_info(info_path: Path) -> tuple[str, str]:
    """Return the raw (decoded path, deletion date) recorded in a `.trashinfo`."""
    original = ""
    deleted_at = ""
    for line in info_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("Path="):
            original = unquote(line[len("Path=") :])
        elif line.startswith("DeletionDate="):
            deleted_at = line[len("DeletionDate=") :]
    return original, deleted_at
