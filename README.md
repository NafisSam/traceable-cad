# How to run the interview

1. One-time setup (Windows): `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1`
   (macOS/Linux: `python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt`).
2. Start the UI: `powershell -ExecutionPolicy Bypass -File scripts\serve.ps1` (macOS/Linux: `scripts/serve.sh`).
   The browser opens `http://127.0.0.1:8000/`. The default extractor is the offline mock; add `-Llm`
   (`--llm` for serve.sh) to use the LLM key in `.env`.
3. The pinned **Case** banner at the top shows the default case (the official sample case: statement, age 30,
   female, Persian). To use another case, click "Use a different case", type the statement, set age and sex
   (both required; "Prefill" lets the extractor read them from the statement), then "Use this case".
4. Click **Start interview**. Read each question (counter `Q n/5`, phase label), type the patient's answer
   yourself, and click **Send**. The system never answers on its own. "Why this question?" shows the
   chosen action, U/D/A/C/B, the 2 rejected actions and the source. The side panel is the live findings ledger.
5. The result screen shows the DDx, the conditional plan, the safety-net, dropped lines and the uncertainty ledger.
   Each line has an expandable trace, and each source id opens the Source viewer. Download report.html,
   transcript.json, steps.jsonl and manifest.json, or click **New case**.

Terminal alternative: `python -m cad --mock-llm` (asks for the statement, then age/sex if they are missing, then each answer).

# Traceable CAD — panic-like presentation (competition spec v0.1, 2026-11-24)

## Sample case (official one-liner)
30-year-old woman: «من توی هفته اخیر 3 شب نصف شب از خواب پریدم و احساس میکنم داشتم هوشیاری از دست میدادم و سرم گیج میرفت و دلهره یه اتفاق بدی رو داشتم.»

## Final decisions
| Topic | Decision |
|---|---|
| Architecture | Evidence graph + deterministic rule engine + safety gate + action selector. |
| LLM role | Extraction ONLY (text -> finding ids, closed schema). Questions and report are rendered from bilingual templates. |
| Findings | present / absent / unknown + certainty + verbatim patient span. Timing/context are first-class findings. |
| Hypotheses | 8-10, scoped to panic-like episodes (esp. waking from sleep). Each has a `gate`; ungated = never output. |
| Weights | Ordinal -2..+2 with `basis` label. No invented likelihood ratios, no "% probability". |
| Action selection | 1) safety rules  2) eligible actions only  3) U(a) = D(a) x A(a) x C(a) - B(a) (pairwise separation x changes-management x mapping confidence - burden). Labelled a heuristic, not information gain. Show the top 2 rejected actions with reasons. |
| Stopping | Decision stability (no remaining action can change urgency, pathway, indicated tests or safety advice) -> `stop_reason`. |
| Labs | Deterministic; raw value kept; unit required; borderline = indeterminate; "on the list" != indicated. |
| Plan | IF/THEN tree; a step is emitted only if its indication fired; fixed order (safety -> urgent exclusion -> targeted -> tests -> follow-up -> safety-net). |
| Sources | `sources.yaml` registry: source -> claim -> locator -> `applies_when`. A rule citing a source outside its scope fails validation. |
| Output | CLI + static HTML report: DDx table, plan tree, safety-net, uncertainty ledger, counterfactuals ("if YES, R_x would fire"), per-line trace, run manifest. |
| Provider | First run asks for API key; Anthropic or OpenRouter; model configurable (Haiku / gemma-4-31b). Hard cost cap $3. |
| Eval | 15-20 vignettes + adversarial (Persian negation, unknown != absent, noisy labs, early stop, LOC uncertain). Physician scores blind first. |

## Trace chain (every output line)
`patient words -> finding (state, certainty) -> rule id -> source id/claim id (+ applicability ok) -> output item`
Lines without a complete chain are dropped by the audit gate before rendering.

## KB files (`kb/`)
- `sources.yaml` — verified registry (status: verified_primary / verified_secondary / to_verify). **Only verified claims may be cited.**
- `findings.yaml` — closed vocabulary + fa/finglish/en synonyms.
- `hypotheses.yaml` — gate, urgency, base tier, prove / rule-out limits.
- `actions.yaml` — atomic history/exam/lab actions, eligibility, pairs they separate, management impact, burden.
- `rules.yaml` — finding -> score delta / block / safety pathway, each with source/claim.
- `plan.yaml` — indicated steps with branches and `must_not`.
- `safety_net.yaml` — trigger -> instruction -> urgency.
- `labs.yaml` — template; filled when the organizer's lab list arrives.

Example entries are DRAFT (review.status: draft). The physician approves or edits every entry before use.

## Open items
1. Organizer's lab list (pending) -> fill `labs.yaml` + lab actions.
2. RESOLVED (team assumption): one action = one question. Multi-part questions are split (`A_H_RELIEF_EATING`, `A_H_HOURS_SINCE_MEAL`).
3. Physician: approve hypothesis scope; review draft rules/weights; confirm CG113 rec numbers against the current PDF (April 2026 renumbering risk).
4. The official one-liner does NOT say "eating helps" or "no loss of consciousness". The system must discover both by asking. Do NOT hard-code case answers; put them only in `eval/vignettes/official_case.yaml` as scripted judge answers.

---

# Using the software (`traceable-cad`)

*Everything above this line is the spec and is unchanged. This section explains how to run the code.*

## Install
Requires Python 3.11.
```bash
py -3.11 -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

## Run
```bash
python -m cad --mock-llm                                                   # interactive, no API calls
python -m cad --mock-llm --answers eval/vignettes/official_case.yaml      # scripted judge answers
python -m cad                                                              # real LLM extraction
python -m cad --replay runs/<timestamp>/transcript.json                   # deterministic re-run
python eval/run_eval.py --mock-llm                                         # all 15 vignettes, scoring sheet
python scripts/kb_tools.py review-queue                                    # regenerate REVIEW_QUEUE.md
python scripts/kb_tools.py corpus                                          # regenerate kb/corpus/*.md
python -m pytest -q
```
Duplicate YAML keys make the KB refuse to load (the `S_NICE_CG113` duplicate `status:` was fixed in v0.2; no flag is
needed). Intake flags: `--age 30 --sex female` (otherwise prefilled from the statement, or asked before action 1).

Interactive mode: type the patient statement, then type the judge's answer to each question. Questions and the
report use the patient's language (Persian script or Finglish -> fa, otherwise en; override with `--lang`).

## Quick start (Windows, 3 commands)
```bash
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1     # venv + install + run tests
powershell -ExecutionPolicy Bypass -File scripts\demo.ps1      # official sample case, opens report.html
powershell -ExecutionPolicy Bypass -File scripts\serve.ps1     # interview UI at http://127.0.0.1:8000/
```

## HTTP API (and the web UI)
`python -m cad.api --mock-llm` (or `scripts\serve.ps1`, `scripts/serve.sh`) serves the interview UI at `http://127.0.0.1:8000/`.
The API docs are at `/docs`. It uses the same engine as the terminal, one request per judge answer. **The UI and API never answer
on their own**: there is no scripted, vignette or replay answer path, and `POST /sessions/{id}/answer` accepts only `{answer}`
(extra fields are rejected).

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | the interview UI (case banner, start → interview → result) |
| GET | `/config` | default case (`config.yaml -> default_case`), provider badge, max actions |
| POST | `/prefill` `{statement, lang?}` | extractor's D_AGE / D_SEX prefill for the intake form |
| POST | `/sessions` `{statement, age, sex, lang?}` | start (age and sex required); returns `session_id` and the first question |
| POST | `/sessions/{id}/answer` `{answer}` | the human-typed answer; returns the next question, or `result` when `done` |
| GET | `/sessions/{id}` | current state, including the live findings ledger |
| GET | `/sessions/{id}/report` | the HTML report (when finished) |
| GET | `/sessions/{id}/files/{name}` | `report.html`, `transcript.json`, `steps.jsonl`, `manifest.json` |
| GET | `/sources/{id}` | Source viewer: citation, claims, verbatim quotes, locator, URL/DOI, status, `kb/corpus` excerpts |
| GET | `/health`, `/kb` | liveness; KB hash, counts, warnings |

For real LLM extraction omit `--mock-llm` (`scripts\serve.ps1 -Llm`). The server reads the key from `.env` and never prompts
(run `python -m cad` once to create it). Sessions are kept in memory, in one process.

## Tests and CI
`python -m pytest -q` runs 111 tests. They cover KB validation, conditions, unknown≠absent, Persian negation, labs, audit, the phased
selector, always_ask limits, intake and applicability-unknown, replay, the API and UI endpoints, the no-auto-answer guard, the
provider cost cap and token budget, steps.jsonl, gloss, allowed_ids, evidence (every cited claim quoted), the review queue,
and the 15 vignettes. `.github/workflows/tests.yml` runs them plus a mock end-to-end run and `kb_tools.py check` on every push.
## API key setup
On the first run without `--mock-llm`, the program asks for the provider (`anthropic` or `openrouter`), the API key
(hidden input) and the model id, then writes `.env` (git-ignored). See `.env.example`. To change them, edit or delete
`.env`.

**Cost cap:** `config.yaml` -> `cost_cap_usd` (default $3, per run). Before each call the projected cost is checked,
and the run stops hard if it would exceed the cap. Prices per model live in `config.yaml` -> `llm.prices_usd_per_mtok`.
`claude-haiku-5-5` costs $0.10 input / $0.50 output per MTok. It was read on 2026-12-01 from https://claude.com/pricing#api (the URL and date are
in `llm.prices_source`). Other models are null: the run refuses them unless you pass `--allow-unpriced`, and then the $ cap
cannot be enforced. **Token budget:** `max_total_tokens` (default 200000 per run) is always enforced, even when unpriced.

The LLM is used **only** for extraction (`cad/llm/extract.py`). Temperature is 0, the schema is closed with
enum-restricted ids, the output is validated, there is one retry, and the fallback is `unmapped`. A statement is matched against all
findings, but an answer only against the findings its action updates (plus demographics), which keeps the prompt small. Each call's size is
logged in `steps.jsonl`. An optional `gloss_en` gives the English meaning of a non-English span, for display only. Spans stay verbatim.

## Editing the KB
All medical content lives in `kb/*.yaml`. The engine validates it at start-up (`cad/kb.py`) and refuses to run on:
- unknown source/claim,
- a cited claim with status `to_verify`,
- unknown finding/hypothesis/plan ids,
- a lab without a unit,
- duplicate YAML keys.

Free-text conditions don't stop the run. They make the item inert and are listed as warnings in the report.

**Evidence-built KB (v0.2):** every claim in `sources.yaml` has a verbatim `quote` (≤25 words), `url` and `fetched_on`, or
an explicit `quote: PLACEHOLDER`. `kb/approach.yaml` is the published approach (safety → core → discriminating → lab). It
assigns each action's `phase`, and the loader refuses a mismatch. `always_ask` needs `always_ask_source` (a fetched claim), and the KB
allows at most 2. Items marked `review: {status: ai_draft}` were drafted by the AI build from fetched sources. They are listed in
`REVIEW_QUEUE.md` and badged "AI-drafted, pending physician review" in the report and UI. After editing the KB, run
`python scripts/kb_tools.py review-queue` and `python scripts/kb_tools.py corpus`; a test fails if you forget.

Two files were added by the software build. Neither contains medical judgement, and both need physician sign-off:
- `kb/_placeholders.yaml`: inert stubs for ids the draft KB references but does not define (`F_GLUCOSE_LOWERING_DRUG_ACCESS`,
  `V_HR/V_SBP/V_DBP`, `H_PANIC_DISORDER`, `P_TLOC_INITIAL`). Replace each with a real entry in the main file, then delete the stub.
- `kb/_draft_machine_conditions.yaml`: literal machine translations of free-text fields. It covers source `applies_when` /
  `do_not_use_when`, safety-net "when to show", and the value meant by categorical synonyms. Approve or edit each entry.
  `expr: null` = PLACEHOLDER.

Condition syntax (`when`, `gate`, `eligible_when`, `indication`, applicability):
`F = v`, `F in [a, b]`, `F < n`, `F > n`, `H gated`, `H in output`, `AND`, `OR`, parentheses, `TRUE`/`FALSE`.
- For a boolean finding, `uncertain` means "present, but the patient hedged".
- An unknown finding never matches `absent`.
- Engine demographics `D_AGE` and `D_SEX` come from the statement.

Labs: fill `kb/labs.yaml` from the organizer's list. Each lab with a unit becomes an action `A_L_<id>`, which is
eligible only when `indicated_when` holds.

## Reading a trace
Each run writes `runs/<timestamp>/`:
- `report.html`: DDx, plan, safety-net, uncertainty ledger, counterfactuals, dropped lines, manifest;
- `transcript.json`: every extraction, for replay;
- `manifest.json`: model id, KB hash, engine version, actions, stop_reason, phases, intake, tokens/cost, report sha256;
- `steps.jsonl`: one line per pipeline step (intake, kb_load, lang_detect, normalize, extract [llm/code], validate,
  store_update, safety_rules, applicability, scoring, gates, plan, select, ask, stop, audit, render), with an input hash and summary,
  output summary, rule ids, tokens, cost and ms. The UI shows it as "Pipeline log".

Every output line has a collapsible **Trace**:
```
«نصف شب» → F_EPISODE_TIMING=present(wakes_from_sleep), «دلهره» → F_DREAD=present → R_NOCT_PANIC_01 → S_CRASKE_2005/C1 ✓
 patient words           finding (state)                                              rule            source/claim  applicable
```
- Answers show as `[Q2 A_H_RELIEF_EATING: question → answer]`.
- `gate:H_x` links show why a hypothesis entered the DDx. `indication:P_x` / `show_when:SN_x` show why a plan step or
  advice was emitted. Upstream chains are nested under them.
- ✗ / "NOT applicable" means the source's `applies_when` failed. Such a rule does not fire, and the event is listed
  under *Uncertainty ledger -> Applicability rejections*.
- The **audit gate** (`cad/audit.py`) removes any line whose chain lacks a patient span, a rule/gate, a claim-level
  citation with a citable status, or applicability. Removed lines appear under *Lines dropped by the audit gate* with
  the reason.

How the selector works: actions are taken in algorithm order, phase by phase (safety → core → discriminating → lab). The
selector picks from the lowest phase that still has an action with A>0 or `always_ask`. Inside a phase it ranks by
U(a) = D x A x C − B, a heuristic, **not** information gain. D counts pairs already in the DDx fully, and pairs that an answer would
bring in at `reachable_pair_weight`. Ties go round-robin over the approach's hypothesis groups. A is found by simulating each
possible answer and checking whether it changes the pathway, DDx membership/priority, the indicated plan/tests or the
safety-net. The run stops when no eligible action can change any of those (`decision_stable`), or after 5 actions.

Open PLACEHOLDER items are listed in `PLACEHOLDERS.md`.