"""Never paying twice for the same answer.

Classifying a file costs a second of inference and, one day, possibly a
fraction of a cent.  Classifying the *same* file again — because a scan was
re-run, because the same attachment arrived twice, because shadow mode was on
the first time — costs exactly as much and cannot produce anything new, since
the provider runs at temperature zero.

What the cache is keyed on is the whole design.  An answer depends on three
things and nothing else: the bytes of the file, the set of destinations that
were on offer, and the wording of the question.  All three are in the key, so a
change to any of them misses rather than misleads.  Adding a category the
document might have belonged to must not go on returning the old answer, which
came from a model that was never shown the new option.

It is keyed on content rather than on path deliberately.  Two copies of the
same invoice under different names are the same question, and a file that was
renamed has not become a different document.

Nothing here is load-bearing for correctness: a miss costs an inference and a
hit saves one.  That is why it lives beside the operations table rather than
inside it — an operation is something that happened to a file, a classification
is something known about content, and the same content can be classified once
and moved many times, or moved never and still be worth not asking about twice.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from ordo.journal.store import Journal
from ordo.pipeline.decision import Decision, DecisionSource

__all__ = ["CACHEABLE", "CachedClassification", "ClassificationCache"]

#: Which layers produce an answer worth remembering.
#:
#: A rule is cheap enough to re-evaluate that caching it would cost more than
#: it saves.  A fallback is deliberately excluded for a stronger reason:
#: "nothing could read this file" and "the provider was down" are facts about a
#: moment, not about the content, and remembering them would turn a daemon that
#: was restarting five minutes ago into a permanent verdict about a document.
CACHEABLE: frozenset[DecisionSource] = frozenset({"llm_local", "llm_remote"})


@dataclass(frozen=True, slots=True)
class CachedClassification:
    """A remembered answer, and who gave it."""

    category: str
    confidence: float
    title_slug: str | None = None
    doc_date: str | None = None
    reasoning: str = ""
    #: Which layer originally answered.  Kept so `ordo explain` can say that a
    #: local model decided this and has not been asked again, rather than
    #: presenting a remembered answer as a fresh opinion.
    decided_by: str = "llm_local"
    model: str | None = None
    hits: int = 0

    def as_decision(self) -> Decision:
        """Render as a decision, labelled honestly as coming from the cache."""
        origin = self.model or self.decided_by
        return Decision(
            category=self.category,
            decided_by="cache",
            detail=f"{origin} already classified this exact content",
            title_slug=self.title_slug,
            doc_date=date.fromisoformat(self.doc_date) if self.doc_date else None,
            confidence=self.confidence,
            reasoning=self.reasoning,
        )


class ClassificationCache:
    """Remembered answers, stored through the journal's own connection."""

    __slots__ = ("_journal",)

    def __init__(self, journal: Journal) -> None:
        self._journal = journal

    def get(
        self,
        *,
        content_hash: str,
        taxonomy_fingerprint: str,
        prompt_version: str,
    ) -> CachedClassification | None:
        """Return a remembered answer to exactly this question, or `None`."""
        with self._journal.transaction() as cursor:
            cursor.execute(
                """
                SELECT category, title_slug, doc_date, confidence, reasoning,
                       decided_by, model, hits
                  FROM classifications
                 WHERE content_hash = ?
                   AND taxonomy_fingerprint = ?
                   AND prompt_version = ?
                """,
                (content_hash, taxonomy_fingerprint, prompt_version),
            )
            row: sqlite3.Row | None = cursor.fetchone()
            if row is None:
                return None

            cursor.execute(
                """
                UPDATE classifications
                   SET hits = hits + 1, used_at = ?
                 WHERE content_hash = ?
                   AND taxonomy_fingerprint = ?
                   AND prompt_version = ?
                """,
                (
                    datetime.now(UTC).isoformat(),
                    content_hash,
                    taxonomy_fingerprint,
                    prompt_version,
                ),
            )

        return CachedClassification(
            category=row["category"],
            confidence=row["confidence"],
            title_slug=row["title_slug"],
            doc_date=row["doc_date"],
            reasoning=row["reasoning"],
            decided_by=row["decided_by"],
            model=row["model"],
            hits=row["hits"] + 1,
        )

    def put(
        self,
        *,
        content_hash: str,
        taxonomy_fingerprint: str,
        prompt_version: str,
        decision: Decision,
        model: str | None,
        duration_ms: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
    ) -> bool:
        """Remember an answer, if it is the kind worth remembering.

        Returns whether anything was stored, so a caller can tell the
        difference between "cached" and "declined to cache" without repeating
        the rule.  A decision that came *from* the cache is not written back:
        it is already there, and rewriting it would reset the record of when it
        was first made.
        """
        if decision.decided_by not in CACHEABLE:
            return False

        with self._journal.transaction() as cursor:
            cursor.execute(
                """
                INSERT OR REPLACE INTO classifications (
                    content_hash, taxonomy_fingerprint, prompt_version,
                    category, title_slug, doc_date, confidence, reasoning,
                    decided_by, model, duration_ms, prompt_tokens, completion_tokens,
                    created_at, used_at, hits
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0)
                """,
                (
                    content_hash,
                    taxonomy_fingerprint,
                    prompt_version,
                    decision.category,
                    decision.title_slug,
                    decision.doc_date.isoformat() if decision.doc_date else None,
                    decision.confidence if decision.confidence is not None else 0.0,
                    decision.reasoning,
                    decision.decided_by,
                    model,
                    duration_ms,
                    prompt_tokens,
                    completion_tokens,
                    datetime.now(UTC).isoformat(),
                ),
            )
        return True

    def totals(self) -> tuple[int, int]:
        """Return `(entries, times an entry was reused)`, for `ordo stats`."""
        with self._journal.transaction() as cursor:
            cursor.execute(
                "SELECT COUNT(*) AS entries, COALESCE(SUM(hits), 0) AS reuses FROM classifications"
            )
            row = cursor.fetchone()
        return int(row["entries"]), int(row["reuses"])

    def clear(self) -> int:
        """Forget everything.  A cache with nothing in it is still correct."""
        with self._journal.transaction() as cursor:
            cursor.execute("DELETE FROM classifications")
            return int(cursor.rowcount)

    def purge_older_than(self, days: int, *, now: datetime | None = None) -> int:
        """Forget entries older than `days`, returning how many.

        Subject to the same `retention_days` as the journal, and for the same
        reason rather than by analogy: a remembered `reasoning` is a sentence
        the model wrote about a document of yours, which is the same category of
        data as the operation row that references it.  Keeping one past the
        other's expiry would make the retention setting mean less than it says.

        There is no `pending` here to be careful of — an entry is a conclusion
        about content, not an operation in flight — so age is the whole rule.
        """
        cutoff = ((now or datetime.now(UTC)) - timedelta(days=days)).astimezone(UTC).isoformat()
        with self._journal.transaction() as cursor:
            cursor.execute("DELETE FROM classifications WHERE created_at < ?", (cutoff,))
            return int(cursor.rowcount)
