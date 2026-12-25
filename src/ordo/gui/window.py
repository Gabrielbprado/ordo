"""The window: pick a folder, and see what ordo would do with each file.

It shows the plan and nothing else.  There is no button that moves a file.

**The plan is worked out in a thread of its own**, because reading a document or
asking a model takes seconds, and the window has to answer meanwhile.  That thread
opens the journal and closes it, and talks to the window only through signals.

**Nothing here is read as markup.**  Names and reasons were written by somebody
else.  Qt guesses whether a label or a tooltip is HTML, so every label is set to
plain text, there are no tooltips, and all text goes through `plain` first.
"""

from __future__ import annotations

import locale
import os
import signal
import socket
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QLibraryInfo,
    QModelIndex,
    QPersistentModelIndex,
    QSocketNotifier,
    Qt,
    QThread,
    Signal,
)
from PySide6.QtGui import (
    QAccessible,
    QAccessibleAnnouncementEvent,
    QCloseEvent,
    QTextOption,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ordo.cli.context import AppContext
from ordo.cli.render import shorten, warn
from ordo.errors import ConfigError, OrdoError
from ordo.gui.plan import PlanRow, PlanSummary, plain, plan_folder, words
from ordo.gui.platform import choose_platform
from ordo.visible import printable

__all__ = ["PlanWindow", "create_application", "run_window"]

_COLUMNS = ("File", "New name", "Destination", "State", "Reason")
_WIDTHS = (220, 280, 200, 90)

_DETAIL_LINES = 8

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
        failure = "Something went wrong inside ordo. The terminal has the details."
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
        except ConfigError as exc:
            failure = printable(str(exc))  # laid out in lines by ordo itself
        except (OrdoError, OSError) as exc:
            failure = plain(str(exc))
        finally:
            self.progress.emit(self._rows, 0, 0)
            self.ended.emit(summary, failure)

    def _hand_over(self, done: int, total: int) -> None:
        now = time.monotonic()
        if now - self._handed_over >= _HAND_OVER_SECONDS:
            self._handed_over = now
            self.progress.emit(self._rows.copy(), done, total)
            self._rows.clear()


class _PlanModel(QAbstractTableModel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.rows: list[PlanRow] = []

    def add(self, rows: list[PlanRow]) -> None:
        if rows:
            first = len(self.rows)
            self.beginInsertRows(QModelIndex(), first, first + len(rows) - 1)
            self.rows.extend(rows)
            self.endInsertRows()

    def clear(self) -> None:
        self.beginResetModel()
        self.rows.clear()
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:  # noqa: N802
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:  # noqa: N802
        return 0 if parent is not None and parent.isValid() else len(_COLUMNS)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role != Qt.ItemDataRole.DisplayRole or not index.isValid():
            return None
        row = self.rows[index.row()]
        return (row.name, row.new_name, row.destination, row.state, row.reason)[index.column()]

    def headerData(  # noqa: N802
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        return _COLUMNS[section] if orientation == Qt.Orientation.Horizontal else section + 1


class PlanWindow(QWidget):
    """The whole window."""

    def __init__(self, context: AppContext) -> None:
        super().__init__()
        self._context = context
        self._thread: _PlanThread | None = None
        self.setWindowTitle("ordo")
        self.resize(1040, 620)

        self.choose = QPushButton("Choose &folder…")
        self.choose.clicked.connect(self._pick)
        self.cancel = QPushButton("&Cancel")
        self.cancel.clicked.connect(self.stop)
        self.cancel.setEnabled(False)
        self.folder = QLineEdit()
        self.folder.setReadOnly(True)
        self.folder.setPlaceholderText("No folder chosen")
        self.folder.setAccessibleName("Folder")

        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        # Reachable with Tab, so that a screen reader can go back to it.
        self.status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByKeyboard
            | Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.status.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # A long name in a message must not make the window wider than the screen.
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.model = _PlanModel(self)
        self.table = _list_of_files(self.model)
        self.table.selectionModel().currentRowChanged.connect(self._show_details)
        self.details = _text_box()

        top = QHBoxLayout()
        top.addWidget(self.choose)
        top.addWidget(self.folder, stretch=1)
        top.addWidget(self.cancel)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.status)
        layout.addWidget(self.table, stretch=1)
        layout.addWidget(self.details)

        self._say("Choose a folder to see what ordo would do with each file. Nothing is moved.")

    @property
    def busy(self) -> bool:
        return self._thread is not None

    # Choosing the folder -----------------------------------------------------

    def _pick(self) -> None:
        dialog = QFileDialog(self, "Choose a folder", str(self._start_folder()))
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly)
        dialog.fileSelected.connect(self._picked)
        dialog.open()

    def _start_folder(self) -> Path:
        watched = [folder.path for folder in self._context.config.watch]
        # `Path.is_dir` raises for a folder it may not look at, before Python 3.14.
        return next((path for path in watched if os.path.isdir(path)), Path.home())  # noqa: PTH112

    def _picked(self, name: str) -> None:
        if name:
            self.show_plan(Path(name))

    # Working out the plan ----------------------------------------------------

    def show_plan(self, directory: Path) -> None:
        """Start working out the plan for `directory`, unless one is under way."""
        if self._thread is not None:
            return
        self.model.clear()
        self.details.clear()
        self.folder.setText(plain(shorten(directory)))
        self.folder.setPlaceholderText("")  # Orca reads it even when there is text
        self._say("Working out the plan…")
        self.choose.setEnabled(False)
        self.cancel.setEnabled(True)
        self.cancel.setFocus()
        thread = _PlanThread(self._context, directory, self)
        thread.progress.connect(self._add)
        thread.scan.connect(self._scanning)
        thread.ended.connect(self._ended)
        self._thread = thread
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
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.wait()  # it has nothing left to do but return
            thread.deleteLater()
        self.choose.setEnabled(True)
        moving_on = self.focusWidget() in (None, self.cancel, self.choose)
        self.cancel.setEnabled(False)
        if self.model.rows:
            if not self.table.currentIndex().isValid():
                self.table.selectRow(0)
            if moving_on:
                self.table.setFocus()
        elif moving_on:
            self.choose.setFocus()
        self._say(_outcome(summary) if summary is not None else failure)

    # Showing it --------------------------------------------------------------

    def _show_details(self, current: QModelIndex) -> None:
        if not current.isValid():
            self.details.clear()
            return
        row = self.model.rows[current.row()]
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
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self.status, message))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        """Close at once.  `run_window` waits for the thread, without a window."""
        if self._thread is not None:
            self._thread.requestInterruption()
        event.accept()


def _list_of_files(model: _PlanModel) -> QTableView:
    table = QTableView()
    table.setModel(model)
    table.setAccessibleName("Plan")
    table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
    table.setTabKeyNavigation(False)  # Tab leaves the list, arrows go through it
    table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    table.setWordWrap(False)
    table.verticalHeader().hide()
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setHighlightSections(False)
    for column, width in enumerate(_WIDTHS):
        table.setColumnWidth(column, width)
    return table


def _text_box() -> QPlainTextEdit:
    """For the names of one file in full, however long they are."""
    details = QPlainTextEdit()
    details.setReadOnly(True)
    details.setTabChangesFocus(True)
    details.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    details.setPlaceholderText("Select a file to see its names in full.")
    details.setAccessibleName("Details of the selected file")
    details.setFixedHeight(details.fontMetrics().lineSpacing() * _DETAIL_LINES)
    return details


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
    app = QApplication(["ordo", "-platform", platform])
    locale.setlocale(locale.LC_ALL, before)
    return app


def run_window(context: AppContext) -> int:
    """Open the window, and return the exit code once it is closed."""
    plugins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)) / "platforms"
    app = create_application(choose_platform(plugins))
    window = PlanWindow(context)
    window.show()
    with _closing_on_interrupt(app):
        code = int(app.exec())
        # From here on Ctrl+C ends the process.  An exception instead would leave
        # with the thread still running, and Qt aborts on that.
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        if not window.wait(_QUIET_CLOSE_MS):
            warn("ordo is finishing the file it was reading. Press Ctrl+C to stop now.")
            while not window.wait(_QUIET_CLOSE_MS):
                pass
    return code
