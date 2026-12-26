"""Loading and validating `config.toml`.

A configuration error is the most common thing that will go wrong for a user,
and it happens before ordo has done anything useful for them.  So the error
messages get the same care as the safety code: what is wrong, where it is, and
what to write instead.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from pydantic import ValidationError
from pydantic_core import ErrorDetails

from ordo.config.defaults import default_config_path
from ordo.config.models import Config
from ordo.errors import ConfigError, NoConfigError
from ordo.visible import one_line

__all__ = ["default_config_path", "load_config", "parse_config", "render_validation_error"]

_ARRAY_TABLE = re.compile(r"^\s*\[\[\s*([A-Za-z0-9_.-]+)\s*\]\]")
_TABLE = re.compile(r"^\s*\[\s*([A-Za-z0-9_.-]+)\s*\]")


def load_config(path: Path | None = None) -> Config:
    """Read and validate the configuration at `path`.

    Raises `ConfigError` with a message meant to be shown verbatim to the
    user, never a bare pydantic traceback.
    """
    path = path or default_config_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        msg = f"no configuration at {one_line(str(path))}\n\nRun `ordo init` to create one."
        raise NoConfigError(msg) from exc
    except OSError as exc:
        msg = f"cannot read {one_line(str(path))}: {exc.strerror}"
        raise ConfigError(msg) from exc

    return parse_config(raw, source=path)


def parse_config(raw: str, *, source: Path | None = None) -> Config:
    """Validate TOML text, reporting errors against its line numbers."""
    where = one_line(str(source)) if source else "<config>"
    try:
        data = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        msg = f"{where} is not valid TOML: {exc}"
        raise ConfigError(msg) from exc

    try:
        return Config.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(render_validation_error(exc, raw=raw, source=where)) from exc


def render_validation_error(exc: ValidationError, *, raw: str, source: str) -> str:
    """Turn a pydantic error into something worth reading.

    Line numbers are located by scanning the original text for the offending
    key, which is exact for the shapes this schema produces and simply omitted
    when it cannot be determined — a wrong line number is worse than none.
    """
    lines = raw.splitlines()
    rendered = [f"{len(exc.errors())} problem(s) in {source}:", ""]

    for error in exc.errors():
        location = _describe_location(error["loc"])
        line = _find_line(lines, error["loc"])
        header = f"  • {location}" if line is None else f"  • line {line}: {location}"
        rendered.append(header)
        rendered.append(f"    {_clean_message(error)}")
        hint = _hint_for(error)
        if hint:
            rendered.append(f"    fix: {hint}")
        rendered.append("")

    return "\n".join(rendered).rstrip()


def _describe_location(loc: tuple[str | int, ...]) -> str:
    """Render `('categories', 1, 'destination')` as `categories[2].destination`."""
    parts: list[str] = []
    for item in loc:
        if isinstance(item, int):
            if parts:
                parts[-1] = f"{parts[-1]}[{item + 1}]"
            else:  # pragma: no cover — pydantic never starts a loc with an int here
                parts.append(f"[{item + 1}]")
        else:
            parts.append(str(item))
    return ".".join(parts) or "configuration"


def _clean_message(error: ErrorDetails) -> str:
    message = str(error.get("msg", "invalid value"))
    return message.removeprefix("Value error, ")


def _hint_for(error: ErrorDetails) -> str:
    kind = error.get("type", "")
    loc = error["loc"]
    key = str(loc[-1]) if loc else ""

    if kind == "extra_forbidden":
        return f"remove {key!r}, or check it for a typo — ordo does not know this key"
    if kind == "missing":
        return f"add {key!r} to this section"
    if kind == "string_pattern_mismatch" and key == "slug":
        return "slugs are lowercase letters, digits and hyphens, 2 to 32 characters"
    if kind.startswith("literal_error"):
        expected = error.get("ctx", {}).get("expected", "")
        return f"use one of {expected}" if expected else ""
    return _bound_hint(kind, key, error.get("ctx", {}))


#: Pydantic's bound-violation error types, and how to say each one in a
#: sentence.  The limits in `[extract]` are the first in the schema where a
#: number out of range is a plausible mistake rather than a typo, and being
#: told "input should be greater than 0" without being told what the key was
#: or what it should be is barely a hint at all.
_BOUNDS: tuple[tuple[str, str, str], ...] = (
    ("greater_than_equal", "ge", "at least"),
    ("less_than_equal", "le", "at most"),
    ("greater_than", "gt", "greater than"),
    ("less_than", "lt", "less than"),
)


def _bound_hint(kind: str, key: str, ctx: dict[str, object]) -> str:
    """Turn a numeric bound violation into a sentence naming the key."""
    for error_type, field, relation in _BOUNDS:
        if kind == error_type and field in ctx:
            return f"{key} must be {relation} {ctx[field]}"
    return ""


def _find_line(lines: list[str], loc: tuple[str | int, ...]) -> int | None:
    """Best-effort line lookup for a validation error location."""
    section, index, key = _split_location(loc)
    if section is None and key is None:
        # A whole-configuration check failed; no single line is to blame.
        return None

    start, end = 0, len(lines)
    if section is not None:
        found = _locate_section(lines, section, index)
        if found is None:
            return None
        start, end = found

    if key is None:
        return start + 1

    pattern = re.compile(rf"^\s*{re.escape(key)}\s*=")
    for offset in range(start, end):
        if pattern.match(lines[offset]):
            return offset + 1
    return start + 1 if section is not None else None


def _split_location(loc: tuple[str | int, ...]) -> tuple[str | None, int, str | None]:
    """Reduce a pydantic loc to `(section name, array index, key)`."""
    section: str | None = None
    index = 0
    key: str | None = None

    for item in loc:
        if isinstance(item, int):
            index = item
        elif section is None:
            section = item
        else:
            key = item

    if key is None and section is not None and len(loc) == 1:
        # A top-level scalar such as `mode`.
        return None, 0, section
    return section, index, key


def _locate_section(lines: list[str], name: str, index: int) -> tuple[int, int] | None:
    """Return the `(start, end)` line range of a table or array-of-tables entry."""
    starts: list[int] = []
    for number, line in enumerate(lines):
        match = _ARRAY_TABLE.match(line) or _TABLE.match(line)
        if match and match.group(1) == name:
            starts.append(number)

    if index >= len(starts):
        return None

    start = starts[index]
    end = len(lines)
    for number in range(start + 1, len(lines)):
        if _ARRAY_TABLE.match(lines[number]) or _TABLE.match(lines[number]):
            end = number
            break
    return start, end
