"""Answering by resemblance to what you already filed.

The cascade's expensive step is asking a language model to read a document and
choose a category.  For most of what lands in a downloads folder that question
has already been answered — not about these exact bytes, which is what the
cache covers, but about a document very much like them.  The eleventh duty
roster of the year is not a new question.

So this layer embeds the excerpt with a local embedding model, compares it
against the documents already filed, and answers when the neighbourhood is
unambiguous.  It sits **before** the classifier and after the cache, because it
costs one small embedding where the classifier costs a full generation.

**What it learns from is what you let stand.**  The examples are operations in
state `applied` — moves that happened and were not undone or rejected. That is
the point of putting it after `ordo review` rather than before it: a rejection
is a correction, and a layer that learned from proposals rather than outcomes
would keep repeating whatever it got wrong the first time.

**It abstains far more readily than it answers**, and the three conditions are
all necessary. The nearest neighbour has to be genuinely close, or "most
similar" means nothing among documents that are all unlike this one. The
neighbours have to agree, because two categories at similar distance is the
case where guessing is worst. And the winning category has to still exist in
the configuration, since a slug that was deleted is not a destination — the
same rule the model's answer is held to, for the same reason.

When any of those fails, this returns `None`, the classifier is asked, and
nothing is lost but a few milliseconds.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass

from ordo.classify.embed import Embedder
from ordo.classify.providers import CloudModelError
from ordo.errors import OrdoError
from ordo.journal.embeddings import EmbeddingStore, Neighbour
from ordo.pipeline.decision import Decision

__all__ = ["NeighbourLayer", "NeighbourVerdict"]


@dataclass(frozen=True, slots=True)
class NeighbourVerdict:
    """A resemblance answer, with the evidence that produced it."""

    category: str
    confidence: float
    neighbours: tuple[Neighbour, ...]

    def as_decision(self, *, model: str) -> Decision:
        """Render as a decision that says what it was based on.

        The detail names the count and the closest distance rather than saying
        "similar documents", because `ordo explain` is read by somebody asking
        why a file went somewhere, and "three of four nearest at 0.89" is an
        answer they can check against their own folders.
        """
        agreeing = sum(1 for one in self.neighbours if one.category == self.category)
        closest = max((one.similarity for one in self.neighbours), default=0.0)
        return Decision(
            category=self.category,
            decided_by="neighbours",
            detail=(
                f"{agreeing} of the {len(self.neighbours)} most similar documents "
                f"you filed went to '{self.category}' (closest {closest:.2f}, {model})"
            ),
            confidence=self.confidence,
        )


@dataclass(frozen=True, slots=True)
class NeighbourLayer:
    """Decide by resemblance, or decline to."""

    embedder: Embedder
    store: EmbeddingStore
    #: How many neighbours vote.  Small on purpose: a downloads folder holds
    #: a handful of examples per kind, and a wide window reaches past them into
    #: documents that merely share a vocabulary.
    count: int = 5
    #: How close the nearest has to be before any of this means anything.
    threshold: float = 0.75
    #: What share of the similarity-weighted vote the winner needs.
    agreement: float = 0.6

    def decide(
        self, excerpt: str, *, allowed: Collection[str], skip: str | None = None
    ) -> tuple[
        NeighbourVerdict | None,
        list[float] | None,
    ]:
        """Return `(verdict or None, the excerpt's vector or None)`.

        The vector comes back even when the verdict does not, because the
        caller stores it either way: a document nobody could place today is
        exactly the example that places the next one, and computing it twice
        would be paying for the same embedding to answer and to learn.

        Raises `CloudModelError` when the embedding model runs on Ollama's
        servers.  That is a configuration to correct, not an optimization to do
        without, so the person has to see it.
        """
        try:
            vector = self.embedder.embed(excerpt)
        except CloudModelError:
            raise
        except OrdoError:
            # An embedding model that is down is a missing optimization, not a
            # failure: the classifier is still there and still answers.
            return None, None

        neighbours = self.store.nearest(
            vector, model=self.embedder.model, limit=self.count, exclude=skip
        )
        return self._verdict(neighbours, allowed=allowed), vector

    def _verdict(
        self, neighbours: list[Neighbour], *, allowed: Collection[str]
    ) -> NeighbourVerdict | None:
        if not neighbours or neighbours[0].similarity < self.threshold:
            return None

        # Only neighbours that clear the bar get a vote.  Including the distant
        # ones would let four vaguely-related documents outvote the one that is
        # actually the same kind of thing.
        voting = [one for one in neighbours if one.similarity >= self.threshold]

        weights: dict[str, float] = defaultdict(float)
        for one in voting:
            weights[one.category] += one.similarity
        total = sum(weights.values())
        if total <= 0.0:  # pragma: no cover — similarities here are all positive
            return None

        category, weight = max(weights.items(), key=lambda item: item[1])
        share = weight / total
        if share < self.agreement or category not in allowed:
            return None

        # Confidence is the agreement share scaled by how close the winners
        # actually were.  A unanimous neighbourhood at 0.76 should not report
        # the same certainty as a unanimous one at 0.95.
        closeness = sum(one.similarity for one in voting if one.category == category) / max(
            sum(1 for one in voting if one.category == category), 1
        )
        return NeighbourVerdict(
            category=category,
            confidence=round(share * closeness, 4),
            neighbours=tuple(voting),
        )
