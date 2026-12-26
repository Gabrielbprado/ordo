"""One answer about several moves of the plan, without a window and without Qt."""

from __future__ import annotations

import errno
import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from ordo.errors import HandledElsewhereError
from ordo.gui import group as group_module
from ordo.gui.group import Group, about, settle_group
from ordo.gui.plan import DELETED_FOR_GOOD, PlanRow, plan_folder
from ordo.gui.settle import settle
from ordo.journal.store import Journal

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
    """`Downloads` with the files `names`, each with its name in it, and their plan."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.downloads = home / "Downloads"
        self.downloads.mkdir()
        self.configure()

    def configure(self, *, mode: str = "shadow", disposal: str = "trash") -> None:
        text = CONFIG.format(home=self.home, mode=mode, disposal=disposal)
        (self.home / "config.toml").write_text(text, encoding="utf-8")

    def plan(self, *names: str) -> dict[int, PlanRow]:
        """The rows of the plan with `names` in it, as if all had been selected."""
        for name in names:
            (self.downloads / name).write_text(name, encoding="utf-8")
        rows: list[PlanRow] = []
        plan_folder(
            self.downloads,
            config_path=self.home / "config.toml",
            state_dir=self.home,
            journal_path=self.home / "journal.sqlite3",
            on_row=rows.append,
            on_progress=lambda *_: None,
            on_scan=lambda *_: None,
            cancelled=lambda: False,
        )
        return dict(enumerate(rows))

    def answer(
        self,
        rows: dict[int, PlanRow],
        *,
        approve: bool = True,
        cancelled: Callable[[], bool] = lambda: False,
    ) -> Group:
        """Answer about all of `rows`, and put them there as they are afterwards."""
        group = Group(dict(rows), approve=approve)
        settle_group(
            group,
            config_path=self.home / "config.toml",
            journal_path=self.home / "journal.sqlite3",
            on_file=lambda *_: None,
            on_row=rows.__setitem__,
            cancelled=cancelled,
        )
        return group

    def left(self) -> list[str]:
        return sorted(path.name for path in self.downloads.iterdir())

    def states(self) -> dict[str, int]:
        with Journal(self.home / "journal.sqlite3") as journal:
            return journal.count_by_state()


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[Folder]:
    yield Folder(tmp_path)


def fail_at(monkeypatch: pytest.MonkeyPatch, name: str, exc: Exception) -> None:
    """Have the answer about `name` end in `exc`."""

    def settle_or_fail(row: PlanRow, **kwargs: Any) -> Any:
        if row.name == name:
            raise exc
        return settle(row, **kwargs)

    monkeypatch.setattr(group_module, "settle", settle_or_fail)


def test_each_file_has_its_own_entry(folder: Folder) -> None:
    rows = folder.plan("a.png", "b.png", "c.png")
    group = folder.answer(rows)
    assert group.summary() == "Moved 3 of 3 files. Each one that moved has its own Undo in History."
    assert group.report() == ""
    assert folder.left() == []
    assert folder.states() == {"applied": 3}
    numbers = [row.hint.split("select number ")[1].split()[0] for row in rows.values()]
    assert numbers == ["1", "2", "3"]


@pytest.mark.parametrize("warning", [DELETED_FOR_GOOD, "It is a program named like a document."])
def test_a_move_with_any_warning_is_left_out(
    folder: Folder, monkeypatch: pytest.MonkeyPatch, warning: str
) -> None:
    """One of a kind that ordo does not have yet too."""
    monkeypatch.setattr(
        "ordo.gui.plan._warning",
        lambda _, operation, *__: warning if operation.source_path.name == "b.png" else "",
    )
    rows = folder.plan("a.png", "b.png", "c.png")
    approve, reject, hint, names = about(rows)
    assert [row.name for row in approve.rows.values()] == ["a.png", "c.png"]
    assert len(reject.rows) == 3
    assert "Approve moves 2 files. Reject leaves 3 files where they are" in hint
    assert "Left out of Approve: 1 with a warning. Answer one at a time." in hint
    assert f"b.png: {warning}" in names

    group = folder.answer(rows)
    assert folder.left() == ["b.png"]
    assert "Moved 2 of 2 files." in group.summary()
    assert "Left out of Approve: 1 with a warning." in group.summary()
    assert f"b.png: {warning}" in group.report()
    assert folder.states() == {"applied": 2}

    assert not Group({1: rows[1]}, approve=True).rows
    assert folder.answer(rows, approve=False).summary() == "Rejected 1 of 1 move."
    assert folder.states() == {"applied": 2, "rejected": 1}


def test_a_no_is_not_overturned_by_a_yes_to_many(folder: Folder) -> None:
    rows = folder.plan("a.png", "b.png")
    folder.answer({0: rows[0]}, approve=False)
    rows = folder.plan()
    group = folder.answer(rows)
    assert folder.left() == ["a.png"]
    assert "Left out of Approve: 1 that you rejected." in group.summary()
    assert not Group(rows, approve=False).rows


def test_what_changed_since_the_plan_stays_and_does_not_stop_the_others(folder: Folder) -> None:
    rows = folder.plan("a.png", "b.png", "c.png", "d.png", "e.png")
    (folder.downloads / "b.png").write_text("other", encoding="utf-8")
    (folder.downloads / "c.png").unlink()
    (folder.downloads / "d.png").write_text("D.PNG", encoding="utf-8")  # just as long
    group = folder.answer(rows)
    assert folder.left() == ["b.png", "d.png"]
    assert [row.state for row in rows.values()] == ["moved", *["not moved"] * 3, "moved"]
    assert "Moved 2 of 5 files. Not moved: 3." in group.summary()
    report = group.report().splitlines()
    assert report[0] == "Not moved:"
    assert report[1].startswith("  b.png: it has changed since ordo planned this")
    assert report[2].startswith("  c.png: it is no longer there")
    assert report[3].startswith("  d.png: it has changed since ordo planned this")
    assert folder.states() == {"applied": 2}


@pytest.mark.parametrize(
    "exc",
    [
        OSError(errno.EIO, "Input/output error"),
        HandledElsewhereError("another ordo has just moved it"),
    ],
)
def test_a_failure_in_the_middle_does_not_stop_the_others(
    folder: Folder, monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    rows = folder.plan("a.png", "b.png", "c.png")
    fail_at(monkeypatch, "b.png", exc)
    group = folder.answer(rows)
    assert folder.left() == ["b.png"]
    assert "Moved 2 of 3 files. Not finished: 1." in group.summary()
    assert f"  b.png: {exc}" in group.report()
    assert rows[1].state == "not finished"
    assert rows[1].operation is not None


@pytest.mark.parametrize("known", [True, False])
def test_what_fails_for_every_file_ends_it(
    folder: Folder, monkeypatch: pytest.MonkeyPatch, known: bool
) -> None:
    """A history that is locked would take five seconds for each of them."""
    rows = folder.plan("a.png", "b.png", "c.png", "d.png")
    exc = sqlite3.OperationalError("disk I/O error")
    if known:
        exc.sqlite_errorcode = sqlite3.SQLITE_BUSY
    fail_at(monkeypatch, "b.png", exc)
    group = Group(rows, approve=True)
    try:
        settle_group(
            group,
            config_path=folder.home / "config.toml",
            journal_path=folder.home / "journal.sqlite3",
            on_file=lambda *_: None,
            on_row=lambda *_: None,
            cancelled=lambda: False,
        )
    except sqlite3.OperationalError:
        assert not known
    else:
        assert known
    assert folder.left() == ["b.png", "c.png", "d.png"]
    assert "Moved 1 of 4 files. Not finished: 1." in group.summary()
    assert "Stopped. Left as before: 2." in group.summary()
    assert "  b.png: " in group.report()


def test_a_configuration_that_broke_ends_it_and_moves_nothing(folder: Folder) -> None:
    rows = folder.plan("a.png", "b.png", "c.png")
    (folder.home / "config.toml").write_text("version =", encoding="utf-8")
    group = folder.answer(rows)
    assert folder.left() == ["a.png", "b.png", "c.png"]
    assert (group.done, group.tried) == (0, 1)


def test_a_stop_leaves_the_rest_as_before(folder: Folder) -> None:
    rows = folder.plan("a.png", "b.png", "c.png", "d.png")
    before = dict(rows)
    group = folder.answer(rows, cancelled=lambda: rows[1].state == "moved")
    assert folder.left() == ["c.png", "d.png"]
    assert "Moved 2 of 4 files. Stopped. Left as before: 2." in group.summary()
    assert [rows[2], rows[3]] == [before[2], before[3]]
    assert "Moved 2 of 2 files." in folder.answer(rows).summary()


def test_two_with_one_destination_do_not_replace_each_other(folder: Folder) -> None:
    rows = folder.plan("photo (1).png", "photo 1.png")
    assert rows[1].state == "collision"
    folder.answer(rows)
    there = sorted((folder.home / "Images").rglob("*.png"))
    assert sorted(path.read_text(encoding="utf-8") for path in there) == [
        "photo (1).png",
        "photo 1.png",
    ]
    assert folder.states() == {"applied": 2}


def copies(folder: Folder) -> dict[int, PlanRow]:
    """Two of one file, that would get the same name, and another one."""
    for name in ("photo (1).png", "photo 1.png"):
        (folder.downloads / name).write_text("the same", encoding="utf-8")
    return folder.plan("other.png")


def test_copies_of_one_file_go_to_the_trash(
    folder: Folder, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(folder.home / "share"))
    rows = copies(folder)
    assert [row.state for row in rows.values()] == ["planned", "planned", "duplicate"]
    assert "in the trash if the same file is there by then:\n  photo 1.png" in about(rows)[3]
    group = folder.answer(rows)
    assert "Moved 3 of 3 files." in group.summary()
    assert "To the trash, because the same file was already there: 1." in group.summary()


def test_copies_are_never_deleted_for_good_together(folder: Folder) -> None:
    """Neither when the plan says so, nor when the setting changed after it."""
    planned_before = copies(folder)
    folder.configure(disposal="unlink")
    rows = folder.plan()
    assert all(row.warning for row in rows.values())
    group = Group(rows, approve=True)
    assert not group.rows
    assert group.left_out == "Left out of Approve: 3 with a warning. Answer one at a time."

    refused = folder.answer(planned_before)
    assert refused.done == 0
    assert "your configuration now deletes a file for good" in refused.report()
    assert folder.left() == ["other.png", "photo (1).png", "photo 1.png"]
    assert folder.states() == {}


def test_a_rejection_of_many_in_auto_mode_says_once_that_it_does_not_bind(folder: Folder) -> None:
    folder.configure(mode="auto")
    group = folder.answer(folder.plan("a.png", "b.png"), approve=False)
    assert group.summary() == "Rejected 2 of 2 moves."
    assert group.report().count("auto mode") == 1
    assert folder.states() == {"rejected": 2}


def test_what_has_no_move_is_said_and_not_counted(folder: Folder) -> None:
    rows = folder.plan("a.png", "b.png")
    rows[0] = settle(
        rows[0],
        approve=True,
        config_path=folder.home / "config.toml",
        journal_path=folder.home / "journal.sqlite3",
    ).row
    approve, reject, hint, names = about(rows)
    assert (len(approve.rows), len(reject.rows)) == (1, 1)
    assert "Approve moves 1 file. Reject leaves 1 file where it is" in hint
    assert "Nothing to approve or reject: 1." in hint
    assert "  a.png: moved" in names
    assert "Moved 1 of 1 file." in folder.answer(rows).summary()
