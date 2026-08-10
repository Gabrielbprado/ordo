"""Remembering what documents looked like, so resemblance can be asked about.

The classification cache answers "have I seen *these exact bytes* before".
This answers a weaker and more useful question: "have I seen something *like*
this before, and where did it end up".  One vector per piece of content, and
the nearest few decide.

**The label is never stored here.**  It comes from joining to `operations` and
keeping the rows that ended `applied` — which makes the training set exactly
the set of decisions the user let stand.  Undo a move, or reject it in `ordo
review`, and that document stops teaching anything, with nothing in this module
needing to be told.  Storing a category alongside the vector would have meant
maintaining a second opinion about where files went, and the two would
eventually disagree.

Vectors are stored as raw `float32`, which is what `array` writes and reads
without a dependency.  Similarity is computed in Python over every candidate
row, and that is fine at this size: a thousand documents at 1024 dimensions is
four megabytes and a few milliseconds, against the second of inference this
layer exists to avoid.  If it ever stops being fine, the fix is an index, not a
different design.
"""

from __future__ import annotations

import math
from array import array
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ordo.journal.store import Journal

__all__ = ["EmbeddingStore", "Neighbour", "cosine_similarity"]

_TYPECODE = "f"


@dataclass(frozen=True, slots=True)
class Neighbour:
    """A document that resembled the one being classified, and where it went."""

    content_hash: str
    category: str
    similarity: float


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Cosine of the angle between two vectors, or `0.0` if either is degenerate.

    Written out rather than pulled in, because it is six lines and the
    alternative is a numeric dependency in a project whose runtime closure is
    three packages.
    """
    if len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


class EmbeddingStore:
    """Vectors for content, stored through the journal's own connection."""

    __slots__ = ("_journal",)

    def __init__(self, journal: Journal) -> None:
        self._journal = journal

    def put(
        self,
        *,
        content_hash: str,
        model: str,
        vector: list[float],
        redacted: bool,
    ) -> None:
        """Remember what this content looked like to `model`."""
        with self._journal.transaction() as cursor:
            cursor.execute(
                """
                INSERT OR REPLACE INTO embeddings (
                    content_hash, model, dimensions, vector, redacted, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    content_hash,
                    model,
                    len(vector),
                    array(_TYPECODE, vector).tobytes(),
                    int(redacted),
                    datetime.now(UTC).isoformat(),
                ),
            )

    def has(self, *, content_hash: str, model: str) -> bool:
        with self._journal.transaction() as cursor:
            cursor.execute(
                "SELECT 1 FROM embeddings WHERE content_hash = ? AND model = ?",
                (content_hash, model),
            )
            return cursor.fetchone() is not None

    def nearest(
        self,
        vector: list[float],
        *,
        model: str,
        limit: int,
        exclude: str | None = None,
    ) -> list[Neighbour]:
        """The most similar filed documents, most similar first.

        Only content that reached `applied` is a candidate, and `exclude` drops
        the document being classified — a file scanned twice would otherwise be
        its own nearest neighbour at similarity 1.0, which is not evidence
        about anything, it is the cache's job wearing a disguise.
        """
        with self._journal.transaction() as cursor:
            cursor.execute(
                """
                SELECT e.content_hash, e.vector, o.category
                  FROM embeddings AS e
                  JOIN operations AS o ON o.content_hash = e.content_hash
                 WHERE e.model = ? AND o.state = 'applied'
                 GROUP BY e.content_hash
                """,
                (model,),
            )
            rows = cursor.fetchall()

        scored: list[Neighbour] = []
        for row in rows:
            if exclude is not None and row["content_hash"] == exclude:
                continue
            stored = array(_TYPECODE)
            stored.frombytes(row["vector"])
            scored.append(
                Neighbour(
                    content_hash=row["content_hash"],
                    category=row["category"],
                    similarity=cosine_similarity(vector, list(stored)),
                )
            )

        scored.sort(key=lambda neighbour: neighbour.similarity, reverse=True)
        return scored[:limit]

    def totals(self, *, model: str) -> tuple[int, int]:
        """Return `(vectors stored, of which usable as examples)`.

        The second number is the one that matters and the two differ for an
        ordinary reason: a document only becomes an example once its move has
        actually been applied, so in shadow mode the first grows and the second
        stays at zero.  Reporting only the first would suggest this layer had
        something to work with when it had nothing.
        """
        with self._journal.transaction() as cursor:
            cursor.execute("SELECT COUNT(*) AS total FROM embeddings WHERE model = ?", (model,))
            total = int(cursor.fetchone()["total"])
            cursor.execute(
                """
                SELECT COUNT(DISTINCT e.content_hash) AS usable
                  FROM embeddings AS e
                  JOIN operations AS o ON o.content_hash = e.content_hash
                 WHERE e.model = ? AND o.state = 'applied'
                """,
                (model,),
            )
            usable = int(cursor.fetchone()["usable"])
        return total, usable

    def clear(self) -> int:
        with self._journal.transaction() as cursor:
            cursor.execute("DELETE FROM embeddings")
            return int(cursor.rowcount)

    def purge_older_than(self, days: int, *, now: datetime | None = None) -> int:
        """Forget vectors older than `days`, on the same clock as everything else.

        A vector is a lossy picture of one of your documents.  That makes it the
        same category of data as the `reasoning` the cache holds, and it expires
        with it rather than outliving the row it was derived from.
        """
        cutoff = ((now or datetime.now(UTC)) - timedelta(days=days)).astimezone(UTC).isoformat()
        with self._journal.transaction() as cursor:
            cursor.execute("DELETE FROM embeddings WHERE created_at < ?", (cutoff,))
            return int(cursor.rowcount)
