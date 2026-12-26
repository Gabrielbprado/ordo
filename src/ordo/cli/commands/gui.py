"""`gui`: the window, and its shortcut in the applications menu."""

from __future__ import annotations

from contextlib import suppress
from importlib import import_module
from pathlib import Path
from types import ModuleType

import typer

from ordo import SOURCE
from ordo.cli.context import AppContext
from ordo.cli.render import console, error, shorten, warn
from ordo.errors import NoConfigError, NoWindowError, OrdoError
from ordo.gui.menu import add_to_menu, remove_from_menu, this_program
from ordo.gui.platform import missing_library
from ordo.visible import one_line

__all__ = ["gui_command", "menu_command"]

_INSTALL = f"""\
The window needs Qt, which is not installed with ordo unless you ask for it.
Install ordo again with it:

  uv tool install "ordo-files[gui] @ {SOURCE}"

or, if you installed ordo with pipx:

  pipx install --force "ordo-files[gui] @ {SOURCE}\""""


#: The most lines of a message that a small screen has room for.
_MESSAGE_LINES = 20


def gui_command(context: AppContext, *, from_menu: bool = False) -> int:
    """Open the window, and return when it is closed.

    Without a configuration, the window offers to create one.  Opened `from_menu`,
    there is no terminal to read an error in, so a window shows it too.
    """
    try:
        try:
            _ = context.config
        except NoConfigError as missing:
            try:
                code: int = _load_window().run_window(context, set_up=True)
            except NoWindowError:
                raise missing from None  # comes first, as in every command
        else:
            code = _load_window().run_window(context)
    except Exception as exc:
        if from_menu:
            with suppress(NoWindowError):  # then there is no way to show it
                _load_window().show_problem(*_for_a_window(exc))
        raise
    return code


def menu_command(context: AppContext, *, add: bool, remove: bool) -> None:
    """Add the shortcut to the applications menu, or remove it."""
    if add and remove:
        error("say one thing at a time; you asked for --add-to-menu and --remove-from-menu")
        raise typer.Exit(code=1)
    if add:
        _load_window()  # says how to install Qt, rather than add what cannot open
        created = add_to_menu(this_program(), [*_unusual_places(context), "gui", "--from-menu"])
        console.print("ordo is in the applications menu now. It created:")
        for path in created:
            console.print(f"  {shorten(path)}", soft_wrap=True)
        console.print("To take it out again: ordo gui --remove-from-menu")
        return
    removed, left = remove_from_menu()
    for path in removed:
        console.print(f"removed {shorten(path)}", soft_wrap=True)
    for path in left:
        warn(f"{shorten(path)} was not created by ordo, so it was left as it is")
    if not removed and not left:
        console.print("ordo is not in the applications menu. Nothing was removed.")


def _load_window() -> ModuleType:
    """The window.

    Qt is imported here and nowhere else, so that no other command loads it or
    needs it to be installed.
    """
    try:
        return import_module("ordo.gui.window")
    except ModuleNotFoundError as exc:
        if (exc.name or "").partition(".")[0] not in {"PySide6", "shiboken6"}:
            raise
        raise NoWindowError(_INSTALL) from exc
    except ImportError as exc:
        library = missing_library(str(exc))
        if library is None:
            msg = f"Qt cannot be loaded: {one_line(str(exc))}"
        else:
            msg = (
                f"Qt cannot be loaded because {one_line(library)} is not installed. "
                "Install the package of your distribution that has it."
            )
        raise NoWindowError(msg) from exc


def _unusual_places(context: AppContext) -> list[str]:
    """Where the configuration and the history are, unless the menu finds them by itself.

    Otherwise the shortcut would open the window with other rules, or record its
    moves in another history.  The menu may not have the variables of this terminal,
    `XDG_CONFIG_HOME` and `XDG_DATA_HOME` included, so only the places that need
    none of them count as usual.
    """
    home = Path.home()
    options: list[str] = []
    if context.config_path != home / ".config" / "ordo" / "config.toml":
        options += ["--config", str(context.config_path.absolute())]
    if context.state_dir != home / ".local" / "share" / "ordo":
        options += ["--state-dir", str(context.state_dir.absolute())]
    return options


def _for_a_window(problem: Exception) -> tuple[str, str]:
    """What happened, and what to do about it."""
    if not isinstance(problem, OrdoError):
        return (
            "Something went wrong inside ordo.",
            "Run `ordo gui` in a terminal to see the details.",
        )
    lines = str(problem).splitlines()
    if len(lines) > _MESSAGE_LINES:
        lines = [*lines[:_MESSAGE_LINES], "…", "Run `ordo doctor` in a terminal to see the rest."]
    again = "Then open ordo again. Commands such as `ordo init` are typed in a terminal."
    return "ordo did not open, and no file was moved.", "\n".join((*lines, "", again))
