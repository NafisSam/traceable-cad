from cad.engine import Engine
from cad.llm.mock import MockExtractor
from cad.llm.schema import ExtractedFinding, ExtractionResult, check_against_kb
from cad.state import FindingStore, Observation


def test_absent_without_span_is_rejected():
    s = FindingStore()
    assert not s.update(Observation("F_T1", "absent", span=""))
    assert s.state("F_T1") == "unknown"
    assert s.rejected


def test_unknown_never_overwrites():
    s = FindingStore()
    s.update(Observation("F_T1", "present", span="alpha sign"))
    s.update(Observation("F_T1", "unknown", span=""))
    assert s.state("F_T1") == "present"


def test_unmentioned_finding_stays_unknown_and_absent_rules_do_not_fire(make_kb, base_kb_data):
    base_kb_data["hypotheses"]["hypotheses"].append(
        {"id": "H_T2", "display": {"en": "h2"}, "gate": "F_T2 = absent",
         "prove": [{"how": "t", "source": "S_T1/C1"}]})
    kb = make_kb(base_kb_data)
    res = MockExtractor(kb).extract("I have alpha sign", "en")
    s = FindingStore()
    for f in res.findings:
        s.update(Observation(f.id, f.state, f.value, f.subtype, f.certainty, f.span))
    assert s.state("F_T2") == "unknown"
    out = Engine(kb).run(s)
    assert "H_T2" not in out.output          # "F_T2 = absent" must not be true for an unknown finding


def test_llm_output_absent_without_span_fails_validation(make_kb):
    kb = make_kb()
    r = ExtractionResult(findings=[ExtractedFinding(id="F_T1", state="absent", span="")])
    assert any("span is required" in p for p in check_against_kb(r, kb, "anything"))


def test_llm_span_must_be_verbatim(make_kb):
    kb = make_kb()
    r = ExtractionResult(findings=[ExtractedFinding(id="F_T1", state="present", span="not in text")])
    assert any("not verbatim" in p for p in check_against_kb(r, kb, "I have alpha sign"))
