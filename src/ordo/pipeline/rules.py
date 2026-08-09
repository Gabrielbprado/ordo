"""Layer 1 of the cascade: deterministic rules.

This layer costs nothing and is completely predictable, which is why it runs
first.  A `.rpm` is an installer; no amount of reading its contents will make
that more true.  Everything the rules can settle is work the classifier never
has to do — and work whose outcome the user can reason about without ever
thinking about a model.

Rules are evaluated in declaration order and the first match wins, so a user
can put a specific rule above a general one and get the obvious behaviour.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from functools import lru_cache

from ordo.config.models import Rule
from ordo.pipeline.decision import Decision, FileCandidate

__all__ = ["match_rules"]


@lru_cache(maxsize=256)
def _compiled(pattern: str) -> re.Pattern[str]:
    """Compile once per distinct pattern; rules are reused for every file."""
    return re.compile(pattern)


def match_rules(candidate: FileCandidate, rules: Sequence[Rule]) -> Decision | None:
    """Return the first matching rule's decision, or `None` if none applies."""
    for rule in rules:
        reason = _why_it_matches(candidate, rule)
        if reason is not None:
            return Decision(
                category=rule.category,
                decided_by="rule",
                detail=f"rule {rule.name!r} matched: {reason}",
                confidence=1.0,
            )
    return None


def _why_it_matches(candidate: FileCandidate, rule: Rule) -> str | None:
    """Return a human-readable reason, or `None` when the rule does not apply.

    Every declared condition must hold.  Returning the reason rather than a
    bare boolean is what lets `ordo explain` tell the user which part of which
    rule was responsible.
    """
    reasons: list[str] = []

    if rule.extensions:
        if candidate.extension not in rule.extensions:
            return None
        reasons.append(f"extension {candidate.extension!r}")

    if rule.name_pattern is not None:
        if not _compiled(rule.name_pattern).search(candidate.name):
            return None
        reasons.append(f"name matches {rule.name_pattern!r}")

    if rule.min_size_bytes is not None:
        if candidate.size_bytes < rule.min_size_bytes:
            return None
        reasons.append(f"size >= {rule.min_size_bytes} bytes")

    if rule.max_size_bytes is not None:
        if candidate.size_bytes > rule.max_size_bytes:
            return None
        reasons.append(f"size <= {rule.max_size_bytes} bytes")

    return ", ".join(reasons) if reasons else None
