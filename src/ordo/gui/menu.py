"""The shortcut to the window in the applications menu, made only when asked for.

Two files in the folder of the person: the entry of the menu and its icon.  Both
carry a mark, and a file without it is never replaced or removed.

This module does not import Qt, so that the shortcut can be removed without it.
"""

from __future__ import annotations

import os
import sys
import tempfile
from contextlib import suppress
from importlib.resources import files
from pathlib import Path

from ordo.config.defaults import xdg_data_home
from ordo.errors import FileSystemError, OrdoError
from ordo.safety.fsops import open_regular_file
from ordo.visible import one_line

__all__ = ["APP_ID", "add_to_menu", "is_in_menu", "remove_from_menu", "this_program"]

#: The name of both files.  The window tells the desktop the same one, which is
#: how the desktop finds the icon for it on Wayland.
APP_ID = "io.github.gabrielbprado.ordo"

#: In every file ordo makes here, and so in the icon of the package too.
_MARK = b"X-Ordo-Shortcut=true"

#: What the value of a key cannot hold as it is, and `Exec` inside its quotes.
_IN_VALUE = str.maketrans({"\\": r"\\"})
_IN_QUOTES = str.maketrans({character: f"\\{character}" for character in '\\"`$'} | {"%": "%%"})


def add_to_menu(program: Path, options: list[str]) -> tuple[Path, Path]:
    """Create or update the shortcut, which starts `program` with `options`.

    Returns the two files.
    """
    entry, icon = _places()
    contents = {
        # First, so that the menu never shows the entry without it.
        icon: files("ordo.gui").joinpath("ordo.svg").read_bytes(),
        entry: _entry(program, options).encode(),
    }
    for path in contents:
        if os.path.lexists(path) and not _is_ours(path):
            msg = (
                f"{path} was not created by ordo, so it was left as it is and nothing was added "
                "to the menu. Move it somewhere else and try again."
            )
            raise FileSystemError(msg)
    for path, content in contents.items():
        try:
            _write(path, content)
        except OSError as exc:
            msg = f"cannot write {path}: {exc.strerror}"
            raise FileSystemError(msg) from exc
    _announce(icon)
    return entry, icon


def remove_from_menu() -> tuple[list[Path], list[Path]]:
    """Remove the shortcut.  Returns what was removed, and what is not from ordo."""
    removed: list[Path] = []
    left: list[Path] = []
    for path in _places():
        if not os.path.lexists(path):
            continue
        if not _is_ours(path):
            left.append(path)
            continue
        try:
            path.unlink()
        except OSError as exc:
            msg = f"cannot remove {path}: {exc.strerror}"
            raise FileSystemError(msg) from exc
        removed.append(path)
    return removed, left


def is_in_menu() -> bool:
    """Whether the entry is there, and from ordo."""
    entry, _ = _places()
    return _is_ours(entry)


def this_program() -> Path:
    """The `ordo` that is running, by a name that an update of it keeps.

    `pipx` and `uv` put a link to it in `~/.local/bin`, which the menu may not
    look in, so the shortcut needs the whole path.  Not the one `PATH` leads to:
    that could be another program with the same name.
    """
    for candidate in (Path(sys.argv[0]), Path(sys.executable).with_name("ordo")):
        if candidate.name == "ordo" and candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.absolute()
    msg = "cannot tell where ordo is installed, so nothing was added to the menu"
    raise FileSystemError(msg)


def _places() -> tuple[Path, Path]:
    data = xdg_data_home()
    return (
        data / "applications" / f"{APP_ID}.desktop",
        data / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg",
    )


def _is_ours(path: Path) -> bool:
    try:
        fd = open_regular_file(path)
    except OrdoError:
        return False  # a link, a folder, or nothing ordo may read
    with os.fdopen(fd, "rb") as file:
        return _MARK in file.read()


def _entry(program: Path, options: list[str]) -> str:
    # The specification allows no `=` in the program, and a key is one line of UTF-8.
    for text in (str(program), *options):
        if not text.isprintable() or (text == str(program) and "=" in text):
            msg = f"a menu cannot start {one_line(text)!r}, because of a character in it"
            raise FileSystemError(msg)
    command = " ".join(_quoted(argument) for argument in (str(program), *options))
    if "%" in str(program):
        command = f"env {command}"  # GNOME looks for a program with both signs of `%%`
    return "\n".join(
        (
            "[Desktop Entry]",
            "Type=Application",
            "Name=ordo",
            "Comment=See where your files would go, and approve each move",
            f"Exec={command.translate(_IN_VALUE)}",
            # Without the program, as after uninstalling ordo, the menu hides the entry.
            f"TryExec={str(program).translate(_IN_VALUE)}",
            f"Icon={APP_ID}",
            "Terminal=false",
            "Categories=Utility;FileTools;",
            "Keywords=organize;files;downloads;",
            "StartupWMClass=ordo",
            _MARK.decode(),
            "",
        )
    )


def _quoted(argument: str) -> str:
    return f'"{argument.translate(_IN_QUOTES)}"'


def _write(path: Path, content: bytes) -> None:
    """Put the whole file there at once.  A link that got there meanwhile is not followed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{APP_ID}-", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(content)
        temporary.replace(path)
    except BaseException:
        temporary.unlink()
        raise


def _announce(icon: Path) -> None:
    """Change the date of the icon theme, which tells the desktop to look again."""
    with suppress(OSError):
        os.utime(icon.parents[2])
