"""The part of the window that shows the history, and offers to undo moves.

It reads nothing and undoes nothing by itself.  `ordo.gui.window` does, in the
one thread there is, so that an undo and an approval never run at once.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from ordo.gui.group import about_undo
from ordo.gui.history import HistoryRow
from ordo.gui.widgets import RowModel, details_box, hint_label, list_of, selected_rows

__all__ = ["HistoryView"]

_COLUMNS = ("Number", "File", "From", "To", "When", "State")
_WIDTHS = (70, 220, 180, 300, 130)


def _cells(row: HistoryRow) -> tuple[str, ...]:
    return (str(row.number), row.name, row.source, row.destination, row.when, row.state)


class HistoryView(QWidget):
    #: The numbers of the rows Undo was pressed on.
    undo_asked = Signal(list)

    def __init__(self) -> None:
        super().__init__()
        #: Why Undo is off for every row, if it is.
        self._off = ""
        #: The rows that were selected when Undo was *pressed*, as in the plan.
        self._aimed: list[int] = []
        self.model = RowModel(_COLUMNS, _cells, self)
        self.table = list_of(self.model, "History", _WIDTHS, several=True)
        self.table.selectionModel().selectionChanged.connect(self.show_selected)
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
        self.show_selected()

    def show_selected(self) -> None:
        """Show the details of what is selected, and what Undo would do with it."""
        selected = {number: self.model.rows[number] for number in selected_rows(self.table)}
        label = "&Undo"
        if not selected:
            hint, ready = "Undo is off because no move is selected.", False
            self.details.clear()
        elif len(selected) > 1:
            group, hint, text = about_undo(selected)
            label, ready = f"&Undo {len(group.rows)}", bool(group.rows)
            self.details.setPlainText(text)
        else:
            (row,) = selected.values()
            hint, ready = row.hint, row.undoable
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
        self.undo.setText(label)
        self.undo.setEnabled(ready and not self._off)
        self.hint.setText(self._off or hint)
        self.undo.setAccessibleDescription(self.hint.text())

    def _aim(self) -> None:
        self._aimed = selected_rows(self.table)

    def _ask(self) -> None:
        numbers, self._aimed = self._aimed, []
        if numbers:
            self.undo_asked.emit(numbers)
