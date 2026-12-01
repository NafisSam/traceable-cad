"""Evidence-built KB (BUILD_SPEC v3 Phase 2): every claim is quoted, every action can matter, every ai_draft item
is in the review queue, and short statements get questions."""
import subprocess
import sys

import yaml

from cad.audit import audit
from cad.conditions import iter_atoms
from cad.config import load_config
from cad.kb import load_kb
from cad.labs import interpret
from cad.llm.mock import MockExtractor
from cad.report import build_context
from cad.session import ScriptedAnswers, run_session
from conftest import ROOT

KB = load_kb(ROOT / "kb")


def _cited_refs(kb):
    refs = set()
    for r in kb.rules:
        refs |= set(r.sources)
    for h in kb.hypotheses.values():
        refs |= {p.source for p in h.prove} | {p.source for p in h.how_to_rule_out}
        if h.differential_source:
            refs.add(h.differential_source)
    for p in kb.plan_steps.values():
        refs |= set(p.sources) | {b.source for b in p.branches if b.source}
    for s in kb.safety_net.values():
        if s.source:
            refs.add(s.source)
    for a in kb.actions.values():
        if a.always_ask_source:
            refs.add(a.always_ask_source)
    return {r for r in refs if "/" in r}


def test_every_cited_claim_has_a_fetched_quote_and_url():
    missing = []
    for ref in sorted(_cited_refs(KB)):
        src, claim = KB.citation(ref)
        q = (claim.quote or "") if claim else ""
        url = (claim.url if claim else None) or src.model_extra.get("url")
        if not q.strip() or q.startswith("PLACEHOLDER") or not url or not claim.fetched_on:
            missing.append(ref)
    assert not missing, f"cited claims without a fetched quote/url/fetched_on: {missing}"


def test_every_claim_has_a_quote_or_an_explicit_placeholder_and_quotes_are_short():
    for s in KB.sources.values():
        for c in s.claims:
            assert c.quote, f"{s.id}/{c.id}: no quote and no PLACEHOLDER marker"
            if not c.quote.startswith("PLACEHOLDER"):
                assert len(c.quote.split()) <= 25, f"{s.id}/{c.id}: quote longer than 25 words"
                assert c.url or s.model_extra.get("url"), f"{s.id}/{c.id}: quote without URL"


def test_placeholder_claims_are_listed_in_placeholders_md():
    text = (ROOT / "PLACEHOLDERS.md").read_text(encoding="utf-8")
    for s in KB.sources.values():
        for c in s.claims:
            if c.quote and c.quote.startswith("PLACEHOLDER"):
                assert f"{s.id}/{c.id}" in text, f"{s.id}/{c.id} is a PLACEHOLDER quote but not in PLACEHOLDERS.md"


def test_every_action_updates_a_finding_used_by_a_rule():
    """Otherwise the selector can never find A>0 for it (BUILD_SPEC v3 §2.2 / Phase 4)."""
    used = set()
    for r in KB.rules:
        used |= {a.ident for a in iter_atoms(KB.ast(r.when))}
    bad = [a.id for a in KB.actions.values()
           if not a.placeholder and a.type != "lab" and not (set(a.updates) & used)]
    assert not bad, f"actions whose findings no rule uses: {bad}"


def test_every_hypothesis_has_a_differential_source_prove_and_rule_out():
    for h in KB.hypotheses.values():
        if h.placeholder:
            continue
        assert h.differential_source, h.id
        assert h.prove and h.how_to_rule_out, h.id


def test_red_flag_actions_and_plan_routes_are_defined():
    assert [a.id for a in KB.actions.values() if a.red_flag] == ["A_H_ACTUAL_LOC", "A_H_CHEST_PAIN"]
    for pid, step in KB.plan_steps.items():
        if step.indication:
            indicated_by = {a.ident for a in iter_atoms(KB.ast(step.indication)) if a.op == "in_output"}
            listed_by = {h.id for h in KB.hypotheses.values() if pid in h.next_steps}
            assert indicated_by == listed_by and listed_by, pid
        else:
            assert any(r.then.get("force_plan") == pid for r in KB.rules), pid


def test_review_queue_and_corpus_are_up_to_date():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "kb_tools.py"), "check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_lab_without_reference_range_is_indeterminate_not_normal():
    lab = KB.labs["L_CBC_DIFF"]
    assert interpret(lab, "13.5 g/dL").status == "indeterminate"
    assert KB.actions["A_L_L_CBC_DIFF"].phase == "lab"


def test_short_statement_gets_questions_ddx_and_plan(tmp_path):
    """«نصف شب از خواب پریدم», age 30, female -> >=3 questions, non-empty DDx and plan, every line traced."""
    cfg = load_config()
    run = run_session(KB, cfg, MockExtractor(KB), "نصف شب از خواب پریدم", ScriptedAnswers({}, "نمی‌دونم"),
                      lang="fa", intake={"age": 30, "sex": "female"})
    assert len(run.steps) >= 3
    ctx = build_context(KB, run, cfg, "mock", None)
    assert ctx["ddx"] and ctx["plan"]
    kept, _ = audit(run.evaluation.all_lines())
    assert all(not l.drop_reasons for l in kept)


def test_unexplained_findings_are_reported(tmp_path):
    cfg = load_config()
    # dizziness is present but no included hypothesis uses it; a free phrase stays unmapped
    run = run_session(KB, cfg, MockExtractor(KB), "سرم گیج میرفت. یه چیز عجیب دیگه هم بود", ScriptedAnswers({}, "نمی‌دونم"),
                      lang="fa", intake={"age": 30, "sex": "female"})
    ctx = build_context(KB, run, cfg, "mock", None)
    assert any(u["finding"] == "F_DIZZINESS" for u in ctx["unexplained"])
    assert any(u["finding"] is None for u in ctx["unexplained"])


def test_ai_draft_lines_are_badged():
    cfg = load_config()
    run = run_session(KB, cfg, MockExtractor(KB), "نصف شب از خواب پریدم", ScriptedAnswers({}, "نمی‌دونم"),
                      lang="fa", intake={"age": 30, "sex": "female"})
    plan = {l.id: l for l in run.evaluation.plan}
    notes = [n for ch in plan["P_HYPO_CAPTURE"].chains for n in ch.notes]
    assert any("ai_draft" in n for n in notes)


def test_new_items_are_marked_ai_draft():
    data = yaml.safe_load((ROOT / "kb" / "hypotheses.yaml").read_text(encoding="utf-8"))
    for h in data["hypotheses"]:
        assert (h.get("review") or {}).get("status") == "ai_draft", h["id"]


def test_mandatory_only_with_fetched_claim_and_restraint_sections():
    mand = {p.id for p in KB.plan_steps.values() if p.mandatory}
    assert mand == {"P_TLOC_INITIAL", "P_MIN_INVESTIGATIONS"}
    for pid in mand:
        _, c = KB.citation(KB.plan_steps[pid].mandatory_source)
        assert c.quote and not c.quote.startswith("PLACEHOLDER")
    cfg = load_config()
    run = run_session(KB, cfg, MockExtractor(KB), "نصف شب از خواب پریدم", ScriptedAnswers({}, "نمی‌دونم"),
                      lang="fa", intake={"age": 30, "sex": "female"})
    ctx = build_context(KB, run, cfg, "mock", None)
    in_ddx = {d["line"].id for d in ctx["ddx"]}
    assert {c["hypothesis"] for c in ctx["considered"]} == set(KB.hypotheses) - in_ddx
    assert all(c["why"] for c in ctx["considered"])
    assert any(n["id"] == "P_OSA_TESTING" and "H_OSA" in n["why"] for n in ctx["not_indicated"])


def test_scope_false_line_is_not_triggered_not_dropped():
    cfg = load_config()
    run = run_session(KB, cfg, MockExtractor(KB), "نصف شب از خواب پریدم، حس غش داشتم ولی بیهوش نشدم",
                      ScriptedAnswers({}, "نمی‌دونم"), lang="fa", intake={"age": 30, "sex": "female"})
    ctx = build_context(KB, run, cfg, "mock", None)
    assert "SN_LOC" in {l.id for l in ctx["not_triggered"]}
    assert "SN_LOC" not in {l.id for l in ctx["dropped"]}
