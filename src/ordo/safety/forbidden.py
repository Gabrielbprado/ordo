"""Hard-coded zones that ordo must never write into.

These rules are not configurable.  A user who points a destination root at
`/etc` gets a validation error, not a warning.  The list is deliberately short
and boring: system directories, credential stores, and version-controlled
working trees.

The check runs against *resolved* paths, so a symlink pointing into a forbidden
zone is caught the same way a literal path is.
"""

from __future__ import annotations

import os
from pathlib import Path, PurePosixPath

__all__ = [
    "FORBIDDEN_COMPONENTS",
    "FORBIDDEN_EXACT",
    "FORBIDDEN_HOME_RELATIVE",
    "FORBIDDEN_PREFIXES",
    "forbidden_reason",
    "real_home",
]

#: Directories whose entire subtree is off limits.
#:
#: `/bin`, `/sbin`, `/lib` and `/lib64` are symlinks into `/usr` on modern
#: distributions, so they resolve into `/usr` anyway; they are listed for
#: systems where that is not true.
FORBIDDEN_PREFIXES: tuple[PurePosixPath, ...] = tuple(
    PurePosixPath(p)
    for p in (
        "/boot",
        "/etc",
        "/usr",
        "/var",
        "/proc",
        "/sys",
        "/dev",
        "/bin",
        "/sbin",
        "/lib",
        "/lib64",
    )
)

#: Directories that may not themselves be a destination, although their
#: children can be.  `/media/you/backup` is a plausible place to file things;
#: `/media` is not.
FORBIDDEN_EXACT: tuple[PurePosixPath, ...] = tuple(
    PurePosixPath(p) for p in ("/", "/home", "/root", "/mnt", "/media", "/run/media")
)

#: Subtrees of the user's home directory that hold credentials or the
#: configuration of ordo itself.
FORBIDDEN_HOME_RELATIVE: tuple[str, ...] = (
    ".ssh",
    ".gnupg",
    ".config",
    ".local/share/keyrings",
    ".pki",
    ".aws",
    ".kube",
    ".docker",
    ".password-store",
)

#: Path components that make any containing path forbidden, wherever they
#: appear.  Writing into a git working tree's metadata, or into a checked-out
#: repository at all, is never something ordo should do on its own.
FORBIDDEN_COMPONENTS: frozenset[str] = frozenset({".git", ".ssh", ".gnupg", ".password-store"})


def real_home() -> Path:
    """Return the user's home directory with symlinks resolved.

    On image-based distributions such as Fedora Silverblue, `/home` is a
    symlink to `/var/home`.  Resolving it here is what lets the `/var` rule
    below coexist with a home directory that genuinely lives under `/var`.
    """
    return Path(os.path.expanduser("~")).resolve()  # noqa: PTH111 — honours $HOME in tests


def forbidden_reason(path: Path, *, home: Path | None = None) -> str | None:
    """Return why `path` is forbidden, or `None` if it is acceptable.

    `path` must already be absolute and resolved; passing an unresolved path
    silently weakens the check, so callers in `ordo.safety.paths` always
    resolve first.
    """
    if not path.is_absolute():
        msg = f"forbidden_reason() requires an absolute path, got {path!r}"
        raise ValueError(msg)

    home = (home or real_home()).resolve()
    pure = PurePosixPath(path)

    for component in pure.parts[1:]:
        if component in FORBIDDEN_COMPONENTS:
            return f"path contains the reserved component {component!r}"

    for rel in FORBIDDEN_HOME_RELATIVE:
        zone = home / rel
        if pure == PurePosixPath(zone) or pure.is_relative_to(PurePosixPath(zone)):
            return f"path is inside {zone}, which holds credentials or ordo's own configuration"

    for exact in FORBIDDEN_EXACT:
        if pure == exact:
            return f"{exact} may not be used as a destination itself"

    # A home directory that resolves under a system prefix (Silverblue's
    # /var/home) is still the user's own space; the system-prefix rule must
    # not swallow it.  The credential rules above already ran.
    if pure == PurePosixPath(home) or pure.is_relative_to(PurePosixPath(home)):
        return None

    for prefix in FORBIDDEN_PREFIXES:
        if pure == prefix or pure.is_relative_to(prefix):
            return f"path is inside the system directory {prefix}"

    return None
