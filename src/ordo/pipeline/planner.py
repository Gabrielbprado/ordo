"""Turning a decision into a concrete, validated plan.

This is the only place a category slug becomes a filesystem path.  Everything
upstream deals in slugs from a closed set; everything downstream deals in a
path that has already been through `resolve_safe_destination`.

The planner also decides nothing on its own.  If the router had no answer, the
caller passes a triage decision — "on doubt, `_triagem`" is enforced by the
router, not smuggled in here as a default.
"""

from __future__ import annotations

from ordo.config.models import Config
from ordo.journal.store import PlannedOperation
from ordo.pipeline.decision import Decision, FileCandidate
from ordo.pipeline.naming import build_filename
from ordo.safety.fsops import HASH_ALGORITHM, hash_file
from ordo.safety.paths import resolve_safe_destination

__all__ = ["plan_operation"]


def plan_operation(
    candidate: FileCandidate,
    decision: Decision,
    config: Config,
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

    digest, size = hash_file(candidate.path)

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
        reasoning=decision.reasoning,
        mode=config.mode,
    )
