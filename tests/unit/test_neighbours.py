"""Unit tests for answering by resemblance.

The embedder is faked throughout: what is under test is the voting, the
abstention rules and what counts as an example — none of which involve a model.
The one thing that does is covered by `tests/integration/test_neighbours_live`.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from ordo.classify.neighbours import NeighbourLayer
from ordo.errors import ClassificationError
from ordo.journal.embeddings import EmbeddingStore, cosine_similarity
from ordo.journal.store import Journal, PlannedOperation

ALLOWED = ("nf", "boletos", "servico")


class FakeEmbedder:
    """Returns whatever vector it was told to, for the text it was given."""

    model = "fake-embed"

    def __init__(self, vectors: dict[str, list[float]] | None = None) -> None:
        self.vectors = vectors or {}
        self.calls = 0

    def embed(self, text: str) -> list[float]:
        self.calls += 1
        if text not in self.vectors:
            msg = f"no vector for {text!r}"
            raise ClassificationError(msg)
        return self.vectors[text]


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[Journal]:
    with Journal(tmp_path / "journal.sqlite3") as opened:
        yield opened


def file_away(
    journal: Journal,
    store: EmbeddingStore,
    *,
    content_hash: str,
    category: str,
    vector: list[float],
    state: str = "applied",
) -> None:
    """Record an operation in `state` and the vector for its content."""
    record = journal.record(
        PlannedOperation(
            source_path=Path("/tmp/x") / content_hash,
            planned_path=Path("/tmp/y") / content_hash,
            content_hash=content_hash,
            hash_algorithm="sha256",
            size_bytes=1,
            mtime_ns=1,
            category=category,
            decided_by="rule",
            mode="auto",
        ),
        state="awaiting_approval" if state == "rejected" else "pending",
    )
    if state == "applied":
        journal.mark_applied(record.id, applied_path=Path("/tmp/y") / content_hash)
    elif state == "undone":
        journal.mark_applied(record.id, applied_path=Path("/tmp/y") / content_hash)
        journal.mark_undone(record.id)
    elif state == "rejected":
        assert journal.mark_rejected(record.id)
    store.put(content_hash=content_hash, model="fake-embed", vector=vector, redacted=False)


class TestCosine:
    def test_identical_vectors_are_one(self) -> None:
        assert cosine_similarity([1.0, 2.0], [1.0, 2.0]) == pytest.approx(1.0)

    def test_orthogonal_vectors_are_zero(self) -> None:
        assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)

    def test_a_zero_vector_is_not_a_division_by_zero(self) -> None:
        assert cosine_similarity([0.0, 0.0], [1.0, 1.0]) == 0.0

    def test_vectors_of_different_length_do_not_compare(self) -> None:
        """Two embedding models must never meet in the same neighbourhood."""
        assert cosine_similarity([1.0], [1.0, 1.0]) == 0.0


class TestWhatCountsAsAnExample:
    def test_only_applied_operations_teach(self, journal: Journal) -> None:
        store = EmbeddingStore(journal)
        file_away(journal, store, content_hash="a", category="nf", vector=[1.0, 0.0])

        found = store.nearest([1.0, 0.0], model="fake-embed", limit=5)

        assert [one.category for one in found] == ["nf"]

    def test_an_undone_move_stops_teaching(self, journal: Journal) -> None:
        """Undo is a correction, and a correction that kept teaching is a bug."""
        store = EmbeddingStore(journal)
        file_away(
            journal, store, content_hash="a", category="nf", vector=[1.0, 0.0], state="undone"
        )

        assert store.nearest([1.0, 0.0], model="fake-embed", limit=5) == []

    def test_a_rejected_move_stops_teaching(self, journal: Journal) -> None:
        store = EmbeddingStore(journal)
        file_away(
            journal, store, content_hash="a", category="nf", vector=[1.0, 0.0], state="rejected"
        )

        assert store.nearest([1.0, 0.0], model="fake-embed", limit=5) == []

    def test_a_vector_from_another_model_is_never_a_neighbour(self, journal: Journal) -> None:
        store = EmbeddingStore(journal)
        file_away(journal, store, content_hash="a", category="nf", vector=[1.0, 0.0])

        assert store.nearest([1.0, 0.0], model="outro-modelo", limit=5) == []

    def test_the_document_being_classified_is_not_its_own_neighbour(self, journal: Journal) -> None:
        """A file scanned twice would otherwise vote for itself at 1.0."""
        store = EmbeddingStore(journal)
        file_away(journal, store, content_hash="a", category="nf", vector=[1.0, 0.0])

        assert store.nearest([1.0, 0.0], model="fake-embed", limit=5, exclude="a") == []


class TestDeciding:
    def layer(self, journal: Journal, embedder: FakeEmbedder, **kwargs: object) -> NeighbourLayer:
        return NeighbourLayer(
            embedder=embedder,  # type: ignore[arg-type]
            store=EmbeddingStore(journal),
            **kwargs,  # type: ignore[arg-type]
        )

    def test_an_unambiguous_neighbourhood_answers(self, journal: Journal) -> None:
        store = EmbeddingStore(journal)
        for index in range(3):
            file_away(
                journal, store, content_hash=f"n{index}", category="servico", vector=[1.0, 0.0]
            )
        embedder = FakeEmbedder({"escala de servico": [1.0, 0.0]})

        verdict, vector = self.layer(journal, embedder).decide("escala de servico", allowed=ALLOWED)

        assert verdict is not None
        assert verdict.category == "servico"
        assert vector == [1.0, 0.0]

    def test_a_split_neighbourhood_declines(self, journal: Journal) -> None:
        """Two categories at similar distance is where guessing is worst."""
        store = EmbeddingStore(journal)
        file_away(journal, store, content_hash="a", category="nf", vector=[1.0, 0.0])
        file_away(journal, store, content_hash="b", category="boletos", vector=[1.0, 0.02])
        embedder = FakeEmbedder({"documento": [1.0, 0.01]})

        verdict, _ = self.layer(journal, embedder).decide("documento", allowed=ALLOWED)

        assert verdict is None

    def test_a_distant_neighbourhood_declines(self, journal: Journal) -> None:
        """ "Most similar" means nothing among documents that are all unlike this."""
        store = EmbeddingStore(journal)
        file_away(journal, store, content_hash="a", category="nf", vector=[1.0, 0.0])
        embedder = FakeEmbedder({"outra coisa": [0.0, 1.0]})

        verdict, _ = self.layer(journal, embedder).decide("outra coisa", allowed=ALLOWED)

        assert verdict is None

    def test_an_empty_store_declines_without_pretending(self, journal: Journal) -> None:
        embedder = FakeEmbedder({"qualquer": [1.0, 0.0]})

        verdict, vector = self.layer(journal, embedder).decide("qualquer", allowed=ALLOWED)

        assert verdict is None
        assert vector == [1.0, 0.0], "the vector is still worth keeping as an example"

    def test_a_category_deleted_from_the_configuration_is_not_answered(
        self, journal: Journal
    ) -> None:
        """The same closed-set rule the model's answer is held to."""
        store = EmbeddingStore(journal)
        for index in range(3):
            file_away(
                journal, store, content_hash=f"n{index}", category="extinta", vector=[1.0, 0.0]
            )
        embedder = FakeEmbedder({"documento": [1.0, 0.0]})

        verdict, _ = self.layer(journal, embedder).decide("documento", allowed=ALLOWED)

        assert verdict is None

    def test_an_embedder_that_is_down_is_a_missing_optimization_not_a_failure(
        self, journal: Journal
    ) -> None:
        verdict, vector = self.layer(journal, FakeEmbedder()).decide("nada", allowed=ALLOWED)

        assert verdict is None
        assert vector is None

    def test_confidence_falls_as_the_neighbours_get_further_away(self, journal: Journal) -> None:
        """A unanimous neighbourhood at 0.76 is not as certain as one at 0.99."""
        store = EmbeddingStore(journal)
        file_away(journal, store, content_hash="perto", category="servico", vector=[1.0, 0.0])
        near = self.layer(journal, FakeEmbedder({"x": [1.0, 0.0]})).decide("x", allowed=ALLOWED)[0]

        store.clear()
        file_away(journal, store, content_hash="longe", category="servico", vector=[1.0, 0.55])
        far = self.layer(journal, FakeEmbedder({"x": [1.0, 0.0]})).decide("x", allowed=ALLOWED)[0]

        assert near is not None
        assert far is not None
        assert near.confidence > far.confidence

    def test_the_detail_says_what_it_was_based_on(self, journal: Journal) -> None:
        store = EmbeddingStore(journal)
        for index in range(2):
            file_away(
                journal, store, content_hash=f"n{index}", category="servico", vector=[1.0, 0.0]
            )
        embedder = FakeEmbedder({"escala": [1.0, 0.0]})

        verdict, _ = self.layer(journal, embedder).decide("escala", allowed=ALLOWED)

        assert verdict is not None
        decision = verdict.as_decision(model="fake-embed")
        assert decision.decided_by == "neighbours"
        assert "2 of the 2 most similar" in decision.detail
        assert "servico" in decision.detail


class TestTotals:
    def test_a_vector_is_only_usable_once_the_move_was_applied(self, journal: Journal) -> None:
        """In shadow mode the first number grows and the second stays at zero."""
        store = EmbeddingStore(journal)
        store.put(content_hash="a", model="fake-embed", vector=[1.0], redacted=False)

        assert store.totals(model="fake-embed") == (1, 0)

        file_away(journal, store, content_hash="b", category="nf", vector=[1.0])
        assert store.totals(model="fake-embed") == (2, 1)
