"""`ordo gui --add-to-menu` and `--remove-from-menu`, in a home of their own.

None of these needs Qt.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from ordo.cli.commands import gui
from ordo.cli.context import AppContext
from ordo.cli.main import app, main
from ordo.errors import FileSystemError, NoWindowError
from ordo.gui import menu
from ordo.gui.menu import APP_ID, add_to_menu

ENTRY = Path("applications") / f"{APP_ID}.desktop"
ICON = Path("icons/hicolor/scalable/apps") / f"{APP_ID}.svg"


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """`$XDG_DATA_HOME`, on a computer that has Qt and `ordo` in a folder of its own."""
    root = tmp_path / "home"
    root.mkdir()
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.delenv("ORDO_STATE_DIR", raising=False)
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr("sys.argv", [str(program(tmp_path / "bin"))])
    monkeypatch.setattr(gui, "_load_window", SimpleNamespace)
    return root / ".local" / "share"


def program(folder: Path, script: str = "") -> Path:
    """An `ordo` that can be started."""
    folder.mkdir(parents=True)
    path = folder / "ordo"
    path.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def said(*args: str, code: int = 0) -> str:
    result = CliRunner().invoke(app, list(args))
    if isinstance(result.exception, FileSystemError):
        assert code == 1, result.exception
        return result.output + str(result.exception)
    assert result.exit_code == code, result.output
    return result.output


def files(data: Path) -> set[Path]:
    return {path.relative_to(data) for path in data.rglob("*") if not path.is_dir()}


def identity(path: Path) -> tuple[int, ...]:
    """What changing or replacing a file changes, and only reading it does not."""
    found = path.lstat()
    return found.st_ino, found.st_mode, found.st_size, found.st_mtime_ns


def value(data: Path, key: str) -> str:
    lines = (data / ENTRY).read_text(encoding="utf-8").splitlines()
    (found,) = [line for line in lines if line.startswith(f"{key}=")]
    return found.partition("=")[2]


def test_it_is_added_without_a_configuration(data: Path, tmp_path: Path) -> None:
    output = said("gui", "--add-to-menu")

    assert files(data) == {ENTRY, ICON}
    assert f"~/.local/share/{ENTRY}" in output
    assert f"~/.local/share/{ICON}" in output
    assert "ordo gui --remove-from-menu" in output
    assert value(data, "Exec") == f'"{tmp_path}/bin/ordo" "gui" "--from-menu"'
    assert value(data, "TryExec") == f"{tmp_path}/bin/ordo"
    assert value(data, "Terminal") == "false"
    assert value(data, "Icon") == ICON.stem


def test_adding_it_again_updates_it(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said("gui", "--add-to-menu")
    (data / ICON).write_text("<!-- X-Ordo-Shortcut=true, of an older ordo -->", encoding="utf-8")
    monkeypatch.setattr("sys.argv", [str(program(tmp_path / "moved"))])

    said("gui", "--add-to-menu")

    assert files(data) == {ENTRY, ICON}
    assert value(data, "TryExec") == f"{tmp_path}/moved/ordo"
    assert "<svg" in (data / ICON).read_text(encoding="utf-8")


def test_it_opens_the_same_configuration_and_history(data: Path, tmp_path: Path) -> None:
    config, state = tmp_path / "other.toml", tmp_path / "state"

    said("--config", str(config), "--state-dir", str(state), "gui", "--add-to-menu")

    ending = f'"--config" "{config}" "--state-dir" "{state}" "gui" "--from-menu"'
    assert value(data, "Exec").endswith(ending)


def test_the_history_of_the_environment_is_kept(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ORDO_STATE_DIR", str(tmp_path / "state"))

    said("gui", "--add-to-menu")

    assert f'"--state-dir" "{tmp_path}/state"' in value(data, "Exec")


def test_a_relative_place_does_not_depend_on_the_folder_the_menu_starts_in(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    said("--config", "other.toml", "--state-dir", "state", "gui", "--add-to-menu")

    assert f'"--config" "{tmp_path}/other.toml" "--state-dir" "{tmp_path}/state"' in value(
        data, "Exec"
    )


@pytest.mark.parametrize(
    ("variable", "option"),
    [
        ("XDG_CONFIG_HOME", '"--config" "{}/ordo/config.toml"'),
        ("XDG_DATA_HOME", '"--state-dir" "{}/ordo"'),
    ],
)
def test_a_folder_that_only_the_terminal_knows_is_kept(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str, option: str
) -> None:
    other = tmp_path / "other"
    monkeypatch.setenv(variable, str(other))

    said("gui", "--add-to-menu")

    where = other if variable == "XDG_DATA_HOME" else data
    program = f'"{tmp_path}/bin/ordo"'
    assert value(where, "Exec") == f'{program} {option.format(other)} "gui" "--from-menu"'


@pytest.mark.parametrize("place", [ENTRY, ICON])
@pytest.mark.parametrize("kind", ["file", "link", "broken link", "folder"])
def test_what_ordo_did_not_create_is_left_alone(
    data: Path, tmp_path: Path, place: Path, kind: str
) -> None:
    path = data / place
    path.parent.mkdir(parents=True)
    # With the mark, so that only being a link can protect it.
    target = tmp_path / "theirs"
    if kind == "file":
        path.write_text("mine", encoding="utf-8")
    elif kind == "folder":
        path.mkdir()
    else:
        path.symlink_to(target)
        if kind == "link":
            target.write_text("X-Ordo-Shortcut=true", encoding="utf-8")
    before = identity(path)

    refused = said("gui", "--add-to-menu", code=1)

    assert "was not created by ordo" in refused
    assert files(data) == ({place} if kind != "folder" else set())

    left = said("gui", "--remove-from-menu")

    assert "was not created by ordo" in left
    assert "removed" not in left
    assert identity(path) == before
    if kind == "file":
        assert path.read_text(encoding="utf-8") == "mine"
    assert target.exists() == (kind == "link")


def test_without_qt_nothing_is_added(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_qt() -> None:
        raise NoWindowError("how to install it")

    monkeypatch.setattr(gui, "_load_window", no_qt)

    result = CliRunner().invoke(app, ["gui", "--add-to-menu"])

    assert isinstance(result.exception, NoWindowError)
    assert not files(data)


def test_removing_needs_neither_qt_nor_a_configuration(
    data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said("gui", "--add-to-menu")
    neighbour = data / "applications" / "other.desktop"
    neighbour.write_text("X-Ordo-Shortcut=true", encoding="utf-8")

    def no_qt() -> None:
        pytest.fail("Qt was asked for")

    monkeypatch.setattr(gui, "_load_window", no_qt)

    output = said("gui", "--remove-from-menu")

    assert output.count("removed ") == 2
    assert files(data) == {neighbour.relative_to(data)}
    assert "Nothing was removed" in said("gui", "--remove-from-menu")


def test_adding_and_removing_at_once_does_neither(data: Path) -> None:
    assert "one thing at a time" in said("gui", "--add-to-menu", "--remove-from-menu", code=1)
    assert not files(data)


def test_a_folder_that_cannot_be_written_to_is_said(data: Path) -> None:
    data.mkdir(parents=True)
    (data / "icons").write_text("not a folder", encoding="utf-8")

    assert "cannot write" in said("gui", "--add-to-menu", code=1)
    assert files(data) == {Path("icons")}


def test_a_write_that_fails_leaves_no_temporary_file(
    data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said("gui", "--add-to-menu")
    before = (data / ENTRY).read_bytes()

    def full(self: Path, target: Path) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "replace", full)

    assert "No space left on device" in said("gui", "--add-to-menu", code=1)
    assert files(data) == {ENTRY, ICON}
    assert (data / ENTRY).read_bytes() == before


def test_an_option_with_a_line_break_is_refused(data: Path, tmp_path: Path) -> None:
    """It would start another line of the entry, which could be another key."""
    with pytest.raises(FileSystemError, match="cannot start"):
        add_to_menu(tmp_path / "bin" / "ordo", ["--config", "/x/a\nExec=other"])

    assert not files(data)


@pytest.mark.parametrize("name", ["a=b", "a\nb", "a\udce9b"])
def test_a_path_the_menu_cannot_start_is_refused(data: Path, tmp_path: Path, name: str) -> None:
    with pytest.raises(FileSystemError, match="cannot start"):
        add_to_menu(tmp_path / name / "ordo", [])

    assert not files(data)


def test_another_program_is_never_added(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = program(tmp_path / "other").rename(tmp_path / "other" / "pytest")
    monkeypatch.setattr("sys.argv", [str(other)])
    monkeypatch.setattr("sys.executable", str(tmp_path / "python"))

    assert "cannot tell where ordo is installed" in said("gui", "--add-to-menu", code=1)
    assert not files(data)


def test_a_program_that_cannot_be_started_is_never_added(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "bin" / "ordo").chmod(0o644)
    monkeypatch.setattr("sys.executable", str(tmp_path / "python"))

    assert "cannot tell where ordo is installed" in said("gui", "--add-to-menu", code=1)
    assert not files(data)


def test_the_link_that_an_update_keeps_is_the_one_added(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`pipx` and `uv` make the link point somewhere else when they update ordo."""
    link = tmp_path / "home" / ".local" / "bin" / "ordo"
    link.parent.mkdir(parents=True)
    link.symlink_to(tmp_path / "bin" / "ordo")
    monkeypatch.setattr("sys.argv", [str(link)])

    said("gui", "--add-to-menu")

    assert value(data, "TryExec") == str(link)


#: Every character that means something to a menu, and some that do not.
ODD = "a b\"c'd`e$HOME\\f %u %% çã;~#&"


def started_as(line: str) -> list[str]:
    """The arguments of an `Exec`, as the specification says to read them."""
    unescaped = line.replace("\\\\", "\\")
    arguments: list[str] = []
    rest = unescaped
    while rest:
        if not rest.startswith('"'):
            word, _, rest = rest.partition(" ")
            arguments.append(word)
            continue
        argument, position = "", 1
        while rest[position] != '"':
            position += rest[position] == "\\"
            argument += rest[position]
            position += 1
        arguments.append(argument.replace("%%", "%"))
        rest = rest[position + 1 :].lstrip(" ")
    return arguments


def test_odd_characters_reach_the_program_as_they_are(data: Path, tmp_path: Path) -> None:
    path = program(tmp_path / ODD)

    add_to_menu(path, ["--config", f"/x/{ODD}"])

    assert started_as(value(data, "Exec")) == ["env", str(path), "--config", f"/x/{ODD}"]
    assert value(data, "TryExec") == str(path).replace("\\", "\\\\")


@pytest.mark.skipif(shutil.which("desktop-file-validate") is None, reason="needs the validator")
@pytest.mark.parametrize("folder", ["bin", ODD])
def test_the_validator_accepts_it(data: Path, tmp_path: Path, folder: str) -> None:
    add_to_menu(tmp_path / folder / "ordo", ["--config", f"/x/{ODD}"])

    result = subprocess.run(
        ["desktop-file-validate", str(data / ENTRY)], capture_output=True, text=True, check=False
    )

    assert (result.returncode, result.stdout + result.stderr) == (0, "")


def test_the_icon_of_the_package_has_the_mark() -> None:
    icon = Path(menu.__file__).with_name("ordo.svg").read_text(encoding="utf-8")

    assert "X-Ordo-Shortcut=true" in icon


class TestOpenedFromTheMenu:
    """Where there is no terminal to read an error in."""

    @pytest.fixture
    def shown(self, data: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
        messages: list[tuple[str, str]] = []

        def crash(context: AppContext, *, set_up: bool = False) -> int:
            raise RuntimeError("inside")

        window = SimpleNamespace(run_window=crash, show_problem=lambda *said: messages.append(said))
        monkeypatch.setattr(gui, "_load_window", lambda: window)
        return messages

    @staticmethod
    def terminal(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *args: str
    ) -> str:
        monkeypatch.setattr("sys.argv", ["ordo", "gui", *args])
        with pytest.raises(SystemExit) as exit_info:
            main()
        assert exit_info.value.code == 1
        captured = capsys.readouterr()
        return captured.out + captured.err

    def test_a_missing_configuration_is_asked_for(
        self, data: Path, shown: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        asked: list[bool] = []

        def run_window(context: AppContext, *, set_up: bool = False) -> int:
            asked.append(set_up)
            return 0

        monkeypatch.setattr(gui._load_window(), "run_window", run_window)

        assert CliRunner().invoke(app, ["gui", "--from-menu"]).exit_code == 0

        assert asked == [True]
        assert not shown

    def test_a_configuration_with_many_errors_fits_the_screen(
        self,
        data: Path,
        shown: list[tuple[str, str]],
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        config = data.parents[1] / ".config" / "ordo" / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text("".join(f"nope{n} = 1\n" for n in range(60)), encoding="utf-8")

        in_terminal = self.terminal(monkeypatch, capsys)
        assert not shown  # there is a terminal to read it in

        assert self.terminal(monkeypatch, capsys, "--from-menu") == in_terminal

        assert "nope59" in in_terminal
        ((what, advice),) = shown
        assert what == "ordo did not open, and no file was moved."
        assert "typed in a terminal" in advice
        assert "nope0" in advice
        assert "nope59" not in advice
        assert "ordo doctor" in advice

    def test_a_defect_of_ordo_does_not_say_what_it_cannot_know(
        self, data: Path, shown: list[tuple[str, str]]
    ) -> None:
        assert CliRunner().invoke(app, ["init", "--yes"]).exit_code == 0

        result = CliRunner().invoke(app, ["gui", "--from-menu"])

        assert isinstance(result.exception, RuntimeError)
        ((what, advice),) = shown
        assert "went wrong" in what
        assert "moved" not in what
        assert "Run `ordo gui` in a terminal" in advice


def test_the_menu_can_start_it(data: Path, tmp_path: Path) -> None:
    """GLib reads the entry and starts the program, as GNOME does."""
    if shutil.which("gio") is None:
        pytest.skip("needs gio")
    trace = tmp_path / "arguments"
    path = program(
        tmp_path / ODD, f'printf "%s\\n" "$@" > "{trace}.part"; mv "{trace}.part" "{trace}"'
    )
    add_to_menu(path, ["--config", f"/x/{ODD}"])

    subprocess.run(["gio", "launch", str(data / ENTRY)], check=True, timeout=30)

    for _ in range(300):
        if trace.exists():
            break
        time.sleep(0.05)
    assert trace.read_text(encoding="utf-8").splitlines() == ["--config", f"/x/{ODD}"]
