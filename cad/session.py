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


def apply_extraction(store: FindingStore, res: ExtractionResult, origin: str, idx=None, action=None,
                     question=None, answer=None):
    for f in res.findings:
        store.update(Observation(
            f.id, f.state,
            value=(f.value if f.value is not None else None), subtype=f.subtype, certainty=f.certainty,
            span=f.span, origin=origin, action_idx=idx, action_id=action.id if action else None,
            question=question, answer=answer))


def _lab_extraction(kb: KB, action: Action, text: str) -> tuple[ExtractionResult, dict]:
    lab = kb.labs[action.lab_id]
    r = L.interpret(lab, text)
    fs = [ExtractedFinding(id=fid, state=st, span=text) for fid, st in r.findings]
    unmapped = [] if r.findings else [text]
    return ExtractionResult(findings=fs, unmapped=unmapped, extractor="lab-deterministic"), r.to_dict()



class Interview:
    """Step-wise session: `pending` holds the question to ask; call `submit(answer)` to move on.
    Used by run_session (terminal/replay) and by the HTTP API (one request per answer)."""

    def __init__(self, kb: KB, cfg: dict, extractor, statement: str, lang: Optional[str] = None,
                 statement_extraction: Optional[dict] = None):
        self.kb, self.cfg, self.extractor = kb, cfg, extractor
        self.engine = Engine(kb)
        self.store = FindingStore()
        lang = lang or detect_lang(statement)
        if statement_extraction is not None:
            sx = ExtractionResult.model_validate(statement_extraction)
        else:
            sx = extractor.extract(statement, lang)
        apply_extraction(self.store, sx, "statement")
        self.run = RunData(statement=statement, lang=lang, extractor=getattr(extractor, "name", "replay"),
                           statement_extraction=sx.model_dump(), store=self.store)
        self.asked: set[str] = set()
        self.idx = 0
        self.pending: Optional[tuple[int, Action, str, dict]] = None   # (idx, action, question, selection dict)
        self.done = False
        self._advance()

    def _advance(self):
        base = evaluate(self.kb, self.store, self.engine)
        sel = select(self.kb, self.engine, self.store, self.asked, self.idx, self.cfg, base)
        if sel.chosen is None:
            self.run.final_selection, self.run.stop_reason = sel, sel.stop_reason
            self.run.evaluation = base
            self.pending, self.done = None, True
            return
        self.idx += 1
        action = self.kb.actions[sel.chosen.action_id]
        self.asked.add(action.id)
        self.pending = (self.idx, action, tr(action.text, self.run.lang), sel.to_dict())

    def submit(self, text: str, stored: Optional[dict] = None):
        if self.pending is None:
            raise RuntimeError("interview is finished")
        idx, action, question, sel = self.pending
        lab_result = None
        if stored is not None:
            ex = ExtractionResult.model_validate(stored)
            lab_result = stored.get("_lab_result")
        elif action.type == "lab":
            ex, lab_result = _lab_extraction(self.kb, action, text)
        else:
            ex = self.extractor.extract(text, self.run.lang, action)
        origin = {"history": "answer", "exam": "exam", "lab": "lab"}[action.type]
        apply_extraction(self.store, ex, origin, idx, action, question, text)
        exd = ex.model_dump()
        if lab_result is not None:
            exd["_lab_result"] = lab_result
        self.run.steps.append(StepRecord(idx, action.id, action.type, question, text, exd, sel, lab_result))
        self._advance()


def run_session(kb: KB, cfg: dict, extractor, statement: str, answers: AnswerSource,
                lang: Optional[str] = None, statement_extraction: Optional[dict] = None) -> RunData:
    iv = Interview(kb, cfg, extractor, statement, lang, statement_extraction)
    while not iv.done:
        idx, action, question, _ = iv.pending
        text, stored = answers.answer(idx, action, question)
        iv.submit(text, stored)
    return iv.run