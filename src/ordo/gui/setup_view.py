"""The window that comes first when there is no configuration.  See `ordo.gui.setup`.

It asks for the two folders `ordo init` asks for, and creates nothing before Create.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import replace
from math import ceil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QResizeEvent, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ordo.errors import OrdoError
from ordo.gui.plan import plain
from ordo.gui.setup import Folders, Made, create, first_folders, problem_with, what_it_creates
from ordo.gui.widgets import TextBox, announce, choose_folder, message_label
from ordo.visible import printable

__all__ = ["SetupWindow"]

_INTRODUCTION = (
    "ordo is not set up yet. Check these two folders, and press Create.\n\n"
    "ordo starts in shadow mode: by itself it only shows what it would do, and moves nothing. "
    "In the window, a file moves only when you approve its move, whatever the mode is.\n\n"
    "Nothing is created until you press Create, and creating moves no file."
)

#: The window may be small, and the message is always in it.
_MESSAGE_LINES = 4


class _WholeText(TextBox):
    """As high as its text, however long a path in it is, or as `most_lines` of it."""

    def __init__(self, name: str, *, most_lines: int | None = None) -> None:
        super().__init__(name)
        self._most_lines = most_lines
        if most_lines is None:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.textChanged.connect(self._fit)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        layout = self.document().documentLayout()
        height = 0.0
        block = self.document().begin()
        while block.isValid():
            height += layout.blockBoundingRect(block).height()
            block = block.next()
        if self._most_lines is not None:
            height = min(height, self._most_lines * self.fontMetrics().lineSpacing())
        self.setFixedHeight(
            ceil(height + 2 * (self.document().documentMargin() + self.frameWidth()))
        )


class SetupWindow(QWidget):
    """Closes with `made` set, or without it if the person left."""

    def __init__(self, config_path: Path) -> None:
        super().__init__()
        self._config_path = config_path
        self.folders: Folders = first_folders()
        self.made: Made | None = None
        self.setWindowTitle("ordo")
        self.resize(640, 500)

        self.introduction = message_label()
        self.introduction.setText(_INTRODUCTION)
        self.look_at = _WholeText("Folder to look at")
        self.look_at.setPlaceholderText("No folder chosen")
        self.change_look_at = _button("Choose &folder…", "Choose folder to look at")
        self.change_look_at.clicked.connect(self._choose_look_at)
        self.organized = _WholeText("Where organized files go")
        self.change_organized = _button("Choose f&older…", "Choose folder for organized files")
        self.change_organized.clicked.connect(self._choose_organized)
        self.creates = _WholeText("What Create makes")
        #: What is wrong with the folders, or went wrong with Create.
        self.status = _WholeText("Message", most_lines=_MESSAGE_LINES)
        self.confirm = _button("Cr&eate")
        self.confirm.clicked.connect(self._create)
        self.cancel = _button("&Cancel")
        self.cancel.clicked.connect(self.close)
        QShortcut(QKeySequence(QKeySequence.StandardKey.Cancel), self, self.close)

        self._lay_out()
        self._show_folders()
        # Not Create, or the key that opened ordo from the menu could press it.
        missing = self.folders.look_at is None or self.status.toPlainText()
        (self.change_look_at if missing else self.introduction).setFocus()

    def _lay_out(self) -> None:
        questions = QWidget()
        inside = QVBoxLayout(questions)
        inside.addWidget(self.introduction)
        for box, button in (
            (self.look_at, self.change_look_at),
            (self.organized, self.change_organized),
            (self.creates, None),
        ):
            inside.addSpacing(inside.spacing())
            inside.addWidget(QLabel(box.accessibleName()))
            line = QHBoxLayout()
            line.addWidget(box, stretch=1)
            if button is not None:
                line.addWidget(button, alignment=Qt.AlignmentFlag.AlignTop)
            inside.addLayout(line)
        inside.addStretch(1)

        # Nothing is cut off in a small window, or with large letters.
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidgetResizable(True)
        scroll.setWidget(questions)

        layout = QVBoxLayout(self)
        layout.addWidget(scroll, stretch=1)
        layout.addWidget(self.status)
        answers = QHBoxLayout()
        answers.addStretch(1)
        answers.addWidget(self.confirm)
        answers.addWidget(self.cancel)
        layout.addLayout(answers)

    def _show_folders(self) -> None:
        look_at = self.folders.look_at
        self.look_at.setPlainText("" if look_at is None else plain(str(look_at)))
        self.organized.setPlainText(plain(str(self.folders.organized)))
        self.creates.setPlainText(what_it_creates(self.folders, self._config_path))
        self._say("\n".join(filter(None, problem_with(self.folders))))

    def _say(self, message: str) -> None:
        self.status.setPlainText(message)
        self.status.setHidden(not message)
        if message:
            announce(self.status, message)

    # The answers -------------------------------------------------------------

    def _choose_look_at(self) -> None:
        self._choose(
            "Choose the folder to look at",
            self.folders.look_at,
            lambda folder: replace(self.folders, look_at=folder),
        )

    def _choose_organized(self) -> None:
        self._choose(
            "Choose where organized files go",
            self.folders.organized,
            lambda folder: replace(self.folders, organized=folder),
        )

    def _choose(self, title: str, now: Path | None, answered: Callable[[Path], Folders]) -> None:
        def chosen(folder: Path) -> None:
            self.folders = answered(folder)
            self._show_folders()

        # Only where the dialog starts, which is not an answer yet.
        near = () if now is None else (now, *now.parents)
        start = next((path for path in near if os.path.isdir(path)), Path.home())  # noqa: PTH112
        # Without its button for a new folder: nothing is created before Create.
        choose_folder(self, title, start, chosen, may_create=False)

    def _create(self) -> None:
        look_at, organized = problem_with(self.folders)
        if look_at or organized:
            self._show_folders()
            (self.change_look_at if look_at else self.change_organized).setFocus()
            return
        try:
            self.made = create(self.folders, self._config_path)
        except (OrdoError, OSError) as exc:
            self._say(f"No configuration was created, and no file was moved. {printable(str(exc))}")
            return
        self.close()


def _button(text: str, name: str = "") -> QPushButton:
    """`name` is for a screen reader, if `text` alone does not say enough."""
    button = QPushButton(text)
    button.setAccessibleName(name)
    button.setAutoDefault(True)  # Enter presses it too, when it has the focus
    return button
