"""The contract between the people who write documents and the code that reads them.

A template is a function from a random number generator to one document, together with the
label that document carries.  Writers produce `Template` values; the checker, the corpus
builder and the scoring harness consume them, and every one of them asks for a document the
same way: `template.doc(seed)`.

Two things are deliberately not fields.

**A document has no media type of its own.**  It follows from the extension, so that a
`.docx` name can never travel with the type of a PDF: the classifier is shown both, and a
pair that disagrees is a fact no real download has.  `MEDIA_TYPES` is also the list of what
may be in the benchmark at all, because it holds only the formats whose text ordo reads.  An
`.epub` or a `.jpg` is routed by its name and never reaches a classifier, so a labelled
document wearing one would be measuring something ordo cannot do.

**A template has no seed.**  `doc` derives the generator from the template's id as well as
from the number it is given.  Seeding with the number alone would hand every template the
same stream, and the fifth document of every category would name the same person at the
same address: a resemblance between unrelated documents that exists only in the benchmark.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Final, Literal

__all__ = ["CATEGORIES", "MEDIA_TYPES", "TRIAGE", "Doc", "Lang", "Template"]

Lang = Literal["pt", "en"]

#: The seven categories decided by reading a document, as canonical slug to the slug the
#: Portuguese default taxonomy uses.  bench/TAXONOMY.md says what belongs in each.
CATEGORIES: Final[dict[str, str]] = {
    "receipts": "nf",
    "bills": "boletos",
    "statements": "extratos",
    "contracts": "contratos",
    "identity": "documentos",
    "manuals": "manuais",
    "reading": "leitura",
}

#: The label of a distractor: a document that fits none of the seven.  Filing one into a
#: category is the worst error the benchmark counts.
TRIAGE: Final = "triage"

_OOXML = "application/vnd.openxmlformats-officedocument"
_ODF = "application/vnd.oasis.opendocument"

#: Extension to media type, for the formats whose text ordo reads by content.  The values
#: are the ones `ordo.extract.probe` gives each extension; a test holds the two together.
MEDIA_TYPES: Final[dict[str, str]] = {
    "pdf": "application/pdf",
    "docx": f"{_OOXML}.wordprocessingml.document",
    "xlsx": f"{_OOXML}.spreadsheetml.sheet",
    "pptx": f"{_OOXML}.presentationml.presentation",
    "odt": f"{_ODF}.text",
    "ods": f"{_ODF}.spreadsheet",
    "odp": f"{_ODF}.presentation",
    "txt": "text/plain",
    "md": "text/plain",
    "html": "text/html",
    "csv": "text/csv",
}


@dataclass(frozen=True, slots=True)
class Doc:
    """One document, as ordo would meet it in a downloads folder."""

    #: What a text extractor hands over, BEFORE ordo normalizes and cuts it: the output of
    #: `pdftotext -layout` with its column padding, of OCR with its mistakes, or of the
    #: office reader with one paragraph or cell to a line.
    text: str
    #: The file's name in ~/Downloads, extension included.
    filename: str

    @property
    def media_type(self) -> str:
        """What the extension says the file is, or `""` when ordo does not read that format."""
        extension = PurePosixPath(self.filename).suffix.removeprefix(".").lower()
        return MEDIA_TYPES.get(extension, "")


@dataclass(frozen=True, slots=True, kw_only=True)
class Template:
    """A way of producing one kind of document, and the label it carries."""

    #: `lang/category/name`, such as `pt/bills/energy-bill`.  Unique across the corpus.
    id: str
    lang: Lang
    #: A key of `CATEGORIES`, or `TRIAGE` for a distractor.
    category: str
    #: The real-world document this stands for, in a few words an auditor can check a
    #: render against: "conta de energia de distribuidora, PDF digital".
    imitates: str
    #: Atypical, noisy, short, or confusable with another category, while still being
    #: unambiguous under bench/TAXONOMY.md.
    hard: bool
    #: Writes one document.  Everything that varies must come from the generator it is
    #: given: no global `random`, no clock, no iteration over a set.
    render: Callable[[random.Random], Doc]
    #: Kept for scoring alone.  Whoever tunes a classifier must not read the template or its
    #: renders, so these live in modules named `held_out_*` and nowhere else.
    held_out: bool = False

    def doc(self, seed: int) -> Doc:
        """The document this template yields for `seed`.  See the module docstring."""
        return self.render(random.Random(f"{self.id}#{seed}"))
