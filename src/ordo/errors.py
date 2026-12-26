"""Exception hierarchy for ordo.

The split that matters is between `SafetyError` and everything else.  A
`SafetyError` means an invariant that protects the user's filesystem was about
to be violated: it is never retried, never downgraded to a warning, and never
swallowed by a fallback path.  Every other error is a degradation the pipeline
is allowed to recover from, usually by routing the file to triage.
"""

from __future__ import annotations

from pathlib import Path


class OrdoError(Exception):
    """Base class for every error raised by ordo."""


class SafetyError(OrdoError):
    """A filesystem safety invariant was violated.

    Raised before any write happens.  Callers must abort the operation; they
    must not fall back to a "best effort" destination.
    """


class UnsafeNameError(SafetyError):
    """A path component could not be turned into a safe filename."""


class PathEscapeError(SafetyError):
    """A resolved path landed outside the configured allow-list."""


class ForbiddenZoneError(SafetyError):
    """A resolved path landed inside a hard-coded forbidden zone."""


class SymlinkError(SafetyError):
    """A symlink was found where a real file or directory was required."""


class PrivilegeError(SafetyError):
    """ordo was started with privileges it must never hold."""


class ConfigError(OrdoError):
    """The configuration file is missing, malformed or semantically invalid."""


class NoConfigError(ConfigError):
    """There is no configuration file yet."""


class ConfigExistsError(ConfigError):
    """There is a configuration file already, and it was left as it is."""


class NoWindowError(OrdoError):
    """`ordo gui` cannot open a window, for a reason the person can act on."""


class JournalError(OrdoError):
    """The operation journal could not be read or written."""


class HandledElsewhereError(JournalError):
    """Another ordo is moving this file, or has just done it.

    Raised instead of moving it a second time.  Nothing went wrong.
    """


class FileSystemError(OrdoError):
    """A filesystem operation failed for an ordinary reason (EIO, ENOSPC...)."""


class HashUnavailableError(OrdoError):
    """A recorded hash cannot be checked, because its algorithm is not installed.

    Says nothing about the file, which may or may not have changed.
    """


class SourceChangedError(FileSystemError):
    """The file being moved is no longer the one that was opened and checked.

    Raised instead of removing it.  Whatever is at that name now belongs to
    whoever put it there.
    """


class SourceInUseError(SourceChangedError):
    """Another program may still be writing to the file, or ordo cannot tell.

    Raised instead of removing it, because what is written next would be lost.
    """


class LastCopyError(FileSystemError):
    """What looked like a duplicate is the only copy, or may be.

    `trashed_at` is where the file is if it was in the trash by then and could
    not be put back.  Without it, the file is where it was.
    """

    def __init__(self, message: str, *, trashed_at: Path | None = None) -> None:
        super().__init__(message)
        self.trashed_at = trashed_at


class TrashError(OrdoError):
    """A file could not be moved to the XDG trash."""


class ExtractionError(OrdoError):
    """An extractor failed, timed out, or exceeded its resource limits."""


class ClassificationError(OrdoError):
    """The classifier could not produce a valid decision."""


class ConsentError(OrdoError):
    """Text was about to leave the machine without a matching consent record.

    A sibling of `ConfigError` rather than a `SafetyError`, because
    `SafetyError` is scoped to the user's filesystem and diluting a precise
    definition costs more than adding a class.  The guarantee that this is
    never swallowed into triage is made structurally instead: the check runs
    while the classification layer is being wired, before any file is opened,
    so nothing in the per-file path can catch it — that path never starts.
    """
