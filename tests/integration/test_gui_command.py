"""`ordo gui` before there is a window: without Qt, a library or a screen.

And every other command, which must not notice whether Qt is there.  None of
these tests needs Qt, except the ones that say so.
"""

from __future__ import annotations

import ctypes
import os
import socket
import subprocess
import sys
from collections.abc import Iterator, Sequence
from importlib.machinery import ModuleSpec
from pathlib import Path
from types import ModuleType

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app, main
from ordo.errors import NoWindowError
from ordo.gui.platform import choose_platform, missing_library


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    monkeypatch.setenv("COLUMNS", "10000")
    for name in ("WAYLAND_DISPLAY", "WAYLAND_SOCKET", "XDG_SESSION_TYPE", "DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    result = CliRunner().invoke(app, ["init", "--yes"])
    assert result.exit_code == 0, result.output
    return root


class _NoQt:
    """Fail every import of Qt with `error`."""

    def __init__(self, error: ImportError) -> None:
        self.error = error

    def find_spec(
        self, name: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        if name.partition(".")[0] in {"PySide6", "shiboken6"}:
            raise self.error
        return None


def without_qt(monkeypatch: pytest.MonkeyPatch, error: ImportError) -> None:
    for name in list(sys.modules):
        if name.partition(".")[0] in {"PySide6", "shiboken6"} or name == "ordo.gui.window":
            monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(sys, "meta_path", [_NoQt(error), *sys.meta_path])


def refused(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> str:
    """What `ordo gui` says when it cannot open a window."""
    monkeypatch.setattr("sys.argv", ["ordo", "gui"])
    capsys.readouterr()
    with pytest.raises(SystemExit) as exit_info:
        main()
    assert exit_info.value.code == 1
    captured = capsys.readouterr()
    return captured.out + captured.err


#: Runs every command, `gui` last, where Qt cannot be imported.  In a process of
#: its own, because the other tests import Qt.
EVERY_COMMAND = """
import sys
from pathlib import Path

asked_for = []

class NoQt:
    def find_spec(self, name, path, target=None):
        if name.partition(".")[0] in {"PySide6", "shiboken6"}:
            asked_for.append(name)
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)

sys.meta_path.insert(0, NoQt())

from typer.main import get_command
from typer.testing import CliRunner
from ordo.cli.main import app

downloads = Path.home() / "Downloads"
commands = {
    "init": ["--yes", "--force"],
    "doctor": [],
    "run": [str(downloads / "a.png"), "--dry-run"],
    "scan": [str(downloads)],
    "history": [],
    "explain": ["1"],
    "undo": ["--last"],
    "extract": [str(downloads / "a.png")],
    "review": ["--list"],
    "stats": [],
    "consent": ["--show"],
    "purge": [],
    "export": [],
    "version": [],
    "gui": [],
}
assert set(commands) == set(get_command(app).commands), "add the new command to this test"
for name, arguments in commands.items():
    result = CliRunner().invoke(app, [name, *arguments])
    # The window does ask for it, so this is able to fail.
    assert bool(asked_for) == (name == "gui"), (name, asked_for)
    if name in {"scan", "history", "explain", "stats", "version"}:
        assert result.exit_code == 0, result.output
"""


def test_no_other_command_imports_qt(home: Path) -> None:
    (home / "Downloads" / "a.png").write_text("x", encoding="utf-8")
    os.utime(home / "Downloads" / "a.png", (0, 0))

    result = subprocess.run(
        [sys.executable, "-c", EVERY_COMMAND],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert result.returncode == 0, result.stdout + result.stderr


class TestWithoutQt:
    def test_it_says_how_to_install_it(
        self, home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        without_qt(monkeypatch, ModuleNotFoundError("No module named 'PySide6'", name="PySide6"))

        output = refused(monkeypatch, capsys)

        requirement = '"ordo-files[gui] @ git+https://github.com/Gabrielbprado/ordo"'
        assert f"uv tool install {requirement}" in output
        assert f"pipx install --force {requirement}" in output

    def test_a_system_library_that_is_missing_is_named(
        self, home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        without_qt(
            monkeypatch,
            ImportError(
                "libEGL.so.1: cannot open shared object file: No such file or directory",
                name="PySide6.QtGui",
            ),
        )

        output = refused(monkeypatch, capsys)

        assert "libEGL.so.1 is not installed" in output
        assert "uv tool install" not in output

    def test_any_other_failure_to_load_it_is_quoted(
        self, home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        without_qt(monkeypatch, ImportError("version `GLIBC_9.9' not found\x1b[31m"))

        assert "version `GLIBC_9.9' not found\\x1b[31m" in refused(monkeypatch, capsys)

    @pytest.mark.parametrize("qt", [False, True])
    def test_a_missing_configuration_comes_first(
        self,
        home: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        qt: bool,
    ) -> None:
        """The window that would create one needs Qt and a screen, and here is no screen."""
        (home / ".config" / "ordo" / "config.toml").unlink()
        before = sorted(home.rglob("*"))
        if not qt:
            error = ModuleNotFoundError("No module named 'PySide6'", name="PySide6")
            without_qt(monkeypatch, error)

        output = refused(monkeypatch, capsys)

        assert f"no configuration at {home}/.config/ordo/config.toml" in output
        assert "Run `ordo init` to create one" in output
        assert "PySide6" not in output
        assert "screen" not in output
        assert sorted(home.rglob("*")) == before


@pytest.fixture
def plugins(tmp_path: Path) -> Path:
    """Qt's folder of platform plugins, with files that are not libraries."""
    folder = tmp_path / "platforms"
    folder.mkdir()
    for name in ("libqwayland.so", "libqxcb.so", "libqoffscreen.so"):
        (folder / name).touch()
    return folder


@pytest.fixture
def loaded(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The plugins that were loaded, all of them with success."""
    names: list[str] = []
    monkeypatch.setattr(ctypes, "CDLL", lambda path: names.append(Path(path).name))
    return names


@pytest.fixture
def compositor(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    """The variables of a Wayland session that accepts connections."""
    # Not under `tmp_path`: the address of a socket has at most 107 bytes.
    folder = tmp_path_factory.mktemp("run")
    here = Path.cwd()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        os.chdir(folder)
        try:
            server.bind("wayland-7")
        finally:
            os.chdir(here)
        server.listen()
        yield {"WAYLAND_DISPLAY": "wayland-7", "XDG_RUNTIME_DIR": str(folder)}


def fail_to_load(monkeypatch: pytest.MonkeyPatch, plugin: str, library: str) -> None:
    def load(path: str) -> None:
        if Path(path).name == plugin:
            msg = f"{library}: cannot open shared object file: No such file or directory"
            raise OSError(msg)

    monkeypatch.setattr(ctypes, "CDLL", load)


class TestTheScreen:
    def test_wayland_comes_before_x11(
        self, plugins: Path, loaded: list[str], compositor: dict[str, str]
    ) -> None:
        assert choose_platform(plugins, {**compositor, "DISPLAY": ":0"}) == "wayland"
        assert loaded == ["libqwayland.so"]

    def test_x11_without_the_cursor_library_names_the_packages(
        self, plugins: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fail_to_load(monkeypatch, "libqxcb.so", "libxcb-cursor.so.0")

        with pytest.raises(NoWindowError) as raised:
            choose_platform(plugins, {"DISPLAY": ":0"})

        message = str(raised.value)
        assert "sudo apt install libxcb-cursor0" in message
        assert "sudo dnf install xcb-util-cursor" in message
        assert "sudo pacman -S xcb-util-cursor" in message

    def test_wayland_does_not_need_the_cursor_library(
        self, plugins: Path, compositor: dict[str, str], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fail_to_load(monkeypatch, "libqxcb.so", "libxcb-cursor.so.0")

        assert choose_platform(plugins, {**compositor, "DISPLAY": ":0"}) == "wayland"

    def test_another_missing_library_is_named(
        self, plugins: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fail_to_load(monkeypatch, "libqxcb.so", "libxkbcommon-x11.so.0")

        with pytest.raises(NoWindowError, match=r"needs libxkbcommon-x11\.so\.0"):
            choose_platform(plugins, {"DISPLAY": ":0"})

    def test_a_plugin_that_is_broken_is_quoted(self, plugins: Path) -> None:
        with pytest.raises(NoWindowError, match=r"Qt cannot open a window here: .*libqxcb\.so"):
            choose_platform(plugins, {"DISPLAY": ":0"})

    def test_no_screen_at_all(self, plugins: Path) -> None:
        with pytest.raises(NoWindowError, match="no screen to open a window on"):
            choose_platform(plugins, {})

    def test_a_wayland_session_that_is_gone(
        self, plugins: Path, loaded: list[str], tmp_path: Path
    ) -> None:
        environ = {"WAYLAND_DISPLAY": "wayland-7", "XDG_RUNTIME_DIR": str(tmp_path)}

        with pytest.raises(NoWindowError, match="Wayland session does not answer"):
            choose_platform(plugins, environ)
        with pytest.raises(NoWindowError, match="Wayland session does not answer"):
            choose_platform(plugins, {"WAYLAND_DISPLAY": "wayland-7"})

    def test_a_connection_that_is_already_open_is_not_used_up(
        self, plugins: Path, loaded: list[str]
    ) -> None:
        environ = {"XDG_SESSION_TYPE": "wayland", "WAYLAND_SOCKET": "9"}

        assert choose_platform(plugins, environ) == "wayland"

    def test_the_platform_somebody_asked_for_is_the_one_used(
        self, plugins: Path, loaded: list[str], compositor: dict[str, str]
    ) -> None:
        environ = {**compositor, "QT_QPA_PLATFORM": "offscreen:size=800x600;wayland"}

        assert choose_platform(plugins, environ) == "offscreen:size=800x600"

    def test_a_platform_that_does_not_exist(self, plugins: Path) -> None:
        with pytest.raises(NoWindowError, match="no support for the platform 'nope'"):
            choose_platform(plugins, {"QT_QPA_PLATFORM": "nope"})

    def test_only_a_missing_file_is_a_missing_library(self) -> None:
        said = "/usr/lib/libz.so.1: cannot open shared object file: No such file or directory"
        assert missing_library(said) == "libz.so.1"
        assert missing_library("/opt/libqxcb.so: file too short") is None
        assert missing_library("something else") is None


class TestTheRealQt:
    """Where Qt itself would end the process with an abort."""

    @pytest.fixture(autouse=True)
    def _qt(self) -> None:
        pytest.importorskip("PySide6.QtWidgets", exc_type=ModuleNotFoundError)

    @pytest.mark.parametrize(
        ("environ", "said"),
        [
            ({}, "neither WAYLAND_DISPLAY nor DISPLAY is set"),
            # The plugin may be missing a library first, on a computer without X11.
            ({"DISPLAY": ":9871"}, "open a window"),
            ({"WAYLAND_DISPLAY": "gone"}, "Wayland session does not answer"),
            ({"QT_QPA_PLATFORM": "nope"}, "no support for the platform 'nope'"),
            ({"QT_QPA_PLATFORM": "xcb"}, "open a window"),
        ],
    )
    def test_there_is_a_message_and_no_abort(
        self, home: Path, environ: dict[str, str], said: str
    ) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "ordo.cli.main", "gui"],
            env={**os.environ, "XDG_RUNTIME_DIR": str(home), **environ},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

        output = result.stdout + result.stderr
        assert result.returncode == 1, output
        assert said in output
        assert "Traceback" not in output
