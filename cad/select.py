"""Action selector.

1) safety rules are applied by the engine first; 2) only eligible actions are considered;
3) U(a) = D(a) x A(a) x C(a) - B(a)  — a HEURISTIC, not information gain:
     D = pairwise separation: sum of `separates.strength` over pairs whose BOTH hypotheses are in the output
         (1.0 when the action declares no pairs)
     A = changes-management: 1 if at least one possible answer changes the decision tuple
         (pathways, DDx membership/priority, indicated plan steps/tests, safety-net), else 0 — found by simulation
     C = mapping confidence for the action type (config)
     B = burden (config)
Stop with `stop_reason` when no eligible action can change the decision, or at the action cap.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

from . import conditions as C
from .engine import Engine
from .kb import KB, Action
from .pipeline import Evaluation, describe_decision_change, evaluate
from .state import FindingStore, Observation


@dataclass
class Candidate:
    action_id: str
    eligible: bool
    U: float = 0.0
    D: float = 0.0
    A: int = 0
    C: float = 0.0
    B: float = 0.0
    changes: list[dict] = field(default_factory=list)
    reason: str = ""

    def to_dict(self):
        return asdict(self)


@dataclass
class Selection:
    chosen: Optional[Candidate]
    rejected: list[Candidate]
    stop_reason: Optional[str]
    candidates: list[Candidate]

    def to_dict(self):
        return {"chosen": self.chosen.to_dict() if self.chosen else None,
                "rejected": [c.to_dict() for c in self.rejected], "stop_reason": self.stop_reason,
                "candidates": [c.to_dict() for c in self.candidates]}


def _thresholds(kb: KB, fid: str) -> set[float]:
    out: set[float] = set()
    for _, txt in kb.all_conditions():
        ast = kb.ast(txt)
        if ast is not None:
            out |= C.numeric_thresholds(ast, fid)
    return out


def possible_answers(kb: KB, fid: str) -> list[Observation]:
    f = kb.findings.get(fid)
    if f is None:
        return []

    def ob(state, value=None, certainty="explicit", label=""):
        return Observation(fid, state, value=value, certainty=certainty, span=label or "(simulated)",
                           origin="simulated")

    if f.value_type == "boolean":
        return [ob("present", label="present"), ob("absent", label="absent"),
                ob("present", certainty="uncertain", label="uncertain")]
    if f.value_type == "categorical":
        return [ob("present", v, label=v) for v in (f.values or []) if v != "unknown"]
    pts = set()
    for t in _thresholds(kb, fid):
        d = max(abs(t) * 0.01, 0.01)
        pts |= {t - d, t, t + d}
    return [ob("present", p, label=f"{p:g}") for p in sorted(pts)]


def _label(o: Observation) -> str:
    if o.value is not None:
        return f"{o.finding_id}={o.value:g}" if isinstance(o.value, float) else f"{o.finding_id}={o.value}"
    return f"{o.finding_id}={o.state}" + ("/uncertain" if o.certainty == "uncertain" else "")


def is_eligible(kb: KB, action: Action, ev: Evaluation) -> tuple[bool, str]:
    if action.eligible_when is None:
        if action.type == "lab":
            return False, "lab not indicated (no indicated_when)"
        return True, "no eligibility condition"
    ast = kb.ast(action.eligible_when)
    if ast is None:
        return False, f"eligibility not machine-readable: {action.eligible_when!r}"
    ok, _ = C.evaluate(ast, ev.engine.ctx)
    return ok, ("eligible" if ok else f"not eligible: {action.eligible_when}")


def score_actions(kb: KB, engine: Engine, store: FindingStore, asked: set[str], cfg: dict,
                  base: Optional[Evaluation] = None) -> list[Candidate]:
    base = base or evaluate(kb, store, engine)
    before = base.decision()
    sel = cfg.get("selector", {})
    conf, burden = sel.get("mapping_confidence", {}), sel.get("burden", {})
    out = []
    for aid, action in kb.actions.items():
        if aid in asked:
            continue
        ok, why = is_eligible(kb, action, base)
        if not ok:
            out.append(Candidate(aid, False, reason=why))
            continue
        changes = []
        for fid in action.updates:
            for hyp in possible_answers(kb, fid):
                after_ev = evaluate(kb, store.with_hypothetical(hyp), engine)
                diff = describe_decision_change(before, after_ev.decision())
                if diff:
                    changes.append({"answer": _label(hyp), "changes": diff})
        A = 1 if changes else 0
        pairs = action.separates
        if pairs:
            D = sum(p.strength for p in pairs if all(h in base.engine.output for h in p.pair))
        else:
            D = 1.0
        Cc = float(conf.get(action.type, 1.0))
        B = float(burden.get(action.burden, 0.0))
        U = round(D * A * Cc - B, 4)
        reason = (f"U={U} (D={D:g} x A={A} x C={Cc:g} - B={B:g})"
                  + ("" if A else "; no possible answer changes the decision"))
        out.append(Candidate(aid, True, U, D, A, Cc, B, changes, reason))
    return out


def select(kb: KB, engine: Engine, store: FindingStore, asked: set[str], n_used: int, cfg: dict,
           base: Optional[Evaluation] = None) -> Selection:
    cands = score_actions(kb, engine, store, asked, cfg, base)
    max_actions = int(cfg.get("max_actions", 5))
    eligible = [c for c in cands if c.eligible]
    order = {aid: i for i, aid in enumerate(kb.actions)}
    ranked = sorted(eligible, key=lambda c: (-c.A, -c.U, order[c.action_id]))
    if n_used >= max_actions:
        return Selection(None, ranked[:2], f"action_cap: {max_actions} actions used", cands)
    if not eligible:
        return Selection(None, [], "no_eligible_action: no remaining action is eligible", cands)
    if ranked[0].A == 0:
        return Selection(None, ranked[:2],
                         "decision_stable: no remaining eligible action can change urgency/pathway, "
                         "DDx membership or priority, indicated plan steps/tests, or safety advice", cands)
    chosen = ranked[0]
    rejected = []
    for c in ranked[1:3]:
        c = Candidate(**{**c.__dict__})
        c.reason = ("cannot change the decision (A=0); " if c.A == 0 else "lower utility; ") + c.reason
        rejected.append(c)
    return Selection(chosen, rejected, None, cands)


def counterfactuals(kb: KB, engine: Engine, store: FindingStore, action: Action, final: Evaluation) -> list[dict]:
    """For an asked action: 'if the answer had been X, rule R would have fired / not fired'."""
    out = []
    actual_fired = set(final.engine.fired)
    before = final.decision()
    for fid in action.updates:
        cur = store.get(fid)
        for hyp in possible_answers(kb, fid):
            if cur and cur.state == hyp.state and cur.value == hyp.value and cur.certainty == hyp.certainty:
                continue
            alt = evaluate(kb, store.with_hypothetical(hyp), engine)
            fired = set(alt.engine.fired)
            out.append({"finding": fid, "answer": _label(hyp),
                        "would_fire": sorted(fired - actual_fired),
                        "would_not_fire": sorted(actual_fired - fired),
                        "decision_changes": describe_decision_change(before, alt.decision())})
    return out
