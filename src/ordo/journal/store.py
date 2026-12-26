"""The operation journal.

Every move ordo makes is written here before it happens and updated after it
finishes.  That ordering is the whole point: a row in `pending` with no
matching row transition means the process died mid-operation, and
`ordo.journal.reconcile` can work out what really happened by looking at the
filesystem.  Without the write-ahead record there would be nothing to
reconcile against, and "undo" would be guesswork.

`synchronous=FULL` is deliberate.  It is slower than the usual WAL default,
but ordo writes a handful of rows per file, not thousands per second, and the
whole value of the journal depends on the `pending` row surviving a power cut
that happens one instruction later.
"""

from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid as uuid_module
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import TracebackType
from typing import Literal, Self

from ordo.errors import HandledElsewhereError, JournalError, OrdoError
from ordo.journal.in_flight import OperationLocks
from ordo.journal.schema import MIGRATIONS, SCHEMA_VERSION
from ordo.safety.fsops import hash_file
from ordo.state import prepare_database, prepare_state_dir

__all__ = [
    "TERMINAL_STATES",
    "Journal",
    "OperationRecord",
    "OperationState",
    "PlannedOperation",
]

#: planned            — shadow mode: recorded, never executed.
#: awaiting_approval  — assisted mode: queued for the user to confirm.
#: pending            — written before touching the disk; the crash window.
#: applied            — the move completed and was verified.
#: failed             — the move did not happen; the source is untouched.
#: undone             — the move happened and was later reversed.
#: rejected           — the user declined it in `ordo review`.
#: in_place           — the file was already at its destination; nothing moved.
OperationState = Literal[
    "planned",
    "awaiting_approval",
    "pending",
    "applied",
    "failed",
    "undone",
    "rejected",
    "in_place",
]

#: The states nothing will move on from, which are the ones retention deletes.
#: A plan is one of them: nothing carries it out later, and the next scan of the
#: same file records it again.
TERMINAL_STATES = frozenset({"planned", "applied", "failed", "undone", "rejected", "in_place"})

#: When an operation reached the state it is in, as SQL.  A move approved today
#: may have been recorded long ago, and undo needs its row from today on.  Not
#: every state notes a date, and a row without one goes by when it was recorded,
#: so that nothing is kept forever.
_FINISHED_AT = """
    COALESCE(
        CASE state
            WHEN 'applied' THEN applied_at
            WHEN 'undone' THEN undone_at
            WHEN 'rejected' THEN rejected_at
        END,
        created_at
    )
"""


#: How long to wait for another ordo that is using the journal.
_BUSY_SECONDS = 15.0


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class PlannedOperation:
    """Everything known about a move before it is attempted."""

    source_path: Path
    planned_path: Path
    content_hash: str
    hash_algorithm: str
    size_bytes: int
    mtime_ns: int
    category: str
    decided_by: str
    mode: str
    decision_detail: str = ""
    confidence: float | None = None
    reasoning: str = ""

    @property
    def source_name(self) -> str:
        return self.source_path.name


@dataclass(frozen=True, slots=True)
class OperationRecord:
    """A journal row, as read back."""

    id: int
    uuid: str
    state: OperationState
    mode: str
    source_path: Path
    source_name: str
    planned_path: Path
    applied_path: Path | None
    content_hash: str
    hash_algorithm: str
    size_bytes: int
    mtime_ns: int
    category: str
    decided_by: str
    decision_detail: str
    confidence: float | None
    reasoning: str
    deduplicated: bool
    cross_filesystem: bool
    trash_path: Path | None
    placed_inode: int | None
    error: str | None
    created_at: str
    applied_at: str | None
    undone_at: str | None
    rejected_at: str | None

    @property
    def final_path(self) -> Path:
        """Where the file actually is, falling back to where it was meant to go."""
        return self.applied_path or self.planned_path


def _same_content(
    record: OperationRecord, operation: PlannedOperation, digests: dict[str, str | None]
) -> bool:
    """Whether both are about the same content.

    If the optional `blake3` was installed or removed in between, the file is
    read again, with the algorithm of the record.  Without that algorithm the
    answer is no, and ordo asks again.  `digests` keeps what was read, by
    algorithm, for the next record.
    """
    algorithm = record.hash_algorithm
    if algorithm == operation.hash_algorithm:
        return record.content_hash == operation.content_hash
    if record.size_bytes != operation.size_bytes:
        return False
    if algorithm not in digests:
        try:
            digests[algorithm] = hash_file(operation.source_path, algorithm)[0]
        except OrdoError:
            digests[algorithm] = None
    return digests[algorithm] == record.content_hash


def _to_record(row: sqlite3.Row) -> OperationRecord:
    return OperationRecord(
        id=row["id"],
        uuid=row["uuid"],
        state=row["state"],
        mode=row["mode"],
        source_path=Path(row["source_path"]),
        source_name=row["source_name"],
        planned_path=Path(row["planned_path"]),
        applied_path=Path(row["applied_path"]) if row["applied_path"] else None,
        content_hash=row["content_hash"],
        hash_algorithm=row["hash_algorithm"],
        size_bytes=row["size_bytes"],
        mtime_ns=row["mtime_ns"],
        category=row["category"],
        decided_by=row["decided_by"],
        decision_detail=row["decision_detail"],
        confidence=row["confidence"],
        reasoning=row["reasoning"],
        deduplicated=bool(row["deduplicated"]),
        cross_filesystem=bool(row["cross_filesystem"]),
        trash_path=Path(row["trash_path"]) if row["trash_path"] else None,
        placed_inode=int(row["placed_inode"]) if row["placed_inode"] else None,
        error=row["error"],
        created_at=row["created_at"],
        applied_at=row["applied_at"],
        undone_at=row["undone_at"],
        rejected_at=row["rejected_at"],
    )


def _statements(script: str) -> Iterator[str]:
    """Each statement of a migration.

    `executescript` would take the script whole, but it commits whatever is open
    before it starts, and with that it gives up the lock the migration runs under.
    """
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""
    if statement.strip():
        yield statement


class Journal:
    """A SQLite-backed record of every operation, open for the process's life."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._opened_at = _now()
        self._lock = threading.RLock()
        self._in_flight = OperationLocks(path)
        try:
            prepare_state_dir(path.parent)
            prepare_database(path)
            self._connection = sqlite3.connect(
                path,
                check_same_thread=False,
                isolation_level=None,
                timeout=_BUSY_SECONDS,
            )
            try:
                self._connection.row_factory = sqlite3.Row
                self._configure()
                self._migrate()
            except BaseException:
                self._connection.close()
                raise
        except (OSError, sqlite3.Error) as exc:
            msg = f"cannot open the journal at {path}: {exc}"
            raise JournalError(msg) from exc

    def _configure(self) -> None:
        cursor = self._connection.cursor()
        self._use_wal(cursor)
        cursor.execute("PRAGMA synchronous = FULL")
        cursor.execute("PRAGMA foreign_keys = ON")

    @staticmethod
    def _use_wal(cursor: sqlite3.Cursor) -> None:
        """Switch to write-ahead logging, waiting for whoever is in the way.

        The connection's timeout does not cover this one.  When two processes
        switch a new database at the same time, SQLite tells one of them that it
        is locked straight away, because waiting could leave both stuck.
        """
        deadline = time.monotonic() + _BUSY_SECONDS
        while True:
            try:
                cursor.execute("PRAGMA journal_mode = WAL")
            except sqlite3.OperationalError as exc:
                # The low byte is the error; the rest only says which kind of it.
                busy = exc.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY
                if not busy or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)
            else:
                return

    def _migrate(self) -> None:
        """Apply pending migrations, each in a transaction of its own.

        The version is read again once the write lock is held: another process
        may have applied the same migration while this one waited for it.
        """
        while self._pending_version(self._connection.cursor()) is not None:
            with self.transaction() as cursor:
                version = self._pending_version(cursor)
                if version is None:
                    return
                for statement in _statements(MIGRATIONS[version]):
                    cursor.execute(statement)
                cursor.execute(f"PRAGMA user_version = {version + 1}")

    def _pending_version(self, cursor: sqlite3.Cursor) -> int | None:
        """The version the journal is at, or `None` when it is up to date."""
        current: int = cursor.execute("PRAGMA user_version").fetchone()[0]
        if current > SCHEMA_VERSION:
            msg = (
                f"the journal at {self.path} was written by a newer ordo "
                f"(schema {current}, this build understands {SCHEMA_VERSION})"
            )
            raise JournalError(msg)
        return current if current < SCHEMA_VERSION else None

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Cursor]:
        """Run a write inside an immediate transaction, committed on success.

        Public because the classification cache composes with the journal
        rather than duplicating it: sharing one connection keeps the two in a
        single transaction domain, so a run that records an operation and the
        answer behind it does so atomically, and there is one file to back up
        instead of two.
        """
        with self._lock:
            cursor = self._connection.cursor()
            cursor.execute("BEGIN IMMEDIATE")
            try:
                yield cursor
            except BaseException:
                cursor.execute("ROLLBACK")
                raise
            cursor.execute("COMMIT")

    def check_writable(self) -> None:
        """Raise if nothing can be recorded now, and change nothing.

        For whoever touches a file before the journal takes note of it.  A
        read-only one is a `JournalError`; one that another process keeps locked
        is the same `OperationalError` as from any other write.
        """
        try:
            with self.transaction() as cursor:
                # Starting a transaction is not always enough to find out.
                cursor.execute("UPDATE operations SET state = state WHERE 0")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode & 0xFF != sqlite3.SQLITE_READONLY:
                raise
            msg = (
                "ordo is not allowed to write to its history, so it cannot undo. Check the "
                f"permissions of the folder {self.path.parent} and of the files in it"
            )
            raise JournalError(msg) from exc

    def close(self) -> None:
        with self._lock:
            self._connection.close()
            self._in_flight.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    # -- writing ---------------------------------------------------------

    def record(self, operation: PlannedOperation, *, state: OperationState) -> OperationRecord:
        """Insert an operation in `state` and return the stored row.

        Called with `state="pending"` this is the write-ahead half of the
        two-phase protocol: it must be committed before the filesystem is
        touched, or a crash would leave a move with no record of it.

        Raises `HandledElsewhereError` for a `pending` operation if another
        process got to the file first.
        """
        row_uuid = str(uuid_module.uuid4())
        created = _now()
        with self.transaction() as cursor:
            # Under the write lock, so that of two processes that get here with
            # the same file, the second one sees the row of the first.
            if state == "pending":
                self.ensure_not_handled_elsewhere(operation.source_path)
            cursor.execute(
                """
                INSERT INTO operations (
                    uuid, state, mode, source_path, source_name, planned_path,
                    content_hash, hash_algorithm, size_bytes, mtime_ns,
                    category, decided_by, decision_detail, confidence, reasoning,
                    created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row_uuid,
                    state,
                    operation.mode,
                    str(operation.source_path),
                    operation.source_name,
                    str(operation.planned_path),
                    operation.content_hash,
                    operation.hash_algorithm,
                    operation.size_bytes,
                    operation.mtime_ns,
                    operation.category,
                    operation.decided_by,
                    operation.decision_detail,
                    operation.confidence,
                    operation.reasoning,
                    created,
                ),
            )
            new_id = cursor.lastrowid
            # Before the commit, so no other process ever sees this row
            # `pending` without somebody behind it.
            if state == "pending" and new_id is not None and not self.hold(new_id):
                msg = f"operation {new_id} is already being carried out by another process"
                raise JournalError(msg)

        if new_id is None:  # pragma: no cover — sqlite always reports it
            msg = "the journal did not report an id for the inserted operation"
            raise JournalError(msg)
        stored = self.get(new_id)
        if stored is None:  # pragma: no cover
            msg = f"operation {new_id} vanished immediately after being written"
            raise JournalError(msg)
        return stored

    def standing_plan(
        self, operation: PlannedOperation, *, state: OperationState
    ) -> OperationRecord | None:
        """An identical row already waiting in `state`, if there is one.

        Identical means the same source, the same content and the same
        destination.  Any of the three differing makes it a different plan
        about a different situation, and worth its own row: the file was
        edited, a rule changed, a category moved.

        Only the states where nothing has happened yet can match — `planned`
        and `awaiting_approval`.  A `pending` row is a move in flight and an
        `applied` one is history; neither is something to reuse.  Matching on
        `applied` would be actively wrong, since a file reappearing at a path
        ordo already emptied is a *new* file that happens to share a name.
        """
        if state not in ("planned", "awaiting_approval"):
            msg = f"only a plan can stand; {state!r} is not one"
            raise JournalError(msg)
        return self._standing(operation, state)

    def standing_rejection(self, operation: PlannedOperation) -> OperationRecord | None:
        """The rejection that still answers this exact question, if there is one.

        Deliberately the same three columns `standing_plan` matches on, because
        a rejection is an answer to exactly the question a plan asks.  The same
        source, the same content, the same destination: change any one of them
        and ordo is proposing something the user has not been asked about.

        `planned_path` carries the composed filename, so this is stricter than
        matching the destination directory would be.  That asymmetry is chosen:
        matching too narrowly means ordo asks again, which is at worst
        annoying, while matching too broadly means ordo silently declines to
        mention a move it now wants to make under a different name.
        """
        return self._standing(operation, "rejected")

    def _standing(
        self, operation: PlannedOperation, state: OperationState
    ) -> OperationRecord | None:
        """The newest row in `state` with the same source, content and destination."""
        # `transaction()` is `BEGIN IMMEDIATE`, so this read takes the write
        # lock — once per candidate, which costs nothing while ordo is one
        # process at a time.  When the daemon makes that untrue, this is the
        # first place to look: a lookup that only reads should not be able to
        # block one that is trying to write.
        with self.transaction() as cursor:
            rows = cursor.execute(
                """
                SELECT * FROM operations
                 WHERE source_path = ? AND planned_path = ? AND state = ?
                 ORDER BY id DESC
                """,
                (str(operation.source_path), str(operation.planned_path), state),
            ).fetchall()
        records = map(_to_record, rows)
        digests: dict[str, str | None] = {}
        return next(
            (record for record in records if _same_content(record, operation, digests)), None
        )

    def claim_for_approval(self, operation_id: int) -> bool:
        """Take an operation out of the queue and into the crash window.

        Conditional on purpose.  Two `ordo review` processes — or one person
        and the daemon that is coming — can both read the same queued row and
        both decide to approve it; a plain update would let both proceed
        and the second would find the source already gone.  One statement, one
        row, exactly one winner, and the loser is told the operation is no
        longer queued rather than being handed a move that cannot happen.

        Returns whether this caller is the one that claimed it.  If it is, the
        operation is held until `release`.
        """
        if not self.hold(operation_id):
            return False
        with self.transaction() as cursor:
            cursor.execute(
                """
                UPDATE operations
                   SET state = 'pending'
                 WHERE id = ? AND state = 'awaiting_approval'
                """,
                (operation_id,),
            )
            claimed = cursor.rowcount == 1
        if not claimed:
            self.release(operation_id)
        return claimed

    def mark_claimed(
        self,
        operation_id: int,
        *,
        destination: Path,
        deduplicated: bool,
        trash_path: Path | None = None,
        placed_inode: int | None = None,
    ) -> None:
        """Note, just before it happens, what a move in flight is about to do.

        The row stays `pending`.  If the process stops here, this is how
        `reconcile` knows whether the file at `destination` is one ordo placed
        or one that belongs to somebody else.

        Refuses a row that is no longer `pending`: something else settled it,
        and the move has to stop before it touches anything.
        """
        with self.transaction() as cursor:
            cursor.execute(
                """
                UPDATE operations
                   SET applied_path = ?, deduplicated = ?, trash_path = ?,
                       placed_inode = ?
                 WHERE id = ? AND state = 'pending'
                """,
                (
                    str(destination),
                    int(deduplicated),
                    str(trash_path) if trash_path else None,
                    None if placed_inode is None else str(placed_inode),
                    operation_id,
                ),
            )
            if cursor.rowcount == 0:
                msg = f"operation {operation_id} is no longer in progress"
                raise JournalError(msg)

    def mark_applied(
        self,
        operation_id: int,
        *,
        applied_path: Path,
        deduplicated: bool = False,
        cross_filesystem: bool = False,
        trash_path: Path | None = None,
    ) -> None:
        """Close the crash window: the move finished and was verified."""
        self._update(
            operation_id,
            """
            UPDATE operations
               SET state = 'applied', applied_path = ?, deduplicated = ?,
                   cross_filesystem = ?, trash_path = ?, applied_at = ?, error = NULL
             WHERE id = ?
            """,
            (
                str(applied_path),
                int(deduplicated),
                int(cross_filesystem),
                str(trash_path) if trash_path else None,
                _now(),
                operation_id,
            ),
        )

    def mark_failed(self, operation_id: int, error: str) -> None:
        """The move did not happen.  The source is expected to be untouched.

        Whatever `mark_claimed` noted is dropped, since it did not come about.
        """
        self._update(
            operation_id,
            """
            UPDATE operations
               SET state = 'failed', error = ?, applied_path = NULL,
                   deduplicated = 0, trash_path = NULL, placed_inode = NULL
             WHERE id = ?
            """,
            (error, operation_id),
        )

    def mark_in_place(self, operation_id: int, *, found_at: Path) -> None:
        """The file was already where it was going, so there was nothing to do.

        Its own state rather than `applied`, because undo reverses what is
        `applied` and there is nothing here to reverse.
        """
        self._update(
            operation_id,
            """
            UPDATE operations
               SET state = 'in_place', applied_path = ?, error = NULL
             WHERE id = ?
            """,
            (str(found_at), operation_id),
        )

    def mark_undone(self, operation_id: int) -> None:
        self._update(
            operation_id,
            "UPDATE operations SET state = 'undone', undone_at = ? WHERE id = ?",
            (_now(), operation_id),
        )

    def mark_rejected(self, operation_id: int) -> bool:
        """Decline a move only if it is still queued; report whether it changed."""
        with self.transaction() as cursor:
            cursor.execute(
                """
                UPDATE operations
                   SET state = 'rejected', rejected_at = ?
                 WHERE id = ? AND state = 'awaiting_approval'
                """,
                (_now(), operation_id),
            )
            return cursor.rowcount == 1

    def mark_requeued(self, operation_id: int) -> bool:
        """Put a still-rejected move back in the queue; report whether it changed."""
        with self.transaction() as cursor:
            cursor.execute(
                """
                UPDATE operations
                   SET state = 'awaiting_approval', rejected_at = NULL
                 WHERE id = ? AND state = 'rejected'
                """,
                (operation_id,),
            )
            return cursor.rowcount == 1

    def _update(self, operation_id: int, sql: str, parameters: tuple[object, ...]) -> None:
        with self.transaction() as cursor:
            cursor.execute(sql, parameters)
            if cursor.rowcount == 0:
                msg = f"no operation with id {operation_id}"
                raise JournalError(msg)

    def hold(self, operation_id: int) -> bool:
        """Show other processes that this one is working on an operation.

        Returns `False` if another process already is.  See
        `ordo.journal.in_flight`.
        """
        return self._in_flight.take(operation_id)

    def release(self, operation_id: int) -> None:
        """Stop holding an operation, whatever state it was left in."""
        self._in_flight.release(operation_id)

    # -- reading ---------------------------------------------------------

    def get(self, operation_id: int) -> OperationRecord | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM operations WHERE id = ?", (operation_id,)
            ).fetchone()
        return _to_record(row) if row else None

    def recent(
        self,
        *,
        limit: int = 20,
        states: Sequence[OperationState] | None = None,
        since: datetime | None = None,
    ) -> list[OperationRecord]:
        clauses: list[str] = []
        parameters: list[object] = []
        if states:
            clauses.append(f"state IN ({','.join('?' * len(states))})")
            parameters.extend(states)
        if since is not None:
            clauses.append("created_at >= ?")
            parameters.append(since.astimezone(UTC).isoformat())

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        parameters.append(limit)
        with self._lock:
            rows = self._connection.execute(
                f"SELECT * FROM operations {where} ORDER BY id DESC LIMIT ?",  # noqa: S608
                parameters,
            ).fetchall()
        return [_to_record(row) for row in rows]

    def ensure_not_handled_elsewhere(self, source: Path) -> None:
        """Raise `HandledElsewhereError` if another ordo has `source` in hand.

        It is moving the file right now, or has done so since this journal was
        opened.  The second only counts if the file is gone: one that is there
        is a new file, or one the other move had to leave.  A move that was
        interrupted has nobody behind it, so it does not count either.
        """
        try:
            path = str(source).encode().decode()
        except UnicodeEncodeError:
            return  # no operation can have a name that is not valid UTF-8
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT * FROM operations
                 WHERE source_path = ?
                   AND (state = 'pending' OR (state = 'applied' AND applied_at >= ?))
                 ORDER BY id DESC
                """,
                (path, self._opened_at),
            ).fetchall()
        for found in map(_to_record, rows):
            in_hand = found.state == "pending" and self._in_flight.held_elsewhere(found.id)
            # Read again, because it may have finished in the meantime.
            latest = found if in_hand else self.get(found.id)
            moved = latest is not None and latest.state == "applied"
            if in_hand or (moved and not os.path.lexists(source)):
                msg = f"another ordo run is taking care of {source}"
                raise HandledElsewhereError(msg)

    def last_applied(self) -> OperationRecord | None:
        """The move finished last and not undone, in the order of `applied_since`."""
        with self._lock:
            row = self._connection.execute(
                """
                SELECT * FROM operations
                 WHERE state = 'applied'
                 ORDER BY applied_at DESC, id DESC
                 LIMIT 1
                """
            ).fetchone()
        return _to_record(row) if row else None

    def applied_since(self, moment: datetime) -> list[OperationRecord]:
        """Every move finished since then and not undone, the last one first.

        Without a limit, because undo has to reach all of them.  By when the
        file moved: one approved with `ordo review` may have been recorded long
        before that.
        """
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT * FROM operations
                 WHERE state = 'applied' AND applied_at >= ?
                 ORDER BY applied_at DESC, id DESC
                """,
                (moment.astimezone(UTC).isoformat(),),
            ).fetchall()
        return [_to_record(row) for row in rows]

    def pending(self) -> list[OperationRecord]:
        """Operations in flight, or that were when their process stopped."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM operations WHERE state = 'pending' ORDER BY id"
            ).fetchall()
        return [_to_record(row) for row in rows]

    def with_content(self, digest: str, *, size: int, algorithm: str) -> list[OperationRecord]:
        """Operations on a file with this content, in any state.

        One hashed with another algorithm cannot be compared here.  It counts if
        the size is the same, because it may be about this content, and the
        caller has to compare it with its own algorithm.
        """
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT * FROM operations
                 WHERE size_bytes = ? AND (content_hash = ? OR hash_algorithm != ?)
                """,
                (size, digest, algorithm),
            ).fetchall()
        return [_to_record(row) for row in rows]

    def destinations(self) -> set[Path]:
        """Every folder an operation was going to file something into."""
        with self._lock:
            rows = self._connection.execute("SELECT planned_path FROM operations").fetchall()
        return {Path(row["planned_path"]).parent for row in rows}

    def awaiting_approval(self) -> list[OperationRecord]:
        """The queue assisted mode fills, oldest first.

        Ascending and unbounded, where `recent` is descending and capped.  Both
        properties are load-bearing.  A queue is worked from the front, and
        `reversed(recent(limit=20))` over a backlog of two hundred returns the
        *newest* twenty in ascending order — the wrong twenty, sorted
        convincingly.  And a queue whose end you cannot see is a queue you
        cannot trust; the row count is bounded by files you have scanned.
        """
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM operations WHERE state = 'awaiting_approval' ORDER BY id"
            ).fetchall()
        return [_to_record(row) for row in rows]

    def count_by_state(self) -> dict[str, int]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT state, COUNT(*) AS total FROM operations GROUP BY state"
            ).fetchall()
        return {row["state"]: row["total"] for row in rows}

    def count_by_source(self) -> dict[str, int]:
        """How many decisions each layer of the cascade produced.

        The number `ordo stats` exists for: if the expensive layer is doing all
        the work, the rules need writing, and if it is doing none, the model is
        not earning its second per file.
        """
        with self._lock:
            rows = self._connection.execute(
                "SELECT decided_by, COUNT(*) AS total FROM operations GROUP BY decided_by"
            ).fetchall()
        return {row["decided_by"]: row["total"] for row in rows}

    def count_by_category(self) -> dict[str, int]:
        """Where files went, most-used destination first."""
        with self._lock:
            rows = self._connection.execute(
                "SELECT category, COUNT(*) AS total FROM operations "
                "GROUP BY category ORDER BY total DESC"
            ).fetchall()
        return {row["category"]: row["total"] for row in rows}

    def confidence_summary(self) -> tuple[int, float | None]:
        """Return `(decisions carrying a confidence, their mean)`.

        Rules record 1.0 and fallbacks 0.0, so this is only meaningful read
        beside `count_by_source` — which is how `ordo stats` prints it.
        """
        with self._lock:
            row = self._connection.execute(
                "SELECT COUNT(confidence) AS n, AVG(confidence) AS mean FROM operations"
            ).fetchone()
        return int(row["n"]), None if row["mean"] is None else float(row["mean"])

    # -- maintenance -----------------------------------------------------

    def purge_older_than(self, days: int, *, now: datetime | None = None) -> int:
        """Delete finished operations and plans older than `days`, returning how many.

        Only terminal states are eligible: an operation still in `pending`
        describes a file whose fate is unresolved, and dropping it would strand
        that file with nothing to reconcile against.  One waiting for approval
        is a question nobody has answered yet.
        """
        expired, parameters = self._expired(days, now)
        with self.transaction() as cursor:
            cursor.execute(f"DELETE FROM operations WHERE {expired}", parameters)  # noqa: S608
            return cursor.rowcount

    def count_older_than(self, days: int, *, now: datetime | None = None) -> int:
        """How many operations `purge_older_than` would delete."""
        expired, parameters = self._expired(days, now)
        with self._lock:
            row = self._connection.execute(
                f"SELECT COUNT(*) AS total FROM operations WHERE {expired}",  # noqa: S608
                parameters,
            ).fetchone()
        return int(row["total"])

    @staticmethod
    def _expired(days: int, now: datetime | None) -> tuple[str, tuple[str, ...]]:
        """The one rule for what retention deletes, as a condition and its values."""
        cutoff = ((now or datetime.now(UTC)) - timedelta(days=days)).astimezone(UTC).isoformat()
        placeholders = ",".join("?" * len(TERMINAL_STATES))
        return (
            f"state IN ({placeholders}) AND {_FINISHED_AT} < ?",
            (*sorted(TERMINAL_STATES), cutoff),
        )

    def purge_everything(self) -> tuple[int, int]:
        """Erase every operation, every remembered classification and every vector.

        The two deletions are one transaction because they are one act.  A
        purge that emptied `operations` and left `classifications` behind would
        leave the model's prose about those same documents on disk — "fatura do
        cartao de credito de marco" is a sentence about somebody's finances —
        while reporting that the history was erased.  That is a purge that lies.

        It names the `classifications` table directly rather than calling
        `ClassificationCache.clear()`, and that is deliberate: `transaction()`
        opens `BEGIN IMMEDIATE` and does not nest, so routing the second delete
        through the cache would either need a second transaction — losing
        atomicity — or raise "cannot start a transaction within a transaction".
        Both tables are declared in `journal.schema`, so this module is their
        owner; the cache is a view over one of them.

        `embeddings` goes with them for the same reason and not by analogy: a
        vector is a lossy picture of one of your documents, and one left behind
        after a purge is a picture of a document ordo has just claimed to have
        forgotten.  It is counted with the classifications rather than reported
        separately, because to the person running `ordo purge` they are one
        thing — what ordo knew about the contents of a file.

        Replaces the earlier `purge_all`, which touched only `operations`.
        """
        with self.transaction() as cursor:
            cursor.execute("DELETE FROM operations")
            operations = cursor.rowcount
            cursor.execute("DELETE FROM classifications")
            classifications = cursor.rowcount
            cursor.execute("DELETE FROM embeddings")
            classifications += cursor.rowcount
        with self._lock:
            self._connection.execute("VACUUM")
        return operations, classifications

    def iter_all(self, *, since: datetime | None = None) -> Iterator[OperationRecord]:
        """Every operation, oldest first, without a ceiling.

        `recent` is capped by `LIMIT ?` with no offset, which is right for a
        screen and wrong for `ordo export`: a person exercising a data-access
        right is owed all of it, not the most recent twenty.  A generator so
        that the whole journal never has to be resident at once.
        """
        clause = "" if since is None else "WHERE created_at >= ?"
        parameters = () if since is None else (since.astimezone(UTC).isoformat(),)
        with self._lock:
            rows = self._connection.execute(
                f"SELECT * FROM operations {clause} ORDER BY id",  # noqa: S608
                parameters,
            ).fetchall()
        for row in rows:
            yield _to_record(row)
