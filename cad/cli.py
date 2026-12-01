"""`python -m cad` — interactive run, scripted run (--answers), deterministic replay (--replay)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from .config import REPO, load_config
from .i18n import LABELS, detect_lang
from .kb import KBError, load_kb
from .llm.mock import MockExtractor
from .llm.provider import CostCapExceeded, CostMeter, LLMClient, ProviderError, ensure_env
from .llm.extract import LLMExtractor
from .report import render
from .session import (InteractiveAnswers, ReplayAnswers, ReplayDiverged, ScriptedAnswers, normalize_intake,
                      prefill_intake, run_session)


def ask_intake(intake: dict, lang: str, input_fn=input) -> dict:
    """Interactive CLI: ask for age / sex before action 1 when still missing (intake is not one of the 5 actions)."""
    fa = lang == "fa"
    while "age" not in intake:
        raw = input_fn("سن (سال): " if fa else "Age (years): ").strip()
        try:
            intake.update(normalize_intake({"age": raw}))
        except ValueError:
            pass
    while "sex" not in intake:
        raw = input_fn("جنس [female/male/other]: " if fa else "Sex [female/male/other]: ").strip()
        try:
            intake.update(normalize_intake({"sex": raw}))
        except ValueError:
            pass
    return intake


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m cad", description="Traceable CAD — panic-like presentations")
    p.add_argument("--mock-llm", action="store_true", help="rule-based extractor (no API calls)")
    p.add_argument("--replay", metavar="TRANSCRIPT", help="re-run deterministically with stored extractions")
    p.add_argument("--answers", metavar="VIGNETTE_YAML", help="scripted judge answers (statement + answers)")
    p.add_argument("--statement", help="patient statement (otherwise asked at the terminal)")
    p.add_argument("--lang", choices=["fa", "en", "auto"], help="force question/report language (default auto)")
    p.add_argument("--age", type=int, help="intake: age in years (otherwise prefilled from the statement or asked)")
    p.add_argument("--sex", choices=["female", "male", "other"], help="intake: sex (otherwise prefilled or asked)")
    p.add_argument("--kb", default=str(REPO / "kb"), help="KB directory")
    p.add_argument("--config", default=None, help="config.yaml path")
    p.add_argument("--runs-dir", default=str(REPO / "runs"))
    p.add_argument("--kb-lenient", action="store_true", help=argparse.SUPPRESS)   # legacy escape hatch, not needed
    p.add_argument("--allow-unpriced", action="store_true",
                   help="allow an LLM model with no configured price (tokens counted, cost cap NOT enforceable)")
    p.add_argument("--env-file", default=str(REPO / ".env"))
    return p


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    try:
        sys.stdin.reconfigure(encoding="utf-8")
    except Exception:
        pass
    args = build_parser().parse_args(argv)
    cfg = load_config(args.config)

    try:
        kb = load_kb(args.kb, lenient=args.kb_lenient,
                     lab_default_burden=cfg["selector"].get("lab_default_burden", "medium"))
    except KBError as e:
        print(e, file=sys.stderr)
        if any("duplicate key" in x for x in e.errors):
            print("\nFix the KB: remove the duplicate key listed above.",
                  file=sys.stderr)
        return 2

    usage = None
    meter = None
    statement_extraction = None
    replay_steps = None
    vignette = None
    extra_manifest = None

    if args.replay:
        tr_ = json.loads(Path(args.replay).read_text(encoding="utf-8"))
        statement = tr_["statement"]
        lang = args.lang or tr_.get("lang")
        statement_extraction = tr_["statement_extraction"]
        replay_steps = tr_["steps"]
        intake = tr_.get("intake") or {}
        if tr_.get("kb_hash") != kb.kb_hash:
            print(f"WARNING: KB hash differs from the transcript ({tr_.get('kb_hash', '')[:12]} vs {kb.kb_hash[:12]}).")
        extractor = None
        model_id = tr_.get("model_id")
        usage = tr_.get("usage")
        extra_manifest = {"replay_of": str(Path(args.replay).resolve()),
                          "original_extractor": tr_.get("extractor")}
    else:
        if args.answers:
            vignette = yaml.safe_load(Path(args.answers).read_text(encoding="utf-8"))
        statement = args.statement or (vignette or {}).get("statement")
        if not statement:
            statement = input(LABELS["en"]["patient_prompt"] + "/ " + LABELS["fa"]["patient_prompt"]).strip()
        lang = args.lang if args.lang not in (None, "auto") else None
        lang = lang or (vignette or {}).get("lang") or detect_lang(statement)
        if args.mock_llm:
            extractor = MockExtractor(kb)
            model_id = extractor.name
        else:
            llm = cfg["llm"]
            try:
                settings = ensure_env(Path(args.env_file), llm.get("default_models", {}))
                meter = CostMeter(settings["model"], llm.get("prices_usd_per_mtok", {}), float(cfg["cost_cap_usd"]),
                                  args.allow_unpriced, max_total_tokens=cfg.get("max_total_tokens"))
            except ProviderError as e:
                print(f"LLM setup error: {e}", file=sys.stderr)
                return 3
            client = LLMClient(settings["provider"], settings["api_key"], settings["model"], meter,
                               int(llm.get("max_output_tokens", 1500)), float(llm.get("timeout_s", 60)))
            extractor = LLMExtractor(client, kb)
            model_id = client.model_id

    if replay_steps is None:
        # intake: CLI flags > vignette `intake:` > extractor prefill; interactive mode asks for what is missing
        try:
            statement_extraction = extractor.extract(statement, lang).model_dump()
        except CostCapExceeded as e:
            print(f"HARD STOP — cost cap: {e}", file=sys.stderr)
            return 4
        intake = prefill_intake(statement_extraction)
        intake.update(normalize_intake((vignette or {}).get("intake")))
        intake.update(normalize_intake({"age": args.age, "sex": args.sex}))
        if vignette is None:
            intake = ask_intake(intake, lang)

    if replay_steps is not None:
        answers = ReplayAnswers(replay_steps)
    elif vignette is not None:
        answers = ScriptedAnswers(vignette.get("answers") or {}, vignette.get("default_answer", "don't know"))
    else:
        answers = InteractiveAnswers(lang)

    try:
        run = run_session(kb, cfg, extractor, statement, answers, lang=lang,
                          statement_extraction=statement_extraction, intake=intake)
    except CostCapExceeded as e:
        print(f"HARD STOP — cost cap: {e}", file=sys.stderr)
        return 4
    except ReplayDiverged as e:
        print(f"REPLAY DIVERGED: {e}", file=sys.stderr)
        return 5
    if meter is not None:
        usage = meter.usage.to_dict()
    if extra_manifest:
        run.extractor = extra_manifest.get("original_extractor") or run.extractor

    out = render(kb, run, cfg, model_id, usage, runs_dir=args.runs_dir, extra_manifest=extra_manifest)
    print(out["terminal"])
    print(f"{LABELS[run.lang]['report_written']}: {out['dir']}")
    print(f"report sha256: {out['manifest']['report_sha256']}")
    return 0
