"""Rule-based extractor for tests and offline runs (`--mock-llm`).

It uses ONLY the KB vocabulary (findings.yaml synonyms + the draft categorical value map), a small
negation lexicon (fa / finglish / en) and yes / no / unsure / don't-know parsing for answers given in the
context of a question. It adds no medical knowledge. Anything it cannot map goes to `unmapped`.
"""
from __future__ import annotations

import re
from typing import Optional

from ..kb import KB, Action, Finding
from ..textnorm import find_all, has_persian, normalize, to_ascii_digits, tokens
from .schema import ExtractedFinding, ExtractionResult, allowed_ids

NEG_BEFORE = {"اصلا", "هیچ", "هیچوقت", "هرگز", "بدون", "نه",
              "not", "no", "never", "didn", "don", "without", "nor", "t",
              "aslan", "asan", "hich", "hichvaght", "bedoon"}
NEG_AFTER = {"نداشتم", "نداشت", "ندارم", "نبود", "نبودم", "نیست", "نیستم", "نشد", "نشدم", "نکردم",
             "نمیشد", "نمیشدم", "نمیکنم", "نه",
             "nadashtam", "nabood", "nabud", "nist", "nistam", "nashod", "nashodam", "nakardam"}

YES = {"بله", "اره", "اری", "بلی", "اوهوم", "بعله", "yes", "yeah", "yep", "yup", "y", "correct"}
YES_FINGLISH = {"bale", "are", "areh", "ari", "baleh"}
NO = {"نه", "خیر", "نخیر", "نچ", "no", "nope", "nah", "never"}
NO_FINGLISH = {"na", "nakheir", "kheir", "nakhir"}
UNSURE = ["مطمئن نیستم", "شاید", "فکر کنم", "not sure", "unsure", "maybe", "perhaps", "motmaen nistam",
          "shayad", "fekr konam"]
DONT_KNOW = ["نمیدونم", "نمیدانم", "یادم نیست", "خبر ندارم", "don't know", "dont know", "do not know",
             "don't remember", "dont remember", "no idea", "nemidoonam", "nemidunam", "nemidanam", "yadam nist"]

_CLAUSE_SPLIT = re.compile(r"[،,;؛!?؟\n]|\.(?!\d)|(?<!\d)\.|(?=\b(?:ولی|اما|فقط|but|only|vali|faghat)\b)")

COUNT_RE = re.compile(r"(?P<n>\d+)[\s‌]*(?P<u>بار|شب|دفعه|times?|nights?|episodes?|bar|shab|dafe)\b", re.I)
DURATION_RE = re.compile(r"(?P<n>\d+)[\s‌]*(?P<u>روز|هفته|ماه|days?|weeks?|months?|rooz|ruz|hafte|mah)\b", re.I)
DURATION_MULT = {"روز": 1, "day": 1, "days": 1, "rooz": 1, "ruz": 1, "هفته": 7, "week": 7, "weeks": 7,
                 "hafte": 7, "ماه": 30, "month": 30, "months": 30, "mah": 30}
AGE_RE = re.compile(r"(?P<n>\d{1,3})[\s‌-]*(?:years?[\s-]*old|year|yo\b|y/o|ساله|sale\b|saale\b)", re.I)
SEX_WORDS = {"female": {"زن", "خانم", "woman", "female", "girl", "دختر", "zan", "khanom"},
             "male": {"مرد", "اقا", "male", "boy", "پسر", "mard", "agha"}}
HOURS_RE = re.compile(r"(?P<n>\d+(?:[.,]\d+)?)")


def _neg_variants(syn: str) -> list[str]:
    toks = syn.split()
    if len(toks) < 2 or not has_persian(toks[-1]):
        return []
    last = toks[-1]
    if last.startswith("می"):
        neg = "نمی" + last[2:]
    elif last.startswith("ن"):
        return []
    else:
        neg = "ن" + last
    return [" ".join(toks[:-1] + [neg])]


def _clauses(text: str) -> list[tuple[int, int]]:
    out, start = [], 0
    for m in _CLAUSE_SPLIT.finditer(text):
        if m.start() > start:
            out.append((start, m.start()))
        start = m.end() if m.end() > m.start() else m.start()
    if start < len(text):
        out.append((start, len(text)))
    return [(a, b) for a, b in out if re.search(r"\w", text[a:b])]


class MockExtractor:
    name = "mock-rule-based"

    def __init__(self, kb: KB):
        self.kb = kb
        # (finding, value, synonym) ; categorical findings only through the draft value map
        self.lexicon: list[tuple[Finding, Optional[str], str]] = []
        for f in kb.extractable_findings():
            if f.value_type == "categorical":
                for val, syns in kb.categorical_synonyms.get(f.id, {}).items():
                    self.lexicon += [(f, val, s) for s in syns]
            elif f.value_type == "boolean":
                for syns in f.synonyms.values():
                    self.lexicon += [(f, None, s) for s in syns]
        self.lexicon.sort(key=lambda t: -len(t[2]))

    # ------------------------------------------------------------------ public
    def extract(self, text: str, lang: str = "en", action: Optional[Action] = None) -> ExtractionResult:
        found: dict[str, ExtractedFinding] = {}
        used_spans: list[tuple[int, int]] = []
        mapped_clauses: set[tuple[int, int]] = set()
        clauses = _clauses(text)

        if action is not None:
            self._answer(text, lang, action, found, clauses, mapped_clauses)

        for (a, b) in clauses:
            clause = text[a:b]
            for f, val, syn in self.lexicon:
                for variant, negated in [(v, True) for v in _neg_variants(syn)] + [(syn, False)]:
                    for (s, e) in find_all(clause, variant):
                        gs, ge = a + s, a + e
                        if any(not (ge <= us or gs >= ue) for us, ue in used_spans):
                            continue
                        neg = negated or self._negated(clause, s, e)
                        used_spans.append((gs, ge))
                        mapped_clauses.add((a, b))
                        if f.value_type == "categorical" and neg:
                            continue      # negated categorical value carries no positive information
                        found[f.id] = ExtractedFinding(
                            id=f.id, state="absent" if neg else "present",
                            value=val, certainty="explicit", span=text[gs:ge],
                            subtype=("unspecified" if (f.subtype and "unspecified" in f.subtype and not neg) else None))

        self._numeric_patterns(text, found, clauses, mapped_clauses)

        unmapped = [text[a:b].strip() for (a, b) in clauses if (a, b) not in mapped_clauses]
        if action is not None:
            # same closed vocabulary as the LLM path: an answer may only set what the action updates (+ demographics)
            allowed = set(allowed_ids(self.kb, action))
            unmapped += [f.span for f in found.values() if f.id not in allowed and f.span]
            found = {k: v for k, v in found.items() if k in allowed}
        return ExtractionResult(findings=list(found.values()), unmapped=unmapped, extractor=self.name)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _negated(clause: str, s: int, e: int) -> bool:
        before = tokens(clause[:s])[-3:]
        after = tokens(clause[e:])[:2]
        return bool(set(before) & NEG_BEFORE) or bool(set(after) & NEG_AFTER)

    def _numeric_patterns(self, text, found, clauses, mapped):
        t = to_ascii_digits(text)          # same length as text -> spans stay aligned

        def mark(s, e):
            for (a, b) in clauses:
                if a <= s < b:
                    mapped.add((a, b))

        def numeric_finding(unit):
            return next((f for f in self.kb.extractable_findings()
                         if f.value_type == "numeric" and f.unit == unit), None)

        if "F_EPISODE_COUNT" in self.kb.findings and "F_EPISODE_COUNT" not in found:
            m = COUNT_RE.search(t)
            if m:
                found["F_EPISODE_COUNT"] = ExtractedFinding(id="F_EPISODE_COUNT", state="present",
                                                            value=int(m.group("n")), span=text[m.start():m.end()])
                mark(m.start(), m.end())
        dur = numeric_finding("day")
        if dur and dur.id not in found:
            m = DURATION_RE.search(t)
            if m:
                mult = DURATION_MULT.get(normalize(m.group("u")).rstrip(), 1)
                found[dur.id] = ExtractedFinding(id=dur.id, state="present", value=int(m.group("n")) * mult,
                                                 span=text[m.start():m.end()])
                mark(m.start(), m.end())
        if "D_AGE" not in found:
            m = AGE_RE.search(t)
            if m:
                found["D_AGE"] = ExtractedFinding(id="D_AGE", state="present", value=int(m.group("n")),
                                                  span=text[m.start():m.end()])
                mark(m.start(), m.end())
        if "D_SEX" not in found:
            for m in re.finditer(r"\w+", text):
                w = normalize(m.group())
                sex = next((k for k, ws in SEX_WORDS.items() if w in ws), None)
                if sex:
                    found["D_SEX"] = ExtractedFinding(id="D_SEX", state="present", value=sex, span=m.group())
                    mark(m.start(), m.end())
                    break

    def _answer(self, text, lang, action, found, clauses, mapped):
        """Interpret a judge answer in the context of the question that was asked."""
        norm = normalize(text)
        first = clauses[0] if clauses else (0, len(text))
        first_toks = set(tokens(text[first[0]:first[1]]))
        finglish = lang == "fa" and not has_persian(text)
        yes = YES | (YES_FINGLISH if finglish else set())
        no = NO | (NO_FINGLISH if finglish else set())

        def phrase_in(lst):
            for p in lst:
                spans = find_all(text, p)
                if spans:
                    return text[spans[0][0]:spans[0][1]]
            return None

        def word_span(words):
            for m in re.finditer(r"\w+", text[first[0]:first[1]]):
                if normalize(m.group()) in words:
                    return m.group()
            return None

        verdict, span = None, None
        if (sp := phrase_in(DONT_KNOW)):
            verdict, span = "unknown", sp
        elif (sp := phrase_in(UNSURE)):
            verdict, span = "unsure", sp
        elif first_toks & no:
            verdict, span = "no", word_span(no)
        elif first_toks & yes:
            verdict, span = "yes", word_span(yes)

        if verdict:
            mapped.add(first)

        numbers = [m for m in HOURS_RE.finditer(to_ascii_digits(text))]
        num_i = 0
        for fid in action.updates:
            f = self.kb.findings.get(fid)
            if f is None:
                continue
            if f.value_type == "boolean" and verdict:
                if verdict == "unknown":
                    found[fid] = ExtractedFinding(id=fid, state="unknown", span=span or "")
                elif verdict == "unsure":
                    found[fid] = ExtractedFinding(id=fid, state="present", certainty="uncertain", span=span)
                else:
                    found[fid] = ExtractedFinding(id=fid, state="present" if verdict == "yes" else "absent",
                                                  span=span)
            elif f.value_type == "categorical":
                categories = {
                    "low": {"low", "پایین", "کم"},
                    "normal": {"normal", "طبیعی", "نرمال"},
                    "high": {"high", "بالا", "زیاد"},
                }
                values = [(value, word_span(categories.get(value, {value}))) for value in f.values or []]
                matches = [(value, word) for value, word in values if word and value != "unknown"]
                if verdict in ("unknown", "unsure"):
                    found[fid] = ExtractedFinding(id=fid, state="unknown", span=span or "")
                elif len(matches) == 1:
                    value, word = matches[0]
                    found[fid] = ExtractedFinding(id=fid, state="present", value=value, span=word)
                    mapped.add(first)
            elif f.value_type == "numeric" and num_i < len(numbers) and verdict != "unknown":
                m = numbers[num_i]
                num_i += 1
                val = float(m.group("n").replace(",", "."))
                found[fid] = ExtractedFinding(id=fid, state="present", value=int(val) if val.is_integer() else val,
                                              span=text[m.start():m.end()])
                for (a, b) in clauses:
                    if a <= m.start() < b:
                        mapped.add((a, b))
