"""The window that `ordo gui` opens when there is no configuration, with a real Qt.

What it refuses, and the file it writes, are in `test_gui_setup.py`, which needs no Qt.
"""

from __future__ import annotations

import os
import signal
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

pytest.importorskip("PySide6.QtWidgets", exc_type=ModuleNotFoundError)

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QToolButton,
    QWidget,
)

from ordo.cli.context import AppContext
from ordo.cli.main import app
from ordo.errors import ConfigError
from ordo.gui import window as window_module
from ordo.gui.setup_view import SetupWindow
from ordo.gui.window import PlanWindow
from tests.integration.test_gui_window import (
    history,
    invented,
    invoke,
    new_home,
    opened,
    qt,
    reading_messages,
    table,
    tree,
    until,
)

__all__ = ["new_home", "qt"]  # fixtures

Opened = Callable[..., Result]


@pytest.fixture
def gui(qt: QApplication, new_home: Path, monkeypatch: pytest.MonkeyPatch) -> Opened:
    """Run `ordo gui`, and do something in each of its windows.  All of them are closed after."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    # There can be one in a process, and it is the one of these tests.
    monkeypatch.setattr(window_module, "create_application", lambda _platform: qt)

    def run(
        setting_up: Callable[[SetupWindow], None],
        planning: Callable[[PlanWindow], None] = lambda _window: None,
        *args: str,
    ) -> Result:
        failed: list[BaseException] = []
        seen: list[QWidget] = []

        def look() -> None:
            for window in qt.topLevelWidgets():
                if not isinstance(window, SetupWindow | PlanWindow):
                    continue
                if window in seen or not window.isVisible():
                    continue
                seen.append(window)
                try:
                    window.activateWindow()
                    until(window.isActiveWindow)  # or it has no shortcuts yet
                    if isinstance(window, SetupWindow):
                        setting_up(window)
                    else:
                        planning(window)
                except BaseException as exc:  # inside Qt, it would only be printed
                    failed.append(exc)
                finally:
                    window.close()

        timer = QTimer()
        timer.timeout.connect(look)
        timer.start(5)
        try:
            result = CliRunner().invoke(app, ["gui", *args])
        finally:
            timer.stop()
        if failed:
            raise failed[0]
        assert seen, result.output
        return result

    return run


def config_file(home: Path) -> Path:
    return home / ".config" / "ordo" / "config.toml"


def press(window: QWidget, key: Qt.Key) -> None:
    """A key, where the keyboard is."""
    focused = window.focusWidget()
    assert focused is not None
    QTest.keyClick(focused, key)


def contents(home: Path) -> dict[str, bytes]:
    return {name: content for name, (_, _, content) in tree(home).items()}


def alt(window: SetupWindow, key: Qt.Key) -> None:
    window.activateWindow()  # nothing else does, on this platform, after a dialog
    until(window.isActiveWindow)
    QTest.keyClick(window, key, Qt.KeyboardModifier.AltModifier)
    # Qt shows the button pressed for a moment, and only then is it.
    until(lambda: not any(button.isDown() for button in window.findChildren(QPushButton)))


def type_folder(window: SetupWindow, key: Qt.Key, folder: str) -> None:
    """Open the dialog with Alt and `key`, and type the folder in it."""
    alt(window, key)
    until(lambda: bool(window.findChildren(QFileDialog)))
    dialog = window.findChildren(QFileDialog)[0]
    until(dialog.isVisible)
    field = dialog.focusWidget()
    assert isinstance(field, QLineEdit)
    new_folder = dialog.findChild(QToolButton, "newFolderButton")
    assert new_folder is not None
    assert not new_folder.isEnabled()
    QTest.keyClick(field, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(field, folder)
    QTest.keyClick(field, Qt.Key.Key_Return)
    until(lambda: not window.findChildren(QFileDialog))
    window.activateWindow()
    until(window.isActiveWindow)


class TestFromNothingToThePlan:
    @pytest.mark.parametrize("args", [(), ("--from-menu",)])
    def test_the_suggestion_is_accepted_with_the_keyboard(
        self, gui: Opened, new_home: Path, args: tuple[str, ...]
    ) -> None:
        downloads = invented(new_home)
        before = tree(downloads)
        rows = []

        def setting_up(window: SetupWindow) -> None:
            assert window.look_at.toPlainText() == str(downloads)
            assert window.organized.toPlainText() == str(new_home / "Documents")
            assert not window.status.isVisible()
            assert not config_file(new_home).exists()
            for _ in range(20):
                if window.focusWidget() is window.confirm:
                    break
                press(window, Qt.Key.Key_Tab)
            press(window, Qt.Key.Key_Return)
            assert not window.isVisible()

        def planning(window: PlanWindow) -> None:
            until(lambda: window.model.rowCount() > 0 and not window.busy)
            rows.extend(table(window))
            assert window.folder.text() == "~/Downloads"

        result = gui(setting_up, planning, *args)

        assert result.exit_code == 0, result.output
        assert len(rows) == 6
        assert tree(downloads) == before
        assert history() == {}
        ours = config_file(new_home).read_bytes()
        invoke("init", "--yes", "--force")
        assert config_file(new_home).read_bytes() == ours
        invoke("doctor")

    def test_both_folders_are_changed_with_the_keyboard(self, gui: Opened, new_home: Path) -> None:
        for name in ("Inbox", "Papers"):
            (new_home / name).mkdir()

        def setting_up(window: SetupWindow) -> None:
            before = tree(new_home)
            type_folder(window, Qt.Key.Key_F, "~/Inbox")
            assert window.look_at.toPlainText() == str(new_home / "Inbox")
            type_folder(window, Qt.Key.Key_O, str(new_home / "Papers"))
            assert window.organized.toPlainText() == str(new_home / "Papers")
            assert f"folders in {new_home}/Papers: " in window.creates.toPlainText()
            assert tree(new_home) == before
            alt(window, Qt.Key.Key_E)

        result = gui(setting_up)

        assert result.exit_code == 0, result.output
        config = AppContext().config
        assert [folder.path for folder in config.watch] == [new_home / "Inbox"]
        assert {root.is_relative_to(new_home / "Papers") for root in config.allowed_roots} == {True}
        assert all(root.is_dir() for root in config.allowed_roots)
        assert not (new_home / "Documents").exists()

    def test_the_names_of_the_desktop(self, gui: Opened, new_home: Path) -> None:
        (new_home / "Transferências").mkdir()
        (new_home / ".config").mkdir()
        (new_home / ".config" / "user-dirs.dirs").write_text(
            'XDG_DOWNLOAD_DIR="$HOME/Transferências"\nXDG_DOCUMENTS_DIR="$HOME/Documentos"\n',
            encoding="utf-8",
        )

        def setting_up(window: SetupWindow) -> None:
            assert window.look_at.toPlainText() == str(new_home / "Transferências")
            assert window.organized.toPlainText() == str(new_home / "Documentos")

        gui(setting_up)


class TestLeaving:
    @pytest.mark.parametrize("how", ["escape", "alt+c", "enter on cancel", "close"])
    @pytest.mark.parametrize("after", ["nothing", "a choice", "a problem"])
    def test_nothing_is_created(self, gui: Opened, new_home: Path, how: str, after: str) -> None:
        invented(new_home)
        (new_home / "Papers").mkdir()
        before = tree(new_home)

        def setting_up(window: SetupWindow) -> None:
            if after == "a choice":
                type_folder(window, Qt.Key.Key_O, str(new_home / "Papers"))
            elif after == "a problem":
                type_folder(window, Qt.Key.Key_O, str(new_home / "Downloads"))
                alt(window, Qt.Key.Key_E)
                assert window.status.isVisible()
            if how == "escape":
                press(window, Qt.Key.Key_Escape)
            elif how == "alt+c":
                alt(window, Qt.Key.Key_C)
            elif how == "enter on cancel":
                window.cancel.setFocus()
                press(window, Qt.Key.Key_Return)
            else:
                window.close()
            assert not window.isVisible()

        def planning(_window: PlanWindow) -> None:
            pytest.fail("there is no configuration to plan with")

        result = gui(setting_up, planning)

        assert result.exit_code == 0, result.output
        assert tree(new_home) == before

    @pytest.mark.parametrize("how", ["shown.close()", "interrupted"])
    @pytest.mark.parametrize("dialog", ["left", "answered", "open", "never opened"])
    def test_the_whole_program_leaves_nothing_either(
        self, new_home: Path, how: str, dialog: str
    ) -> None:
        """In a process of its own, for what Qt writes when its folder dialog is gone."""
        before = tree(new_home)
        first = [
            "from PySide6.QtWidgets import QFileDialog",
            "from ordo.gui.setup_view import SetupWindow",
            "assert isinstance(shown, SetupWindow)",
        ]
        if dialog != "never opened":
            first += [
                "shown.change_look_at.click()",
                "dialog = shown.findChild(QFileDialog)",
                "assert dialog.isVisible()",
            ]
            first += {"left": ["dialog.reject()"], "answered": ["dialog.accept()"]}.get(dialog, [])
        leave = 'print("ready", flush=True)' if how == "interrupted" else how
        first.append(f"QTimer.singleShot(300, lambda: {leave})")

        with opened("; ".join(first), "SetupWindow") as program:
            assert program.stdout is not None
            if how == "interrupted":
                assert program.stdout.readline() == "ready\n"
                program.send_signal(signal.SIGINT)
            out, err = program.communicate(timeout=60)

        assert program.returncode == 0, out + err
        assert "Traceback" not in err
        assert "QSettings" not in err
        assert tree(new_home) == before


class TestTheProgram:
    def test_from_nothing_to_the_plan(self, new_home: Path) -> None:
        """One window after the other, and a Ctrl+C at the end that still arrives."""
        invented(new_home)
        first = (
            "wait = QTimer(shown); "
            'wait.timeout.connect(lambda: [print("ready", flush=True), wait.stop()] '
            "if shown.model.rowCount() == 6 and not shown.busy else None); wait.start(20)"
        )
        first += "\nset_up = window.SetupWindow.show"
        first += (
            "\ndef create(self):\n    set_up(self)\n    QTimer.singleShot(0, self.confirm.click)"
        )
        first += "\nwindow.SetupWindow.show = create"

        with opened(first) as program:
            assert program.stdout is not None
            assert program.stdout.readline() == "ready\n"
            program.send_signal(signal.SIGINT)
            out, err = program.communicate(timeout=60)

        assert program.returncode == 0, out + err
        assert "Traceback" not in err
        assert config_file(new_home).is_file()


class TestAFolderThatCannotBe:
    @pytest.mark.parametrize("says", ["$HOME/gone", "$HOME/"])
    def test_a_downloads_folder_that_is_not_there(
        self, gui: Opened, new_home: Path, says: str
    ) -> None:
        """`$HOME/` is what the desktop says once its folder was deleted."""
        (new_home / ".config").mkdir()
        (new_home / ".config" / "user-dirs.dirs").write_text(
            f'XDG_DOWNLOAD_DIR="{says}"\n', encoding="utf-8"
        )
        before = tree(new_home)

        def setting_up(window: SetupWindow) -> None:
            expected = str(new_home / "gone") if says == "$HOME/gone" else ""
            assert window.look_at.toPlainText() == expected
            assert "Choose" in window.status.toPlainText()
            assert window.status.isVisible()
            assert window.focusWidget() is window.change_look_at

            alt(window, Qt.Key.Key_E)
            assert window.isVisible()
            assert window.focusWidget() is window.change_look_at
            assert tree(new_home) == before

            type_folder(window, Qt.Key.Key_F, "~/Downloads")
            assert not window.status.isVisible()
            alt(window, Qt.Key.Key_E)

        result = gui(setting_up)

        assert result.exit_code == 0, result.output
        assert AppContext().config.watch[0].path == new_home / "Downloads"

    def test_it_disappears_while_the_window_is_open(self, gui: Opened, new_home: Path) -> None:
        def setting_up(window: SetupWindow) -> None:
            assert not window.status.isVisible()
            (new_home / "Downloads").rmdir()
            alt(window, Qt.Key.Key_E)
            assert window.isVisible()
            assert "Downloads does not exist." in window.status.toPlainText()

        gui(setting_up)

        assert list(new_home.iterdir()) == []

    @pytest.mark.skipif(os.getuid() == 0, reason="root may do everything")
    def test_no_permission_to_create(self, gui: Opened, new_home: Path) -> None:
        (new_home / "Documents").mkdir()
        (new_home / "Documents").chmod(0o500)
        before = tree(new_home)

        def setting_up(window: SetupWindow) -> None:
            assert "may not create anything in" in window.status.toPlainText()
            alt(window, Qt.Key.Key_E)
            assert window.isVisible()
            assert window.focusWidget() is window.change_organized

        try:
            gui(setting_up)
        finally:
            (new_home / "Documents").chmod(0o700)

        assert tree(new_home) == before

    @pytest.mark.skipif(os.getuid() == 0, reason="root may do everything")
    def test_no_permission_to_write_the_configuration(self, gui: Opened, new_home: Path) -> None:
        (new_home / ".config").mkdir()
        (new_home / ".config").chmod(0o500)
        before = tree(new_home)

        def setting_up(window: SetupWindow) -> None:
            alt(window, Qt.Key.Key_E)
            assert window.isVisible()
            said = window.status.toPlainText()
            assert said.startswith("No configuration was created, and no file was moved.")
            assert "Permission denied" in said

        try:
            gui(setting_up)
        finally:
            (new_home / ".config").chmod(0o700)

        assert tree(new_home) == before


class TestSomethingHappensMeanwhile:
    def test_another_program_creates_a_configuration(
        self, qt: QApplication, gui: Opened, new_home: Path
    ) -> None:
        there: list[object] = []

        def setting_up(window: SetupWindow) -> None:
            invoke("init", "--yes")
            config_file(new_home).write_text(
                config_file(new_home).read_text(encoding="utf-8") + "# theirs\n", encoding="utf-8"
            )
            there.append(contents(new_home))
            alt(window, Qt.Key.Key_E)

        def planning(window: PlanWindow) -> None:
            assert window.folder.text() == ""  # it was not asked for here

        with reading_messages(qt) as texts:
            result = gui(setting_up, planning)

        assert result.exit_code == 0, result.output
        ((what, advice),) = texts
        assert what == "ordo has a configuration already, and it was left as it is."
        assert str(config_file(new_home)) in advice
        assert there == [contents(new_home)]

    def test_and_it_is_not_valid(self, qt: QApplication, gui: Opened, new_home: Path) -> None:
        def setting_up(window: SetupWindow) -> None:
            config_file(new_home).parent.mkdir(parents=True)
            config_file(new_home).write_text("mode = [", encoding="utf-8")
            alt(window, Qt.Key.Key_E)

        with reading_messages(qt) as texts:
            result = gui(setting_up, lambda _window: None, "--from-menu")

        assert result.exit_code == 1
        assert isinstance(result.exception, ConfigError)
        ((what, advice),) = texts
        assert what == "ordo did not open, and no file was moved."
        assert "is not valid TOML" in advice
        assert config_file(new_home).read_text(encoding="utf-8") == "mode = ["
        assert not (new_home / "Documents").exists()

    def test_not_every_folder_could_be_created(
        self,
        qt: QApplication,
        gui: Opened,
        new_home: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        def fsync(_fd: int) -> None:
            (new_home / "Documents").touch()

        monkeypatch.setattr("ordo.cli.commands.setup.os.fsync", fsync)
        with reading_messages(qt) as texts:
            result = gui(lambda window: alt(window, Qt.Key.Key_E))

        assert result.exit_code == 0, result.output
        ((what, advice),) = texts
        assert what == "The configuration was created, but not every folder was."
        assert str(config_file(new_home)) in advice
        assert "Documents" in advice
        assert config_file(new_home).is_file()


class TestWhatItSays:
    def test_shadow_mode_and_approval_come_before_anything_is_created(
        self, gui: Opened, new_home: Path
    ) -> None:
        def setting_up(window: SetupWindow) -> None:
            said = window.introduction.text()
            assert "ordo starts in shadow mode" in said
            assert "a file moves only when you approve its move, whatever the mode is" in said
            assert window.introduction.isVisible()
            assert str(config_file(new_home)) in window.creates.toPlainText()

        gui(setting_up)

        assert not config_file(new_home).exists()

    def test_every_field_has_a_name_and_the_keyboard_gets_to_all_of_them(
        self, gui: Opened, new_home: Path
    ) -> None:
        def setting_up(window: SetupWindow) -> None:
            window.status.setHidden(False)
            assert window.focusWidget() is window.introduction
            visited = []
            for _ in range(9):
                current = window.focusWidget()
                assert current is not None
                visited.append(current)
                press(window, Qt.Key.Key_Tab)
            assert visited == [
                window.introduction,
                window.look_at,
                window.change_look_at,
                window.organized,
                window.change_organized,
                window.creates,
                window.status,
                window.confirm,
                window.cancel,
            ]
            assert [box.accessibleName() for box in window.findChildren(QPlainTextEdit)] == [
                "Folder to look at",
                "Where organized files go",
                "What Create makes",
                "Message",
            ]
            names = [
                button.accessibleName() or button.text()
                for button in window.findChildren(QPushButton)
            ]
            assert names == [
                "Choose folder to look at",
                "Choose folder for organized files",
                "Cr&eate",
                "&Cancel",
            ]

        gui(setting_up)

    def test_names_are_plain_text_and_whole(self, gui: Opened, new_home: Path) -> None:
        folder = new_home / ("<b>long</b> " * 15) / ("\x1b[31m\u202ered\n" * 15)
        folder.mkdir(parents=True)

        def setting_up(window: SetupWindow) -> None:
            window.resize(400, 560)
            type_folder(window, Qt.Key.Key_F, str(new_home / "Downloads"))
            dialog_answer(window, folder)
            shown = window.look_at.toPlainText()
            assert shown.startswith(f"{new_home}/<b>long</b> <b>long</b>")
            assert shown.count("\\x1b[31m\\u202ered\\n") == 15
            # All of it has a place: there is nothing to scroll to in the box.
            QApplication.processEvents()
            for box in (window.look_at, window.organized, window.creates):
                assert box.verticalScrollBar().maximum() == 0

        gui(setting_up)


def dialog_answer(window: SetupWindow, folder: Path) -> None:
    """A folder with a name that cannot be typed, picked in the dialog."""
    window.change_look_at.click()
    dialog = window.findChildren(QFileDialog)[0]
    dialog.filesSelected.emit([str(folder)])
    dialog.reject()
    until(lambda: not window.findChildren(QFileDialog))
