"""The pieces that both views of the window are made of.  See `ordo.gui.window`."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, Generic, TypeVar

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QTextOption
from PySide6.QtWidgets import QLabel, QPlainTextEdit, QSizePolicy, QTableView, QWidget

__all__ = ["RowModel", "details_box", "hint_label", "list_of", "message_label"]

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


def list_of(model: QAbstractTableModel, name: str, widths: Sequence[int]) -> QTableView:
    """A table where one row at a time is selected.  `name` is for a screen reader."""
    table = QTableView()
    table.setModel(model)
    table.setAccessibleName(name)
    table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
    table.setTabKeyNavigation(False)  # Tab leaves the list, arrows go through it
    table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
    table.setWordWrap(False)
    table.verticalHeader().hide()
    table.horizontalHeader().setStretchLastSection(True)
    table.horizontalHeader().setHighlightSections(False)
    for column, width in enumerate(widths):
        table.setColumnWidth(column, width)
    return table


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


def details_box() -> QPlainTextEdit:
    """For the names of one file in full, however long they are."""
    details = QPlainTextEdit()
    details.setReadOnly(True)
    details.setTabChangesFocus(True)
    details.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
    details.setPlaceholderText("Select a file to see its names in full.")
    details.setAccessibleName("Details of the selected file")
    details.setFixedHeight(details.fontMetrics().lineSpacing() * _DETAIL_LINES)
    return details
