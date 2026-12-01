"""Intake demographics (BUILD_SPEC v3 §1.1) and 'unknown demographic never silently drops a line'."""
import pytest

from cad.audit import audit
from cad.llm.mock import MockExtractor
from cad.report import build_ledger
from cad.session import Interview, ScriptedAnswers, normalize_intake, prefill_intake, run_session


def _aged(base):
    """S_T1 applies only to adults (synthetic): applies_when D_AGE > 17; a safety rule cites it too."""
    base["_draft_machine_conditions"]["applies_when"]["S_T1"] = {"expr": "D_AGE > 17"}
    base["plan"]["plan_steps"].append({"id": "P_TSAFE", "order": 1, "do": "safety step", "source": "S_T1/C1"})
    base["rules"]["rules"].append({"id": "R_TSAFE", "kind": "safety", "when": "F_T1 = present",
                                   "then": {"activate_pathway": "TEST", "force_plan": "P_TSAFE"},
                                   "source": "S_T1/C1"})
    return base


def test_intake_overrides_extractor_with_origin_intake(make_kb, cfg):
    kb = make_kb()
    iv = Interview(kb, cfg, MockExtractor(kb), "I am a 40 year old male with alpha sign", "en",
                   intake={"age": 52, "sex": "female"})
    assert iv.store.get("D_AGE").value == 52 and iv.store.get("D_AGE").origin == "intake"
    assert iv.store.get("D_SEX").value == "female" and iv.store.get("D_SEX").span == "sex=female (intake)"
    assert iv.run.intake == {"age": 52, "sex": "female"}


def test_prefill_from_statement(make_kb):
    kb = make_kb()
    ex = MockExtractor(kb).extract("30-year-old woman: alpha sign", "en")
    assert prefill_intake(ex) == {"age": 30, "sex": "female"}


def test_normalize_intake_validates():
    assert normalize_intake({"age": "30", "sex": "Other"}) == {"age": 30, "sex": "other"}
    with pytest.raises(ValueError):
        normalize_intake({"age": 300})
    with pytest.raises(ValueError):
        normalize_intake({"sex": "x"})


def test_missing_age_fires_with_applicability_unknown_and_ledger(make_kb, base_kb_data, cfg):
    kb = make_kb(_aged(base_kb_data))
    run = run_session(kb, cfg, MockExtractor(kb), "alpha sign", ScriptedAnswers({}, "don't know"), lang="en")
    ev = run.evaluation
    assert "R_T1" in ev.engine.fired and "R_TSAFE" in ev.engine.fired       # nothing silently dropped
    assert "TEST" in ev.engine.pathways                                      # safety rule not dropped
    kept, dropped = audit(ev.all_lines())
    assert {("ddx", "H_T1"), ("pathway", "TEST"), ("plan", "P_TSAFE")} <= {(l.kind, l.id) for l in kept}
    cit = ev.engine.pathways["TEST"].citations[0]
    assert cit.applicability_unknown and "missing D_AGE" in cit.applicability_note
    led = build_ledger(kb, run, dropped)
    assert any(e["source"] == "S_T1/C1" and "missing D_AGE" in e["detail"] for e in led["applicability_unknown"])


def test_known_age_outside_scope_is_not_applicable(make_kb, base_kb_data, cfg):
    kb = make_kb(_aged(base_kb_data))
    run = run_session(kb, cfg, MockExtractor(kb), "alpha sign", ScriptedAnswers({}, "don't know"), lang="en",
                      intake={"age": 12, "sex": "male"})
    assert "R_TSAFE" not in run.evaluation.engine.fired
    assert any(e["event"] == "applicability_rejected" for e in run.evaluation.engine.events)


def test_known_age_in_scope_is_plain_applicable(make_kb, base_kb_data, cfg):
    kb = make_kb(_aged(base_kb_data))
    run = run_session(kb, cfg, MockExtractor(kb), "alpha sign", ScriptedAnswers({}, "don't know"), lang="en",
                      intake={"age": 30, "sex": "female"})
    cit = run.evaluation.engine.pathways["TEST"].citations[0]
    assert cit.applicable and not cit.applicability_unknown
