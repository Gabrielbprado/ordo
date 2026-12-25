"""Organizing a file that another program has not finished writing.

The other program is a real one: it writes a part, waits until the test says
so, and writes the rest.  On one disk ordo gives the same file a second name,
so the rest arrives there.  Everywhere else only a copy would be left, and a
source removed at that point takes the rest of the content with it.  A disk
without hard links is treated the same, although a rename is all it takes there.

What ordo cannot see is listed in `ordo.safety.writers`.
"""

from __future__ import annotations

import errno
import fcntl
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Literal

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app
from ordo.errors import OrdoError
from ordo.journal.reconcile import reconcile
from ordo.journal.store import Journal, OperationRecord, PlannedOperation
from ordo.pipeline.undo import undo_operation
from ordo.safety import fsops
from ordo.safety.fsops import HASH_ALGORITHM, hash_file, safe_move
from ordo.trash import info_path_for, restore_from_trash, trash_file

FIRST = b"the first part, "
REST = b"and the rest"

Disposal = Literal["trash", "unlink"]

SCRIPT = """
import mmap, sys
path, how, rest = sys.argv[1:]
file = open(path, "r+b")
if how == "mapped":
    # Closed, and still writable through memory.
    view = mmap.mmap(file.fileno(), 0)
    file.close()
print("ready", flush=True)
sys.stdin.readline()
if how == "mapped":
    view[:] = view[:].upper()
    view.close()
else:
    file.seek(0, 2)
    file.write(rest.encode())
    file.close()
"""


class Writer:
    """A program that has `path` open, and writes the rest when told to."""

    def __init__(self, path: Path, how: str = "open") -> None:
        self.whole = FIRST.upper() if how == "mapped" else FIRST + REST
        self.process = subprocess.Popen(
            [sys.executable, "-c", SCRIPT, str(path), how, REST.decode()],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        assert self.process.stdout is not None
        assert self.process.stdout.readline() == b"ready\n"

    def finish(self) -> None:
        self.process.communicate(b"\n", timeout=60)
        assert self.process.returncode == 0

    def stop(self) -> None:
        self.process.kill()
        self.process.communicate()


@pytest.fixture
def writing() -> Iterator[Callable[..., Writer]]:
    writers: list[Writer] = []

    def start(path: Path, how: str = "open") -> Writer:
        writers.append(Writer(path, how))
        return writers[-1]

    yield start
    for writer in writers:
        writer.stop()


def cannot_link(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every move copy, as between two mounts of one filesystem."""

    def refuse(*_: object) -> None:
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

    monkeypatch.setattr(fsops, "_link_from_fd", refuse)


def cannot_tell(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse leases, as a filesystem without them does."""
    real = fcntl.fcntl

    def refuse(fd: int, command: int, *args: Any) -> Any:
        if command == fcntl.F_SETLEASE:
            raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))
        return real(fd, command, *args)

    monkeypatch.setattr(fcntl, "fcntl", refuse)


@pytest.fixture
def documents(tmp_path: Path) -> Path:
    folder = tmp_path / "Documents"
    folder.mkdir()
    return folder


ONLY_A_COPY = ["two filesystems", "one that cannot link"]
NO_LINK = pytest.mark.parametrize("source", [*ONLY_A_COPY, "one without hard links"], indirect=True)


# The second one needs no second disk, so the check is tested everywhere.
@pytest.fixture(params=ONLY_A_COPY)
def source(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A file that cannot get a second name in `documents`.

    Unless a test asks for `NO_LINK`, it can only be moved there by copying it.
    """
    if request.param == "two filesystems":
        root: Path = request.getfixturevalue("other_fs")
    else:
        root = tmp_path
        if request.param == "one without hard links":
            request.getfixturevalue("no_hard_links")
        else:
            cannot_link(monkeypatch)
    path = root / "Downloads" / "scan.pdf"
    path.parent.mkdir()
    path.write_bytes(FIRST)
    return path


def record(journal: Journal, source: Path, destination: Path) -> OperationRecord:
    digest, size = hash_file(source)
    return journal.record(
        PlannedOperation(
            source_path=source,
            planned_path=destination,
            content_hash=digest,
            hash_algorithm=HASH_ALGORITHM,
            size_bytes=size,
            mtime_ns=source.stat().st_mtime_ns,
            category="nf",
            decided_by="rule",
            mode="auto",
        ),
        state="pending",
    )


# -- moving -----------------------------------------------------------------


@NO_LINK
@pytest.mark.parametrize("disposal", ["trash", "unlink"])
@pytest.mark.parametrize("how", ["open", "mapped"])
def test_nothing_is_moved_until_the_other_program_is_done(
    source: Path, documents: Path, writing: Callable[..., Writer], how: str, disposal: Disposal
) -> None:
    def move() -> Path:
        return safe_move(
            source,
            documents / "scan.pdf",
            allowed_roots=[documents],
            cross_fs_source_disposal=disposal,
        ).destination

    writer = writing(source, how)
    with pytest.raises(OrdoError, match="may still be writing"):
        move()
    assert list(documents.iterdir()) == []

    writer.finish()
    assert source.read_bytes() == writer.whole
    assert move().read_bytes() == writer.whole
    assert not source.exists()


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
def test_a_program_that_opens_the_file_during_the_copy_keeps_it(
    source: Path,
    documents: Path,
    writing: Callable[..., Writer],
    monkeypatch: pytest.MonkeyPatch,
    disposal: Disposal,
) -> None:
    real = fsops._copy_to_temp
    writers: list[Writer] = []

    def copy(*args: Any) -> Any:
        copied = real(*args)
        writers.append(writing(source))
        return copied

    monkeypatch.setattr(fsops, "_copy_to_temp", copy)

    outcome = safe_move(
        source,
        documents / "scan.pdf",
        allowed_roots=[documents],
        cross_fs_source_disposal=disposal,
    )

    [writer] = writers
    writer.finish()
    assert outcome.source_left
    assert outcome.trash_path is None
    assert outcome.destination.read_bytes() == FIRST
    assert source.read_bytes() == writer.whole


@pytest.mark.parametrize("how", ["open", "mapped"])
def test_on_one_disk_the_rest_arrives_under_the_new_name(
    tmp_path: Path, documents: Path, writing: Callable[..., Writer], how: str
) -> None:
    source = tmp_path / "scan.pdf"
    source.write_bytes(FIRST)
    writer = writing(source, how)

    outcome = safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    writer.finish()
    assert outcome.destination.read_bytes() == writer.whole
    assert not outcome.source_left
    assert not source.exists()


@NO_LINK
def test_a_disk_that_cannot_tell_keeps_the_source(
    source: Path, documents: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cannot_tell(monkeypatch)

    with pytest.raises(OrdoError, match="cannot tell whether another program"):
        safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    assert source.read_bytes() == FIRST
    assert list(documents.iterdir()) == []


# -- programs on another computer --------------------------------------------
#
# The kernel does not know them, so none is started here: a lease is granted,
# as it is on a real mount.


SHARED = "cannot tell whether a program on another computer is still writing to"


@pytest.fixture
def shared(other_fs: Path, mounted_as: Callable[..., None]) -> Path:
    """A folder that is mounted with `sshfs`, as far as ordo can tell."""
    mounted_as(other_fs, "fuse.sshfs")
    return other_fs


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
def test_a_file_on_a_shared_folder_is_not_copied_away(
    shared: Path, documents: Path, disposal: Disposal
) -> None:
    source = shared / "scan.pdf"
    source.write_bytes(FIRST)

    with pytest.raises(OrdoError, match=SHARED):
        safe_move(
            source,
            documents / "scan.pdf",
            allowed_roots=[documents],
            cross_fs_source_disposal=disposal,
        )

    assert source.read_bytes() == FIRST
    assert list(documents.iterdir()) == []


def test_a_move_inside_a_shared_folder_is_as_before(
    tmp_path: Path,
    documents: Path,
    writing: Callable[..., Writer],
    mounted_as: Callable[..., None],
) -> None:
    mounted_as(tmp_path, "fuse.sshfs")
    source = tmp_path / "scan.pdf"
    source.write_bytes(FIRST)
    writer = writing(source)

    outcome = safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    writer.finish()
    assert outcome.destination.read_bytes() == writer.whole
    assert not outcome.source_left
    assert not source.exists()


def test_a_duplicate_on_a_shared_folder_stays(shared: Path, documents: Path) -> None:
    source = shared / "scan.pdf"
    source.write_bytes(FIRST)
    (documents / "scan.pdf").write_bytes(FIRST)

    with pytest.raises(OrdoError, match=SHARED):
        safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    assert source.read_bytes() == FIRST


def test_a_trash_on_another_disk_does_not_take_a_file_from_a_shared_folder(
    shared: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    trash = tmp_path / "far" / "Trash"
    monkeypatch.setattr("ordo.trash.trash_root_for", lambda *_, **__: trash)
    source = shared / "scan.pdf"
    source.write_bytes(FIRST)

    with pytest.raises(OrdoError, match=SHARED):
        trash_file(source)

    assert source.read_bytes() == FIRST
    assert [path for path in trash.rglob("*") if path.is_file()] == []


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
def test_finishing_an_interrupted_move_leaves_the_source_on_a_shared_folder(
    shared: Path, documents: Path, tmp_path: Path, disposal: Disposal
) -> None:
    source, destination = shared / "scan.pdf", documents / "scan.pdf"
    source.write_bytes(FIRST)
    destination.write_bytes(FIRST)
    with Journal(tmp_path / "journal.sqlite3") as journal:
        row = record(journal, source, destination)
        journal.mark_claimed(
            row.id,
            destination=destination,
            deduplicated=False,
            placed_inode=destination.stat().st_ino,
        )

        report = reconcile(journal, duplicate_disposal=disposal)

        assert [result.left_at for result in report.completed] == [source]
        assert source.read_bytes() == FIRST


# -- duplicates and the trash ------------------------------------------------


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
@pytest.mark.parametrize("how", ["open", "mapped"])
def test_a_file_is_not_a_duplicate_while_it_is_being_written(
    tmp_path: Path,
    documents: Path,
    writing: Callable[..., Writer],
    how: str,
    disposal: Disposal,
) -> None:
    source = tmp_path / "scan.pdf"
    source.write_bytes(FIRST)
    (documents / "scan.pdf").write_bytes(FIRST)
    writer = writing(source, how)

    with pytest.raises(OrdoError, match="may still be writing"):
        safe_move(
            source,
            documents / "scan.pdf",
            allowed_roots=[documents],
            on_duplicate_disposal=disposal,
        )

    writer.finish()
    assert source.read_bytes() == writer.whole
    assert [path.read_bytes() for path in documents.iterdir()] == [FIRST]


@pytest.mark.parametrize("opened", ["before the copy", "during the copy"])
def test_a_trash_on_another_disk_does_not_take_a_file_in_use(
    other_fs: Path,
    tmp_path: Path,
    writing: Callable[..., Writer],
    monkeypatch: pytest.MonkeyPatch,
    opened: str,
) -> None:
    trash = tmp_path / "far" / "Trash"
    monkeypatch.setattr("ordo.trash.trash_root_for", lambda *_, **__: trash)
    source = other_fs / "scan.pdf"
    source.write_bytes(FIRST)
    writers: list[Writer] = []
    if opened == "before the copy":
        writers.append(writing(source))
    else:
        real = shutil.copyfileobj

        def copy(*args: Any) -> None:
            real(*args)
            writers.append(writing(source))

        monkeypatch.setattr(shutil, "copyfileobj", copy)

    with pytest.raises(OrdoError, match="may still be writing"):
        trash_file(source)

    [writer] = writers
    writer.finish()
    assert source.read_bytes() == writer.whole
    assert [path for path in trash.rglob("*") if path.is_file()] == []


def test_restoring_to_another_disk_keeps_a_trashed_file_in_use(
    other_fs: Path, tmp_path: Path, writing: Callable[..., Writer]
) -> None:
    original = other_fs / "scan.pdf"
    original.write_bytes(FIRST)
    trashed = trash_file(original).trashed_path
    writer = writing(trashed)

    restored = restore_from_trash(trashed, destination=tmp_path / "scan.pdf")

    writer.finish()
    assert restored.read_bytes() == FIRST
    assert trashed.read_bytes() == writer.whole
    assert info_path_for(trashed).exists()


# -- undo and recovery -------------------------------------------------------


@NO_LINK
@pytest.mark.parametrize("unsure", ["in use", "cannot tell"])
def test_undo_brings_the_file_back_and_says_where_the_other_one_is(
    source: Path,
    documents: Path,
    writing: Callable[..., Writer],
    monkeypatch: pytest.MonkeyPatch,
    unsure: str,
) -> None:
    # The other way round, as undo never writes into /dev, where `other_fs` is.
    filed, original = source, documents / "scan.pdf"
    original.write_bytes(FIRST)
    with Journal(documents.parent / "journal.sqlite3") as journal:
        row = record(journal, original, filed)
        original.unlink()
        journal.mark_applied(
            row.id,
            applied_path=filed,
            deduplicated=False,
            cross_filesystem=True,
            trash_path=None,
        )
        applied = journal.get(row.id)
        assert applied is not None
        writer = writing(filed) if unsure == "in use" else None
        if writer is None:
            cannot_tell(monkeypatch)

        result = undo_operation(applied, journal=journal)

        if writer is not None:
            writer.finish()
        assert result.reversed_, result.refusal
        assert result.left_at == filed
        assert original.read_bytes() == FIRST
        assert filed.read_bytes() == (FIRST if writer is None else writer.whole)


def test_undoing_a_duplicate_says_what_is_still_in_the_trash(
    other_fs: Path,
    documents: Path,
    tmp_path: Path,
    writing: Callable[..., Writer],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trash = tmp_path / "far" / "Trash"
    monkeypatch.setattr("ordo.trash.trash_root_for", lambda *_, **__: trash)
    source = other_fs / "scan.pdf"
    source.write_bytes(FIRST)
    (documents / "scan.pdf").write_bytes(FIRST)
    with Journal(tmp_path / "journal.sqlite3") as journal:
        row = record(journal, source, documents / "scan.pdf")
        outcome = safe_move(source, documents / "scan.pdf", allowed_roots=[documents])
        assert outcome.trash_path is not None
        journal.mark_applied(
            row.id,
            applied_path=outcome.destination,
            deduplicated=True,
            cross_filesystem=False,
            trash_path=outcome.trash_path,
        )
        applied = journal.get(row.id)
        assert applied is not None
        writer = writing(outcome.trash_path)

        result = undo_operation(applied, journal=journal)

        writer.finish()
        assert result.reversed_, result.refusal
        assert result.left_at == outcome.trash_path
        assert source.read_bytes() == FIRST
        assert outcome.trash_path.read_bytes() == writer.whole


@pytest.mark.parametrize("disposal", ["trash", "unlink"])
@pytest.mark.parametrize("how", ["open", "mapped"])
def test_finishing_an_interrupted_move_leaves_a_source_in_use(
    tmp_path: Path,
    documents: Path,
    writing: Callable[..., Writer],
    how: str,
    disposal: Disposal,
) -> None:
    source, destination = tmp_path / "scan.pdf", documents / "scan.pdf"
    source.write_bytes(FIRST)
    destination.write_bytes(FIRST)
    writer = writing(source, how)
    with Journal(tmp_path / "journal.sqlite3") as journal:
        row = record(journal, source, destination)
        journal.mark_claimed(
            row.id,
            destination=destination,
            deduplicated=False,
            placed_inode=destination.stat().st_ino,
        )

        report = reconcile(journal, duplicate_disposal=disposal)

        writer.finish()
        assert [result.left_at for result in report.completed] == [source]
        assert source.read_bytes() == writer.whole
        assert destination.read_bytes() == FIRST


# -- saying so ---------------------------------------------------------------


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home where ordo is set up to move files on its own."""
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    for name, value in {
        "HOME": home,
        "XDG_CONFIG_HOME": home / ".config",
        "XDG_DATA_HOME": home / "share",
        "ORDO_STATE_DIR": home / "share" / "ordo",
        "COLUMNS": 1000,
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    ordo("init", "--yes")
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    for old, new in {'mode = "shadow"': 'mode = "auto"', "rename = true": "rename = false"}.items():
        assert old in text
        text = text.replace(old, new)
    config.write_text(text, encoding="utf-8")
    return home


def ordo(*args: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, list(args))
    assert result.exit_code == code, result.output
    return result.output


def test_scan_says_why_a_file_was_not_moved(
    home: Path, monkeypatch: pytest.MonkeyPatch, writing: Callable[..., Writer]
) -> None:
    cannot_link(monkeypatch)
    source = home / "Downloads" / "[bold]foto.png"
    source.write_bytes(FIRST)
    writer = writing(source)

    output = ordo("scan", str(source.parent), "--apply", code=1)

    writer.finish()
    assert "1 failed" in output
    assert f"another program may still be writing to {source}" in output
    assert source.read_bytes() == writer.whole

    assert "1 moved" in ordo("scan", str(source.parent), "--apply")
    [filed] = home.rglob("*foto.png")
    assert filed.read_bytes() == writer.whole


def test_a_file_on_a_shared_folder_stays_and_the_output_says_why(home: Path, shared: Path) -> None:
    source = shared / "foto.png"
    source.write_bytes(FIRST)

    preview = ordo("scan", str(shared))
    assert "in_use" in preview
    assert "planned" not in preview
    assert f"{SHARED} {source}" in preview
    assert f"{SHARED} {source}" in ordo("scan", str(shared), "--apply", code=1)
    assert f"{SHARED} {source}" in ordo("run", str(source), code=1)

    assert source.read_bytes() == FIRST
    assert not list(home.rglob("foto.png"))


def test_undoing_a_move_to_a_shared_folder_says_that_a_copy_stays_there(
    home: Path, shared: Path
) -> None:
    source, filed = home / "Downloads" / "foto.png", shared / "foto.png"
    source.write_bytes(FIRST)
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    assert '"~/Documents/imagens"' in text
    config.write_text(text.replace('"~/Documents/imagens"', f'"{shared}"'), encoding="utf-8")
    with Journal(home / "share" / "ordo" / "journal.sqlite3") as journal:
        row = record(journal, source, filed)
        shutil.move(source, filed)
        journal.mark_applied(
            row.id,
            applied_path=filed,
            deduplicated=False,
            cross_filesystem=True,
            trash_path=None,
        )

    output = ordo("undo", str(row.id))

    assert "restored to ~/Downloads/foto.png" in output
    assert (
        f"there is still a file at {filed}: cannot tell whether a program on another computer "
        "is still writing to it, so it was left in place."
    ) in output
    assert "changed by another program" not in output
    assert source.read_bytes() == filed.read_bytes() == FIRST


@pytest.mark.parametrize("folder", ["existing folder", "new folder"])
@pytest.mark.parametrize("unsure", ["in use", "cannot tell"])
def test_the_preview_says_what_a_move_to_another_disk_would(
    home: Path,
    other_fs: Path,
    monkeypatch: pytest.MonkeyPatch,
    writing: Callable[..., Writer],
    *,
    unsure: str,
    folder: str,
) -> None:
    documents = home / "Documents"
    if folder == "new folder":
        # And the one above it, as when the whole destination is new.
        shutil.rmtree(documents)
    source = other_fs / "foto.png"
    source.write_bytes(FIRST)
    assert "planned" in ordo("scan", str(other_fs))
    if unsure == "in use":
        writing(source)
        reason = f"another program may still be writing to {source}"
    else:
        cannot_tell(monkeypatch)
        reason = f"cannot tell whether another program is still writing to {source}"

    preview = ordo("scan", str(other_fs))

    assert "in_use" in preview
    assert "planned" not in preview
    assert reason in preview
    assert documents.exists() == (folder == "existing folder")
    assert reason in ordo("scan", str(other_fs), "--apply", code=1)
    assert source.read_bytes() == FIRST


@pytest.mark.parametrize("unsure", ["in use", "cannot tell"])
def test_a_file_in_use_that_waits_for_approval_shows_where_it_would_go(
    home: Path,
    other_fs: Path,
    monkeypatch: pytest.MonkeyPatch,
    writing: Callable[..., Writer],
    unsure: str,
) -> None:
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace('mode = "auto"', 'mode = "assisted"'), encoding="utf-8")
    source = other_fs / "foto.png"
    source.write_bytes(FIRST)
    if unsure == "in use":
        writing(source)
    else:
        cannot_tell(monkeypatch)

    output = ordo("scan", str(other_fs), "--apply")

    assert "awaiting_approval" in output
    assert (
        "~/Documents/imagens/foto.png (the move waits for approval; "
        "another program may still be writing to the file)"
    ) in output
    assert "left in place" not in output
    assert "1 move(s) above are waiting for you" in output
    assert source.read_bytes() == FIRST


def test_the_preview_says_so_for_a_duplicate_on_the_same_disk(
    home: Path, writing: Callable[..., Writer]
) -> None:
    source = home / "Downloads" / "foto.png"
    source.write_bytes(FIRST)
    (home / "Documents" / "imagens" / "foto.png").write_bytes(FIRST)
    assert "duplicate" in ordo("scan", str(source.parent))
    writing(source)

    assert "in_use" in ordo("scan", str(source.parent))
    assert "may still be writing" in ordo("scan", str(source.parent), "--apply", code=1)


def test_the_preview_of_a_move_on_one_disk_is_as_before(
    home: Path, writing: Callable[..., Writer]
) -> None:
    source = home / "Downloads" / "foto.png"
    source.write_bytes(FIRST)
    writer = writing(source)

    assert "planned" in ordo("scan", str(source.parent))
    assert "1 moved" in ordo("scan", str(source.parent), "--apply")

    writer.finish()
    assert (home / "Documents" / "imagens" / "foto.png").read_bytes() == writer.whole


def test_a_file_that_stays_does_not_take_a_name_in_the_preview(
    home: Path, other_fs: Path, writing: Callable[..., Writer]
) -> None:
    config = home / ".config" / "ordo" / "config.toml"
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace("rename = false", "rename = true"), encoding="utf-8")
    (other_fs / "Foto.png").write_bytes(FIRST)
    (other_fs / "foto.png").write_bytes(REST)
    assert "foto-2.png" in ordo("scan", str(other_fs))
    writing(other_fs / "Foto.png")

    assert "foto-2.png" not in ordo("scan", str(other_fs))
    ordo("scan", str(other_fs), "--apply", code=1)
    [filed] = (home / "Documents" / "imagens").iterdir()
    assert filed.read_bytes() == REST
    assert "foto-2" not in filed.name
