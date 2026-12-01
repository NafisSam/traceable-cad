"""Phase 3: steps.jsonl, gloss_en, allowed_ids per action, prompt-size logging (no network: fake LLM client)."""
import json

from cad.config import load_config
from cad.kb import load_kb
from cad.llm.extract import LLMExtractor, build_user_message
from cad.llm.mock import MockExtractor
from cad.llm.provider import CostMeter
from cad.llm.schema import allowed_ids, json_schema
from cad.report import render
from cad.session import Interview, ScriptedAnswers, run_session
from conftest import ROOT

REQUIRED_STEPS = {"kb_load", "lang_detect", "normalize", "extract", "validate", "store_update", "intake",
                  "safety_rules", "applicability", "scoring", "gates", "plan", "select", "ask", "stop", "audit",
                  "render"}


def test_steps_jsonl_has_one_line_per_pipeline_step(tmp_path):
    kb = load_kb(ROOT / "kb")
    cfg = load_config()
    run = run_session(kb, cfg, MockExtractor(kb), "نصف شب از خواب پریدم", ScriptedAnswers({}, "نمی‌دونم"),
                      lang="fa", intake={"age": 30, "sex": "female"})
    out = render(kb, run, cfg, "mock", runs_dir=tmp_path / "runs", timestamp="t")
    rows = [json.loads(l) for l in (out["dir"] / "steps.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["seq"] for r in rows] == list(range(1, len(rows) + 1))
    assert REQUIRED_STEPS <= {r["step"] for r in rows}
    for r in rows:
        assert {"seq", "step", "kind", "input", "output", "rule_ids", "tokens", "cost_usd", "ms"} <= set(r)
        assert r["kind"] in ("code", "llm", "replay")
    assert sum(r["step"] == "ask" for r in rows) == len(run.steps)
    assert rows[-1]["step"] == "render"
    assert any(r["step"] == "gates" for r in rows)


def test_allowed_ids_statement_vs_answer():
    kb = load_kb(ROOT / "kb")
    all_ids = allowed_ids(kb)
    assert "F_DREAD" in all_ids and len(all_ids) > 20
    a = kb.actions["A_H_RELIEF_EATING"]
    assert allowed_ids(kb, a) == ["F_RELIEF_AFTER_EATING", "D_AGE", "D_SEX"]
    assert json_schema(kb, a)["properties"]["findings"]["items"]["properties"]["id"]["enum"] == allowed_ids(kb, a)
    assert len(build_user_message(kb, "بله", "fa", a)) < len(build_user_message(kb, "بله", "fa", None)) / 3


def test_mock_answer_cannot_set_unrelated_findings():
    kb = load_kb(ROOT / "kb")
    ex = MockExtractor(kb).extract("بله، و دلهره هم داشتم", "fa", kb.actions["A_H_RELIEF_EATING"])
    assert {f.id for f in ex.findings} == {"F_RELIEF_AFTER_EATING"}
    assert "دلهره" in " ".join(ex.unmapped)


class FakeClient:
    """Returns a canned tool output; counts tokens like the real meter. No network."""

    def __init__(self, kb, meter):
        self.kb, self.meter, self.model_id = kb, meter, "fake:model"
        self.prompts = []

    def structured(self, system, user, schema, name="record_findings"):
        self.prompts.append(user)
        self.meter.check(len(user) // 3, 100)
        self.meter.add(len(user) // 3, 50)
        if "Question asked" in user:
            return {"findings": [{"id": "F_RELIEF_AFTER_EATING", "state": "present", "value": None, "subtype": None,
                                  "certainty": "explicit", "span": "بله", "gloss_en": "yes"}], "unmapped": []}
        return {"findings": [{"id": "F_EPISODE_TIMING", "state": "present", "value": "wakes_from_sleep",
                              "subtype": None, "certainty": "explicit", "span": "نصف شب", "gloss_en": "midnight"}],
                "unmapped": []}


def test_gloss_and_prompt_size_and_tokens_are_logged(tmp_path):
    kb = load_kb(ROOT / "kb")
    cfg = load_config()
    meter = CostMeter("claude-haiku-5-5", cfg["llm"]["prices_usd_per_mtok"], 3.0, False, max_total_tokens=200000)
    ext = LLMExtractor(FakeClient(kb, meter), kb)
    iv = Interview(kb, cfg, ext, "نصف شب از خواب پریدم", "fa", intake={"age": 30, "sex": "female"})
    assert iv.store.get("F_EPISODE_TIMING").gloss_en == "midnight"
    while not iv.done:
        iv.submit("بله")
    rows = iv.run.steplog.rows
    llm = [r for r in rows if r["step"] == "extract" and r["kind"] == "llm"]
    assert llm and all(r["prompt_chars"] and r["tokens"]["input"] > 0 and r["cost_usd"] is not None for r in llm)
    statement_call, answer_call = ext.calls[0], ext.calls[1]
    assert answer_call["allowed_ids"] < statement_call["allowed_ids"]
    assert answer_call["prompt_chars"] < statement_call["prompt_chars"]
    out = render(kb, iv.run, cfg, "fake", meter.usage.to_dict(), runs_dir=tmp_path / "runs", timestamp="t")
    html = (out["dir"] / "report.html").read_text(encoding="utf-8")
    assert "= midnight" in html
