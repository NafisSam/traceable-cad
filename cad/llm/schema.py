"""Closed extraction schema shared by the LLM extractor, the mock extractor and replay."""
from __future__ import annotations

from typing import Literal, Optional, Union

from pydantic import BaseModel, Field

from ..kb import KB, Action
from ..textnorm import contains


class ExtractedFinding(BaseModel):
    id: str
    state: Literal["present", "absent", "unknown"]
    value: Union[str, float, int, None] = None
    subtype: Optional[str] = None
    certainty: Literal["explicit", "uncertain"] = "explicit"
    span: str = ""
    gloss_en: Optional[str] = None      # optional English meaning of the verbatim span (display only)


class ExtractionResult(BaseModel):
    findings: list[ExtractedFinding] = Field(default_factory=list)
    unmapped: list[str] = Field(default_factory=list)
    extractor: str = "unknown"            # mock | llm:<model> | fallback | lab
    errors: list[str] = Field(default_factory=list)


DEMOGRAPHIC_IDS = ("D_AGE", "D_SEX")


def allowed_ids(kb: KB, action: Optional[Action] = None) -> list[str]:
    """Statement: every extractable finding. Answer to an action: only the findings that action updates
    (+ demographics) — a smaller prompt, and an answer cannot silently set unrelated findings."""
    if action is None:
        return [f.id for f in kb.extractable_findings()]
    ids = [u for u in action.updates if u in kb.findings]
    return ids + [d for d in DEMOGRAPHIC_IDS if d in kb.findings and d not in ids]


def json_schema(kb: KB, action: Optional[Action] = None) -> dict:
    ids = allowed_ids(kb, action)
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["findings", "unmapped"],
        "properties": {
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "state", "value", "subtype", "certainty", "span", "gloss_en"],
                    "properties": {
                        "id": {"type": "string", "enum": ids},
                        "state": {"type": "string", "enum": ["present", "absent", "unknown"]},
                        "value": {"type": ["string", "number", "null"]},
                        "subtype": {"type": ["string", "null"]},
                        "certainty": {"type": "string", "enum": ["explicit", "uncertain"]},
                        "span": {"type": "string"},
                        "gloss_en": {"type": ["string", "null"]},
                    },
                },
            },
            "unmapped": {"type": "array", "items": {"type": "string"}},
        },
    }


def check_against_kb(res: ExtractionResult, kb: KB, text: str, action: Optional[Action] = None) -> list[str]:
    """KB-level validation. Returns a list of problems (empty = OK)."""
    problems = []
    ids = set(allowed_ids(kb, action))
    for i, f in enumerate(res.findings):
        tag = f"findings[{i}] {f.id}"
        if f.id not in ids:
            problems.append(f"{tag}: id not in the closed vocabulary")
            continue
        fd = kb.findings[f.id]
        if f.state != "unknown" and not f.span.strip():
            problems.append(f"{tag}: span is required")
        elif f.span and not contains(text, f.span):
            problems.append(f"{tag}: span {f.span!r} is not verbatim in the input")
        if fd.value_type == "categorical" and f.state == "present":
            if f.value not in (fd.values or []):
                problems.append(f"{tag}: value {f.value!r} not in {fd.values}")
        if fd.value_type == "numeric" and f.state == "present":
            try:
                float(f.value)
            except (TypeError, ValueError):
                problems.append(f"{tag}: numeric value required")
        if f.subtype is not None and fd.subtype and f.subtype not in fd.subtype:
            problems.append(f"{tag}: subtype {f.subtype!r} not in {fd.subtype}")
    return problems
