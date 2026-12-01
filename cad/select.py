"""Action selector.

1) safety rules are applied by the engine first; 2) only eligible actions are considered;
3) U(a) = D(a) x A(a) x C(a) - B(a)  — a HEURISTIC, not information gain:
     D = pairwise separation: sum of `separates.strength` over pairs whose BOTH hypotheses are in the output, or
         would enter it for some possible answer of this action (a screening question can open a gate); a pair
         that is only reachable counts x `selector.reachable_pair_weight` (default 0.5)
         (1.0 when the action declares no pairs)
     A = changes-management: 1 if at least one possible answer changes the decision tuple
         (pathways, DDx membership/priority, indicated plan steps/tests, safety-net), else 0 — found by simulation
     C = mapping confidence for the action type (config)
     B = burden (config)
Ties in U inside a phase are broken round-robin over the hypothesis groups of kb/approach.yaml (the group with the
fewest asked actions first), so one hypothesis cannot use up all questions while others are unscreened.
Phased (algorithm order, BUILD_SPEC v3 §1.2): actions carry `phase` safety -> core -> discriminating -> lab.
The selector picks from the LOWEST phase that still has an eligible action with A>0 or `always_ask: true`;
inside that phase it ranks by U. It stops only when every phase is exhausted/stable, or at the action cap;
the selection records the status of each phase so the report can say which phases were exhausted and why.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Optional

from . import conditions as C
from .engine import Engine
from .kb import KB, PHASES, Action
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
    phase: str = "discriminating"
    always_ask: bool = False

    def to_dict(self):
        return asdict(self)


@dataclass
class Selection:
    chosen: Optional[Candidate]
    rejected: list[Candidate]
    stop_reason: Optional[str]
    candidates: list[Candidate]
    phase: Optional[str] = None
    phase_reason: str = ""
    phases: dict = field(default_factory=dict)       # phase -> {status, eligible, actionable, detail}

    def to_dict(self):
        return {"chosen": self.chosen.to_dict() if self.chosen else None,
                "rejected": [c.to_dict() for c in self.rejected], "stop_reason": self.stop_reason,
                "phase": self.phase, "phase_reason": self.phase_reason, "phases": self.phases,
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
    if action.placeholder:
        return False, f"PLACEHOLDER action: {action.status}"
    if action.placeholder:
        return False, f"PLACEHOLDER action: {action.status}"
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
    reach_w = float(sel.get("reachable_pair_weight", 0.5))
    out = []
    for aid, action in kb.actions.items():
        if aid in asked:
            continue
        ok, why = is_eligible(kb, action, base)
        if not ok:
            out.append(Candidate(aid, False, reason=why, phase=action.phase, always_ask=action.always_ask))
            continue
        changes = []
        reachable = set(base.engine.output)
        for fid in action.updates:
            for hyp in possible_answers(kb, fid):
                after_ev = evaluate(kb, store.with_hypothetical(hyp), engine)
                reachable |= set(after_ev.engine.output)
                diff = describe_decision_change(before, after_ev.decision())
                if diff:
                    changes.append({"answer": _label(hyp), "changes": diff})
        A = 1 if changes else 0
        pairs = action.separates
        if pairs:
            out_now = set(base.engine.output)
            D = sum(p.strength * (1.0 if all(h in out_now for h in p.pair) else reach_w)
                    for p in pairs if all(h in reachable for h in p.pair))
        else:
            D = 1.0
        Cc = float(conf.get(action.type, 1.0))
        B = float(burden.get(action.burden, 0.0))
        U = round(D * A * Cc - B, 4)
        reason = (f"U={U} (D={D:g} x A={A} x C={Cc:g} - B={B:g})"
                  + ("" if A else "; no possible answer changes the decision")
                  + (f"; always_ask ({action.always_ask_source})" if action.always_ask else ""))
        out.append(Candidate(aid, True, U, D, A, Cc, B, changes, reason, action.phase, action.always_ask))
    return out


HIGH_URGENCY = {"emergency", "high", "urgent"}


def base_eval(kb, engine, store, base):
    return base or evaluate(kb, store, engine)


def coverage_rank(kb: KB, c: "Candidate", group: dict, asked_per_group: dict, base: Evaluation) -> tuple[int, str]:
    """Coverage-first (physician decision, v0.3) inside the discriminating phase:
    0 = tests a gated must-not-miss / high-urgency hypothesis not yet tested
    1 = tests another gated hypothesis not yet tested
    2 = everything else (a 2nd action on an already-tested hypothesis, or screening a non-gated one)."""
    if c.phase != "discriminating":
        return 0, ""
    hid = group.get(c.action_id)
    if not hid or hid not in base.engine.gated or asked_per_group.get(hid, 0) > 0:
        return 2, ""
    h = kb.hypotheses[hid]
    if (h.urgency or "") in HIGH_URGENCY or h.base_tier == "must_not_miss":
        return 0, f"coverage-first: tests gated must-not-miss/high-urgency {hid}, not yet tested"
    return 1, f"coverage-first: tests gated {hid}, not yet tested"


def action_groups(kb: KB) -> dict[str, str]:
    """action id -> hypothesis group in kb/approach.yaml (discriminating phase)."""
    out = {}
    for step in (kb.approach or {}).get("approach") or []:
        for g in step.get("groups") or []:
            for n in g.get("nodes") or []:
                out[n.get("action")] = g.get("hypothesis")
    return out


def _actionable(c: Candidate) -> bool:
    return c.eligible and (c.A > 0 or c.always_ask)


def phase_status(cands: list[Candidate]) -> dict:
    out = {}
    for ph in PHASES:
        cs = [c for c in cands if c.phase == ph]
        el = [c for c in cs if c.eligible]
        act = [c for c in el if _actionable(c)]
        if act:
            status, detail = "open", f"{len(act)} action(s) can change the decision or must be asked"
        elif el:
            status, detail = "stable", (f"{len(el)} eligible action(s), none can change the decision "
                                        f"(A=0) and none is always_ask")
        elif cs:
            status, detail = "exhausted", f"{len(cs)} remaining action(s), none eligible"
        else:
            status, detail = "exhausted", "no remaining actions in this phase"
        out[ph] = {"status": status, "remaining": len(cs), "eligible": len(el), "actionable": len(act),
                   "detail": detail}
    return out


def _phase_summary(phases: dict) -> str:
    return "; ".join(f"{ph}: {v['status']} ({v['detail']})" for ph, v in phases.items())


def select(kb: KB, engine: Engine, store: FindingStore, asked: set[str], n_used: int, cfg: dict,
           base: Optional[Evaluation] = None) -> Selection:
    cands = score_actions(kb, engine, store, asked, cfg, base)
    max_actions = int(cfg.get("max_actions", 5))
    eligible = [c for c in cands if c.eligible]
    order = {aid: i for i, aid in enumerate(kb.actions)}
    pidx = {p: i for i, p in enumerate(PHASES)}
    group = action_groups(kb)
    asked_per_group: dict[str, int] = {}
    for aid in asked:
        g = group.get(aid)
        if g:
            asked_per_group[g] = asked_per_group.get(g, 0) + 1
    base_ev = base_eval(kb, engine, store, base)
    cov = {c.action_id: coverage_rank(kb, c, group, asked_per_group, base_ev) for c in eligible}
    # algorithm order: actionable first, then lowest phase, then coverage (discriminating phase only), then utility,
    # then the least-screened hypothesis group
    ranked = sorted(eligible, key=lambda c: (not _actionable(c), pidx.get(c.phase, 9), cov[c.action_id][0], -c.A,
                                             -c.U, asked_per_group.get(group.get(c.action_id, ""), 0),
                                             order[c.action_id]))
    phases = phase_status(cands)
    if n_used >= max_actions:
        return Selection(None, ranked[:2], f"action_cap: {max_actions} actions used "
                         f"(phases: {_phase_summary(phases)})", cands, phases=phases)
    if not eligible:
        return Selection(None, [], "no_eligible_action: no remaining action is eligible "
                         f"(phases: {_phase_summary(phases)})", cands, phases=phases)
    if not _actionable(ranked[0]):
        return Selection(None, ranked[:2],
                         "decision_stable: all phases exhausted or stable — no remaining eligible action can "
                         "change urgency/pathway, DDx membership or priority, indicated plan steps/tests, or "
                         f"safety advice (phases: {_phase_summary(phases)})", cands, phases=phases)
    chosen = ranked[0]
    earlier = ", ".join(f"{p}={phases[p]['status']}" for p in PHASES[:pidx[chosen.phase]])
    cov_reason = cov[chosen.action_id][1]
    phase_reason = (f"phase '{chosen.phase}' is the lowest open phase"
                    + (f" (earlier phases: {earlier})" if earlier else "")
                    + ("; chosen because always_ask" if chosen.always_ask and chosen.A == 0
                       else (f"; {cov_reason}" if cov_reason else "") + "; ranked by U inside the phase"))
    rejected = []
    for c in ranked[1:3]:
        c = Candidate(**{**c.__dict__})
        if not _actionable(c):
            why = "cannot change the decision (A=0); "
        elif c.phase != chosen.phase:
            why = f"later phase ({c.phase}); "
        elif cov[c.action_id][0] > cov[chosen.action_id][0]:
            why = "coverage-first: the chosen action tests a not-yet-tested gated hypothesis; "
        else:
            why = "lower utility in the same phase; "
        c.reason = why + c.reason
        rejected.append(c)
    return Selection(chosen, rejected, None, cands, chosen.phase, phase_reason, phases)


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
