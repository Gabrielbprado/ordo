"""What a page resembles, by weights learned from invented pages.

The phrases in `ordo.classify.vocabulary` name the documents somebody thought of.
This reads the rest: two small linear models, one of both languages and one of the
language of the page, weigh every word of it, pairs of words, pieces of words (a scan
gets letters wrong) and the way the page is laid out.  Each gives every category a
share, and neither is believed alone.

The weights are in the package, `learned.bin.gz`.  They are arithmetic on the text and
nothing else: no download, no dependency and no network.  `python -m bench.learned`
makes them again, from pages that a program writes and no real document.  It takes its
features from this module, so that what is learned and what is read cannot differ.
"""

from __future__ import annotations

import gzip
import json
import math
import re
import struct
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from itertools import pairwise
from typing import Final, Literal

__all__ = [
    "CLASSES",
    "FEATURES",
    "NOTHING",
    "PART_WEIGHTS",
    "WEIGHTS_FILE",
    "Opinion",
    "fold",
    "read_likeness",
]

#: The answer for a page that belongs in no category.
NOTHING: Final = "triage"

#: What the numbers of the weights file stand for, in order.
CLASSES: Final = (
    "receipts",
    "bills",
    "statements",
    "contracts",
    "identity",
    "manuals",
    "reading",
    NOTHING,
)

WEIGHTS_FILE: Final = "learned.bin.gz"

#: The share both models must give a category, and the least their average may be.
_EACH: Final = 0.5
_AVERAGE: Final = 0.8
#: A book in the wrong folder costs less than a bill there.
_AVERAGE_FOR_READING: Final = 0.6
#: How sure the average must be that a page is nothing, to say so against a rule.
_SURELY_NOTHING: Final = 0.75

#: Where a page says what it is, and how many words of that are looked at.
_HEADING_CHARS: Final = 220
_HEADING_WORDS: Final = 14
_HEADING: Final = "H:"
_PIECE: Final = 4
_LONG_LINE: Final = 120

#: The most words `ordo explain` names, and the shortest worth naming.
_NAMED: Final = 5
_WORTH_NAMING: Final = 4

_TOKEN: Final = re.compile(r"[a-z]{2,}|0|[a-z]")
_LONG_WORD: Final = re.compile(r"[a-z]{4,}")
_DIGITS: Final = re.compile(r"\d+")
_MONEY: Final = re.compile(r"(?:R\$|[$£€])\s?\d|\d[.,]\d\d\b")
_DATE: Final = re.compile(r"\b\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}\b")
_NUMBERED: Final = re.compile(r"\d+[.)ªº]|(?:art|clause|section|clausula)\b")
_FIELD: Final = re.compile(r"[^:]{2,30}:")
_BLANK: Final = re.compile(r"_{4,}|\.{6,}")
_PORTUGUESE: Final = re.compile(
    r"\b(?:de|do|da|dos|das|em|no|na|para|com|nao|por|uma|ao|se|ou|que)\b"
)
_ENGLISH: Final = re.compile(r"\b(?:the|of|and|to|is|for|with|by|this|your|you|or|on|from|at|in)\b")

#: Words of either language that say nothing about what a page is.
# fmt: off
_FILLER: Final = frozenset(
    {
        "about", "after", "also", "been", "before", "cada", "como", "does", "each", "esta",
        "este", "from", "have", "into", "isso", "mais", "mesmo", "more", "must", "neste",
        "nesta", "only", "other", "para", "pela", "pelo", "pode", "quando", "sera", "seus",
        "shall", "some", "suas", "such", "than", "that", "their", "them", "then", "there",
        "these", "they", "this", "those", "under", "until", "were", "what", "when", "where",
        "which", "will", "with", "would", "your",
    }
)
# fmt: on


def fold(text: str) -> str:
    """`text` with no capitals or accents, and every number written as 0."""
    apart = unicodedata.normalize("NFD", text.lower())
    return _DIGITS.sub("0", "".join(c for c in apart if not unicodedata.combining(c)))


def _pairs(words: list[str]) -> Iterator[str]:
    return (f"{one} {two}" for one, two in pairwise(words))


def _words(text: str) -> Iterator[str]:
    """Every word and pair of words, and those of the heading once more as a heading."""
    words = _TOKEN.findall(fold(text))
    yield from words
    yield from _pairs(words)
    opening = (word for word in _TOKEN.findall(fold(text[:_HEADING_CHARS])) if word != "0")
    heading = [word for word, _ in zip(opening, range(_HEADING_WORDS), strict=False)]
    yield from (_HEADING + word for word in heading)
    yield from (_HEADING + pair for pair in _pairs(heading))


def _pieces(text: str) -> Iterator[str]:
    """The long words in pieces of four letters, most of which survive a bad scan."""
    for word in set(_LONG_WORD.findall(fold(text))):
        whole = f"<{word}>"
        yield from (whole[at : at + _PIECE] for at in range(len(whole) - _PIECE + 1))


def _layout(text: str) -> Iterator[str]:
    """How the page is laid out, as a few marks it has or has not."""
    lines = [line.strip() for line in text.split("\n") if line.strip()] or [""]

    def share(test: Callable[[str], object]) -> float:
        return sum(1 for line in lines if test(line)) / len(lines)

    measures: tuple[tuple[str, float, tuple[float, ...]], ...] = (
        ("words", len(text.split()), (40, 80, 150, 300, 600)),
        ("line", sum(map(len, lines)) / len(lines), (20, 35, 55, 80, 140, 250)),
        ("money", len(_MONEY.findall(text)), (1, 2, 4, 8, 16)),
        ("dates", len(_DATE.findall(text)), (1, 2, 4, 8)),
        ("numbered", share(lambda line: _NUMBERED.match(fold(line))), (0.1, 0.3, 0.5)),
        (
            "moneyrows",
            share(lambda line: _DATE.search(line) and _MONEY.search(line)),
            (0.1, 0.3, 0.5),
        ),
        ("colon", share(_FIELD.match), (0.1, 0.3, 0.6)),
        ("blank", len(_BLANK.findall(text)), (1, 3)),
        ("questions", sum(line.endswith("?") for line in lines), (1, 3)),
        ("long", sum(len(line) > _LONG_LINE for line in lines), (1, 3, 6)),
    )
    for name, value, cuts in measures:
        yield from (f"{name}>={cut}" for cut in cuts if value >= cut)


Part = Literal["w", "c", "s"]

#: The three parts of a page, by the letter each has in the weights file.
FEATURES: Final[Mapping[Part, Callable[[str], Iterable[str]]]] = {
    "w": _words,
    "c": _pieces,
    "s": _layout,
}
#: What each part counts for, once it is brought to length 1.
PART_WEIGHTS: Final[Mapping[Part, float]] = {"w": 1.0, "c": 0.6, "s": 0.4}


@dataclass(frozen=True, slots=True)
class _Model:
    #: How rare each feature is, and which row of `weights` it has.
    terms: Mapping[Part, Mapping[str, tuple[float, int]]]
    #: One signed byte for each feature and class.
    weights: memoryview
    #: What one of those bytes is worth.
    scale: float
    start: tuple[float, ...]

    def _values(self, part: Part, counts: Mapping[str, int]) -> list[tuple[str, float, int]]:
        terms = self.terms[part]
        found = []
        for term, count in counts.items():
            if term in terms:
                rarity, row = terms[term]
                # Saying a word twice is not saying twice as much.
                often = 1 + math.log(count) if part == "w" else 1
                found.append((term, often * rarity, row))
        length = math.sqrt(sum(value * value for _, value, _ in found)) or 1
        share = PART_WEIGHTS[part] / length * self.scale
        return [(term, value * share, row) for term, value, row in found]

    def shares(self, page: Mapping[Part, Mapping[str, int]]) -> list[float]:
        """What share of its belief this model gives each of `CLASSES`."""
        classes = len(self.start)
        scores = list(self.start)
        for part, counts in page.items():
            for _, value, row in self._values(part, counts):
                for which in range(classes):
                    scores[which] += value * self.weights[row * classes + which]
        top = max(scores)
        raised = [math.exp(score - top) for score in scores]
        total = sum(raised)
        return [one / total for one in raised]

    def pulls(self, counts: Mapping[str, int], which: int) -> Iterator[tuple[str, float]]:
        """How much each word and pair of words speaks for one class."""
        for term, value, row in self._values("w", counts):
            yield term, value * self.weights[row * len(self.start) + which]


@dataclass(frozen=True, slots=True)
class _Learned:
    models: Mapping[str, _Model]
    #: The words that may be shown, by how they are folded.  See `_name`.
    written: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Opinion:
    """What both models make of one page."""

    #: One of `CLASSES`: the one they give the most, together.
    category: str
    #: The share they give it, on average.
    share: float
    #: Whether each of them, asked alone, would say the same and mean it.
    agreed: bool
    _page: Mapping[Part, Mapping[str, int]]
    _models: tuple[_Model, ...]

    @property
    def is_sure(self) -> bool:
        """Whether that is enough to file the page."""
        least = _AVERAGE_FOR_READING if self.category == "reading" else _AVERAGE
        # A receipt is never filed.  "The bank did not accept it" is one line on a page
        # that is a receipt in every other word.
        return self.category not in (NOTHING, "receipts") and self.agreed and self.share >= least

    @property
    def is_nothing(self) -> bool:
        """Whether the page is so clearly nothing that a rule should not file it."""
        return self.category == NOTHING and self.share >= _SURELY_NOTHING

    def words(self) -> tuple[str, ...]:
        """The words that spoke loudest for the category, and there may be none to show."""
        which = CLASSES.index(self.category)
        pull: defaultdict[str, float] = defaultdict(float)
        for model in self._models:
            for term, weight in model.pulls(self._page["w"], which):
                pull[term.removeprefix(_HEADING)] += weight
        named: list[str] = []
        said: set[str] = set()
        for term in sorted(pull, key=lambda term: -pull[term]):
            if pull[term] <= 0 or len(named) == _NAMED:
                break
            name = _name(term, _learned().written)
            if name and said.isdisjoint(term.split()):
                named.append(name)
                said.update(term.split())
        return tuple(named)


def _name(term: str, written: Mapping[str, str]) -> str:
    """`term` as a person writes it, or nothing if it is not one to show.

    The models also learned from the invented names of people and companies, and from
    words that a scan got wrong.  Only words in the list that comes with the weights are
    shown, and that list has neither, so no name on a document reaches the journal.
    """
    words = term.split()
    if any(len(word) < _WORTH_NAMING or word in _FILLER for word in words):
        return ""
    return " ".join(written[word] for word in words) if all(map(written.get, words)) else ""


@lru_cache(maxsize=1)
def _learned() -> _Learned:
    """The weights in the package.  Read once, and only when a page needs them.

    The file is the length of a JSON heading, that heading, and then the weights of
    each model in turn, a row for each feature.
    """
    raw = gzip.decompress(files(__package__).joinpath(WEIGHTS_FILE).read_bytes())
    (length,) = struct.unpack_from("<I", raw)
    at = struct.calcsize("<I") + length
    heading = json.loads(raw[at - length : at])
    models: dict[str, _Model] = {}
    for name, about in heading["models"].items():
        terms: dict[Part, dict[str, tuple[float, int]]] = {}
        row = 0
        for part in FEATURES:
            rare = zip(about["terms"][part], about["idf"][part], strict=True)
            terms[part] = {term: (one, row + at) for at, (term, one) in enumerate(rare)}
            row += len(terms[part])
        size = row * len(CLASSES)
        weights = memoryview(raw)[at : at + size].cast("b")
        models[name] = _Model(terms, weights, about["scale"], tuple(about["start"]))
        at += size
    return _Learned(models, {fold(word): word for word in heading["written"]})


def _language(text: str) -> str:
    folded = fold(text)
    portuguese = len(_PORTUGUESE.findall(folded)) >= len(_ENGLISH.findall(folded))
    return "pt" if portuguese else "en"


def read_likeness(text: str) -> Opinion:
    """What the models make of `text`, as it was read and not repaired."""
    models = _learned().models
    asked = (models["both"], models[_language(text)])
    page = {part: Counter(read(text)) for part, read in FEATURES.items()}
    each = [model.shares(page) for model in asked]
    average = [sum(shares) / len(each) for shares in zip(*each, strict=True)]
    share = max(average)
    best = average.index(share)
    agreed = all(shares[best] == max(shares) and shares[best] >= _EACH for shares in each)
    return Opinion(CLASSES[best], share, agreed, page, asked)
