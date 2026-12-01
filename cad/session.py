"""One run: statement -> up to N actions -> final evaluation. Answer sources: interactive, scripted, replay."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol

from . import labs as L
from .engine import Engine
from .i18n import LABELS, detect_lang, tr
from .kb import KB, Action
from .llm.schema import ExtractedFinding, ExtractionResult
from .pipeline import Evaluation, evaluate
from .select import Selection, select
from .state import FindingStore, Observation
from .steplog import StepLog, log_evaluation, meter_snapshot, usage_delta
from .textnorm import normalize


class ReplayDiverged(RuntimeError):
    pass


class AnswerSource(Protocol):
    def answer(self, idx: int, action: Action, question: str) -> tuple[str, Optional[dict]]: ...


class InteractiveAnswers:
    def __init__(self, lang: str, input_fn=input):
        self.lang, self.input_fn = lang, input_fn

    def answer(self, idx, action, question):
        L_ = LABELS[self.lang]
        print(f"\n[{L_['ask_prefix']} {idx}/{action.type}] {question}")
        return self.input_fn(L_["your_answer"]).strip(), None


class ScriptedAnswers:
    """Judge answers from a vignette file: {action_id: answer}; unasked keys are ignored."""

    def __init__(self, answers: dict, default: str):
        self.answers, self.default = answers or {}, default

    def answer(self, idx, action, question):
        a = self.answers.get(action.id, self.default)
        print(f"\n[Q{idx}] {question}\n  -> {a}")
        return a, None


class ReplayAnswers:
    def __init__(self, steps: list[dict]):
        self.steps = steps

    def answer(self, idx, action, question):
        if idx > len(self.steps):
            raise ReplayDiverged(f"replay: engine selected {action.id} at step {idx}, transcript has no such step")
        st = self.steps[idx - 1]
        if st["action_id"] != action.id:
            raise ReplayDiverged(f"replay: engine selected {action.id} at step {idx}, transcript has "
                                 f"{st['action_id']} (KB or engine changed)")
        return st["answer"], st["extraction"]


@dataclass
class StepRecord:
    idx: int
    action_id: str
    type: str
    question: str
    answer: str
    extraction: dict
    selection: dict
    lab_result: Optional[dict] = None


@dataclass
class RunData:
    statement: str
    lang: str
    extractor: str
    statement_extraction: dict
    store: FindingStore
    steps: list[StepRecord] = field(default_factory=list)
    final_selection: Optional[Selection] = None
    stop_reason: str = ""
    evaluation: Optional[Evaluation] = None
    intake: dict = field(default_factory=dict)
    steplog: StepLog = field(default_factory=StepLog)


def apply_extraction(store: FindingStore, res: ExtractionResult, origin: str, idx=None, action=None,
                     question=None, answer=None):
    for f in res.findings:
        store.update(Observation(
            f.id, f.state,
            value=(f.value if f.value is not None else None), subtype=f.subtype, certainty=f.certainty,
            span=f.span, origin=origin, action_idx=idx, action_id=action.id if action else None,
            question=question, answer=answer, gloss_en=getattr(f, "gloss_en", None)))


SEXES = ("female", "male", "other")


def normalize_intake(intake: Optional[dict]) -> dict:
    """{age:int|None, sex:female|male|other|None}; invalid values raise ValueError."""
    intake = intake or {}
    out = {}
    age = intake.get("age")
    if age not in (None, ""):
        age = int(age)
        if not 0 <= age <= 120:
            raise ValueError(f"age out of range: {age}")
        out["age"] = age
    sex = intake.get("sex")
    if sex not in (None, ""):
        sex = str(sex).strip().lower()
        if sex not in SEXES:
            raise ValueError(f"sex must be one of {SEXES}")
        out["sex"] = sex
    return out


def apply_intake(store: FindingStore, intake: dict):
    """Intake demographics (form / CLI prompt). They override what the extractor prefilled; origin `intake`."""
    if "age" in intake:
        store.update(Observation("D_AGE", "present", value=intake["age"], span=f"age={intake['age']} (intake)",
                                 origin="intake"))
    if "sex" in intake:
        store.update(Observation("D_SEX", "present", value=intake["sex"], span=f"sex={intake['sex']} (intake)",
                                 origin="intake"))


def prefill_intake(extraction: ExtractionResult | dict) -> dict:
    """What the extractor found for D_AGE / D_SEX in the statement (for the intake form)."""
    if isinstance(extraction, dict):
        extraction = ExtractionResult.model_validate(extraction)
    out = {}
    for f in extraction.findings:
        if f.id == "D_AGE" and f.state == "present" and f.value is not None:
            try:
                out["age"] = int(float(f.value))
            except (TypeError, ValueError):
                pass
        if f.id == "D_SEX" and f.state == "present" and f.value in SEXES:
            out["sex"] = f.value
    return out


def _lab_extraction(kb: KB, action: Action, text: str) -> tuple[ExtractionResult, dict]:
    lab = kb.labs[action.lab_id]
    r = L.interpret(lab, text)
    fs = [ExtractedFinding(id=fid, state=st, span=text) for fid, st in r.findings]
    if lab.outcome_finding:
        status_known = r.status in {"low", "normal", "high"}
        fs.append(ExtractedFinding(id=lab.outcome_finding, state="present" if status_known else "unknown",
                                   value=r.status if status_known else None, span=text))
    unmapped = [] if fs else [text]
    return ExtractionResult(findings=fs, unmapped=unmapped, extractor="lab-deterministic"), r.to_dict()



class Interview:
    """Step-wise session: `pending` holds the question to ask; call `submit(answer)` to move on.
    Used by run_session (terminal/replay) and by the HTTP API (one request per answer)."""

    def __init__(self, kb: KB, cfg: dict, extractor, statement: str, lang: Optional[str] = None,
                 statement_extraction: Optional[dict] = None, intake: Optional[dict] = None):
        self.kb, self.cfg, self.extractor = kb, cfg, extractor
        self.engine = Engine(kb)
        self.store = FindingStore()
        log = StepLog()
        log.add("kb_load", input=kb.kb_hash, output=f"kb {kb.kb_hash[:12]}: {len(kb.findings)} findings, "
                f"{len(kb.hypotheses)} hypotheses, {len(kb.actions)} actions, {len(kb.rules)} rules")
        given = lang
        lang = lang or detect_lang(statement)
        log.add("lang_detect", input=statement, output=f"{lang} ({'given' if given else 'detected'})")
        log.add("normalize", input=statement, output=f"{len(normalize(statement))} chars normalised (matching only; "
                "the extractor receives the ORIGINAL text, spans stay verbatim)")
        sx = self._extract(log, statement, lang, None, statement_extraction)
        apply_extraction(self.store, sx, "statement")
        log.add("store_update", input=[f.id for f in sx.findings],
                output=f"{len(self.store.current)} current finding(s), {len(self.store.rejected)} rejected")
        intake = normalize_intake(intake)
        apply_intake(self.store, intake)
        log.add("intake", input=intake, output=f"intake {intake} (origin intake; not one of the actions)")
        self.run = RunData(statement=statement, lang=lang, extractor=getattr(extractor, "name", "replay"),
                           statement_extraction=sx.model_dump(), store=self.store, intake=intake, steplog=log)
        self.asked: set[str] = set()
        self.idx = 0
        self.pending: Optional[tuple[int, Action, str, dict]] = None   # (idx, action, question, selection dict)
        self.done = False
        self._advance()

    def _extract(self, log: StepLog, text: str, lang: str, action, stored: Optional[dict]):
        """extract -> validate, logged. stored = replayed extraction (no extractor call)."""
        if stored is not None:
            ex = ExtractionResult.model_validate(stored)
            log.add("extract", kind="replay", input=text, output=f"{len(ex.findings)} finding(s) from transcript")
        else:
            before = meter_snapshot(self.extractor)
            with log.timer() as t:
                ex = self.extractor.extract(text, lang, action)
            tokens, cost = usage_delta(before, meter_snapshot(self.extractor))
            llm = str(getattr(self.extractor, "name", "")).startswith("llm")
            call = (getattr(self.extractor, "calls", None) or [{}])[-1] if llm else {}
            log.add("extract", kind="llm" if llm else "code", input=text,
                    output=f"{len(ex.findings)} finding(s), {len(ex.unmapped)} unmapped "
                           f"[{', '.join(f'{f.id}={f.state}' for f in ex.findings)}]",
                    tokens=tokens, cost_usd=cost, ms=t["ms"], extractor=getattr(self.extractor, "name", None),
                    prompt_chars=call.get("prompt_chars"), allowed_ids=call.get("allowed_ids"))
        log.add("validate", input=ex.model_dump(),
                output=("ok" if not ex.errors else f"{len(ex.errors)} validation error(s), retried/fell back: "
                        + "; ".join(ex.errors)[:200]) + f" (extractor={ex.extractor})")
        return ex

    def _advance(self):
        log = self.run.steplog
        with log.timer() as t:
            base = evaluate(self.kb, self.store, self.engine)
        log_evaluation(log, base, t["ms"])
        with log.timer() as t:
            sel = select(self.kb, self.engine, self.store, self.asked, self.idx, self.cfg, base)
        chosen = sel.chosen.action_id if sel.chosen else None
        log.add("select", input=sorted(self.asked), ms=t["ms"], chosen=chosen,
                output=f"{chosen} [{sel.phase}] {sel.phase_reason}" if chosen else sel.stop_reason,
                phase=sel.phase, strategy_name=sel.phases[sel.phase]["name"] if sel.phase else None,
                phase_reason=sel.phase_reason, phases=sel.phases, top3=sel.top3,
                rejected=[c.action_id for c in sel.rejected], stop_reason=sel.stop_reason)
        if sel.chosen is None:
            self.run.final_selection, self.run.stop_reason = sel, sel.stop_reason
            self.run.evaluation = base
            log.add("stop", output=sel.stop_reason)
            self.pending, self.done = None, True
            return
        self.idx += 1
        action = self.kb.actions[sel.chosen.action_id]
        self.asked.add(action.id)
        self.pending = (self.idx, action, tr(action.text, self.run.lang), sel.to_dict())
        log.add("ask", input=action.id, output=f"Q{self.idx} {action.id}: {self.pending[2]}")

    def submit(self, text: str, stored: Optional[dict] = None):
        if self.pending is None:
            raise RuntimeError("interview is finished")
        idx, action, question, sel = self.pending
        lab_result = None
        log = self.run.steplog
        if stored is not None:
            ex = self._extract(log, text, self.run.lang, action, stored)
            lab_result = stored.get("_lab_result")
        elif action.type == "lab":
            ex, lab_result = _lab_extraction(self.kb, action, text)
            log.add("extract", kind="code", input=text, output=f"lab {action.lab_id}: {lab_result.get('status')} "
                    f"({lab_result.get('reason')})")
        else:
            ex = self._extract(log, text, self.run.lang, action, None)
        origin = {"history": "answer", "exam": "exam", "lab": "lab"}[action.type]
        apply_extraction(self.store, ex, origin, idx, action, question, text)
        log.add("store_update", input=[f.id for f in ex.findings],
                output=f"Q{idx}: " + ", ".join(f"{f.id}={f.state}" for f in ex.findings) or f"Q{idx}: no finding")
        exd = ex.model_dump()
        if lab_result is not None:
            exd["_lab_result"] = lab_result
        self.run.steps.append(StepRecord(idx, action.id, action.type, question, text, exd, sel, lab_result))
        self._advance()


def run_session(kb: KB, cfg: dict, extractor, statement: str, answers: AnswerSource,
                lang: Optional[str] = None, statement_extraction: Optional[dict] = None,
                intake: Optional[dict] = None) -> RunData:
    iv = Interview(kb, cfg, extractor, statement, lang, statement_extraction, intake)
    while not iv.done:
        idx, action, question, _ = iv.pending
        text, stored = answers.answer(idx, action, question)
        iv.submit(text, stored)
    return iv.run