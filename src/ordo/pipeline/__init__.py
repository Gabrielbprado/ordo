"""The organizing pipeline: route, plan, execute, undo."""

from __future__ import annotations

from ordo.pipeline.decision import Decision, DecisionSource, FileCandidate
from ordo.pipeline.executor import ExecutionResult, apply_operation, execute
from ordo.pipeline.naming import build_filename
from ordo.pipeline.planner import plan_operation
from ordo.pipeline.router import SkipReason, route, should_consider
from ordo.pipeline.undo import UndoResult, undo_operation

__all__ = [
    "Decision",
    "DecisionSource",
    "ExecutionResult",
    "FileCandidate",
    "SkipReason",
    "UndoResult",
    "apply_operation",
    "build_filename",
    "execute",
    "plan_operation",
    "route",
    "should_consider",
    "undo_operation",
]
