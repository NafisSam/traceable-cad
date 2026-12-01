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
    kb_with_n_actions(base_kb_data, 7)
    for action in base_kb_data["actions"]["actions"]:
        action["red_flag"] = True
    kb = make_kb(base_kb_data)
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
    base_kb_data["hypotheses"]["hypotheses"].append(
        {"id": "H_OTHER", "gate": "F_T1 = present", "prove": [{"how": "t", "source": "S_T1/C1"}]})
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
    assert rej and rej[0].action_id == "A_T2" and rej[0].separation == 0


def test_selection_records_two_rejected(make_kb, base_kb_data, cfg):
    kb = make_kb(kb_with_n_actions(base_kb_data, 3))
    run = run_session(kb, cfg, MockExtractor(kb), "I have alpha sign", ScriptedAnswers({}, default="no"), lang="en")
    assert len(run.steps[0].selection["rejected"]) == 2


def test_red_flag_preempts_positive_separation(make_kb, base_kb_data, cfg):
    data = kb_with_n_actions(base_kb_data, 2)
    data["actions"]["actions"].append(
        {"id": "A_RED", "type": "history", "text": {"en": "red flag?"}, "red_flag": True,
         "eligible_when": "F_TNUM = unknown", "updates": ["F_TNUM"]})
    kb = make_kb(data)
    run = run_session(kb, cfg, MockExtractor(kb), "I have alpha sign",
                      ScriptedAnswers({}, default="no"), lang="en")
    first = run.steps[0]
    assert first.action_id == "A_RED" and first.selection["phase"] == "S1"
    assert first.selection["top3"][0]["separation"] > 0
    assert first.selection["chosen"]["separation"] == 0
    assert first.selection["phases"]["S3"]["status"] == "skipped"


def test_s2_checks_most_dangerous_first_and_only_one_key_feature(make_kb, base_kb_data, cfg):
    from cad.engine import Engine
    from cad.select import select
    from cad.state import FindingStore, Observation

    base_kb_data["hypotheses"]["hypotheses"][0].update(urgency="high", key_features=["F_T2"])
    base_kb_data["hypotheses"]["hypotheses"].append(
        {"id": "H_EMERGENCY", "urgency": "emergency", "gate": "F_T1 = present",
         "key_features": ["F_FAST", "F_SECOND"], "prove": [{"how": "t", "source": "S_T1/C1"}]})
    for fid in ("F_FAST", "F_SECOND"):
        base_kb_data["findings"]["findings"].append({"id": fid, "value_type": "boolean"})
        base_kb_data["actions"]["actions"].append(
            {"id": "A_" + fid, "type": "history", "text": {"en": "check?"},
             "eligible_when": fid + " = unknown", "updates": [fid]})
    kb = make_kb(base_kb_data)
    store = FindingStore()
    store.update(Observation("F_T1", "present", span="alpha sign"))
    first = select(kb, Engine(kb), store, set(), 0, cfg)
    second = select(kb, Engine(kb), store, {"A_F_FAST"}, 1, cfg)
    assert first.phase == second.phase == "S2"
    assert first.chosen.action_id == "A_F_FAST"
    assert second.chosen.action_id == "A_T2"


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
