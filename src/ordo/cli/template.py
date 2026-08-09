"""Rendering a commented `config.toml`.

Written by hand rather than serialized from the model, because the comments
are the point: this file is the main place a user learns what ordo can do, and
a round-tripped TOML dump would explain nothing.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

__all__ = ["render_config"]


def _quote(path: Path, home: Path) -> str:
    try:
        return f'"~/{path.relative_to(home)}"'
    except ValueError:
        return f'"{path}"'


def render_config(
    *,
    home: Path,
    watch_paths: Sequence[Path],
    triage: Path,
    categories: Sequence[tuple[str, str, Path, str]],
    rules: Sequence[tuple[str, str, Sequence[str]]],
    mode: str = "shadow",
) -> str:
    """Return a fully commented configuration file."""
    lines = [
        "# ordo configuration.",
        "# Every key is documented at:",
        "# https://github.com/ordo-org/ordo/blob/main/CONFIG.md",
        "",
        "version = 1",
        "",
        "# shadow   — only record what it would do. Nothing moves. (the default at first)",
        "# assisted — queue the move and wait for you to approve it in `ordo review`.",
        "# auto     — move on its own; anything below the confidence threshold goes to triage.",
        "#",
        "# Start in shadow. Run `ordo history` for a few days, and only change this",
        "# once the decisions ordo recorded are the ones you would have made.",
        f'mode = "{mode}"',
        "",
        "# Where everything ordo is unsure about goes. On doubt, it lands here.",
        "[triage]",
        f"destination = {_quote(triage, home)}",
        "",
    ]

    for path in watch_paths:
        lines += [
            "# A watched folder. You can declare several, each with its own limits.",
            "[[watch]]",
            f"path = {_quote(path, home)}",
            "",
            "# How many seconds a file's size and timestamp must stay unchanged",
            "# before ordo treats the download as finished.",
            "stable_seconds = 5",
            "",
            "# Files larger than this are left alone.",
            "max_file_size_mb = 2048",
            "",
        ]

    lines += [
        "# Categories are the closed set of destinations. The classifier picks one of",
        "# these and nothing else — it cannot invent a path.",
        "# These folders are created by `ordo init` and `ordo doctor`, never at runtime.",
        "",
    ]
    for slug, label, destination, description in categories:
        lines += [
            "[[categories]]",
            f'slug = "{slug}"',
            f'label = "{label}"',
            f"destination = {_quote(destination, home)}",
            f'description = "{description}"',
            "",
        ]

    if rules:
        lines += [
            "# Deterministic rules: the cheapest layer of the cascade. Whatever a rule",
            "# settles, the classifier never has to look at. They are evaluated in the",
            "# order they appear, and the first one that matches decides.",
            "",
        ]
        for name, category, extensions in rules:
            listed = ", ".join(f'"{ext}"' for ext in extensions)
            lines += [
                "[[rules]]",
                f'name = "{name}"',
                f'category = "{category}"',
                f"extensions = [{listed}]",
                "",
            ]

    lines += [
        "# How the final filename is composed. The classifier fills the fields in;",
        "# this template decides the shape. Fields: {date} {category} {slug} {ext}",
        "# {original}",
        "[naming]",
        "rename = true",
        'template = "{date}__{category}__{slug}{ext}"',
        'date_format = "%Y-%m-%d"',
        "",
        "# ordo never really deletes: every removal goes to the system trash.",
        "[safety]",
        "",
        "# What to do with the source when the destination already holds an",
        "# identical file.",
        'duplicate_disposal = "trash"',
        "",
        "# What to do with the source after a copy across different devices that has",
        '# already been verified by hash. "trash" keeps a second copy in the trash.',
        'cross_fs_source_disposal = "unlink"',
        "",
        "[journal]",
        "",
        "# How many days of operation history to keep before purging.",
        "retention_days = 180",
        "",
    ]

    return "\n".join(lines)
