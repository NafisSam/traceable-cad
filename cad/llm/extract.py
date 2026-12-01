"""The ONLY LLM call in the system: text -> closed-vocabulary findings.

Input: text + current question context + allowed finding ids/values.
Output: JSON (enum-restricted ids, state, certainty, verbatim span) + `unmapped` phrases.
Validated with pydantic and against the KB; one retry with the validation error; then fallback to `unmapped`.
"""
from __future__ import annotations

import json
from typing import Optional

from pydantic import ValidationError

from ..kb import KB, Action
from .provider import CostCapExceeded, LLMClient, ProviderError
from .schema import ExtractedFinding, ExtractionResult, allowed_ids, check_against_kb, json_schema

SYSTEM = """You are a clinical information EXTRACTOR. You do not diagnose, advise or ask questions.
Map the patient's words onto the closed list of finding ids you are given. Rules:
1. Use ONLY ids from the allowed list. Anything else goes to `unmapped` (verbatim phrase).
2. state: present | absent | unknown. `absent` ONLY when the text explicitly denies it. If a finding is not
   mentioned, do NOT output it at all (never infer absent from silence).
3. certainty: "uncertain" when the patient hedges ("not sure", "maybe", "مطمئن نیستم", "شاید").
4. span: copy the exact characters from the input text (verbatim, same script). No translation, no paraphrase.
5. "Felt like I was going to faint" is NOT a loss of consciousness. Keep near-fainting and actual fainting separate.
6. If a question is given, interpret short answers ("yes", "no", "بله", "نه", "نمی‌دونم") as answers to THAT
   question, for the finding(s) the question updates. "Don't know" -> state unknown.
7. Categorical findings: value must be one of the listed values. Numeric findings: value is a number in the
   finding's unit. Otherwise value is null.
8. Never collapse subtypes; use a listed subtype or null.
9. gloss_en: a short English meaning of the span when the span is not English, else null. It is for display
   only; the span itself must stay verbatim in the original script.

Examples
Input: "اصلاً بیهوش نشدم، فقط حس می‌کردم غش می‌کنم"
Output: {"findings": [
  {"id": "F_ACTUAL_LOC", "state": "absent", "value": null, "subtype": null, "certainty": "explicit", "span": "اصلاً بیهوش نشدم", "gloss_en": "I did not pass out at all"},
  {"id": "F_PRESYNCOPE", "state": "present", "value": null, "subtype": null, "certainty": "explicit", "span": "حس می‌کردم غش می‌کنم", "gloss_en": "I felt I was going to faint"}],
 "unmapped": []}

Question: "Did you actually lose consciousness, even briefly, or only feel that you were about to?"
Input: "not sure, maybe for a second"
Output: {"findings": [
  {"id": "F_ACTUAL_LOC", "state": "present", "value": null, "subtype": null, "certainty": "uncertain", "span": "not sure, maybe for a second", "gloss_en": null}],
 "unmapped": []}
"""


def vocabulary_block(kb: KB, action: Optional[Action]) -> str:
    lines = []
    for fid in allowed_ids(kb, action):
        f = kb.findings[fid]
        d = {"id": f.id, "type": f.value_type}
        if f.values:
            d["values"] = f.values
        if f.unit:
            d["unit"] = f.unit
        if f.subtype:
            d["subtypes"] = f.subtype
        syns = [s for lst in f.synonyms.values() for s in lst]
        if syns:
            d["examples"] = syns
        if fid in kb.categorical_synonyms:
            d["value_examples"] = kb.categorical_synonyms[fid]
        lines.append(json.dumps(d, ensure_ascii=False))
    return "\n".join(lines)


def build_user_message(kb: KB, text: str, lang: str, action: Optional[Action]) -> str:
    parts = ["Allowed findings (one JSON per line):", vocabulary_block(kb, action), ""]
    if action is not None:
        parts += [f"Question asked (action {action.id}): {action.text.get(lang) or action.text.get('en')}",
                  f"This question updates: {', '.join(action.updates)}", ""]
    parts += ["Input text:", text]
    return "\n".join(parts)


class LLMExtractor:
    def __init__(self, client: LLMClient, kb: KB):
        self.client, self.kb = client, kb
        self.name = f"llm:{client.model_id}"
        self.calls: list[dict] = []          # prompt size per call (logged in steps.jsonl)

    def extract(self, text: str, lang: str = "en", action: Optional[Action] = None) -> ExtractionResult:
        schema = json_schema(self.kb, action)
        user = build_user_message(self.kb, text, lang, action)
        self.calls.append({"prompt_chars": len(SYSTEM) + len(user), "schema_chars": len(json.dumps(schema)),
                           "allowed_ids": len(allowed_ids(self.kb, action)), "action": action.id if action else None})
        errors: list[str] = []
        last: Optional[ExtractionResult] = None
        for attempt in range(2):
            msg = user if attempt == 0 else (
                user + "\n\nYour previous output failed validation:\n- " + "\n- ".join(errors[-1:])
                + "\nReturn a corrected JSON object.")
            try:
                raw = self.client.structured(SYSTEM, msg, schema)
            except CostCapExceeded:
                raise
            except ProviderError as e:
                errors.append(f"provider: {e}")
                continue
            try:
                res = ExtractionResult(findings=[ExtractedFinding.model_validate(f) for f in raw.get("findings", [])],
                                       unmapped=[str(u) for u in raw.get("unmapped", [])], extractor=self.name)
            except (ValidationError, AttributeError, TypeError) as e:
                errors.append(f"schema: {e}")
                continue
            problems = check_against_kb(res, self.kb, text, action)
            last = res
            if not problems:
                res.errors = errors
                return res
            errors.append("; ".join(problems))
        # fallback: keep only items that pass, everything else -> unmapped
        if last is not None:
            good, bad = [], []
            for f in last.findings:
                tmp = ExtractionResult(findings=[f])
                (bad if check_against_kb(tmp, self.kb, text, action) else good).append(f)
            return ExtractionResult(findings=good, unmapped=last.unmapped + [b.span or b.id for b in bad],
                                    extractor=self.name + "+partial-fallback", errors=errors)
        return ExtractionResult(findings=[], unmapped=[text], extractor="fallback", errors=errors)
