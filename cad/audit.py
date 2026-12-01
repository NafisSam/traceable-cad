"""Audit gate: drop any DDx / plan / safety-net / pathway line without a complete trace.

A line is kept if at least one of its chains is complete: patient span -> finding -> rule/gate -> cited
claim (citable status) whose source applies to this patient. Upstream chains (e.g. the gate of the
hypothesis a plan step depends on) must be complete too. Dropped lines are kept for the report appendix.
"""
from __future__ import annotations

from .trace import OutputLine


class AuditError(AssertionError):
    pass


def audit(lines: list[OutputLine], strict: bool = False) -> tuple[list[OutputLine], list[OutputLine]]:
    kept, dropped = [], []
    dropped_ids: set[tuple[str, str]] = set()
    for line in lines:
        if not line.chains:
            line.kept, line.drop_reasons = False, ["no trace chain"]
        else:
            problems = [c.problems() for c in line.chains]
            if any(not p for p in problems):
                line.kept, line.drop_reasons = True, []
            else:
                line.kept = False
                line.drop_reasons = sorted({x for p in problems for x in p})
        # evidence sub-lines cannot survive without their parent DDx line
        if line.kept and line.parent and ("ddx", line.parent) in dropped_ids:
            line.kept, line.drop_reasons = False, [f"parent DDx line {line.parent} was dropped"]
        (kept if line.kept else dropped).append(line)
        if not line.kept:
            dropped_ids.add((line.kind, line.id))
    if strict and dropped:
        raise AuditError("audit gate dropped untraced lines:\n" + "\n".join(
            f"  {l.kind} {l.id}: {'; '.join(l.drop_reasons)}" for l in dropped))
    return kept, dropped
