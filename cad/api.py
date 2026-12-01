"""HTTP API (FastAPI) + the web UI at `/`. One request per judge answer; same engine as the terminal CLI.

    python -m cad.api --mock-llm          # http://127.0.0.1:8000/   (API docs: /docs)

GET  /                         the interview UI (static page, no build step)
GET  /config                   default case, provider badge, max actions
POST /prefill                  {statement, lang?} -> extractor's D_AGE / D_SEX prefill for the intake form
POST /sessions                 {statement, age, sex, lang?} -> session id + first question (or final result)
POST /sessions/{id}/answer     {answer}  -> next question, or the final result when it stops
GET  /sessions/{id}            current state (question or result) + live findings ledger
GET  /sessions/{id}/report     the HTML report (once finished)
GET  /sessions/{id}/files/{f}  report.html | transcript.json | steps.jsonl | manifest.json
GET  /sources/{sid}            source viewer: citation, claims, verbatim quotes, locator, URL/DOI, status, corpus
GET  /health, GET /kb          liveness, KB summary (hash, counts, warnings)

The API NEVER answers questions itself: there is no scripted / vignette / replay answer path here.
Every answer is the text a human typed into `POST /sessions/{id}/answer` (scripted answers are CLI/eval-only).
Sessions live in memory (single process). The server never prompts for keys: LLM settings come from `.env`.
"""
from __future__ import annotations

import argparse
import uuid
from pathlib import Path
from typing import Callable, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from .audit import audit
from .config import REPO, load_config
from .kb import KB, KBError, load_kb
from .llm.extract import LLMExtractor
from .llm.mock import MockExtractor
from .llm.provider import CostCapExceeded, CostMeter, LLMClient, ProviderError, read_env
from .report import render
from .session import Interview, normalize_intake, prefill_intake

STATIC = Path(__file__).parent / "static"
FILES = {"report.html": "text/html; charset=utf-8", "transcript.json": "application/json",
         "steps.jsonl": "application/x-ndjson", "manifest.json": "application/json"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewSession(_Strict):
    statement: str
    age: int = Field(ge=0, le=120)
    sex: Literal["female", "male", "other"]
    lang: Optional[Literal["auto", "fa", "en"]] = None


class Prefill(_Strict):
    statement: str
    lang: Optional[Literal["auto", "fa", "en"]] = None


class Answer(_Strict):
    """Only the human-typed text. No stored extraction, no vignette, no replay: extra fields are rejected."""
    answer: str


def _line(l) -> dict:
    return l.to_dict()


def _lang(v: Optional[str]) -> Optional[str]:
    return None if v in (None, "auto") else v


def findings_ledger(kb: KB, iv: Interview) -> list[dict]:
    """Live ledger: every finding the KB uses + everything observed, with state and the patient span."""
    from .conditions import iter_atoms
    referenced = set()
    for _, txt in kb.all_conditions():
        ast = kb.ast(txt)
        if ast is not None:
            referenced |= {a.ident for a in iter_atoms(ast) if a.op not in ("gated", "in_output")}
    for a in kb.actions.values():
        referenced |= set(a.updates)
    out = []
    for fid in sorted(referenced | set(iv.store.current)):
        if fid not in kb.findings or kb.findings[fid].placeholder:
            continue
        ob = iv.store.get(fid)
        d = {"finding": fid, "state": ob.state if ob else "unknown"}
        if ob:
            d.update({"value": ob.value, "certainty": ob.certainty, "span": ob.span, "origin": ob.origin,
                      "action_idx": ob.action_idx, "gloss_en": getattr(ob, "gloss_en", None)})
        out.append(d)
    return out


def source_view(kb: KB, sid: str) -> dict:
    src = kb.sources.get(sid)
    if src is None:
        raise HTTPException(404, f"unknown source {sid}")
    d = src.model_dump()
    ap = kb.applicability.get(sid)
    d["applies_when_expr"] = ap.applies_text if ap else None
    corpus = kb.root / "corpus" / f"{sid}.md"
    d["corpus"] = corpus.read_text(encoding="utf-8") if corpus.exists() else None
    return d


def create_app(kb: KB, cfg: dict, extractor_factory: Callable[[], tuple], runs_dir: str | Path = "runs",
               provider_label: str = "mock") -> FastAPI:
    """extractor_factory() -> (extractor, model_id, meter_or_None); called once per session."""
    app = FastAPI(title="traceable-cad", version=cfg.get("engine_version", "0.1.0"))
    sessions: dict[str, dict] = {}
    prefills: dict[tuple, dict] = {}         # (statement, lang) -> statement extraction, reused by /sessions

    def view(sid: str) -> dict:
        s = sessions[sid]
        iv: Interview = s["iv"]
        out = {"session_id": sid, "lang": iv.run.lang, "actions_used": len(iv.run.steps),
               "max_actions": cfg.get("max_actions", 5), "done": iv.done, "statement": iv.run.statement,
               "intake": iv.run.intake, "findings": findings_ledger(kb, iv),
               "steps": [{"idx": st.idx, "action_id": st.action_id, "question": st.question, "answer": st.answer,
                          "phase": st.selection.get("phase")} for st in iv.run.steps]}
        if not iv.done:
            idx, action, question, sel = iv.pending
            out["question"] = {"index": idx, "action_id": action.id, "type": action.type, "text": question,
                               "phase": action.phase, "source": action.source, "selection": sel}
            return out
        if "result" not in s:
            usage = s["meter"].usage.to_dict() if s["meter"] else None
            rendered = render(kb, iv.run, cfg, s["model_id"], usage, runs_dir=runs_dir)
            ctx = rendered["context"]
            kept, dropped = audit(iv.run.evaluation.all_lines())
            s["result"] = {
                "stop_reason": iv.run.stop_reason,
                "phases": ctx["manifest"].get("phases", {}),
                "ddx": [{"line": _line(d["line"]), "for": [_line(x) for x in d["for"]],
                         "against": [_line(x) for x in d["against"]]} for d in ctx["ddx"]],
                "pathways": [_line(l) for l in ctx["pathways"]],
                "plan": [_line(l) for l in ctx["plan"]],
                "safety_net": [_line(l) for l in ctx["safety_net"]],
                "dropped": [_line(l) for l in dropped],
                "ledger": ctx["ledger"],
                "unexplained": ctx.get("unexplained", []),
                "considered": ctx.get("considered", []),
                "not_indicated": ctx.get("not_indicated", []),
                "not_triggered": [_line(l) for l in ctx.get("not_triggered", [])],
                "manifest": ctx["manifest"],
                "run_dir": str(rendered["dir"]),
                "files": [f for f in FILES if (Path(rendered["dir"]) / f).exists()],
            }
            s["dir"] = Path(rendered["dir"])
        out["result"] = s["result"]
        return out

    def get(sid: str) -> dict:
        if sid not in sessions:
            raise HTTPException(404, "unknown session")
        return sessions[sid]

    @app.get("/", response_class=HTMLResponse)
    def index():
        return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))

    @app.get("/config")
    def config():
        return {"default_case": cfg.get("default_case") or {}, "provider": provider_label,
                "max_actions": cfg.get("max_actions", 5), "engine_version": cfg.get("engine_version"),
                "kb_hash": kb.kb_hash}

    @app.get("/health")
    def health():
        return {"status": "ok", "kb_hash": kb.kb_hash, "engine_version": cfg.get("engine_version")}

    @app.get("/kb")
    def kb_summary():
        return {"kb_hash": kb.kb_hash, "findings": len(kb.findings), "hypotheses": len(kb.hypotheses),
                "actions": len(kb.actions), "rules": len(kb.rules), "plan_steps": len(kb.plan_steps),
                "safety_net": len(kb.safety_net), "warnings": kb.warnings}

    @app.get("/sources/{sid}")
    def source(sid: str):
        return source_view(kb, sid)

    def _extract_statement(statement: str, lang: Optional[str]) -> dict:
        from .i18n import detect_lang
        lang = lang or detect_lang(statement)
        key = (statement, lang)
        if key not in prefills:
            extractor, model_id, meter = extractor_factory()
            sx = extractor.extract(statement, lang)
            prefills[key] = {"extraction": sx.model_dump(), "extractor": extractor, "model_id": model_id,
                             "meter": meter, "lang": lang}
        return prefills[key]

    @app.post("/prefill")
    def prefill(body: Prefill):
        if not body.statement.strip():
            raise HTTPException(422, "statement is empty")
        try:
            p = _extract_statement(body.statement, _lang(body.lang))
        except (ProviderError, CostCapExceeded) as e:
            raise HTTPException(502, str(e))
        return {"intake": prefill_intake(p["extraction"]), "lang": p["lang"]}

    @app.post("/sessions")
    def new_session(body: NewSession):
        if not body.statement.strip():
            raise HTTPException(422, "statement is empty")
        try:
            intake = normalize_intake({"age": body.age, "sex": body.sex})
            p = _extract_statement(body.statement, _lang(body.lang))
            prefills.pop((body.statement, p["lang"]), None)      # one session per cached extraction
            iv = Interview(kb, cfg, p["extractor"], body.statement, p["lang"],
                           statement_extraction=p["extraction"], intake=intake)
        except ValueError as e:
            raise HTTPException(422, str(e))
        except (ProviderError, CostCapExceeded) as e:
            raise HTTPException(502, str(e))
        sid = uuid.uuid4().hex[:12]
        sessions[sid] = {"iv": iv, "model_id": p["model_id"], "meter": p["meter"]}
        return view(sid)

    @app.post("/sessions/{sid}/answer")
    def answer(sid: str, body: Answer):
        s = get(sid)
        if s["iv"].done:
            raise HTTPException(409, "session already finished")
        if not body.answer.strip():
            raise HTTPException(422, "answer is empty")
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
        return HTMLResponse((s["dir"] / "report.html").read_text(encoding="utf-8"))

    @app.get("/sessions/{sid}/files/{name}")
    def files(sid: str, name: str):
        s = get(sid)
        if name not in FILES:
            raise HTTPException(404, "unknown file")
        if not s["iv"].done:
            raise HTTPException(409, "session not finished")
        view(sid)
        p = s["dir"] / name
        if not p.exists():
            raise HTTPException(404, f"{name} not produced for this run")
        return FileResponse(p, media_type=FILES[name], filename=name)

    return app


def make_extractor_factory(kb: KB, cfg: dict, mock: bool, env_file: Path, allow_unpriced: bool):
    """-> (factory, provider_label)"""
    if mock:
        return (lambda: (MockExtractor(kb), "mock-rule-based", None)), "mock-rule-based"
    llm = cfg["llm"]
    env = read_env(env_file)
    provider = env.get("LLM_PROVIDER", "").lower()
    key = env.get({"anthropic": "ANTHROPIC_API_KEY", "openrouter": "OPENROUTER_API_KEY"}.get(provider, ""), "")
    model = env.get("LLM_MODEL")
    if not (provider and key and model):
        raise SystemExit("No LLM settings in .env. Run `python -m cad` once to set the key, or use --mock-llm.")

    def factory():
        meter = CostMeter(model, llm.get("prices_usd_per_mtok", {}), float(cfg["cost_cap_usd"]), allow_unpriced,
                          max_total_tokens=cfg.get("max_total_tokens"))
        client = LLMClient(provider, key, model, meter, int(llm.get("max_output_tokens", 1500)),
                           float(llm.get("timeout_s", 60)))
        return LLMExtractor(client, kb), client.model_id, meter
    return factory, f"{provider}:{model}"


def main(argv=None):
    import uvicorn
    ap = argparse.ArgumentParser(prog="python -m cad.api")
    ap.add_argument("--mock-llm", action="store_true")
    ap.add_argument("--kb-lenient", action="store_true", help=argparse.SUPPRESS)   # legacy escape hatch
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
        raise SystemExit(f"{e}\n\nFix the KB.")
    factory, label = make_extractor_factory(kb, cfg, a.mock_llm, Path(a.env_file), a.allow_unpriced)
    print(f"traceable-cad UI: http://{a.host}:{a.port}/   (extractor: {label})")
    uvicorn.run(create_app(kb, cfg, factory, a.runs_dir, provider_label=label), host=a.host, port=a.port)


if __name__ == "__main__":
    main()
