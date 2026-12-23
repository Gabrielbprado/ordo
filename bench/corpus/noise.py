"""What happens to a page between the paper and the classifier.

ordo reads a scanned PDF with tesseract, and what comes back is a guess: letters swapped
for the digits they resemble, accents lost, words glued together or cut in two, a speck of
dust read as punctuation, a line broken where the paper curled.  A benchmark made only of
clean text would be measuring a classifier on the easy half of a downloads folder.
`ocr_noise` does that damage, and a template calls it.

Whatever the extractor, ordo then cleans what it produced and cuts it at a fixed length
before anything is classified.  `truncate_like_extraction` is that step, for the harness
to apply to every document.  It calls ordo's own code rather than copying it: a second cut
written to imitate the first could only drift from it.
"""

from __future__ import annotations

import random
from typing import Final

from bench.corpus.pools import unaccent
from ordo.extract.base import DEFAULT_MAX_CHARS
from ordo.extract.text import normalize_text, truncate_text

__all__ = ["ocr_noise", "truncate_like_extraction"]

#: Shapes an OCR engine takes for one another.  A value may be longer than its key: `m`
#: read as `rn` is the classic.
_LOOKALIKES: Final[dict[str, tuple[str, ...]]] = {
    "l": ("1", "I", "|"), "I": ("l", "1", "|"), "i": ("l", "1", "j"), "j": ("i",),
    "1": ("l", "I", "7"), "7": ("1",), "O": ("0", "Q"), "0": ("O",), "o": ("0", "a"),
    "D": ("O",), "Q": ("O",), "S": ("5",), "5": ("S", "6"), "B": ("8",), "8": ("B", "3"),
    "3": ("8",), "Z": ("2",), "2": ("Z",), "G": ("6", "C"), "6": ("G", "5"), "C": ("G",),
    "g": ("9", "q"), "9": ("g",), "q": ("g",), "E": ("F",), "F": ("E",), "U": ("V",),
    "m": ("rn",), "w": ("vv",), "d": ("cl",), "a": ("o",), "e": ("c",), "c": ("e",),
    "t": ("f",), "f": ("t",), "h": ("b",), "b": ("h",), "u": ("n",), "n": ("u",),
    "v": ("y",), "y": ("v",), ",": (".",), ".": (",",), ":": (";",), ";": (":",),
}  # fmt: skip
#: The same confusions run backwards, where two characters are read as one.
_FUSED: Final = {"rn": "m", "vv": "w", "cl": "d"}
#: What a speck of dust or the edge of a table is read as.
_STRAYS: Final = ".,':;|_-"

#: Relative odds of each kind of damage, among the kinds that apply to a character.
#: Misreading dominates on a real page; a lost, split or invented character is rarer.
_WEIGHTS: Final = {
    "misread": 8,
    "accent": 8,
    "drop": 2,
    "merge": 2,
    "split": 1,
    "break": 1,
    "stray": 1,
}


def ocr_noise(text: str, rng: random.Random, rate: float) -> str:
    """Return `text` damaged the way OCR damages a scan.

    `rate` is the chance that any one character is hit: 0.01 is a clean scan, 0.03 a
    mediocre one, 0.08 a photograph taken at an angle.  Zero returns the text untouched.
    Line breaks are never removed, so the page keeps its shape; some are added.
    """
    out: list[str] = []
    position = 0
    while position < len(text):
        if text[position] == "\n" or rng.random() >= rate:
            out.append(text[position])
            position += 1
            continue
        damaged, consumed = _damage(text, position, rng)
        out.append(damaged)
        position += consumed
    return "".join(out)


def truncate_like_extraction(text: str) -> str:
    """`text` as a classifier is shown it: cleaned and cut exactly as ordo's runner does.

    A template writes what an extractor hands over, padding and all, and never calls this.
    The harness does, once per document, so that it scores the excerpt ordo would send.
    """
    excerpt, _ = truncate_text(normalize_text(text), max_chars=DEFAULT_MAX_CHARS)
    return excerpt


def _damage(text: str, position: int, rng: random.Random) -> tuple[str, int]:
    """One piece of damage at `position`: `(what to write, how many characters it replaces)`."""
    char = text[position]
    before = text[position - 1] if position else " "
    after = text[position + 1 : position + 2] or " "
    fused = _FUSED.get(text[position : position + 2])

    kinds = ["stray"]
    if fused or char in _LOOKALIKES:
        kinds.append("misread")
    if unaccent(char) != char:
        kinds.append("accent")
    if char == " ":
        # Only between words: a break inside a run of padding would add an empty line.
        if not before.isspace() and not after.isspace():
            kinds.append("break")
        if before.isalnum() and after.isalnum():
            kinds.append("merge")
    else:
        kinds.append("drop")
        if char.isalpha() and before.isalpha() and after.isalpha():
            kinds.append("split")

    kind = rng.choices(kinds, weights=[_WEIGHTS[one] for one in kinds])[0]
    if kind == "misread":
        return (fused, 2) if fused else (rng.choice(_LOOKALIKES[char]), 1)
    if kind == "stray":
        return char + rng.choice(_STRAYS), 1
    written = {"accent": unaccent(char), "break": "\n", "split": f" {char}"}
    return written.get(kind, ""), 1  # "merge" and "drop" write nothing
