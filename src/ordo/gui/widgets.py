"""The pieces that both views of the window are made of.  See `ordo.gui.window`."""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Generic, TypeVar

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent, QTextOption
from PySide6.QtWidgets import (
    QFileDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSizePolicy,
    QTableView,
    QWidget,
)

__all__ = [
    "RowModel",
    "TextBox",
    "announce",
    "choose_folder",
    "details_box",
    "hint_label",
    "list_of",
    "message_label",
    "selected_rows",
]

_DETAIL_LINES = 8
_HINT_LINES = 2

RowT = TypeVar("RowT")


class RowModel(QAbstractTableModel, Generic[RowT]):
    """Rows of one kind, and what each column shows of one."""

    def __init__(
        self, columns: Sequence[str], cells: Callable[[RowT], tuple[str, ...]], parent: QWidget
    ) -> None:
        super().__init__(parent)
        self.rows: list[RowT] = []
        self._columns = columns
        self._cells = cells

    def add(self, rows: list[RowT]) -> None:
        if rows:
            first = len(self.rows)
            self.beginInsertRows(QModelIndex(), first, first + len(rows) - 1)
            self.rows.extend(rows)
            self.endInsertRows()

    def replace(self, number: int, row: RowT) -> None:
        self.rows[number] = row
        self.dataChanged.emit(self.index(number, 0), self.index(number, len(self._columns) - 1))

    def clear(self) -> None:
        self.beginResetModel()
        self.rows.clear()
        self.endResetModel()

    def rowCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:  # noqa: N802
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex | None = None) -> int:  # noqa: N802
        return 0 if parent is not None and parent.isValid() else len(self._columns)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role != Qt.ItemDataRole.DisplayRole or not index.isValid():
            return None
        return self._cells(self.rows[index.row()])[index.column()]

    def headerData(  # noqa: N802
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        return self._columns[section] if orientation == Qt.Orientation.Horizontal else section + 1


def list_of(
    model: QAbstractTableModel, name: str, widths: Sequence[int], *, several: bool = False
) -> QTableView:
    """A table where one row at a time is selected, or `several` with Ctrl and Shift.

    `name` is for a screen reader.
    """
    table = QTableView()
    table.setModel(model)
    table.setAccessibleName(name)
    table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    mode = QTableView.SelectionMode
    table.setSelectionMode(mode.ExtendedSelection if several else mode.SingleSelection)
    table.setTabKeyNavigation(False)  # Tab leaves the list, arrows go through it
    table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    table.setWordWrap(False)
    table.verticalHeader().hide()
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setHighlightSections(False)
    for column, width in enumerate(widths):
        table.setColumnWidth(column, width)
    return table


def selected_rows(table: QTableView) -> list[int]:
    """The numbers of the selected rows, from the top."""
    selection = table.selectionModel().selection()
    parts = [selection.at(number) for number in range(selection.count())]
    return sorted({row for part in parts for row in range(part.top(), part.bottom() + 1)})


def message_label() -> QLabel:
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    # Reachable with Tab, so that a screen reader can go back to it.
    label.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByKeyboard
        | Qt.TextInteractionFlag.TextSelectableByMouse
    )
    label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    # A long name in a message must not make the window wider than the screen.
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


def hint_label() -> QLabel:
    """What the buttons next to it would do, or why they are off."""
    hint = message_label()
    hint.setMinimumHeight(hint.fontMetrics().lineSpacing() * _HINT_LINES)
    return hint


def announce(shown_in: QWidget, message: str) -> None:
    """Have a screen reader say it."""
    QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(shown_in, message))


class TextBox(QPlainTextEdit):
    """For names and paths in full, however long they are.  `name` is for a screen reader."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.setTabChangesFocus(True)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setAccessibleName(name)


def details_box() -> TextBox:
    details = TextBox("Details of the selected file")
    details.setPlaceholderText("Select a file to see its names in full.")
    details.setFixedHeight(details.fontMetrics().lineSpacing() * _DETAIL_LINES)
    return details


def choose_folder(
    parent: QWidget,
    title: str,
    start: Path,
    chosen: Callable[[Path], None],
    *,
    may_create: bool = True,
) -> None:
    """Ask for a folder that exists, and hand it over if the person chooses one."""

    def picked(names: list[str]) -> None:
        # While a path is typed, the dialog selects the folders on the way to it, and
        # may not have dropped them yet.  The one that was meant is the one in the
        # field, or else the longest.
        paths = [os.path.realpath(name) for name in names]
        typed = _typed(dialog)
        if paths:
            chosen(Path(typed if typed in paths else max(paths, key=len)))

    dialog = QFileDialog(parent, title, str(start))
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setFileMode(QFileDialog.FileMode.Directory)
    dialog.setOption(QFileDialog.Option.ShowDirsOnly)
    dialog.setOption(QFileDialog.Option.ReadOnly, not may_create)
    dialog.filesSelected.connect(picked)
    dialog.open()


def _typed(dialog: QFileDialog) -> str:
    """The folder in the text field of the dialog, if it has one."""
    field = dialog.findChild(QLineEdit)
    text = field.text() if isinstance(field, QLineEdit) else ""
    folder = Path(dialog.directory().absolutePath())
    return os.path.realpath(folder / os.path.expanduser(text))  # noqa: PTH111
