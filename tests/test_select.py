from cad.llm.mock import MockExtractor
from cad.session import ScriptedAnswers, run_session


def kb_with_n_actions(base, n):
    """n independent questions, each able to open its own hypothesis gate (synthetic test KB)."""
    for i in range(1, n + 1):
        base["findings"]["findings"].append({"id": f"F_Q{i}", "value_type": "boolean"})
        base["hypotheses"]["hypotheses"].append(
            {"id": f"H_Q{i}", "display": {"en": f"h{i}"}, "gate": f"F_Q{i} = present",
             "prove": [{"how": "t", "source": "S_T1/C1"}]})
        base["actions"]["actions"].append(
            {"id": f"A_Q{i}", "type": "history", "text": {"en": f"q{i}?"}, "eligible_when": f"F_Q{i} = unknown",
             "updates": [f"F_Q{i}"], "burden": "low"})
    return base


def test_five_action_cap(make_kb, base_kb_data, cfg):
    kb = make_kb(kb_with_n_actions(base_kb_data, 7))
    run = run_session(kb, cfg, MockExtractor(kb), "I have alpha sign",
                      ScriptedAnswers({}, default="yes"), lang="en")
    assert len(run.steps) == 5
    assert run.stop_reason.startswith("action_cap")


def test_early_stop_when_decision_stable(make_kb, base_kb_data, cfg):
    # A_T2 updates F_T2, which only changes the applicability of S_TSCOPE -> R_TSCOPED -> priority 1 -> 2.
    # After it is answered, the remaining eligible action (A_TNUM: no rule uses F_TNUM) cannot change anything.
    base_kb_data["actions"]["actions"].append(
        {"id": "A_TNUM", "type": "history", "text": {"en": "hours?"}, "eligible_when": "F_TNUM = unknown",
         "updates": ["F_TNUM"], "burden": "low"})
    kb = make_kb(base_kb_data)
    run = run_session(kb, cfg, MockExtractor(kb), "I have alpha sign", ScriptedAnswers({}, default="no"), lang="en")
    assert len(run.steps) == 1 and run.steps[0].action_id == "A_T2"
    assert run.stop_reason.startswith("decision_stable")


def test_stop_immediately_when_no_action_can_change_anything(make_kb, base_kb_data, cfg):
    base_kb_data["rules"]["rules"] = [r for r in base_kb_data["rules"]["rules"] if r["id"] != "R_TSCOPED"]
    kb = make_kb(base_kb_data)
    run = run_session(kb, cfg, MockExtractor(kb), "I have alpha sign", ScriptedAnswers({}, default="yes"), lang="en")
    assert run.steps == [] and run.stop_reason.startswith("decision_stable")
    rej = run.final_selection.rejected
    assert rej and rej[0].action_id == "A_T2" and rej[0].A == 0


def test_selection_records_two_rejected(make_kb, base_kb_data, cfg):
    kb = make_kb(kb_with_n_actions(base_kb_data, 3))
    run = run_session(kb, cfg, MockExtractor(kb), "I have alpha sign", ScriptedAnswers({}, default="no"), lang="en")
    assert len(run.steps[0].selection["rejected"]) == 2


# ---------------------------------------------------------------- phased selection (BUILD_SPEC v3 §1.2)

def _phased(base):
    base["findings"]["findings"] += [{"id": "F_C1", "value_type": "boolean"}, {"id": "F_S1", "value_type": "boolean"}]
    base["hypotheses"]["hypotheses"] += [
        {"id": "H_C1", "display": {"en": "c"}, "gate": "F_C1 = present", "prove": [{"how": "t", "source": "S_T1/C1"}]},
        {"id": "H_S1", "display": {"en": "s"}, "gate": "F_S1 = present", "prove": [{"how": "t", "source": "S_T1/C1"}]}]
    base["actions"]["actions"] += [
        {"id": "A_CORE", "type": "history", "phase": "core", "text": {"en": "core?"},
         "eligible_when": "F_C1 = unknown", "updates": ["F_C1"], "burden": "high"},
        {"id": "A_SAFE", "type": "history", "phase": "safety", "text": {"en": "safe?"},
         "eligible_when": "F_S1 = unknown", "updates": ["F_S1"], "burden": "high"}]
    return base


def test_lowest_phase_first_even_with_lower_utility(make_kb, base_kb_data, cfg):
    kb = make_kb(_phased(base_kb_data))
    run = run_session(kb, cfg, MockExtractor(kb), "I have alpha sign", ScriptedAnswers({}, default="no"), lang="en")
    assert [s.action_id for s in run.steps][:3] == ["A_SAFE", "A_CORE", "A_T2"]
    assert run.steps[0].selection["phase"] == "safety"
    assert "lowest open phase" in run.steps[1].selection["phase_reason"]
    assert run.final_selection.phases["safety"]["status"] == "exhausted"
    assert "phases:" in run.stop_reason


def test_always_ask_is_chosen_even_when_A_is_zero(make_kb, base_kb_data, cfg):
    base_kb_data["sources"]["sources"][0]["claims"][0]["quote"] = "test quote: always ask this"
    base_kb_data["actions"]["actions"].append(
        {"id": "A_MUST", "type": "history", "phase": "core", "text": {"en": "must?"}, "always_ask": True,
         "always_ask_source": "S_T1/C1", "eligible_when": "F_TNUM = unknown", "updates": ["F_TNUM"], "burden": "low"})
    kb = make_kb(base_kb_data)
    run = run_session(kb, cfg, MockExtractor(kb), "I have alpha sign", ScriptedAnswers({}, default="no"), lang="en")
    assert run.steps[0].action_id == "A_MUST" and run.steps[0].selection["chosen"]["A"] == 0
    assert "always_ask" in run.steps[0].selection["phase_reason"]


def test_one_line_statement_gets_a_core_question(make_kb, base_kb_data, cfg):
    """A core action with eligible_when '<finding> = unknown' is asked even when nothing in the statement maps."""
    kb = make_kb(_phased(base_kb_data))
    run = run_session(kb, cfg, MockExtractor(kb), "something unrelated", ScriptedAnswers({}, default="no"),
                      lang="en")
    assert len(run.steps) >= 1 and run.steps[0].selection["phase"] in ("safety", "core")


def test_coverage_first_prefers_untested_must_not_miss():
    from cad.config import load_config
    from cad.kb import load_kb
    from conftest import ROOT
    kb = load_kb(ROOT / "kb")
    v = "من توی هفته اخیر 3 شب نصف شب از خواب پریدم و احساس میکنم داشتم هوشیاری از دست میدادم و دلهره داشتم، ولی بیهوش نشدم."
    run = run_session(kb, load_config(), MockExtractor(kb), v, ScriptedAnswers({}, "نمی‌دونم"), lang="fa",
                      intake={"age": 30, "sex": "female"})
    disc = [s for s in run.steps if s.selection["phase"] == "discriminating"]
    assert disc and "coverage-first" in disc[0].selection["phase_reason"]
    # the first two discriminating questions test two different must-not-miss hypotheses
    from cad.select import action_groups
    g = action_groups(kb)
    assert g[disc[0].action_id] != g[disc[1].action_id]


def test_history_only_cap_is_traced(make_kb, base_kb_data, cfg):
    from cad.engine import Engine
    from cad.state import FindingStore, Observation
    base_kb_data["rules"]["rules"][0]["then"]["delta"] = 2
    base_kb_data["rules"]["rules"][1]["when"] = "F_T1 = present"
    base_kb_data["_draft_machine_conditions"]["applies_when"]["S_TSCOPE"] = {"expr": "TRUE"}
    kb = make_kb(base_kb_data)
    s = FindingStore()
    s.update(Observation("F_T1", "present", span="alpha sign"))
    res = Engine(kb).run(s)                       # score 3 from one history finding -> capped at +1
    assert res.score["H_T1"] == 3 and res.priority["H_T1"] == 1
    assert "capped at +1" in res.caps["H_T1"] and any("capped" in n for n in res.gate_chains["H_T1"].notes)
    s.update(Observation("F_T2", "present", span="beta sign", origin="exam"))
    base_kb_data["rules"]["rules"][1]["when"] = "F_T2 = present"
    kb = make_kb(base_kb_data)
    assert Engine(kb).run(s).priority["H_T1"] == 2   # objective (exam) evidence lifts the cap
