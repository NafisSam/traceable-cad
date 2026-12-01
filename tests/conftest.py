"""Test fixtures. Fixture KBs use SYNTHETIC ids/text (F_T*, H_T*, S_T*) — they are test data, not medical content.
The only real ids used are F_ACTUAL_LOC / F_PRESYNCOPE for the Persian-negation example given in the task."""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BASE = {
    "sources": {"sources": [
        {"id": "S_T1", "citation": "Test source 1", "status": "verified_primary", "applies_when": "adults",
         "claims": [{"id": "C1", "text": "test claim one"}]},
        {"id": "S_TSCOPE", "citation": "Scoped test source", "status": "verified_primary",
         "applies_when": "only when F_T2 present", "claims": [{"id": "C1", "text": "scoped claim"}]},
        {"id": "S_TV", "citation": "Unverified", "status": "verified_primary", "applies_when": "x",
         "claims": [{"id": "C1", "text": "unverified claim", "status": "to_verify"}]},
    ]},
    "findings": {"findings": [
        {"id": "F_T1", "value_type": "boolean", "synonyms": {"en": ["alpha sign"], "fa": ["الف دارم"]}},
        {"id": "F_T2", "value_type": "boolean", "synonyms": {"en": ["beta sign"]}},
        {"id": "F_TNUM", "value_type": "numeric", "unit": "h"},
    ]},
    "hypotheses": {"hypotheses": [
        {"id": "H_T1", "display": {"en": "Test hyp 1", "fa": "فرضیه آزمایشی"}, "urgency": "routine",
         "base_tier": "x", "next_steps": ["P_T1"], "gate": "F_T1 = present", "prove": [{"how": "test", "source": "S_T1/C1"}]},
    ]},
    "actions": {"actions": [
        {"id": "A_T2", "type": "history", "text": {"en": "Beta?", "fa": "بتا؟"}, "eligible_when": "F_T2 = unknown",
         "updates": ["F_T2"], "burden": "low"},
    ]},
    "rules": {"rules": [
        {"id": "R_T1", "when": "F_T1 = present", "then": {"hypothesis": "H_T1", "delta": 1}, "source": "S_T1/C1"},
        {"id": "R_TSCOPED", "when": "F_T1 = present OR F_T2 = present", "then": {"hypothesis": "H_T1", "delta": 1},
         "source": "S_TSCOPE/C1"},
    ]},
    "plan": {"plan_steps": [
        {"id": "P_T1", "order": 4, "indication": "H_T1 in output", "do": "test step", "source": "S_T1/C1"},
    ]},
    "safety_net": {"safety_net": [
        {"id": "SN_T1", "trigger": "t", "instruction": {"en": "test advice", "fa": "توصیه آزمایشی"},
         "urgency": "routine", "source": "S_T1/C1"},
    ]},
    "labs": {"labs": []},
    "_draft_machine_conditions": {
        "applies_when": {"S_T1": {"expr": "TRUE"}, "S_TSCOPE": {"expr": "F_T2 = present"}, "S_TV": {"expr": "TRUE"}},
        "safety_net_show_when": {"SN_T1": {"expr": "H_T1 in output"}},
    },
}

CFG = {"max_actions": 5, "selector": {"mapping_confidence": {"history": 0.9, "exam": 1.0, "lab": 1.0},
                                      "burden": {"low": 0.1, "medium": 0.3, "high": 0.6}}}


def write_kb(path: Path, data: dict) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for name, content in data.items():
        (path / f"{name}.yaml").write_text(yaml.safe_dump(content, allow_unicode=True, sort_keys=False),
                                           encoding="utf-8")
    return path


@pytest.fixture
def base_kb_data():
    return copy.deepcopy(BASE)


@pytest.fixture
def make_kb(tmp_path):
    from cad.kb import load_kb

    def _make(data=None, **kw):
        d = copy.deepcopy(data if data is not None else BASE)
        return load_kb(write_kb(tmp_path / "kb", d), **kw)
    return _make


@pytest.fixture
def cfg():
    return copy.deepcopy(CFG)
