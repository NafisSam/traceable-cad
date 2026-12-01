"""Micro-step traceability (BUILD_SPEC v3 Phase 3): runs/<ts>/steps.jsonl, one JSON line per pipeline step.

Fields: seq, step, kind (code|llm), input (hash + short summary), output (summary), rule_ids, tokens, cost_usd, ms.
Steps: intake, kb_load, lang_detect, normalize, extract, validate, store_update, safety_rules, applicability, scoring,
gates, plan, select, ask, stop, audit, render.
"""
from __future__ import annotations

import hashlib
import json
import time
from contextlib import contextmanager
from typing import Any, Optional


def short_hash(x: Any) -> str:
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]


def clip(s: Any, n: int = 160) -> str:
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


class StepLog:
    def __init__(self):
        self.rows: list[dict] = []

    def add(self, step: str, kind: str = "code", input: Any = "", output: Any = "", rule_ids=None,
            tokens: Optional[dict] = None, cost_usd: Optional[float] = None, ms: Optional[float] = None, **extra):
        row = {"seq": len(self.rows) + 1, "step": step, "kind": kind,
               "input_hash": short_hash(input) if input != "" else None, "input": clip(input),
               "output": clip(output, 240), "rule_ids": list(rule_ids or []), "tokens": tokens,
               "cost_usd": cost_usd, "ms": (round(ms, 2) if ms is not None else None)}
        row.update(extra)
        self.rows.append(row)
        return row

    @contextmanager
    def timer(self):
        t = {"start": time.perf_counter()}
        yield t
        t["ms"] = (time.perf_counter() - t["start"]) * 1000

    def jsonl(self) -> str:
        return "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in self.rows)


def meter_snapshot(extractor) -> Optional[tuple[int, int, float]]:
    meter = getattr(getattr(extractor, "client", None), "meter", None)
    if meter is None:
        return None
    u = meter.usage
    return u.input_tokens, u.output_tokens, u.cost_usd


def usage_delta(before, after) -> tuple[Optional[dict], Optional[float]]:
    if before is None or after is None:
        return None, None
    return ({"input": after[0] - before[0], "output": after[1] - before[1]},
            round(after[2] - before[2], 6))


def log_evaluation(log: StepLog, ev, ms: float):
    """Split one deterministic evaluation into the spec's micro-steps (one timed call -> ms on the first row)."""
    e = ev.engine
    safety = [r for r in e.fired if r in {c.link for c in e.pathways.values()} | {c.link for c in e.forced_plans.values()}]
    log.add("safety_rules", output=f"pathways={sorted(e.pathways)} forced_plans={sorted(e.forced_plans)}",
            rule_ids=safety, ms=ms, note="ms covers the whole evaluation (safety_rules..plan)")
    app = [x for x in e.events if x.get("event") in ("applicability_rejected", "applicability_unknown")]
    log.add("applicability", output=f"{len(app)} event(s): " + "; ".join(f"{x['rule']}:{x['event']}" for x in app),
            rule_ids=sorted({x["rule"] for x in app}))
    log.add("scoring", output=f"scores={ {h: s for h, s in e.score.items() if s} }",
            rule_ids=[c.rule_id for cs in e.contributions.values() for c in cs])
    log.add("gates", output=f"gated={e.gated} blocked={sorted(e.blocks)} output={e.output}",
            rule_ids=[b.rule_id for bs in e.blocks.values() for b in bs])
    log.add("plan", output=f"plan={[l.id for l in ev.plan]} safety_net={[l.id for l in ev.safety_net]}")
