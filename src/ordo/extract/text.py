"""Decoding, cleaning and cutting text.

Everything an extractor produces passes through here on its way out, and the
reason is that the destination is hostile in two directions at once.  The text
goes into a terminal, where escape sequences and bidirectional overrides
render; and it goes into a model's prompt, where the same characters are an
injection vector.  A document whose text reads as one thing visually and is
another thing lexically is the Trojan Source problem, and it costs nothing to
make it impossible here rather than reason about it at every consumer.

The decode ladder is ordered rather than statistical.  There is no `chardet`
and no `charset-normalizer`: those are guessers with a real attack surface, and
for the population of files this actually sees — overwhelmingly UTF-8, with
occasional CP1252 legacy — an ordered ladder is smaller and more predictable.
Guessing wrong costs a few mangled accents inside a four-thousand-character
excerpt, not data.

`strip_tags` is here rather than in the office extractor because the plain-text
extractor needs it too, and because it is the piece that lets office documents
be read with no XML parser at all.
"""

from __future__ import annotations

import re
import unicodedata
from itertools import groupby

__all__ = [
    "clean_text",
    "decode_text",
    "normalize_text",
    "strip_tags",
    "truncate_text",
]

#: BOM to codec.  The longer marks come first: `\xff\xfe` is a prefix of
#: `\xff\xfe\x00\x00`, so testing UTF-16 first would decode UTF-32 as UTF-16.
_BOM_CODECS: tuple[tuple[bytes, str], ...] = (
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)

#: What separates "UTF-8 with a few corrupt bytes" from "not UTF-8 at all".
#:
#: The two cases differ in shape, and the ratio is what tells them apart.  A
#: UTF-8 document that picked up damage has a handful of bad bytes across its
#: whole length — well under one percent.  A CP1252 document has one wherever
#: an accent falls, which in Portuguese is every few words, around five
#: percent.  Accepting the first as UTF-8 keeps the rest of its text intact;
#: refusing the second is what sends it down to the encoding that actually
#: reads it, rather than handing back a field of question marks.
_REPLACEMENT_TOLERANCE = 0.01
_REPLACEMENT = "\ufffd"

#: Below this many characters the ratio is noise — a single bad byte in one
#: short line already exceeds any threshold — so the ladder simply continues.
_MIN_SAMPLE_FOR_TOLERANCE = 200

#: Control characters that survive normalization.  Everything else in C0, and
#: all of C1, goes: a form feed in an excerpt is noise, and an ESC is the first
#: byte of a terminal escape sequence.
_KEEP = frozenset({"\t", "\n"})

#: Unicode general categories deleted outright.
#:
#: `Cc` is the control characters.  `Cf` is the format characters, and it is
#: the one that matters: it holds every bidirectional override and isolate —
#: the Trojan Source set, which makes text render in an order other than the
#: one it is stored in — along with the zero-width characters, which are how a
#: word is split so that a filter misses it while a reader sees it whole.  Both
#: tricks target a human reading a terminal and a model reading a prompt, and
#: this excerpt is fed to both.
#:
#: Deleting the whole category rather than listing its dangerous members is
#: deliberate.  A list has to be maintained against a moving standard, and what
#: the broader rule costs in the meantime — a soft hyphen, an emoji joiner — is
#: by definition invisible in an excerpt.
_DELETED_CATEGORIES = frozenset({"Cc", "Cf", "Co", "Cs"})

#: What else a renderer shows nothing for: every character Unicode lists as
#: `Default_Ignorable_Code_Point`, as first and last code point.  The variation
#: selectors, the Hangul fillers and the grapheme joiner are marks and letters
#: by category, so the rule above does not reach them, and they split a word
#: just as well.  This one has to be a list: `unicodedata` does not carry the
#: property.  It is copied whole from `DerivedCoreProperties.txt` of Unicode 18,
#: and it holds code points reserved for characters that do not exist yet.
_IGNORABLE = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)
_IGNORABLE_CHARACTERS = re.compile(
    "[" + "".join(f"{chr(first)}-{chr(last)}" for first, last in _IGNORABLE) + "]+"
)

#: U+2028 and U+2029 are the Unicode line and paragraph separators: real
#: line breaks that are not `\n`, so they are translated rather than deleted.  They
#: are written as escapes on purpose: a module about characters that are invisible
#: on screen has no business containing any.
_LINE_BREAKS = re.compile("\r\n|\r|\f|\v|\u2028|\u2029")

#: Stands where something was deleted, while the rest of the cleaning runs.  NUL
#: is deleted itself, so it cannot come from the text.
_GAP = "\x00"
#: Gaps that nobody needs to know about.  What can be glued by a deletion is an
#: ASCII character or a digit; before anything else the mark would only be in
#: the way, because an accent has to meet its letter and spaces their run.
_IDLE_GAP = re.compile(r"(?<!\x00)\x00++(?![!-~\d])")
_GAPS = re.compile(r"\x00+")
_HORIZONTAL_RUN = re.compile(r"[ \t]{2,}")
_BLANK_RUN = re.compile(r"\n{3,}")
_TRAILING = re.compile(r"[ \t]+$", re.MULTILINE)
#: Where a run of combining marks too long for any language may be: they are
#: never word characters.  Putting such a run in order is quadratic inside
#: `unicodedata`, so it is sorted beforehand.
_LONG_MARKS = re.compile(r"[^\w\s\x00-\x7f]{32,}")

#: Markup removal.  Each of these scans as far as its closing mark, so an opening
#: one without it costs a scan of all that follows.  A document can hold a
#: million of those: hence `_sub_closed` and `_drop_elements`.
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_PROCESSING = re.compile(r"<\?.*?\?>", re.DOTALL)
_DECLARATION = re.compile(r"<![^>]*>")
#: Elements whose *contents* go too, rather than just their tags.  `script` and
#: `style` are code in a document; `f` is a spreadsheet formula, which is the
#: same thing wearing a different hat — a rota sheet carries one `IF(D2="sv",
#: 1,D2+1)` per cell, which is four hundred copies of a line nobody wrote and
#: would fill the whole excerpt ceiling before reaching a single heading.
_DROPPED_ELEMENT = re.compile(r"<\s*(script|style|f)\b[^>]*>.*?<\s*/\s*\1\s*>", re.DOTALL | re.I)
_DROPPED_START = re.compile(r"<\s*(script|style|f)\b", re.I)
_ANY_TAG = re.compile(r"<[^>]*>")

#: Tags that end a block of prose, in the three vocabularies this has to
#: handle: WordprocessingML, OpenDocument, and the HTML the plain-text
#: extractor sends through.
#: `a:p` is a slide paragraph and `si` is one entry of a workbook's shared
#: string table.  Both are here for the same reason the rest are: without a
#: break between them, "ESCALA DE" and "SERVIÇO" in adjacent cells arrive as
#: "ESCALA DESERVIÇO", and a classifier reading that sees a word nobody wrote.
#: `a:p` is a slide paragraph; `si` and `t` are a shared string and a text run
#: in a workbook.  The unnamespaced `t` is deliberate and safe: Word writes
#: `w:t` and PowerPoint writes `a:t`, so only a spreadsheet's cells match here.
#: Without it "ESCALA DE" and "SERVIÇO" in adjacent cells arrive as
#: "ESCALA DESERVIÇO", and a classifier reads a word nobody wrote.
_PARAGRAPH_END = re.compile(
    r"<\s*/\s*(w:p|text:p|text:h|a:p|si|t|p|div|li|tr|h[1-6]|title)\s*>"
    r"|<\s*(w:br|text:line-break|br|w:p|text:p|a:br)\s*+(?:/\s*+)?>",
    re.IGNORECASE,
)
#: What a read that stopped too early can leave without its end, after everything
#: that has one is gone.  `strip_tags` looks for a lone tag and entity itself.
_OPEN_ELEMENT = re.compile(r"<(?:!--|\?|\s*(?:script|style|f)\b).*", re.DOTALL | re.I)
_OPEN_ENTITY = re.compile(r"&[#a-zA-Z0-9]{0,8}\Z")
_TAB = re.compile(r"<\s*(w:tab|text:tab)\s*+(?:/\s*+)?>", re.IGNORECASE)

#: The five XML predefined entities, plus the one HTML name common enough in
#: office output to be worth resolving.  There is deliberately no general
#: table: nothing a document itself declares is ever honoured, which is what
#: makes entity expansion inapplicable rather than merely bounded.
_NAMED_ENTITIES = {
    "amp": "&",
    "lt": "<",
    "gt": ">",
    "quot": '"',
    "apos": "'",
    "nbsp": " ",
}
_ENTITY = re.compile(r"&(#x[0-9a-fA-F]{1,6}|#[0-9]{1,7}|[a-zA-Z]{2,6});")

_MAX_CODE_POINT = 0x10FFFF
_SURROGATE_RANGE = range(0xD800, 0xE000)

#: How far back `truncate_text` looks for a word boundary rather than cutting
#: mid-word.  Past this the tidiness is not worth the characters given up.
_BACKOFF_SHARE = 0.10


def decode_text(raw: bytes) -> tuple[str, str]:
    """Return `(text, encoding name)` for bytes of unknown provenance.

    The ladder, in order: a byte-order mark if there is one, then strict UTF-8,
    then UTF-8 tolerating a few bad bytes, then CP1252, and finally Latin-1,
    which cannot fail and therefore terminates the ladder for certain.  The
    name comes back rather than being discarded because "this was read as
    latin-1" explains a great deal of otherwise baffling output.
    """
    for marker, codec in _BOM_CODECS:
        if raw.startswith(marker):
            # The mark is consumed here rather than by the codec: `utf-16-le`
            # and friends decode it into a stray U+FEFF at the head of the
            # text, and only the endian-detecting `utf-16` alias strips it.
            # Naming the endianness and removing the mark ourselves keeps both
            # the decode and the reported name unambiguous.
            return raw[len(marker) :].decode(codec, errors="replace"), codec

    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError as exc:
        # A multibyte sequence chopped by whatever bounded the read is a fact
        # about the buffer, not about the file.  Drop the stub and carry on.
        if exc.start >= len(raw) - 3:
            return raw[: exc.start].decode("utf-8"), "utf-8"

    lossy = raw.decode("utf-8", errors="replace")
    bad = lossy.count(_REPLACEMENT)
    if len(lossy) >= _MIN_SAMPLE_FOR_TOLERANCE and bad / len(lossy) <= _REPLACEMENT_TOLERANCE:
        return lossy, "utf-8"

    try:
        return raw.decode("cp1252"), "cp1252"
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "latin-1"


def normalize_text(text: str) -> str:
    """Return `text` with everything that renders unlike it reads removed.

    Idempotent by construction, which matters because the runner applies this
    to output that an extractor may already have cleaned.
    """
    return clean_text(text)[0]


def clean_text(text: str) -> tuple[str, tuple[int, ...]]:
    """`normalize_text`, and the seams: where in the result something was deleted.

    A deletion glues what stood on its two sides.  Whoever looks for a number
    in the result needs to know that it may have ended there: `x` in front of
    an identifier makes it part of a longer word, and it was not one.
    """
    text = _LINE_BREAKS.sub("\n", text)
    text = _IGNORABLE_CHARACTERS.sub(_GAP, text)
    # Asked once per different character: a text has few of them, and may be long.
    deleted = {
        ord(char): _GAP
        for char in set(text) - _KEEP - {_GAP}
        if unicodedata.category(char) in _DELETED_CATEGORIES
    }
    if deleted:
        text = text.translate(deleted)
    text = _IDLE_GAP.sub("", text)
    # After the deletion, which can leave a letter next to an accent that an
    # invisible character kept away from it.
    text = unicodedata.normalize("NFC", _LONG_MARKS.sub(_sort_marks, text))
    text = _HORIZONTAL_RUN.sub(" ", text)
    text = _TRAILING.sub("", text)
    text = _BLANK_RUN.sub("\n\n", text)

    first, *rest = _GAPS.split(text.strip())
    seams: list[int] = []
    length = len(first)
    for piece in rest:
        seams.append(length)
        length += len(piece)
    return "".join((first, *rest)), tuple(seams)


def _sort_marks(match: re.Match[str]) -> str:
    """The same characters in canonical order, which normalizes to the same text."""
    apart = (part for char in match.group() for part in unicodedata.normalize("NFD", char))
    ordered: list[str] = []
    for _, run in groupby(apart, key=lambda char: unicodedata.combining(char) > 0):
        ordered.extend(sorted(run, key=unicodedata.combining))
    return "".join(ordered)


def _resolve_entity(match: re.Match[str]) -> str:
    """Expand one character reference, or leave it exactly as it was.

    Only the predefined names and numeric references resolve.  A reference
    outside Unicode or inside the surrogate range is dropped rather than
    raising, since a malformed document is not an error at this layer.
    """
    body = match.group(1)
    if body.startswith("#"):
        try:
            value = int(body[2:], 16) if body[1] in "xX" else int(body[1:])
        except ValueError:  # pragma: no cover — the pattern already constrains it
            return match.group(0)
        if value > _MAX_CODE_POINT or value in _SURROGATE_RANGE:
            return ""
        return chr(value)
    return _NAMED_ENTITIES.get(body.lower(), match.group(0))


def _sub_closed(pattern: re.Pattern[str], new: str, markup: str, *, closing: str = ">") -> str:
    """Replace what `pattern` matches, without a look past the last `closing`.

    Nothing past it can match, and before it every opening mark finds its end.
    """
    end = markup.rfind(closing)
    if end < 0:
        return markup
    end += len(closing)
    return pattern.sub(new, markup[:end]) + markup[end:]


def _drop_elements(markup: str) -> str:
    """Replace every element of `_DROPPED_ELEMENT` with a space.

    One that is never closed settles it for all later ones of the same name.
    """
    pieces: list[str] = []
    kept = 0
    unclosed: set[str] = set()
    # Whatever closes one has a slash in it.
    for opening in _DROPPED_START.finditer(markup, 0, max(0, markup.rfind("/"))):
        name = opening.group(1).lower()
        if name in unclosed or opening.start() < kept:
            continue
        element = _DROPPED_ELEMENT.match(markup, opening.start())
        if element is None:
            unclosed.add(name)
            continue
        pieces.append(markup[kept : opening.start()])
        kept = element.end()
    pieces.append(markup[kept:])
    return " ".join(pieces)


def strip_tags(markup: str, *, unfinished: bool = False) -> str:
    """Turn angle-bracket markup into the prose inside it, without a parser.

    Not calling an XML parser is the point, not an optimization.  XXE, billion
    laughs, quadratic entity blowup, external DTD fetches and parameter-entity
    tricks are all *inapplicable* to something that never resolves a
    declaration, where even a hardened parser leaves them merely mitigated.
    The price is that the document tree cannot be queried — and it never needs
    to be, because all we want is the words.

    `unfinished` drops the tag, comment or entity that `markup` stops in the
    middle of.  Without it, that one stays as if it were text.
    """
    markup = _sub_closed(_COMMENT, "", markup, closing="-->")
    markup = _sub_closed(_PROCESSING, "", markup, closing="?>")
    markup = _drop_elements(markup)
    if unfinished:
        markup = _OPEN_ELEMENT.sub("", markup)
        opened = markup.find("<", markup.rfind(">") + 1)
        markup = _OPEN_ENTITY.sub("", markup if opened < 0 else markup[:opened])
    markup = _sub_closed(_DECLARATION, "", markup)
    markup = _sub_closed(_TAB, "\t", markup)
    markup = _sub_closed(_PARAGRAPH_END, "\n", markup)
    markup = _sub_closed(_ANY_TAG, "", markup)
    return _ENTITY.sub(_resolve_entity, markup)


def truncate_text(text: str, *, max_chars: int) -> tuple[str, bool]:
    """Return `(text cut to max_chars, whether anything was removed)`.

    Nothing is appended.  An ellipsis would be indistinguishable from content
    the document actually contained, and the boolean already says that
    something was left out.
    """
    if max_chars <= 0:
        return "", bool(text)
    if len(text) <= max_chars:
        return text, False

    cut = text[:max_chars]
    floor = max_chars - int(max_chars * _BACKOFF_SHARE)
    boundary = max(cut.rfind(" "), cut.rfind("\n"))
    if boundary >= floor:
        cut = cut[:boundary]
    return cut.rstrip(), True
