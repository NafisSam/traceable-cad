"""Audit gate: drop any DDx / plan / safety-net / pathway line without a complete trace.

A line is kept if at least one of its chains is complete: patient span -> finding -> rule/gate -> cited
claim (citable status) whose source applies to this patient. Upstream chains (e.g. the gate of the
hypothesis a plan step depends on) must be complete too. Dropped lines are kept for the report appendix.
"""
from __future__ import annotations

from .trace import OutputLine


class AuditError(AssertionError):
    pass


NOT_APPLICABLE = ": not applicable ("


def _only_scope(problems: list[str]) -> bool:
    """True when every problem is just 'source not applicable to this patient' (trigger/scope false), i.e. the line
    was not triggered — not a broken trace."""
    return bool(problems) and all(NOT_APPLICABLE in p for p in problems)


def audit(lines: list[OutputLine], strict: bool = False) -> tuple[list[OutputLine], list[OutputLine]]:
    """-> (kept, dropped). Lines whose only problem is a false applicability/trigger are marked
    `not_triggered` and are in neither list (see `not_triggered()`); `dropped` holds genuine trace failures only."""
    kept, dropped = [], []
    dropped_ids: set[tuple[str, str]] = set()
    nt_ids: set[tuple[str, str]] = set()
    for line in lines:
        line.not_triggered = False
        if not line.chains:
            line.kept, line.drop_reasons = False, ["no trace chain"]
        else:
            problems = [c.problems() for c in line.chains]
            if any(not p for p in problems):
                line.kept, line.drop_reasons = True, []
            else:
                line.kept = False
                line.drop_reasons = sorted({x for p in problems for x in p})
                line.not_triggered = all(_only_scope(p) for p in problems)
        # evidence sub-lines cannot survive without their parent DDx line
        if line.kept and line.parent and ("ddx", line.parent) in dropped_ids | nt_ids:
            line.kept = False
            line.not_triggered = ("ddx", line.parent) in nt_ids
            line.drop_reasons = [f"parent DDx line {line.parent} was "
                                 + ("not triggered" if line.not_triggered else "dropped")]
        if line.kept:
            kept.append(line)
        elif line.not_triggered:
            nt_ids.add((line.kind, line.id))
        else:
            dropped.append(line)
            dropped_ids.add((line.kind, line.id))
    if strict and dropped:
        raise AuditError("audit gate dropped untraced lines:\n" + "\n".join(
            f"  {l.kind} {l.id}: {'; '.join(l.drop_reasons)}" for l in dropped))
    return kept, dropped


def not_triggered(lines: list[OutputLine]) -> list[OutputLine]:
    """Lines (after `audit`) that were not triggered because a source's scope does not cover this patient."""
    return [l for l in lines if getattr(l, "not_triggered", False)]
