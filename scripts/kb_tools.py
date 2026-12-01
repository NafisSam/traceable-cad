"""KB maintenance tools (no network, no medical judgement).

    python scripts/kb_tools.py review-queue   # writes REVIEW_QUEUE.md: one row per AI-drafted item
    python scripts/kb_tools.py review-matrix  # writes REVIEW_MATRIX.md
    python scripts/kb_tools.py corpus         # writes kb/corpus/<source_id>.md from the fetched quotes in sources.yaml
    python scripts/kb_tools.py check          # exit 1 if a generated review file or kb/corpus is out of date

The runtime never calls the web: the Source viewer shows kb/corpus/<source_id>.md.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
KB = ROOT / "kb"
FILES = ["sources", "findings", "hypotheses", "features", "rules", "plan", "safety_net", "labs", "scripts",
         "_draft_machine_conditions"]
LISTS = {"sources": "sources", "findings": "findings", "hypotheses": "hypotheses", "features": "actions",
         "rules": "rules", "plan": "plan_steps", "safety_net": "safety_net", "labs": "labs"}


def _load(name):
    p = KB / f"{name}.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}


def _is_draft(item) -> bool:
    rv = item.get("review") if isinstance(item, dict) else None
    return isinstance(rv, dict) and rv.get("status") == "ai_draft"


def _cell(x) -> str:
    if isinstance(x, dict):
        x = x.get("en") or next(iter(x.values()), "")
    return str(x or "").replace("|", "\\|").replace("\n", " ").strip()


def _claim_index(sources):
    idx = {}
    for s in sources:
        for c in s.get("claims") or []:
            idx[f"{s['id']}/{c['id']}"] = (s, c)
    return idx


def _refs(item) -> list[str]:
    out = []
    for key in ("source", "sources", "src", "mandatory_source", "differential_source"):
        v = item.get(key)
        if isinstance(v, str) and "/" in v:
            out.append(v)
        elif isinstance(v, list):
            out += [x for x in v if isinstance(x, str) and "/" in x]
    for key in ("prove", "how_to_rule_out", "branches"):
        for p in item.get(key) or []:
            if isinstance(p, dict) and isinstance(p.get("source"), str) and "/" in p["source"]:
                out.append(p["source"])
    return list(dict.fromkeys(out))


def _summary(kind, item) -> str:
    for key in ("text", "question", "display", "do", "instruction", "when", "gate", "note", "name"):
        if item.get(key):
            v = item[key]
            return _cell(v)
    if kind == "rules":
        return _cell(f"{item.get('when')} -> {item.get('then')}")
    return ""


def official_case_ids() -> set[str]:
    """Ids that appear in the official case's (mock, scripted) output: asked actions, kept DDx/plan/safety-net lines,
    fired rules on kept lines, every finding/claim/source in their traces. Deterministic (no LLM, no network)."""
    sys.path.insert(0, str(ROOT))
    from cad.audit import audit
    from cad.config import load_config
    from cad.kb import load_kb
    from cad.llm.mock import MockExtractor
    from cad.session import ScriptedAnswers, normalize_intake, prefill_intake, run_session
    kb = load_kb(KB)
    v = yaml.safe_load((ROOT / "eval" / "vignettes" / "official_case.yaml").read_text(encoding="utf-8"))
    ext = MockExtractor(kb)
    sx = ext.extract(v["statement"], v["lang"])
    intake = prefill_intake(sx)
    intake.update(normalize_intake(v.get("intake")))
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        run = _run_quiet(kb, ext, v, sx, intake, load_config, run_session, ScriptedAnswers)
    kept, _ = audit(run.evaluation.all_lines())
    return _collect_ids(run, kept)


def _run_quiet(kb, ext, v, sx, intake, load_config, run_session, ScriptedAnswers):
    return run_session(kb, load_config(), ext, v["statement"], ScriptedAnswers(v.get("answers") or {}, v["default_answer"]),
                      lang=v["lang"], statement_extraction=sx.model_dump(), intake=intake)


def _collect_ids(run, kept) -> set[str]:
    ids = {s.action_id for s in run.steps}

    def walk(ch):
        ids.add(ch.link.split(":", 1)[-1])
        for e in ch.evidence:
            ids.add(e.finding_id)
        for c in ch.citations:
            ids.add(c.ref)
            ids.add(c.source_id)
        for u in ch.upstream:
            walk(u)
    for line in kept:
        ids.add(line.id.split(":")[0])
        if line.parent:
            ids.add(line.parent)
        for ch in line.chains:
            walk(ch)
    return ids


def used_by_rule_or_plan(data) -> set[str]:
    """Ids used by any rule / plan step / hypothesis gate-proof / safety-net item (directly or as a cited claim)."""
    import re
    ids = set()
    for r in data["rules"].get("rules") or []:
        ids.add(r["id"])
        ids |= set(re.findall(r"[A-Z][A-Z0-9_]+", r.get("when", "")))
        ids |= set(_refs(r)) | {x.split("/")[0] for x in _refs(r)}
        t = r.get("then") or {}
        ids |= {t.get("hypothesis"), t.get("block_label"), t.get("force_plan")}
    for p in data["plan"].get("plan_steps") or []:
        ids.add(p["id"])
        ids |= set(re.findall(r"[A-Z][A-Z0-9_]+", p.get("indication") or ""))
        ids |= set(_refs(p)) | {x.split("/")[0] for x in _refs(p)}
    for key, lst in (("hypotheses", "hypotheses"), ("safety_net", "safety_net")):
        for it in data[key].get(lst) or []:
            ids |= set(_refs(it)) | {x.split("/")[0] for x in _refs(it)}
    for script in data["scripts"].get("scripts", {}).values():
        for fid, cell in script.get("cells", {}).items():
            ids.add(fid)
            ids.update(ref for ref in _refs(cell))
            ids.update(ref.split("/")[0] for ref in _refs(cell))
    for feature in data["features"].get("features", []):
        if feature["id"] in ids:
            ids.add(feature["action"])
    ids.discard(None)
    return ids


def _tier(iid: str, t1: set, t2: set) -> int:
    base = iid.split(".", 1)[-1]
    keys = {iid, base} if "/" in iid else {iid, base, base.split("/")[0]}   # a claim matches only by its full ref
    if keys & t1:
        return 1
    if keys & t2:
        return 2
    return 3


def review_queue() -> str:
    data = {n: _load(n) for n in FILES}
    sources = data["sources"].get("sources") or []
    claims = _claim_index(sources)
    rows = []
    # claims
    for s in sources:
        for c in s.get("claims") or []:
            if _is_draft(c) or _is_draft(s):
                rows.append(("sources.yaml", f"{s['id']}/{c['id']}", _cell(c.get("text")), _cell(c.get("quote")),
                             _cell(c.get("url") or s.get("url"))))
    # other items
    for name, key in LISTS.items():
        if name == "sources":
            continue
        for it in data[name].get(key) or []:
            if not _is_draft(it):
                continue
            refs = _refs(it)
            if not refs:
                rows.append((f"{name}.yaml", it.get("action", it["id"]), _summary(name, it), "(no claim: PLACEHOLDER / inert)", ""))
                continue
            for r in refs:
                s, c = claims.get(r, ({}, {}))
                rows.append((f"{name}.yaml", it.get("action", it["id"]), _summary(name, it) + f" [cites {r}]", _cell(c.get("quote")),
                             _cell(c.get("url") or s.get("url"))))
    # draft machine conditions
    dmc = data["_draft_machine_conditions"]
    for section in ("applies_when", "do_not_use_when", "safety_net_show_when"):
        for sid, e in (dmc.get(section) or {}).items():
            if _is_draft(e):
                rows.append(("_draft_machine_conditions.yaml", f"{section}.{sid}",
                             _cell(f"{e.get('from_text')} -> {e.get('expr')}"), "", ""))
    t1, t2 = official_case_ids(), used_by_rule_or_plan(data)
    tiered = sorted(((_tier(r[1], t1, t2), i, r) for i, r in enumerate(rows)), key=lambda x: (x[0], x[1]))
    counts = {t: sum(1 for x in tiered if x[0] == t) for t in (1, 2, 3)}
    names = {1: "Tier 1 — appears in the official-case output", 2: "Tier 2 — used by a rule / plan step / hypothesis / safety-net",
             3: "Tier 3 — everything else"}
    head = ("# REVIEW QUEUE — AI-drafted KB items pending physician review\n\n"
            "Generated by `python scripts/kb_tools.py review-queue` (do not edit by hand). Sorted by impact. For each row,\n"
            "tick the box and either approve it (set `review: {status: approved, by: <name>, date: <yyyy-mm-dd>}` on the\n"
            "item in the KB file) or reject it (delete or edit the item). Quotes were copied verbatim from the URL on the\n"
            "date in `fetched_on`.\n\n"
            f"**{len(rows)} rows:** tier 1 = {counts[1]}, tier 2 = {counts[2]}, tier 3 = {counts[3]}.\n")
    out, n, cur = [head], 0, None
    for t, _, (f, iid, c, q, u) in tiered:
        if t != cur:
            cur = t
            out.append(f"\n## {names[t]} ({counts[t]})\n\n"
                       "| ✓ | # | file | id | claim / item | verbatim quote | URL | decision |\n"
                       "|---|---|---|---|---|---|---|---|\n")
        n += 1
        out.append(f"| [ ] | {n} | {f} | `{iid}` | {c} | {q} | {u} | ☐ approve ☐ reject |\n")
    return "".join(out)


def review_matrix() -> str:
    scripts = _load("scripts").get("scripts", {})
    claims = _claim_index(_load("sources").get("sources", []))
    hypotheses = _load("hypotheses").get("hypotheses", [])
    lines = ["# Review matrix", "", "Generated from scripts.yaml for row-by-row physician review.",
             "Record approval in each cell's review metadata. Weights are ordinal.", ""]
    for hypothesis in hypotheses:
        hid = hypothesis["id"]
        script = scripts.get(hid, {})
        lines += [f"## {hid}", "",
                  "| \u2713 | Feature | If present | If absent / outcomes | Source | Quote |",
                  "|---|---|---|---|---|---|"]
        for fid, cell in script.get("cells", {}).items():
            refs = _refs(cell)
            quotes = [_cell(claims.get(ref, ({}, {}))[1].get("quote")) for ref in refs]
            outcomes = [str(cell["if_absent"])] if "if_absent" in cell else []
            outcomes += [f"{key}: {value}" for key, value in cell.get("outcomes", {}).items()]
            feature = f"{fid}<br>When {_cell(cell['when'])}" if cell.get("when") else fid
            review = "[x]" if (cell.get("review") or {}).get("status") == "approved" else "[ ]"
            lines.append(f"| {review} | {feature} | {cell.get('if_present', '')} | "
                         f"{_cell(', '.join(outcomes))} | {', '.join(refs)} | {'<br>'.join(quotes)} |")
        lines.append("")
    return "\n".join(lines)


def corpus() -> dict[str, str]:
    out = {}
    for s in _load("sources").get("sources") or []:
        claims = [c for c in s.get("claims") or [] if c.get("quote") and not str(c["quote"]).startswith("PLACEHOLDER")]
        if not claims:
            continue
        lines = [f"# {s['id']} — fetched excerpts", "", f"Citation: {s.get('citation')}", ""]
        for k in ("url", "doi", "pmid"):
            if s.get(k):
                lines.append(f"- {k}: {s[k]}")
        lines += ["", "Verbatim excerpts (<= 25 words each) read on the date shown. The runtime never calls the web.", ""]
        for c in claims:
            lines += [f"## {c['id']} — {c.get('locator') or 'locator not recorded'}",
                      f"> {c['quote']}", "",
                      f"- claim (KB paraphrase): {c.get('text')}",
                      f"- url: {c.get('url') or s.get('url') or ''}",
                      f"- fetched_on: {c.get('fetched_on') or s.get('fetched_on') or ''}"]
            if c.get("quote_via"):
                lines.append(f"- quote via: {c['quote_via']} (secondary account)")
            lines.append("")
        out[s["id"]] = "\n".join(lines)
    return out


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    cmd = argv[0] if argv else "check"
    rq_path = ROOT / "REVIEW_QUEUE.md"
    matrix_path = ROOT / "REVIEW_MATRIX.md"
    cdir = KB / "corpus"
    if cmd == "review-queue":
        rq_path.write_text(review_queue(), encoding="utf-8")
        print(f"wrote {rq_path}")
        return 0
    if cmd == "review-matrix":
        matrix_path.write_text(review_matrix(), encoding="utf-8")
        print(f"wrote {matrix_path}")
        return 0
    if cmd == "corpus":
        cdir.mkdir(exist_ok=True)
        for sid, text in corpus().items():
            (cdir / f"{sid}.md").write_text(text, encoding="utf-8")
        print(f"wrote {len(corpus())} files to {cdir}")
        return 0
    if cmd == "check":
        ok = rq_path.exists() and rq_path.read_text(encoding="utf-8") == review_queue()
        ok = ok and matrix_path.exists() and matrix_path.read_text(encoding="utf-8") == review_matrix()
        for sid, text in corpus().items():
            p = cdir / f"{sid}.md"
            ok = ok and p.exists() and p.read_text(encoding="utf-8") == text
        print("up to date" if ok else "OUT OF DATE: run review-queue, review-matrix and corpus")
        return 0 if ok else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
