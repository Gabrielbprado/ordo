"""`python -m bench.score`: how often a classifier files a document, and how often wrongly.

The criterion, which `Tally` below implements and bench/README.md explains:

* A document of one of the seven categories ends in exactly one of three ways.  **Correct**:
  filed in its own category.  **Wrong**: filed in another.  **Triage**: not filed.  The three
  add up to all such documents, and triage is neither correct nor wrong.
* A distractor, which belongs in no category, is counted apart: **filed**, which is an error
  and the worst one, or left in triage.  It never adds to "correct".

A classifier is anything that can be built from labelled documents and then answers with a
category or `TRIAGE`; one that needs no documents ignores them.  It is shown the text ordo
would show it, normalized and cut, with the file's name and media type, and nothing else.

It is never asked about a render of a template it was built from.  The held-out templates
are scored by a classifier built from all the tuning ones.  The tuning templates are scored
in two halves, each by a classifier built from the other half.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from bench.corpus.api import CATEGORIES, TRIAGE, Template
from bench.corpus.noise import truncate_like_extraction
from bench.corpus.pools import columns
from bench.corpus.templates import module_names, templates_in
from ordo.classify.keywords import declared_slugs
from ordo.classify.layer import KeywordLayer
from ordo.cli.template import render_config
from ordo.config.defaults import SUGGESTED_CATEGORIES, SUGGESTED_RULES
from ordo.config.loader import parse_config
from ordo.config.models import TRIAGE_SLUG, Config
from ordo.extract.base import ExtractedText, FileProbe
from ordo.extract.runner import ExtractionOutcome
from ordo.pipeline.decision import FileCandidate
from ordo.pipeline.router import route

__all__ = ["Classifier", "Factory", "Labelled", "Result", "Seen", "Tally", "ordo_today", "score"]


@dataclass(frozen=True, slots=True)
class Seen:
    """Everything a classifier is shown about one document."""

    text: str
    filename: str
    media_type: str


@dataclass(frozen=True, slots=True)
class Labelled:
    """A document a classifier may learn from, with its right answer."""

    seen: Seen
    category: str


#: Answers with a key of `CATEGORIES`, or with `TRIAGE` when it is not sure.
Classifier = Callable[[Seen], str]
#: Builds a classifier from the documents it may learn from.
Factory = Callable[[Sequence[Labelled]], Classifier]


@dataclass(frozen=True, slots=True)
class Result:
    """What a classifier answered for one document."""

    template: Template
    seed: int
    answer: str


@dataclass(frozen=True, slots=True)
class Tally:
    """The five counts every figure in the report is made of."""

    correct: int = 0
    wrong: int = 0
    triage: int = 0
    distractors_filed: int = 0
    distractors_left: int = 0

    @classmethod
    def of(cls, results: Iterable[Result]) -> Tally:
        correct = wrong = triage = distractors_filed = distractors_left = 0
        for result in results:
            left = result.answer == TRIAGE
            if result.template.category == TRIAGE:
                distractors_left += left
                distractors_filed += not left
            elif left:
                triage += 1
            elif result.answer == result.template.category:
                correct += 1
            else:
                wrong += 1
        return cls(correct, wrong, triage, distractors_filed, distractors_left)

    @property
    def filed(self) -> int:
        """Documents of the seven categories that were filed, rightly or not."""
        return self.correct + self.wrong

    @property
    def documents(self) -> int:
        """Documents that belong in one of the seven categories."""
        return self.filed + self.triage

    @property
    def distractors(self) -> int:
        return self.distractors_filed + self.distractors_left


# --- running a classifier over the corpus --------------------------------------------------


def _seen(template: Template, seed: int) -> Seen:
    doc = template.doc(seed)
    return Seen(truncate_like_extraction(doc.text), doc.filename, doc.media_type)


def halves(templates: Iterable[Template]) -> tuple[list[Template], list[Template]]:
    """`templates` in two halves, each with its share of every language and category."""
    split: tuple[list[Template], list[Template]] = ([], [])
    placed: dict[tuple[str, str], int] = {}
    for template in sorted(templates, key=lambda one: one.id):
        cell = (template.lang, template.category)
        split[placed.get(cell, 0) % 2].append(template)
        placed[cell] = placed.get(cell, 0) + 1
    return split


def score(
    factory: Factory, templates: Sequence[Template], *, seed: int = 0, renders: int = 5
) -> list[Result]:
    """Every document of `templates`, answered by a classifier that never saw its template."""
    seeds = range(seed, seed + renders)
    tuning = [template for template in templates if not template.held_out]
    first, second = halves(tuning)
    results: list[Result] = []
    for learn_from, ask_about in (
        (second, first),
        (first, second),
        (tuning, [template for template in templates if template.held_out]),
    ):
        classify = factory(
            [Labelled(_seen(one, number), one.category) for one in learn_from for number in seeds]
        )
        for template in ask_about:
            for number in seeds:
                answer = classify(_seen(template, number))
                if answer not in CATEGORIES and answer != TRIAGE:
                    msg = f"the classifier answered {answer!r}, which is not a category or triage"
                    raise ValueError(msg)
                results.append(Result(template, number, answer))
    return sorted(results, key=lambda one: (one.template.id, one.seed))


# --- what ordo does today ------------------------------------------------------------------


#: Never written to: `route` only decides, and no file of the corpus exists.
_ROOT: Final = Path("/mnt/ordo-bench")


def _config_from_init() -> Config:
    """The configuration `ordo init --yes` writes, read back the way every command reads it."""
    return parse_config(
        render_config(
            home=_ROOT,
            watch_paths=[_ROOT / "Downloads"],
            triage=_ROOT / "Documents/_triagem",
            categories=[
                (slug, label, _ROOT / "Documents" / where, description)
                for slug, label, where, description in SUGGESTED_CATEGORIES
            ],
            rules=SUGGESTED_RULES,
        )
    )


def _as_extracted(seen: Seen, path: Path) -> ExtractionOutcome:
    """`seen` as ordo's extraction would report it.  Its text is already cleaned and cut."""
    size = len(seen.text.encode())
    probe = FileProbe(
        path, size, path.suffix.lstrip("."), seen.media_type, seen.media_type, b"", is_binary=False
    )
    text = ExtractedText(seen.text, "bench", "1", seen.media_type)
    return ExtractionOutcome(probe, text, None, (), None, 0)


def ordo_today(_documents: Sequence[Labelled]) -> Classifier:
    """ordo as `ordo init` leaves it, with no language model: its rules, then its keywords.

    This is the cascade `ordo run` goes through, and not a copy of it.  The one thing
    replaced is reading the file, because the corpus has text and no files.
    """
    config = _config_from_init()
    slugs = declared_slugs(config)
    canonical = {portuguese: english for english, portuguese in CATEGORIES.items()}
    canonical[TRIAGE_SLUG] = TRIAGE

    def classify(seen: Seen) -> str:
        content = KeywordLayer(
            slugs=slugs, read=lambda path: _as_extracted(seen, path), digest=lambda _path: ""
        )
        candidate = FileCandidate(
            path=_ROOT / seen.filename, size_bytes=len(seen.text.encode()), mtime_ns=0
        )
        slug = route(candidate, config, content=content).decision.category
        return canonical.get(slug, slug)

    return classify


# --- the report ----------------------------------------------------------------------------


def _share(part: int, whole: int) -> str:
    return f"{part} ({100 * part / whole:.1f}%)" if whole else "-"


_OUTCOMES: Final = ("documents", "filed", "correct", "wrong", "triage")
_ERRORS: Final = ("distractors", "distractors filed", "errors among all filed")


def _row(name: str, results: Sequence[Result]) -> list[str]:
    """One line of the report, under `_OUTCOMES` and then `_ERRORS`."""
    tally = Tally.of(results)
    errors = tally.wrong + tally.distractors_filed
    return [
        name,
        str(tally.documents),
        *(_share(n, tally.documents) for n in (tally.filed, tally.correct, tally.wrong)),
        _share(tally.triage, tally.documents),
        str(tally.distractors),
        _share(tally.distractors_filed, tally.distractors),
        _share(errors, tally.filed + tally.distractors_filed),
    ]


def report(results: Sequence[Result]) -> str:
    """The whole report: per language and in total, then per category, for each split it has."""
    blocks = []
    for held_out, title in (
        (True, "HELD OUT: the figures to quote"),
        (False, "TUNING: optimistic, because keywords may be chosen by reading these"),
    ):
        part = [one for one in results if one.template.held_out == held_out]
        if not part:
            continue
        rows = [["", *_OUTCOMES, *_ERRORS]]
        for lang in ("pt", "en"):
            rows.append(_row(lang, [one for one in part if one.template.lang == lang]))
        rows.append(_row("total", part))
        by_category = [["", *_OUTCOMES]]
        for category in CATEGORIES:
            row = _row(category, [one for one in part if one.template.category == category])
            by_category.append(row[: 1 + len(_OUTCOMES)])
        count = len({one.template.id for one in part})
        blocks += [
            f"{title} ({count} templates)",
            columns(rows, align="lrrrrrrrr"),
            columns(by_category, align="lrrrrr"),
        ]
    return "\n\n".join(blocks)


def load_factory(name: str) -> Factory:
    """The function that `module:function` names."""
    module, _, attribute = name.partition(":")
    try:
        found = getattr(importlib.import_module(module), attribute)
    except (ImportError, AttributeError, ValueError) as exc:
        msg = f"cannot load {name!r} as module:function: {exc}"
        raise ValueError(msg) from exc
    if not callable(found):
        msg = f"{name!r} is not a function"
        raise ValueError(msg)
    factory: Factory = found
    return factory


#: How the name of every held-out module begins, so as a prefix it means all of them.
_HELD_OUT: Final = "held_out_"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m bench.score",
        description="Score a classifier against the synthetic corpus. See bench/README.md.",
    )
    parser.add_argument(
        "--classifier",
        default="bench.score:ordo_today",
        metavar="MODULE:FUNCTION",
        help="builds the classifier to score (default: ordo as it is, with no language model)",
    )
    parser.add_argument("--seed", type=int, default=0, help="the first seed (default 0)")
    parser.add_argument("--renders", type=int, default=5, help="documents per template (default 5)")
    parser.add_argument(
        "--held-out",
        nargs="?",
        const=_HELD_OUT,
        metavar="PREFIX",
        help="also score the held-out templates: for a finished classifier, not while tuning it. "
        "PREFIX keeps only the held-out modules whose name starts with it, such as held_out_2",
    )
    args = parser.parse_args(argv)
    if args.renders < 1:
        parser.error("--renders must be at least 1")
    try:
        factory = load_factory(args.classifier)
    except ValueError as exc:
        parser.error(str(exc))

    templates = [
        one
        for name in module_names()
        for one in templates_in(name)
        if not one.held_out or (args.held_out is not None and name.startswith(args.held_out))
    ]
    if args.held_out is not None and not any(one.held_out for one in templates):
        parser.error(f"no held-out module starts with {args.held_out!r}")
    results = score(factory, templates, seed=args.seed, renders=args.renders)
    print(f"classifier {args.classifier}, seed {args.seed}, {args.renders} documents per template")
    if args.held_out not in (None, _HELD_OUT):
        print(f"held-out templates only from the modules {args.held_out}*")
    print(f"\n{report(results)}\n")
    print("correct + wrong + triage = documents, and triage is neither correct nor wrong.")
    print("Synthetic documents: not real-world accuracy. The criterion is in bench/README.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
