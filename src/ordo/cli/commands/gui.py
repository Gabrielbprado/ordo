"""`gui`: the window."""

from __future__ import annotations

from ordo.cli.context import AppContext
from ordo.errors import NoWindowError
from ordo.gui.platform import missing_library
from ordo.visible import one_line

__all__ = ["gui_command"]

_SOURCE = "git+https://github.com/Gabrielbprado/ordo"
_INSTALL = f"""\
The window needs Qt, which is not installed with ordo unless you ask for it.
Install ordo again with it:

  uv tool install "ordo-files[gui] @ {_SOURCE}"

or, if you installed ordo with pipx:

  pipx install --force "ordo-files[gui] @ {_SOURCE}\""""


def gui_command(context: AppContext) -> int:
    """Open the window, and return when it is closed.

    Qt is imported here and nowhere else, so that no other command loads it or
    needs it to be installed.
    """
    _ = context.config  # a missing configuration is said here, as in every command
    try:
        from ordo.gui.window import run_window  # noqa: PLC0415 - see above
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
    return run_window(context)
