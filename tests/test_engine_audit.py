import pytest

from cad.audit import AuditError, audit
from cad.engine import Engine
from cad.pipeline import evaluate
from cad.state import FindingStore, Observation


def store(**present):
    s = FindingStore()
    for fid, span in present.items():
        s.update(Observation(fid, "present", span=span))
    return s


def test_applicability_rejection_logged(make_kb):
    kb = make_kb()
    res = Engine(kb).run(store(F_T1="alpha sign"))
    assert "R_T1" in res.fired
    assert "R_TSCOPED" not in res.fired           # S_TSCOPE applies only when F_T2 present
    assert any(e["rule"] == "R_TSCOPED" and e["event"] == "applicability_rejected" for e in res.events)
    assert res.score["H_T1"] == 1


def test_applicability_accepts_in_scope(make_kb):
    kb = make_kb()
    res = Engine(kb).run(store(F_T1="alpha sign", F_T2="beta sign"))
    assert "R_TSCOPED" in res.fired and res.score["H_T1"] == 2


def test_audit_keeps_full_trace_strict(make_kb):
    kb = make_kb()
    ev = evaluate(kb, store(F_T1="alpha sign"))
    kept, dropped = audit(ev.all_lines(), strict=True)
    kinds = {(l.kind, l.id) for l in kept}
    assert ("ddx", "H_T1") in kinds and ("plan", "P_T1") in kinds and ("safety_net", "SN_T1") in kinds
    assert not dropped


def test_audit_drops_untraced_line_and_fails_loudly(make_kb, base_kb_data):
    base_kb_data["hypotheses"]["hypotheses"][0]["prove"] = []      # gate has no claim-level citation
    kb = make_kb(base_kb_data)
    ev = evaluate(kb, store(F_T1="alpha sign"))
    kept, dropped = audit(ev.all_lines())
    assert ("ddx", "H_T1") in {(l.kind, l.id) for l in dropped}
    # evidence line of a dropped DDx item is dropped too
    assert all(l.parent != "H_T1" for l in kept)
    with pytest.raises(AuditError):
        audit(evaluate(kb, store(F_T1="alpha sign")).all_lines(), strict=True)


def test_audit_drops_source_only_citation(make_kb, base_kb_data):
    base_kb_data["safety_net"]["safety_net"][0]["source"] = "S_T1"
    kb = make_kb(base_kb_data)
    _, dropped = audit(evaluate(kb, store(F_T1="alpha sign")).all_lines())
    assert ("safety_net", "SN_T1") in {(l.kind, l.id) for l in dropped}


def test_audit_drops_line_with_missing_span():
    from cad.trace import Chain, Citation, Evidence, OutputLine
    c = Citation("S/C1", "S", "C1", "claim", None, "verified_primary", True)
    line = OutputLine("ddx", "H", {}, [Chain("R", "rule", "x", [Evidence("F", "present", span="")], [c])])
    kept, dropped = audit([line])
    assert not kept and "no verbatim patient span" in dropped[0].drop_reasons[0]
