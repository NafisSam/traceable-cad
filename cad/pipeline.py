"""One deterministic evaluation of the current state: engine -> DDx lines, pathways, plan, safety-net."""
from __future__ import annotations

from dataclasses import dataclass, field

from .engine import Engine, EngineResult
from .kb import KB
from .plan import build_pathways, build_plan, build_safety_net
from .state import FindingStore
from .trace import OutputLine

RULE_OUT_PLACEHOLDER = "PLACEHOLDER — physician to fill (KB has no 'how to rule out' field)"
PROVE_PLACEHOLDER = "PLACEHOLDER — physician to fill (no `prove` entry in KB)"


@dataclass
class Evaluation:
    engine: EngineResult
    ddx: list[OutputLine] = field(default_factory=list)          # ddx + ddx_for/ddx_against lines
    pathways: list[OutputLine] = field(default_factory=list)
    plan: list[OutputLine] = field(default_factory=list)
    safety_net: list[OutputLine] = field(default_factory=list)

    def all_lines(self) -> list[OutputLine]:
        return self.pathways + self.ddx + self.plan + self.safety_net

    def decision(self) -> tuple:
        """What 'decision-stable' compares: pathways (urgency), DDx membership and priority,
        indicated plan steps (incl. tests) and safety advice."""
        e = self.engine
        return (tuple(sorted(e.pathways)),
                tuple(sorted((h, e.priority.get(h, 0)) for h in e.output)),
                tuple(sorted(l.id for l in self.plan)),
                tuple(sorted(l.id for l in self.safety_net)))


def describe_decision_change(before: tuple, after: tuple) -> list[str]:
    names = ["pathways", "DDx (hypothesis, priority)", "plan steps", "safety-net"]
    out = []
    for n, b, a in zip(names, before, after):
        if b != a:
            add = sorted(set(a) - set(b))
            rem = sorted(set(b) - set(a))
            out.append(f"{n}: +{add} -{rem}")
    return out


def evaluate(kb: KB, store: FindingStore, engine: Engine | None = None) -> Evaluation:
    engine = engine or Engine(kb)
    res = engine.run(store)
    ev = Evaluation(engine=res)
    for hid in engine.ddx_order(res):
        h = kb.hypotheses[hid]
        prove = [{"how": p.how, "source": p.source, "citation": engine.citation(p.source, res.ctx).__dict__}
                 for p in h.prove]
        rule_out = [{"how": p.how, "source": p.source, "citation": engine.citation(p.source, res.ctx).__dict__}
                    for p in h.how_to_rule_out]
        ev.ddx.append(OutputLine(kind="ddx", id=hid, chains=[res.gate_chains[hid]], data={
            "display": h.display, "urgency": h.urgency, "base_tier": h.base_tier,
            "priority": res.priority.get(hid, 0), "score": res.score.get(hid, 0),
            "priority_cap": res.caps.get(hid),
            "prove": prove or [{"how": PROVE_PLACEHOLDER, "source": None, "citation": None}],
            "rule_out": (None if rule_out else RULE_OUT_PLACEHOLDER), "rule_out_items": rule_out,
            "rule_out_limits": h.rule_out_limits, "differential_source": h.differential_source,
            "sources": h.sources}))
        for c in res.contributions.get(hid, []):
            kind = "ddx_for" if c.delta > 0 else "ddx_against"
            ev.ddx.append(OutputLine(kind=kind, id=f"{hid}:{c.rule_id}", parent=hid, chains=[c.chain],
                                     data={"rule": c.rule_id, "delta": c.delta, "basis": c.basis}))
    ev.pathways = build_pathways(res)
    ev.plan = build_plan(kb, engine, res, store)
    ev.safety_net = build_safety_net(kb, engine, res, store)
    return ev
