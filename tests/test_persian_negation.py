"""Persian negation with the mock extractor (task example):
"اصلاً بیهوش نشدم، فقط حس می‌کردم غش می‌کنم" -> F_ACTUAL_LOC absent, F_PRESYNCOPE present."""
from cad.kb import load_kb
from cad.llm.mock import MockExtractor
from conftest import ROOT

EXAMPLE = "اصلاً بیهوش نشدم، فقط حس می‌کردم غش می‌کنم"


def _kb_with_synonyms(make_kb, base_kb_data):
    # test vocabulary only (the real KB's presyncope synonyms do not include this phrasing)
    base_kb_data["findings"]["findings"] += [
        {"id": "F_ACTUAL_LOC", "value_type": "boolean", "synonyms": {"fa": ["بیهوش شدم", "غش کردم"]}},
        {"id": "F_PRESYNCOPE", "value_type": "boolean", "synonyms": {"fa": ["غش می‌کنم"]}},
    ]
    return make_kb(base_kb_data)


def test_persian_negation_example(make_kb, base_kb_data):
    kb = _kb_with_synonyms(make_kb, base_kb_data)
    res = {f.id: f for f in MockExtractor(kb).extract(EXAMPLE, "fa").findings}
    assert res["F_ACTUAL_LOC"].state == "absent"
    assert res["F_ACTUAL_LOC"].span in EXAMPLE
    assert res["F_PRESYNCOPE"].state == "present"


def test_real_kb_negated_loc_is_absent_not_present():
    kb = load_kb(ROOT / "kb", lenient=True)
    res = {f.id: f for f in MockExtractor(kb).extract(EXAMPLE, "fa").findings}
    assert res["F_ACTUAL_LOC"].state == "absent"


def test_negator_after_noun(make_kb, base_kb_data):
    kb = _kb_with_synonyms(make_kb, base_kb_data)
    res = {f.id: f for f in MockExtractor(kb).extract("الف دارم نه، و هیچ وقت غش کردم نه", "fa").findings}
    assert res["F_ACTUAL_LOC"].state == "absent"


def test_answer_in_question_context(make_kb):
    kb = make_kb()
    a = kb.actions["A_T2"]
    m = MockExtractor(kb)
    assert m.extract("نه", "fa", a).findings[0].state == "absent"
    assert m.extract("بله", "fa", a).findings[0].state == "present"
    f = m.extract("مطمئن نیستم", "fa", a).findings[0]
    assert (f.state, f.certainty) == ("present", "uncertain")
    assert m.extract("نمی‌دونم", "fa", a).findings[0].state == "unknown"
