"""The window: pick a folder, see what ordo would do with each file, and answer.

A file moves only when the person approves its move.  Nothing selects several rows
but the person, and then one answer is about all of them: see `ordo.gui.group`.
Opening it works out a plan by itself, if one folder is configured, and no more.
The move itself is not made here: see `ordo.gui.settle`.  The history of what was
done takes the place of the plan when asked for: see `ordo.gui.history`.

**The work is done in a thread of its own**, because reading a document, asking a
model or copying to another disk takes seconds, and the window has to answer
meanwhile.  That thread opens the journal and closes it, and talks to the window
only through signals.  There is one at a time: a second journal in this process
would drop the lock that shows other processes a move in progress.

**Nothing here is read as markup.**  Names and reasons were written by somebody
else.  Qt guesses whether a label or a tooltip is HTML, so every label is set to
plain text, there are no tooltips, and all text goes through `plain` first.
"""

from __future__ import annotations

import locale
import os
import signal
import socket
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QItemSelection,
    QItemSelectionModel,
    QLibraryInfo,
    QSettings,
    QSocketNotifier,
    Qt,
    QThread,
    QTimer,
    Signal,
)
from PySide6.QtGui import QCloseEvent, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from rich.text import Text

from ordo.cli.context import AppContext
from ordo.cli.render import console, shorten, warn
from ordo.errors import OrdoError
from ordo.gui.group import Group, UndoGroup, about, settle_group, undo_group
from ordo.gui.history import History, HistoryRow, Undone, read_history, undo
from ordo.gui.history_view import HistoryView
from ordo.gui.menu import APP_ID, is_in_menu
from ordo.gui.plan import PlanRow, PlanSummary, explain, in_use, plain, plan_folder, words
from ordo.gui.platform import choose_platform
from ordo.gui.settle import Settled, not_settled, settle
from ordo.gui.setup_view import SetupWindow
from ordo.gui.widgets import (
    RowModel,
    announce,
    choose_folder,
    details_box,
    hint_label,
    list_of,
    message_label,
    selected_rows,
)
from ordo.visible import printable

__all__ = ["PlanWindow", "create_application", "run_window", "show_problem"]

_WENT_WRONG = (
    "Something went wrong inside ordo. The terminal has the details. If you opened ordo from "
    "the menu, run ordo gui in a terminal to see them."
)

_COLUMNS = ("File", "New name", "Destination", "State", "Reason")
_WIDTHS = (220, 280, 200, 90)

_TO_HISTORY = "&History"
_TO_PLAN = "Back to the &plan"

_CANCEL = "&Cancel"
_STOP = "&Stop"

#: How narrow the warning about deleting may get, so that it stays a few lines high.
_WARNING_CHARACTERS = 40

#: How often the thread hands over what it has.  A signal per file would keep the
#: window busy drawing in a folder with thousands of them.
_HAND_OVER_SECONDS = 0.1

#: How long closing may take before the terminal says what it is waiting for.
_QUIET_CLOSE_MS = 1000


class _PlanThread(QThread):
    """Works out one plan, and hands it over in pieces."""

    progress = Signal(list, int, int)
    #: How many files are done, and how many there are, as a scan is read.
    scan = Signal(int, int)
    #: The summary, or `None` and what went wrong.
    ended = Signal(object, str)

    def __init__(self, context: AppContext, directory: Path, parent: QWidget) -> None:
        super().__init__(parent)
        self._context = context
        self._directory = directory
        self._rows: list[PlanRow] = []
        self._handed_over = 0.0

    def run(self) -> None:
        summary: PlanSummary | None = None
        failure = _WENT_WRONG
        try:
            summary = plan_folder(
                self._directory,
                config_path=self._context.config_path,
                state_dir=self._context.state_dir,
                journal_path=self._context.journal_path,
                on_row=self._rows.append,
                on_progress=self._hand_over,
                on_scan=self.scan.emit,
                cancelled=self.isInterruptionRequested,
            )
        except (OrdoError, OSError, sqlite3.DatabaseError) as exc:
            known = explain(exc, self._context.journal_path)
            if in_use(exc):
                known = (
                    "Another program is using the history of ordo, so the plan is not complete. "
                    "Nothing was moved. Try again in a moment."
                )
            if not known:
                raise
            failure = known
            if isinstance(exc.__cause__, FileNotFoundError):
                failure += (
                    ". If it is on a disk that is not connected, connect it and choose the "
                    "folder again."
                )
        finally:
            self.progress.emit(self._rows, 0, 0)
            self.ended.emit(summary, failure)

    def _hand_over(self, done: int, total: int) -> None:
        now = time.monotonic()
        if now - self._handed_over >= _HAND_OVER_SECONDS:
            self._handed_over = now
            self.progress.emit(self._rows.copy(), done, total)
            self._rows.clear()


class _SettleThread(QThread):
    """Approves or rejects one move."""

    #: What became of it, or `None` and what went wrong.
    ended = Signal(object, str)

    def __init__(
        self, context: AppContext, row: PlanRow, parent: QWidget, *, approve: bool
    ) -> None:
        super().__init__(parent)
        self._context = context
        self._row = row
        self._approve = approve

    def run(self) -> None:
        settled: Settled | None = None
        failure = f"{_WENT_WRONG} There, ordo doctor says whether a move was interrupted."
        try:
            settled = settle(
                self._row,
                approve=self._approve,
                config_path=self._context.config_path,
                journal_path=self._context.journal_path,
            )
        except (OrdoError, OSError, sqlite3.DatabaseError) as exc:
            known = not_settled(
                self._row, exc, approve=self._approve, journal_path=self._context.journal_path
            )
            if not known:
                raise
            failure = known
        finally:
            self.ended.emit(settled, failure)


class _GroupThread(QThread):
    """Approves, rejects or undoes several moves, one after the other."""

    #: Which file of the group is next, and its name.
    progress = Signal(int, str)
    #: The number of a row, and the row as it is now.
    row = Signal(int, object)
    #: What went wrong, if it was not about one file.
    ended = Signal(str)

    def __init__(self, context: AppContext, group: Group | UndoGroup, parent: QWidget) -> None:
        super().__init__(parent)
        self.group = group
        journal_path = context.journal_path
        self._work = (
            partial(undo_group, group, journal_path=journal_path)
            if isinstance(group, UndoGroup)
            else partial(
                settle_group, group, config_path=context.config_path, journal_path=journal_path
            )
        )

    def run(self) -> None:
        failure = f"{_WENT_WRONG} There, ordo doctor says whether a move was interrupted."
        try:
            self._work(
                on_file=self.progress.emit,
                on_row=self.row.emit,
                cancelled=self.isInterruptionRequested,
            )
            failure = ""
        finally:
            self.ended.emit(failure)


class _HistoryThread(QThread):
    """Reads the history, or undoes one move of it."""

    #: What `work` returned, or `None` and what went wrong.
    ended = Signal(object, str)

    def __init__(
        self, work: Callable[[], object], journal_path: Path, in_use_already: str, parent: QWidget
    ) -> None:
        super().__init__(parent)
        self._work = work
        self._journal_path = journal_path
        self._in_use_already = in_use_already

    def run(self) -> None:
        result: object = None
        failure = _WENT_WRONG
        try:
            result = self._work()
        except (OrdoError, OSError, sqlite3.DatabaseError) as exc:
            known = self._in_use_already if in_use(exc) else explain(exc, self._journal_path)
            if not known:
                raise
            failure = known
        finally:
            self.ended.emit(result, failure)


def _cells(row: PlanRow) -> tuple[str, ...]:
    return (row.name, row.new_name, row.destination, row.state, row.reason)


class PlanWindow(QWidget):
    """The whole window."""

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self._context = context
        self._thread: _PlanThread | _SettleThread | _GroupThread | _HistoryThread | None = None
        #: The row whose move is being approved or rejected.
        self._settling = 0
        #: The move that is being undone, and the row it is in.
        self._undoing: tuple[int, HistoryRow] | None = None
        #: What was said about the plan before the history took its place.
        self._said_of_plan = ""
        #: Whether files of the folder may be missing from the plan.
        self._incomplete = False
        #: The rows that were selected when each button was pressed.
        self._aimed: dict[QPushButton, list[int]] = {}
        #: What the summary of the last answer leaves out, by name, if it was about several.
        self.report = ""
        self.setWindowTitle("ordo")
        self.resize(1040, 620)

        self.choose = QPushButton("Choose &folder…")
        self.choose.clicked.connect(self._pick)
        watched = [folder.path for folder in context.config.watch if folder.enabled]
        self._configured = list(dict.fromkeys(watched))
        self.configured = QPushButton("Configured f&olders")
        self.configured.setMenu(self._menu_of_folders())
        self.configured.setHidden(not self._configured)
        self.cancel = QPushButton(_CANCEL)
        self.cancel.clicked.connect(self.stop)
        self.cancel.hide()  # until there is something to cancel
        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        self.folder.setPlaceholderText("No folder chosen")
        self.folder.setAccessibleName("Folder")
        #: Goes from the plan to the history and back.
        self.switch = QPushButton(_TO_HISTORY)
        self.switch.clicked.connect(self._switch)

        self.status = message_label()

        self.model = RowModel(_COLUMNS, _cells, self)
        self.table = list_of(self.model, "Plan", _WIDTHS, several=True)
        self.table.selectionModel().selectionChanged.connect(self._show_details)
        #: That Approve may delete the selected file for good.
        self.warning = message_label()
        self.warning.hide()
        self.approve = self._answer("&Approve", approve=True)
        self.reject = self._answer("&Reject", approve=False)
        self.select_all = QPushButton("Select a&ll")
        self.select_all.setAccessibleDescription(
            "Selects every move that can be approved together with others."
        )
        self.select_all.clicked.connect(self._select_all)
        #: What the two buttons would do, or why they are off.
        self.hint = hint_label()
        self.details = details_box()
        self.history = HistoryView()
        self.history.hide()
        self.history.undo_asked.connect(self._undo)

        self._lay_out()
        self._say(
            "Choose a folder to see what ordo would do with each file. "
            "A file moves only when you approve its move."
        )
        self._show_answers()

    def _lay_out(self) -> None:
        top = QHBoxLayout()
        top.addWidget(self.choose)
        top.addWidget(self.configured)
        top.addWidget(self.folder, stretch=1)
        top.addWidget(self.cancel)
        top.addWidget(self.switch)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.status)
        layout.addWidget(self.table, stretch=1)
        layout.addWidget(self.warning)
        answers = QHBoxLayout()
        answers.addWidget(self.approve)
        answers.addWidget(self.reject)
        answers.addWidget(self.select_all)
        answers.addWidget(self.hint, stretch=1)
        layout.addLayout(answers)
        layout.addWidget(self.details)
        layout.addWidget(self.history, stretch=1)

    @property
    def busy(self) -> bool:
        return self._thread is not None

    @property
    def settling(self) -> bool:
        """Whether a move is being approved or rejected right now."""
        return isinstance(self._thread, _SettleThread) or isinstance(self.group, Group)

    @property
    def group(self) -> Group | UndoGroup | None:
        """The moves that are being approved, rejected or undone together right now."""
        return self._thread.group if isinstance(self._thread, _GroupThread) else None

    @property
    def undoing(self) -> int | None:
        """The number of the move that is being undone right now, if there is one."""
        if isinstance(self.group, UndoGroup):
            return self.group.current
        return None if self._undoing is None else self._undoing[1].number

    # Choosing the folder -----------------------------------------------------

    def _pick(self) -> None:
        choose_folder(self, "Choose a folder", self._start_folder(), self.show_plan)

    def _start_folder(self) -> Path:
        watched = [folder.path for folder in self._context.config.watch]
        # `Path.is_dir` raises for a folder it may not look at, before Python 3.14.
        return next((path for path in watched if os.path.isdir(path)), Path.home())  # noqa: PTH112

    def _menu_of_folders(self) -> QMenu:
        menu = QMenu(self)
        for folder in self._configured:
            # An `&` would be taken for the mark of an Alt key.
            action = menu.addAction(plain(shorten(folder)).replace("&", "&&"))
            action.triggered.connect(partial(self._show_configured, folder))
        return menu

    def _show_configured(self, folder: Path, _checked: bool = False) -> None:
        self.show_plan(folder)

    def open_configured(self) -> None:
        """Start with the plan of the configured folder, or ask which one if there are several."""
        if self._thread is not None or not self._configured or not self.isVisible():
            return
        if len(self._configured) == 1:
            self.show_plan(self._configured[0])
            return
        self.configured.setFocus()
        self._say(
            f"Choose one of your {len(self._configured)} configured folders, or any other, to see "
            "what ordo would do with each file. A file moves only when you approve its move."
        )

    # Working out the plan ----------------------------------------------------

    def show_plan(self, directory: Path) -> None:
        """Start working out the plan for `directory`, unless one is under way."""
        if self._thread is not None:
            return
        self._show_view(history=False)
        self.model.clear()
        self._aimed.clear()
        self.details.clear()
        self.folder.setText(plain(shorten(directory)))
        self.folder.setPlaceholderText("")  # Orca reads it even when there is text
        self._say("Working out the plan…")
        self._offer_other_views(False)
        self.cancel.setText(_CANCEL)
        self.cancel.show()
        self.cancel.setFocus()
        thread = _PlanThread(self._context, directory, self)
        thread.progress.connect(self._add)
        thread.scan.connect(self._scanning)
        thread.ended.connect(self._ended)
        self._thread = thread
        self._show_answers()
        thread.start()

    def stop(self) -> None:
        """Stop after the file that is being read now."""
        if self._thread is not None:
            self._thread.requestInterruption()
            self._say("Stopping after the current file…")

    def wait(self, milliseconds: int) -> bool:
        """Whether the thread is done, after waiting that long at most."""
        return self._thread is None or self._thread.wait(milliseconds)

    def _add(self, rows: list[PlanRow], done: int, total: int) -> None:
        self.model.add(rows)
        if total and self._thread is not None and not self._thread.isInterruptionRequested():
            self.status.setText(f"Working out the plan: {done} of {total}…")

    def _scanning(self, done: int, total: int) -> None:
        if self._thread is not None and not self._thread.isInterruptionRequested():
            self.status.setText(
                f"Working out the plan: {done} of {total}. Reading a scanned document…"
            )

    def _ended(self, summary: PlanSummary | None, failure: str) -> None:
        self._let_go()
        moving_on = self.focusWidget() in (None, self.cancel, self.choose, self.configured)
        self._incomplete = summary is None or summary.cancelled
        self.cancel.hide()
        if self.model.rows:
            if not self.table.currentIndex().isValid():
                self.table.selectRow(0)
            if moving_on:
                self.table.setFocus()
        elif moving_on:
            self.choose.setFocus()
        self._show_answers()
        self._say(_outcome(summary) if summary is not None else failure)

    def _let_go(self) -> None:
        """Forget the thread that has just ended."""
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.wait()  # it has nothing left to do but return
            thread.deleteLater()
        self._offer_other_views(True)

    def _offer_other_views(self, on: bool) -> None:
        self.choose.setEnabled(on)
        self.configured.setEnabled(on)
        self.switch.setEnabled(on)

    # Approving and rejecting -------------------------------------------------

    def _answer(self, text: str, *, approve: bool) -> QPushButton:
        """A button that answers about the rows selected when it was *pressed*.

        With its Alt key, Qt clicks a button a moment after pressing it, and the
        person may be on the next file by then.
        """
        button = QPushButton(text)

        def aim() -> None:
            self._aimed[button] = selected_rows(self.table)
            if approve and not self._warning_is_readable():
                del self._aimed[button]
                self._say(
                    "Nothing was moved: the window is too small to show the whole warning about "
                    "Approve. Make it larger and try again."
                )

        def settle_it() -> None:
            aimed = self._aimed.pop(button, [])
            if len(aimed) == 1:
                self._settle(aimed[0], approve=approve)
            elif aimed:
                self._settle_group(aimed, approve=approve)

        button.pressed.connect(aim)
        button.clicked.connect(settle_it)
        return button

    def _select_all(self) -> None:
        """Select every move that Approve takes together with others, and say what is left out."""
        rows = self.model.rows
        group = Group(dict(enumerate(rows)), approve=True)
        nothing = len(rows) - len(group.rows) - len(group.alone)
        left = [
            group.left_out,
            f"Nothing to approve: {nothing}." if nothing else "",
            "The plan is not complete, so the folder may have more files than this list."
            if self._incomplete
            else "",
        ]
        self.table.setFocus()
        if group.rows:
            self._select(list(group.rows))
            said = f"Selected {len(group.rows)} of the {len(rows)} files in the list."
            if self.table.verticalScrollBar().maximum() > 0:
                said += " Scroll to see them all."
        else:
            said = "Nothing was selected: no move here can be approved together with others."
        self._say(" ".join(part for part in (said, *left) if part))

    def _select(self, numbers: list[int]) -> None:
        """Select these rows, in ascending order, and no other."""
        selection = QItemSelection()
        first = numbers[0]
        for number, after in zip(numbers, [*numbers[1:], -1], strict=True):
            if after != number + 1:
                selection.select(self.model.index(first, 0), self.model.index(number, 0))
                first = after
        flags = QItemSelectionModel.SelectionFlag
        chosen = self.table.selectionModel()
        chosen.setCurrentIndex(self.model.index(numbers[0], 0), flags.NoUpdate)
        chosen.select(selection, flags.ClearAndSelect | flags.Rows)

    def _settle(self, number: int, *, approve: bool) -> None:
        if self._thread is not None:
            return
        row = self.model.rows[number]
        if self.focusWidget() in (None, self.approve, self.reject, self.select_all):
            self.table.setFocus()  # the buttons are off for now, and it leads on
        self._offer_other_views(False)
        self._say(
            f"Checking and moving {row.name}…" if approve else f"Rejecting the move of {row.name}…"
        )
        thread = _SettleThread(self._context, row, self, approve=approve)
        thread.ended.connect(self._settled)
        self._thread = thread
        self._settling = number
        self.report = ""
        self._show_answers()
        # The history may have taken the place of the plan since the button was pressed.
        self.history.switch_off(f"Undo is off until ordo is done with {row.name}.")
        thread.start()

    def _settled(self, settled: Settled | None, failure: str) -> None:
        self._let_go()
        if settled is not None:
            self.model.replace(self._settling, settled.row)
        self.history.switch_off("")
        self._show_details()
        self._say(settled.message if settled is not None else failure)

    def _settle_group(self, numbers: list[int], *, approve: bool) -> None:
        group = Group({number: self.model.rows[number] for number in numbers}, approve=approve)
        if self._thread is not None or not group.rows:
            return
        if self.focusWidget() in (None, self.approve, self.reject, self.select_all):
            self.table.setFocus()
        self._start_group(
            group,
            "Checking and moving" if approve else "Rejecting the moves of",
            then=self._group_ended,
        )

    def _start_group(
        self, group: Group | UndoGroup, doing: str, *, then: Callable[[str], None]
    ) -> None:
        self._offer_other_views(False)
        self.cancel.setText(_STOP)
        self.cancel.show()
        self._say(f"{doing} {len(group.rows)} files…")
        thread = _GroupThread(self._context, group, self)
        undoing = isinstance(group, UndoGroup)
        thread.progress.connect(partial(self._at_file, doing, len(group.rows)))
        thread.row.connect(self.history.model.replace if undoing else self.model.replace)
        thread.ended.connect(then)
        self._thread = thread
        self.report = ""
        self._show_answers()
        self.history.switch_off(
            "Undo is off until ordo is done with the files you selected. "
            "Stop finishes the current one and leaves the rest as they are."
        )
        thread.start()

    def _at_file(self, doing: str, total: int, number: int, name: str) -> None:
        if self._thread is not None and not self._thread.isInterruptionRequested():
            self.status.setText(f"{doing} {number} of {total}: {name}…")

    def _group_ended(self, failure: str) -> None:
        group = self.group
        self._let_go()
        if self.focusWidget() in (None, self.cancel):
            self.table.setFocus()
        self.cancel.hide()
        self.history.switch_off("")
        self._show_details()
        if group is not None:
            self.report = group.report()
            if self.report:
                self.details.setPlainText(self.report)
            self._say(f"{failure} {group.summary()}".lstrip())

    def _show_answers(self) -> None:
        """Turn the buttons on or off, and say what they do or why they are off."""
        self.select_all.setEnabled(self._thread is None and bool(self.model.rows))
        selected = selected_rows(self.table)
        if len(selected) > 1:
            self._show_group_answers(selected)
            return
        row = self.model.rows[selected[0]] if selected else None
        ready = self._thread is None and row is not None and row.operation is not None
        self.approve.setText("&Approve")
        self.reject.setText("&Reject")
        self.approve.setEnabled(ready)
        self.reject.setEnabled(ready and row is not None and row.state != "rejected")
        self._show_hint(row.hint if row is not None else "", row.warning if row is not None else "")

    def _show_group_answers(self, selected: list[int]) -> None:
        approve, reject, hint, _ = about({number: self.model.rows[number] for number in selected})
        for button, text, group in (
            (self.approve, "&Approve", approve),
            (self.reject, "&Reject", reject),
        ):
            button.setText(f"{text} {len(group.rows)}")
            button.setEnabled(self._thread is None and bool(group.rows))
        self._show_hint(hint, "")

    def _show_hint(self, hint: str, warning: str) -> None:
        """Say what the two buttons do for what is selected, unless they are off for now."""
        if self.group is not None:
            hint = (
                "The other buttons are off until ordo is done with the files you selected. "
                "Stop finishes the current one and leaves the rest as they are."
            )
        elif self.settling:
            name = self.model.rows[self._settling].name
            hint = f"The buttons are off until ordo is done with {name}."
        elif isinstance(self._thread, _PlanThread):
            hint = "The other buttons are off until the plan is complete. Cancel ends it early."
        elif not self.model.rows:
            hint = "Approve and Reject are off because there is no plan."
        elif not selected_rows(self.table):
            hint = "Approve and Reject are off until you select a file."
        self.hint.setText(hint)
        if not self.history.isHidden():
            warning = ""
        self.warning.setText(warning)
        if warning:
            self.warning.show()
            self._make_room()
        elif not self.warning.isHidden():
            self.setMinimumSize(0, 0)  # leaves it to the layout again
            self.warning.hide()
        for button in (self.approve, self.reject):
            button.setAccessibleDescription(f"{warning} {hint}".lstrip())

    def _make_room(self) -> None:
        """Keep the window large enough for the whole warning, if there is one.

        In a window that is too small, Qt takes the height from the tallest rows.
        So the warning is whole when every row could be as high as it is.
        """
        layout = self.layout()
        if layout is None or not self.warning.text():
            return
        narrowest = self.warning.fontMetrics().averageCharWidth() * _WARNING_CHARACTERS
        self.warning.setMinimumWidth(narrowest)
        margins = layout.contentsMargins()
        width = max(self.width() - margins.left() - margins.right(), narrowest)
        row = self.warning.heightForWidth(width) + layout.spacing()
        rows = layout.count() - 1  # all but the history, which is hidden then
        height = row * rows + margins.top() + margins.bottom()
        self.setMinimumHeight(max(height, layout.minimumSize().height()))

    def _warning_is_readable(self) -> bool:
        """Whether all of the warning is in the window, or there is none.

        A full screen or a desktop with tiles can make the window smaller than it
        asks for.
        """
        warning = self.warning
        return not warning.text() or (
            warning.height() >= warning.heightForWidth(warning.width())
            and warning.visibleRegion().boundingRect() == warning.rect()
        )

    # The history -------------------------------------------------------------

    def _switch(self) -> None:
        if self.history.isHidden():
            self.show_history()
        else:
            self._back_to_plan()

    def _show_view(self, *, history: bool) -> None:
        answers = (self.approve, self.reject, self.select_all, self.hint)
        for widget in (self.table, *answers, self.details):
            widget.setHidden(history)
        self.history.setHidden(not history)
        self.switch.setText(_TO_PLAN if history else _TO_HISTORY)
        self._show_answers()

    def show_history(self) -> None:
        """Start reading the history, unless something is under way."""
        if self._thread is not None:
            return
        if self.history.isHidden():
            self._said_of_plan = self.status.text()
        self.history.model.clear()
        self._show_view(history=True)
        self._say("Reading the history…")
        self._work_on_history(
            partial(read_history, self._context.journal_path),
            then=self._listed,
            off="Undo is off until the history is read.",
            in_use_already="Another program is using the history of ordo. Try again in a moment.",
        )

    def _listed(self, listed: History | None, failure: str) -> None:
        self._let_go()
        rows = listed.rows if listed is not None else []
        self.history.model.add(rows)
        if rows:
            self.history.table.selectRow(0)
            self.history.table.setFocus()
        else:
            self.switch.setFocus()
        self.history.switch_off("")
        self._say(_contents(listed) if listed is not None else failure)

    def _back_to_plan(self) -> None:
        self._show_view(history=False)
        if self.model.rows:
            self.table.setFocus()
        self._say(self._said_of_plan)

    def _undo(self, numbers: list[int]) -> None:
        if self._thread is not None:
            return
        rows = {number: self.history.model.rows[number] for number in numbers}
        if self.focusWidget() in (None, self.history.undo):
            self.history.table.setFocus()  # the button is off for now
        if len(rows) > 1:
            group = UndoGroup(rows)
            if group.rows:
                self._start_group(group, "Putting back", then=self._undo_group_ended)
            return
        ((number, row),) = rows.items()
        self.report = ""
        self._undoing = number, row
        self._say(f"Putting {row.name} back…")
        self._work_on_history(
            partial(undo, row, journal_path=self._context.journal_path),
            then=self._undone,
            off=f"Undo is off until ordo is done with {row.name}.",
            in_use_already=(
                f"{row.name} was not put back: another program is using the history of ordo. "
                "Nothing was changed. Try again in a moment."
            ),
        )

    def _undone(self, undone: Undone | None, failure: str) -> None:
        self._let_go()
        if undone is not None and self._undoing is not None:
            self.history.model.replace(self._undoing[0], undone.row)
            if undone.row.state == "undone":
                self._plan_is_old()
        self._undoing = None
        self.history.switch_off("")
        self._say(undone.message if undone is not None else failure)

    def _undo_group_ended(self, failure: str) -> None:
        group = self.group
        self._let_go()
        if self.focusWidget() in (None, self.cancel):
            self.history.table.setFocus()
        self.cancel.hide()
        self.history.switch_off("")
        if isinstance(group, UndoGroup):
            if group.back:
                self._plan_is_old()
            self.report = group.report()
            self.history.details.setPlainText(self.report)
            self._say(f"{failure} {group.summary()}".lstrip())

    def _plan_is_old(self) -> None:
        if self.model.rows:
            self._said_of_plan = (
                "A file was put back after this plan was made. "
                "Choose the folder again for a new plan."
            )

    def _work_on_history(
        self,
        work: Callable[[], object],
        *,
        then: Callable[[Any, str], None],
        off: str,
        in_use_already: str,
    ) -> None:
        self._offer_other_views(False)
        self.history.switch_off(off)
        thread = _HistoryThread(work, self._context.journal_path, in_use_already, self)
        thread.ended.connect(then)
        self._thread = thread
        self._show_answers()
        thread.start()

    # Showing it --------------------------------------------------------------

    def _show_details(self) -> None:
        self._show_answers()
        selected = selected_rows(self.table)
        if not selected:
            self.details.clear()
            return
        if len(selected) > 1:
            *_, text = about({number: self.model.rows[number] for number in selected})
            self.details.setPlainText(text)
            return
        row = self.model.rows[selected[0]]
        details = {
            "File": row.name,
            "New name": row.new_name,
            "Destination": row.destination,
            "State": row.state,
            "Reason": row.reason,
            "Category": row.category,
            "Decided by": row.decided_by,
        }
        self.details.setPlainText(
            "\n".join(f"{name}: {value}" for name, value in details.items() if value)
        )

    def _say(self, message: str) -> None:
        """Show a message, and have a screen reader say it."""
        self.status.setText(message)
        announce(self.status, message)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._make_room()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        """Close at once.  `run_window` waits for the thread, without a window."""
        if self._thread is not None:
            self._thread.requestInterruption()
        event.accept()


def _outcome(summary: PlanSummary) -> str:
    parts = []
    if summary.cancelled:
        parts.append("Cancelled, so the plan is not complete.")
    if summary.files:
        parts.append(f"{summary.files} file(s) in the plan.")
    elif not (summary.failures or summary.unfinished or summary.elsewhere):
        parts.append("There are no files to organize here.")
    if summary.failures:
        parts.append(f"{summary.failures} could not be planned.")
    if summary.unfinished:
        parts.append(f"{summary.unfinished} may still be changing; look again later.")
    if summary.elsewhere:
        parts.append(f"{summary.elsewhere} already taken care of by another run.")
    if summary.skipped:
        codes = ", ".join(
            f"{count} {words(code)}" for code, count in sorted(summary.skipped.items())
        )
        parts.append(f"Skipped: {codes}.")
    if summary.retention:
        parts.append(summary.retention)
    parts.append("Nothing was moved.")
    return " ".join(parts)


def _contents(history: History) -> str:
    if not history.rows:
        return "The history is empty. What ordo does with your files will be listed here."
    message = f"{len(history.rows)} operation(s) in the history, the newest first."
    if history.older:
        message = (
            f"The newest {len(history.rows)} operations of the history. For an older one, use "
            "ordo history and ordo undo in the terminal."
        )
    return (
        f"{message} Undo puts the files of the selected ones back, if there is a way. "
        "Select several with Shift or Ctrl."
    )


@contextmanager
def _closing_on_interrupt(app: QApplication) -> Iterator[None]:
    """Let Ctrl+C in the terminal close the window.

    Python runs a signal handler only between two of its own instructions, and
    there are none while Qt waits.  So the signal is written to a socket that Qt
    watches, which costs nothing while nothing happens.
    """
    receiver, sender = socket.socketpair()
    with receiver, sender:
        receiver.setblocking(False)
        sender.setblocking(False)
        notifier = QSocketNotifier(receiver.fileno(), QSocketNotifier.Type.Read)
        notifier.activated.connect(app.quit)
        handler = signal.signal(signal.SIGINT, lambda *_: None)
        wakeup = signal.set_wakeup_fd(sender.fileno())
        try:
            yield
        finally:
            signal.set_wakeup_fd(wakeup)
            signal.signal(signal.SIGINT, handler)
            notifier.setEnabled(False)


def create_application(platform: str) -> QApplication:
    """Qt, on `platform`, with the locale of the process as it was.

    Qt switches it to the one of the desktop, and the errors of the system would
    then be in another language than the rest of the text around them.
    """
    before = locale.setlocale(locale.LC_ALL)
    if is_in_menu():
        # Has the icon.  Without the entry, the desktop refuses the name, and Qt
        # says so in the terminal.
        QApplication.setDesktopFileName(APP_ID)
    app = QApplication(["ordo", "-platform", platform])
    locale.setlocale(locale.LC_ALL, before)
    return app


def _platform() -> str:
    plugins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)) / "platforms"
    return choose_platform(plugins)


def show_problem(what: str, advice: str) -> None:
    """Say in a window why there is no other, and return when it is closed."""
    app = QApplication.instance() or create_application(_platform())
    box = QMessageBox()
    box.setWindowTitle("ordo")
    box.setIcon(QMessageBox.Icon.Warning)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(what)
    box.setInformativeText(printable(advice))
    box.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByMouse
        | Qt.TextInteractionFlag.TextSelectableByKeyboard
    )
    box.exec()
    del box, app  # in this order


def _finishing(window: PlanWindow) -> str:
    """What the window is in the middle of, for the terminal."""
    if isinstance(window.group, UndoGroup):
        return (
            "the undo of the current file, and leaves the others as they are. "
            f"After Ctrl+C, run ordo undo {window.undoing}."
        )
    if window.group is not None:
        return "the current file, and leaves the others as they are. After Ctrl+C, run ordo doctor."
    if window.settling:
        return "the move you answered about. After Ctrl+C, run ordo doctor."
    if window.undoing is not None:
        return f"the undo. After Ctrl+C, run ordo undo {window.undoing}."
    return "the file it was reading. Press Ctrl+C to stop now."


def run_window(context: AppContext, *, set_up: bool = False) -> int:
    """Open the window, and return the exit code once it is closed.

    With `set_up`, the configuration is made in a window that comes before it.
    Nothing else opens, and nothing was created, if the person leaves that one.
    """
    app = create_application(_platform())
    look_at = None
    if set_up:
        # Qt's own folder dialog writes the folders it was in to a file of Qt's when it
        # is left, and leaving creates nothing here.  Without a place, it does not.
        QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, os.devnull)
        setup = SetupWindow(context.config_path)
        setup.show()
        with _closing_on_interrupt(app):
            app.exec()
        if setup.made is None:
            return 0
        _ = context.config  # may be somebody else's, and not valid
        if setup.made.notice is not None:
            show_problem(*setup.made.notice)
        if setup.made.ours:
            look_at = setup.folders.look_at
    window = PlanWindow(context)
    window.show()
    if look_at is not None:
        window.show_plan(look_at)
    elif not set_up:  # then somebody else made the configuration a moment ago
        QTimer.singleShot(0, window.open_configured)  # the window comes first
    with _closing_on_interrupt(app):
        code = int(app.exec())
        # From here on Ctrl+C ends the process.  An exception instead would leave
        # with the thread still running, and Qt aborts on that.
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        answering = window.settling or window.undoing is not None
        finishing = _finishing(window)
        if not window.wait(_QUIET_CLOSE_MS):
            warn(f"ordo is finishing {finishing}")
            while not window.wait(_QUIET_CLOSE_MS):
                pass
        if answering:
            app.processEvents()  # hands over what became of it, which nobody saw
            console.print(Text(window.status.text()))
            if window.report:
                console.print(Text(window.report))
    return code
