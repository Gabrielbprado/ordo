"""Which extractor gets a given file, and where extractors come from.

Two things live here.  The built-in set, which is a fixed tuple, and discovery
of third-party extractors through the `ordo.extractors` entry point.

Discovery is honest about its limits, so this is worth stating without
softening: **`entry_point.load()` imports and runs third-party code inside the
ordo process, with the user's full privileges, outside every sandbox this
package builds.**  The failure isolation below buys robustness — one broken
plugin does not take the built-ins down with it — and it buys no security
whatsoever.  That is why loading is off by default and has to be turned on, and
it is why `discover_plugins(load=False)` exists: enumerating installed plugins
is a pure metadata scan that imports nothing, so `ordo doctor` can tell a user
what is there without running any of it.

The stance follows from ordo's own rules rather than from general caution.
Shadow mode is the default because the program has to earn the authority to
move one file; running arbitrary third-party code is a strictly larger grant
than that, and defaulting the larger one on while defaulting the smaller one
off would be incoherent.  It also means that installing an unrelated package
that happens to ship an `ordo.extractors` entry point cannot silently change
what ordo does.

Once plugins are enabled, a plugin outranks a built-in at equal specificity.
That is the point of installing one, and it is safe precisely because enabling
them was a deliberate act — the installation *is* the consent.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import metadata

from ordo.extract.base import Extractor, FileProbe
from ordo.extract.builtins.archive import ArchiveExtractor
from ordo.extract.builtins.image import ImageExtractor
from ordo.extract.builtins.ocr import OcrExtractor
from ordo.extract.builtins.office import OfficeExtractor
from ordo.extract.builtins.pdf import PdfExtractor
from ordo.extract.builtins.plain import PlainTextExtractor
from ordo.extract.probe import OCTET_STREAM

__all__ = [
    "ENTRY_POINT_GROUP",
    "PluginLoadFailure",
    "Registry",
    "build_registry",
    "builtin_extractors",
    "discover_plugins",
]

ENTRY_POINT_GROUP = "ordo.extractors"

_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")

#: Match strength, highest first.  A media type is a statement about content,
#: an extension is a claim about the name, so the first outranks the second.
_BY_MEDIA_TYPE = 2
_BY_EXTENSION = 1


@dataclass(frozen=True, slots=True)
class PluginLoadFailure:
    """A plugin that could not be loaded, and why."""

    entry_point: str
    distribution: str
    reason: str


@dataclass(frozen=True, slots=True)
class Registry:
    """The extractors available for this run."""

    extractors: tuple[Extractor, ...]
    failures: tuple[PluginLoadFailure, ...] = ()
    #: Entry points that were seen in installed metadata but not imported,
    #: because loading is off.  Reported by `doctor`, never executed.
    available: tuple[str, ...] = ()

    def names(self) -> tuple[str, ...]:
        return tuple(extractor.name for extractor in self.extractors)

    def by_name(self, name: str) -> Extractor | None:
        for extractor in self.extractors:
            if extractor.name == name:
                return extractor
        return None

    def for_probe(self, probe: FileProbe) -> tuple[Extractor, ...]:
        """Return the extractors worth trying, best first.

        Ordering is by how strongly the extractor matched, and ties are broken
        by position in `extractors` — earlier is preferred.  Position is
        therefore the *only* statement of preference in this class, which is
        why `build_registry` puts plugins ahead of the built-ins rather than
        appending them and compensating with a second rule here.  Two competing
        orderings would eventually contradict each other.
        """
        scored: list[tuple[int, int, Extractor]] = []
        for index, extractor in enumerate(self.extractors):
            score = _specificity(extractor, probe)
            if score > 0 or extractor.can_handle(probe):
                scored.append((-score, index, extractor))
        scored.sort(key=lambda entry: (entry[0], entry[1]))
        return tuple(extractor for _, _, extractor in scored)


def _specificity(extractor: Extractor, probe: FileProbe) -> int:
    """How strongly `extractor` claims `probe`, from two to zero.

    The extension only counts when the content could not be identified at all.
    A file whose bytes say `application/x-executable` while its name says
    `.pdf` is not a PDF by any reading, and handing it to a PDF parser spends a
    sandboxed subprocess on a file we already know the parser will reject —
    while doing exactly what someone who renamed a binary was hoping for.

    Requiring the sniff to be *unidentified* rather than merely *different* is
    what keeps the recovery case working: a PDF whose header is damaged sniffs
    as an unknown blob, and should still be offered to poppler, which is rather
    better at reading damaged PDFs than we are at recognising them.
    """
    if probe.media_type in extractor.media_types:
        return _BY_MEDIA_TYPE
    unidentified = probe.media_type == OCTET_STREAM
    if unidentified and probe.extension and probe.extension in extractor.extensions:
        return _BY_EXTENSION
    return 0


def builtin_extractors() -> tuple[Extractor, ...]:
    """The extractors that ship with ordo, in tie-breaking order.

    Order only decides between two extractors that matched equally well, which
    in practice means an extension match with no media-type match.  Plain text
    is last because it is the most willing to try: it claims a great many
    extensions, and should not take a file another extractor recognised.
    """
    return (
        PdfExtractor(),
        # After the PDF reader, never before it: a real text layer is exact
        # and costs milliseconds, where OCR is a guess that costs seconds.
        # This only ever sees what `pdftotext` gave up on.
        OcrExtractor(),
        OfficeExtractor(),
        ImageExtractor(),
        ArchiveExtractor(),
        PlainTextExtractor(),
    )


def discover_plugins(
    *,
    group: str = ENTRY_POINT_GROUP,
    load: bool,
) -> tuple[tuple[Extractor, ...], tuple[PluginLoadFailure, ...], tuple[str, ...]]:
    """Find third-party extractors, and import them only if `load` is set.

    Returns `(loaded, failures, seen)`.  With `load=False` the first two are
    empty and `seen` names what is installed — a metadata scan that executes
    nothing, which is what lets `doctor` report plugins without running them.
    """
    try:
        entry_points = list(metadata.entry_points(group=group))
    except Exception as exc:  # pragma: no cover — a broken installation
        return (), (PluginLoadFailure(group, "", f"{exc!r}"),), ()

    seen = tuple(sorted(point.name for point in entry_points))
    if not load:
        return (), (), seen

    reserved = {extractor.name for extractor in builtin_extractors()}
    loaded: list[Extractor] = []
    failures: list[PluginLoadFailure] = []

    for point in entry_points:
        distribution = getattr(getattr(point, "dist", None), "name", "") or ""
        try:
            # This runs third-party code.  Catching everything keeps one bad
            # plugin from taking the process down; it does not make the code
            # any less trusted than it was.
            candidate = point.load()
        except Exception as exc:
            failures.append(PluginLoadFailure(point.name, distribution, f"{exc!r}"))
            continue

        extractor, problem = _accept(candidate, reserved)
        if extractor is None:
            failures.append(PluginLoadFailure(point.name, distribution, problem))
            continue
        reserved.add(extractor.name)
        loaded.append(extractor)

    return tuple(loaded), tuple(failures), seen


def _accept(candidate: object, reserved: set[str]) -> tuple[Extractor | None, str]:
    """Check that a loaded object is usable, returning `(extractor, problem)`.

    An entry point may point at an instance or at something callable that
    produces one — a class, or a factory — and both forms are accepted so that
    a plugin author does not have to guess which we wanted.

    The order of the two checks below matters.  `isinstance` against a data
    protocol only asks whether the attributes exist, and they exist on a
    *class* too: `can_handle` is there as a function and `name` as a descriptor.
    So a class satisfies the protocol check while having a slot descriptor
    where its name should be.  Classes are therefore instantiated first, on the
    strength of being a type, rather than being asked whether they look like an
    extractor.  (`issubclass` would be the obvious alternative and is not
    permitted against a data protocol at all.)  Everything is then re-checked
    field by field, because passing the protocol check proves very little.
    """
    if isinstance(candidate, type) or (
        not isinstance(candidate, Extractor) and callable(candidate)
    ):
        try:
            candidate = candidate()
        except Exception as exc:
            # A plugin's constructor may raise anything at all.
            return None, f"calling it to get an extractor raised {exc!r}"

    if not isinstance(candidate, Extractor):
        return None, "it is not an extractor: no `can_handle` and `extract` pair"

    problem = _check_fields(candidate, reserved)
    return (None, problem) if problem else (candidate, "")


def _check_fields(candidate: Extractor, reserved: set[str]) -> str:
    """Return what is wrong with a candidate's declared fields, or `""`."""
    name = getattr(candidate, "name", None)
    if not isinstance(name, str) or not _NAME_PATTERN.match(name):
        return f"its name {name!r} is not 2 to 32 lowercase letters, digits, `-` or `_`"
    if name in reserved:
        return f"its name {name!r} is already taken"
    if not isinstance(getattr(candidate, "version", None), str):
        return "its version is not a string"

    for field in ("extensions", "media_types"):
        value = getattr(candidate, field, None)
        if not isinstance(value, (set, frozenset)) or not all(
            isinstance(item, str) for item in value
        ):
            return f"its {field} is not a set of strings"
    return ""


def build_registry(
    *,
    allow_plugins: bool = False,
    disabled: Sequence[str] = (),
) -> Registry:
    """Assemble the registry for one run.

    Deliberately not cached.  The scan takes milliseconds, and a cache at
    module level would leak one test's fake entry points into the next.
    """
    loaded, failures, seen = discover_plugins(load=allow_plugins)
    excluded = set(disabled)
    # Plugins first, because position in this tuple is what `for_probe` reads
    # as preference.  Installing a plugin is a deliberate act, so at equal
    # specificity it should win — which is the whole reason to install one.
    extractors = tuple(
        extractor
        for extractor in (*loaded, *builtin_extractors())
        if extractor.name not in excluded
    )
    return Registry(extractors=extractors, failures=failures, available=seen)
