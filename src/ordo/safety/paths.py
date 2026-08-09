"""Path sanitization and the single funnel every write must pass through.

Two distinct jobs live here, and conflating them would be a security bug:

* `reject_hostile_component` **validates**.  It is applied to any string that
  came from outside ordo — an LLM answer, a config file, a filename on disk —
  and it raises rather than repairing.  A destination component containing a
  path separator is not a formatting problem to be cleaned up; it is a signal
  that something is wrong, and the operation must stop.

* `sanitize_component` **transforms**.  It is applied to values ordo itself
  composes (slugs, category names) to produce a conservative token.

`resolve_safe_destination` is the only function in the codebase allowed to
produce a path that will be written to.  Everything else asks it.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Sequence
from pathlib import Path, PurePosixPath

from ordo.errors import ForbiddenZoneError, PathEscapeError, SymlinkError, UnsafeNameError
from ordo.safety.forbidden import forbidden_reason

__all__ = [
    "MAX_COMPONENT_BYTES",
    "MAX_PATH_BYTES",
    "numbered_variants",
    "reject_hostile_component",
    "resolve_safe_destination",
    "sanitize_component",
    "sanitize_filename",
    "split_extension",
]

#: Linux's per-component limit on every common filesystem.
MAX_COMPONENT_BYTES = 255

#: Linux's PATH_MAX.  Nothing enforces it for us at the Python level.
MAX_PATH_BYTES = 4096

#: The only characters allowed to survive sanitization.
_ALLOWED = re.compile(r"[^a-z0-9._-]+")

#: Runs of separators produced by sanitization, collapsed to one.
_DASH_RUN = re.compile(r"-{2,}")

#: Names that are reserved either by POSIX semantics or by cross-platform
#: convention.  Refusing them costs nothing and avoids a class of surprises.
_RESERVED_NAMES = frozenset(
    {".", "..", "con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)

_SEPARATORS = ("/", "\\")

#: Below this codepoint everything is a C0 control character; 0x7F is DEL.
_FIRST_PRINTABLE = 0x20
_DELETE = 0x7F

#: Longest suffix still treated as a file extension.  Anything longer is part
#: of the name that happens to contain a dot, not a type marker.
_MAX_EXTENSION_LEN = 16


def reject_hostile_component(raw: str, *, field: str = "component") -> str:
    """Return `raw` unchanged, or raise `UnsafeNameError` if it is dangerous.

    Rejected: empty strings, NUL bytes, control characters, path separators,
    `~`, the `.` and `..` components, names starting with `.` or `-`, reserved
    names, and anything longer than `MAX_COMPONENT_BYTES`.
    """
    if not raw:
        msg = f"{field} is empty"
        raise UnsafeNameError(msg)

    if "\x00" in raw:
        msg = f"{field} contains a NUL byte"
        raise UnsafeNameError(msg)

    for sep in _SEPARATORS:
        if sep in raw:
            msg = f"{field} {raw!r} contains a path separator ({sep!r})"
            raise UnsafeNameError(msg)

    if "~" in raw:
        msg = f"{field} {raw!r} contains '~', which would expand to a home directory"
        raise UnsafeNameError(msg)

    if any(ord(ch) < _FIRST_PRINTABLE or ord(ch) == _DELETE for ch in raw):
        msg = f"{field} {raw!r} contains control characters"
        raise UnsafeNameError(msg)

    if raw.startswith("."):
        msg = f"{field} {raw!r} starts with '.', which would create a hidden entry"
        raise UnsafeNameError(msg)

    if raw.startswith("-"):
        msg = f"{field} {raw!r} starts with '-', which would be read as a flag by CLI tools"
        raise UnsafeNameError(msg)

    if raw.lower() in _RESERVED_NAMES or raw.split(".", 1)[0].lower() in _RESERVED_NAMES:
        msg = f"{field} {raw!r} is a reserved name"
        raise UnsafeNameError(msg)

    encoded = len(raw.encode("utf-8", errors="surrogatepass"))
    if encoded > MAX_COMPONENT_BYTES:
        msg = f"{field} is {encoded} bytes, over the {MAX_COMPONENT_BYTES}-byte limit"
        raise UnsafeNameError(msg)

    return raw


def _fold_to_ascii(raw: str) -> str:
    """Strip accents so `Relatório` becomes `relatorio` instead of `relat-rio`."""
    decomposed = unicodedata.normalize("NFKD", raw)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def sanitize_component(raw: str, *, max_bytes: int = MAX_COMPONENT_BYTES) -> str:
    """Turn arbitrary text into a single safe path component.

    Raises `UnsafeNameError` when nothing usable survives, so the caller has to
    make a deliberate decision instead of inheriting an empty name.
    """
    folded = _fold_to_ascii(raw).lower()
    cleaned = _ALLOWED.sub("-", folded)
    cleaned = _DASH_RUN.sub("-", cleaned).strip("-._")

    while len(cleaned.encode("utf-8")) > max_bytes:
        cleaned = cleaned[:-1]
    cleaned = cleaned.strip("-._")

    if not cleaned or cleaned in _RESERVED_NAMES:
        msg = f"nothing usable left after sanitizing {raw!r}"
        raise UnsafeNameError(msg)

    return cleaned


def sanitize_filename(raw: str, *, max_bytes: int = MAX_COMPONENT_BYTES) -> str:
    """Sanitize a filename, preserving a usable extension.

    The stem absorbs any truncation needed to fit `max_bytes`; the extension is
    kept intact because it is what tells the desktop how to open the file.
    """
    suffix = PurePosixPath(raw).suffix
    stem = raw[: -len(suffix)] if suffix else raw

    ext = ""
    if suffix:
        candidate = _DASH_RUN.sub("-", _ALLOWED.sub("-", _fold_to_ascii(suffix).lower()))
        candidate = candidate.strip("-")
        if candidate.startswith(".") and len(candidate) <= _MAX_EXTENSION_LEN:
            ext = candidate

    budget = max_bytes - len(ext.encode("utf-8"))
    if budget <= 0:
        msg = f"extension {suffix!r} alone exceeds the {max_bytes}-byte limit"
        raise UnsafeNameError(msg)

    return sanitize_component(stem, max_bytes=budget) + ext


#: Compound suffixes that must be kept together when a name is numbered, so
#: `backup.tar.gz` becomes `backup-2.tar.gz` rather than `backup.tar-2.gz`.
_COMPOUND_STEMS = (".tar",)


def split_extension(filename: str) -> tuple[str, str]:
    """Split `filename` into a stem and an extension, keeping `.tar.gz` intact."""
    path = PurePosixPath(filename)
    suffix = path.suffix
    if not suffix:
        return filename, ""

    stem = filename[: -len(suffix)]
    inner = PurePosixPath(stem).suffix
    if inner in _COMPOUND_STEMS:
        return stem[: -len(inner)], inner + suffix
    return stem, suffix


def numbered_variants(filename: str, *, limit: int = 1000) -> Iterator[str]:
    """Yield `filename`, then `stem-2.ext`, `stem-3.ext`, ... up to `limit`.

    Used wherever ordo needs a free name without ever overwriting: destination
    collisions and trash collisions both draw from this.
    """
    yield filename
    stem, ext = split_extension(filename)
    for n in range(2, limit + 1):
        yield f"{stem}-{n}{ext}"


def _resolved_roots(allowed_roots: Sequence[Path]) -> list[PurePosixPath]:
    roots: list[PurePosixPath] = []
    for root in allowed_roots:
        if not root.is_absolute():
            msg = f"allowed root {root} is not absolute"
            raise PathEscapeError(msg)
        roots.append(PurePosixPath(root.resolve()))
    if not roots:
        msg = "no destination roots are allowed; refusing to write anywhere"
        raise PathEscapeError(msg)
    return roots


def resolve_safe_destination(
    *,
    root: Path,
    filename: str,
    relative_parts: Sequence[str] = (),
    allowed_roots: Sequence[Path],
    home: Path | None = None,
) -> Path:
    """Resolve a destination path, or raise a `SafetyError` subclass.

    There is no failure mode in between: the returned path is absolute,
    resolved, inside one of `allowed_roots`, outside every forbidden zone, and
    within the kernel's length limits.

    Symlinked parent directories are allowed — plenty of people keep
    `~/Downloads` on another disk — because the allow-list is checked *after*
    resolution, so a symlink cannot be used to escape it.  What is rejected is
    the final path already existing as a symlink, since writing through it
    would put bytes somewhere the caller never named.
    """
    if not root.is_absolute():
        msg = f"destination root {root} is not absolute"
        raise PathEscapeError(msg)

    for part in relative_parts:
        reject_hostile_component(part, field="destination subdirectory")
    reject_hostile_component(filename, field="filename")

    roots = _resolved_roots(allowed_roots)
    candidate = root.joinpath(*relative_parts, filename)

    if candidate.is_symlink():
        msg = f"destination {candidate} already exists as a symlink"
        raise SymlinkError(msg)

    resolved = candidate.resolve(strict=False)

    encoded_len = len(str(resolved).encode("utf-8", errors="surrogatepass"))
    if encoded_len > MAX_PATH_BYTES:
        msg = f"destination path is {encoded_len} bytes, over the {MAX_PATH_BYTES}-byte limit"
        raise UnsafeNameError(msg)

    pure = PurePosixPath(resolved)
    if not any(pure.is_relative_to(r) and pure != r for r in roots):
        allowed = ", ".join(str(r) for r in roots)
        msg = f"destination {resolved} is outside the allowed roots ({allowed})"
        raise PathEscapeError(msg)

    reason = forbidden_reason(resolved, home=home)
    if reason is not None:
        msg = f"destination {resolved} is forbidden: {reason}"
        raise ForbiddenZoneError(msg)

    return resolved
