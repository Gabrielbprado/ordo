"""Tests for crash reconciliation.

Each test sets up the filesystem exactly as a crash at a particular instant
would leave it, then asserts that reconciliation restores the invariant: the
content exists in exactly one live place, and the journal says where.
"""

from __future__ import annotations

import errno
import os
import shutil
import time
from collections.abc import Callable, Iterator
from importlib import import_module
from pathlib import Path

import pytest

from ordo.errors import LastCopyError
from ordo.journal.reconcile import reconcile
from ordo.journal.store import Journal, OperationRecord, PlannedOperation
from ordo.pipeline.undo import undo_operation
from ordo.safety.fsops import HASH_ALGORITHM, confirm_kept, hash_file
from ordo.trash import trash_file

CONTENT = "conteudo da nota fiscal"

#: The module.  Its package has a function of the same name.
RECONCILE = import_module("ordo.journal.reconcile")

#: The steps in which these keep modification times.
FAT_STEP = 2_000_000_000
EXFAT_STEP = 10_000_000


@pytest.fixture
def workspace(tmp_path: Path) -> tuple[Path, Path]:
    downloads = tmp_path / "Downloads"
    documents = tmp_path / "Documentos"
    downloads.mkdir()
    documents.mkdir()
    return downloads, documents


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[Journal]:
    with Journal(tmp_path / "journal.sqlite3") as opened:
        yield opened


def pending_operation(
    journal: Journal, source: Path, destination: Path, *, content: str = CONTENT
) -> int:
    """Write the journal row exactly as the executor would, before moving."""
    probe = source if source.exists() else destination
    digest, size = hash_file(probe)
    record = journal.record(
        PlannedOperation(
            source_path=source,
            planned_path=destination,
            content_hash=digest,
            hash_algorithm=HASH_ALGORITHM,
            size_bytes=size,
            mtime_ns=probe.stat().st_mtime_ns,
            category="nf",
            decided_by="rule",
            mode="auto",
        ),
        state="pending",
    )
    return record.id


def place(journal: Journal, operation_id: int, destination: Path) -> None:
    """Leave a finished copy at `destination`, noted in the journal as ordo's."""
    destination.write_text(CONTENT, encoding="utf-8")
    journal.mark_claimed(
        operation_id,
        destination=destination,
        deduplicated=False,
        placed_inode=destination.stat().st_ino,
    )


class TestCrashAfterTheMoveCompleted:
    def test_marks_the_operation_applied(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        destination = documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)

        # The crash happened between the move and the journal update.
        source.rename(destination)

        report = reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert stored.state == "applied"
        assert stored.applied_path == destination
        assert len(report.completed) == 1
        assert report.unresolved == []

    def test_finds_the_numbered_variant_the_move_actually_claimed(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        # A collision meant the file landed at nota-2.pdf, and the journal
        # only ever recorded the planned name.
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        (documents / "nota.pdf").write_text("outro arquivo", encoding="utf-8")
        operation_id = pending_operation(journal, source, documents / "nota.pdf")

        source.rename(documents / "nota-2.pdf")

        reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert stored.state == "applied"
        assert stored.applied_path == documents / "nota-2.pdf"

    def test_does_not_mistake_a_same_sized_different_file_for_the_move(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, documents / "nota.pdf")

        # Something else wrote a file of the same size at the destination.
        (documents / "nota.pdf").write_text("x" * len(CONTENT), encoding="utf-8")

        reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert stored.state == "failed", "only a hash match counts as the move having happened"
        assert source.exists()


class TestCrashBetweenCopyAndSourceRemoval:
    def test_removes_the_verified_leftover_source(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        destination = documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)

        # The cross-device copy finished but the source was never unlinked.
        place(journal, operation_id, destination)

        reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert stored.state == "applied"
        assert destination.read_text(encoding="utf-8") == CONTENT
        assert not source.exists(), "the duplicate must not be left behind"

    @pytest.mark.parametrize("disposal", ["trash", "unlink"])
    def test_the_source_stays_while_the_copy_may_not_be_on_the_disk(
        self,
        journal: Journal,
        workspace: tuple[Path, Path],
        monkeypatch: pytest.MonkeyPatch,
        disposal: str,
    ) -> None:
        downloads, documents = workspace
        source, destination = downloads / "nota.pdf", documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)
        place(journal, operation_id, destination)

        def fail(_fd: int) -> None:
            raise OSError(errno.EIO, os.strerror(errno.EIO))

        monkeypatch.setattr("ordo.safety.naming._syncfs", fail)

        assert len(reconcile(journal, duplicate_disposal=disposal).unresolved) == 1
        assert source.read_text(encoding="utf-8") == CONTENT
        assert len(journal.pending()) == 1

    def test_can_send_the_leftover_source_to_the_trash_instead(
        self, journal: Journal, workspace: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        downloads, documents = workspace
        monkeypatch.setenv("XDG_DATA_HOME", str(documents.parent / "xdg"))
        source = downloads / "nota.pdf"
        destination = documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)
        place(journal, operation_id, destination)

        reconcile(journal, duplicate_disposal="trash")

        assert not source.exists()
        trashed = documents.parent / "xdg" / "Trash" / "files" / "nota.pdf"
        assert trashed.read_text(encoding="utf-8") == CONTENT

    def test_a_source_that_cannot_be_removed_is_tried_again_next_time(
        self, journal: Journal, workspace: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        downloads, documents = workspace
        data_home = documents.parent / "xdg"
        monkeypatch.setenv("XDG_DATA_HOME", str(data_home))
        names = ["primeira.pdf", "segunda.pdf"]
        for name in names:
            (downloads / name).write_text(CONTENT, encoding="utf-8")
            operation_id = pending_operation(journal, downloads / name, documents / name)
            place(journal, operation_id, documents / name)
        data_home.write_text("a file where the trash folder should go", encoding="utf-8")

        blocked = reconcile(journal, duplicate_disposal="trash")

        assert len(blocked.unresolved) == 2
        assert len(journal.pending()) == 2
        assert sorted(path.name for path in downloads.iterdir()) == names
        assert sorted(path.name for path in documents.iterdir()) == names

        data_home.unlink()
        retried = reconcile(journal, duplicate_disposal="trash")

        assert len(retried.completed) == 2
        assert list(downloads.iterdir()) == []
        assert sorted(path.name for path in documents.iterdir()) == names

    def test_leaves_a_source_that_changed_since_the_move_began(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        destination = documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)

        place(journal, operation_id, destination)
        source.write_text("o usuario reescreveu este arquivo", encoding="utf-8")

        reconcile(journal)

        assert source.exists(), "a file that is no longer the recorded one is not ours to remove"
        assert source.read_text(encoding="utf-8") == "o usuario reescreveu este arquivo"


class TestCrashWhileRecovering:
    """`ordo doctor` was cleaning up, and was itself stopped."""

    @pytest.fixture
    def trashed(
        self, journal: Journal, workspace: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
    ) -> Path:
        """Where it had just sent the source."""
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        place(
            journal,
            pending_operation(journal, source, documents / "nota.pdf"),
            documents / "nota.pdf",
        )
        went_to: list[Path] = []

        def stop(_source: Path, _kept_at: Path, trashed_at: Path, *_: str) -> None:
            went_to.append(trashed_at)
            raise KeyboardInterrupt

        with monkeypatch.context() as patch:
            patch.setattr(RECONCILE, "confirm_kept", stop)
            with pytest.raises(KeyboardInterrupt):
                reconcile(journal, duplicate_disposal="trash")
        assert not source.exists()
        return went_to[0]

    @pytest.mark.parametrize("name_is", ["free", "taken", "a folder", "a link"])
    def test_the_next_run_knows_where_the_source_is(
        self, journal: Journal, workspace: tuple[Path, Path], trashed: Path, name_is: str
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        other = downloads / "outra.pdf"
        other.write_text("outra coisa", encoding="utf-8")
        if name_is == "taken":
            other.rename(source)
        elif name_is == "a folder":
            source.mkdir()
        elif name_is == "a link":
            source.symlink_to(other)

        report = reconcile(journal, duplicate_disposal="trash")

        record = journal.recent(limit=1)[0]
        assert (record.state, record.trash_path) == ("applied", trashed)
        original_at = None if name_is == "free" else trashed
        assert [result.original_at for result in report.completed] == [original_at]

        result = undo_operation(record, journal=journal)
        assert result.restored_to is not None
        assert result.restored_to.read_text(encoding="utf-8") == CONTENT
        assert not (documents / "nota.pdf").exists()
        if name_is != "free":
            assert result.restored_to != source
            assert source.is_dir() or source.read_text(encoding="utf-8") == "outra coisa"

    def test_a_copy_that_goes_away_meanwhile_is_not_reported_as_there(
        self,
        journal: Journal,
        workspace: tuple[Path, Path],
        trashed: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Right after it was looked at.  The file in the trash does not stand in for it."""
        copy = workspace[1] / "nota.pdf"
        record = journal.recent(limit=1)[0]
        journal.mark_claimed(record.id, destination=copy, deduplicated=True, trash_path=trashed)
        monkeypatch.setattr(RECONCILE, "confirm_kept", lambda *_: copy.unlink())

        report = reconcile(journal, duplicate_disposal="trash")

        assert not report.completed
        assert [str(trashed) in result.detail for result in report.unresolved] == [True]
        assert journal.recent(limit=1)[0].state == "failed"
        assert trashed.read_text(encoding="utf-8") == CONTENT


class TestWhileAnotherProcessPutsAFileBack:
    """`ordo doctor` finds a finished copy that has not got its name yet.

    On FAT it has the date of the original in every way.  Here `now` is later.
    """

    @pytest.fixture
    def leftover(self, journal: Journal, workspace: tuple[Path, Path]) -> Path:
        """What an interrupted copy of another file from the same folder left there."""
        downloads, documents = workspace
        other = downloads / "outra.pdf"
        other.write_text(CONTENT.upper(), encoding="utf-8")
        pending_operation(journal, other, documents / "outra.pdf")
        leftover = downloads / ".ordo-tmp-deadbeef"
        leftover.write_text(CONTENT.upper()[:5], encoding="utf-8")
        return leftover

    @staticmethod
    def doctor_after(
        copying: str, journal: Journal, patch: pytest.MonkeyPatch, *, running: int | None = None
    ) -> list[Path]:
        """Run it once the function `copying` is done; the files that it removes."""
        hold = Journal.hold
        module, _, name = copying.rpartition(".")
        real: Callable[..., object] = getattr(import_module(module), name)
        removed: list[Path] = []

        def copy(*args: object) -> object:
            made = real(*args)
            report = reconcile(journal, now=time.time() + 7200)
            assert len(report.rolled_back) == 1
            removed.extend(report.removed_temp_files)
            return made

        def link(*_args: object, **_options: object) -> None:
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

        # What another process holding it looks like from here.
        patch.setattr(Journal, "hold", lambda self, row: row != running and hold(self, row))
        patch.setattr(copying, copy)
        patch.setattr(os, "link", link)
        return removed

    def test_an_undo_gets_to_its_end(
        self,
        journal: Journal,
        workspace: tuple[Path, Path],
        leftover: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        source, destination = workspace[0] / "nota.pdf", workspace[1] / "nota.pdf"
        destination.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)
        journal.mark_applied(operation_id, applied_path=destination)
        record = journal.get(operation_id)
        assert record is not None
        removed = self.doctor_after("ordo.safety.fsops._copy_to_temp", journal, monkeypatch)

        result = undo_operation(record, journal=journal)

        assert (result.reversed_, result.refusal) == (True, None)
        assert source.read_text(encoding="utf-8") == CONTENT
        assert removed == [leftover]

    def test_a_move_that_takes_the_file_out_of_the_trash_gets_to_its_end(
        self,
        journal: Journal,
        workspace: tuple[Path, Path],
        leftover: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The journal says that it runs, so nothing in the folder is touched."""
        source, destination = workspace[0] / "nota.pdf", workspace[1] / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        record = journal.get(pending_operation(journal, source, destination))
        assert record is not None
        trashed = trash_file(
            source,
            before_move=lambda path: journal.mark_claimed(
                record.id, destination=destination, deduplicated=True, trash_path=path
            ),
        ).trashed_path
        removed = self.doctor_after(
            "ordo.trash._copy_to_new_file", journal, monkeypatch, running=record.id
        )

        with pytest.raises(LastCopyError) as stopped:
            confirm_kept(source, destination, trashed, record.content_hash, record.hash_algorithm)

        assert stopped.value.trashed_at is None
        assert source.read_text(encoding="utf-8") == CONTENT
        assert removed == []
        assert leftover.exists()


class TestFileSomebodyElseSavedThere:
    """The journal names the destination, but the file there is not ordo's."""

    @pytest.mark.parametrize("disposal", ["trash", "unlink"])
    @pytest.mark.parametrize("noted", [True, False], ids=["noted", "earlier version"])
    def test_both_files_stay_when_the_source_is_still_there(
        self,
        journal: Journal,
        workspace: tuple[Path, Path],
        disposal: str,
        noted: bool,
    ) -> None:
        downloads, documents = workspace
        source, destination = downloads / "nota.pdf", documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)
        journal.mark_claimed(
            operation_id,
            destination=destination,
            deduplicated=False,
            placed_inode=source.stat().st_ino if noted else None,
        )
        destination.write_text(CONTENT, encoding="utf-8")

        reconcile(journal, duplicate_disposal=disposal)

        assert source.read_text(encoding="utf-8") == CONTENT
        assert destination.read_text(encoding="utf-8") == CONTENT
        stored = journal.get(operation_id)
        assert stored is not None
        assert (stored.state, stored.applied_path) == ("failed", None)

    def test_undo_does_not_take_it_when_the_source_is_gone(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source, destination = downloads / "nota.pdf", documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)
        journal.mark_claimed(
            operation_id,
            destination=destination,
            deduplicated=False,
            placed_inode=source.stat().st_ino,
        )
        destination.write_text(CONTENT, encoding="utf-8")
        source.unlink()

        reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert (stored.state, stored.applied_path) == ("applied", destination)
        assert not undo_operation(stored, journal=journal).reversed_
        assert destination.read_text(encoding="utf-8") == CONTENT

    def test_undo_does_not_take_a_copy_with_another_date(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        """Saved separately on a FAT disk, which rounds that date as well."""
        downloads, documents = workspace
        source, destination = downloads / "nota.pdf", documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)
        journal.mark_claimed(
            operation_id, destination=destination, deduplicated=False, placed_inode=1
        )
        destination.write_text(CONTENT, encoding="utf-8")
        rounded = source.stat().st_mtime_ns // FAT_STEP * FAT_STEP + FAT_STEP
        os.utime(destination, ns=(rounded, rounded))
        source.unlink()

        reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert not undo_operation(stored, journal=journal).reversed_
        assert destination.read_text(encoding="utf-8") == CONTENT

    def test_a_link_to_the_source_is_recognised_without_a_note(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        """An earlier version stopped halfway, on one filesystem."""
        downloads, documents = workspace
        source, destination = downloads / "nota.pdf", documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)
        journal.mark_claimed(operation_id, destination=destination, deduplicated=False)
        destination.hardlink_to(source)

        reconcile(journal)

        assert not source.exists()
        assert destination.read_text(encoding="utf-8") == CONTENT
        stored = journal.get(operation_id)
        assert stored is not None
        assert undo_operation(stored, journal=journal).reversed_
        assert source.read_text(encoding="utf-8") == CONTENT


class TestDiskThatNumbersItsFilesAnew:
    """FAT and exFAT do, each time the disk is plugged in."""

    @pytest.fixture(autouse=True)
    def _on_fat(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(RECONCILE, "_is_on_fat", lambda _info: True)

    @pytest.mark.parametrize("step", [FAT_STEP, EXFAT_STEP], ids=["FAT", "exFAT"])
    def test_a_move_interrupted_before_that_can_still_be_undone(
        self, journal: Journal, workspace: tuple[Path, Path], step: int
    ) -> None:
        downloads, documents = workspace
        source, destination = downloads / "nota.pdf", documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        os.utime(source, ns=(1_700_000_001_987_654_321, 1_700_000_001_987_654_321))
        operation_id = pending_operation(journal, source, destination)
        place(journal, operation_id, destination)
        source.unlink()
        # The same file, as it looks after the disk was taken out and put back.
        again = documents / "again"
        again.write_text(CONTENT, encoding="utf-8")
        rounded = 1_700_000_001_987_654_321 // step * step
        os.utime(again, ns=(rounded, rounded))
        again.replace(destination)

        report = reconcile(journal)

        assert len(report.completed) == 1
        stored = journal.get(operation_id)
        assert stored is not None
        assert undo_operation(stored, journal=journal).reversed_
        assert source.read_text(encoding="utf-8") == CONTENT
        assert not destination.exists()

    def test_undo_does_not_take_a_move_that_was_finished_by_hand(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        """ordo's own copy still has its temporary name, so it never got the other."""
        stored = finished_by_hand(journal, workspace)
        destination = stored.final_path

        assert not undo_operation(stored, journal=journal).reversed_
        assert [path.name for path in destination.parent.iterdir()] == [destination.name]
        assert destination.read_text(encoding="utf-8") == CONTENT


def finished_by_hand(journal: Journal, workspace: tuple[Path, Path]) -> OperationRecord:
    """ordo dies just before its copy gets the announced name; `cp -p` and `rm` do the rest."""
    downloads, documents = workspace
    source, destination = downloads / "nota.pdf", documents / "nota.pdf"
    source.write_text(CONTENT, encoding="utf-8")
    os.utime(source, (1_700_000_000, 1_700_000_000))
    operation_id = pending_operation(journal, source, destination)
    temporary = documents / ".ordo-tmp-deadbeef"
    shutil.copy2(source, temporary)
    journal.mark_claimed(
        operation_id,
        destination=destination,
        deduplicated=False,
        placed_inode=temporary.stat().st_ino,
    )
    shutil.copy2(source, destination)
    source.unlink()

    report = reconcile(journal, now=time.time() + 7200)

    assert report.removed_temp_files == [temporary], "the file at the destination holds the same"
    stored = journal.get(operation_id)
    assert stored is not None
    return stored


def test_a_date_says_nothing_on_a_disk_that_keeps_its_numbers(
    journal: Journal, workspace: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(RECONCILE, "_unnamed_copy", lambda *_: None)
    stored = finished_by_hand(journal, workspace)

    assert not undo_operation(stored, journal=journal).reversed_
    assert stored.final_path.read_text(encoding="utf-8") == CONTENT


class TestFileThatMayHaveBeenThereBefore:
    """Rows that do not say ordo placed the file, as older versions wrote them."""

    @pytest.mark.parametrize("disposal", ["trash", "unlink"])
    def test_leaves_both_files_when_the_source_is_still_there(
        self, journal: Journal, workspace: tuple[Path, Path], disposal: str
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        existing = documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        existing.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, existing)

        reconcile(journal, duplicate_disposal=disposal)

        assert source.read_text(encoding="utf-8") == CONTENT
        assert existing.read_text(encoding="utf-8") == CONTENT
        stored = journal.get(operation_id)
        assert stored is not None
        assert stored.state == "failed"

    def test_undo_leaves_the_file_when_the_source_is_gone(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        existing = documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        existing.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, existing)
        source.unlink()

        reconcile(journal)
        stored = journal.get(operation_id)
        assert stored is not None
        result = undo_operation(stored, journal=journal)

        assert existing.read_text(encoding="utf-8") == CONTENT
        assert not result.reversed_
        assert str(existing) in (result.refusal or "")


class TestCrashBeforeAnythingHappened:
    def test_rolls_the_operation_back(self, journal: Journal, workspace: tuple[Path, Path]) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, documents / "nota.pdf")

        report = reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert stored.state == "failed"
        assert source.read_text(encoding="utf-8") == CONTENT
        assert len(report.rolled_back) == 1

    def test_missing_destination_directory_is_not_fatal(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, documents / "sumiu" / "nota.pdf")

        reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert stored.state == "failed"
        assert source.exists()


class TestFileAlreadyAtItsDestination:
    def test_a_file_that_is_its_own_destination_is_left_alone(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        _, documents = workspace
        source = documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, source)

        reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert stored.state == "failed"
        assert source.read_text(encoding="utf-8") == CONTENT


class TestContentMissingEverywhere:
    def test_is_reported_rather_than_guessed_at(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, documents / "nota.pdf")

        # Something outside ordo took the file away.
        source.unlink()

        report = reconcile(journal)

        stored = journal.get(operation_id)
        assert stored is not None
        assert stored.state == "failed"
        assert stored.error is not None
        assert "something other than ordo" in stored.error
        assert len(report.unresolved) == 1


def only_copy(journal: Journal, workspace: tuple[Path, Path]) -> Path:
    """An interrupted move that left the file under its temporary name, and only there."""
    downloads, documents = workspace
    source = downloads / "nota.pdf"
    source.write_text(CONTENT, encoding="utf-8")
    pending_operation(journal, source, documents / "nota.pdf")
    return source.rename(documents / ".ordo-tmp-deadbeef")


class TestTemporaryFileSweep:
    def test_removes_abandoned_temporaries(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        pending_operation(journal, source, documents / "nota.pdf")

        orphan = documents / ".ordo-tmp-deadbeef"
        orphan.write_text(CONTENT[:5], encoding="utf-8")

        report = reconcile(journal, now=time.time() + 7200)

        assert not orphan.exists()
        assert report.removed_temp_files == [orphan]

    @pytest.mark.parametrize("content", ["", CONTENT[:5]], ids=["empty", "cut short"])
    def test_one_in_the_folder_of_the_source_is_removed_too(
        self, journal: Journal, workspace: tuple[Path, Path], content: str
    ) -> None:
        """`is_same_folder` makes an empty one there, and an undo makes a copy."""
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        pending_operation(journal, source, documents / "nota.pdf")
        orphan = downloads / ".ordo-tmp-deadbeef"
        orphan.write_text(content, encoding="utf-8")

        report = reconcile(journal, now=time.time() + 7200)

        assert report.removed_temp_files == [orphan]
        assert not orphan.exists()
        assert source.read_text(encoding="utf-8") == CONTENT

    @pytest.mark.parametrize("known", [True, False], ids=["known", "forgotten"])
    def test_the_only_copy_in_the_folder_of_the_source_is_kept(
        self, journal: Journal, workspace: tuple[Path, Path], known: bool
    ) -> None:
        """What an undo leaves if it is stopped, and the trash is emptied after that."""
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, documents / "nota.pdf")
        journal.mark_applied(
            operation_id,
            applied_path=documents / "nota.pdf",
            trash_path=downloads.parent / "trashed.pdf",
        )
        if not known:
            assert journal.purge_older_than(0) == 1
        temporary = source.rename(downloads / ".ordo-tmp-deadbeef")
        other = downloads / "outra.pdf"
        other.write_text(CONTENT.upper() * 2, encoding="utf-8")
        pending_operation(journal, other, documents / "outra.pdf")

        report = reconcile(journal, now=time.time() + 7200)

        assert (report.only_copies if known else report.unknown_files) == [temporary]
        assert report.removed_temp_files == []
        assert temporary.read_text(encoding="utf-8") == CONTENT

    def test_leaves_recent_temporaries_alone(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        # A temporary that is seconds old may belong to a move happening right
        # now in another process.
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        pending_operation(journal, source, documents / "nota.pdf")

        fresh = documents / ".ordo-tmp-inflight"
        fresh.write_text("copia em andamento", encoding="utf-8")
        # Once written, the copy takes the date of the original.
        finished = documents / ".ordo-tmp-finished"
        finished.write_text("copia pronta", encoding="utf-8")
        old = time.time() - 7200
        os.utime(finished, (old, old))

        report = reconcile(journal)

        assert fresh.exists()
        assert finished.exists()
        assert report.removed_temp_files == []

    @pytest.mark.parametrize("applied", [False, True], ids=["interrupted", "finished"])
    def test_the_only_copy_of_a_file_is_kept(
        self, journal: Journal, workspace: tuple[Path, Path], applied: bool
    ) -> None:
        """What is left on a disk that was pulled out before the name was written."""
        downloads, documents = workspace
        source, destination = downloads / "nota.pdf", documents / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, destination)
        place(journal, operation_id, destination)
        source.unlink()
        temporary = destination.rename(documents / ".ordo-tmp-deadbeef")
        if applied:
            journal.mark_applied(operation_id, applied_path=destination)
            other = downloads / "outra.pdf"
            other.write_text("outra", encoding="utf-8")
            pending_operation(journal, other, documents / "outra.pdf")

        report = reconcile(journal, now=time.time() + 7200)

        assert temporary.read_text(encoding="utf-8") == CONTENT
        assert report.only_copies == [temporary]
        assert report.removed_temp_files == []
        if not applied:
            assert [str(temporary) in result.detail for result in report.unresolved] == [True]

    def test_the_only_copy_is_reported_on_every_run(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        """Also right after the interruption, when it could still be a running move's."""
        temporary = only_copy(journal, workspace)
        for later in (0, 0, 7200, 7200):
            report = reconcile(journal, now=time.time() + later)
            assert report.only_copies == [temporary]
            assert not report.is_clean
        assert temporary.read_text(encoding="utf-8") == CONTENT

        temporary.rename(temporary.with_name("nota.pdf"))
        assert reconcile(journal).is_clean

    @pytest.mark.parametrize("interrupted", [False, True], ids=["nothing", "another move"])
    def test_a_copy_the_journal_has_forgotten_is_kept(
        self, journal: Journal, workspace: tuple[Path, Path], interrupted: bool
    ) -> None:
        downloads, documents = workspace
        temporary = only_copy(journal, workspace)
        reconcile(journal)
        assert journal.purge_older_than(0) == 1
        other = downloads / "outra.pdf"
        other.write_text(CONTENT.upper() * 2, encoding="utf-8")
        operation_id = pending_operation(journal, other, documents / "outra.pdf")
        if not interrupted:
            journal.mark_failed(operation_id, "a reason")
        # As after a `cp -a` of the folder: its ctime is later than that move.
        temporary.chmod(0o600)

        report = reconcile(journal, now=time.time() + 7200)

        assert len(report.rolled_back) == interrupted
        assert report.unknown_files == [temporary]
        assert report.removed_temp_files == []
        assert temporary.read_text(encoding="utf-8") == CONTENT

    @pytest.mark.parametrize("source_is", ["gone", "changed", "elsewhere"])
    def test_the_beginning_of_a_file_is_kept_unless_the_rest_is_there(
        self, journal: Journal, workspace: tuple[Path, Path], source_is: str
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        folder = documents / "outra" if source_is == "elsewhere" else documents
        pending_operation(journal, source, folder / "nota.pdf")
        # Something else was interrupted here in every case.
        other = downloads / "outra.pdf"
        other.write_text("outra coisa", encoding="utf-8")
        pending_operation(journal, other, documents / "outra.pdf")
        if source_is == "gone":
            source.unlink()
        elif source_is == "changed":
            source.write_text(CONTENT + "!", encoding="utf-8")
        temporary = documents / ".ordo-tmp-deadbeef"
        temporary.write_text(CONTENT[:5], encoding="utf-8")

        report = reconcile(journal, now=time.time() + 7200)

        assert report.unknown_files == [temporary]
        assert report.removed_temp_files == []
        assert temporary.read_text(encoding="utf-8") == CONTENT[:5]

    @pytest.mark.parametrize(
        "content",
        [CONTENT.upper(), CONTENT + "!", CONTENT[:5].upper()],
        ids=["same size", "larger", "smaller"],
    )
    def test_a_file_that_is_not_the_beginning_of_the_source_is_kept(
        self, journal: Journal, workspace: tuple[Path, Path], content: str
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        pending_operation(journal, source, documents / "nota.pdf")
        temporary = documents / ".ordo-tmp-deadbeef"
        temporary.write_text(content, encoding="utf-8")

        report = reconcile(journal, now=time.time() + 7200)

        assert report.unknown_files == [temporary]
        assert report.removed_temp_files == []
        assert temporary.read_text(encoding="utf-8") == content

    def test_an_unknown_file_is_not_reported_while_it_could_be_in_use(
        self, journal: Journal, workspace: tuple[Path, Path]
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        journal.mark_failed(pending_operation(journal, source, documents / "nota.pdf"), "a reason")
        temporary = documents / ".ordo-tmp-deadbeef"
        temporary.write_text(CONTENT[:5], encoding="utf-8")

        assert reconcile(journal).is_clean
        assert reconcile(journal, now=time.time() + 7200).unknown_files == [temporary]

    @pytest.mark.parametrize("content", [CONTENT, CONTENT[:5]], ids=["whole", "cut short"])
    def test_nothing_is_deleted_where_nothing_was_interrupted(
        self, journal: Journal, workspace: tuple[Path, Path], content: str
    ) -> None:
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, source, documents / "nota.pdf")
        journal.mark_failed(operation_id, "a reason")
        temporary = documents / ".ordo-tmp-deadbeef"
        temporary.write_text(content, encoding="utf-8")

        report = reconcile(journal, now=time.time() + 7200)

        assert report.unknown_files == ([] if content == CONTENT else [temporary])
        assert report.removed_temp_files == []
        assert temporary.read_text(encoding="utf-8") == content

    @pytest.mark.parametrize("copy", ["source", "destination", "trash"])
    def test_a_copy_that_is_not_the_only_one_is_swept(
        self, journal: Journal, workspace: tuple[Path, Path], copy: str
    ) -> None:
        downloads, documents = workspace
        paths = {
            "source": downloads / "nota.pdf",
            "destination": documents / "nota.pdf",
            "trash": downloads / "trashed.pdf",
        }
        temporary = documents / ".ordo-tmp-deadbeef"
        temporary.write_text(CONTENT, encoding="utf-8")
        paths[copy].write_text(CONTENT, encoding="utf-8")
        operation_id = pending_operation(journal, temporary, paths["destination"])
        journal.mark_applied(
            operation_id, applied_path=paths["destination"], trash_path=paths["trash"]
        )
        with journal.transaction() as cursor:
            cursor.execute("UPDATE operations SET source_path = ?", (str(paths["source"]),))
        other = downloads / "outra.pdf"
        other.write_text("outra", encoding="utf-8")
        pending_operation(journal, other, documents / "outra.pdf")

        report = reconcile(journal, now=time.time() + 7200)

        assert report.removed_temp_files == [temporary]
        assert paths[copy].read_text(encoding="utf-8") == CONTENT

    def test_a_copy_that_cannot_be_compared_is_kept(
        self, journal: Journal, workspace: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The journal was written with the other hash algorithm."""
        downloads, documents = workspace
        source = downloads / "nota.pdf"
        source.write_text(CONTENT, encoding="utf-8")
        pending_operation(journal, source, documents / "nota.pdf")
        temporary = source.rename(documents / ".ordo-tmp-deadbeef")
        with journal.transaction() as cursor:
            cursor.execute("UPDATE operations SET content_hash = 'x', hash_algorithm = 'other'")

        assert reconcile(journal, now=time.time() + 7200).only_copies == [temporary]
        assert temporary.exists()

    def test_a_folder_that_something_is_being_moved_into_waits(
        self,
        journal: Journal,
        workspace: tuple[Path, Path],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """On FAT a finished copy looks as old as the original in every way."""
        downloads, documents = workspace
        for name in ("interrupted.pdf", "running.pdf"):
            (downloads / name).write_text(name, encoding="utf-8")
        pending_operation(journal, downloads / "interrupted.pdf", documents / "interrupted.pdf")
        running = pending_operation(journal, downloads / "running.pdf", documents / "running.pdf")
        copy = documents / ".ordo-tmp-running"
        copy.write_text("running.pdf", encoding="utf-8")
        later = time.time() + 7200

        # What another process holding it looks like from here.
        hold = Journal.hold
        with monkeypatch.context() as patch:
            patch.setattr(Journal, "hold", lambda self, row: row != running and hold(self, row))
            report = reconcile(journal, now=later)

        assert len(report.running) == 1
        assert len(report.rolled_back) == 1
        assert copy.exists()

        assert reconcile(journal, now=later).removed_temp_files == [copy]


class TestCleanJournal:
    def test_nothing_pending_means_nothing_to_do(self, journal: Journal) -> None:
        report = reconcile(journal)
        assert report.is_clean
        assert report.total == 0
