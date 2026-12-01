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
