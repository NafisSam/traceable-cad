"""Deterministic, ordered interview strategies over simulated answers."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from itertools import combinations
from typing import Optional

from . import conditions as C
from .engine import Engine, EngineResult, URGENCY_RANK
from .kb import KB, Action
from .pipeline import Evaluation, describe_decision_change, evaluate
from .state import FindingStore, Observation


STRATEGIES = {
    "S1": "Red flag",
    "S2": "Must-not-miss coverage",
    "S3": "Differential separation",
    "S4": "Leader confirmation",
}
URGENT = {"emergency", "high", "urgent"}
URGENCY_WEIGHT = {"emergency": 3, "high": 3, "urgent": 3, "moderate": 2}


@dataclass
class Candidate:
    action_id: str
    eligible: bool
    separation: float = 0.0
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
    phase: Optional[str] = None
    phase_reason: str = ""
    phases: dict = field(default_factory=dict)
    top3: list[dict] = field(default_factory=list)

    def to_dict(self):
        return {"chosen": self.chosen.to_dict() if self.chosen else None,
                "rejected": [c.to_dict() for c in self.rejected], "stop_reason": self.stop_reason,
                "phase": self.phase, "phase_reason": self.phase_reason, "phases": self.phases,
                "top3": self.top3, "candidates": [c.to_dict() for c in self.candidates]}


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
    if action.eligible_when is None:
        if action.type == "lab":
            return False, "lab not indicated (no indicated_when)"
        return True, "no eligibility condition"
    ast = kb.ast(action.eligible_when)
    if ast is None:
        return False, f"eligibility not machine-readable: {action.eligible_when!r}"
    ok, _ = C.evaluate(ast, ev.engine.ctx)
    return ok, ("eligible" if ok else f"not eligible: {action.eligible_when}")


def _value(result: EngineResult, hid: str) -> int:
    return result.score.get(hid, 0) + int(hid in result.output)


def _spread(values) -> float:
    values = list(values)
    return max(values) - min(values) if values else 0


def select(kb: KB, engine: Engine, store: FindingStore, asked: set[str], n_used: int, cfg: dict,
           base: Optional[Evaluation] = None) -> Selection:
    base = base or evaluate(kb, store, engine)
    current = base.engine
    candidates = []
    for aid, action in kb.actions.items():
        if aid not in asked:
            eligible, reason = is_eligible(kb, action, base)
            candidates.append(Candidate(aid, eligible, reason=reason))
    eligible = [c for c in candidates if c.eligible]
    status = {s: {"name": name, "status": "skipped", "detail": "An earlier decision took precedence"}
              for s, name in STRATEGIES.items()}
    ranked = eligible
    top3 = []

    def mark(strategy, state, detail):
        status[strategy].update(status=state, detail=detail)

    def finish(chosen=None, strategy=None, reason="", stop=None):
        if chosen:
            chosen.reason = reason
            mark(strategy, "chosen", reason)
        rejected = [c for c in ranked if c is not chosen][:2]
        return Selection(chosen, rejected, stop, candidates, strategy, reason, status, top3)

    limit = int(cfg.get("max_actions", 5))
    if n_used >= limit:
        for strategy in STRATEGIES:
            mark(strategy, "skipped", "The interview reached its action cap")
        return finish(stop=f"action_cap: {limit} actions used")
    if not eligible:
        for strategy in STRATEGIES:
            mark(strategy, "empty", "No remaining action is eligible")
        return finish(stop="no_eligible_action: no remaining action is eligible")

    plausible = set(current.output)
    simulations = {}
    before = base.decision()
    def simulate(action):
        for fid in action.updates:
            for answer in possible_answers(kb, fid):
                if action.type in ("exam", "lab"):
                    answer = replace(answer, origin=action.type)
                yield answer, evaluate(kb, store.with_hypothetical(answer), engine)

    for c in eligible:
        outcomes = []
        for answer, after in simulate(kb.actions[c.action_id]):
            outcomes.append(after.engine)
            plausible.update(after.engine.output)
            changes = describe_decision_change(before, after.decision())
            if changes:
                c.changes.append({"answer": _label(answer), "changes": changes})
        simulations[c.action_id] = outcomes

    def urgency(hid):
        return URGENCY_RANK.get(kb.hypotheses[hid].urgency, 9)

    def score(hid):
        return current.score.get(hid, 0)

    kb_order = {hid: i for i, hid in enumerate(kb.hypotheses)}
    def by_score(hid):
        return (-score(hid), urgency(hid), kb_order[hid])

    leaders = sorted(current.output, key=by_score)
    top_hypotheses = sorted(plausible, key=by_score)[:3]
    weights = {}
    for hid in top_hypotheses:
        tier = 1 if score(hid) <= 0 else min(score(hid) + 1, 3)
        weights[hid] = URGENCY_WEIGHT.get(kb.hypotheses[hid].urgency, 1) * tier
        if hid not in current.gated:
            weights[hid] *= 0.5
    pairs = list(combinations(top_hypotheses, 2))
    discriminators = []
    for c in eligible:
        if kb.actions[c.action_id].type == "lab":
            continue
        outcomes = simulations[c.action_id]
        c.separation = sum(weights[i] * weights[j] *
                           _spread(_value(o, i) - _value(o, j) for o in outcomes)
                           for i, j in pairs)
        c.reason = (f"Simulated answers separate the leading plausible hypotheses by {c.separation:g}."
                    if c.separation else "Simulated answers give no separation between the leading plausible hypotheses.")
        discriminators.append(c)
    discriminators.sort(key=lambda c: -c.separation)
    top3 = [{"action_id": c.action_id, "separation": c.separation} for c in discriminators[:3]]
    ranked = discriminators + [c for c in eligible if kb.actions[c.action_id].type == "lab"]

    for c in eligible:
        if kb.actions[c.action_id].red_flag:
            return finish(c, "S1", "This eligible red-flag question takes precedence over the other questions.")
    mark("S1", "empty", "No eligible red-flag question remains")

    tested = {fid for aid, action in kb.actions.items() if aid in asked for fid in action.updates}
    for hid in sorted(leaders, key=lambda h: (urgency(h), -score(h), kb_order[h])):
        h = kb.hypotheses[hid]
        if h.urgency not in URGENT and h.base_tier != "must_not_miss":
            continue
        keys = set(h.key_features)
        if keys & tested:
            continue
        for c in eligible:
            if keys.intersection(kb.actions[c.action_id].updates):
                return finish(c, "S2", f"This question checks a key feature of {hid}, a must-not-miss hypothesis in the differential.")
    mark("S2", "empty", "No untested must-not-miss hypothesis has an eligible key feature")

    def confirm(leader):
        if leader is None:
            mark("S4", "empty", "There is no hypothesis in the differential to confirm")
            return None
        cells = kb.scripts.get(leader, {}).get("cells", {})
        for action in kb.actions.values():
            if action.type not in ("exam", "lab"):
                continue
            already_checked = action.id in asked or any(
                (ob := store.get(fid)) and ob.origin in ("exam", "lab") for fid in action.updates
            )
            if already_checked and (cells.keys() & set(action.updates) or
                                    _spread(_value(ev.engine, leader) for _, ev in simulate(action)) > 0):
                mark("S4", "empty", f"An exam or lab has already checked {leader}")
                return None
        options = []
        for c in eligible:
            if kb.actions[c.action_id].type in ("exam", "lab"):
                spread = _spread(_value(o, leader) for o in simulations[c.action_id])
                if spread > 0:
                    options.append((spread, c))
        if not options:
            mark("S4", "empty", f"No indicated exam or lab changes the evidence for {leader}")
            return None
        cell_order = {fid: i for i, fid in enumerate(cells)}

        def confirmation_rank(option):
            spread, c = option
            order = min((cell_order.get(fid, len(cells)) for fid in kb.actions[c.action_id].updates),
                        default=len(cells))
            return (-spread, order)

        spread, c = min(options, key=confirmation_rank)
        return finish(c, "S4", f"This indicated exam or lab gives the largest simulated change in evidence for {leader} ({spread:g}).")

    leader = leaders[0] if leaders else None
    if len(leaders) >= 2 and score(leader) - score(leaders[1]) >= 2:
        mark("S3", "skipped", "The leading hypothesis is at least two score points ahead")
        return confirm(leader) or finish(stop="leader_clear")
    if discriminators and discriminators[0].separation > 0:
        c = discriminators[0]
        return finish(c, "S3", f"This question best separates {', '.join(top_hypotheses)} "
                               f"across simulated answers (weighted separation {c.separation:g}).")
    mark("S3", "empty", "No history or exam answer improves separation between the leading plausible hypotheses")
    return confirm(leader) or finish(stop="decision_stable: no eligible strategy can improve the differential")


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
            if action.type in ("exam", "lab"):
                hyp = replace(hyp, origin=action.type)
            alt = evaluate(kb, store.with_hypothetical(hyp), engine)
            fired = set(alt.engine.fired)
            out.append({"finding": fid, "answer": _label(hyp),
                        "would_fire": sorted(fired - actual_fired),
                        "would_not_fire": sorted(actual_fired - fired),
                        "decision_changes": describe_decision_change(before, alt.decision())})
    return out
