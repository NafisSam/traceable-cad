"""Deterministic lab interpretation. No LLM.

Rules: keep the raw value; never infer a missing unit; a value within `noise_band` (fraction of the limit)
of a reference limit is `indeterminate`; "on the list" != indicated (that is the selector's job).
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Optional

from .kb import Lab
from .textnorm import to_ascii_digits

_N = r"\d+(?:[.,]\d+)?"
# a reference range typed with the value: "(12-16)", "(12–16)", "ref 12-16", "ref: 12 to 16", "reference range 12-16",
# "range 12-16", "normal 12-16", "مرجع 12-16"
_TYPED_RANGE = re.compile(
    rf"(?:\(\s*(?:ref(?:erence)?(?:\s*range)?\s*:?\s*)?|\b(?:ref(?:erence)?(?:\s*range)?|range|normal|nl)\s*:?\s*|مرجع\s*:?\s*)"
    rf"(?P<low>{_N})\s*(?:-|–|—|to|تا)\s*(?P<high>{_N})\s*\)?", re.I)
_NUM_UNIT = re.compile(r"(?P<num>[-+]?\d+(?:[.,]\d+)?)\s*(?P<unit>[A-Za-zµμ/%\^0-9\.]+(?:/[A-Za-z0-9\.]+)?)?")


@dataclass
class LabResult:
    lab_id: str
    raw: str
    value: Optional[float] = None
    unit: Optional[str] = None
    value_in_unit: Optional[float] = None
    status: str = "indeterminate"        # low | normal | high | indeterminate
    reason: str = ""
    ref_low: Optional[float] = None
    ref_high: Optional[float] = None
    ref_source: Optional[str] = None     # "typed with the value" | "labs.yaml" | None
    findings: list[tuple[str, str]] = field(default_factory=list)   # (finding_id, present|absent)

    def to_dict(self):
        return asdict(self)


def _unit_key(u: str) -> str:
    return u.replace(" ", "").replace("μ", "u").replace("µ", "u").lower()


def parse_value(raw: str) -> tuple[Optional[float], Optional[str]]:
    m = _NUM_UNIT.search(to_ascii_digits(raw))
    if not m:
        return None, None
    num = float(m.group("num").replace(",", "."))
    unit = m.group("unit")
    return num, (unit.strip() if unit else None)


def parse_typed_range(raw: str) -> tuple[Optional[float], Optional[float], str]:
    """-> (low, high, text without the range). The range is in the unit typed with the value."""
    t = to_ascii_digits(raw)
    m = _TYPED_RANGE.search(t)
    if not m:
        return None, None, t
    low, high = (float(m.group(k).replace(",", ".")) for k in ("low", "high"))
    if low > high:
        return None, None, t
    return low, high, t[:m.start()] + " " + t[m.end():]


def interpret(lab: Lab, raw: str) -> LabResult:
    """Reference range: typed with the value (used first), else labs.yaml, else indeterminate."""
    res = LabResult(lab_id=lab.id, raw=raw)
    t_low, t_high, rest = parse_typed_range(raw)
    value, unit = parse_value(rest)
    res.value, res.unit = value, unit
    if value is None:
        res.reason = "no number found"
        return res
    if not unit:
        res.reason = "unit missing — never inferred"
        return res
    if _unit_key(unit) == _unit_key(lab.unit):
        v = value
    else:
        factor = next((f for u, f in lab.alt_units.items() if _unit_key(u) == _unit_key(unit)), None)
        if factor is None:
            res.reason = f"unit {unit!r} not convertible to {lab.unit!r}"
            return res
        v = value * float(factor)
    res.value_in_unit = v
    if t_low is not None:
        factor = v / value if value else 1.0                     # same conversion as the value
        low, high, res.ref_source = t_low * factor, t_high * factor, "typed with the value"
    else:
        low, high = lab.ref_range.get("low"), lab.ref_range.get("high")
        res.ref_source = "labs.yaml" if (low is not None or high is not None) else None
    res.ref_low, res.ref_high = low, high
    if low is None and high is None:
        res.status = "indeterminate"
        res.reason = "no reference range (none typed with the value, none in labs.yaml) — never interpreted as normal"
        return res
    band = lab.noise_band or 0.0
    for limit in (low, high):
        if limit is not None and abs(v - float(limit)) <= band * abs(float(limit)):
            res.status = "indeterminate"
            res.reason = f"{v:g} {lab.unit} within noise band ({band:.0%}) of limit {limit}"
            return res
    if low is not None and v < float(low):
        res.status = "low"
    elif high is not None and v > float(high):
        res.status = "high"
    else:
        res.status = "normal"
    res.reason = f"{v:g} {lab.unit} vs range {low:g}–{high:g} ({res.ref_source})" if (low is not None and high is not None) \
        else f"{v:g} {lab.unit} vs range {low}–{high} ({res.ref_source})"
    for y in lab.yields_findings:
        cond = y.if_.replace(" ", "")
        fires = (cond == "<low" and res.status == "low") or (cond == ">high" and res.status == "high")
        res.findings.append((y.finding, "present" if fires else "absent"))
    return res
