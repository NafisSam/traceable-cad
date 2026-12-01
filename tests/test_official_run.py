"""Integration: the real (draft) KB + the official vignette, mock extractor, replay determinism,
and a guard that the official case's answers are not hard-coded in the engine."""
import json
from pathlib import Path

import yaml

from cad.config import load_config
from cad.kb import load_kb
from cad.llm.mock import MockExtractor
from cad.report import render
from cad.session import ReplayAnswers, ScriptedAnswers, run_session
from conftest import ROOT

VIGNETTE = ROOT / "eval" / "vignettes" / "official_case.yaml"


def _run(tmp_path):
    kb = load_kb(ROOT / "kb", lenient=True)
    cfg = load_config()
    v = yaml.safe_load(VIGNETTE.read_text(encoding="utf-8"))
    run = run_session(kb, cfg, MockExtractor(kb), v["statement"],
                      ScriptedAnswers(v["answers"], v["default_answer"]), lang=v["lang"])
    out = render(kb, run, cfg, "mock", runs_dir=tmp_path / "runs", timestamp="t1")
    return kb, cfg, run, out


def test_official_case_full_run(tmp_path):
    kb, cfg, run, out = _run(tmp_path)
    assert 1 <= len(run.steps) <= 5
    assert run.stop_reason
    for f in ("report.html", "transcript.json", "manifest.json"):
        assert (out["dir"] / f).exists()
    m = json.loads((out["dir"] / "manifest.json").read_text(encoding="utf-8"))
    assert m["kb_hash"] == kb.kb_hash and m["stop_reason"] == run.stop_reason


def test_replay_is_deterministic(tmp_path):
    kb, cfg, run, out = _run(tmp_path)
    tr = json.loads((out["dir"] / "transcript.json").read_text(encoding="utf-8"))
    run2 = run_session(kb, cfg, None, tr["statement"], ReplayAnswers(tr["steps"]), lang=tr["lang"],
                       statement_extraction=tr["statement_extraction"])
    run2.extractor = tr["extractor"]
    out2 = render(kb, run2, cfg, "mock", runs_dir=tmp_path / "runs", timestamp="t2")
    assert out2["manifest"]["report_sha256"] == out["manifest"]["report_sha256"]


def test_official_answers_not_hard_coded_in_engine():
    v = yaml.safe_load(VIGNETTE.read_text(encoding="utf-8"))
    needles = [v["statement"]] + list(v["answers"].values())
    for p in (ROOT / "cad").rglob("*"):
        if p.is_file() and p.suffix in {".py", ".j2", ".yaml"}:
            text = p.read_text(encoding="utf-8")
            for n in needles:
                assert n not in text, f"official-case text found in {p}"
