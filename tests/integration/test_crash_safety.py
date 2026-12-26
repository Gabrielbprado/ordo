"""Crash safety under a real SIGKILL.

These tests kill a genuine child process with SIGKILL — no cleanup handlers,
no flushed buffers, no chance to write anything — at each interesting point of
the two-phase protocol, then reconcile in the parent and check the invariant
that matters:

    the content exists in exactly one live place.

Never zero, never two.  Simulating the crash by raising an exception would
test the exception handling; killing the process tests what actually happens
when the machine loses power mid-move.
"""

from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from ordo.journal.reconcile import reconcile
from ordo.journal.store import Journal
from ordo.safety.fsops import hash_file

CONTENT = "conteudo que nao pode ser perdido"

# The child records the pending row exactly as the executor does, performs as
# much of the move as the requested crash point allows, and then dies.
CHILD = textwrap.dedent("""
    import os, shutil, signal, sys
    from pathlib import Path

    from ordo.journal.store import Journal, PlannedOperation
    from ordo.safety.fsops import HASH_ALGORITHM, hash_file, safe_move

    crash_at, journal_path, source, destination = sys.argv[1:5]
    source, destination = Path(source), Path(destination)

    journal = Journal(Path(journal_path))
    digest, size = hash_file(source)
    record = journal.record(
        PlannedOperation(
            source_path=source,
            planned_path=destination,
            content_hash=digest,
            hash_algorithm=HASH_ALGORITHM,
            size_bytes=size,
            mtime_ns=source.stat().st_mtime_ns,
            category="nf",
            decided_by="rule",
            mode="auto",
        ),
        state="pending",
    )

    def die():
        os.kill(os.getpid(), signal.SIGKILL)

    def note(claim):
        journal.mark_claimed(
            record.id,
            destination=claim.destination,
            deduplicated=claim.deduplicated,
            trash_path=claim.trash_path,
            placed_inode=claim.placed_inode,
        )

    if crash_at == "after_pending":
        die()

    if crash_at == "after_copy":
        # The state a cross-device move is in between copying and removing
        # the source: the content exists twice.
        shutil.copy2(source, destination)
        journal.mark_claimed(
            record.id,
            destination=destination,
            deduplicated=False,
            placed_inode=destination.stat().st_ino,
        )
        die()

    if crash_at == "after_partial_copy":
        # A copy that never finished: a temporary file with truncated content.
        temp = destination.parent / ".ordo-tmp-interrompido"
        temp.write_text(source.read_text(encoding="utf-8")[:5], encoding="utf-8")
        die()

    if crash_at == "after_move":
        safe_move(source, destination, allowed_roots=[destination.parent], on_claim=note)
        die()

    raise SystemExit(f"unknown crash point {crash_at}")
""")


@pytest.fixture
def scene(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Return `(journal path, source, destination)` with the source in place."""
    downloads = tmp_path / "Downloads"
    documents = tmp_path / "Documentos"
    downloads.mkdir()
    documents.mkdir()
    source = downloads / "nota.pdf"
    source.write_text(CONTENT, encoding="utf-8")
    return tmp_path / "journal.sqlite3", source, documents / "nota.pdf"


def crash_child(script: Path, crash_at: str, scene: tuple[Path, Path, Path]) -> None:
    journal_path, source, destination = scene
    completed = subprocess.run(
        [sys.executable, str(script), crash_at, str(journal_path), str(source), str(destination)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == -9, (
        f"the child was supposed to die by SIGKILL, got {completed.returncode}\n{completed.stderr}"
    )


@pytest.fixture
def child_script(tmp_path: Path) -> Path:
    script = tmp_path / "crashing_child.py"
    script.write_text(CHILD, encoding="utf-8")
    return script


def live_copies(source: Path, destination_dir: Path) -> list[Path]:
    """Every readable file holding the original content."""
    found = []
    if source.is_file() and source.read_text(encoding="utf-8") == CONTENT:
        found.append(source)
    for path in sorted(destination_dir.iterdir()):
        if path.is_file() and path.read_text(encoding="utf-8") == CONTENT:
            found.append(path)
    return found


@pytest.mark.parametrize(
    "crash_at", ["after_pending", "after_copy", "after_partial_copy", "after_move"]
)
def test_content_survives_in_exactly_one_place(
    crash_at: str, scene: tuple[Path, Path, Path], child_script: Path
) -> None:
    journal_path, source, destination = scene

    crash_child(child_script, crash_at, scene)

    # Before reconciliation the journal knows an operation was in flight.
    with Journal(journal_path) as journal:
        assert len(journal.pending()) == 1

        report = reconcile(journal, now=1e12)

        assert report.total == 1
        assert journal.pending() == [], "reconciliation must resolve every pending row"
        record = journal.recent(limit=1)[0]
        assert record.state in ("applied", "failed")

    survivors = live_copies(source, destination.parent)
    assert len(survivors) == 1, f"expected exactly one live copy, found {survivors}"
    assert hash_file(survivors[0])[0]


def test_crash_before_the_move_rolls_back(
    scene: tuple[Path, Path, Path], child_script: Path
) -> None:
    journal_path, source, destination = scene

    crash_child(child_script, "after_pending", scene)

    with Journal(journal_path) as journal:
        report = reconcile(journal)
        assert len(report.rolled_back) == 1

    assert source.read_text(encoding="utf-8") == CONTENT
    assert not destination.exists()


def test_crash_after_the_move_is_completed_not_reverted(
    scene: tuple[Path, Path, Path], child_script: Path
) -> None:
    journal_path, source, destination = scene

    crash_child(child_script, "after_move", scene)

    with Journal(journal_path) as journal:
        report = reconcile(journal)
        assert len(report.completed) == 1
        record = journal.recent(limit=1)[0]
        assert record.state == "applied"
        assert record.applied_path == destination

    assert destination.read_text(encoding="utf-8") == CONTENT
    assert not source.exists()


def test_crash_between_copy_and_source_removal_leaves_no_duplicate(
    scene: tuple[Path, Path, Path], child_script: Path
) -> None:
    journal_path, source, destination = scene

    crash_child(child_script, "after_copy", scene)
    assert source.exists() and destination.exists(), "the crash should leave two copies"

    with Journal(journal_path) as journal:
        reconcile(journal)

    assert destination.read_text(encoding="utf-8") == CONTENT
    assert not source.exists(), "reconciliation must collapse the duplicate"


def test_abandoned_temporary_files_are_swept(
    scene: tuple[Path, Path, Path], child_script: Path
) -> None:
    journal_path, source, destination = scene

    crash_child(child_script, "after_partial_copy", scene)
    temp = destination.parent / ".ordo-tmp-interrompido"
    assert temp.exists()

    with Journal(journal_path) as journal:
        # `now` far in the future, so the abandoned file is past its grace period.
        report = reconcile(journal, now=1e12)

    assert not temp.exists()
    assert report.removed_temp_files == [temp]
    assert source.read_text(encoding="utf-8") == CONTENT


def test_reconciliation_is_idempotent(scene: tuple[Path, Path, Path], child_script: Path) -> None:
    # Running it twice — a crash during reconciliation itself — must not
    # change the outcome.
    journal_path, _source, destination = scene

    crash_child(child_script, "after_copy", scene)

    with Journal(journal_path) as journal:
        reconcile(journal)
        state_after_first = journal.recent(limit=1)[0]
        second = reconcile(journal)

    assert second.total == 0
    assert state_after_first.state == "applied"
    assert destination.read_text(encoding="utf-8") == CONTENT
