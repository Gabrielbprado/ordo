"""Turning a decision into a concrete, validated plan.

This is the only place a category slug becomes a filesystem path.  Everything
upstream deals in slugs from a closed set; everything downstream deals in a
path that has already been through `resolve_safe_destination`.

The planner also decides nothing on its own.  If the router had no answer, the
caller passes a triage decision — "on doubt, `_triagem`" is enforced by the
router, not smuggled in here as a default.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ordo.config.models import Config
from ordo.errors import FileSystemError, OrdoError, SourceInUseError
from ordo.journal.store import OperationRecord, PlannedOperation
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.pipeline.naming import build_filename
from ordo.safety.fsops import (
    HASH_ALGORITHM,
    hash_file,
    may_delete_duplicate,
    open_regular_file,
)
from ordo.safety.paths import numbered_variants, resolve_safe_destination
from ordo.safety.writers import no_writers

__all__ = ["PreviewOutcome", "may_delete_source", "plan_operation", "preview_operation"]


@dataclass(frozen=True, slots=True)
class PreviewOutcome:
    """Where an operation would land, for display before it moves."""

    final_path: Path
    state: Literal["planned", "collision", "duplicate", "in_place", "in_use"]
    #: Why the move would leave the file where it is, when the state is `in_use`.
    reason: str | None = None


def plan_operation(
    candidate: FileCandidate,
    decision: Decision,
    config: Config,
    *,
    content_hash: str | None = None,
) -> PlannedOperation:
    """Produce the operation that would carry out `decision` for `candidate`.

    Raises a `SafetyError` subclass if the destination cannot be resolved
    safely — the caller must not fall back to some other location.
    """
    root = config.destination_for(decision.category)
    filename = build_filename(candidate, decision, config.naming)

    destination = resolve_safe_destination(
        root=root,
        filename=filename,
        allowed_roots=config.allowed_roots,
    )

    # A layer that keyed a cache on the digest has already read the whole
    # file; hashing it again here would be a second full read per decision.
    if content_hash is None:
        digest, size = hash_file(candidate.path)
    else:
        digest, size = content_hash, candidate.size_bytes

    return PlannedOperation(
        source_path=candidate.path,
        planned_path=destination,
        content_hash=digest,
        hash_algorithm=HASH_ALGORITHM,
        size_bytes=size,
        mtime_ns=candidate.mtime_ns,
        category=decision.category,
        decided_by=decision.decided_by,
        decision_detail=decision.detail,
        confidence=decision.confidence,
        # Dropped at the boundary rather than earlier, so that `ordo run`
        # still shows you the model's sentence on screen while nothing about
        # your document is written to disk.  `decision_detail` survives either
        # way: it names the layer and the model, not the contents.
        reasoning=decision.reasoning if config.privacy.keep_reasoning else "",
        mode=config.mode,
    )


def preview_operation(
    operation: PlannedOperation | OperationRecord,
    *,
    occupied: Mapping[Path, tuple[int, str]] | None = None,
    max_collisions: int = 1000,
) -> PreviewOutcome:
    """Predict the final path and outcome without touching the filesystem.

    Mirrors `safe_move`'s choice of numbered variant, duplicate, in-place and
    in-use outcomes for display.  The real move still decides the name
    atomically; this is information, not a reservation.

    A disk without hard links also needs a file that nobody is writing to, and
    only trying shows which disks those are, so there it says `planned`.
    """
    outcome = _preview_name(operation, occupied or {}, max_collisions)
    if outcome.state != "in_place" and (
        outcome.state == "duplicate" or _is_on_another_disk(operation, outcome.final_path)
    ):
        reason = _in_use(operation.source_path)
        if reason is not None:
            return PreviewOutcome(outcome.final_path, "in_use", reason)
    return outcome


def may_delete_source(operation: PlannedOperation | OperationRecord, kept_at: Path) -> bool:
    """Whether `duplicate_disposal = "unlink"` deletes this file as a duplicate of `kept_at`."""
    try:
        return may_delete_duplicate(operation.source_path.lstat(), kept_at.lstat())
    except OSError:
        return False


def _is_on_another_disk(operation: PlannedOperation | OperationRecord, final_path: Path) -> bool:
    """Whether the move would leave the disk the source is on.

    A folder that does not exist yet will be on the disk of the nearest one
    above it that does.
    """
    folder = final_path.parent
    try:
        while not folder.exists():
            folder = folder.parent
        return operation.source_path.stat().st_dev != folder.stat().st_dev
    except OSError:
        return False


def _in_use(source: Path) -> str | None:
    fd = open_regular_file(source)
    try:
        with no_writers(fd, source):
            return None
    except SourceInUseError as exc:
        return str(exc)
    finally:
        os.close(fd)


def _preview_name(
    operation: PlannedOperation | OperationRecord,
    reserved: Mapping[Path, tuple[int, str]],
    max_collisions: int,
) -> PreviewOutcome:
    try:
        source_stat = operation.source_path.stat()
    except OSError:
        source_stat = None

    for attempt, name in enumerate(
        numbered_variants(operation.planned_path.name, limit=max_collisions)
    ):
        candidate = operation.planned_path.parent / name
        try:
            existing = candidate.lstat()
        except OSError:
            existing = None

        if existing and source_stat and os.path.samestat(existing, source_stat):
            return PreviewOutcome(candidate, "in_place")

        taken = reserved.get(candidate)
        if taken is not None:
            if taken == (operation.size_bytes, operation.content_hash):
                return PreviewOutcome(candidate, "duplicate")
            continue

        if existing is None:
            return PreviewOutcome(candidate, "collision" if attempt > 0 else "planned")
        if stat.S_ISREG(existing.st_mode) and existing.st_size == operation.size_bytes:
            try:
                digest, _ = hash_file(candidate, operation.hash_algorithm)
            except (OrdoError, OSError):
                digest = ""
            if digest == operation.content_hash:
                return PreviewOutcome(candidate, "duplicate")

    msg = f"no free name for {operation.planned_path} after {max_collisions} attempts"
    raise FileSystemError(msg)
