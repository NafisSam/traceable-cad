"""Finding store. present / absent / unknown + certainty + verbatim span + origin.

Invariant: unknown never becomes absent. An observation can only set `absent` if it carries a verbatim
span (the patient/judge actually said it). `unknown` observations never overwrite anything.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Optional

State = Literal["present", "absent", "unknown"]
Certainty = Literal["explicit", "uncertain"]
Origin = Literal["statement", "intake", "answer", "exam", "lab", "simulated"]


@dataclass
class Observation:
    finding_id: str
    state: State
    value: Any = None
    subtype: Optional[str] = None
    certainty: Certainty = "explicit"
    span: str = ""
    origin: Origin = "statement"
    action_idx: Optional[int] = None      # None = patient statement; 1..5 = action number
    action_id: Optional[str] = None
    question: Optional[str] = None
    answer: Optional[str] = None
    gloss_en: Optional[str] = None        # English meaning of a non-English span (display only)

    def to_dict(self) -> dict:
        return asdict(self)


class RejectedObservation(ValueError):
    pass


@dataclass
class FindingStore:
    current: dict[str, Observation] = field(default_factory=dict)
    history: list[Observation] = field(default_factory=list)
    rejected: list[tuple[Observation, str]] = field(default_factory=list)

    def get(self, fid: str) -> Optional[Observation]:
        return self.current.get(fid)

    def state(self, fid: str) -> State:
        ob = self.current.get(fid)
        return ob.state if ob else "unknown"

    def update(self, ob: Observation) -> bool:
        """Apply an observation. Returns True if the current state changed."""
        if ob.state == "unknown":
            self.history.append(ob)
            return False
        if ob.state == "absent" and not (ob.span or "").strip():
            reason = "absent requires a verbatim span (unknown never becomes absent)"
            self.rejected.append((ob, reason))
            return False
        if ob.state == "present" and ob.value is None and not (ob.span or "").strip() and ob.origin != "simulated":
            self.rejected.append((ob, "present requires a verbatim span"))
            return False
        self.history.append(ob)
        self.current[ob.finding_id] = ob
        return True

    def copy(self) -> "FindingStore":
        return FindingStore(dict(self.current), list(self.history), list(self.rejected))

    def with_hypothetical(self, ob: Observation) -> "FindingStore":
        s = FindingStore(dict(self.current), [], [])
        s.current[ob.finding_id] = ob
        return s

    def snapshot(self) -> dict[str, dict]:
        return {k: v.to_dict() for k, v in sorted(self.current.items())}
