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


def run(vid, default=None):
    v = load(vid)
    ext = MockExtractor(KB)
    sx = ext.extract(v["statement"], v["lang"])
    intake = prefill_intake(sx)
    intake.update(normalize_intake(v.get("intake")))
    answers = ScriptedAnswers(v.get("answers") or {}, v["default_answer"]) if default is None else ScriptedAnswers({}, default)
    r = run_session(KB, CFG, ext, v["statement"], answers,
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
    assert set(ctx["manifest"]["phases"]) == {"S1", "S2", "S3", "S4"}
    chosen_rows = [row for row in r.steplog.rows if row["step"] == "select" and row["chosen"]]
    assert len(chosen_rows) == len(ctx["strategy_log"]) == len(r.steps)
    for step, row in zip(r.steps, chosen_rows):
        assert row["phase"] == step.selection["phase"] and row["strategy_name"]
        assert row["phase_reason"] == step.selection["phase_reason"] and row["phase_reason"].strip()
        assert row["top3"] == step.selection["top3"]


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
    assert r.steps[0].action_id == "A_H_ACTUAL_LOC" and r.steps[0].selection["phase"] == "S1"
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
    assert set(r.final_selection.phases) == {"S1", "S2", "S3", "S4"}


def test_official_statement_adapts_by_second_question():
    _, yes = run("official_case", "yes")
    _, no = run("official_case", "no")
    assert yes.steps[0].action_id == no.steps[0].action_id == "A_H_CHEST_PAIN"
    assert yes.steps[0].selection["phase"] == no.steps[0].selection["phase"] == "S1"
    assert yes.steps[1].action_id != no.steps[1].action_id


def test_withdrawal_followup_requires_present_substance_use():
    from cad.session import Interview

    for answer in ("yes", "no", "I don't know"):
        iv = Interview(KB, CFG, MockExtractor(KB), "I have attacks of fear.", lang="en",
                       intake={"age": 39, "sex": "male"})
        assert iv.pending[1].id == "A_H_SUBSTANCE_USE"
        followup = "A_H_ALCOHOL_WITHDRAWAL"
        initial = {c["action_id"]: c for c in iv.pending[3]["candidates"]}
        assert not initial[followup]["eligible"]
        iv.submit(answer)
        if answer == "yes":
            assert iv.pending[1].id == followup and iv.store.state("F_SUBSTANCE_USE") == "present"
        else:
            assert iv.pending is None or not next(c["eligible"] for c in iv.pending[3]["candidates"]
                                                  if c["action_id"] == followup)


def test_vignettes_select_an_exam_and_a_lab_for_leader_confirmation():
    _, osa = run("osa")
    _, hypo = run("hypoglycemia")
    exam = next(s for s in osa.steps if s.type == "exam")
    lab = next(s for s in hypo.steps if s.type == "lab")
    assert exam.action_id == "A_E_BMI_NECK" and exam.selection["phase"] == "S4"
    assert osa.store.get("F_E_OBESITY_NECK").state == "present"
    assert lab.action_id == "A_L_L_GLUCOSE_EPISODE" and lab.selection["phase"] == "S4"
    assert hypo.store.get("F_L_GLUCOSE").value == "low"
    assert hypo.store.get("F_L_GLUCOSE").span == "48 mg/dL (70-99)"
    assert hypo.stop_reason == "leader_clear"


@pytest.mark.parametrize("answer,value", [
    ("low", "low"), ("\u067e\u0627\u06cc\u06cc\u0646", "low"), ("\u06a9\u0645", "low"),
    ("normal", "normal"), ("\u0637\u0628\u06cc\u0639\u06cc", "normal"), ("\u0646\u0631\u0645\u0627\u0644", "normal"),
    ("high", "high"), ("\u0628\u0627\u0644\u0627", "high"), ("\u0632\u06cc\u0627\u062f", "high"),
])
def test_mock_maps_categorical_exam_answer(answer, value):
    a = KB.actions["A_E_BP"]
    result = MockExtractor(KB).extract(answer, "en" if answer.isascii() else "fa", a)
    [finding] = result.findings
    assert (finding.id, finding.state, finding.value, finding.span) == ("F_E_BP", "present", value, answer)


def test_indeterminate_lab_extraction_is_unknown():
    from cad.session import _lab_extraction

    extraction, lab = _lab_extraction(KB, KB.actions["A_L_L_TSH"], "0.1 mIU/L")
    [finding] = extraction.findings
    assert (lab["status"], finding.id, finding.state, finding.value) == ("indeterminate", "F_L_TSH", "unknown", None)
