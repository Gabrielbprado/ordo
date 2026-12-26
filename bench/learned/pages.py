"""Pages to learn from, each written by a program from the description of a kind of document.

`kinds_en.txt` and `kinds_pt.txt` describe about 370 kinds: the titles each may have, its
fields, its sentences and its shape.  `sentences_*.txt` has what any page may say.  A page
takes some of these at random, loses the rest, mentions another kind now and then, and is
scanned badly one time in three.

None of this comes from the templates of the benchmark.  People, companies, streets and
amounts come from `bench.corpus.pools`, and so exist nowhere.

The weights in the package were learned from exactly these pages.  Drawing one more random
number changes every page after it, and so the weights.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Final

from bench.corpus import pools
from bench.corpus.api import Lang
from bench.corpus.noise import ocr_noise, truncate_like_extraction

__all__ = ["Kind", "Page", "kinds", "pages", "sentences"]

_HERE: Final = Path(__file__).parent

#: The letter each kind begins with, and the category it stands for.
_CATEGORY: Final = {
    "R": "receipts",
    "B": "bills",
    "S": "statements",
    "C": "contracts",
    "I": "identity",
    "M": "manuals",
    "L": "reading",
    "X": "triage",
}

_CLAUSE_HEADS: Final[dict[Lang, tuple[str, ...]]] = {
    "en": ("{}.", "{})", "Clause {}.", "Section {}.", "§ {}"),
    "pt": ("Cláusula {}ª -", "{}.", "CLÁUSULA {} -", "§ {}"),
}
_ARTICLE_HEADS: Final[dict[Lang, tuple[str, ...]]] = {
    "en": ("{}.", "Section {}.", "Article {}"),
    "pt": ("Art. {}º", "{}.", "§ {}º"),
}

#: The shapes a page that belongs nowhere may have.  Prose and steps are there twice.
_SHAPES_OF_NOTHING: Final = (
    "items",
    "rows",
    "steps",
    "prose",
    "prose",
    "blanks",
    "questions",
    "articles",
    "none",
    "steps",
)

# What the pages were first made with.  Nothing here was measured on a real document.
_IN_CAPITALS = 0.4
_READING_NAMES_ITS_TOPIC = 0.6
_LABELS_IN_CAPITALS = 0.25
_HAS_COMPANY = 0.5
_HAS_ADDRESS = 0.35
_HAS_TITLE = 0.88
_COMPANY_FIRST = 0.6
_FIELD_ON_ITS_LINE = 0.7
_SHUFFLED = 0.35
_MENTIONS_ANOTHER = 0.18
_NOTHING_MENTIONS_A_KIND = 0.3
_READING_GOES_ON = 0.8
_CONTRACT_GOES_ON = 0.5
_SCANNED = 0.35
_LETTERS_LOST: Final = (0.01, 0.02, 0.03, 0.05)
_TWO_COLUMNS_OF_MONEY = 0.6
_SENTENCE_OF_AN_ARTICLE = 0.06
_ANSWERED = 0.4
_NAMED_BY_TWO_WORDS = 0.6
_LONG_ENOUGH = 4


@dataclass(frozen=True, slots=True)
class Kind:
    """One kind of document, as one line of `kinds_*.txt` describes it."""

    category: str
    titles: tuple[str, ...]
    #: Each label, and the letter of what fills it in.
    fields: Sequence[tuple[str, str]]
    sentences: Sequence[str]
    shape: str


@dataclass(frozen=True, slots=True)
class Page:
    text: str
    category: str


@cache
def kinds(lang: Lang) -> tuple[Kind, ...]:
    """Every kind of document described in one language."""
    return tuple(map(_kind, _lines(_HERE / f"kinds_{lang}.txt")))


def _kind(line: str) -> Kind:
    letter, titles, fields, said, shape = (part.strip() for part in line.split("|"))
    labels = (field.partition("=") for field in fields.split(" ; "))
    return Kind(
        _CATEGORY[letter],
        tuple(title.strip() for title in titles.split(" / ")),
        tuple((label.strip(), filled.strip()) for label, _, filled in labels),
        tuple(sentence.strip() for sentence in said.split(" ; ")),
        shape,
    )


@cache
def sentences(lang: Lang) -> dict[str, tuple[str, ...]]:
    """What any page may say, by the headings of `sentences_*.txt`."""
    found: dict[str, list[str]] = {}
    section: list[str] = []
    for line in _lines(_HERE / f"sentences_{lang}.txt"):
        if line.startswith("["):
            section = found.setdefault(line.strip("[]"), [])
        else:
            section.append(line)
    said = {name: tuple(lines) for name, lines in found.items()}
    said["reading"] = said["telling"] + said["reading"]
    said["writing"] += said["telling"][:6]
    return said


def _lines(path: Path) -> Iterator[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return (line for line in lines if line and not line.startswith("#"))


def pages(lang: Lang, each: int, *, nothing: int, seed: int = 1) -> Iterator[Page]:
    """`each` pages of every kind, and of `nothing` more kinds that belong nowhere."""
    writer = _Writer(lang)
    for number, kind in enumerate(writer.kinds):
        rng = random.Random(f"{seed}{lang}{number}")
        for _ in range(each):
            yield Page(writer.write(kind, rng), kind.category)
    for number in range(nothing):
        rng = random.Random(f"{seed}{lang}extra{number}")
        for _ in range(each):
            kind = writer.nothing(rng)
            yield Page(writer.write(kind, rng), kind.category)


def _capital(sentence: str) -> str:
    return sentence[:1].upper() + sentence[1:]


class _Writer:
    """Writes pages in one language."""

    def __init__(self, lang: Lang) -> None:
        self.lang: Lang = lang
        self.kinds = kinds(lang)
        self.said = sentences(lang)
        self._shapes: dict[str, Callable[[_Draft, int], str]] = {
            "items": self._items,
            "rows": self._rows,
            "steps": self._steps,
            "prose": self._prose,
            "blanks": self._blanks,
            "questions": self._questions,
            "articles": self._articles,
            "clauses": self._clauses,
            "none": lambda _draft, _count: "",
        }

    def nothing(self, rng: random.Random) -> Kind:
        """A kind with a layout and ordinary words that belongs nowhere.

        It teaches that the layout of a page alone is no evidence.
        """
        apart = rng.sample([kind for kind in self.kinds if kind.category == "triage"], 3)
        said = [sentence for kind in apart for sentence in kind.sentences]
        said = rng.sample(said, rng.randint(2, 8))
        labels = [field for kind in apart for field in kind.fields]
        fields = rng.sample(labels, rng.randint(0, min(5, len(labels))))
        shape = rng.choice(_SHAPES_OF_NOTHING)
        long_words = [
            word
            for sentence in rng.sample(self.said["telling"], 4)
            for word in sentence.replace("{T}", rng.choice(self.said["topics"])).split()
            if len(word) > _LONG_ENOUGH
        ]
        titles = apart[0].titles
        if rng.random() < _NAMED_BY_TWO_WORDS:
            titles = (" ".join(rng.sample(long_words, 2)),)
        return Kind("triage", titles, fields, said, shape)

    def write(self, kind: Kind, rng: random.Random) -> str:
        """One page of `kind`."""
        region = pools.region(rng, self.lang)
        draft = _Draft(kind, rng, region, rng.choice(self.said["topics"]))
        title = self._title(draft)
        kept = rng.uniform(0.45, 1)
        fields = [field for field in kind.fields if rng.random() < kept]
        rng.shuffle(fields)
        said = [sentence for sentence in kind.sentences if rng.random() < rng.uniform(0.3, 0.95)]
        rng.shuffle(said)
        between = rng.choice([": ", "  ", "\n", ": ", "    "])
        capitals = rng.random() < _LABELS_IN_CAPITALS
        filled = [
            (label.upper() if capitals else label) + between + self._value(what, draft)
            for label, what in fields
        ]
        anywhere = rng.sample(self.said["anywhere"], rng.randint(0, 5))

        top = self._top(title, draft)
        blocks = [
            ("\n" if rng.random() < _FIELD_ON_ITS_LINE else "   ").join(filled),
            self._body(kind.shape, draft),
            ("\n" if rng.random() < 0.5 else ". ").join(said),  # noqa: PLR2004
            "\n".join(anywhere),
        ]
        if rng.random() < _SHUFFLED:
            rng.shuffle(blocks)
        self._mention_others(blocks, draft)
        self._go_on(blocks, draft)
        text = "\n".join(top) + "\n\n" + "\n\n".join(filter(None, blocks))
        if rng.random() < _SCANNED:
            text = ocr_noise(text, rng, rng.choice(_LETTERS_LOST))
        return truncate_like_extraction(text)

    def _title(self, draft: _Draft) -> str:
        rng, topic = draft.rng, draft.topic
        title = rng.choice(draft.kind.titles)
        if draft.kind.category == "reading":
            if title.endswith((" of", " about", " cities")):
                title = title.replace(" of", f" of {topic}")
            elif rng.random() < _READING_NAMES_ITS_TOPIC:
                title = f"{title}: {topic}"
        if title.endswith((" de", " sobre", " do", " que", " for")):
            title = f"{title} {topic}"
        return title.upper() if rng.random() < _IN_CAPITALS else title

    def _top(self, title: str, draft: _Draft) -> list[str]:
        rng = draft.rng
        company = pools.company(rng, draft.region) if rng.random() < _HAS_COMPANY else ""
        address = self._value("a", draft) if rng.random() < _HAS_ADDRESS else ""
        title = title if rng.random() < _HAS_TITLE else ""
        names = [company, title] if rng.random() < _COMPANY_FIRST else [title, company]
        return [line for line in (*names, address) if line]

    def _mention_others(self, blocks: list[str], draft: _Draft) -> None:
        """Name a second kind of document in passing, as real pages do."""
        rng, category = draft.rng, draft.kind.category
        if rng.random() < _MENTIONS_ANOTHER:
            other = rng.choice(self.kinds)
            mention = rng.choice([rng.choice(other.titles), rng.choice(other.sentences)])
            # Which of these two a page is hangs on a single line like this one.
            if {category, other.category} != {"receipts", "bills"}:
                blocks.insert(rng.randint(1, len(blocks)), mention)
        if category == "triage" and rng.random() < _NOTHING_MENTIONS_A_KIND:
            other = rng.choice([kind for kind in self.kinds if kind.category != "triage"])
            place = rng.randint(1, len(blocks))
            title, (label, _) = rng.choice(other.titles), rng.choice(other.fields)
            blocks.insert(place, f"{title.lower()} {label.lower()}")

    def _go_on(self, blocks: list[str], draft: _Draft) -> None:
        rng, category = draft.rng, draft.kind.category
        if category == "reading" and rng.random() < _READING_GOES_ON:
            blocks.append(self._body("prose", draft))
        if category == "contracts" and rng.random() < _CONTRACT_GOES_ON:
            between = "\n" if rng.random() < 0.5 else " "  # noqa: PLR2004
            clauses = rng.sample(self.said["clauses"], rng.randint(2, 8))
            blocks.append(between.join(f"{_capital(clause)}." for clause in clauses))

    def _value(self, what: str, draft: _Draft) -> str:  # noqa: PLR0911
        """Something to fill a field in with, by its letter in `kinds_*.txt`."""
        rng, region = draft.rng, draft.region
        if what == "m":
            cents = [
                rng.randint(300, 9000),
                rng.randint(5000, 90000),
                rng.randint(90000, 900000),
            ]
            return pools.money(rng.choice(cents), region)
        if what == "d":
            return self._date(draft)
        if what == "n":
            numbers = [
                pools.digits(rng, rng.randint(1, 4)),
                pools.digits(rng, rng.randint(5, 12)),
                pools.reference(rng),
            ]
            return rng.choice(numbers)
        if what == "p":
            return pools.person(rng, region)
        if what == "c":
            return pools.company(rng, region)
        if what == "a":
            # The first is not used.  It was drawn when the weights were made.
            pools.address(rng, region)
            return ", ".join(pools.address(rng, region).lines)
        if what == "t":
            return rng.choice(self.said["words"])
        return what

    def _date(self, draft: _Draft) -> str:
        return pools.date_text(pools.date(draft.rng), draft.region, "numeric")

    def _sentence(self, draft: _Draft, category: str = "triage") -> str:
        rng = draft.rng
        if category == "reading" or rng.random() < _SENTENCE_OF_AN_ARTICLE:
            pool = self.said["reading"]
        else:
            pool = self.said["writing"]
        return _capital(rng.choice(pool).replace("{T}", draft.topic)) + "."

    # --- the shapes ---------------------------------------------------------------------

    def _body(self, shape: str, draft: _Draft) -> str:
        # Some shapes have no use for how long they are asked to be.
        return self._shapes[shape](draft, draft.rng.randint(3, 12))

    def _items(self, draft: _Draft, count: int) -> str:
        rng = draft.rng
        rows = [
            (
                rng.choice(self.said["items"]),
                str(rng.randint(1, 9)),
                pools.money(rng.randint(200, 40000), draft.region),
            )
            for _ in range(count)
        ]
        return "\n".join(rng.choice(["  ", "    "]).join(row) for row in rows)

    def _rows(self, draft: _Draft, count: int) -> str:
        rng = draft.rng
        rows = []
        for _ in range(count + 3):
            row = [
                self._date(draft),
                rng.choice(self.said["movements"]),
                pools.money(rng.randint(200, 400000), draft.region),
            ]
            balance = ""
            if rng.random() < _TWO_COLUMNS_OF_MONEY:
                balance = pools.money(rng.randint(200, 900000), draft.region)
            rows.append("   ".join((*row, balance)))
        return "\n".join(rows)

    def _steps(self, draft: _Draft, count: int) -> str:
        rng = draft.rng
        steps = (*self.said["steps"], *draft.kind.sentences)
        return "\n".join(f"{at}. {_capital(rng.choice(steps))}." for at in range(1, count + 1))

    def _prose(self, draft: _Draft, _count: int) -> str:
        rng = draft.rng
        return "\n\n".join(
            " ".join(self._sentence(draft, draft.kind.category) for _ in range(rng.randint(2, 7)))
            for _ in range(rng.randint(1, 5))
        )

    def _blanks(self, draft: _Draft, _count: int) -> str:
        rng = draft.rng
        labels = rng.sample(self.said["anywhere"], 5)
        return "\n".join(f"{label}: {'_' * rng.randint(5, 30)}" for label in labels)

    def _questions(self, draft: _Draft, _count: int) -> str:
        rng = draft.rng
        lines = []
        for sentence in draft.kind.sentences:
            lines.append(sentence if sentence.endswith("?") else f"{sentence}.")
            lines.append(self._sentence(draft) if rng.random() < _ANSWERED else "")
        return "\n".join(lines)

    def _articles(self, draft: _Draft, count: int) -> str:
        return self._numbered(draft, count, draft.kind.sentences, _ARTICLE_HEADS)

    def _clauses(self, draft: _Draft, count: int) -> str:
        said = (*self.said["clauses"], *draft.kind.sentences)
        return self._numbered(draft, count, said, _CLAUSE_HEADS)

    def _numbered(
        self, draft: _Draft, count: int, said: Sequence[str], heads: Mapping[Lang, Sequence[str]]
    ) -> str:
        rng = draft.rng
        # Articles draw the number of a clause first, and do not use it.
        head = rng.choice(_CLAUSE_HEADS[self.lang])
        if heads is not _CLAUSE_HEADS:
            head = rng.choice(heads[self.lang])
        return "\n".join(
            f"{head.format(at)} {_capital(rng.choice(said))}." for at in range(1, count + 3)
        )


@dataclass(frozen=True, slots=True)
class _Draft:
    """What one page is being written with."""

    kind: Kind
    rng: random.Random
    region: pools.Region
    topic: str
