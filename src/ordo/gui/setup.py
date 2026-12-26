"""The first configuration, made in the window.  `ordo.gui.setup_view` shows it.

The file is the one `ordo init --yes` writes for the same two folders, by the same
functions.  What is added here is the refusal of what would only fail afterwards:
there is no wizard to run again once there is a configuration.

Nothing here knows about Qt.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ordo.cli.commands.setup import (
    build_config,
    create_destinations,
    suggested_categories,
    suggested_folders,
    write_config,
)
from ordo.errors import ConfigError, ConfigExistsError, OrdoError
from ordo.gui.plan import plain
from ordo.safety.forbidden import forbidden_reason

__all__ = ["Folders", "Made", "create", "first_folders", "problem_with", "what_it_creates"]

_CANNOT_HOLD = (
    "The configuration cannot hold the name of one of these folders. A quote, a backslash or "
    "a dollar sign may be the reason. Choose another folder."
)


@dataclass(frozen=True, slots=True)
class Folders:
    """The two answers.  `look_at` is empty until there is a folder to suggest."""

    look_at: Path | None
    organized: Path


@dataclass(frozen=True, slots=True)
class Made:
    """How it ended, once there is a configuration."""

    #: What the person has to know before going on: what happened, and the details.
    notice: tuple[str, str] | None = None
    #: Whether the configuration is the one that was asked for here.
    ours: bool = True


def first_folders() -> Folders:
    """The folders of the desktop, under the names they have there."""
    home = Path.home()
    look_at, organized = suggested_folders(home)
    # A desktop that has lost its downloads folder says that it is the home folder.
    return Folders(None if look_at == home else look_at, organized)


def problem_with(folders: Folders) -> tuple[str, str]:
    """What is wrong with each of the two folders, in words, or nothing."""
    return _cannot_look_at(folders.look_at), _cannot_organize(folders)


def what_it_creates(folders: Folders, config_path: Path) -> str:
    """Everything that `create` makes, before it does."""
    names = [
        plain(str(place.relative_to(folders.organized))) for place in _places(folders.organized)
    ]
    return (
        f"The configuration: {plain(str(config_path.absolute()))}\n"
        f"{len(names)} folders in {plain(str(folders.organized))}: {', '.join(names)}. "
        "Those that are there already stay as they are."
    )


def create(folders: Folders, config_path: Path) -> Made:
    """Write the configuration, and create the folders that files will go to.

    Raises `ConfigError` or `OSError` if there is no configuration afterwards.
    """
    for problem in problem_with(folders):
        if problem:
            raise ConfigError(problem)
    assert folders.look_at is not None  # or it would be a problem
    try:
        config, content = build_config(
            home=Path.home(),
            watch=folders.look_at,
            documents=folders.organized,
            categories=suggested_categories(folders.organized),
        )
    except ConfigError as exc:  # the folders were checked, so it is how one is written
        raise ConfigError(_CANNOT_HOLD) from exc
    # A name with `$HOME` in it, for one, is another folder when it is read back.
    if [folder.path for folder in config.watch] != [folders.look_at] or list(
        config.allowed_roots
    ) != _places(folders.organized):
        raise ConfigError(_CANNOT_HOLD)

    where = plain(str(config_path.absolute()))
    try:
        write_config(config_path, content, replace=False)
    except ConfigExistsError:
        return Made(
            (
                "ordo has a configuration already, and it was left as it is.",
                f"{where} was created by another program while this window was open. ordo uses "
                "that one. Nothing was created here, and no file was moved.",
            ),
            ours=False,
        )
    try:
        create_destinations(config.allowed_roots)
    except OrdoError as exc:
        return Made(
            (
                "The configuration was created, but not every folder was.",
                f"The configuration is {where}.\n\nThen this went wrong: {plain(str(exc))}\n\n"
                "ordo tries to create a folder again when you approve a move to it. No file was "
                "moved.",
            )
        )
    return Made()


def _places(organized: Path) -> list[Path]:
    """Every folder that files may go to, in the order of `Config.allowed_roots`."""
    return [*(place for _, _, place, _ in suggested_categories(organized)), organized / "_triagem"]


def _cannot_look_at(folder: Path | None) -> str:
    if folder is None:
        return "This desktop does not say where downloads go. Choose the folder to look at."
    try:
        with os.scandir(folder):
            return ""
    except FileNotFoundError:
        why = f"{plain(str(folder))} does not exist."
    except OSError as exc:
        why = f"ordo cannot open {plain(str(folder))}: {exc.strerror}."
    return f"{why} Choose another folder to look at."


def _cannot_organize(folders: Folders) -> str:
    another = "Choose another folder for organized files."
    reason = forbidden_reason(folders.organized.resolve())
    if reason is not None:
        return f"{plain(str(folders.organized))} cannot be used: {plain(reason)}. {another}"
    for place in _places(folders.organized):
        if folders.look_at is not None and place.resolve().is_relative_to(
            folders.look_at.resolve()
        ):
            return (
                f"{plain(str(place))} would be inside the folder to look at, and ordo would "
                f"organize the same files again. {another}"
            )
        there = next(path for path in (place, *place.parents) if os.path.lexists(path))
        if not os.path.isdir(there):  # noqa: PTH112 - `Path.is_dir` may raise
            return f"{plain(str(there))} is in the way: it is not a folder. {another}"
        if not os.access(there, os.W_OK | os.X_OK):
            return f"ordo may not create anything in {plain(str(there))}. {another}"
    return ""
