"""The scorer: what it counts, what it hides from a classifier, and that it repeats.

The numbers a classifier gets are only worth something if a classifier that cheats, guesses
or gives up cannot look better than it is.  Most of these tests are one such classifier.
"""

from __future__ import annotations

import ast
import random
import re
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from bench import score as scorer
from bench.corpus.api import CATEGORIES, TRIAGE, Doc, Template
from bench.corpus.noise import truncate_like_extraction
from bench.corpus.templates import load_templates
from bench.score import Labelled, Result, Seen, Tally, halves, main, ordo_today, report, score
from ordo.classify.keywords import SLUGS
from ordo.privacy.validators import is_valid_cnpj, is_valid_cpf

ROOT = Path(__file__).resolve().parents[2]
CORPUS = load_templates()


def a_template(name: str, category: str, *, held_out: bool = False, lang: str = "pt") -> Template:
    """A template whose text names it, so that a classifier can be told what it was shown."""

    def render(rng: random.Random) -> Doc:
        return Doc(f"[{name}]   {category}   {rng.random()}", f"{name}.pdf")

    return Template(
        id=f"{lang}/{category}/{name}",
        lang=lang,  # type: ignore[arg-type]
        category=category,
        imitates="a page",
        hard=False,
        held_out=held_out,
        render=render,
    )


SMALL = [
    a_template("a", "bills"),
    a_template("b", "bills"),
    a_template("c", "bills", held_out=True),
    a_template("d", TRIAGE),
    a_template("e", TRIAGE),
    a_template("f", TRIAGE, held_out=True),
]


def always(answer: str) -> scorer.Factory:
    return lambda _documents: lambda _seen: answer


def oracle(_documents: Sequence[Labelled]) -> scorer.Classifier:
    """Right every time: `SMALL` writes the category into the text."""
    return lambda seen: seen.text.split()[1]


class TestCriterion:
    @pytest.mark.parametrize(
        ("factory", "expected"),
        [
            pytest.param(oracle, Tally(correct=6, distractors_left=6), id="right"),
            pytest.param(always(TRIAGE), Tally(triage=6, distractors_left=6), id="gives up"),
            pytest.param(always("bills"), Tally(correct=6, distractors_filed=6), id="one folder"),
            pytest.param(always("reading"), Tally(wrong=6, distractors_filed=6), id="wrong"),
        ],
    )
    def test_each_answer_lands_in_the_count_it_belongs_to(
        self, factory: scorer.Factory, expected: Tally
    ) -> None:
        assert Tally.of(score(factory, SMALL, renders=2)) == expected

    def test_triage_is_neither_correct_nor_wrong(self) -> None:
        tally = Tally.of(score(always(TRIAGE), SMALL, renders=2))
        assert (tally.correct, tally.wrong, tally.filed) == (0, 0, 0)
        assert tally.documents == 6

    def test_a_distractor_left_in_triage_does_not_raise_the_correct_count(self) -> None:
        distractors = [one for one in SMALL if one.category == TRIAGE]
        tally = Tally.of(score(always(TRIAGE), distractors, renders=2))
        assert (tally.correct, tally.documents, tally.distractors) == (0, 0, 6)

    def test_the_report_gives_each_language_and_the_total(self) -> None:
        """Four Portuguese and two English documents, counted by hand."""
        pt = [a_template(name, "bills", held_out=True) for name in "abcd"]
        en = [a_template(name, "bills", held_out=True, lang="en") for name in "ab"]
        other = a_template("z", TRIAGE, held_out=True, lang="en")
        answers = ["bills", "bills", "nothing", TRIAGE, "bills", TRIAGE]
        results = [Result(one, 0, said) for one, said in zip(pt + en, answers, strict=True)]
        text = report([*results, Result(other, 0, "bills")]).split("TUNING")[0]
        lines = {line.split()[0]: " ".join(line.split()) for line in text.splitlines() if line}
        assert lines["pt"] == "pt 4 3 (75.0%) 2 (50.0%) 1 (25.0%) 1 (25.0%) 0 - 1 (33.3%)"
        assert lines["en"] == "en 2 1 (50.0%) 1 (50.0%) 0 (0.0%) 1 (50.0%) 1 1 (100.0%) 1 (50.0%)"
        assert lines["total"] == (
            "total 6 4 (66.7%) 3 (50.0%) 1 (16.7%) 2 (33.3%) 1 1 (100.0%) 2 (40.0%)"
        )
        assert lines["bills"] == "bills 6 4 (66.7%) 3 (50.0%) 1 (16.7%) 2 (33.3%)"


class TestFairness:
    def test_no_template_is_scored_by_a_classifier_that_learned_from_it(self) -> None:
        asked: Counter[str] = Counter()

        def spy(documents: Sequence[Labelled]) -> scorer.Classifier:
            learned = {document.seen.filename for document in documents}
            assert learned

            def classify(seen: Seen) -> str:
                assert seen.filename not in learned
                asked[seen.filename] += 1
                return TRIAGE

            return classify

        score(spy, SMALL, renders=3)
        assert asked == {f"{name}.pdf": 3 for name in "abcdef"}

    def test_nothing_is_ever_learned_from_a_held_out_template(self) -> None:
        learned: set[str] = set()

        def spy(documents: Sequence[Labelled]) -> scorer.Classifier:
            learned.update(document.seen.filename for document in documents)
            return lambda _seen: TRIAGE

        score(spy, SMALL)
        assert learned == {"a.pdf", "b.pdf", "d.pdf", "e.pdf"}

    def test_both_halves_have_every_category_of_the_corpus(self) -> None:
        first, second = halves(one for one in CORPUS if not one.held_out)
        cells = {(lang, category) for lang in ("pt", "en") for category in (*CATEGORIES, TRIAGE)}
        assert not {one.id for one in first} & {one.id for one in second}
        for half in (first, second):
            assert {(one.lang, one.category) for one in half} == cells

    def test_a_classifier_sees_the_text_ordo_would_show_it(self) -> None:
        long = Template(
            id="pt/reading/long",
            lang="pt",
            category="reading",
            imitates="a long page",
            hard=False,
            held_out=True,
            render=lambda rng: Doc(f"coluna        {rng.random()}\n" * 900, "livro.pdf"),
        )
        shown: list[Seen] = []

        def spy(_documents: Sequence[Labelled]) -> scorer.Classifier:
            def classify(seen: Seen) -> str:
                shown.append(seen)
                return TRIAGE

            return classify

        score(spy, [long], renders=1)
        raw = long.doc(0).text
        assert [one.text for one in shown] == [truncate_like_extraction(raw)]
        assert len(shown[0].text) <= 4000 < len(raw)
        assert "  " not in shown[0].text

    def test_an_answer_outside_the_closed_list_is_refused(self) -> None:
        with pytest.raises(ValueError, match="answered 'invoices', which is not a category"):
            score(always("invoices"), SMALL)


class TestCorpus:
    @pytest.mark.parametrize("lang", ["pt", "en"])
    def test_there_are_enough_templates_and_part_of_each_kind_is_held_out(self, lang: str) -> None:
        count = Counter((one.category, one.held_out) for one in CORPUS if one.lang == lang)
        for category in (*CATEGORIES, TRIAGE):
            assert count[category, True] >= 2
            assert count[category, False] >= 2
            minimum = 10 if category == TRIAGE else 3
            assert count[category, True] + count[category, False] >= minimum

    def test_no_document_carries_a_number_that_could_be_somebodys_cpf_or_cnpj(self) -> None:
        def found(pattern: str, valid: Callable[[str], bool], text: str) -> list[str]:
            return [number for number in re.findall(pattern, text) if valid(number)]

        cpf = r"(?<![\d.-])\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?![\d-])"
        cnpj = r"(?<![\d.-])\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?![\d-])"
        assert found(cpf, is_valid_cpf, "CPF 529.982.247-25")  # the published test number
        for template in CORPUS:
            for seed in range(20):
                text = template.doc(seed).text
                assert not found(cpf, is_valid_cpf, text), f"{template.id} seed {seed}"
                assert not found(cnpj, is_valid_cnpj, text), f"{template.id} seed {seed}"


class TestToday:
    def test_without_a_model_nothing_is_filed_in_a_wrong_folder(self) -> None:
        """Only on the templates the keywords were chosen from, so this is no measurement.

        The held-out ones are scored by hand, by someone else, and counted: a test that
        scored them on every run would turn them into tuning templates.
        """
        tuning = [one for one in CORPUS if not one.held_out]
        tally = Tally.of(score(ordo_today, tuning, renders=1))
        assert (tally.wrong, tally.distractors_filed) == (0, 0)
        assert tally.correct >= 0.7 * tally.documents

    def test_the_keywords_know_the_categories_of_the_corpus(self) -> None:
        assert SLUGS == CATEGORIES

    def test_it_is_the_real_cascade_that_answers(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """With a rule that takes PDFs, the answer is that rule's category, in English."""
        monkeypatch.setattr(scorer, "SUGGESTED_RULES", (("pdf", "boletos", ("pdf",)),))
        classify = ordo_today([])
        assert classify(Seen("", "conta.pdf", "application/pdf")) == "bills"
        assert classify(Seen("", "conta.txt", "text/plain")) == TRIAGE


class TestCommand:
    def test_the_same_seed_prints_the_same_report(self, capsys: pytest.CaptureFixture[str]) -> None:
        outputs = []
        for seed in ("0", "0", "1"):
            arguments = ["--seed", seed, "--renders", "1", "--classifier", f"{__name__}:by_length"]
            assert main(arguments) == 0
            outputs.append(capsys.readouterr().out.split("\n", 1)[1])
        assert outputs[0] == outputs[1] != outputs[2]

    def test_the_default_is_ordo_today_and_says_the_documents_are_synthetic(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["--renders", "1"]) == 0
        out = capsys.readouterr().out
        assert out.startswith("classifier bench.score:ordo_today, seed 0, 1 documents per")
        assert "not real-world accuracy" in out

    def test_the_held_out_templates_are_scored_only_when_asked(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["--renders", "1"]) == 0
        out = capsys.readouterr().out
        assert "TUNING" in out
        assert "HELD OUT" not in out
        # With a classifier that reads nothing: these templates are not for a test to score.
        arguments = ["--renders", "1", "--held-out", "--classifier", f"{__name__}:by_length"]
        assert main(arguments) == 0
        assert "HELD OUT: the figures to quote (260 templates)" in capsys.readouterr().out

    def test_one_held_out_set_can_be_scored_alone(self, capsys: pytest.CaptureFixture[str]) -> None:
        # Again with the classifier that reads nothing, and for the same reason.
        arguments = ["--renders", "1", "--classifier", f"{__name__}:by_length"]
        assert main(arguments) == 0
        tuning = capsys.readouterr().out.split("TUNING")[1]
        assert main([*arguments, "--held-out", "held_out_2"]) == 0
        out = capsys.readouterr().out
        assert "held-out templates only from the modules held_out_2*" in out
        assert "HELD OUT: the figures to quote (20 templates)" in out
        # What it learns from, and is scored on besides, stays the same.
        assert out.split("TUNING")[1] == tuning

    @pytest.mark.parametrize(
        ("arguments", "complaint"),
        [
            (["--renders", "0"], "at least 1"),
            (["--held-out", "held_out_9"], "no held-out module starts with 'held_out_9'"),
            (["--held-out", "pt"], "no held-out module starts with 'pt'"),
            (["--classifier", "bench.score"], "cannot load 'bench.score'"),
            (["--classifier", "no_such_module:f"], "cannot load 'no_such_module:f'"),
            (["--classifier", ":f"], "cannot load ':f'"),
            (["--classifier", "bench.corpus.api:TRIAGE"], "is not a function"),
        ],
    )
    def test_a_bad_argument_is_explained(
        self, arguments: list[str], complaint: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit) as stopped:
            main(arguments)
        assert stopped.value.code == 2
        assert complaint in capsys.readouterr().err


def by_length(_documents: Sequence[Labelled]) -> scorer.Classifier:
    """Answers by the length of the text: useless, repeatable, and different for each seed."""
    answers = [*CATEGORIES, TRIAGE]
    return lambda seen: answers[len(seen.text) % len(answers)]


def test_nothing_ordo_ships_imports_the_benchmark() -> None:
    for path in sorted((ROOT / "src").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not any(name.split(".")[0] == "bench" for name in names), path
