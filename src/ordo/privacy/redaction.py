"""Replacing personal data with typed placeholders, before text leaves.

The shape of the problem is that a pattern can only assert *form* and form is
not evidence.  Eleven digits is a CPF and also an invoice number; sixteen is a
card and also an order reference.  So every detector here is a pair — a bounded
pattern that proposes a span, and a function from `ordo.privacy.validators`
that accepts or rejects it — and a span is only redacted when both agree.  The
two detectors with no arithmetic available to them, e-mail and CEP, are
restricted by shape instead, and say so.

**Overlapping spans merge; they do not compete.**  The obvious design is to
resolve an overlap by picking a winner and dropping the loser, and it has a
failure mode that is quiet and bad: a short low-value span starting before a
long high-value one shadows it, and the tail of the long span is written out in
clear.  Merging cannot do that.  Two spans that touch become one placeholder
covering the union of both, labelled by whichever detector needed the strongest
evidence.  A JWT with an e-mail address inside it becomes one `[TOKEN]`, never
`[TOKEN][EMAIL]` and never a fragment of the token in the open.

**Placeholders are typed, and carry no index.**  `[CNPJ]` tells the classifier
the document cites a company registration, which is exactly the signal that
separates an invoice from a payslip, and it does that without disclosing which
company.  There is deliberately no `[CPF:1]`/`[CPF:2]` numbering: preserving
which occurrences are the same value is a re-identification aid, and the
classification task never needs it.

**What this does not do is names.**  There is no detector for "Ana Paula
Ribeiro", because catching it would need a lexicon, and a lexicon that is
missing a name fails silently — which is the worst property a privacy control
can have.  The boundary is stated here, in `PRIVACY.md`, and in the consent
panel, rather than implied by a list of things that happen to work.

Every pattern uses bounded repetition over character classes with no nested
quantifier, so catastrophic backtracking is structurally impossible rather than
merely unobserved.  A property test pins that, and the input has a four
thousand character ceiling above this anyway.
"""

from __future__ import annotations

import os.path
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from functools import cache
from itertools import pairwise
from typing import Literal, get_args

from ordo.extract.text import clean_text, truncate_text
from ordo.privacy.validators import (
    digits_of,
    is_assigned_ddd,
    is_valid_cnpj,
    is_valid_cpf,
    is_valid_iban,
    passes_luhn,
    shannon_entropy,
)

__all__ = [
    "DEFAULT_DETECTORS",
    "LOOK_AHEAD",
    "VALUE_LOOK_AHEAD",
    "Detector",
    "PlaceholderKind",
    "Redaction",
    "Redactor",
    "Span",
    "cut_between_identifiers",
    "cut_value",
    "end_between_identifiers",
    "find_spans",
    "placeholder_for",
    "resolve_spans",
]

#: What a placeholder can say.  A closed set, because it is rendered into a
#: prompt and read back by a person deciding whether to trust this.
PlaceholderKind = Literal[
    "CPF",
    "CNPJ",
    "CARD",
    "IBAN",
    "PHONE",
    "EMAIL",
    "CEP",
    "PIX",
    "TOKEN",
]

#: Priorities, used only to label a merged span.  The order is by how much
#: evidence a detector had to find, not by how sensitive the data is.
#:
#: `CNPJ` sits above `CARD` deliberately: a fourteen-digit number can satisfy
#: both mod 11 and Luhn, and in the documents ordo actually reads it is a
#: company registration far more often than a card.  Two mod-11 check digits
#: are stronger evidence than one Luhn digit either way.
_PRIORITY: dict[PlaceholderKind, int] = {
    "TOKEN": 90,
    "PIX": 80,
    "IBAN": 70,
    "CNPJ": 65,
    "CARD": 60,
    "CPF": 55,
    "EMAIL": 30,
    "PHONE": 20,
    "CEP": 10,
}

#: How far back a detector may look for the word that licenses it.  Long enough
#: to cross a label and its punctuation ("Chave PIX aleatória: ..."), short
#: enough that a mention two sentences ago does not count.
_ANCHOR_WINDOW = 48

#: The longest thing a detector can match, a JWT with every part at its limit.
_LONGEST_MATCH = 3100

#: How much to read past a cut, in bytes or characters, to see what the cut goes
#: through.  The longest match still fits at four bytes per character.
LOOK_AHEAD = 4 * _LONGEST_MATCH

#: The same for one short value, of which a file may have hundreds.  A run that
#: goes on for longer than this is taken for an identifier without a look.
VALUE_LOOK_AHEAD = 400

#: What a text that stops too early may end with and still be the start of an
#: identifier: a run without spaces, or groups of digits and capitals with one
#: space between them, as a card or an IBAN is written.  After those there may be
#: half a character, which was read as U+FFFD.
_OPEN_RUN = re.compile(rf"\S{{1,{_LONGEST_MATCH}}}\Z")
_OPEN_GROUPS = re.compile(r"(?:[A-Z\d().+/-]|\s(?!\s)){1,72}\ufffd?\Z")

#: Put back where `clean_text` deleted something, so that it finds the seam again.
_SEAM_MARK = "\u200b"

#: Makes no difference to `clean_text`, except to how long it takes.
_LONG_BLANK = re.compile(r"(?<=  ) +|(?<=\n\n)\n+")

#: Six more groups of four digits before four that could be a card, or seven after
#: them: a table, or the access key of an invoice, which has eleven.  Two cards on
#: one line, each with four digits after it, have fewer: five before the second and
#: six after the first.  The six matter after an Amex or a Diners, where no other
#: pattern stops at the end of the card.
_CROWD_BEFORE = r"(?<!(?:\d{4}[ \u00a0-]){6})"
_CROWD_AFTER = r"(?!(?:[ \u00a0-]\d{4}){7})"

#: What a pattern asks of what comes after it, and of what comes before it.
_BORDER_AFTER = re.compile(rf"{re.escape(_CROWD_AFTER)}|\(\?!(?:\\d|\[[^\]]*\])\)")
_BORDER_BEFORE = re.compile(rf"{re.escape(_CROWD_BEFORE)}|\(\?<!(?:\\d|\[[^\]]*\])\)")

#: Separators tolerated *inside* an identifier, as a character class fragment.
#: U+00A0 is here for the same reason it is in the validators: `pdftotext`
#: emits it between digit groups.
_SEP = r"[.\-/\s\u00a0]?"

#: What a name or a domain is written with, as a character class fragment: ASCII,
#: then the Latin, Greek and Cyrillic letters, with the combining marks between
#: them.  File names and metadata may hold an accent as a mark of its own.
_LETTER = r"A-Za-z0-9\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u052f\u1e00-\u1fff"

#: Below this, a long alphanumeric run is a word, a path or an identifier
#: somebody chose.  Above it, nobody typed it by hand.
_SECRET_ENTROPY = 3.5

_HEX = re.compile(r"\A[0-9a-fA-F]+\Z")
_SECRET_ANCHOR = re.compile(r"(?i:api|bearer|chave|key|secret|senha|token)")
_PIX_ANCHOR = re.compile(r"(?i:pix)")


#: Which countries write an IBAN of each length, from the ISO 13616 register.  An
#: IBAN of a country that is missing here is only found with nothing but spaces
#: and small letters after it.
_IBAN_COUNTRIES = {
    15: "NO",
    16: "BE",
    18: "DK FI FK FO GL NL SD",
    19: "MK SI",
    20: "AT BA EE KZ LT LU MN XK",
    21: "CH HR LI LV",
    22: "BG BH CR DE GB GE IE ME RS VA",
    23: "AE GI IL IQ OM SO TL",
    24: "AD CZ ES MD PK RO SA SE SK TN VG",
    25: "LY PT ST",
    26: "IS TR",
    27: "BI DJ FR GR IT MC MR SM",
    28: "AL AZ BY CY DO GT HN HU LB NI PL SV",
    29: "BR EG PS QA UA",
    30: "JO KW MU YE",
    31: "MT SC",
    32: "LC",
    33: "RU",
}


@dataclass(frozen=True, slots=True)
class Span:
    """A half-open range of `text` that must not be shown, and what it is."""

    start: int
    end: int
    kind: PlaceholderKind

    @property
    def priority(self) -> int:
        return _PRIORITY[self.kind]

    @property
    def length(self) -> int:
        return self.end - self.start


@dataclass(frozen=True, slots=True)
class Detector:
    """One pattern, and the arithmetic that decides whether it meant anything.

    `verify` receives the matched text alone; `anchor` is matched against the
    window of text immediately before the span.  A detector with neither is
    claiming its shape is sufficient on its own, which only e-mail and the
    prefixed secret formats get to claim.

    A pattern may put the span in a group inside a lookahead.  Its proposals
    can then overlap, so a run of words that merely has the right shape cannot
    use up the first characters of the identifier that follows it.

    `reach` is how long the pattern's longest match can be, and `least` its
    shortest.  Only a match that ends or starts at a seam needs them, so `reach`
    is zero for a pattern that asks nothing of the next character that its own
    class would not have taken.  A text may have a seam after every character,
    and then the distance between the two is what the search costs.
    """

    name: str
    kind: PlaceholderKind
    pattern: re.Pattern[str]
    verify: Callable[[str], bool] | None = None
    anchor: re.Pattern[str] | None = None
    reach: int = 40
    least: int = 1


@dataclass(frozen=True, slots=True)
class Redaction:
    """Text with every accepted span replaced, and a tally of what went."""

    text: str
    counts: tuple[tuple[PlaceholderKind, int], ...] = ()

    @property
    def total(self) -> int:
        return sum(count for _, count in self.counts)

    def merge_counts(self, other: Redaction) -> tuple[tuple[PlaceholderKind, int], ...]:
        """The two tallies added together, for reporting over several fields."""
        return _tally([kind for kind, count in (*self.counts, *other.counts) for _ in range(count)])

    def summary(self) -> str:
        """`"2 CPF, 1 EMAIL"`, or the empty string.  Never a value."""
        return ", ".join(f"{count} {kind}" for kind, count in self.counts)


def placeholder_for(kind: PlaceholderKind) -> str:
    """The literal text a redacted span is replaced by."""
    return f"[{kind}]"


def _cpf_pattern() -> re.Pattern[str]:
    return re.compile(rf"(?<!\d)\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{2}}(?!\d)")


def _cnpj_pattern() -> re.Pattern[str]:
    """Proposals overlap: a number of twelve digits and the start of a CNPJ after
    it have the shape as well.
    """
    return re.compile(
        rf"(?<!\d)(?=(\d{{2}}{_SEP}\d{{3}}{_SEP}\d{{3}}{_SEP}\d{{4}}{_SEP}\d{{2}}(?!\d)))"
    )


def _card_pattern(*layouts: tuple[str, tuple[int, ...]]) -> re.Pattern[str]:
    """Cards written as they are printed, each layout a first digits and group sizes.

    The spaces and hyphens between the groups may be left out.  A line break may
    not stand there: a column of numbers has one after every number.
    """
    written = "|".join(
        rf"(?={prefix})" + r"[ \u00a0-]?".join(rf"\d{{{size}}}" for size in sizes)
        for prefix, sizes in layouts
    )
    return re.compile(rf"(?<!\d){_CROWD_BEFORE}(?=((?:{written})(?!\d){_CROWD_AFTER}))")


def _iban_pattern() -> re.Pattern[str]:
    """IBANs of the length their country gives them, whatever is written after.

    A small letter right next to one, or a digit before it, cannot be a part of
    it, so neither hides it.
    """
    written = "|".join(
        rf"(?:{countries.replace(' ', '|')})\d{{2}}(?:\s?[A-Z0-9]){{{length - 4}}}"
        for length, countries in _IBAN_COUNTRIES.items()
    )
    return re.compile(rf"(?<![A-Z])(?=((?:{written})(?![A-Z0-9])))")


def _lettered_cnpj_pattern(
    character: str, *, dot: str, slash: str, dash: str, after: str
) -> re.Pattern[str]:
    """A CNPJ that may hold letters, drawn from the class `character`.

    A letter or digit right before it means the run is part of a longer code,
    except for the label itself, which some PDFs glue to the number.
    """
    return re.compile(
        r"(?:(?<![A-Za-z0-9])|(?<=[Cc][Nn][Pp][Jj]))"
        rf"(?=({character}{{2}}{dot}{character}{{3}}{dot}{character}{{3}}"
        rf"{slash}{character}{{4}}{dash}[0-9]{{2}}){after})"
    )


# The verifiers that are not simply a validator live here, above the
# table rather than below it with the other private helpers: the table
# names them at import time.  Wrapping them in lambdas to keep the usual
# ordering would be arranging the code to hide a dependency it has.
def _is_lettered_cnpj(matched: str) -> bool:
    """A CNPJ with at least one letter.  All digits is the `cnpj` detector's."""
    return digits_of(matched) is None and is_valid_cnpj(matched)


def _is_brazilian_phone(matched: str) -> bool:
    """Ten or eleven national digits, behind an area code that exists."""
    digits = re.sub(r"\D", "", matched).removeprefix("55")
    if len(digits) not in (10, 11):
        return False
    if len(set(digits)) == 1:
        return False
    # An eleven-digit national number is a mobile, and every mobile gained a
    # leading 9.  Without it the number is a landline and has ten.
    if len(digits) == 11 and digits[2] != "9":  # noqa: PLR2004 — the ninth-digit rule
        return False
    return is_assigned_ddd(digits[:2])


def _looks_random(matched: str) -> bool:
    """A long run with no structure, which is what a secret looks like."""
    body = matched.rstrip("=")
    if _HEX.match(body):
        # Handled by `token-hex`, which demands a word in front of it.
        return False
    return shannon_entropy(body) >= _SECRET_ENTROPY


#: The detectors, in no significant order — `resolve_spans` makes the result
#: independent of which one ran first, and a property test holds it to that.
DEFAULT_DETECTORS: tuple[Detector, ...] = (
    Detector(
        name="cpf",
        kind="CPF",
        pattern=_cpf_pattern(),
        verify=is_valid_cpf,
        reach=14,
        least=11,
    ),
    Detector(
        name="cnpj",
        kind="CNPJ",
        pattern=_cnpj_pattern(),
        verify=is_valid_cnpj,
        reach=18,
        least=14,
    ),
    # Three ways to write a CNPJ with letters.  About one code in a hundred has
    # check digits that agree by chance, which is cheap for codes of this exact
    # length and not for prose: "de uma vez para 10" has the shape as well.  So
    # loose spacing counts only in capitals, the way the number is issued.
    Detector(
        name="cnpj-letters-punctuated",
        kind="CNPJ",
        # A file name cannot hold the slash, so another mark may stand there.
        pattern=_lettered_cnpj_pattern(
            "[A-Za-z0-9]", dot=r"\.", slash=r"[/.\-]", dash="-", after=r"(?!\d)"
        ),
        verify=_is_lettered_cnpj,
        reach=18,
        least=18,
    ),
    Detector(
        name="cnpj-letters-bare",
        kind="CNPJ",
        pattern=_lettered_cnpj_pattern(
            "[A-Za-z0-9]", dot="", slash="", dash="", after=r"(?![A-Za-z0-9])"
        ),
        verify=_is_lettered_cnpj,
        reach=14,
        least=14,
    ),
    Detector(
        name="cnpj-letters-spaced",
        kind="CNPJ",
        pattern=_lettered_cnpj_pattern(
            "[A-Z0-9]", dot=_SEP, slash=_SEP, dash=_SEP, after=r"(?![A-Za-z0-9])"
        ),
        verify=_is_lettered_cnpj,
        reach=18,
        least=14,
    ),
    Detector(
        name="card",
        kind="CARD",
        pattern=re.compile(r"(?<!\d)\d(?:[\s\u00a0-]?\d){12,18}(?!\d)"),
        verify=passes_luhn,
        reach=37,
        least=13,
    ),
    # The one above takes every digit it can reach, the expiry date or the order
    # number beside a card among them, and then the arithmetic does not agree.
    # These stop where a card stops.  Next to other numbers the arithmetic alone
    # is weak, one in ten agrees by chance, so they also ask for the first digits
    # an issuer uses.
    Detector(
        name="card-beside-numbers",
        kind="CARD",
        pattern=_card_pattern(
            (r"[4-6]|35|2[2-7]", (4, 4, 4, 4)),
            (r"3[47]", (4, 6, 5)),
            (r"3(?:0[0-5]|[689])", (4, 6, 4)),
        ),
        verify=passes_luhn,
        reach=19,
        least=14,
    ),
    Detector(
        name="card-beside-numbers-long",
        kind="CARD",
        pattern=_card_pattern((r"[46]", (4, 4, 4, 4, 3))),
        verify=passes_luhn,
        reach=23,
        least=19,
    ),
    Detector(
        name="iban",
        kind="IBAN",
        pattern=re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?:\s?[A-Z0-9]){11,30}(?![A-Za-z0-9])"),
        verify=is_valid_iban,
        reach=64,
        least=15,
    ),
    Detector(
        name="iban-beside-capitals",
        kind="IBAN",
        pattern=_iban_pattern(),
        verify=is_valid_iban,
        reach=62,
        least=15,
    ),
    Detector(
        name="phone",
        kind="PHONE",
        # +55 and the parentheses are optional, and the ninth digit is what
        # separates a mobile from a landline rather than a different format.
        pattern=re.compile(
            r"(?<!\d)(?:\+\s?55[\s-]?)?\(?\d{2}\)?[\s\u00a0-]?9?\d{4}[\s\u00a0-]?\d{4}(?!\d)"
        ),
        verify=_is_brazilian_phone,
        reach=20,
        least=10,
    ),
    Detector(
        name="email",
        kind="EMAIL",
        # No checksum exists, so shape is the whole test.  It is a narrow shape.
        # An apostrophe counts only between letters, so quotes stay outside.
        # Nothing is asked of what comes before: a dotted line that runs into
        # the address would make the name too long, and nothing would match.
        pattern=re.compile(
            rf"(?:[{_LETTER}._%+-]|(?<=[{_LETTER}])['\u2019](?=[{_LETTER}])){{1,64}}"
            rf"@[{_LETTER}-]{{1,63}}(?:\.[{_LETTER}-]{{1,63}}){{1,4}}"
        ),
        reach=0,
    ),
    Detector(
        name="address-credentials",
        kind="TOKEN",
        # The user name and password of an address.  Next to a server name with
        # a dot in it they look like an e-mail; `https://key@intranet` does not.
        pattern=re.compile(r"(?<=://)(?!\[[A-Z]+\]@)[^\s/?#<>\"]{1,1024}(?=@)"),
        reach=0,
    ),
    Detector(
        name="cep",
        kind="CEP",
        # Hyphenated only.  A bare eight-digit run is a CEP exactly as often as
        # it is a product code, and redacting every one of them would take more
        # meaning out of an invoice than the postcode puts in.
        pattern=re.compile(r"(?<!\d)\d{5}-\d{3}(?!\d)"),
        reach=9,
        least=9,
    ),
    Detector(
        name="pix-random",
        kind="PIX",
        # A PIX key that *is* a CPF, an e-mail or a phone is redacted as that,
        # because that is what it is.  The random key is the only form with no
        # detector of its own, and a bare UUID is far more often a document id,
        # so it needs the word nearby before it counts.
        pattern=re.compile(
            r"(?<![0-9a-fA-F-])[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
            r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}(?![0-9a-fA-F-])"
        ),
        anchor=_PIX_ANCHOR,
        reach=36,
        least=36,
    ),
    Detector(
        name="token-prefixed",
        kind="TOKEN",
        # These prefixes are issued, not chosen, so the shape is conclusive.
        pattern=re.compile(
            r"(?<![A-Za-z0-9_-])(?:"
            r"sk-[A-Za-z0-9_-]{16,96}"
            r"|gh[pousr]_[A-Za-z0-9]{16,96}"
            r"|github_pat_[A-Za-z0-9_]{20,96}"
            r"|AKIA[A-Z0-9]{16}"
            r"|xox[baprs]-[A-Za-z0-9-]{10,120}"
            r")(?![A-Za-z0-9_-])"
        ),
        reach=125,
        least=15,
    ),
    Detector(
        name="token-jwt",
        kind="TOKEN",
        pattern=re.compile(
            r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,1024}"
            r"\.[A-Za-z0-9_-]{8,1024}\.[A-Za-z0-9_=-]{5,1024}(?![A-Za-z0-9_-])"
        ),
        least=26,
    ),
    Detector(
        name="token-entropy",
        kind="TOKEN",
        # The hyphen is deliberately not in the class.  With it, this matches a
        # bare UUID, which is a document identifier far more often than a
        # secret — and it would also take the `[PIX]` label off an anchored PIX
        # key by merging over it.  Hyphenated secrets have issued prefixes and
        # are caught above.
        pattern=re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_]{32,256}+={0,2}(?![A-Za-z0-9+/_-])"),
        verify=_looks_random,
        reach=258,
        least=32,
    ),
    Detector(
        name="token-hex",
        kind="TOKEN",
        # Hex is excluded from the entropy detector so that a SHA-256 digest in
        # a README survives — including the ones ordo writes itself. With the
        # word "key" or "senha" in front of it, it is not a digest any more.
        pattern=re.compile(r"(?<![A-Za-z0-9])[0-9a-fA-F]{32,128}+(?![A-Za-z0-9])"),
        anchor=_SECRET_ANCHOR,
        reach=128,
        least=32,
    ),
)


@dataclass(frozen=True, slots=True)
class Redactor:
    """The detectors to run, and the text they are allowed to rewrite.

    A value rather than a function so that the engine can hold "redaction is in
    force" as a thing that either exists or does not, instead of a boolean it
    might forget to consult.
    """

    detectors: tuple[Detector, ...] = field(default=DEFAULT_DETECTORS)

    def redact(self, text: str, seams: Sequence[int] = ()) -> Redaction:
        """Replace every accepted span in `text` with its placeholder."""
        spans = resolve_spans(find_spans(text, self.detectors, seams))
        if not spans:
            return Redaction(text=text)

        parts: list[str] = []
        cursor = 0
        for span in spans:
            parts.append(text[cursor : span.start])
            parts.append(placeholder_for(span.kind))
            cursor = span.end
        parts.append(text[cursor:])
        return Redaction(text="".join(parts), counts=_tally([span.kind for span in spans]))

    def redact_line(self, value: str) -> Redaction:
        """Clean `value` as an excerpt is cleaned, put it on one line, redact it.

        For what no extractor cleaned: a file name, a metadata value, a field
        of the journal.  An invisible character inside a number hides it from a
        pattern and from nobody else, so it goes before any detector looks.
        """
        text, seams = clean_text(value)
        return self.redact(text.replace("\n", " "), seams)

    def redact_pairs(
        self, pairs: Sequence[tuple[str, str]]
    ) -> tuple[tuple[tuple[str, str], ...], tuple[tuple[PlaceholderKind, int], ...]]:
        """Redact the values of key/value metadata, keeping the keys.

        The keys are labels an extractor chose — `author`, `DateTimeOriginal` —
        and carry nothing about the person.  The values are a PDF's author
        field and a photograph's camera, and go through exactly what the
        excerpt goes through, cleaning included.
        """
        redacted: list[tuple[str, str]] = []
        kinds: list[PlaceholderKind] = []
        for key, value in pairs:
            result = self.redact_line(value)
            redacted.append((key, result.text))
            kinds.extend(kind for kind, count in result.counts for _ in range(count))
        return tuple(redacted), _tally(kinds)


def find_spans(
    text: str,
    detectors: Iterable[Detector] = DEFAULT_DETECTORS,
    seams: Sequence[int] = (),
) -> tuple[Span, ...]:
    """Every span every detector proposes and its verifier accepts.

    `seams` are the places where `clean_text` deleted something.  An identifier
    may run across one, and it may also start or end there, whatever character
    the deletion put next to it.

    Overlaps are expected and are not resolved here.  Order of the result
    follows the order of `detectors`, which `resolve_spans` then discards.
    """
    glued = [seam for seam in seams if 0 < seam < len(text) and not text[seam - 1].isspace()]
    return tuple(
        Span(start, end, kind=detector.kind)
        for detector in detectors
        if detector.anchor is None or detector.anchor.search(text) is not None
        for start, end in (
            *_between_borders(text, detector),
            *_ending_at_a_seam(text, detector, glued),
            *_starting_at_a_seam(text, detector, glued),
        )
    )


def _between_borders(
    text: str, detector: Detector, start: int = 0, end: int | None = None
) -> Iterator[tuple[int, int]]:
    """What the detector accepts in `text` as it is written."""
    whole = detector.pattern.groups
    for match in detector.pattern.finditer(text, start, len(text) if end is None else end):
        span = match.span(whole)
        if _accepted(detector, text, *span):
            yield span


def _ending_at_a_seam(
    text: str, detector: Detector, seams: Sequence[int]
) -> Iterator[tuple[int, int]]:
    """What it accepts when the text is taken to stop at a seam.

    The first one accepted is enough: the later ones are inside it.
    """
    if not detector.reach:
        return
    whole = detector.pattern.groups
    candidates = _without_borders(detector.pattern, before=False)
    nearest = -1
    for seam in seams:
        start = max(0, seam - detector.reach)
        if nearest < start:
            candidate = candidates.search(text, start)
            if candidate is None:
                return
            nearest = candidate.start()
        start = nearest
        while start <= seam - detector.least:
            match = detector.pattern.search(text, start, seam)
            if match is None:
                break
            span = match.span(whole)
            if span[1] == seam and _accepted(detector, text, *span):
                yield span
                break
            start = span[0] + 1


def _starting_at_a_seam(
    text: str, detector: Detector, seams: Sequence[int]
) -> Iterator[tuple[int, int]]:
    """What it accepts when the text is taken to begin at a seam.

    It may end at a border or at a later seam.  The farthest end comes first,
    and the first one accepted is enough: the others are inside it.  A token has
    no check digits that a shorter piece could satisfy, so the first match is
    the only one worth asking about.
    """
    whole = detector.pattern.groups
    candidates = _without_borders(detector.pattern, before=True)
    nearest = farthest = -1
    for index, seam in enumerate(seams):
        if nearest < seam:
            candidate = candidates.search(text, seam)
            if candidate is None:
                return
            nearest, farthest = candidate.start(), candidate.end(whole)
        if nearest > seam:
            continue
        # One character more than a match can need, to see what comes after it.
        tail = text[seam : seam + _LONGEST_MATCH + 1]
        first = bisect_left(seams, seam + detector.least, index + 1)
        last = bisect_right(seams, min(farthest, seam + detector.reach), first)
        for later in range(last, first - 1, -1):
            end = len(tail) if later == last else seams[later] - seam
            match = detector.pattern.match(tail, 0, end)
            if match is None:
                continue
            accepted = _accepted(detector, text, seam, seam + match.end(whole))
            if accepted:
                yield seam, seam + match.end(whole)
            if accepted or detector.kind == "TOKEN":
                break


@cache
def _without_borders(pattern: re.Pattern[str], *, before: bool) -> re.Pattern[str]:
    """`pattern`, whatever character comes next, and `before` it too if asked.

    Where this finds nothing, `pattern` finds nothing wherever the text is taken
    to stop.  Every pattern takes as much as it can, so what this finds is also
    as long as anything `pattern` can find from the same place.
    """
    loose = _BORDER_AFTER.sub("", pattern.pattern)
    return re.compile(_BORDER_BEFORE.sub("", loose) if before else loose, pattern.flags)


def _accepted(detector: Detector, text: str, start: int, end: int) -> bool:
    """Whether the arithmetic and the word in front agree with the pattern."""
    if detector.verify is not None and not detector.verify(text[start:end]):
        return False
    if detector.anchor is None:
        return True
    return detector.anchor.search(text[max(0, start - _ANCHOR_WINDOW) : start]) is not None


def resolve_spans(spans: Iterable[Span]) -> tuple[Span, ...]:
    """Merge overlapping spans into disjoint ones, sorted by position.

    The result covers every character any input span covered — that is the
    property that makes partial exposure impossible — and each merged span is
    labelled by the highest-priority kind among those that produced it, with a
    longer span breaking a tie between equals.

    Touching-but-not-overlapping spans stay separate: two adjacent identifiers
    are two facts about the document, and collapsing them would lose one.
    """
    ordered = sorted(spans, key=lambda span: (span.start, -span.end))
    merged: list[Span] = []
    for span in ordered:
        if merged and span.start < merged[-1].end:
            previous = merged[-1]
            merged[-1] = Span(
                start=previous.start,
                end=max(previous.end, span.end),
                kind=_stronger(previous, span),
            )
            continue
        merged.append(span)
    return tuple(merged)


def cut_between_identifiers(
    text: str, *, max_chars: int, seams: Sequence[int] = ()
) -> tuple[str, bool]:
    """`truncate_text`, but never through an identifier.

    Half a card number is still half a card number, and no detector knows it
    any more.  So the text past the ceiling is asked whether something runs
    across the cut, and if so the cut moves back to where that starts.
    """
    cut, truncated = truncate_text(text, max_chars=max_chars)
    if not truncated:
        return cut, False
    near = [seam for seam in seams if abs(seam - max_chars) <= _LONGEST_MATCH]
    window = text[: max_chars + _LONGEST_MATCH]
    for span in resolve_spans(find_spans(window, seams=near)):
        if span.start < len(cut) < span.end:
            return cut[: span.start].rstrip(), True
    return cut, True


def cut_value(value: str, *, max_chars: int) -> str:
    """`value[:max_chars]`, but never through an identifier.

    For one value that nobody cleaned yet: a member name, a document property.
    """
    if len(value) <= max_chars:
        return value
    ahead = value[: max_chars + VALUE_LOOK_AHEAD]
    return end_between_identifiers(
        value[:max_chars], ahead, max_chars=max_chars, unfinished=len(ahead) < len(value)
    )


def end_between_identifiers(head: str, ahead: str, *, max_chars: int, unfinished: bool) -> str:
    """`head`, or less of it if it stops inside an identifier.

    For a cut that has to be made before the text is cleaned.  `ahead` is the
    text from its beginning to some way past the cut.  It only helps to see what
    the cut goes through, and nothing from past the cut is returned.

    `unfinished` says that `ahead` was cut too.  What runs from the cut to the
    very end of it cannot be judged then, and counts as an identifier.

    Of a `head` that `max_chars` will cut again well before its end, the end does
    not matter, and it is returned as it is.
    """
    enough = max_chars + _LONGEST_MATCH
    if len(clean_text(head[: 2 * enough])[0]) > enough:
        return head
    shown = clean_text(_LONG_BLANK.sub("", head))[0]
    if len(shown) > enough:
        return head

    text, seams = clean_text(_LONG_BLANK.sub("", ahead))
    # Shorter than `shown` if the cut went through a tag or an entity.  One
    # character of difference is a letter that lost its accent to the cut.
    end = kept = len(os.path.commonprefix([shown, text]))
    if unfinished:
        kept = min([kept, *(run.start() for run in _open_ends(text))])
    near = [seam for seam in seams if abs(seam - end) <= _LONGEST_MATCH]
    if len(near) > max_chars // 2:
        # Nobody writes like that, and to try every pair of them is slow.
        kept = min([kept, *(run.start() for run in _open_ends(text[:end]))])
        near = []
    for span in resolve_spans(find_spans(text[: end + _LONGEST_MATCH], seams=near)):
        if span.start < kept < span.end:
            kept = span.start
    if kept == end and len(shown) - end <= 1:
        return head

    borders = [0, *(seam for seam in seams if 0 < seam < kept), kept]
    return _SEAM_MARK.join(text[start:stop] for start, stop in pairwise(borders)).rstrip()


def _open_ends(text: str) -> Iterator[re.Match[str]]:
    """The runs at the end of `text` that may go on where it stops."""
    for pattern, reach in ((_OPEN_RUN, _LONGEST_MATCH), (_OPEN_GROUPS, 73)):
        found = pattern.search(text, max(0, len(text) - reach))
        if found is not None:
            yield found


def _stronger(left: Span, right: Span) -> PlaceholderKind:
    """Which of two overlapping spans gets to name the merged one."""
    if left.priority != right.priority:
        return left.kind if left.priority > right.priority else right.kind
    return left.kind if left.length >= right.length else right.kind


def _tally(kinds: Sequence[PlaceholderKind]) -> tuple[tuple[PlaceholderKind, int], ...]:
    """Counts per kind, ordered by the declared vocabulary for stable output."""
    counted = Counter(kinds)
    order: tuple[PlaceholderKind, ...] = get_args(PlaceholderKind)
    return tuple((kind, counted[kind]) for kind in order if counted[kind])
