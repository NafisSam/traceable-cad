"""HTTP API (FastAPI). One request per judge answer; same engine as the terminal CLI.

    python -m cad.api --mock-llm --kb-lenient          # http://127.0.0.1:8000/docs

POST /sessions                 {statement, lang?}  -> session id + first question (or final result)
POST /sessions/{id}/answer     {answer}            -> next question, or the final result when it stops
GET  /sessions/{id}            current state (question or result)
GET  /sessions/{id}/report     the HTML report (once finished)
GET  /health, GET /kb          liveness, KB summary (hash, counts, warnings)
Sessions live in memory (single process). The server never prompts for keys: LLM settings come from `.env`.
"""
from __future__ import annotations

import argparse
import uuid
from pathlib import Path
from typing import Callable, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .audit import audit
from .config import REPO, load_config
from .kb import KB, KBError, load_kb
from .llm.extract import LLMExtractor
from .llm.mock import MockExtractor
from .llm.provider import CostCapExceeded, CostMeter, LLMClient, ProviderError, read_env
from .report import render
from .session import Interview


class NewSession(BaseModel):
    statement: str
    lang: Optional[str] = None          # fa | en (auto-detected when omitted)


class Answer(BaseModel):
    answer: str


def _line(l) -> dict:
    return l.to_dict()


def create_app(kb: KB, cfg: dict, extractor_factory: Callable[[], tuple], runs_dir: str | Path = "runs") -> FastAPI:
    """extractor_factory() -> (extractor, model_id, meter_or_None); called once per session."""
    app = FastAPI(title="traceable-cad", version=cfg.get("engine_version", "0.1.0"))
    sessions: dict[str, dict] = {}

    def view(sid: str) -> dict:
        s = sessions[sid]
        iv: Interview = s["iv"]
        out = {"session_id": sid, "lang": iv.run.lang, "actions_used": len(iv.run.steps),
               "max_actions": cfg.get("max_actions", 5), "done": iv.done}
        if not iv.done:
            idx, action, question, sel = iv.pending
            out["question"] = {"index": idx, "action_id": action.id, "type": action.type, "text": question,
                               "selection": sel}
            return out
        if "result" not in s:
            usage = s["meter"].usage.to_dict() if s["meter"] else None
            rendered = render(kb, iv.run, cfg, s["model_id"], usage, runs_dir=runs_dir)
            ctx = rendered["context"]
            kept, dropped = audit(iv.run.evaluation.all_lines())
            s["result"] = {
                "stop_reason": iv.run.stop_reason,
                "ddx": [{"line": _line(d["line"]), "for": [_line(x) for x in d["for"]],
                         "against": [_line(x) for x in d["against"]]} for d in ctx["ddx"]],
                "pathways": [_line(l) for l in ctx["pathways"]],
                "plan": [_line(l) for l in ctx["plan"]],
                "safety_net": [_line(l) for l in ctx["safety_net"]],
                "dropped": [_line(l) for l in dropped],
                "ledger": ctx["ledger"],
                "manifest": ctx["manifest"],
                "run_dir": str(rendered["dir"]),
            }
            s["report_path"] = Path(rendered["dir"]) / "report.html"
        out["result"] = s["result"]
        return out

    def get(sid: str) -> dict:
        if sid not in sessions:
            raise HTTPException(404, "unknown session")
        return sessions[sid]

    @app.get("/health")
    def health():
        return {"status": "ok", "kb_hash": kb.kb_hash, "engine_version": cfg.get("engine_version")}

    @app.get("/kb")
    def kb_summary():
        return {"kb_hash": kb.kb_hash, "findings": len(kb.findings), "hypotheses": len(kb.hypotheses),
                "actions": len(kb.actions), "rules": len(kb.rules), "plan_steps": len(kb.plan_steps),
                "safety_net": len(kb.safety_net), "warnings": kb.warnings}

    @app.post("/sessions")
    def new_session(body: NewSession):
        if not body.statement.strip():
            raise HTTPException(422, "statement is empty")
        if body.lang not in (None, "fa", "en"):
            raise HTTPException(422, "lang must be fa or en")
        try:
            extractor, model_id, meter = extractor_factory()
            iv = Interview(kb, cfg, extractor, body.statement, body.lang)
        except (ProviderError, CostCapExceeded) as e:
            raise HTTPException(502, str(e))
        sid = uuid.uuid4().hex[:12]
        sessions[sid] = {"iv": iv, "model_id": model_id, "meter": meter}
        return view(sid)

    @app.post("/sessions/{sid}/answer")
    def answer(sid: str, body: Answer):
        s = get(sid)
        if s["iv"].done:
            raise HTTPException(409, "session already finished")
        try:
            s["iv"].submit(body.answer)
        except (ProviderError, CostCapExceeded) as e:
            raise HTTPException(502, str(e))
        return view(sid)

    @app.get("/sessions/{sid}")
    def state(sid: str):
        get(sid)
        return view(sid)

    @app.get("/sessions/{sid}/report", response_class=HTMLResponse)
    def report(sid: str):
        s = get(sid)
        if not s["iv"].done:
            raise HTTPException(409, "session not finished")
        view(sid)
        return HTMLResponse(Path(s["report_path"]).read_text(encoding="utf-8"))

    return app


def make_extractor_factory(kb: KB, cfg: dict, mock: bool, env_file: Path, allow_unpriced: bool):
    if mock:
        return lambda: (MockExtractor(kb), "mock-rule-based", None)
    llm = cfg["llm"]
    env = read_env(env_file)
    provider = env.get("LLM_PROVIDER", "").lower()
    key = env.get({"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY"}.get(provider, ""), "")
    model = env.get("LLM_MODEL")
    if not (provider and key and model):
        raise SystemExit("No LLM settings in .env. Run `python -m cad` once to set the key, or use --mock-llm.")

    def factory():
        meter = CostMeter(model, llm.get("prices_usd_per_mtok", {}), float(cfg["cost_cap_usd"]), allow_unpriced)
        client = LLMClient(provider, key, model, meter, int(llm.get("max_output_tokens", 1500)),
                           float(llm.get("timeout_s", 60)))
        return LLMExtractor(client, kb), client.model_id, meter
    return factory


def main(argv=None):
    import uvicorn
    ap = argparse.ArgumentParser(prog="python -m cad.api")
    ap.add_argument("--mock-llm", action="store_true")
    ap.add_argument("--kb-lenient", action="store_true")
    ap.add_argument("--allow-unpriced", action="store_true")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--kb", default=str(REPO / "kb"))
    ap.add_argument("--env-file", default=str(REPO / ".env"))
    ap.add_argument("--runs-dir", default=str(REPO / "runs"))
    a = ap.parse_args(argv)
    cfg = load_config()
    try:
        kb = load_kb(a.kb, lenient=a.kb_lenient, lab_default_burden=cfg["selector"].get("lab_default_burden", "medium"))
    except KBError as e:
        raise SystemExit(f"{e}\n\nFix the KB, or use --kb-lenient.")
    factory = make_extractor_factory(kb, cfg, a.mock_llm, Path(a.env_file), a.allow_unpriced)
    uvicorn.run(create_app(kb, cfg, factory, a.runs_dir), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
