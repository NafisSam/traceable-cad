"""Breadth without penalty, and restraint (v0.3, physician decisions):

* "Considered, not prioritised": every KB hypothesis that is NOT in the (gated, audited) DDx, with one traced line why:
  gate not met (which findings are still unknown / which answer refuted it), blocked by a rule, or dropped/not
  triggered by the audit gate. The DDx itself stays gated-only.
* "Not indicated now (and why)": every plan step / lab the KB knows that did not fire, with its unmet indication.
Pure functions of the final evaluation; nothing is invented at runtime.
"""
from __future__ import annotations

from typing import Optional

from . import conditions as C
from .kb import KB


def _obs_ref(ob) -> dict:
    d = {"span": ob.span, "origin": ob.origin}
    if ob.action_idx:
        d.update({"q": f"Q{ob.action_idx}", "action_id": ob.action_id, "question": ob.question, "answer": ob.answer})
    return d


def explain_condition(kb: KB, text: Optional[str], ctx) -> dict:
    """Why a condition is false: unknown findings, findings refuted (absent / other value, with the patient words),
    hypotheses not gated / not in output."""
    out = {"condition": text, "unknown": [], "refuted": [], "hypotheses_not_met": [], "machine_readable": True}
    if not text:
        out["machine_readable"] = False
        return out
    ast = kb.ast(text)
    if ast is None:
        out["machine_readable"] = False
        return out
    seen = set()
    for atom in C.iter_atoms(ast):
        if atom.ident in seen or ctx.atom_value(atom):
            continue
        seen.add(atom.ident)
        if atom.op in ("gated", "in_output"):
            out["hypotheses_not_met"].append(f"{atom.ident} {'not gated' if atom.op == 'gated' else 'not in output'}")
            continue
        ob = ctx.store.get(atom.ident)
        if ob is None or ob.state == "unknown":
            out["unknown"].append(atom.ident)
        else:
            val = f"={ob.value}" if ob.value is not None else ""
            out["refuted"].append({"finding": atom.ident, "state": f"{ob.state}{val}", "needed": atom.describe(),
                                   **_obs_ref(ob)})
    return out


def _why(e: dict) -> str:
    parts = []
    if e["refuted"]:
        parts.append("refuted by " + "; ".join(
            f"{r['finding']}={r['state']} «{r['span']}»" + (f" [{r['q']} {r['action_id']}]" if r.get("q") else
                                                            f" [{r['origin']}]") for r in e["refuted"]))
    if e["unknown"]:
        parts.append("still unknown: " + ", ".join(e["unknown"]))
    if e["hypotheses_not_met"]:
        parts.append("; ".join(e["hypotheses_not_met"]))
    if not e["machine_readable"]:
        parts.append("condition not machine-readable / not defined (PLACEHOLDER)")
    return "; ".join(parts) or "condition false"


def considered_not_prioritised(kb: KB, ev, kept_ids: set, not_triggered_ids: set, dropped_ids: set) -> list[dict]:
    res, ctx = ev.engine, ev.engine.ctx
    out = []
    for hid, h in kb.hypotheses.items():
        if ("ddx", hid) in kept_ids:
            continue
        item = {"hypothesis": hid, "display": h.display, "urgency": h.urgency, "base_tier": h.base_tier,
                "gate": h.gate, "differential_source": h.differential_source}
        if h.placeholder:
            item.update(status="placeholder", why="PLACEHOLDER hypothesis (no gate)")
        elif hid in res.blocks:
            b = res.blocks[hid]
            item.update(status="blocked", why="gate met but blocked by " + "; ".join(f"{x.rule_id} ({x.reason})" for x in b),
                        chains=[x.chain.to_dict() for x in b])
        elif ("ddx", hid) in not_triggered_ids:
            item.update(status="not_triggered", why="gate met, but its source does not apply to this patient (scope)")
        elif ("ddx", hid) in dropped_ids:
            item.update(status="dropped", why="gate met, but the trace is incomplete (see dropped lines)")
        else:
            e = explain_condition(kb, h.gate, ctx)
            item.update(status="gate_not_met", why="gate not met: " + _why(e), explanation=e)
        out.append(item)
    return out


def not_indicated(kb: KB, ev) -> list[dict]:
    res, ctx = ev.engine, ev.engine.ctx
    fired = {l.id for l in ev.plan}
    next_steps = {pid for hid in res.output for pid in kb.hypotheses[hid].next_steps}
    out = []
    for pid, step in kb.plan_steps.items():
        if pid in fired:
            continue
        if not step.indication:
            forced_by = [r.id for r in kb.rules if r.then.get("force_plan") == pid]
            why = (f"emitted only when forced by safety rule {', '.join(forced_by)} (not fired)" if forced_by
                   else "no indication defined (PLACEHOLDER)")
            out.append({"kind": "plan", "id": pid, "do": step.do, "order": step.order,
                        "mandatory": bool(getattr(step, "mandatory", False)), "indication": None, "why": why})
            continue
        e = explain_condition(kb, step.indication, ctx)
        ast = kb.ast(step.indication)
        indicated = ast is not None and C.evaluate(ast, ctx)[0]
        why = ("No hypothesis in the differential lists this step" if indicated and pid not in next_steps
               else "indication not met: " + _why(e))
        out.append({"kind": "plan", "id": pid, "do": step.do, "order": step.order,
                    "mandatory": bool(getattr(step, "mandatory", False)), "indication": step.indication,
                    "why": why, "explanation": e})
    for lid, lab in kb.labs.items():
        aid = f"A_L_{lid}"
        if not lab.indicated_when:
            why = "no indication for this presentation in a fetched source (PLACEHOLDER); never ordered"
        else:
            ok = C.evaluate(kb.ast(lab.indicated_when), ctx)[0] if kb.ast(lab.indicated_when) is not None else False
            if ok:
                continue
            why = "indication not met: " + _why(explain_condition(kb, lab.indicated_when, ctx))
        out.append({"kind": "lab", "id": lid, "do": lab.name, "action": aid, "indication": lab.indicated_when,
                    "mandatory": False, "why": why})
    return out
