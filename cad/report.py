"""Render terminal summary + runs/<timestamp>/{report.html, transcript.json, manifest.json}."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from jinja2 import Environment, FileSystemLoader

from . import __version__
from .audit import audit, not_triggered
from .restraint import considered_not_prioritised, not_indicated
from .engine import Engine
from .i18n import LABELS, tr
from .kb import KB
from .select import counterfactuals
from .session import RunData

TEMPLATES = Path(__file__).parent / "templates"


def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(str(TEMPLATES)),
                      autoescape=lambda name: bool(name) and (name.endswith(".html.j2") or name == "_trace.j2"),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters["tr"] = tr
    return env


def build_ledger(kb: KB, run: RunData, dropped) -> dict:
    ev = run.evaluation
    store = run.store
    referenced = set()
    for _, txt in kb.all_conditions():
        ast = kb.ast(txt)
        if ast is not None:
            from .conditions import iter_atoms
            referenced |= {a.ident for a in iter_atoms(ast) if a.op not in ("gated", "in_output")}
    unknown = sorted(fid for fid in referenced if store.state(fid) == "unknown")
    uncertain = sorted(fid for fid, ob in store.current.items() if ob.certainty == "uncertain")
    unmapped = list(run.statement_extraction.get("unmapped", []))
    for st in run.steps:
        unmapped += [f"Q{st.idx}: {u}" for u in st.extraction.get("unmapped", [])]
    excluded = [{"hypothesis": h, "blocks": [{"rule": b.rule_id, "reason": b.reason} for b in bl]}
                for h, bl in ev.engine.blocks.items()]
    unknown_app = []
    seen = set()

    def walk(chain, line):
        for c in chain.citations:
            if getattr(c, "applicability_unknown", False) and (line.kind, line.id, chain.link, c.ref) not in seen:
                seen.add((line.kind, line.id, chain.link, c.ref))
                unknown_app.append({"line": f"{line.kind}:{line.id}", "link": chain.link, "source": c.ref,
                                    "detail": c.applicability_note})
        for u in chain.upstream:
            walk(u, line)
    for line in ev.all_lines():
        for ch in line.chains:
            walk(ch, line)
    labs = [st.lab_result for st in run.steps if st.lab_result and st.lab_result.get("status") == "indeterminate"]
    return {
        "unknown": [{"finding": f, "placeholder": kb.findings[f].placeholder} for f in unknown],
        "uncertain": [{"finding": f, "span": store.get(f).span} for f in uncertain],
        "applicability": [e for e in ev.engine.events if e.get("event") != "applicability_unknown"],
        "applicability_unknown": unknown_app,
        "excluded": excluded,
        "unmapped": unmapped,
        "rejected_obs": [{"finding": o.finding_id, "state": o.state, "reason": r} for o, r in store.rejected],
        "indeterminate_labs": labs,
        "dropped": [{"kind": l.kind, "id": l.id, "reasons": l.drop_reasons} for l in dropped],
        "kb_warnings": list(kb.warnings),
    }


DEMOGRAPHIC_PREFIX = "D_"


def unexplained_findings(kb: KB, run: RunData, kept) -> list[dict]:
    """Present findings that no INCLUDED (kept) DDx line accounts for, plus unmapped phrases.
    This is how the system stays honest when the diagnosis is not one the KB anticipated:
    nothing is invented at runtime; these go to the clinician."""
    explained = set()
    for line in kept:
        if line.kind in ("ddx", "ddx_for", "ddx_against"):
            for ch in line.chains:
                explained |= {e.finding_id for e in ch.all_evidence()}
    out = []
    for fid, ob in sorted(run.store.current.items()):
        if fid.startswith(DEMOGRAPHIC_PREFIX) or ob.state != "present" or fid in explained:
            continue
        out.append({"finding": fid, "span": ob.span, "origin": ob.origin,
                    "reason": "present, but no included hypothesis accounts for it — needs clinician review"})
    for u in run.statement_extraction.get("unmapped", []):
        out.append({"finding": None, "phrase": u, "span": u, "origin": "statement",
                    "reason": "unmapped phrase — needs clinician review"})
    for st in run.steps:
        for u in st.extraction.get("unmapped", []):
            out.append({"finding": None, "phrase": u, "span": u, "origin": f"Q{st.idx}",
                        "reason": "unmapped phrase — needs clinician review"})
    return out


def build_context(kb: KB, run: RunData, cfg: dict, model_id: str, usage: Optional[dict]) -> dict:
    ev = run.evaluation
    kept, dropped = audit(ev.all_lines())
    engine = Engine(kb)
    cfs = []
    for st in run.steps:
        cfs.append({"idx": st.idx, "action_id": st.action_id, "question": st.question, "answer": st.answer,
                    "items": counterfactuals(kb, engine, run.store, kb.actions[st.action_id], ev)})
    kept_ids = {(l.kind, l.id) for l in kept}
    nt = not_triggered(ev.all_lines())
    nt_ids = {(l.kind, l.id) for l in nt}
    dropped_ids = {(l.kind, l.id) for l in dropped}
    ddx = []
    for line in ev.ddx:
        if line.kind != "ddx" or ("ddx", line.id) not in kept_ids:
            continue
        subs = [l for l in ev.ddx if l.parent == line.id and (l.kind, l.id) in kept_ids]
        ddx.append({"line": line, "for": [l for l in subs if l.kind == "ddx_for"],
                    "against": [l for l in subs if l.kind == "ddx_against"]})
    manifest = {
        "engine_version": cfg.get("engine_version", __version__),
        "model_id": model_id,
        "extractor": run.extractor,
        "kb_hash": kb.kb_hash,
        "kb_lenient_warnings": [w for w in kb.warnings if "LENIENT" in w],
        "lang": run.lang,
        "actions_used": len(run.steps),
        "max_actions": cfg.get("max_actions", 5),
        "actions": [s.action_id for s in run.steps],
        "stop_reason": run.stop_reason,
        "phases": (run.final_selection.phases if run.final_selection else {}),
        "intake": run.intake,
        "usage": usage or {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0},
        "cost_cap_usd": cfg.get("cost_cap_usd"),
        "max_total_tokens": cfg.get("max_total_tokens"),
        "lines_kept": len(kept), "lines_dropped": len(dropped), "lines_not_triggered": len(nt),
    }
    return {
        "L": LABELS[run.lang], "lang": run.lang, "run": run, "kb": kb,
        "ddx": ddx,
        "pathways": [l for l in ev.pathways if l.kept],
        "plan": [l for l in ev.plan if l.kept],
        "safety_net": [l for l in ev.safety_net if l.kept],
        "dropped": dropped,
        "ledger": build_ledger(kb, run, dropped),
        "counterfactuals": cfs,
        "strategy_log": [{"idx": st.idx, "action_id": st.action_id, "strategy": st.selection["phase"],
                          "name": st.selection["phases"][st.selection["phase"]]["name"],
                          "reason": st.selection["phase_reason"], "top3": st.selection.get("top3", [])}
                         for st in run.steps],
        "unexplained": unexplained_findings(kb, run, kept),
        "considered": considered_not_prioritised(kb, ev, kept_ids, nt_ids, dropped_ids),
        "not_indicated": not_indicated(kb, ev),
        "not_triggered": nt,
        "manifest": manifest,
        "final_selection": run.final_selection.to_dict() if run.final_selection else None,
    }


def transcript(run: RunData, kb: KB, model_id: str, usage: Optional[dict] = None) -> dict:
    return {
        "format": "traceable-cad/transcript@1",
        "engine_version": __version__, "kb_hash": kb.kb_hash, "model_id": model_id, "extractor": run.extractor,
        "lang": run.lang, "statement": run.statement, "intake": run.intake,
        "statement_extraction": run.statement_extraction,
        "steps": [asdict(s) for s in run.steps],
        "stop_reason": run.stop_reason, "usage": usage,
        "final_selection": run.final_selection.to_dict() if run.final_selection else None,
        "final_findings": run.store.snapshot(),
        "final_lines": [l.to_dict() for l in run.evaluation.all_lines()],
    }


def render(kb: KB, run: RunData, cfg: dict, model_id: str, usage: Optional[dict] = None,
           runs_dir: str | Path = "runs", timestamp: Optional[str] = None,
           extra_manifest: Optional[dict] = None) -> dict:
    """extra_manifest goes only into manifest.json (not the HTML), so a replay renders a byte-identical report."""
    ctx = build_context(kb, run, cfg, model_id, usage)
    run.steplog.add("audit", output=f"kept {ctx['manifest']['lines_kept']}, dropped {ctx['manifest']['lines_dropped']}: "
                    + ", ".join(f"{l.kind}:{l.id}" for l in ctx["dropped"]))
    env = _env()
    terminal = env.get_template("terminal.j2").render(**ctx)
    html = env.get_template("report.html.j2").render(**ctx)
    ts = timestamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = Path(runs_dir) / ts
    n = 1
    while out.exists():
        out = Path(runs_dir) / f"{ts}_{n}"
        n += 1
    out.mkdir(parents=True)
    (out / "report.html").write_text(html, encoding="utf-8")
    (out / "transcript.json").write_text(json.dumps(transcript(run, kb, model_id, usage), ensure_ascii=False, indent=2,
                                                    default=str), encoding="utf-8")
    manifest = dict(ctx["manifest"])
    manifest.update(extra_manifest or {})
    manifest["timestamp_utc"] = ts
    manifest["report_sha256"] = hashlib.sha256(html.encode("utf-8")).hexdigest()
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    log = run.steplog
    log.add("render", input=ts, output=f"report.html sha256 {manifest['report_sha256'][:12]}, transcript.json, "
            f"manifest.json -> {out}")
    (out / "steps.jsonl").write_text(log.jsonl(), encoding="utf-8")
    return {"dir": out, "terminal": terminal, "manifest": manifest, "context": ctx}
