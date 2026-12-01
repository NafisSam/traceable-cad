import pytest

from cad.kb import KBError, load_kb
from conftest import ROOT


def test_fixture_kb_valid(make_kb):
    kb = make_kb()
    assert "F_T1" in kb.findings and "D_AGE" in kb.findings   # builtin demographics present
    assert kb.kb_hash


def test_real_kb_loads_strict():
    kb = load_kb(ROOT / "kb")          # no --kb-lenient needed any more
    assert not any("LENIENT" in w for w in kb.warnings)


def test_duplicate_key_is_an_error_and_lenient_downgrades(tmp_path):
    from conftest import BASE, write_kb
    d = write_kb(tmp_path / "kb", BASE)
    p = d / "sources.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace("status: verified_primary",
                 "status: verified_primary\n  status: verified_primary", 1), encoding="utf-8")
    with pytest.raises(KBError) as e:
        load_kb(d)
    assert any("duplicate key 'status'" in x for x in e.value.errors)
    kb = load_kb(d, lenient=True)
    assert any("LENIENT" in w for w in kb.warnings)


def _err(make_kb, data):
    with pytest.raises(KBError) as e:
        make_kb(data)
    return " | ".join(e.value.errors)


def test_rule_unknown_source(make_kb, base_kb_data):
    base_kb_data["rules"]["rules"][0]["source"] = "S_NOPE/C1"
    assert "unknown source S_NOPE" in _err(make_kb, base_kb_data)


def test_rule_unknown_claim(make_kb, base_kb_data):
    base_kb_data["rules"]["rules"][0]["source"] = "S_T1/C9"
    assert "unknown claim S_T1/C9" in _err(make_kb, base_kb_data)


def test_rule_cites_to_verify_claim(make_kb, base_kb_data):
    base_kb_data["rules"]["rules"][0]["source"] = "S_TV/C1"
    assert "to_verify" in _err(make_kb, base_kb_data)


def test_action_unknown_finding(make_kb, base_kb_data):
    base_kb_data["actions"]["actions"][0]["updates"] = ["F_MISSING"]
    assert "unknown finding F_MISSING" in _err(make_kb, base_kb_data)


def test_hypothesis_gate_unknown_finding(make_kb, base_kb_data):
    base_kb_data["hypotheses"]["hypotheses"][0]["gate"] = "F_MISSING = present"
    assert "unknown finding F_MISSING" in _err(make_kb, base_kb_data)


def test_lab_without_unit(make_kb, base_kb_data):
    base_kb_data["labs"]["labs"] = [{"id": "L_T", "name": "test lab", "ref_range": {"low": 1, "high": 2}}]
    assert "lab L_T: no unit" in _err(make_kb, base_kb_data)


def test_lab_template_is_skipped(make_kb, base_kb_data):
    base_kb_data["labs"]["labs"] = [{"id": "L_TEMPLATE", "name": "<from organizer list>", "unit": "<required>"}]
    kb = make_kb(base_kb_data)
    assert kb.labs == {} and any("template" in w for w in kb.warnings)


def test_free_text_condition_is_inert_warning(make_kb, base_kb_data):
    base_kb_data["plan"]["plan_steps"][0]["indication"] = "H_T1 in output AND acute things addressed"
    kb = make_kb(base_kb_data)
    assert any("not machine-readable" in w for w in kb.warnings)


def test_always_ask_needs_a_fetched_claim(make_kb, base_kb_data):
    a = {"id": "A_M", "type": "history", "text": {"en": "m?"}, "always_ask": True, "updates": ["F_T2"]}
    base_kb_data["actions"]["actions"].append(dict(a))
    assert "always_ask requires `always_ask_source`" in _err(make_kb, base_kb_data)
    base_kb_data["actions"]["actions"][-1]["always_ask_source"] = "S_T1/C1"
    assert "has no fetched verbatim `quote`" in _err(make_kb, base_kb_data)


def test_at_most_two_always_ask_actions(make_kb, base_kb_data):
    base_kb_data["sources"]["sources"][0]["claims"][0]["quote"] = "q"
    for i in range(3):
        base_kb_data["actions"]["actions"].append(
            {"id": f"A_M{i}", "type": "history", "text": {"en": "m?"}, "always_ask": True,
             "always_ask_source": "S_T1/C1", "updates": ["F_T2"]})
    assert "too many always_ask actions (3 > 2)" in _err(make_kb, base_kb_data)


def test_unknown_phase_rejected(make_kb, base_kb_data):
    base_kb_data["actions"]["actions"][0]["phase"] = "whatever"
    assert "schema error" in _err(make_kb, base_kb_data)
