"""Retention, and the purge that keeps reconciliation possible.

The two tests that matter are the refusal and the atomicity.  A purge that ran
while an operation was in flight would strand a real file on disk with nothing
to reconcile against, and a purge that emptied the operations table while
leaving the model's prose about those documents behind would be a purge that
lied about what it did.
"""

from __future__ import annotations

import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ordo.config.loader import parse_config
from ordo.config.models import Config
from ordo.journal.cache import ClassificationCache
from ordo.journal.store import Journal, PlannedOperation
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.pipeline.planner import plan_operation
from ordo.privacy import retention
from ordo.privacy.retention import (
    UNTOUCHED,
    PurgeRefusedError,
    PurgeReport,
    enforce_retention,
    pending_blocking_purge,
    purge_everything,
    purge_older_than,
)


@pytest.fixture
def journal(tmp_path: Path) -> Journal:
    return Journal(tmp_path / "journal.sqlite3")


def build_config(home: Path, *, extra: str = "") -> Config:
    return parse_config(
        textwrap.dedent(f"""
            version = 1

            [triage]
            destination = "{home}/Documentos/_triagem"
        """).lstrip()
        + extra
    )


def planned(home: Path, name: str) -> PlannedOperation:
    return PlannedOperation(
        source_path=home / "Downloads" / name,
        planned_path=home / "Documentos" / name,
        content_hash="a" * 64,
        hash_algorithm="sha256",
        size_bytes=1234,
        mtime_ns=1_700_000_000_000_000_000,
        category="nf",
        decided_by="rule",
        mode="auto",
    )


def remember(journal: Journal, *, content_hash: str, created_at: str) -> None:
    """Put one row in the classification cache, at a chosen age."""
    with journal.transaction() as cursor:
        cursor.execute(
            """
            INSERT INTO classifications (
                content_hash, taxonomy_fingerprint, prompt_version, category,
                confidence, reasoning, decided_by, duration_ms, prompt_tokens,
                completion_tokens, created_at, hits
            ) VALUES (?, 'fp', 'v1', 'nf', 0.9, 'uma fatura de marco',
                      'llm_local', 1, 1, 1, ?, 0)
            """,
            (content_hash, created_at),
        )


def age(journal: Journal, operation_id: int, *, days: int) -> None:
    with journal.transaction() as cursor:
        cursor.execute(
            "UPDATE operations SET created_at = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(days=days)).isoformat(), operation_id),
        )


class TestTheRefusal:
    """Purge never runs while a file's fate is unresolved."""

    def test_a_pending_operation_blocks_everything(self, journal: Journal, tmp_path: Path) -> None:
        journal.record(planned(tmp_path, "preso.pdf"), state="pending")

        assert pending_blocking_purge(journal) == 1
        with pytest.raises(PurgeRefusedError, match="still in flight"):
            purge_everything(journal)
        with pytest.raises(PurgeRefusedError, match="ordo doctor"):
            purge_older_than(journal, 180)

    def test_nothing_pending_lets_it_through(self, journal: Journal, tmp_path: Path) -> None:
        journal.record(planned(tmp_path, "pronto.pdf"), state="applied")

        assert purge_everything(journal).operations == 1


class TestScope:
    def test_older_than_leaves_recent_rows_alone(self, journal: Journal, tmp_path: Path) -> None:
        old = journal.record(planned(tmp_path, "antigo.pdf"), state="applied")
        age(journal, old.id, days=900)
        recent = journal.record(planned(tmp_path, "novo.pdf"), state="applied")

        report = purge_older_than(journal, 180)

        assert report.operations == 1
        assert journal.get(recent.id) is not None
        assert report.scope == "older than 180 days"

    def test_the_cache_is_purged_by_the_same_clock(self, journal: Journal, tmp_path: Path) -> None:
        """A remembered `reasoning` is a sentence about one of your documents."""
        long_ago = (datetime.now(UTC) - timedelta(days=900)).isoformat()
        remember(journal, content_hash="velho", created_at=long_ago)
        remember(journal, content_hash="novo", created_at=datetime.now(UTC).isoformat())

        report = purge_older_than(journal, 180)

        assert report.classifications == 1
        assert ClassificationCache(journal).totals()[0] == 1

    def test_everything_takes_both_tables(self, journal: Journal, tmp_path: Path) -> None:
        journal.record(planned(tmp_path, "a.pdf"), state="applied")
        remember(journal, content_hash="abc", created_at=datetime.now(UTC).isoformat())

        report = purge_everything(journal)

        assert (report.operations, report.classifications) == (1, 1)
        assert ClassificationCache(journal).totals() == (0, 0)

    def test_a_report_of_nothing_is_falsey(self, journal: Journal) -> None:
        """So a command can stay silent when there was nothing to do."""
        assert not purge_older_than(journal, 180)


class TestEnforcement:
    """Applied by the commands that already write, and by no others."""

    def test_it_removes_what_has_expired(self, journal: Journal, tmp_path: Path) -> None:
        old = journal.record(planned(tmp_path, "antigo.pdf"), state="applied")
        age(journal, old.id, days=900)

        report = enforce_retention(journal, build_config(tmp_path))

        assert report is not None
        assert report.operations == 1

    def test_nothing_to_remove_is_reported_as_nothing(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        journal.record(planned(tmp_path, "novo.pdf"), state="applied")
        assert enforce_retention(journal, build_config(tmp_path)) is None

    def test_it_can_be_switched_off(self, journal: Journal, tmp_path: Path) -> None:
        old = journal.record(planned(tmp_path, "antigo.pdf"), state="applied")
        age(journal, old.id, days=900)
        config = build_config(tmp_path, extra="\n[journal]\nenforce_retention = false\n")

        assert enforce_retention(journal, config) is None
        assert journal.get(old.id) is not None

    def test_a_pending_operation_postpones_it_rather_than_failing_the_run(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        """`ordo scan` was asked to organize files, not to abandon the run."""
        old = journal.record(planned(tmp_path, "antigo.pdf"), state="applied")
        age(journal, old.id, days=900)
        journal.record(planned(tmp_path, "preso.pdf"), state="pending")

        assert enforce_retention(journal, build_config(tmp_path)) is None
        assert journal.get(old.id) is not None

    def test_a_move_starting_just_before_purge_postpones_retention(
        self, journal: Journal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        old = journal.record(planned(tmp_path, "antigo.pdf"), state="applied")
        age(journal, old.id, days=900)

        def start_move_then_purge(
            store: Journal, days: int, *, now: datetime | None = None
        ) -> PurgeReport:
            # Another scan starts a move before the purge checks for pending work.
            with Journal(store.path) as other:
                other.record(planned(tmp_path, "novo.pdf"), state="pending")
            return purge_older_than(store, days, now=now)

        monkeypatch.setattr(retention, "purge_older_than", start_move_then_purge)
        assert enforce_retention(journal, build_config(tmp_path)) is None
        assert journal.get(old.id) is not None
        assert pending_blocking_purge(journal) == 1

    def test_the_configured_window_is_the_one_used(self, journal: Journal, tmp_path: Path) -> None:
        old = journal.record(planned(tmp_path, "antigo.pdf"), state="applied")
        age(journal, old.id, days=30)
        config = build_config(tmp_path, extra="\n[journal]\nretention_days = 7\n")

        report = enforce_retention(journal, config)

        assert report is not None
        assert report.operations == 1


class TestTheDisclosure:
    """A command that destroys information owes an account of what remains."""

    def test_the_trash_is_named_first(self) -> None:
        """`.trashinfo` holds original absolute paths, and must survive."""
        assert UNTOUCHED[0][0] == "the trash"
        assert ".trashinfo" in UNTOUCHED[0][1]

    def test_the_consent_record_is_named_with_how_to_withdraw_it(self) -> None:
        entries = dict(UNTOUCHED)
        assert "ordo consent --revoke" in entries["the consent record"]

    def test_every_entry_explains_itself(self) -> None:
        assert all(len(why) > 20 for _, why in UNTOUCHED)


class TestKeepReasoning:
    """Dropping the model's prose about your documents, at the boundary."""

    def test_it_is_written_by_default(self, tmp_path: Path) -> None:
        source = tmp_path / "Downloads" / "nota.txt"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("uma nota", encoding="utf-8")
        config = build_config(tmp_path)
        decision = Decision(
            category="_triagem",
            decided_by="llm_local",
            detail="qwen classified the extracted text",
            reasoning="fatura do cartao de credito de marco",
        )

        operation = plan_operation(FileCandidate.from_path(source), decision, config)

        assert operation.reasoning == "fatura do cartao de credito de marco"

    def test_it_can_be_dropped_before_it_reaches_disk(self, tmp_path: Path) -> None:
        """`decision_detail` survives: it names the layer, not the contents."""
        source = tmp_path / "Downloads" / "nota.txt"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("uma nota", encoding="utf-8")
        config = build_config(tmp_path, extra="\n[privacy]\nkeep_reasoning = false\n")
        decision = Decision(
            category="_triagem",
            decided_by="llm_local",
            detail="qwen classified the extracted text",
            reasoning="fatura do cartao de credito de marco",
        )

        operation = plan_operation(FileCandidate.from_path(source), decision, config)

        assert operation.reasoning == ""
        assert operation.decision_detail == "qwen classified the extracted text"
