"""Organizing into, and inside, a disk that has no hard links.

That is how most USB sticks and memory cards are formatted: FAT or exFAT.  Hard
links are refused here the way they are there, and everything else is real.
What another program does at the last moment is forced to happen right then.

An interrupted move, a source that changes meanwhile and a file still being
written are in the files about those, which repeat their tests for such a disk.
"""

from __future__ import annotations

import errno
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from ordo.config.models import Category, Config, Triage
from ordo.errors import FileSystemError, SourceChangedError
from ordo.journal.store import Journal, OperationRecord, PlannedOperation
from ordo.pipeline.executor import execute
from ordo.pipeline.undo import undo_operation
from ordo.safety import naming
from ordo.safety.forbidden import FORBIDDEN_PREFIXES
from ordo.safety.fsops import HASH_ALGORITHM, hash_file, safe_move

OURS = b"conteudo da nota fiscal"
THEIRS = b"outro documento"

pytestmark = pytest.mark.usefixtures("no_hard_links")


@pytest.fixture
def documents(tmp_path: Path) -> Path:
    folder = tmp_path / "Documents"
    folder.mkdir()
    return folder


@pytest.fixture(params=["inside the disk", "from another disk"])
def source(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path
    if request.param == "from another disk":
        root = request.getfixturevalue("other_fs")
        # It is under /dev, where undo would otherwise refuse to put anything.
        allowed = tuple(prefix for prefix in FORBIDDEN_PREFIXES if str(prefix) != "/dev")
        monkeypatch.setattr("ordo.safety.forbidden.FORBIDDEN_PREFIXES", allowed)
    return saved(root / "Downloads" / "scan.pdf")


@pytest.fixture
def inside(tmp_path: Path) -> Path:
    return saved(tmp_path / "Downloads" / "scan.pdf")


def saved(path: Path) -> Path:
    path.parent.mkdir()
    path.write_bytes(OURS)
    return path


def just_before_the_rename(
    monkeypatch: pytest.MonkeyPatch, act: Callable[[], object], *, times: int = 1
) -> None:
    """Do `act` when nothing is left to do but the rename itself."""
    real = naming._renameat2
    left = [act] * times

    def rename(*args: Any) -> None:
        if left:
            left.pop()()
        real(*args)

    monkeypatch.setattr(naming, "_renameat2", rename)


def refuse_renames(monkeypatch: pytest.MonkeyPatch, code: int) -> None:
    def refuse(*_: object) -> None:
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(naming, "_renameat2", refuse)


def organize(journal: Journal, source: Path, documents: Path) -> OperationRecord:
    digest, size = hash_file(source)
    plan = PlannedOperation(
        source_path=source,
        planned_path=documents / "nota.pdf",
        content_hash=digest,
        hash_algorithm=HASH_ALGORITHM,
        size_bytes=size,
        mtime_ns=source.stat().st_mtime_ns,
        category="nf",
        decided_by="rule",
        mode="auto",
    )
    config = Config(
        mode="auto",
        categories=(Category(slug="nf", label="Notas", destination=documents),),
        triage=Triage(destination=documents / "triagem"),
    )
    execute(plan, journal=journal, config=config)
    return journal.recent(limit=1)[0]


@pytest.mark.parametrize("existing", [{}, {"nota.pdf": THEIRS}], ids=["free", "taken"])
def test_a_file_is_organized_and_brought_back(
    source: Path, documents: Path, tmp_path: Path, existing: dict[str, bytes]
) -> None:
    for name, content in existing.items():
        (documents / name).write_bytes(content)
    with Journal(tmp_path / "journal.sqlite3") as journal:
        record = organize(journal, source, documents)

        assert record.state == "applied", record.error
        assert record.final_path.read_bytes() == OURS
        assert record.final_path.name == ("nota-2.pdf" if existing else "nota.pdf")
        assert not source.exists()

        result = undo_operation(record, journal=journal)

    assert result.reversed_, result.refusal
    assert source.read_bytes() == OURS
    assert {path.name: path.read_bytes() for path in documents.iterdir()} == existing


def test_a_duplicate_goes_to_the_trash_and_comes_back(
    source: Path, documents: Path, tmp_path: Path
) -> None:
    (documents / "nota.pdf").write_bytes(OURS)
    with Journal(tmp_path / "journal.sqlite3") as journal:
        record = organize(journal, source, documents)
        assert record.deduplicated
        assert not source.exists()

        assert undo_operation(record, journal=journal).reversed_

    assert source.read_bytes() == OURS
    assert (documents / "nota.pdf").read_bytes() == OURS


# -- never overwriting ------------------------------------------------------


@pytest.mark.parametrize("times", [1, 2])
def test_a_file_saved_at_the_last_moment_is_kept(
    source: Path, documents: Path, monkeypatch: pytest.MonkeyPatch, times: int
) -> None:
    names = iter(["scan.pdf", "scan-2.pdf"])
    just_before_the_rename(
        monkeypatch, lambda: (documents / next(names)).write_bytes(THEIRS), times=times
    )

    outcome = safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    final = f"scan-{times + 1}.pdf"
    expected = dict.fromkeys(["scan.pdf", "scan-2.pdf"][:times], THEIRS) | {final: OURS}
    assert {path.name: path.read_bytes() for path in documents.iterdir()} == expected
    assert outcome.destination == documents / final
    assert outcome.renamed_to_avoid_collision
    assert not source.exists()


@pytest.mark.parametrize("code", [errno.EINVAL, errno.ENOSYS])
def test_a_disk_that_could_overwrite_a_file_is_refused(
    source: Path, documents: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    refuse_renames(monkeypatch, code)
    with Journal(tmp_path / "journal.sqlite3") as journal:
        record = organize(journal, source, documents)

    assert record.state == "failed"
    assert "cannot guarantee that a file already there is not overwritten" in (record.error or "")
    assert source.read_bytes() == OURS
    assert list(documents.iterdir()) == []


# -- the source, when it is renamed itself ----------------------------------


def replace(path: Path) -> None:
    fresh = path.with_name("being-saved.part")
    fresh.write_bytes(THEIRS)
    fresh.replace(path)


def test_a_file_that_took_the_name_of_the_source_is_put_back(
    inside: Path, documents: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    just_before_the_rename(monkeypatch, lambda: replace(inside))

    with pytest.raises(SourceChangedError, match="replaced by another program"):
        safe_move(inside, documents / "scan.pdf", allowed_roots=[documents])

    assert inside.read_bytes() == THEIRS
    assert list(documents.iterdir()) == []


def test_a_file_that_cannot_be_put_back_is_where_the_message_says(
    inside: Path, documents: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = naming._renameat2
    saves: list[Callable[[], object]] = [
        lambda: replace(inside),
        lambda: inside.write_bytes(b"yet another"),
    ]

    def rename(*args: Any) -> None:
        saves.pop(0)()
        real(*args)

    monkeypatch.setattr(naming, "_renameat2", rename)

    with pytest.raises(SourceChangedError, match=r"now called scan\.pdf"):
        safe_move(inside, documents / "scan.pdf", allowed_roots=[documents])

    assert inside.read_bytes() == b"yet another"
    assert (documents / "scan.pdf").read_bytes() == THEIRS


@pytest.mark.parametrize("name_taken", [False, True], ids=["name free", "name taken"])
def test_a_folder_that_cannot_be_flushed_does_not_cost_the_file(
    inside: Path, documents: Path, monkeypatch: pytest.MonkeyPatch, name_taken: bool
) -> None:
    def fail(_fd: int) -> None:
        if name_taken:
            inside.write_bytes(THEIRS)
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    monkeypatch.setattr(os, "fsync", fail)

    with pytest.raises(FileSystemError, match="cannot flush") as failure:
        safe_move(inside, documents / "scan.pdf", allowed_roots=[documents])

    destination = documents / "scan.pdf"
    if name_taken:
        assert inside.read_bytes() == THEIRS
        assert destination.read_bytes() == OURS
        assert f"the file is at {destination}" in str(failure.value)
    else:
        assert inside.read_bytes() == OURS
        assert not destination.exists()


# -- a disk that is pulled out ----------------------------------------------


@pytest.mark.parametrize("fails", [False, True], ids=["flushed", "cannot be flushed"])
def test_the_new_name_is_on_the_disk_before_the_original_goes(
    other_fs: Path, documents: Path, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    source = saved(other_fs / "Downloads" / "scan.pdf")
    destination = documents / "scan.pdf"
    seen: list[tuple[bytes, bytes]] = []

    def syncfs(_fd: int) -> None:
        seen.append((source.read_bytes(), destination.read_bytes()))
        if fails:
            raise OSError(errno.EIO, os.strerror(errno.EIO))

    monkeypatch.setattr(naming, "_syncfs", syncfs)

    if fails:
        with pytest.raises(FileSystemError, match="cannot flush"):
            safe_move(source, destination, allowed_roots=[documents])
    else:
        safe_move(source, destination, allowed_roots=[documents])

    assert seen == [(OURS, OURS)]
    assert source.exists() is fails
    assert destination.exists() is not fails


@pytest.mark.parametrize("fails", [False, True], ids=["flushed", "cannot be flushed"])
def test_the_new_name_of_a_file_moved_inside_the_disk_is_flushed(
    inside: Path, documents: Path, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    destination = documents / "scan.pdf"
    seen: list[bytes] = []

    def syncfs(_fd: int) -> None:
        seen.append(destination.read_bytes())
        if fails:
            raise OSError(errno.EIO, os.strerror(errno.EIO))

    monkeypatch.setattr(naming, "_syncfs", syncfs)

    if fails:
        with pytest.raises(FileSystemError, match="cannot flush"):
            safe_move(inside, destination, allowed_roots=[documents])
    else:
        safe_move(inside, destination, allowed_roots=[documents])

    assert seen == [OURS]
    assert inside.exists() is fails
    assert destination.exists() is not fails


def test_a_disk_that_does_not_let_the_user_set_permissions_still_works(
    other_fs: Path, documents: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As FAT, when it is mounted for every user."""

    def refuse(*_: object) -> None:
        raise PermissionError(errno.EPERM, os.strerror(errno.EPERM))

    source = saved(other_fs / "Downloads" / "scan.pdf")
    monkeypatch.setattr(os, "fchmod", refuse)

    outcome = safe_move(source, documents / "scan.pdf", allowed_roots=[documents])

    assert outcome.destination.read_bytes() == OURS
    assert not source.exists()
