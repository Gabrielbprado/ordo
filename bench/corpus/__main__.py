"""`python -m bench.corpus`: check the templates, build the corpus, show one document.

`check` is the gate a template passes before it counts.  It is strict about the things
that would quietly make the benchmark dishonest and that nobody would notice by reading
one render: a document that changes from run to run, a word that gives away that it was
made up, a label that is not in the taxonomy, an id used twice, a template that only ever
writes one text, a file ordo could not have read.

`build` writes the corpus as JSON Lines, and `show` prints one document for a person to
read against the thing it claims to imitate.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import traceback
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path, PurePosixPath
from typing import get_args

from bench.corpus.api import CATEGORIES, MEDIA_TYPES, TRIAGE, Doc, Lang, Template
from bench.corpus.pools import unaccent
from bench.corpus.templates import load_templates, module_names, templates_in
from ordo.extract.text import normalize_text

#: How many seeds `check` renders each template with.  Enough that a section printed one
#: time in five has almost certainly been through the checks at least once.
CHECK_RENDERS = 20

#: Bounds on a document's text, counted after ordo's own normalization so that the padding
#: of a column layout is not mistaken for content.  Under the floor there is nothing to
#: classify; over the ceiling is more than the two pages `pdftotext` is asked for.
MIN_CHARS = 80
MAX_CHARS = 12_000

CORPUS_FILE = "corpus.jsonl"

#: Words that say a document was made up, in both languages.  Matched whole, on text with
#: its accents and case removed, so "FICTÍCIO" is caught and "testemunha" is not.
_MARKER = re.compile(
    r"(?<![a-z])(?:synthetic|samples?|tests?|examples?|lorem|fictitious"
    r"|sintetic[oa]s?|amostras?|testes?|exemplos?|fictici[oa]s?)(?![a-z])"
)

#: A template that reads the clock is a different document tomorrow, and no amount of
#: rendering it twice today will show that.  So the source is searched instead.
_CLOCK = re.compile(r"\.(?:today|now|utcnow)\(|\btime\.\w+\(")

_NAME = r"[a-z0-9]+(?:-[a-z0-9]+)*"
_ROOT = Path(__file__).resolve().parents[2]
_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def marker(text: str) -> str | None:
    """The first word in `text` that marks it as made up, or `None`."""
    found = _MARKER.search(unaccent(text).lower())
    return found.group() if found else None


def problems(template: Template) -> list[str]:
    """Everything wrong with `template`, one sentence each.  Empty means fit for the corpus."""
    found: list[str] = []
    if template.lang not in get_args(Lang):
        found.append(f"unknown language {template.lang!r}")
    if template.category not in (*CATEGORIES, TRIAGE):
        found.append(f"unknown category {template.category!r}")
    prefix = f"{template.lang}/{template.category}/"
    if not re.fullmatch(re.escape(prefix) + _NAME, template.id):
        found.append(f"id {template.id!r} should be {prefix}some-name, lowercase with hyphens")
    if not template.imitates.strip():
        found.append("`imitates` is empty")

    # Twenty renders with the same fault are one finding, not twenty lines.
    seeds: dict[str, list[int]] = {}
    texts: set[str] = set()
    for seed in range(CHECK_RENDERS):
        for problem in _render_problems(template, seed, texts):
            seeds.setdefault(problem, []).append(seed)
    for problem, where in seeds.items():
        more = f" and {len(where) - 1} more" if len(where) > 1 else ""
        found.append(f"{problem} (seed {where[0]}{more})")
    return found


def _render_problems(template: Template, seed: int, texts: set[str]) -> list[str]:
    """What is wrong with one render.  `texts` collects what earlier seeds wrote."""
    try:
        doc, again = template.doc(seed), template.doc(seed)
        found = _doc_problems(doc)
        if doc != again:
            found.append("the same seed rendered two different documents")
        if doc.text in texts:
            found.append("two seeds rendered identical text")
        texts.add(doc.text)
    except Exception as exc:
        # Anything at all: a template that cannot render is the finding, whatever it raised.
        frames = traceback.extract_tb(exc.__traceback__)
        own = [frame for frame in frames if Path(frame.filename).parent == _TEMPLATES_DIR]
        frame = (own or frames)[-1]
        location = f"{Path(frame.filename).name}:{frame.lineno}"
        return [f"render raised {type(exc).__name__}: {exc} at {location}"]
    return found


def _doc_problems(doc: Doc) -> list[str]:
    found: list[str] = []
    length = len(normalize_text(doc.text))
    if length < MIN_CHARS:
        found.append(f"text is shorter than {MIN_CHARS} characters once normalized")
    if length > MAX_CHARS:
        found.append(f"text is longer than {MAX_CHARS} characters once normalized")
    for part, value in (("text", doc.text), ("filename", doc.filename)):
        word = marker(value)
        if word:
            found.append(f"{part} holds the marker word {word!r}")
    if PurePosixPath(doc.filename).name != doc.filename:
        found.append("filename is a path, not a bare name")
    elif not doc.media_type:
        suffix = PurePosixPath(doc.filename).suffix or "no extension"
        found.append(f"filename has {suffix}, and ordo reads only {', '.join(MEDIA_TYPES)}")
    return found


def corpus_lines(templates: Sequence[Template], *, seed: int, renders: int) -> Iterator[str]:
    """The corpus as JSON Lines: `renders` documents per template, seeded from `seed` up."""
    for template in templates:
        for number in range(seed, seed + renders):
            doc = template.doc(number)
            yield json.dumps(
                {
                    "id": template.id,
                    "lang": template.lang,
                    "category": template.category,
                    "hard": template.hard,
                    "held_out": template.held_out,
                    "seed": number,
                    "filename": doc.filename,
                    "media_type": doc.media_type,
                    "text": doc.text,
                },
                ensure_ascii=False,
            )


def _second_process(only: str | None, templates: Sequence[Template]) -> list[str]:
    """What only shows in another interpreter: a document that depends on the process.

    Python salts string hashes per process, so a template that iterates over a set, or
    calls `hash`, writes the same text every time within one run and a different text in
    the next.  Rendering twice here cannot see that.  Building the same documents in a
    child with another hash seed and comparing them can.
    """
    command = [sys.executable, "-m", "bench.corpus", "build", "--renders", str(CHECK_RENDERS)]
    if only:
        command += ["--only", only]
    salt = "2" if os.environ.get("PYTHONHASHSEED") == "1" else "1"
    with tempfile.TemporaryDirectory() as out:
        child = subprocess.run(  # noqa: S603 — a fixed argv: this interpreter, this module
            [*command, "--out", out],
            cwd=_ROOT,
            env={**os.environ, "PYTHONHASHSEED": salt},
            capture_output=True,
            text=True,
            check=False,
        )
        if child.returncode:
            reason = (child.stderr.strip().splitlines() or ["no output"])[-1]
            return [f"a second process could not build the corpus: {reason}"]
        # Split on "\n" alone: `splitlines` would also cut at a U+2028 inside a document.
        theirs = (Path(out) / CORPUS_FILE).read_text(encoding="utf-8").split("\n")[:-1]

    mine = corpus_lines(templates, seed=0, renders=CHECK_RENDERS)
    return [
        f"{template_id}: renders differently in a second process "
        "(iteration over a set, `hash`, or something else that is not the generator)"
        for template_id in changed_ids(mine, theirs)
    ]


def changed_ids(mine: Iterable[str], theirs: Iterable[str]) -> list[str]:
    """Ids of the templates whose documents differ between two builds of one corpus.

    Matched by document, not by position: a module somebody added between the two builds
    would otherwise shift every line after it and accuse the innocent.
    """
    other = _by_document(theirs)
    return sorted(
        {key[0] for key, line in _by_document(mine).items() if other.get(key, line) != line}
    )


def _by_document(lines: Iterable[str]) -> dict[tuple[str, int], str]:
    """Corpus lines keyed by `(template id, seed)`."""
    return {(row["id"], row["seed"]): line for line in lines for row in (json.loads(line),)}


def _module_problems(name: str, templates: Sequence[Template], owners: dict[str, str]) -> list[str]:
    """Problems of one module's templates.  `owners` maps each id seen so far to its module."""
    found: list[str] = []
    path = sys.modules[f"bench.corpus.templates.{name}"].__file__
    source = Path(path).read_text(encoding="utf-8") if path else ""
    clock = _CLOCK.search(source)
    if clock:
        line = source.count("\n", 0, clock.start()) + 1
        found.append(
            f"line {line} reads the clock ({clock.group()}...): a render may depend on the "
            "generator alone, so take dates from pools.date"
        )
    for template in templates:
        if template.held_out != name.startswith("held_out_"):
            found.append(
                f"{template.id}: held_out={template.held_out} in a module named {name}; held-out "
                "templates live in held_out_* modules, and nothing else does"
            )
        if template.id in owners:
            found.append(f"{template.id}: id already used in module {owners[template.id]}")
        owners.setdefault(template.id, name)
        found.extend(f"{template.id}: {problem}" for problem in problems(template))
    return found


def _check(only: str | None) -> int:
    names = [only] if only else module_names()
    checked: list[Template] = []
    owners: dict[str, str] = {}
    total = 0
    for name in names:
        try:
            templates = templates_in(name)
            found = _module_problems(name, templates, owners)
        except Exception as exc:
            # One broken module must not hide what is wrong with the others.
            templates, found = [], [f"could not be checked: {type(exc).__name__}: {exc}"]
        checked.extend(templates)
        total += len(found)
        kinds = Counter(template.category for template in templates)
        mix = ", ".join(f"{category} {count}" for category, count in sorted(kinds.items()))
        hard = sum(template.hard for template in templates)
        size = f"{_count(len(templates), 'template')}, {hard} hard ({mix or 'none'})"
        print(f"{name}: {size}: {_count(len(found), 'problem') if found else 'ok'}")
        _report(found)

    if not total and checked:
        # Only once everything renders: a child that fails for a reason already listed
        # above would say it again, less clearly.
        found = _second_process(only, checked)
        total += len(found)
        if found:
            print("in a second process:")
            _report(found)

    summary = f"{_count(len(names), 'module')}, {_count(len(checked), 'template')}"
    print(f"checked {summary}: {_count(total, 'problem') if total else 'ok'}")
    return 1 if total else 0


def _report(found: Sequence[str]) -> None:
    for problem in found:
        print(f"  FAIL {problem}")


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _build(seed: int, renders: int, out: Path, only: str | None) -> int:
    templates = templates_in(only) if only else load_templates()
    lines = list(corpus_lines(templates, seed=seed, renders=renders))
    out.mkdir(parents=True, exist_ok=True)
    target = out / CORPUS_FILE
    target.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    print(f"wrote {len(lines)} documents from {len(templates)} templates to {target}")
    return 0


def _show(template_id: str, seed: int) -> int:
    known: dict[str, Template] = {}
    unread: list[str] = []
    for name in module_names(private=True):
        try:
            known.update((template.id, template) for template in templates_in(name))
        except Exception as exc:
            # Somebody else's broken module should not stop a writer reading their own, and
            # is only worth a mention when it may be where the missing template lives.
            unread.append(f"could not load {name}: {type(exc).__name__}: {exc}")
    template = known.get(template_id)
    if template is None:
        print(f"no template has the id {template_id!r}; these exist:", file=sys.stderr)
        print(*(f"  {one}" for one in sorted(known)), *unread, sep="\n", file=sys.stderr)
        return 2
    doc = template.doc(seed)
    print(f"id:        {template.id}  (seed {seed})")
    print(f"imitates:  {template.imitates}")
    kind = f"{'hard' if template.hard else 'plain'}{', held out' if template.held_out else ''}"
    print(f"label:     {template.category}, {template.lang}, {kind}")
    print(f"filename:  {doc.filename}  ({doc.media_type})")
    print("-" * 80)
    print(doc.text)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bench.corpus", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    only_help = "one module of bench/corpus/templates, by name"

    check = commands.add_parser("check", help="render every template and say what is wrong")
    check.add_argument("--only", metavar="MODULE", help=only_help)

    build = commands.add_parser("build", help=f"write the corpus to DIR/{CORPUS_FILE}")
    build.add_argument("--seed", type=int, default=0, help="the first seed (default 0)")
    build.add_argument("--renders", type=int, default=5, help="documents per template (default 5)")
    build.add_argument("--out", type=Path, required=True, metavar="DIR")
    build.add_argument("--only", metavar="MODULE", help=only_help)

    show = commands.add_parser("show", help="print one rendered document")
    show.add_argument("template_id", metavar="TEMPLATE_ID")
    show.add_argument("--seed", type=int, default=0)

    args = parser.parse_args(argv)
    # A path is accepted where a module name is wanted: it is what tab completion offers.
    only = Path(args.only).stem if getattr(args, "only", None) else None
    if args.command == "check":
        return _check(only)
    if args.command == "build":
        return _build(args.seed, args.renders, args.out, only)
    return _show(args.template_id, args.seed)


if __name__ == "__main__":
    sys.exit(main())
