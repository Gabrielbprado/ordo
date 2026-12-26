"""The pages ordo's weights are learned from, and the command that learns them.

Learning them needs scikit-learn, which the project does not depend on, so what is tested
here is everything around it: the same pages every time, and the file compared or replaced.
"""

from __future__ import annotations

import gzip
import hashlib
from pathlib import Path

import pytest

from bench.corpus.api import Lang
from bench.learned import __main__ as command
from bench.learned.pages import kinds, pages, sentences
from ordo.classify.learned import CLASSES, NOTHING, WEIGHTS_FILE, _learned, fold

LANGUAGES: tuple[Lang, ...] = ("pt", "en")


@pytest.mark.parametrize(
    ("lang", "count", "digest"),
    [("en", 4928, "9b20bd88a8f892e2"), ("pt", 4378, "333581f9cc0abf2c")],
)
def test_the_weights_were_learned_from_exactly_these_pages(
    lang: Lang, count: int, digest: str
) -> None:
    """A new digest means new weights: run `python -m bench.learned --write` and score them."""
    written = [(page.text, page.category) for page in pages(lang, 22, nothing=25)]
    assert len(written) == count
    assert hashlib.sha256(repr(written).encode()).hexdigest()[:16] == digest


@pytest.mark.parametrize("lang", LANGUAGES)
def test_every_category_is_described_in_both_languages(lang: Lang) -> None:
    assert {kind.category for kind in kinds(lang)} == set(CLASSES)
    assert all(sentences(lang).values())


def test_no_invented_person_is_among_the_words_to_show() -> None:
    written = command._written(set(_learned().models["both"].terms["w"]))
    assert {fold(word): word for word in written} == dict(_learned().written)
    assert not {"wilson", "james", "marques"} & set(map(fold, written))


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(command, "files", lambda _name: tmp_path)
    monkeypatch.setattr(command, "_packed", lambda: b"what was learned")
    return tmp_path / WEIGHTS_FILE


def test_the_command_compares_and_changes_nothing(
    package: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    package.write_bytes(gzip.compress(b"something else"))
    before = package.read_bytes()
    assert command.main([]) == 1
    assert "NOT the weights" in capsys.readouterr().out
    assert package.read_bytes() == before


def test_the_command_replaces_them_when_told_to(package: Path) -> None:
    assert command.main(["--write"]) == 0
    first = package.read_bytes()
    assert command.main([]) == 0
    assert command.main(["--write"]) == 0
    assert package.read_bytes() == first


def test_the_class_for_nothing_is_the_one_the_corpus_uses() -> None:
    assert NOTHING == "triage"
