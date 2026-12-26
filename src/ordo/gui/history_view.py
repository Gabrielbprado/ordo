"""The part of the window that shows the history, and offers to undo one move.

It reads nothing and undoes nothing by itself.  `ordo.gui.window` does, in the
one thread there is, so that an undo and an approval never run at once.
"""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from ordo.gui.history import HistoryRow
from ordo.gui.widgets import RowModel, details_box, hint_label, list_of

__all__ = ["HistoryView"]

_COLUMNS = ("Number", "File", "From", "To", "When", "State")
_WIDTHS = (70, 220, 180, 300, 130)


def _cells(row: HistoryRow) -> tuple[str, ...]:
    return (str(row.number), row.name, row.source, row.destination, row.when, row.state)


class HistoryView(QWidget):
    #: Which row Undo was pressed on.
    undo_asked = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        #: Why Undo is off for every row, if it is.
        self._off = ""
        #: The row that was selected when Undo was *pressed*, as in the plan.
        self._aimed = -1
        self.model = RowModel(_COLUMNS, _cells, self)
        self.table = list_of(self.model, "History", _WIDTHS)
        self.table.selectionModel().currentRowChanged.connect(self.show_row)
        self.undo = QPushButton("&Undo")
        self.undo.pressed.connect(self._aim)
        self.undo.clicked.connect(self._ask)
        self.hint = hint_label()
        self.details = details_box()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table, stretch=1)
        answer = QHBoxLayout()
        answer.addWidget(self.undo)
        answer.addWidget(self.hint, stretch=1)
        layout.addLayout(answer)
        layout.addWidget(self.details)

    def switch_off(self, why: str) -> None:
        """Turn Undo off for every row, or on again if `why` is empty."""
        self._off = why
        self.show_row(self.table.currentIndex())

    def show_row(self, current: QModelIndex) -> None:
        """Show the details of this row, and what Undo would do with it."""
        row = self.model.rows[current.row()] if current.isValid() else None
        if row is None:
            hint = "Undo is off because no move is selected."
            self.details.clear()
        else:
            hint = row.hint
            details = (
                ("Number", str(row.number)),
                ("File", row.name),
                ("From", row.source),
                ("To", row.destination),
                ("State", row.state),
                ("Recorded", row.when),
                *row.more,
            )
            self.details.setPlainText("\n".join(f"{name}: {value}" for name, value in details))
        self.undo.setEnabled(not self._off and row is not None and row.undoable)
        self.hint.setText(self._off or hint)
        self.undo.setAccessibleDescription(self.hint.text())

    def _aim(self) -> None:
        self._aimed = self.table.currentIndex().row()

    def _ask(self) -> None:
        number, self._aimed = self._aimed, -1
        if number >= 0:
            self.undo_asked.emit(number)
