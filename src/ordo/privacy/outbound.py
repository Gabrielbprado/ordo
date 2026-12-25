"""What a model is shown about one file, assembled in one place.

Two callers need the same answer.  The engine needs it to send, and
`ordo extract --redact` needs it to show a person what would be sent.  A second
way of working it out would be a second answer sooner or later, so there is one
function and both of them call it.
"""

from __future__ import annotations

from dataclasses import dataclass

from ordo.extract.base import ExtractedText
from ordo.extract.text import normalize_text
from ordo.privacy.redaction import PlaceholderKind, Redaction, Redactor

__all__ = ["Outbound", "one_clean_line", "prepare_outbound"]


@dataclass(frozen=True, slots=True)
class Outbound:
    """Exactly what a provider is shown about one file.

    A value rather than three loose arguments, because "what left the machine"
    is a thing a person asks about afterwards, and having it in one object is
    what lets the answer be assembled once and then reported.
    """

    name: str
    excerpt: str
    metadata: tuple[tuple[str, str], ...]
    redacted: bool
    counts: tuple[tuple[PlaceholderKind, int], ...] = ()

    @property
    def total(self) -> int:
        return sum(count for _, count in self.counts)

    @property
    def summary(self) -> str:
        """`"2 CPF, 1 EMAIL"`, or the empty string.  Never a value."""
        return ", ".join(f"{count} {kind}" for kind, count in self.counts)

    @property
    def note(self) -> str:
        """A parenthetical for `decision_detail`, or nothing.

        The count rides in a string that already exists rather than in a new
        journal column: `ordo explain` prints `decision_detail` already, and the
        cache does not store it, so there is nothing to migrate and nothing to
        interfere with.
        """
        return f" ({self.total} redacted: {self.summary})" if self.total else ""


def prepare_outbound(name: str, text: ExtractedText, redactor: Redactor | None) -> Outbound:
    """What the provider will be shown, redacted or not.

    All three channels go through it, not just the excerpt.  A filename
    carries a person's name and a document number often enough
    (`cpf-52998224725-2024.pdf`), and the metadata carries a PDF's author
    and a photograph's EXIF — redacting the body and forwarding those would
    be a control that looks complete and is not.

    The runner cleaned the excerpt already.  The other two are cleaned here,
    before any detector looks: an invisible character inside a number hides
    it from a pattern and from nobody else.
    """
    if redactor is None:
        return Outbound(name=name, excerpt=text.text, metadata=text.metadata, redacted=False)

    shown_name = redactor.redact(one_clean_line(name))
    excerpt = redactor.redact(text.text)
    metadata, metadata_counts = redactor.redact_pairs(
        [(key, one_clean_line(value)) for key, value in text.metadata]
    )
    combined = Redaction(text="", counts=shown_name.merge_counts(excerpt)).merge_counts(
        Redaction(text="", counts=metadata_counts)
    )
    return Outbound(
        name=shown_name.text,
        excerpt=excerpt.text,
        metadata=metadata,
        redacted=True,
        counts=combined,
    )


def one_clean_line(value: str) -> str:
    """`value` as the excerpt would be cleaned, on the one line a prompt gives it."""
    return normalize_text(value).replace("\n", " ")
