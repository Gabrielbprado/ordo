"""Weighing a whole page, when no phrase settles what it is.

The weights are made by `bench.learned`, and whether they are good is for `bench.score` to
say.  What is tested here is when their answer counts, what the page itself can say against
it, and what of it a person gets to read.  Every text is invented.
"""

from __future__ import annotations

import re
import time
from importlib.resources import files

import pytest

from ordo.classify import keywords
from ordo.classify.keywords import SLUGS, read_words
from ordo.classify.learned import (
    CLASSES,
    FEATURES,
    NOTHING,
    WEIGHTS_FILE,
    Opinion,
    _learned,
    fold,
    read_likeness,
)

STORY = (
    "Capítulo 1\nA casa do rio\n\nNaquela manhã o menino acordou cedo e foi até o rio. A avó "
    "dizia que as águas guardavam histórias, e ele queria ouvir uma.\nCaminhou devagar, com "
    "medo de acordar os pássaros. Quando chegou à margem, o barco não estava mais lá.\n"
)
PANCAKES = (
    "Pancakes for four\n\nIngredients\n2 cups of flour\n2 eggs\n1 cup of milk\n\nSteps\n"
    "1. Mix the flour and the eggs.\n2. Add the milk and stir.\n3. Heat the pan.\n"
)
TILL = (
    "CORNER SHOP\nThank you\nPaid by card 12.00\nChange 0.00\nReceipt number 22\n"
    "Payment received in full\n"
)
MANUAL = (
    "Instruction manual\nQuick start guide\nBefore first use, read all safety instructions.\n"
    "1. Remove the lid.\n2. Turn the handle.\n3. Press the red button.\nTroubleshooting\n"
)
LETTER = (
    "Hello, it was good to see you. We talk again next week.\n"
    "Say hi to the others, and bring the blue umbrella when you come.\n"
)
#: What makes a page long enough to be weighed, and says nothing about it.
MORE = f"\n{LETTER}"


def _opinion(category: str, share: float, *, agreed: bool = True) -> Opinion:
    return Opinion(category, share, agreed, {"w": {}}, ())


def _the_models_say(monkeypatch: pytest.MonkeyPatch, opinion: Opinion) -> None:
    monkeypatch.setattr(keywords, "read_likeness", lambda _text: opinion)


# -- the weights --------------------------------------------------------------


def test_the_weights_come_with_ordo_and_know_its_categories() -> None:
    assert files("ordo.classify").joinpath(WEIGHTS_FILE).is_file()
    assert set(CLASSES) == {*SLUGS, NOTHING}
    for model in _learned().models.values():
        rows = sum(len(terms) for terms in model.terms.values())
        assert len(model.weights) == rows * len(CLASSES)
        assert set(model.terms) == set(FEATURES)


def test_the_shares_of_a_page_add_up_to_one() -> None:
    counted = {part: dict.fromkeys(read(STORY), 1) for part, read in FEATURES.items()}
    for model in _learned().models.values():
        assert sum(model.shares(counted)) == pytest.approx(1)


@pytest.mark.parametrize("text", ["", "\n\n", "123 456", "ж 漢字 \x00 🙂", "_" * 5000])
def test_a_page_with_no_word_it_knows_is_left_alone(text: str) -> None:
    assert read_words(text) is None


# -- when the answer counts ---------------------------------------------------


def test_a_page_no_phrase_settles_is_weighed() -> None:
    verdict = read_words(STORY)
    assert verdict is not None
    assert (verdict.category, verdict.weighed) == ("reading", True)


@pytest.mark.usefixtures("phrases_alone")
def test_without_the_weights_it_would_wait() -> None:
    assert read_words(STORY) is None


@pytest.mark.parametrize("text", [PANCAKES, LETTER], ids=["recipe", "letter"])
def test_a_page_that_belongs_nowhere_waits(text: str) -> None:
    assert read_words(text) is None


@pytest.mark.parametrize(
    ("opinion", "sure"),
    [
        (_opinion("contracts", 0.8), True),
        (_opinion("contracts", 0.79), False),
        (_opinion("contracts", 0.99, agreed=False), False),
        (_opinion("reading", 0.6), True),
        (_opinion("reading", 0.59), False),
        (_opinion("reading", 0.99, agreed=False), False),
        (_opinion("receipts", 1.0), False),
        (_opinion(NOTHING, 1.0), False),
    ],
)
def test_how_sure_it_must_be(monkeypatch: pytest.MonkeyPatch, opinion: Opinion, sure: bool) -> None:
    assert opinion.is_sure is sure
    _the_models_say(monkeypatch, opinion)
    verdict = read_words(LETTER)
    assert (verdict.category if verdict else None) == (opinion.category if sure else None)


@pytest.mark.parametrize(
    "note",
    [
        "Extrato de baunilha 30 ml R$ 12,00\n",
        "You owe me $50.00 for pizza, please pay by Friday\n",
    ],
)
def test_a_short_note_waits_though_the_models_are_sure(note: str) -> None:
    assert read_likeness(note).is_sure
    assert read_words(note) is None


def test_how_long_a_page_must_be(monkeypatch: pytest.MonkeyPatch) -> None:
    _the_models_say(monkeypatch, _opinion("contracts", 1.0))
    assert read_words("word " * 19) is None
    assert read_words("word " * 20) is not None


def test_a_receipt_waits_however_much_it_looks_like_one() -> None:
    likeness = read_likeness(TILL)
    assert likeness.category == "receipts"
    assert likeness.share > 0.95
    assert read_words(TILL) is None


@pytest.mark.parametrize(
    ("category", "text"),
    [
        ("bills", "Water for March\nDue date 14 April\n"),
        ("bills", "Water for March\nAmount due 40.00\nPAID MARCH 12, 2024\n"),
        ("statements", "Your account in March\nBalance and deposits\n"),
        ("contracts", "Name: ________\n" * 5),
    ],
    ids=["no amount", "paid", "no amount in a statement", "blank form"],
)
def test_the_page_can_say_otherwise(
    monkeypatch: pytest.MonkeyPatch, category: str, text: str
) -> None:
    _the_models_say(monkeypatch, _opinion(category, 1.0))
    assert read_words(f"{text}{MORE}") is None


def test_the_phrases_come_first(monkeypatch: pytest.MonkeyPatch) -> None:
    lease = "Rental agreement\nThe Landlord and the Tenant agree\nMonthly rent\nSecurity deposit\n"
    _the_models_say(monkeypatch, _opinion("bills", 1.0))
    verdict = read_words(f"{lease}Governed by the laws of Ohio\n")
    assert verdict is not None
    assert (verdict.category, verdict.weighed) == ("contracts", False)


@pytest.mark.parametrize(
    ("opinion", "kept"),
    [
        (_opinion(NOTHING, 0.75), False),
        (_opinion(NOTHING, 0.74), True),
        (_opinion("bills", 1.0), True),
    ],
)
def test_only_a_manual_can_be_taken_back(
    monkeypatch: pytest.MonkeyPatch, opinion: Opinion, kept: bool
) -> None:
    _the_models_say(monkeypatch, opinion)
    verdict = read_words(MANUAL)
    assert (verdict is not None and verdict.category == "manuals") is kept


# -- what it says about it ----------------------------------------------------


def test_it_names_whole_words_as_people_write_them() -> None:
    verdict = read_words(STORY)
    assert verdict is not None
    assert verdict.detail.startswith("weighed the whole page, and these words counted most: ")
    assert "capítulo" in verdict.phrases
    assert set(verdict.phrases) <= set(re.findall(r"\w+", STORY.lower()))


def test_a_name_on_the_page_is_never_repeated() -> None:
    """The models learned from pages with invented names, so they know a few."""
    known = _learned().models["both"].terms["w"]
    names = [name for name in ("wilson", "james", "marques") if name in known]
    assert names, "none of these is known, so this proves nothing"
    text = " ".join(names) + "\n" + STORY
    said = " ".join(read_likeness(text).words())
    assert said
    assert not [name for name in names if name in said]


def test_it_says_so_when_there_is_no_word_to_name(monkeypatch: pytest.MonkeyPatch) -> None:
    _the_models_say(monkeypatch, _opinion("contracts", 1.0))
    verdict = read_words(LETTER)
    assert verdict is not None
    assert verdict.detail == "weighed the whole page, and no single word stood out"


# -- how a page is read -------------------------------------------------------


def test_accents_capitals_and_digits_do_not_matter() -> None:
    assert fold("LOCAÇÃO nº 2041") == "locacao nº 0"
    assert fold("Locac\u0327a\u0303o") == "locacao"


def test_a_bad_scan_leaves_most_pieces_of_a_word() -> None:
    whole, damaged = set(FEATURES["c"]("agreement")), set(FEATURES["c"]("agreernent"))
    assert {"<agr", "agre", "gree", "ent>"} <= whole & damaged


def test_the_layout_is_read_too() -> None:
    marks = set(FEATURES["s"]("Total: R$ 10,00\n01/02/2024  5,00\nName: ______\nWhat is it?\n"))
    assert {"money>=2", "dates>=1", "colon>=0.3", "blank>=1", "questions>=1"} <= marks


def test_a_very_long_page_does_not_take_long() -> None:
    text = (STORY + MANUAL + TILL) * 500
    read_likeness(STORY)
    start = time.perf_counter()
    read_likeness(text)
    assert time.perf_counter() - start < 5
