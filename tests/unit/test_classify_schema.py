"""Unit tests for the classification contract.

What is under test is mostly what the schema makes *impossible*.  A model that
names a folder which does not exist, proposes a filename fragment that is not a
slug, or claims a confidence outside zero-to-one must fail closed — because the
alternative is a plausible-looking answer that puts a file somewhere the user
never declared.
"""

from __future__ import annotations

import textwrap
from datetime import date
from pathlib import Path

import pytest

from ordo.classify.schema import (
    MAX_REASONING_CHARS,
    Classification,
    Taxonomy,
    build_taxonomy,
)
from ordo.config.loader import parse_config
from ordo.config.models import TRIAGE_SLUG, Config
from ordo.errors import ClassificationError


def config_with(home: Path, *categories: tuple[str, str]) -> Config:
    body = textwrap.dedent(f"""
        version = 1

        [triage]
        destination = "{home}/Documentos/_triagem"
    """).lstrip()
    for slug, label in categories:
        body += textwrap.dedent(f"""
            [[categories]]
            slug = "{slug}"
            label = "{label}"
            destination = "{home}/Documentos/{slug}"
        """)
    return parse_config(body)


@pytest.fixture
def taxonomy(tmp_path: Path) -> Taxonomy:
    return build_taxonomy(
        config_with(tmp_path, ("nf", "Notas fiscais"), ("contratos", "Contratos"))
    )


def answer(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "destination": "nf",
        "title_slug": "conta-de-luz-marco",
        "confidence": 0.87,
    }
    payload.update(overrides)
    return payload


class TestTheClosedSet:
    def test_the_declared_categories_and_triage_are_the_whole_set(self, taxonomy: Taxonomy) -> None:
        assert taxonomy.slugs == ("nf", "contratos", TRIAGE_SLUG)

    def test_triage_is_always_present_even_with_no_categories(self, tmp_path: Path) -> None:
        """A model that is unsure must be able to say so in the same field."""
        empty = build_taxonomy(config_with(tmp_path))
        assert empty.slugs == (TRIAGE_SLUG,)

    def test_a_declared_destination_is_accepted(self, taxonomy: Taxonomy) -> None:
        assert taxonomy.validate(answer()).destination == "nf"

    def test_an_invented_destination_is_rejected(self, taxonomy: Taxonomy) -> None:
        """The point of the whole package, in one assertion."""
        with pytest.raises(ClassificationError, match="destination"):
            taxonomy.validate(answer(destination="~/Documentos/onde-eu-quiser"))

    def test_a_plausible_but_undeclared_slug_is_rejected(self, taxonomy: Taxonomy) -> None:
        with pytest.raises(ClassificationError):
            taxonomy.validate(answer(destination="notas-fiscais"))

    def test_triage_is_a_valid_answer(self, taxonomy: Taxonomy) -> None:
        assert taxonomy.validate(answer(destination=TRIAGE_SLUG)).destination == TRIAGE_SLUG

    def test_the_schema_handed_to_a_provider_lists_the_destinations(
        self, taxonomy: Taxonomy
    ) -> None:
        """A provider enforcing this rejects most bad answers before we see one."""
        schema = taxonomy.json_schema()
        assert schema["properties"]["destination"]["enum"] == ["nf", "contratos", TRIAGE_SLUG]
        assert set(schema["required"]) == {"destination", "title_slug", "confidence"}
        assert schema.get("additionalProperties") is False


class TestTheOtherFields:
    def test_a_well_formed_answer_round_trips(self, taxonomy: Taxonomy) -> None:
        result = taxonomy.validate(
            answer(doc_date="2024-03-11", reasoning="cabecalho de concessionaria")
        )
        assert result.doc_date == date(2024, 3, 11)
        assert result.confidence == pytest.approx(0.87)
        assert result.reasoning == "cabecalho de concessionaria"

    def test_the_date_is_optional_because_documents_often_have_none(
        self, taxonomy: Taxonomy
    ) -> None:
        assert taxonomy.validate(answer()).doc_date is None

    @pytest.mark.parametrize(
        "bad",
        ["Conta De Luz", "conta_de_luz", "conta de luz", "-conta", "conta-", "ab", "a" * 61, ""],
    )
    def test_a_slug_that_is_not_a_slug_is_rejected(self, taxonomy: Taxonomy, bad: str) -> None:
        """It is interpolated into a filename; narrow it here and again later."""
        with pytest.raises(ClassificationError, match="title_slug"):
            taxonomy.validate(answer(title_slug=bad))

    @pytest.mark.parametrize("bad", [-0.1, 1.5, 2])
    def test_a_confidence_outside_the_range_is_rejected(
        self, taxonomy: Taxonomy, bad: float
    ) -> None:
        with pytest.raises(ClassificationError, match="confidence"):
            taxonomy.validate(answer(confidence=bad))

    def test_an_essay_in_the_reasoning_is_rejected(self, taxonomy: Taxonomy) -> None:
        """The field explains a decision; it is not somewhere to put the document."""
        with pytest.raises(ClassificationError, match="reasoning"):
            taxonomy.validate(answer(reasoning="x" * (MAX_REASONING_CHARS + 1)))

    def test_an_extra_field_is_rejected(self, taxonomy: Taxonomy) -> None:
        with pytest.raises(ClassificationError):
            taxonomy.validate(answer(destination_path="/etc/passwd"))

    def test_a_missing_required_field_is_rejected(self, taxonomy: Taxonomy) -> None:
        with pytest.raises(ClassificationError, match="confidence"):
            taxonomy.validate({"destination": "nf", "title_slug": "conta-de-luz"})

    def test_something_that_is_not_an_object_at_all_is_rejected(self, taxonomy: Taxonomy) -> None:
        with pytest.raises(ClassificationError):
            taxonomy.validate("desculpe, nao consegui classificar")


class TestTheRejectionMessage:
    def test_it_names_the_field_and_what_was_expected(self, taxonomy: Taxonomy) -> None:
        """It goes back into a retry prompt, so it is written for the model."""
        with pytest.raises(ClassificationError) as caught:
            taxonomy.validate(answer(destination="inventado"))
        message = str(caught.value)
        assert "destination" in message
        assert "nf" in message

    def test_several_problems_are_reported_together(self, taxonomy: Taxonomy) -> None:
        with pytest.raises(ClassificationError) as caught:
            taxonomy.validate(answer(title_slug="NAO", confidence=9))
        message = str(caught.value)
        assert "title_slug" in message
        assert "confidence" in message


class TestTheFingerprint:
    def test_it_is_stable_for_the_same_taxonomy(self, tmp_path: Path) -> None:
        first = build_taxonomy(config_with(tmp_path, ("nf", "Notas")))
        second = build_taxonomy(config_with(tmp_path, ("nf", "Notas")))
        assert first.fingerprint == second.fingerprint

    def test_reordering_categories_does_not_change_it(self, tmp_path: Path) -> None:
        """Order changes nothing about which answers are possible."""
        first = build_taxonomy(config_with(tmp_path, ("nf", "Notas"), ("contratos", "Contratos")))
        second = build_taxonomy(config_with(tmp_path, ("contratos", "Contratos"), ("nf", "Notas")))
        assert first.fingerprint == second.fingerprint

    def test_adding_a_category_changes_it(self, tmp_path: Path) -> None:
        """Which is what stops the cache returning answers from a taxonomy
        that no longer exists."""
        before = build_taxonomy(config_with(tmp_path, ("nf", "Notas")))
        after = build_taxonomy(config_with(tmp_path, ("nf", "Notas"), ("boletos", "Boletos")))
        assert before.fingerprint != after.fingerprint

    def test_renaming_a_label_does_not_change_it(self, tmp_path: Path) -> None:
        """A label is prose for the prompt; the set of answers is unchanged."""
        before = build_taxonomy(config_with(tmp_path, ("nf", "Notas fiscais")))
        after = build_taxonomy(config_with(tmp_path, ("nf", "Documentos fiscais")))
        assert before.fingerprint == after.fingerprint


def test_the_open_model_exists_for_typing_and_tests() -> None:
    """`Classification` is the shape; the generated model is the gate."""
    value = Classification(destination="qualquer-coisa", title_slug="abc", confidence=0.5)
    assert value.destination == "qualquer-coisa"
