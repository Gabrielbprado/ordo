"""Answers of the window about one move, without a window and without Qt."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from ordo.gui import settle as settle_module
from ordo.gui.plan import PlanRow, plan_folder
from ordo.gui.settle import Settled, settle
from ordo.journal.store import Journal
from ordo.pipeline.approval import ApprovalResult

CONFIG = """
version = 1
mode = "{mode}"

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

    def configure(self, mode: str) -> None:
        text = CONFIG.format(home=self.home, mode=mode)
        (self.home / "config.toml").write_text(text, encoding="utf-8")

    def row(self) -> PlanRow:
        rows: list[PlanRow] = []
        plan_folder(
            self.source.parent,
            config_path=self.home / "config.toml",
            state_dir=self.home,
            journal_path=self.home / "journal.sqlite3",
            on_row=rows.append,
            on_progress=lambda *_: None,
            cancelled=lambda: False,
        )
        assert len(rows) == 1
        return rows[0]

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
    assert settled.message.endswith("To put it back, run ordo undo 1 in the terminal.")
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
    assert f"there is still a file at {folder.source}." in message
