from cad.kb import Lab
from cad.labs import interpret

LAB = Lab.model_validate({"id": "L_T", "name": "test analyte", "unit": "u/L", "alt_units": {"k/L": 1000.0},
                          "ref_range": {"low": 10, "high": 20}, "noise_band": 0.05,
                          "yields_findings": [{"if": "< low", "finding": "F_LOW"},
                                              {"if": "> high", "finding": "F_HIGH"}]})


def test_normal_low_high():
    assert interpret(LAB, "15 u/L").status == "normal"
    r = interpret(LAB, "5 u/L")
    assert r.status == "low" and ("F_LOW", "present") in r.findings and ("F_HIGH", "absent") in r.findings
    assert interpret(LAB, "30 u/L").status == "high"


def test_noise_band_is_indeterminate():
    r = interpret(LAB, "10.4 u/L")         # within 5% of the low limit 10
    assert r.status == "indeterminate" and r.findings == []
    assert interpret(LAB, "19.5 u/L").status == "indeterminate"


def test_missing_unit_never_inferred():
    r = interpret(LAB, "15")
    assert r.status == "indeterminate" and "unit missing" in r.reason


def test_conversion_and_raw_kept():
    r = interpret(LAB, "0.015 k/L")
    assert r.status == "normal" and r.value_in_unit == 15.0 and r.raw == "0.015 k/L"


def test_persian_digits():
    assert interpret(LAB, "۱۵ u/L").status == "normal"


def test_unknown_unit():
    assert interpret(LAB, "15 mg/dL").status == "indeterminate"


# ---------------------------------------------------------------- v0.3: reference range typed with the value
NORANGE = Lab.model_validate({"id": "L_HB", "name": "hemoglobin", "unit": "g/dL", "noise_band": 0.0,
                              "ref_range": {"low": None, "high": None}})


def test_typed_range_in_parentheses_is_used():
    r = interpret(NORANGE, "Hb 11.2 g/dL (12-16)")
    assert r.status == "low" and r.ref_source == "typed with the value" and (r.ref_low, r.ref_high) == (12, 16)
    assert r.value == 11.2


def test_typed_range_with_ref_keyword_is_used():
    assert interpret(NORANGE, "Hb 11.2 g/dL ref 12-16").status == "low"
    assert interpret(NORANGE, "Hb 13 g/dL reference range: 12 to 16").status == "normal"
    assert interpret(NORANGE, "Hb ۱۷ g/dL (۱۲–۱۶)").status == "high"          # Persian digits, en dash


def test_typed_range_overrides_kb_range():
    r = interpret(LAB, "15 u/L (16-30)")        # KB range 10-20 would say normal
    assert r.status == "low" and r.ref_source == "typed with the value"


def test_falls_back_to_kb_range_then_indeterminate():
    r = interpret(LAB, "15 u/L")
    assert r.status == "normal" and r.ref_source == "labs.yaml"
    r = interpret(NORANGE, "Hb 11.2 g/dL")
    assert r.status == "indeterminate" and r.ref_source is None and "never interpreted as normal" in r.reason


def test_typed_range_without_unit_is_still_indeterminate():
    assert interpret(NORANGE, "Hb 11.2 (12-16)").status == "indeterminate"


def test_typed_range_converted_with_the_value():
    r = interpret(LAB, "0.015 k/L (0.016-0.030)")
    assert r.status == "low" and abs(r.ref_low - 16) < 1e-9
