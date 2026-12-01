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
