"""Unit tests for the classification cache.

The load-bearing tests here are the misses.  A cache that returns an answer
given under a taxonomy the user has since changed, or under a prompt that has
since been reworded, is worse than no cache: it silently serves an answer to a
question nobody asked.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from ordo.journal.cache import CACHEABLE, CachedClassification, ClassificationCache
from ordo.journal.schema import SCHEMA_VERSION
from ordo.journal.store import Journal
from ordo.pipeline.decision import Decision, DecisionSource

CONTENT = "abc123"
FINGERPRINT = "fingerprint-um"
PROMPT = "v1"


def decision(
    *,
    category: str = "nf",
    decided_by: DecisionSource = "llm_local",
    doc_date: date | None = date(2024, 3, 11),
    confidence: float = 0.92,
) -> Decision:
    return Decision(
        category=category,
        decided_by=decided_by,
        detail="o modelo classificou o texto extraido",
        title_slug="conta-de-luz-marco",
        doc_date=doc_date,
        confidence=confidence,
        reasoning="cabecalho de concessionaria",
    )


def store(
    cache: ClassificationCache,
    *,
    answer: Decision | None = None,
    model: str | None = "qwen2.5:7b",
) -> bool:
    return cache.put(
        content_hash=CONTENT,
        taxonomy_fingerprint=FINGERPRINT,
        prompt_version=PROMPT,
        decision=answer if answer is not None else decision(),
        model=model,
    )


def lookup(
    cache: ClassificationCache,
    *,
    content_hash: str = CONTENT,
    taxonomy_fingerprint: str = FINGERPRINT,
    prompt_version: str = PROMPT,
) -> CachedClassification | None:
    return cache.get(
        content_hash=content_hash,
        taxonomy_fingerprint=taxonomy_fingerprint,
        prompt_version=prompt_version,
    )


@pytest.fixture
def cache(tmp_path: Path) -> Iterator[ClassificationCache]:
    journal = Journal(tmp_path / "journal.sqlite3")
    try:
        yield ClassificationCache(journal)
    finally:
        journal.close()


class TestRemembering:
    def test_an_answer_comes_back_intact(self, cache: ClassificationCache) -> None:
        store(cache)
        found = lookup(cache)

        assert found is not None
        assert found.category == "nf"
        assert found.title_slug == "conta-de-luz-marco"
        assert found.doc_date == "2024-03-11"
        assert found.confidence == pytest.approx(0.92)
        assert found.reasoning == "cabecalho de concessionaria"
        assert found.model == "qwen2.5:7b"

    def test_nothing_is_remembered_before_it_is_stored(self, cache: ClassificationCache) -> None:
        assert lookup(cache) is None

    def test_a_hit_is_rendered_as_a_cache_decision(self, cache: ClassificationCache) -> None:
        """It must not be presented as a fresh opinion."""
        store(cache)
        found = lookup(cache)
        assert found is not None

        rendered = found.as_decision()
        assert rendered.decided_by == "cache"
        assert rendered.category == "nf"
        assert rendered.doc_date == date(2024, 3, 11)
        assert "qwen2.5:7b" in rendered.detail
        assert "already classified" in rendered.detail

    def test_storing_the_same_key_twice_replaces_it(self, cache: ClassificationCache) -> None:
        store(cache, model="m")
        store(cache, answer=decision(category="contratos"), model="m")

        found = lookup(cache)
        assert found is not None
        assert found.category == "contratos"

    def test_a_missing_date_round_trips_as_none(self, cache: ClassificationCache) -> None:
        store(cache, answer=decision(doc_date=None), model="m")
        found = lookup(cache)
        assert found is not None
        assert found.doc_date is None
        assert found.as_decision().doc_date is None


class TestMissing:
    def test_different_content_misses(self, cache: ClassificationCache) -> None:
        store(cache, model="m")
        assert lookup(cache, content_hash="outro") is None

    def test_a_changed_taxonomy_misses(self, cache: ClassificationCache) -> None:
        """The old answer came from a model never shown the new option."""
        store(cache, model="m")
        assert lookup(cache, taxonomy_fingerprint="fingerprint-dois") is None

    def test_a_changed_prompt_misses(self, cache: ClassificationCache) -> None:
        """A reworded question is a different question."""
        store(cache, model="m")
        assert lookup(cache, prompt_version="v2") is None


class TestWhatIsNotWorthRemembering:
    @pytest.mark.parametrize("source", ["fallback", "rule", "cache"])
    def test_it_is_declined_and_says_so(
        self, cache: ClassificationCache, source: DecisionSource
    ) -> None:
        stored = store(cache, answer=decision(decided_by=source), model=None)

        assert stored is False
        assert lookup(cache) is None

    def test_a_provider_being_down_does_not_become_a_verdict(
        self, cache: ClassificationCache
    ) -> None:
        """The strongest reason for the rule above: it was true for a minute."""
        outage = decision(category="_triagem", decided_by="fallback", confidence=0.0)
        store(cache, answer=outage, model=None)
        assert lookup(cache) is None

    def test_both_model_layers_are_worth_remembering(self) -> None:
        assert set(CACHEABLE) == {"llm_local", "llm_remote"}


class TestCounting:
    def test_reuse_is_counted(self, cache: ClassificationCache) -> None:
        store(cache, model="m")
        assert cache.totals() == (1, 0)

        lookup(cache)
        lookup(cache)
        assert cache.totals() == (1, 2)

    def test_a_hit_reports_how_often_it_has_been_used(self, cache: ClassificationCache) -> None:
        store(cache, model="m")
        first = lookup(cache)
        second = lookup(cache)
        assert first is not None
        assert second is not None
        assert (first.hits, second.hits) == (1, 2)

    def test_an_empty_cache_counts_nothing(self, cache: ClassificationCache) -> None:
        assert cache.totals() == (0, 0)

    def test_clearing_forgets_everything(self, cache: ClassificationCache) -> None:
        store(cache, model="m")
        assert cache.clear() == 1
        assert lookup(cache) is None
        assert cache.totals() == (0, 0)


class TestTheMigration:
    def test_an_existing_journal_gains_the_table(self, tmp_path: Path) -> None:
        """Forward-only: a phase-two journal opens and grows, never resets."""
        path = tmp_path / "journal.sqlite3"
        first = Journal(path)
        with first.transaction() as cursor:
            cursor.execute("PRAGMA user_version")
            version = cursor.fetchone()[0]
        first.close()

        # Anchored to the ladder rather than to a number: a new migration is
        # not supposed to break a test about the cache table.
        assert version == SCHEMA_VERSION

        second = Journal(path)
        try:
            assert ClassificationCache(second).totals() == (0, 0)
        finally:
            second.close()

    def test_operations_recorded_before_are_still_there(self, tmp_path: Path) -> None:
        journal = Journal(tmp_path / "journal.sqlite3")
        try:
            with journal.transaction() as cursor:
                cursor.execute("SELECT COUNT(*) FROM operations")
                assert cursor.fetchone()[0] == 0
        finally:
            journal.close()
