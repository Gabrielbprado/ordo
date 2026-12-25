"""Whether Qt can open a window here, found out before Qt tries.

When it cannot, Qt ends the whole process with an abort that Python has no way
to catch.  The most common cause is a library that Qt needs on X11 and that few
distributions install by themselves.  So the same steps are taken here first:
the plugin for the screen is loaded, and the screen is asked to answer.

This module does not import Qt.
"""

from __future__ import annotations

import ctypes
import os
import socket
from collections.abc import Iterator, Mapping
from pathlib import Path

from ordo.errors import NoWindowError
from ordo.visible import one_line

__all__ = ["choose_platform", "missing_library"]

_XCB_CURSOR = "libxcb-cursor.so.0"
_XCB_CURSOR_HELP = f"""\
Qt needs {_XCB_CURSOR} to open a window on X11. Install it with:

  Ubuntu, Debian:  sudo apt install libxcb-cursor0
  Fedora:          sudo dnf install xcb-util-cursor
  Arch:            sudo pacman -S xcb-util-cursor"""

#: How long a Wayland socket may take to accept a connection.
_ANSWER_SECONDS = 5.0


def missing_library(message: str) -> str | None:
    """The library in `libEGL.so.1: cannot open shared object file: ...`."""
    name, separator, rest = message.partition(": ")
    if separator and ".so" in name and "cannot open shared object file" in rest:
        return Path(name).name
    return None


def choose_platform(plugins: Path, environ: Mapping[str, str] = os.environ) -> str:
    """The value for Qt's `-platform`, for a screen that is there and works.

    `plugins` is Qt's folder of platform plugins.  Raises `NoWindowError` with
    what to do if there is none.
    """
    problems: list[str] = []
    for wanted in _candidates(environ):
        name = wanted.partition(":")[0]
        problem = _problem_with(name, plugins, environ)
        if problem is None:
            return wanted
        problems.append(problem)
    if not problems:
        problems.append(
            "There is no screen to open a window on: neither WAYLAND_DISPLAY nor DISPLAY is set.\n"
            "Run `ordo gui` from a terminal in your desktop session. `ordo scan` shows the same "
            "plan without a window."
        )
    raise NoWindowError("\n\n".join(problems))


def _candidates(environ: Mapping[str, str]) -> Iterator[str]:
    """In the order Qt would try them."""
    asked_for = environ.get("QT_QPA_PLATFORM")
    if asked_for:
        yield from (wanted for wanted in asked_for.split(";") if wanted)
        return
    if environ.get("WAYLAND_DISPLAY") or environ.get("XDG_SESSION_TYPE") == "wayland":
        yield "wayland"
    if environ.get("DISPLAY"):
        yield "xcb"


def _problem_with(name: str, plugins: Path, environ: Mapping[str, str]) -> str | None:
    # A Qt from a distribution may have `libqwayland-generic.so` instead.
    prefix = f"libq{name.partition('-')[0]}"
    files = [file for file in sorted(plugins.glob("libq*.so")) if _family(file) == prefix]
    if not files:
        return f"This Qt has no support for the platform {one_line(name)!r}."
    for file in files:
        try:
            ctypes.CDLL(str(file))
        except OSError as exc:
            return _why_not(str(exc))
    if name.startswith("wayland") and not _wayland_answers(environ):
        return "The Wayland session does not answer, so there is no screen to open a window on."
    if name == "xcb" and not _x11_answers():
        if not environ.get("DISPLAY"):
            return "There is no X11 screen to open a window on: DISPLAY is not set."
        return (
            f"The X11 screen {one_line(environ.get('DISPLAY', ''))!r} does not answer, so there "
            "is no screen to open a window on."
        )
    return None


def _family(plugin: Path) -> str:
    return plugin.stem.partition("-")[0]


def _why_not(message: str) -> str:
    library = missing_library(message)
    if library == _XCB_CURSOR:
        return _XCB_CURSOR_HELP
    if library is None:
        return f"Qt cannot open a window here: {one_line(message)}"
    return (
        f"Qt needs {one_line(library)} to open a window here, and it is not installed. "
        "Install the package of your distribution that has it."
    )


def _wayland_answers(environ: Mapping[str, str]) -> bool:
    if environ.get("WAYLAND_SOCKET"):
        return True  # already connected, and only one program may use it
    address = Path(environ.get("XDG_RUNTIME_DIR", "")) / (
        environ.get("WAYLAND_DISPLAY") or "wayland-0"
    )
    if not address.is_absolute():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(_ANSWER_SECONDS)
            connection.connect(str(address))
    except OSError:
        return False
    return True


def _x11_answers() -> bool:
    """Ask as Qt will, so that the address and the permission are read the same way."""
    try:
        xcb = ctypes.CDLL("libxcb.so.1")
    except OSError:  # pragma: no cover - the plugin that was just loaded needs it
        return False
    xcb.xcb_connect.restype = ctypes.c_void_p
    xcb.xcb_connect.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
    xcb.xcb_connection_has_error.argtypes = [ctypes.c_void_p]
    xcb.xcb_disconnect.argtypes = [ctypes.c_void_p]
    connection = xcb.xcb_connect(None, None)
    try:
        return not xcb.xcb_connection_has_error(connection)
    finally:
        xcb.xcb_disconnect(connection)
