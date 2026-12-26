"""The plan of the window and its answers about one move, without a window and without Qt."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from ordo.cli.render import shorten
from ordo.errors import FileSystemError
from ordo.gui import settle as settle_module
from ordo.gui.plan import DELETED_FOR_GOOD, PlanRow, PlanSummary, plan_folder
from ordo.gui.settle import Settled, settle
from ordo.journal.store import Journal
from ordo.pipeline.approval import ApprovalResult
from ordo.safety import fsops
from ordo.safety.forbidden import FORBIDDEN_PREFIXES
from ordo.trash import TrashEntry, trash_file

CONFIG = """
version = 1
mode = "{mode}"

[safety]
duplicate_disposal = "{disposal}"

[triage]
destination = "{home}/Triage"

[[watch]]
path = "{home}/Downloads"

[[categories]]
slug = "images"
label = "Images"
destination = "{home}/Images"

[[rules]]
name = "images"
category = "images"
extensions = ["png"]
"""


class Folder:
    """`Downloads` with one file in it, and its plan."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.source = home / "Downloads" / "photo.png"
        self.source.parent.mkdir()
        self.source.write_text("invented", encoding="utf-8")
        self.configure("shadow")

    def configure(self, mode: str, disposal: str = "trash") -> None:
        text = CONFIG.format(home=self.home, mode=mode, disposal=disposal)
        (self.home / "config.toml").write_text(text, encoding="utf-8")

    def plan(self, *, stop_after: int | None = None) -> tuple[list[PlanRow], PlanSummary]:
        rows: list[PlanRow] = []
        summary = plan_folder(
            self.source.parent,
            config_path=self.home / "config.toml",
            state_dir=self.home,
            journal_path=self.home / "journal.sqlite3",
            on_row=rows.append,
            on_progress=lambda *_: None,
            on_scan=lambda *_: None,
            cancelled=lambda: len(rows) == stop_after,
        )
        return rows, summary

    def row(self) -> PlanRow:
        (row,), _ = self.plan()
        return row

    def put_there(self, text: str) -> Path:
        """Another file at the destination, with the name this one would get."""
        operation = self.row().operation
        assert operation is not None
        there = operation.planned_path
        there.parent.mkdir(parents=True, exist_ok=True)
        there.write_text(text, encoding="utf-8")
        return there

    def settle(self, row: PlanRow, *, approve: bool = True) -> Settled:
        return settle(
            row,
            approve=approve,
            config_path=self.home / "config.toml",
            journal_path=self.home / "journal.sqlite3",
        )

    def states(self) -> dict[str, int]:
        with Journal(self.home / "journal.sqlite3") as journal:
            return journal.count_by_state()


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[Folder]:
    yield Folder(tmp_path)


def test_a_move_is_told_with_the_way_back(folder: Folder) -> None:
    settled = folder.settle(folder.row())
    assert settled.row.state == "moved"
    assert settled.row.operation is None
    assert settled.message.endswith("To put it back, select number 1 in History and press Undo.")
    assert (folder.home / "Images" / settled.row.new_name).exists()


def test_a_rejection_can_be_changed_even_after_a_refusal(folder: Folder) -> None:
    rejected = folder.settle(folder.row(), approve=False).row
    assert rejected.state == "rejected"
    assert rejected.hint.startswith("You rejected this move. Approve moves this file to ")

    text = folder.source.read_text(encoding="utf-8")
    folder.source.unlink()
    refused = folder.settle(rejected)
    assert refused.row.state == "not moved"
    assert refused.message.startswith("photo.png was not moved: it is no longer there")

    folder.source.write_text(text, encoding="utf-8")
    assert folder.settle(refused.row, approve=False).row.state == "rejected"
    assert folder.states() == {"rejected": 1}
    assert folder.settle(refused.row).row.state == "moved"


def test_a_row_without_a_move_is_left_as_it_is(folder: Folder) -> None:
    row = folder.settle(folder.row()).row
    assert folder.settle(row) == Settled(row, row.hint)
    assert folder.states() == {"applied": 1}


def test_a_file_that_somebody_filed_meanwhile_is_not_moved(folder: Folder) -> None:
    row = folder.row()
    assert row.operation is not None
    there = row.operation.planned_path
    there.parent.mkdir(parents=True, exist_ok=True)
    os.link(folder.source, there)

    settled = folder.settle(row)

    assert settled.row.state == "in place"
    assert "nothing was moved" in settled.message
    assert folder.source.exists()
    assert there.exists()


def test_an_original_that_had_to_stay_is_mentioned(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    def left(*_args: object, **_kwargs: object) -> ApprovalResult:
        final = folder.home / "Images" / "photo.png"
        return ApprovalResult(1, outcome="applied", final_path=final, left_at=folder.source)

    monkeypatch.setattr(settle_module, "approve_plan", left)
    message = folder.settle(folder.row()).message
    assert f"there is still a file at {shorten(folder.source)}." in message


THERE = "The same file is already there, so Approve "
REJECT = "Reject leaves it where it is, and ordo remembers that."


class TestWhatARowSays:
    def test_a_plain_move(self, folder: Folder) -> None:
        row = folder.row()
        assert row.state == "planned"
        assert row.hint.startswith("Approve moves this file to ")
        assert row.hint.endswith(f"{row.new_name}. {REJECT}")
        assert row.warning == ""

        folder.configure("shadow", "unlink")
        assert folder.row().hint == row.hint
        assert folder.row().warning == DELETED_FOR_GOOD

    def test_the_same_file_is_there(self, folder: Folder) -> None:
        folder.put_there("invented")
        row = folder.row()
        assert row.state == "duplicate"
        assert row.hint == f"{THERE}puts this one in the trash. {REJECT}"
        assert row.warning == ""

        folder.configure("shadow", "unlink")
        assert folder.row().hint == REJECT
        assert folder.row().warning == f"{THERE}deletes this one for good."

    def test_the_same_file_is_in_the_plan(self, folder: Folder) -> None:
        for name in ("a (1).png", "a 1.png"):
            (folder.source.parent / name).write_text("same", encoding="utf-8")
        second = folder.plan()[0][1]
        assert second.state == "duplicate"
        assert "If the same file is there by then, Approve puts this one in the" in second.hint

        folder.configure("shadow", "unlink")
        second = folder.plan()[0][1]
        assert second.hint.startswith("Approve moves this file to ")
        assert second.warning == DELETED_FOR_GOOD

    def test_another_file_has_the_name(self, folder: Folder) -> None:
        folder.put_there("another")
        row = folder.row()
        assert row.state == "collision"
        assert "If the name is free by then, it gets no number." in row.hint

    @pytest.mark.parametrize("disposal", ["trash", "unlink"])
    def test_it_is_where_it_belongs(self, folder: Folder, disposal: str) -> None:
        there = folder.put_there("another")
        there.unlink()
        os.link(folder.source, there)
        folder.configure("shadow", disposal)
        row = folder.row()
        assert (row.state, row.operation, row.warning) == ("in place", None, "")
        assert row.hint.startswith("There is no move to approve or reject: ")

    def test_a_file_that_may_still_be_changing(
        self, folder: Folder, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("ordo.pipeline.router.time_ns", time.time_ns)
        (row,), summary = folder.plan()
        assert (row.state, row.operation) == ("still changing", None)
        assert (summary.files, summary.unfinished) == (0, 1)

    def test_what_is_not_a_row_is_counted(self, folder: Folder) -> None:
        (folder.source.parent / "half.png.part").write_text("x", encoding="utf-8")
        (folder.source.parent / "a folder").mkdir()
        rows, summary = folder.plan()
        assert [row.name for row in rows] == ["photo.png"]
        assert sum(summary.skipped.values()) == 2

    def test_a_plan_that_was_cancelled(self, folder: Folder) -> None:
        (folder.source.parent / "second.png").write_text("x", encoding="utf-8")
        rows, summary = folder.plan(stop_after=1)
        assert len(rows) == 1
        assert summary.cancelled

    @pytest.mark.skipif(os.getuid() == 0, reason="root reads everything")
    def test_what_cannot_be_read(self, folder: Folder) -> None:
        folder.source.chmod(0)
        (row,), summary = folder.plan()
        assert (row.state, summary.failures) == ("error", 1)

        folder.source.unlink()
        folder.source.parent.rmdir()
        with pytest.raises(FileSystemError, match=r"cannot read .*Downloads: No such file"):
            folder.plan()


class TestTheSameFileIsThere:
    def test_the_trash_can_be_undone(self, folder: Folder, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("XDG_DATA_HOME", str(folder.home / "data"))
        folder.put_there("invented")
        settled = folder.settle(folder.row())
        assert "went to the trash. To put it back, select number 1 in History " in settled.message
        assert not folder.source.exists()

    def test_it_is_deleted_for_good_after_the_warning(self, folder: Folder) -> None:
        folder.configure("shadow", "unlink")
        there = folder.put_there("invented")
        settled = folder.settle(folder.row())
        assert settled.message == (
            "photo.png: The same file was already there, so this one was deleted, "
            "as your configuration says."
        )
        assert settled.row.warning == ""
        assert not folder.source.exists()
        assert there.exists()

    def test_on_another_device_it_goes_to_the_trash(
        self, folder: Folder, other_fs: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # That device is under /dev, where ordo refuses to put anything.
        allowed = tuple(prefix for prefix in FORBIDDEN_PREFIXES if str(prefix) != "/dev")
        monkeypatch.setattr("ordo.safety.forbidden.FORBIDDEN_PREFIXES", allowed)
        folder.configure("shadow", "unlink")
        (folder.home / "Images").symlink_to(other_fs)
        there = folder.put_there("invented")
        row = folder.row()
        assert row.hint == (
            "The same file is already there, on another device, so Approve puts this one in "
            f"the trash. {REJECT}"
        )
        assert row.warning == DELETED_FOR_GOOD, "the other file can still change devices"

        settled = folder.settle(row)

        assert settled.message == (
            "photo.png: The same file was already there, on another device, so this one went "
            "to the trash. To put it back, select number 1 in History and press Undo."
        )
        assert not folder.source.exists()
        assert there.exists()

    @pytest.mark.parametrize("disposal", ["trash", "unlink"])
    def test_it_was_the_file_itself(
        self, folder: Folder, other_fs: Path, monkeypatch: pytest.MonkeyPatch, disposal: str
    ) -> None:
        """What was there is gone once this one is in the trash."""
        allowed = tuple(prefix for prefix in FORBIDDEN_PREFIXES if str(prefix) != "/dev")
        monkeypatch.setattr("ordo.safety.forbidden.FORBIDDEN_PREFIXES", allowed)
        monkeypatch.setenv("XDG_DATA_HOME", str(folder.home / "data"))
        folder.configure("shadow", disposal)
        (folder.home / "Images").symlink_to(other_fs)
        there = folder.put_there("invented")

        def trash(path: Path, **kwargs: Any) -> TrashEntry:
            entry = trash_file(path, **kwargs)
            there.unlink()
            return entry

        monkeypatch.setattr(fsops, "trash_file", trash)

        settled = folder.settle(folder.row())

        assert settled.message.startswith("photo.png was not moved: ")
        assert "ordo put the file back" in settled.message
        assert folder.source.read_text(encoding="utf-8") == "invented"

    def test_nothing_happens_without_the_warning(self, folder: Folder) -> None:
        folder.put_there("invented")
        row = folder.row()
        folder.configure("shadow", "unlink")
        settled = folder.settle(row)
        assert "this plan did not say so" in settled.message
        assert settled.row.operation is None
        assert folder.source.exists()
        assert folder.states() == {}

    def test_the_warning_stays_for_the_second_time(
        self, folder: Folder, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        folder.configure("shadow", "unlink")
        row = folder.row()
        monkeypatch.setattr("ordo.pipeline.router.time_ns", time.time_ns)
        settled = folder.settle(row)
        assert settled.message == (
            "photo.png was not moved: it may still be changing. Try again in a moment."
        )
        assert settled.row.warning == DELETED_FOR_GOOD
        assert settled.row.operation is not None
        assert folder.source.exists()


def test_a_warning_about_something_else_says_nothing_about_deleting(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It stays as it is, and is not taken for the one about deleting."""
    monkeypatch.setattr("ordo.gui.plan._warning", lambda *_: "It is not what it looks like.")
    row = folder.row()
    folder.configure("shadow", "unlink")
    assert folder.settle(row).row.state == "not moved"
    assert folder.states() == {}

    folder.configure("shadow")
    folder.source.write_text("changed!", encoding="utf-8")
    refused = folder.settle(row).row
    assert refused.state == "not moved"
    assert refused.warning == "It is not what it looks like."


def test_a_rejection_in_auto_mode_says_what_scan_does(folder: Folder) -> None:
    folder.configure("auto")
    message = folder.settle(folder.row(), approve=False).message
    assert message.endswith("in auto mode, where ordo scan --apply moves it anyway.")
