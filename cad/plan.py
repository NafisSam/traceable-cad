"""Conditional plan + patient safety-net.

A plan step needs a current differential hypothesis that lists it and a satisfied indication,
unless a safety rule forces it. Steps are sorted by
`order` (1 safety -> 2 urgent exclusion -> 3 targeted -> 4 tests -> 5 follow-up -> 6 safety-net), with
branches (IF/THEN, rendered for the clinician, not evaluated) and `must_not`.
"""
from __future__ import annotations

from . import conditions as C
from .engine import AI_DRAFT_NOTE, Engine, EngineResult, is_ai_draft
from .kb import KB
from .state import FindingStore
from .trace import Chain, OutputLine


def build_plan(kb: KB, engine: Engine, res: EngineResult, store: FindingStore) -> list[OutputLine]:
    ctx = res.ctx
    next_steps = {pid for hid in res.output for pid in kb.hypotheses[hid].next_steps}
    lines: list[tuple[int, int, OutputLine]] = []
    for i, (pid, step) in enumerate(kb.plan_steps.items()):
        chains: list[Chain] = []
        if pid in res.forced_plans:
            src = res.forced_plans[pid]
            chains.append(Chain(link=f"force:{src.link}", link_kind="forced", condition=f"forced by {src.link}",
                                citations=[engine.citation(s, ctx) for s in step.sources], upstream=[src]))
        ast = kb.ast(step.indication) if step.indication else None
        if ast is not None and pid in next_steps:
            ok, atoms = C.evaluate(ast, ctx)
            if ok:
                chains.append(Chain(link=f"indication:{pid}", link_kind="indication", condition=step.indication,
                                    evidence=engine._evidence(atoms, store),
                                    citations=[engine.citation(s, ctx) for s in step.sources],
                                    upstream=engine._upstream(atoms, res)))
        if not chains:
            continue
        if is_ai_draft(step):
            for ch in chains:
                ch.notes.append(AI_DRAFT_NOTE)
        branches = [{"if": b.if_, "then": b.then, "source": b.source,
                     "citation": (engine.citation(b.source, ctx).__dict__ if b.source else None)}
                    for b in step.branches]
        line = OutputLine(kind="plan", id=pid, chains=chains, data={
            "order": step.order, "do": step.do, "branches": branches, "must_not": step.must_not,
            "placeholder": step.placeholder, "mandatory": step.mandatory, "mandatory_source": step.mandatory_source,
            "indication": step.indication})
        lines.append((step.order, i, line))
    return [l for _, _, l in sorted(lines, key=lambda t: (t[0], t[1]))]


def build_safety_net(kb: KB, engine: Engine, res: EngineResult, store: FindingStore) -> list[OutputLine]:
    ctx = res.ctx
    out = []
    for sid, item in kb.safety_net.items():
        txt, ast = kb.sn_show_when.get(sid, (None, None))
        if ast is None:
            continue
        ok, atoms = C.evaluate(ast, ctx)
        if not ok:
            continue
        chain = Chain(link=f"show_when:{sid}", link_kind="show_when", condition=txt,
                      evidence=engine._evidence(atoms, store),
                      citations=[engine.citation(item.source, ctx)] if item.source else [],
                      upstream=engine._upstream(atoms, res), notes=["show_when is a DRAFT machine expression"]
                      + ([AI_DRAFT_NOTE] if is_ai_draft(item) else []))
        out.append(OutputLine(kind="safety_net", id=sid, chains=[chain], data={
            "trigger": item.trigger, "instruction": item.instruction, "urgency": item.urgency}))
    return out


def build_pathways(res: EngineResult) -> list[OutputLine]:
    return [OutputLine(kind="pathway", id=pw, chains=[chain], data={"pathway": pw})
            for pw, chain in res.pathways.items()]
