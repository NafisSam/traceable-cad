# Prompt for Claude Code — build `traceable-cad` (v2)

Paste into Claude Code, run in this folder (it contains `README.md` and `kb/`). Read both before writing code.

---

Build a Python 3.11 repo `traceable-cad` in this folder. **Do not git commit or push.** Read `README.md` (final decisions) and every file in `kb/` first; they are the spec. Do not write medical content yourself: use the KB as given, and mark any gap `PLACEHOLDER — physician to fill`.

## Competition rules the system must enforce
- Input: one patient statement (Persian, Finglish or English). Ask and report in the patient's language (fa or en).
- Up to 5 actions. Each action is exactly ONE of: history question, simple exam item, or ONE lab test from `kb/labs.yaml` (organizer's list, supplied later). The judge types each answer at the terminal. Stop early when decision-stable.
- Output: (1) differential, each item with priority -2..+2, evidence for/against, how to prove, how to rule out (+ limits); (2) conditional next-step plan + patient safety-net.
- Every output line has a complete trace: patient span -> finding -> rule -> source/claim. The audit gate drops untraced lines.

## Modules
- `cad/kb.py` — load + validate all YAML with pydantic. Validation fails if: a rule cites an unknown source/claim; a cited claim has status `to_verify`; an action/hypothesis references an unknown finding; a lab has no unit.
- `cad/conditions.py` — tiny safe expression evaluator for `when`/`gate`/`indication`/`eligible_when`/`applies_when` strings (no `eval`). Supports `=`, `in [...]`, `<`, `>`, AND, OR, parentheses.
- `cad/state.py` — finding store (present/absent/unknown, certainty, verbatim span, origin: statement/answer/exam/lab, action index). Unknown never becomes absent.
- `cad/llm/provider.py` — Anthropic and OpenRouter clients. On first run, if no key in `.env`, prompt for provider + key + model and write `.env`. Token + cost counter; hard stop at the cap in config (default $3). Temperature 0.
- `cad/llm/extract.py` — the ONLY LLM call. Input: text + current question context + allowed finding ids/values. Output: JSON schema with enum-restricted ids, state, certainty, verbatim span, plus `unmapped` phrases. Anthropic: structured output/tool schema. OpenRouter: response_format json_schema when supported. Always validate with pydantic; one retry with the validation error; then fall back to `unmapped`. Few-shot examples include Persian negation ("اصلاً بیهوش نشدم، فقط حس می‌کردم غش می‌کنم" -> F_ACTUAL_LOC absent, F_PRESYNCOPE present).
- `cad/labs.py` — deterministic: parse number + unit, convert, compare to range, `noise_band` -> indeterminate, keep raw value.
- `cad/engine.py` — apply safety rules first, then scoring rules (sum ordinal deltas per hypothesis, keep every contribution), apply blocks, compute gates. Applicability check: each rule's source `applies_when` must hold, else the rule does not fire and the event is logged.
- `cad/select.py` — eligible actions only; U(a) = D(a)·A(a)·C(a) − B(a) as in README; record top candidate + 2 rejected with reasons; stop with `stop_reason` when no action can change urgency/pathway/indicated tests/safety advice, or at 5.
- `cad/plan.py` — emit plan steps whose indication fired, sorted by `order`, with branches and `must_not`; add matching safety-net items.
- `cad/report.py` — Jinja2 templates (fa/en): terminal summary + `runs/<timestamp>/report.html` (collapsible trace per line, uncertainty ledger, counterfactual per action: "if the answer had been X, rule R would have fired"), `transcript.json`, `manifest.json` (model id, KB hash, engine version, actions used, stop_reason, cost).
- `cad/audit.py` — drop any DDx/plan/safety-net line without full trace; fail loudly in tests.
- `cli.py` — `python -m cad` interactive run; `--replay transcript.json` re-runs deterministically with stored extractions; `--mock-llm` uses a rule-based extractor for tests.

## Tests and eval
- `tests/`: kb validation, condition evaluator, unknown≠absent, Persian negation (mock), lab noise band, applicability rejection, audit gate, 5-action cap, early stop.
- `eval/vignettes/*.yaml`: scaffold 3 examples marked PLACEHOLDER; `eval/run_eval.py` runs vignettes with scripted answers and prints per-item traces for physician scoring (-2..+2, plan /10).

## Done when
`pip install -r requirements.txt && python -m cad --mock-llm` completes a full run on the sample statement in `README.md`, all tests pass, and `README` in the repo explains install, key setup, editing the KB, and how to read a trace. Then stop and summarize what is PLACEHOLDER.
