"""Trace data model: patient words -> finding -> rule/gate -> source/claim (+ applicability) -> output line."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from .kb import CITABLE_STATUSES
from .state import Observation


@dataclass
class Evidence:
    finding_id: str
    state: str
    value: Any = None
    certainty: str = "explicit"
    span: str = ""
    origin: str = "statement"
    action_idx: Optional[int] = None
    action_id: Optional[str] = None
    question: Optional[str] = None
    answer: Optional[str] = None
    gloss_en: Optional[str] = None

    @classmethod
    def from_obs(cls, ob: Optional[Observation], fid: str) -> "Evidence":
        if ob is None:
            return cls(finding_id=fid, state="unknown")
        return cls(finding_id=fid, state=ob.state, value=ob.value, certainty=ob.certainty, span=ob.span,
                   origin=ob.origin, action_idx=ob.action_idx, action_id=ob.action_id,
                   question=ob.question, answer=ob.answer, gloss_en=ob.gloss_en)


@dataclass
class Citation:
    ref: str
    source_id: str
    claim_id: Optional[str]
    claim_text: Optional[str]
    locator: Optional[str]
    status: Optional[str]
    applicable: bool
    applicability_note: str = ""
    note: str = ""
    applicability_unknown: bool = False      # fired, but a missing demographic made applies_when undecidable
    review_status: Optional[str] = None      # e.g. ai_draft (pending physician review)

    def problems(self) -> list[str]:
        p = []
        if not self.claim_id:
            p.append(f"{self.ref}: no claim id (source-only citation)")
        elif not self.claim_text:
            p.append(f"{self.ref}: claim not found")
        if self.status not in CITABLE_STATUSES:
            p.append(f"{self.ref}: status {self.status!r} is not citable")
        if not self.applicable:
            p.append(f"{self.ref}: not applicable ({self.applicability_note})")
        return p


@dataclass
class Chain:
    link: str                      # rule id, "gate:H_x", "indication:P_x", "show_when:SN_x", "force:R_x"
    link_kind: str                 # rule | safety | gate | indication | show_when | forced
    condition: str
    evidence: list[Evidence] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)
    upstream: list["Chain"] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def all_evidence(self) -> list[Evidence]:
        ev = list(self.evidence)
        for u in self.upstream:
            ev += u.all_evidence()
        return ev

    def problems(self) -> list[str]:
        p = []
        if not self.link:
            p.append("no rule/gate link")
        ev = self.all_evidence()
        if not ev:
            p.append(f"{self.link}: no patient finding")
        for e in ev:
            if e.state == "unknown":
                p.append(f"{self.link}: finding {e.finding_id} is unknown")
            elif not (e.span or "").strip():
                p.append(f"{self.link}: finding {e.finding_id} has no verbatim patient span")
        if not self.citations:
            p.append(f"{self.link}: no source/claim citation")
        for c in self.citations:
            p += [f"{self.link}: {x}" for x in c.problems()]
        for u in self.upstream:
            p += [f"upstream {x}" for x in u.problems()]
        return p

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class OutputLine:
    kind: str                      # ddx | ddx_for | ddx_against | pathway | plan | safety_net
    id: str
    data: dict
    chains: list[Chain]
    parent: Optional[str] = None
    kept: bool = True
    drop_reasons: list[str] = field(default_factory=list)
    not_triggered: bool = False

    def to_dict(self) -> dict:
        return {"kind": self.kind, "id": self.id, "parent": self.parent, "data": self.data, "kept": self.kept,
                "drop_reasons": self.drop_reasons, "not_triggered": self.not_triggered, "chains": [c.to_dict() for c in self.chains]}
