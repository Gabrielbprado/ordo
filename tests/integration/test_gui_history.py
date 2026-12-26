"""What the window shows of the history, and its answer when one move is undone.

Without a window and without Qt.  The moves are made as in the terminal, and the
files, the trash and the journal are real.
"""

from __future__ import annotations

import os
import sqlite3
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from ordo.cli.context import AppContext
from ordo.cli.main import app
from ordo.gui import group as group_module
from ordo.gui import history
from ordo.gui.group import UndoGroup, about_undo, undo_group
from ordo.gui.history import History, HistoryRow, Undone, read_history, undo
from ordo.gui.plan import plan_folder
from ordo.gui.settle import settle
from ordo.journal.store import Journal
from ordo.pipeline.undo import UndoResult

CONFIG = """
version = 1
mode = "{mode}"

[naming]
rename = false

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


def configure(home: Path, mode: str, *changes: tuple[str, str]) -> None:
    text = CONFIG.format(home=home, mode=mode)
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    (home / ".config" / "ordo" / "config.toml").write_text(text, encoding="utf-8")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    (root / ".config" / "ordo").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / "state"))
    monkeypatch.setenv("COLUMNS", "10000")
    configure(root, "auto")
    return root


@pytest.fixture
def moved(home: Path) -> Path:
    """Where `ordo scan --apply` has put `photo.png`."""
    (home / "Downloads" / "photo.png").write_text("invented", encoding="utf-8")
    terminal("scan", "--apply", str(home / "Downloads"))
    assert (home / "Images" / "photo.png").exists()
    return home / "Images" / "photo.png"


@pytest.fixture
def trashed(home: Path) -> Path:
    """What is left at the destination, where the same file was already."""
    (home / "Images").mkdir()
    there = home / "Images" / "photo.png"
    for file in (there, home / "Downloads" / "photo.png"):
        file.write_text("invented", encoding="utf-8")
    terminal("scan", "--apply", str(home / "Downloads"))
    assert not (home / "Downloads" / "photo.png").exists()
    return there


def terminal(*arguments: str) -> str:
    result = CliRunner().invoke(app, list(arguments))
    assert result.exit_code == 0, result.output
    return result.output


def listed() -> History:
    return read_history(AppContext().journal_path)


def only_row() -> HistoryRow:
    (row,) = listed().rows
    return row


def undo_it(row: HistoryRow | None = None) -> Undone:
    return undo(row or only_row(), journal_path=AppContext().journal_path)


def files(folder: Path) -> dict[str, tuple[int, int, bytes]]:
    return {
        str(path.relative_to(folder)): (
            path.lstat().st_ino,
            path.lstat().st_mtime_ns,
            path.read_bytes() if path.is_file() else b"",
        )
        for path in sorted(folder.rglob("*"))
    }


class TestLooking:
    def test_it_is_the_list_of_the_terminal(self, home: Path) -> None:
        for name in ("a.png", "b.png", "c.qwerty"):
            (home / "Downloads" / name).write_text(name, encoding="utf-8")
        terminal("scan", "--apply", str(home / "Downloads"))
        terminal("undo", "2")

        rows = listed().rows

        printed = [
            [cell.strip() for cell in line.split("│")] for line in terminal("history").splitlines()
        ]
        assert [["", str(row.number), row.name] for row in rows] == [
            [*cells[:2], cells[3]] for cells in printed if len(cells) > 3
        ]
        assert [(row.number, row.name, row.source, row.state) for row in rows] == [
            (3, "c.qwerty", "~/Downloads", "moved"),
            (2, "b.png", "~/Downloads", "undone"),
            (1, "a.png", "~/Downloads", "moved"),
        ]
        assert [row.destination for row in rows[1:]] == ["~/Images/b.png", "~/Images/a.png"]

    def test_nothing_is_written(self, home: Path, moved: Path) -> None:
        before = files(home)
        assert only_row().undoable
        after = files(home)
        # SQLite puts files of its own next to the journal, and removes them.
        assert after.pop("state")[0] == before.pop("state")[0]
        assert after == before

    def test_no_history_is_not_an_error_and_is_not_created(self, home: Path) -> None:
        assert listed() == History([])
        assert not (home / "state").exists()
        (home / "state").mkdir()
        assert listed() == History([])
        assert files(home / "state") == {}
        with Journal(AppContext().journal_path):
            pass
        assert listed() == History([])

    def test_only_the_newest_are_listed(self, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(history, "LISTED", 2)
        for number in (1, 2, 3):
            (home / "Downloads" / f"{number}.png").write_text(str(number), encoding="utf-8")
        (home / "Downloads" / "3.png").rename(home / "3.png")
        terminal("scan", "--apply", str(home / "Downloads"))
        assert (len(listed().rows), listed().older) == (2, False)

        (home / "3.png").rename(home / "Downloads" / "3.png")
        terminal("scan", "--apply", str(home / "Downloads"))

        assert [row.name for row in listed().rows] == ["3.png", "2.png"]
        assert listed().older

    def test_names_and_reasons_obey_nothing(self, home: Path) -> None:
        name = "line\nbreak\u2028\x1b[31m\u202e<b>.png"
        (home / "Downloads" / name).write_text("x", encoding="utf-8")
        terminal("scan", "--apply", str(home / "Downloads"))

        row = only_row()

        shown = "line\\nbreak\\u2028\\x1b[31m\\u202e<b>.png"
        assert row.name == shown
        assert undo_it().message == f"Put {shown} back in ~/Downloads."
        assert (home / "Downloads" / name).read_text(encoding="utf-8") == "x"

    def test_dates_are_those_of_the_clock_on_the_wall(
        self, moved: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        with sqlite3.connect(AppContext().journal_path) as journal:
            journal.execute(
                "UPDATE operations SET created_at = '2026-12-26T01:30:00+00:00',"
                " applied_at = '2026-12-26T01:31:00+00:00'"
            )
        journal.close()
        try:
            monkeypatch.setenv("TZ", "<-03>3")
            time.tzset()
            row = only_row()
        finally:
            monkeypatch.undo()
            time.tzset()
        assert row.when == "2026-12-25 22:30"
        assert dict(row.more)["Moved"] == "2026-12-25 22:31"


class TestUndoing:
    def test_a_move_of_the_terminal(self, home: Path, moved: Path) -> None:
        inode = moved.stat().st_ino
        assert only_row().hint == "Undo puts this file back in ~/Downloads."

        undone = undo_it()

        assert undone.message == "Put photo.png back in ~/Downloads."
        assert undone.row == only_row()
        assert (undone.row.state, undone.row.undoable) == ("undone", False)
        assert undone.row.hint == "This was already undone."
        back = home / "Downloads" / "photo.png"
        assert (back.read_text(encoding="utf-8"), back.stat().st_ino) == ("invented", inode)
        assert not moved.exists()

    def test_the_same_file_that_went_to_the_trash(self, home: Path, trashed: Path) -> None:
        assert only_row().hint == (
            "The same file was already there, so this one went to the trash. "
            "Undo puts it back in ~/Downloads."
        )

        assert undo_it().message == "Put photo.png back in ~/Downloads."

        assert (home / "Downloads" / "photo.png").read_text(encoding="utf-8") == "invented"
        assert trashed.read_text(encoding="utf-8") == "invented"

    def test_the_old_name_is_taken(self, home: Path, moved: Path) -> None:
        taken = home / "Downloads" / "photo.png"
        taken.write_text("somebody else's", encoding="utf-8")

        message = undo_it().message

        (new,) = {path.name for path in taken.parent.iterdir()} - {"photo.png"}
        assert message == (
            f"Put photo.png back in ~/Downloads as {new}, because another file has its old name."
        )
        assert taken.read_text(encoding="utf-8") == "somebody else's"
        assert (taken.parent / new).read_text(encoding="utf-8") == "invented"

    @pytest.mark.parametrize(
        ("change", "said"),
        [
            (lambda path: path.write_text("edited"), "has changed since ordo moved it"),
            (lambda path: path.unlink(), "is no longer there"),
        ],
    )
    def test_the_file_is_not_the_one_that_was_moved(
        self, home: Path, moved: Path, change: Callable[[Path], object], said: str
    ) -> None:
        change(moved)
        before = files(home / "Images"), files(home / "Downloads")
        row = only_row()

        undone = undo_it()

        assert undone.message.startswith("photo.png was not put back: ")
        assert said in undone.message
        assert undone.row == row == only_row(), "it can be tried again"
        assert (files(home / "Images"), files(home / "Downloads")) == before

    @pytest.mark.skipif(os.getuid() == 0, reason="root may write everywhere")
    @pytest.mark.parametrize("closed", ["Images", "Downloads"])
    def test_a_folder_that_ordo_may_not_use(self, home: Path, moved: Path, closed: str) -> None:
        (home / closed).chmod(0o500)
        try:
            undone = undo_it()
        finally:
            (home / closed).chmod(0o700)
        assert "check its permissions and undo again. Nothing was changed." in undone.message
        assert moved.exists()
        assert undo_it().row.state == "undone"

    def test_what_else_the_terminal_would_warn_about(self, home: Path, trashed: Path) -> None:
        """One is still there, because it could not be removed."""
        result = UndoResult(
            1, reversed_=True, restored_to=home / "Downloads" / "photo.png", left_at=trashed
        )
        with Journal(AppContext().journal_path) as journal:
            record = journal.get(1)
        assert record is not None
        assert history._put_back(record, result).startswith(
            "Put photo.png back in ~/Downloads. Warning: ~/Images/photo.png was changed by "
        )
        gone = UndoResult(1, reversed_=True, missing_at=trashed)
        assert (
            "Warning: this file came from the trash, because it was no longer at "
            "~/Images/photo.png." in history._put_back(record, gone)
        )


class TestWhatCannotBeUndone:
    def refused(self, state: str, why: str) -> None:
        row = only_row()
        assert (row.state, row.undoable) == (state, False)
        assert why in row.hint
        before = files(Path.home())
        assert undo_it(row).message == f"{row.name} was not put back: {row.hint}"
        assert files(Path.home()).keys() == before.keys()

    def test_deleted_for_good(self, home: Path) -> None:
        configure(home, "auto", ("[triage]", '[safety]\nduplicate_disposal = "unlink"\n\n[triage]'))
        (home / "Images").mkdir()
        for folder in ("Images", "Downloads"):
            (home / folder / "photo.png").write_text("invented", encoding="utf-8")
        terminal("scan", "--apply", str(home / "Downloads"))
        assert not (home / "Downloads" / "photo.png").exists()
        self.refused("moved", "ordo kept no copy of this one, so there is nothing to put back.")

    def test_undone_already(self, moved: Path) -> None:
        terminal("undo", "1")
        self.refused("undone", "already undone")

    @pytest.mark.parametrize(
        ("mode", "state", "why"),
        [
            ("shadow", "planned", "only a plan"),
            ("assisted", "awaiting approval", "waiting for your answer"),
        ],
    )
    def test_not_moved_yet(self, home: Path, mode: str, state: str, why: str) -> None:
        configure(home, mode)
        (home / "Downloads" / "photo.png").write_text("invented", encoding="utf-8")
        terminal("scan", "--apply", str(home / "Downloads"))
        self.refused(state, why)

    def test_rejected(self, home: Path) -> None:
        configure(home, "assisted")
        (home / "Downloads" / "photo.png").write_text("invented", encoding="utf-8")
        terminal("scan", "--apply", str(home / "Downloads"))
        terminal("review", "--reject", "1")
        self.refused("rejected", "You rejected this move")

    @pytest.mark.parametrize(
        ("state", "why"),
        [
            ("pending", "Run ordo doctor in the terminal to find out."),
            ("failed", "the file stayed where it was"),
            ("in_place", "already where it belongs"),
        ],
    )
    def test_interrupted_failed_or_there_already(self, moved: Path, state: str, why: str) -> None:
        with sqlite3.connect(AppContext().journal_path) as journal:
            journal.execute("UPDATE operations SET state = ?", (state,))
        journal.close()
        self.refused(state.replace("_", " "), why)

    def test_it_changed_after_the_list_was_read(self, home: Path, moved: Path) -> None:
        row = only_row()
        terminal("undo", "1")

        undone = undo_it(row)

        assert undone.message == "photo.png was not put back: This was already undone."
        assert undone.row.state == "undone"
        terminal("purge", "--all", "--yes")
        assert undo_it(row).message == (
            "photo.png was not put back: it is no longer in the history of ordo."
        )
        assert (home / "Downloads" / "photo.png").exists()


class TestTheHistoryIsInUse:
    @pytest.fixture
    def other(self, moved: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sqlite3.Connection]:
        monkeypatch.setattr("ordo.journal.store._BUSY_SECONDS", 0.05)
        other = sqlite3.connect(AppContext().journal_path, isolation_level=None)
        yield other
        other.close()

    def test_nothing_is_touched_when_it_is_known_before(
        self, moved: Path, other: sqlite3.Connection
    ) -> None:
        other.execute("BEGIN IMMEDIATE")
        row = only_row()  # looking needs no lock
        with pytest.raises(sqlite3.OperationalError):
            undo_it(row)
        assert moved.exists()

    def test_the_file_was_back_by_then(
        self, home: Path, moved: Path, other: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        real = Journal.mark_undone

        def lock_first(journal: Journal, operation_id: int) -> None:
            other.execute("BEGIN IMMEDIATE")
            real(journal, operation_id)

        with monkeypatch.context() as now:
            now.setattr(Journal, "mark_undone", lock_first)
            undone = undo_it()
        assert undone.message == (
            "photo.png was not put back: another program is using the history of ordo, so ordo "
            "could not finish. The file may be in ~/Downloads already. Try again in a moment."
        )
        assert (home / "Downloads" / "photo.png").exists()
        other.execute("ROLLBACK")

        assert undo_it(undone.row).message == "Put photo.png back in ~/Downloads."
        assert only_row().state == "undone"


def test_a_move_approved_in_the_window_names_the_button(home: Path) -> None:
    (home / "Downloads" / "photo.png").write_text("invented", encoding="utf-8")
    rows: list[Any] = []
    context = AppContext()
    plan_folder(
        home / "Downloads",
        config_path=context.config_path,
        state_dir=context.state_dir,
        journal_path=context.journal_path,
        on_row=rows.append,
        on_progress=lambda *_: None,
        on_scan=lambda *_: None,
        cancelled=lambda: False,
    )
    settled = settle(
        rows[0],
        approve=True,
        config_path=context.config_path,
        journal_path=context.journal_path,
    )
    row = only_row()
    assert settled.message.endswith(
        f"To put it back, select number {row.number} in History and press Undo."
    )
    assert row.undoable


class TestSeveral:
    """Undoing several at once, without the window."""

    @staticmethod
    def move(home: Path, *names: str) -> None:
        for name in names:
            (home / "Downloads" / name).write_text(name, encoding="utf-8")
            terminal("scan", "--apply", str(home / "Downloads"))

    @staticmethod
    def undo_all(
        rows: list[HistoryRow] | None = None,
        *,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> tuple[UndoGroup, dict[int, HistoryRow]]:
        now = dict(enumerate(listed().rows if rows is None else rows))
        group = UndoGroup(dict(now))
        undo_group(
            group,
            journal_path=AppContext().journal_path,
            on_file=lambda *_: None,
            on_row=now.__setitem__,
            cancelled=cancelled,
        )
        return group, now

    def test_the_same_file_moved_twice_goes_back_the_way_it_came(self, home: Path) -> None:
        self.move(home, "photo.png")
        first = ('destination = "{home}/Images"', 'destination = "{home}/Pictures"')
        configure(home, "auto", first)
        terminal("scan", "--apply", str(home / "Images"))
        assert (home / "Pictures" / "photo.png").exists()

        # The oldest one first in the selection makes no difference.
        group, _ = self.undo_all(listed().rows[::-1])

        assert group.back == [
            "Put photo.png back in ~/Images.",
            "Put photo.png back in ~/Downloads.",
        ]
        assert (home / "Downloads" / "photo.png").exists()
        assert [row.state for row in listed().rows] == ["undone", "undone"]

    def test_the_order_is_the_one_of_the_moves_and_not_of_the_plans(self, home: Path) -> None:
        """One that waited in the queue moved after others that were recorded later."""
        self.move(home, "a.png", "b.png")
        newer, older = listed().rows
        assert newer.applied_at > older.applied_at > ""
        waited = replace(older, applied_at="9999-01-01T00:00:00+00:00")
        assert list(UndoGroup({0: newer, 1: waited}).rows.values()) == [waited, newer]
        same = replace(older, applied_at=newer.applied_at)
        assert list(UndoGroup({0: same, 1: newer}).rows.values()) == [newer, same]

    def test_one_that_is_gone_does_not_stop_the_others(self, home: Path) -> None:
        self.move(home, "a.png", "b.png", "c.png")
        (home / "Images" / "b.png").unlink()

        group, now = self.undo_all()

        assert group.summary() == (
            "Put back 2 of 3 files. Not put back: 1. The box below says what became of each one."
        )
        (refused,) = group.refused
        assert refused.startswith("b.png: ")
        assert "is no longer there" in refused
        assert dict(now[1].more)["Not undone"] in refused
        assert [row.state for row in now.values()] == ["undone", "moved", "undone"]
        assert sorted(path.name for path in (home / "Downloads").iterdir()) == ["a.png", "c.png"]

        # Trying again says it once more, and only once.
        _, again = self.undo_all(list(now.values()))
        assert [name for name, _ in again[1].more].count("Not undone") == 1

    def test_what_has_no_way_back_is_named_and_left_out(self, home: Path) -> None:
        self.move(home, "a.png", "b.png")
        terminal("undo", "--last")
        group, hint, text = about_undo(dict(enumerate(listed().rows)))
        assert [row.name for row in group.rows.values()] == ["a.png"]
        assert hint == ("Undo puts 1 file back, the last one that moved first. Nothing to undo: 1.")
        assert text == ("2 lines selected.\nNothing to undo:\n  b.png: This was already undone.")

    def test_it_can_be_stopped_between_two(self, home: Path) -> None:
        self.move(home, "a.png", "b.png", "c.png")
        asked: list[int] = []
        group, _ = self.undo_all(cancelled=lambda: len(asked) == 2 or asked.append(1) is not None)
        assert "Put back 2 of 3 files. Stopped. Left as before: 1." in group.summary()
        assert [row.state for row in listed().rows] == ["undone", "undone", "moved"]

    def test_a_history_in_use_ends_it_before_the_file_is_touched(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        self.move(home, "a.png", "b.png", "c.png")
        rows = listed().rows
        monkeypatch.setattr("ordo.journal.store._BUSY_SECONDS", 0.05)
        other = sqlite3.connect(AppContext().journal_path, isolation_level=None)

        def locked_at_b(row: HistoryRow, **kwargs: Any) -> Undone:
            if row.name == "b.png":
                other.execute("BEGIN IMMEDIATE")
            return undo(row, **kwargs)

        monkeypatch.setattr(group_module, "undo", locked_at_b)
        try:
            group, _ = self.undo_all(rows)
        finally:
            other.close()
        assert group.unfinished == [
            "b.png: another program is using the history of ordo. Nothing was changed. "
            "Try again in a moment."
        ]
        assert "Put back 1 of 3 files. Not finished: 1. Stopped. Left as before: 1." in (
            group.summary()
        )
        assert (home / "Images" / "b.png").exists()
        assert [row.state for row in listed().rows] == ["undone", "moved", "moved"]

    @pytest.mark.skipif(os.getuid() == 0, reason="root writes everywhere")
    def test_a_read_only_history_touches_no_file(self, home: Path) -> None:
        self.move(home, "a.png", "b.png")
        rows = listed().rows
        journal = AppContext().journal_path
        journal.chmod(0o400)
        try:
            group, _ = self.undo_all(rows)
        finally:
            journal.chmod(0o600)
        assert group.tried == 1
        assert "not allowed to write to its history" in group.unfinished[0]
        assert sorted(path.name for path in (home / "Images").iterdir()) == ["a.png", "b.png"]
        assert [row.state for row in listed().rows] == ["moved", "moved"]
