from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent

DEFAULTS = {
    "engine_version": "0.1.0", "max_actions": 5, "cost_cap_usd": 3.0, "max_total_tokens": 200000,
    "default_case": {"statement": "", "age": None, "sex": None, "lang": "auto"},
    "selector": {"mapping_confidence": {"history": 0.9, "exam": 1.0, "lab": 1.0},
                 "burden": {"low": 0.1, "medium": 0.3, "high": 0.6}, "lab_default_burden": "medium"},
    "llm": {"default_models": {"anthropic": "claude-haiku-5-5", "openrouter": None},
            "max_output_tokens": 1500, "timeout_s": 60, "prices_usd_per_mtok": {}},
}


def _merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in (b or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(path: str | Path | None = None) -> dict:
    p = Path(path) if path else REPO / "config.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    return _merge(DEFAULTS, data or {})
