"""Make the weights of `ordo.classify.learned` again.

Run with `uv run --with scikit-learn==1.10.0 python -m bench.learned`.  It takes under a
minute, and needs scikit-learn only here: ordo itself reads the weights with nothing but
Python.  With no option it compares what it learned with the file in the package, and
`--write` replaces that file.
"""

from __future__ import annotations

import argparse
import gzip
import json
import random
import re
import struct
import sys
from collections import Counter
from collections.abc import Sequence
from importlib.resources import files
from pathlib import Path
from typing import Any, Final

from bench.corpus import pools
from bench.corpus.api import Lang
from bench.learned.pages import kinds, pages, sentences
from ordo.classify.learned import CLASSES, FEATURES, PART_WEIGHTS, WEIGHTS_FILE, fold

#: Pages of each kind, and how many kinds that belong nowhere are made up besides.
_PAGES: Final = 22
_NOTHING: Final = 25
#: A feature on fewer pages than this is left out.
_RARE: Final = {"w": 4, "c": 6, "s": 1}
#: How strongly the weights are kept small, so that no page is learned by heart.
_RESTRAINT: Final = 0.1

_LANGUAGES: Final[dict[str, tuple[Lang, ...]]] = {
    "both": ("pt", "en"),
    "pt": ("pt",),
    "en": ("en",),
}
_PEOPLE: Final = 20_000
_WRITTEN: Final = re.compile(r"[^\W\d_]{4,}")
_LARGEST_BYTE: Final = 127


def _learn(languages: Sequence[Lang]) -> dict[str, Any]:
    """One model: its features, how rare each is, and a byte for each feature and class."""
    # Imported here so that the pages can be read and tested without them.
    import numpy as np  # noqa: PLC0415
    from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: PLC0415
    from sklearn.linear_model import LogisticRegression  # noqa: PLC0415
    from sklearn.pipeline import FeatureUnion  # noqa: PLC0415

    learned = [page for lang in languages for page in pages(lang, _PAGES, nothing=_NOTHING)]
    parts = {
        part: TfidfVectorizer(
            analyzer=read,
            min_df=_RARE[part],
            sublinear_tf=part == "w",
            binary=part != "w",
            use_idf=part != "s",
        )
        for part, read in FEATURES.items()
    }
    features = FeatureUnion(list(parts.items()), transformer_weights=dict(PART_WEIGHTS))
    seen = features.fit_transform([page.text for page in learned])
    model = LogisticRegression(alpha=_RESTRAINT, max_iter=100, tol=1e-3, class_weight="balanced")
    model.fit(seen, [CLASSES.index(page.category) for page in learned])
    if list(model.classes_) != list(range(len(CLASSES))):
        sys.exit("the pages do not have every category")

    terms: dict[str, list[str]] = {}
    rarity: dict[str, list[float]] = {}
    for part, vectors in parts.items():
        terms[part] = sorted(vectors.vocabulary_, key=vectors.vocabulary_.__getitem__)
        idf = vectors.idf_ if vectors.use_idf else np.ones(len(terms[part]))
        rarity[part] = [round(float(one), 3) for one in idf]
    largest = np.abs(model.coef_).max()
    weights = np.round(model.coef_ * _LARGEST_BYTE / largest).astype(np.int8)
    about = {
        "start": [round(float(one), 9) for one in model.intercept_],
        "scale": round(float(largest / _LARGEST_BYTE), 9),
        "terms": terms,
        "idf": rarity,
    }
    return {"about": about, "weights": weights.T.tobytes()}


def _written(known: set[str]) -> list[str]:
    """The words `ordo explain` may show, as a person writes them.

    They come from the descriptions alone, so a word that a scan got wrong is not among
    them, and neither is anything that is also the name of one of the invented people.
    """
    rng = random.Random(0)
    names = {
        fold(word)
        for number in range(_PEOPLE)
        for word in pools.person(rng, "br" if number % 2 else "us").split()
    }
    spelled: dict[str, Counter[str]] = {}
    for lang in _LANGUAGES["both"]:
        said = [sentence for lines in sentences(lang).values() for sentence in lines]
        for kind in kinds(lang):
            said += [*kind.titles, *kind.sentences, *(label for label, _ in kind.fields)]
        for sentence in said:
            for word in _WRITTEN.findall(sentence.lower()):
                spelled.setdefault(fold(word), Counter())[word] += 1
    return sorted(
        max(counts, key=lambda word: (counts[word], word))
        for word, counts in spelled.items()
        if word in known and word not in names
    )


def _packed() -> bytes:
    """The whole file, before it is compressed."""
    models = {name: _learn(languages) for name, languages in _LANGUAGES.items()}
    heading = {
        "models": {name: model["about"] for name, model in models.items()},
        "written": _written(set(models["both"]["about"]["terms"]["w"])),
    }
    text = json.dumps(heading, ensure_ascii=False, separators=(",", ":")).encode()
    weights = b"".join(model["weights"] for model in models.values())
    return struct.pack("<I", len(text)) + text + weights


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bench.learned", description=__doc__)
    parser.add_argument("--write", action="store_true", help="replace the file in the package")
    options = parser.parse_args(arguments)
    packed = _packed()
    package = Path(str(files("ordo.classify").joinpath(WEIGHTS_FILE)))
    if options.write:
        package.write_bytes(gzip.compress(packed, 9, mtime=0))
        print(f"wrote {package}: {package.stat().st_size} bytes")
        return 0
    same = gzip.decompress(package.read_bytes()) == packed
    print("the same weights as the package" if same else "NOT the weights in the package")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
