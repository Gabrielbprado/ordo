"""The organizing pipeline: route, plan, execute, approve, undo."""

from __future__ import annotations

from ordo.pipeline.approval import (
    ApprovalOutcome,
    ApprovalResult,
    approve_operation,
    approve_plan,
    reject_operation,
    reject_plan,
    requeue_operation,
    stale_reason,
)
from ordo.pipeline.decision import Decision, DecisionSource, FileCandidate
from ordo.pipeline.executor import ExecutionResult, apply_operation, execute
from ordo.pipeline.naming import build_filename
from ordo.pipeline.planner import plan_operation
from ordo.pipeline.router import SkipReason, route, should_consider
from ordo.pipeline.undo import UndoResult, undo_operation

__all__ = [
    "ApprovalOutcome",
    "ApprovalResult",
    "Decision",
    "DecisionSource",
    "ExecutionResult",
    "FileCandidate",
    "SkipReason",
    "UndoResult",
    "apply_operation",
    "approve_operation",
    "approve_plan",
    "build_filename",
    "execute",
    "plan_operation",
    "reject_operation",
    "reject_plan",
    "requeue_operation",
    "route",
    "should_consider",
    "stale_reason",
    "undo_operation",
]
