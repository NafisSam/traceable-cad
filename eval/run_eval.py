"""Run every vignette with scripted judge answers and print per-item traces for physician scoring.

    python eval/run_eval.py --mock-llm [--only official_case]

Vignettes whose statement is still PLACEHOLDER are skipped (listed at the end).
Scoring sheet: each DDx item -2..+2, plan /10 — filled by the physician (blind first: score from the
report before looking at the expected answers).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cad.config import load_config  # noqa: E402
from cad.i18n import tr  # noqa: E402
from cad.kb import KBError, is_placeholder, load_kb  # noqa: E402
from cad.llm.mock import MockExtractor  # noqa: E402
from cad.report import render  # noqa: E402
from cad.session import ScriptedAnswers, normalize_intake, prefill_intake, run_session  # noqa: E402


def trace_text(line) -> str:
    parts = []
    for ch in line.chains:
        ev = ", ".join(f"«{e.span}»→{e.finding_id}={e.state}" for e in ch.all_evidence())
        cits = ", ".join(c.ref + ("✓" if c.applicable else "✗") for c in ch.citations) or "NO CITATION"
        parts.append(f"{ev} → {ch.link} → {cits}")
    return " | ".join(parts)


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--mock-llm", action="store_true", help="required for now (LLM eval: run `python -m cad --answers`)")
    ap.add_argument("--kb-lenient", action="store_true", help=argparse.SUPPRESS)  # legacy, not needed
    ap.add_argument("--only")
    ap.add_argument("--vignettes", default=str(ROOT / "eval" / "vignettes"))
    ap.add_argument("--runs-dir", default=str(ROOT / "runs" / "eval"))
    args = ap.parse_args(argv)
    if not args.mock_llm:
        print("Only --mock-llm is supported by run_eval.py; for an LLM run use: "
              "python -m cad --answers eval/vignettes/<file>.yaml")
        return 2
    cfg = load_config()
    try:
        kb = load_kb(ROOT / "kb", lenient=args.kb_lenient)
    except KBError as e:
        print(e)
        return 2
    skipped = []
    for p in sorted(Path(args.vignettes).glob("*.yaml")):
        v = yaml.safe_load(p.read_text(encoding="utf-8"))
        if args.only and v.get("id") != args.only:
            continue
        if is_placeholder(v.get("statement")) or not v.get("statement"):
            skipped.append(v.get("id", p.stem))
            continue
        print(f"\n######## {v['id']} ({p.name}) ########")
        ext = MockExtractor(kb)
        sx = ext.extract(v["statement"], v.get("lang") or "en")
        intake = prefill_intake(sx)
        intake.update(normalize_intake(v.get("intake")))
        run = run_session(kb, cfg, ext, v["statement"],
                          ScriptedAnswers(v.get("answers") or {}, v.get("default_answer", "don't know")),
                          lang=v.get("lang"), statement_extraction=sx.model_dump(), intake=intake)
        out = render(kb, run, cfg, "mock-rule-based", runs_dir=args.runs_dir)
        ctx = out["context"]
        lang = run.lang
        print(f"category: {v.get('category')}  |  intake: {run.intake}")
        print(f"stop: {run.stop_reason}  |  actions: {[s.action_id for s in run.steps]}  |  report: {out['dir']}")
        print("\nDDx (physician score each item -2..+2):")
        for d in ctx["ddx"]:
            h = d["line"].data
            print(f"  [{h['priority']:+d}] {tr(h['display'], 'en')} ({d['line'].id})        score: ____")
            print(f"        trace: {trace_text(d['line'])}")
            for e in d["for"] + d["against"]:
                print(f"        {e.data['rule']} {e.data['delta']:+d}: {trace_text(e)}")
        print("\nPlan + safety-net (physician score /10): ____")
        for l in ctx["plan"]:
            print(f"  {l.data['order']}. {l.id}: {tr(l.data['do'], 'en')}")
            print(f"        trace: {trace_text(l)}")
        for l in ctx["safety_net"]:
            print(f"  SN {l.id}: {tr(l.data['instruction'], lang)}")
            print(f"        trace: {trace_text(l)}")
        print(f"\nDropped by audit gate: {[(l.kind, l.id) for l in ctx['dropped']]}")
    if skipped:
        print(f"\nSkipped (PLACEHOLDER vignettes): {skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
