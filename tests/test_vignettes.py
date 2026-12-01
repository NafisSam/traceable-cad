"""Phase 4: the 15 scripted vignettes run end to end (mock extractor) and check the behaviour each one targets.
The vignettes' `expected` stays PLACEHOLDER for the physician; these tests check engine invariants, not clinical answers."""
from pathlib import Path

import pytest
import yaml

from cad.audit import audit
from cad.config import load_config
from cad.kb import is_placeholder, load_kb
from cad.llm.mock import MockExtractor
from cad.report import build_context
from cad.session import ScriptedAnswers, normalize_intake, prefill_intake, run_session
from conftest import ROOT

VDIR = ROOT / "eval" / "vignettes"
KB = load_kb(ROOT / "kb")
CFG = load_config()
REQUIRED = {"official_case", "true_nocturnal_panic", "hypoglycemia", "arrhythmia", "osa", "substance_withdrawal",
            "thyrotoxicosis", "seizure", "adversarial_persian_negation", "finglish", "adversarial_unknown_not_absent",
            "missing_age", "noisy_lab", "early_stop", "adversarial_loc_uncertain"}


def load(vid):
    return yaml.safe_load((VDIR / f"{vid}.yaml").read_text(encoding="utf-8"))


def run(vid):
    v = load(vid)
    ext = MockExtractor(KB)
    sx = ext.extract(v["statement"], v["lang"])
    intake = prefill_intake(sx)
    intake.update(normalize_intake(v.get("intake")))
    r = run_session(KB, CFG, ext, v["statement"], ScriptedAnswers(v.get("answers") or {}, v["default_answer"]),
                    lang=v["lang"], statement_extraction=sx.model_dump(), intake=intake)
    return v, r


def test_fifteen_vignettes_with_placeholder_expected():
    ids = {p.stem for p in VDIR.glob("*.yaml")}
    assert REQUIRED <= ids and len(ids) >= 15
    for vid in REQUIRED:
        v = load(vid)
        assert not is_placeholder(v["statement"]) and v.get("default_answer")
        assert all(is_placeholder(x) for x in v["expected"].values()), vid


@pytest.mark.parametrize("vid", sorted(REQUIRED))
def test_vignette_runs_end_to_end_with_complete_traces(vid):
    v, r = run(vid)
    assert 1 <= len(r.steps) <= 5 and r.stop_reason
    kept, dropped = audit(r.evaluation.all_lines())
    for line in kept:
        assert any(not c.problems() for c in line.chains), (vid, line.id)
    ctx = build_context(KB, r, CFG, "mock", None)
    assert "phases:" in r.stop_reason and ctx["manifest"]["phases"]


def test_persian_negation_vignette():
    _, r = run("adversarial_persian_negation")
    assert r.store.state("F_ACTUAL_LOC") == "absent"
    assert r.store.state("F_PALPITATIONS") == "absent"
    assert r.store.state("F_PRESYNCOPE") == "present"


def test_unknown_not_absent_vignette():
    _, r = run("adversarial_unknown_not_absent")
    asked = {u for st in r.steps for u in KB.actions[st.action_id].updates}
    assert asked
    for fid in asked:
        assert r.store.state(fid) != "absent", fid


def test_missing_age_vignette_flags_applicability_unknown():
    _, r = run("missing_age")
    assert "D_AGE" not in r.store.current
    ctx = build_context(KB, r, CFG, "mock", None)
    assert any("missing D_AGE" in e["detail"] for e in ctx["ledger"]["applicability_unknown"])
    assert ctx["ddx"]                                    # nothing silently dropped


def test_loc_uncertain_vignette_activates_tloc_pathway():
    _, r = run("adversarial_loc_uncertain")
    assert r.steps[0].action_id == "A_H_ACTUAL_LOC"       # safety phase first
    assert "TLOC" in r.evaluation.engine.pathways
    assert "P_TLOC_INITIAL" in {l.id for l in r.evaluation.plan}


def test_official_case_states_no_loc_and_discovers_eating():
    v, r = run("official_case")
    assert "A_H_ACTUAL_LOC" not in v["answers"]
    asked = [s.action_id for s in r.steps]
    # «ولی بیهوش نشدم» in the statement -> F_ACTUAL_LOC absent from the statement -> LOC question never asked
    ob = r.store.get("F_ACTUAL_LOC")
    assert ob.state == "absent" and ob.origin == "statement"
    assert "A_H_ACTUAL_LOC" not in asked
    assert "A_H_RELIEF_EATING" in asked and r.store.state("F_RELIEF_AFTER_EATING") == "present"
    # history only (no exam/lab): nothing above +1 unless two independent history rules support it
    assert all(p <= 1 for p in r.evaluation.engine.priority.values())


def test_loc_question_not_eligible_when_loc_already_absent():
    from cad.select import is_eligible
    from cad.pipeline import evaluate
    from cad.state import FindingStore, Observation
    s = FindingStore()
    s.update(Observation("F_PRESYNCOPE", "present", span="x"))
    a = KB.actions["A_H_ACTUAL_LOC"]
    assert is_eligible(KB, a, evaluate(KB, s))[0]
    s.update(Observation("F_ACTUAL_LOC", "absent", span="بیهوش نشدم"))
    assert not is_eligible(KB, a, evaluate(KB, s))[0]


def test_default_case_statement_says_no_loc():
    assert "ولی بیهوش نشدم" in CFG["default_case"]["statement"]
    assert "ولی بیهوش نشدم" in load("official_case")["statement"]


def test_noisy_lab_value_without_unit_is_never_interpreted():
    _, r = run("noisy_lab")
    ctx = build_context(KB, r, CFG, "mock", None)
    assert any("3.1" in (u.get("span") or "") for u in ctx["unexplained"])


def test_early_stop_vignette_reports_phases():
    _, r = run("early_stop")
    assert set(r.final_selection.phases) == {"safety", "core", "discriminating", "lab"}
