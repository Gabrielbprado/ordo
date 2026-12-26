"""Unit tests for the operation journal."""

from __future__ import annotations

import multiprocessing
import sqlite3
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, get_args

import pytest

from ordo.errors import JournalError
from ordo.journal.schema import MIGRATIONS, SCHEMA_VERSION
from ordo.journal.store import (
    TERMINAL_STATES,
    Journal,
    OperationState,
    PlannedOperation,
)
from ordo.safety.fsops import hash_file


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[Journal]:
    with Journal(tmp_path / "state" / "journal.sqlite3") as opened:
        yield opened


def planned(tmp_path: Path, name: str = "nota.pdf", **overrides: object) -> PlannedOperation:
    defaults: dict[str, object] = {
        "source_path": tmp_path / "Downloads" / name,
        "planned_path": tmp_path / "Documentos" / name,
        "content_hash": "a" * 64,
        "hash_algorithm": "sha256",
        "size_bytes": 1234,
        "mtime_ns": 1_700_000_000_000_000_000,
        "category": "nf",
        "decided_by": "rule",
        "mode": "auto",
    }
    defaults.update(overrides)
    return PlannedOperation(**defaults)  # type: ignore[arg-type]


class TestSchema:
    def test_creates_the_database_and_its_parent_directory(self, tmp_path: Path) -> None:
        path = tmp_path / "deep" / "nested" / "journal.sqlite3"
        with Journal(path):
            pass
        assert path.exists()

    def test_records_its_schema_version(self, journal: Journal) -> None:
        version = journal._connection.execute("PRAGMA user_version").fetchone()[0]
        assert version == SCHEMA_VERSION

    def test_uses_wal_and_full_synchronous(self, journal: Journal) -> None:
        mode = journal._connection.execute("PRAGMA journal_mode").fetchone()[0]
        sync = journal._connection.execute("PRAGMA synchronous").fetchone()[0]
        assert mode.lower() == "wal"
        assert sync == 2, "synchronous=FULL is what makes the pending row survive a power cut"

    def test_reopening_is_idempotent(self, tmp_path: Path) -> None:
        path = tmp_path / "journal.sqlite3"
        with Journal(path) as first:
            first.record(planned(tmp_path), state="applied")
        with Journal(path) as second:
            assert len(second.recent()) == 1

    def test_migrating_an_older_journal_keeps_every_row(self, tmp_path: Path) -> None:
        """Forward-only, and the rows are the reason it has to be.

        The journal is what `ordo undo` reads, so a migration that dropped a
        row would drop the ability to reverse the move it described.  This
        walks the ladder for real: build the database at each earlier version,
        write a row, then open it with the current code and check that the row
        survived and the version moved up.
        """
        for version in range(1, SCHEMA_VERSION):
            path = tmp_path / f"v{version}.sqlite3"
            old = sqlite3.connect(path)
            old.executescript("".join(MIGRATIONS[:version]))
            old.execute(f"PRAGMA user_version = {version}")
            old.execute(
                """
                INSERT INTO operations (
                    uuid, state, mode, source_path, source_name, planned_path,
                    content_hash, hash_algorithm, size_bytes, mtime_ns,
                    category, decided_by, created_at
                ) VALUES ('u', 'applied', 'auto', '/a/nota.pdf', 'nota.pdf',
                          '/b/nota.pdf', 'abc', 'sha256', 1, 1, 'nf', 'rule', '2026-01-01')
                """
            )
            old.commit()
            old.close()

            with Journal(path) as migrated:
                assert (
                    migrated._connection.execute("PRAGMA user_version").fetchone()[0]
                    == SCHEMA_VERSION
                ), f"v{version} did not migrate all the way up"
                rows = migrated.recent()
                assert len(rows) == 1, f"v{version} lost its row on the way to current"
                assert rows[0].source_name == "nota.pdf"

    def test_refuses_a_journal_from_a_newer_ordo(self, tmp_path: Path) -> None:
        path = tmp_path / "journal.sqlite3"
        with Journal(path):
            pass

        connection = sqlite3.connect(path)
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 5}")
        connection.close()

        with pytest.raises(JournalError, match="newer ordo"):
            Journal(path)

    def test_a_file_that_is_no_journal_is_reported_as_one(self, tmp_path: Path) -> None:
        path = tmp_path / "journal.sqlite3"
        path.write_text("not a database, and long enough to be read as one\n" * 40)
        with pytest.raises(JournalError, match=r"cannot open the journal at .*not a database"):
            Journal(path)

    def test_a_journal_that_stays_busy_is_reported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("ordo.journal.store._BUSY_SECONDS", 0.05)
        path = tmp_path / "journal.sqlite3"
        other = sqlite3.connect(path, isolation_level=None)
        other.execute("BEGIN EXCLUSIVE")
        try:
            with pytest.raises(JournalError, match=r"cannot open the journal at .*locked"):
                Journal(path)
        finally:
            other.close()

    def test_a_migration_that_fails_leaves_nothing_behind(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The first statement worked.  It must not outlive the second."""
        broken = "CREATE TABLE half (id INTEGER);\nCREATE TABLE operations (id INTEGER);\n"
        monkeypatch.setattr("ordo.journal.store.MIGRATIONS", (*MIGRATIONS, broken))
        monkeypatch.setattr("ordo.journal.store.SCHEMA_VERSION", SCHEMA_VERSION + 1)
        path = tmp_path / "journal.sqlite3"
        with pytest.raises(JournalError, match="table operations already exists"):
            Journal(path)

        connection = sqlite3.connect(path)
        assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        tables = {name for (name,) in connection.execute("SELECT name FROM sqlite_master")}
        connection.close()
        assert "operations" in tables
        assert "half" not in tables


def _open_together(paths: list[Path], barrier: Any, failures: Any) -> None:
    """Runs in a process of its own: open each journal at the same moment as the others."""
    for path in paths:
        try:
            barrier.wait(timeout=60)
        except threading.BrokenBarrierError:
            return  # one of the others failed, and has said so
        try:
            with Journal(path):
                pass
        except Exception as exc:
            failures.put(f"{path.name}: {type(exc).__name__}: {exc}")
            barrier.abort()
            return


class TestSeveralAtOnce:
    """The first run, or the first after an upgrade, in several processes at once."""

    PROCESSES = 6
    ROUNDS = 15

    def open_in_processes(self, paths: list[Path]) -> list[str]:
        context = multiprocessing.get_context("spawn")
        barrier, failures = context.Barrier(self.PROCESSES), context.SimpleQueue()
        workers = [
            context.Process(target=_open_together, args=(paths, barrier, failures), daemon=True)
            for _ in range(self.PROCESSES)
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=120)
        assert [worker.exitcode for worker in workers] == [0] * self.PROCESSES
        found = []
        while not failures.empty():
            found.append(failures.get())
        return found

    def check(self, paths: list[Path]) -> None:
        assert self.open_in_processes(paths) == []
        for path in paths:
            connection = sqlite3.connect(path)
            assert connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            connection.close()

    def test_a_journal_that_is_not_there_yet(self, tmp_path: Path) -> None:
        self.check([tmp_path / f"{n}" / "journal.sqlite3" for n in range(self.ROUNDS)])

    def test_a_journal_with_an_older_schema(self, tmp_path: Path) -> None:
        paths = [tmp_path / f"{n}.sqlite3" for n in range(self.ROUNDS)]
        for number, path in enumerate(paths):
            version = 1 + number % (SCHEMA_VERSION - 1)
            old = sqlite3.connect(path)
            old.execute("PRAGMA journal_mode = WAL")
            old.executescript("".join(MIGRATIONS[:version]))
            old.execute(f"PRAGMA user_version = {version}")
            old.close()
        self.check(paths)


class TestRecording:
    def test_round_trips_every_field(self, journal: Journal, tmp_path: Path) -> None:
        operation = planned(
            tmp_path,
            category="boletos",
            decided_by="rule",
            decision_detail="rule 'boletos' matched extension pdf",
            confidence=None,
            reasoning="",
        )
        record = journal.record(operation, state="pending")

        assert record.id > 0
        assert record.state == "pending"
        assert record.source_path == operation.source_path
        assert record.planned_path == operation.planned_path
        assert record.source_name == "nota.pdf"
        assert record.category == "boletos"
        assert record.decision_detail == "rule 'boletos' matched extension pdf"
        assert record.applied_path is None
        assert record.created_at.endswith("+00:00")
        assert journal.get(record.id) == record

    def test_each_operation_gets_a_distinct_uuid(self, journal: Journal, tmp_path: Path) -> None:
        first = journal.record(planned(tmp_path), state="pending")
        second = journal.record(planned(tmp_path), state="pending")
        assert first.uuid != second.uuid

    def test_mark_applied_closes_the_crash_window(self, journal: Journal, tmp_path: Path) -> None:
        record = journal.record(planned(tmp_path), state="pending")
        landed = tmp_path / "Documentos" / "nota-2.pdf"

        journal.mark_applied(record.id, applied_path=landed, cross_filesystem=True)

        stored = journal.get(record.id)
        assert stored is not None
        assert stored.state == "applied"
        assert stored.applied_path == landed
        assert stored.final_path == landed
        assert stored.cross_filesystem is True
        assert stored.applied_at is not None
        assert journal.pending() == []

    def test_mark_failed_records_the_reason(self, journal: Journal, tmp_path: Path) -> None:
        record = journal.record(planned(tmp_path), state="pending")
        journal.mark_failed(record.id, "destination disappeared")

        stored = journal.get(record.id)
        assert stored is not None
        assert stored.state == "failed"
        assert stored.error == "destination disappeared"

    def test_mark_undone_timestamps_the_reversal(self, journal: Journal, tmp_path: Path) -> None:
        record = journal.record(planned(tmp_path), state="applied")
        journal.mark_undone(record.id)

        stored = journal.get(record.id)
        assert stored is not None
        assert stored.state == "undone"
        assert stored.undone_at is not None

    def test_updating_an_unknown_operation_is_an_error(self, journal: Journal) -> None:
        with pytest.raises(JournalError, match="no operation with id"):
            journal.mark_failed(999, "nope")

    def test_final_path_falls_back_to_the_plan(self, journal: Journal, tmp_path: Path) -> None:
        record = journal.record(planned(tmp_path), state="planned")
        assert record.final_path == tmp_path / "Documentos" / "nota.pdf"


class TestQuerying:
    def test_recent_returns_newest_first(self, journal: Journal, tmp_path: Path) -> None:
        for name in ("a.pdf", "b.pdf", "c.pdf"):
            journal.record(planned(tmp_path, name), state="applied")

        names = [r.source_name for r in journal.recent()]
        assert names == ["c.pdf", "b.pdf", "a.pdf"]

    def test_recent_honours_the_limit(self, journal: Journal, tmp_path: Path) -> None:
        for name in ("a.pdf", "b.pdf", "c.pdf"):
            journal.record(planned(tmp_path, name), state="applied")
        assert len(journal.recent(limit=2)) == 2

    def test_recent_filters_by_state(self, journal: Journal, tmp_path: Path) -> None:
        journal.record(planned(tmp_path, "a.pdf"), state="applied")
        journal.record(planned(tmp_path, "b.pdf"), state="planned")

        found = journal.recent(states=["planned"])
        assert [r.source_name for r in found] == ["b.pdf"]

    def test_recent_filters_by_time(self, journal: Journal, tmp_path: Path) -> None:
        journal.record(planned(tmp_path, "antigo.pdf"), state="applied")

        future = datetime.now(UTC) + timedelta(hours=1)
        assert journal.recent(since=future) == []
        assert len(journal.recent(since=datetime.now(UTC) - timedelta(hours=1))) == 1

    def test_last_applied_ignores_other_states(self, journal: Journal, tmp_path: Path) -> None:
        journal.record(planned(tmp_path, "aplicado.pdf"), state="applied")
        journal.record(planned(tmp_path, "planejado.pdf"), state="planned")

        last = journal.last_applied()
        assert last is not None
        assert last.source_name == "aplicado.pdf"

    def test_last_applied_is_none_on_an_empty_journal(self, journal: Journal) -> None:
        assert journal.last_applied() is None

    def test_count_by_state(self, journal: Journal, tmp_path: Path) -> None:
        journal.record(planned(tmp_path, "a.pdf"), state="applied")
        journal.record(planned(tmp_path, "b.pdf"), state="applied")
        journal.record(planned(tmp_path, "c.pdf"), state="planned")

        assert journal.count_by_state() == {"applied": 2, "planned": 1}


class TestTheApprovalQueue:
    def test_the_queue_is_returned_oldest_first(self, journal: Journal, tmp_path: Path) -> None:
        """A queue is worked from the front, and `recent` is the wrong end.

        Not a style preference: `reversed(recent(limit=20))` over a backlog of
        two hundred returns the *newest* twenty, ascending — the wrong twenty,
        sorted convincingly.
        """
        for index in range(25):
            journal.record(planned(tmp_path, f"{index}.pdf"), state="awaiting_approval")

        queue = journal.awaiting_approval()

        assert len(queue) == 25, "the queue is not capped the way a screenful is"
        assert [record.source_name for record in queue] == [f"{index}.pdf" for index in range(25)]

    def test_the_queue_holds_only_what_is_waiting(self, journal: Journal, tmp_path: Path) -> None:
        journal.record(planned(tmp_path, "esperando.pdf"), state="awaiting_approval")
        journal.record(planned(tmp_path, "feito.pdf"), state="applied")
        journal.record(planned(tmp_path, "recusado.pdf"), state="rejected")

        assert [record.source_name for record in journal.awaiting_approval()] == ["esperando.pdf"]

    def test_claiming_an_operation_for_approval_succeeds_exactly_once(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        """Two reviewers can read the same row; only one may act on it."""
        record = journal.record(planned(tmp_path), state="awaiting_approval")

        assert journal.claim_for_approval(record.id) is True
        assert journal.claim_for_approval(record.id) is False

        claimed = journal.get(record.id)
        assert claimed is not None
        assert claimed.state == "pending"

    def test_claiming_something_that_was_never_queued_fails_without_touching_it(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        record = journal.record(planned(tmp_path), state="applied")

        assert journal.claim_for_approval(record.id) is False

        unchanged = journal.get(record.id)
        assert unchanged is not None
        assert unchanged.state == "applied"

    def test_a_rejection_records_when_it_happened(self, journal: Journal, tmp_path: Path) -> None:
        """`applied_at` and `undone_at` exist; a rejection deserves the same.

        Without it a declined row can only say when it was *proposed*, which
        makes "when did I decline this?" unanswerable — including in `ordo
        export`, where a stored timestamp left out is an incomplete answer.
        """
        record = journal.record(planned(tmp_path), state="awaiting_approval")
        assert record.rejected_at is None

        journal.mark_rejected(record.id)

        rejected = journal.get(record.id)
        assert rejected is not None
        assert rejected.state == "rejected"
        assert rejected.rejected_at is not None


class TestStandingRejections:
    def test_a_rejection_stands_for_the_same_source_content_and_destination(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        operation = planned(tmp_path)
        record = journal.record(operation, state="awaiting_approval")
        journal.mark_rejected(record.id)

        standing = journal.standing_rejection(operation)

        assert standing is not None
        assert standing.id == record.id

    def test_editing_the_file_makes_it_a_new_question(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        operation = planned(tmp_path)
        journal.mark_rejected(journal.record(operation, state="awaiting_approval").id)

        edited = planned(tmp_path, content_hash="b" * 64)

        assert journal.standing_rejection(edited) is None

    def test_changing_where_it_would_go_makes_it_a_new_question(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        """Rejecting a destination is not rejecting the file forever."""
        operation = planned(tmp_path)
        journal.mark_rejected(journal.record(operation, state="awaiting_approval").id)

        elsewhere = planned(tmp_path, planned_path=tmp_path / "Outro" / "nota.pdf")

        assert journal.standing_rejection(elsewhere) is None

    def test_a_different_file_with_the_same_content_is_a_new_question(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        operation = planned(tmp_path)
        journal.mark_rejected(journal.record(operation, state="awaiting_approval").id)

        other = planned(tmp_path, source_path=tmp_path / "Downloads" / "copia.pdf")

        assert journal.standing_rejection(other) is None

    def test_only_a_rejected_row_stands_as_a_rejection(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        """A move that failed, or one the user undid, is not a "no"."""
        operation = planned(tmp_path)
        failed = journal.record(operation, state="pending")
        journal.mark_failed(failed.id, "disco cheio")

        assert journal.standing_rejection(operation) is None

    def test_the_newest_rejection_is_the_one_that_stands(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        operation = planned(tmp_path)
        journal.mark_rejected(journal.record(operation, state="awaiting_approval").id)
        second = journal.record(operation, state="awaiting_approval")
        journal.mark_rejected(second.id)

        standing = journal.standing_rejection(operation)

        assert standing is not None
        assert standing.id == second.id


class TestRetention:
    def test_purges_old_terminal_operations(self, journal: Journal, tmp_path: Path) -> None:
        old = journal.record(planned(tmp_path, "antigo.pdf"), state="applied")
        journal._connection.execute(
            "UPDATE operations SET created_at = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(days=200)).isoformat(), old.id),
        )
        recent = journal.record(planned(tmp_path, "novo.pdf"), state="applied")

        removed = journal.purge_older_than(180)

        assert removed == 1
        assert journal.get(old.id) is None
        assert journal.get(recent.id) is not None

    def test_every_state_is_either_terminal_or_purge_proof(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        """`TERMINAL_STATES` is the whole answer, for every state that exists.

        Retention deletes exactly these and `ordo doctor` counts exactly these.
        """
        ages = {}
        for state in get_args(OperationState):
            record = journal.record(planned(tmp_path, f"{state}.pdf"), state=state)
            journal._connection.execute(
                "UPDATE operations SET created_at = ? WHERE id = ?",
                ((datetime.now(UTC) - timedelta(days=900)).isoformat(), record.id),
            )
            ages[state] = record.id

        assert journal.count_older_than(1) == len(TERMINAL_STATES)
        journal.purge_older_than(1)

        for state, operation_id in ages.items():
            survived = journal.get(operation_id) is not None
            assert survived is (state not in TERMINAL_STATES), (
                f"{state!r} is {'not ' if survived else ''}purged, "
                f"which contradicts TERMINAL_STATES"
            )

    @pytest.mark.parametrize(
        ("state", "finished"),
        [("applied", "applied_at"), ("undone", "undone_at"), ("rejected", "rejected_at")],
    )
    def test_the_days_count_from_when_it_finished(
        self, journal: Journal, tmp_path: Path, state: OperationState, finished: str
    ) -> None:
        def recorded(name: str, **days_ago: int) -> int:
            record = journal.record(planned(tmp_path, name), state=state)
            for column, days in days_ago.items():
                journal._connection.execute(
                    f"UPDATE operations SET {column} = ? WHERE id = ?",
                    ((datetime.now(UTC) - timedelta(days=days)).isoformat(), record.id),
                )
            return record.id

        # An undone move also has the date it was applied, which does not count.
        earlier = {"applied_at": 300} if state == "undone" else {}
        kept = recorded("a.pdf", created_at=400, **earlier, **{finished: 179})
        expired = recorded("b.pdf", created_at=400, **earlier, **{finished: 181})
        undated = recorded("c.pdf", created_at=181)
        recent = recorded("d.pdf", created_at=179)

        assert journal.count_older_than(180) == 2
        assert journal.purge_older_than(180) == 2

        assert journal.count_older_than(180) == 0
        assert journal.get(expired) is None
        assert journal.get(undated) is None
        assert journal.get(kept) is not None
        assert journal.get(recent) is not None

    def test_never_purges_a_pending_operation(self, journal: Journal, tmp_path: Path) -> None:
        # A pending row describes a file whose fate is unresolved; dropping it
        # would strand that file with nothing to reconcile against.
        stuck = journal.record(planned(tmp_path, "preso.pdf"), state="pending")
        journal._connection.execute(
            "UPDATE operations SET created_at = ? WHERE id = ?",
            ((datetime.now(UTC) - timedelta(days=900)).isoformat(), stuck.id),
        )

        assert journal.purge_older_than(1) == 0
        assert journal.get(stuck.id) is not None

    def test_purge_everything_empties_both_tables(self, journal: Journal, tmp_path: Path) -> None:
        """One act, one transaction.

        A purge that emptied `operations` and left `classifications` would keep
        the model's prose about those same documents on disk while reporting
        that the history was erased.
        """
        journal.record(planned(tmp_path, "a.pdf"), state="applied")
        journal.record(planned(tmp_path, "b.pdf"), state="pending")
        journal._connection.execute(
            """
            INSERT INTO classifications (
                content_hash, taxonomy_fingerprint, prompt_version, category,
                confidence, reasoning, decided_by, duration_ms, prompt_tokens,
                completion_tokens, created_at, hits
            ) VALUES ('abc', 'fp', 'v1', 'nf', 0.9, 'uma fatura', 'llm_local',
                      1, 1, 1, '2026-01-01T00:00:00+00:00', 0)
            """
        )

        assert journal.purge_everything() == (2, 1)
        assert journal.recent() == []

    def test_iter_all_is_not_capped_the_way_recent_is(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        """`recent` is right for a screen and wrong for `ordo export`."""
        for index in range(25):
            journal.record(planned(tmp_path, f"{index}.pdf"), state="applied")

        assert len(journal.recent()) == 20
        assert len(list(journal.iter_all())) == 25

    def test_iter_all_yields_oldest_first(self, journal: Journal, tmp_path: Path) -> None:
        """The opposite of `recent`: an export reads like a history."""
        journal.record(planned(tmp_path, "primeiro.pdf"), state="applied")
        journal.record(planned(tmp_path, "segundo.pdf"), state="applied")

        names = [record.source_name for record in journal.iter_all()]
        assert names == ["primeiro.pdf", "segundo.pdf"]


class TestMovesInFlight:
    def test_a_note_leaves_the_operation_in_flight(self, journal: Journal, tmp_path: Path) -> None:
        record = journal.record(planned(tmp_path), state="pending")
        destination = tmp_path / "Documentos" / "nota-2.pdf"

        journal.mark_claimed(
            record.id,
            destination=destination,
            deduplicated=True,
            trash_path=tmp_path / "lixo",
            # The largest there is, and more than SQLite's own integers hold.
            placed_inode=2**64 - 1,
        )

        (noted,) = journal.pending()
        assert noted.applied_path == destination
        assert noted.deduplicated
        assert noted.trash_path == tmp_path / "lixo"
        assert noted.placed_inode == 2**64 - 1

    def test_a_failed_move_keeps_none_of_it(self, journal: Journal, tmp_path: Path) -> None:
        record = journal.record(planned(tmp_path), state="pending")
        journal.mark_claimed(
            record.id,
            destination=tmp_path / "x",
            deduplicated=True,
            trash_path=tmp_path / "y",
            placed_inode=7,
        )

        journal.mark_failed(record.id, "disk full")

        stored = journal.get(record.id)
        assert stored is not None
        assert (stored.applied_path, stored.deduplicated, stored.trash_path) == (None, False, None)
        assert stored.placed_inode is None

    def test_a_settled_operation_takes_no_more_notes(
        self, journal: Journal, tmp_path: Path
    ) -> None:
        record = journal.record(planned(tmp_path), state="pending")
        journal.mark_failed(record.id, "interrupted")

        with pytest.raises(JournalError, match="no longer in progress"):
            journal.mark_claimed(record.id, destination=tmp_path / "x", deduplicated=False)


@pytest.mark.parametrize("known", [False, True])
def test_a_file_is_read_once_for_all_the_records_of_one_algorithm(
    journal: Journal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, known: bool
) -> None:
    source = tmp_path / "Downloads" / "nota.pdf"
    source.parent.mkdir()
    source.write_bytes(b"invented")
    read: list[str] = []

    def count(path: Path, algorithm: str) -> tuple[str, int]:
        read.append(algorithm)
        return hash_file(path, algorithm)

    monkeypatch.setattr("ordo.journal.store.hash_file", count)
    size = len(b"invented")
    first = hash_file(source, "sha256")[0] if known else "0" * 64
    ids = [
        journal.record(planned(tmp_path, content_hash=digest, size_bytes=size), state="rejected").id
        for digest in (first, "1" * 64, "2" * 64)
    ]

    found = journal.standing_rejection(
        planned(tmp_path, content_hash="b" * 64, hash_algorithm="blake3", size_bytes=size)
    )

    assert (found.id if found else None) == (ids[0] if known else None)
    assert read == ["sha256"]
