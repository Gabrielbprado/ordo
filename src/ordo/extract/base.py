"""The extractor contract, and nothing else.

This module is the plugin ABI, so it imports the standard library and nothing
from ordo at all.  Someone writing an extractor should be able to say
`from ordo.extract.base import ExtractedText, Extractor` and take on no
transitive dependency — no pydantic, no rich, no other ordo subpackage.  That
is why turning configuration into `ExtractLimits` lives in `runner.py` rather
than as a constructor here: the type must not know that a config file exists.

Three things about the contract are easy to get wrong and are therefore worth
stating before the code:

* **`extract()` receives a handle, not a name.**  The runner passes
  `Path("/proc/self/fd/N")` for a descriptor it opened with `O_NOFOLLOW`, so
  every extractor gets protection from a rename-between-check-and-read for
  free.  The corollary is that `path.suffix` is empty and `path.name` is a
  number: an extractor must never infer the file's type from the path it is
  given.  Type facts arrive in the `FileProbe` that `can_handle` receives.

* **Normalizing and truncating are the runner's job, not the extractor's.**
  An extractor is allowed to return dirtier text than the contract asks for,
  and more of it than the ceiling permits; the runner cleans it and cuts it
  afterwards.  This inversion is deliberate.  If the ceiling were each
  extractor's responsibility, then one forgetful extractor — or one installed
  from outside this repository — would be a hole in the guarantee that the
  privacy promise rests on.

* **`ExtractionError` means "I could not read this", never "this file is
  dangerous".**  It is a recoverable degradation: the runner records it, tries
  the next candidate, and ultimately routes the file to triage.  An extractor
  that discovers a genuine safety violation should let the `SafetyError` from
  the safety layer propagate rather than converting it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

__all__ = [
    "DEFAULT_MAX_CHARS",
    "ExtractLimits",
    "ExtractedText",
    "Extractor",
    "FileProbe",
]

#: The excerpt ceiling.  This is the number the privacy promise rests on: ordo
#: never forwards a file, only up to this many characters pulled out of one.
#: Enforced by the runner, never by an extractor.
DEFAULT_MAX_CHARS = 4000

#: Media types that are all "a zip with a manifest inside".  A `.docx` sniffing
#: as `application/zip` is the container being honest, not the extension lying,
#: so `FileProbe.mismatch` stays quiet about it.
_ZIP_FAMILY = frozenset(
    {
        "application/zip",
        "application/epub+zip",
        "application/vnd.oasis.opendocument.text",
        "application/vnd.oasis.opendocument.spreadsheet",
        "application/vnd.oasis.opendocument.presentation",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }
)

#: Media types that are all "text with some syntax on top".  `.md` sniffing as
#: `text/plain` and `.html` sniffing as `text/html` are both fine.
_TEXT_FAMILY_PREFIX = "text/"
_TEXT_FAMILY_EXTRA = frozenset(
    {
        "application/json",
        "application/xml",
        "application/toml",
        "application/x-yaml",
        "application/postscript",
        "application/rtf",
    }
)


def _family(media_type: str) -> str:
    """Group media types that should not be reported as contradicting."""
    if media_type in _ZIP_FAMILY:
        return "zip"
    if media_type.startswith(_TEXT_FAMILY_PREFIX) or media_type in _TEXT_FAMILY_EXTRA:
        return "text"
    return media_type


@dataclass(frozen=True, slots=True)
class FileProbe:
    """The cheap facts about a file, gathered from its first few kilobytes.

    `media_type` is what the content says; `declared_media_type` is what the
    extension claims, or `""` when the extension is unknown to us.  Keeping
    both is the point — the disagreement between them is information no rule
    based on extensions alone can produce.
    """

    path: Path
    size_bytes: int
    #: Lowercase, without the dot; `""` when the file has no extension.
    extension: str
    media_type: str
    declared_media_type: str
    #: The bytes the sniffing was done on, verbatim, so an extractor that
    #: wants a second look does not need a second read.
    header: bytes
    is_binary: bool

    @property
    def mismatch(self) -> str | None:
        """Say how the extension and the content disagree, or `None`.

        Silent when the extension is unknown, when the two agree, and when they
        merely differ within a family — a `.md` sniffing as `text/plain` is not
        news.  Refining within a family but never across it is what keeps this
        from crying wolf often enough to be ignored, which is the only way a
        warning like this is ever useful.

        Nothing in phase two acts on this.  An ELF named `relatorio.pdf` should
        end up in triage with the disagreement as the stated reason, but that
        is a routing decision, and routing is not this layer's business.  Here
        the job is only to make the fact unambiguous and available.
        """
        if not self.declared_media_type or self.declared_media_type == self.media_type:
            return None
        if _family(self.declared_media_type) == _family(self.media_type):
            return None
        return (
            f"named .{self.extension} but the content is {self.media_type} "
            f"rather than {self.declared_media_type}"
        )


@dataclass(frozen=True, slots=True)
class ExtractLimits:
    """Every ceiling an extraction runs under.

    These are not performance knobs.  Each one bounds what a malformed or
    hostile file is able to cost: bytes read, seconds burned, memory mapped by
    an external parser, and — the one that matters most — characters that can
    ever reach a classifier.

    Defaults are the same numbers the `[extract]` configuration section ships
    with, duplicated here so that the type is usable without a config file at
    all.  `runner.limits_from_config` is what reconciles the two.
    """

    max_input_bytes: int = 64 * 1024 * 1024
    timeout_seconds: float = 10.0
    max_chars: int = DEFAULT_MAX_CHARS
    max_output_bytes: int = 8 * 1024 * 1024
    max_memory_bytes: int = 512 * 1024 * 1024
    max_cpu_seconds: int = 10
    max_archive_entries: int = 200
    max_member_bytes: int = 4 * 1024 * 1024
    pdf_max_pages: int = 2
    include_gps: bool = False


@dataclass(frozen=True, slots=True)
class ExtractedText:
    """What an extractor produces, before the runner cleans it up.

    `metadata` is a tuple of pairs rather than a mapping for three reasons: a
    frozen dataclass holding a dict is not actually frozen, the value is
    rendered in a terminal where a stable order matters, and a later phase will
    want to hash it as part of a cache key.
    """

    text: str
    extractor: str
    extractor_version: str
    media_type: str
    truncated: bool = False
    metadata: tuple[tuple[str, str], ...] = ()
    #: Where in `text` the runner deleted something invisible.  See `clean_text`.
    seams: tuple[int, ...] = ()


@runtime_checkable
class Extractor(Protocol):
    """A thing that can turn one kind of file into text.

    `runtime_checkable` is here so the registry can `isinstance`-check a plugin
    it just loaded.  Note the standard library's rule that comes with it:
    `isinstance` against a data protocol checks only that the attributes exist,
    and `issubclass` is not permitted at all.  The registry therefore validates
    what it loaded field by field rather than trusting the check.

    `can_handle` should answer whether this extractor is the right *kind* of
    thing for the file, not whether it will succeed.  An extractor for a format
    whose external tool is missing must still claim the format and fail inside
    `extract` with a message the user can act on; claiming nothing produces
    "no extractor handles application/pdf", which tells nobody anything.
    """

    #: Declared as read-only properties rather than plain attributes so that a
    #: frozen implementation satisfies the protocol.  A bare `name: str` in a
    #: protocol demands an attribute that can also be *written*, which a frozen
    #: dataclass by definition does not provide — and an extractor whose
    #: identity can be reassigned after registration is not something we want
    #: anyway.  A plain attribute still satisfies a read-only property.
    @property
    def name(self) -> str: ...

    @property
    def version(self) -> str: ...

    @property
    def extensions(self) -> frozenset[str]: ...

    @property
    def media_types(self) -> frozenset[str]: ...

    def can_handle(self, probe: FileProbe) -> bool: ...

    def extract(self, path: Path, limits: ExtractLimits) -> ExtractedText: ...
