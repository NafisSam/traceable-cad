# Changelog

## v0.4

- Select questions with four deterministic strategies: red-flag priority, must-not-miss coverage,
  differential separation and leader confirmation. Record the strategy, reason and ranked candidates
  in the pipeline log, HTML report, terminal and interview UI.
- Compile illness-script cells into traced ordinal scoring rules. Use feature prerequisites for follow-ups
  and map categorical exam and lab outcomes into findings. An indeterminate lab result stays unknown.
- Route indicated plan steps through the current differential's next_steps, with the safety-rule override.
- Generate the physician review matrix, review queue and fetched excerpt corpus.
- Test answer-dependent question order, follow-ups and exam/lab selection.

## Phase 1 — Fixes + UI (BUILD_SPEC v3 §1)
- **Intake** (§1.1): `age`, `sex` (female/male/other) and `language` (auto/fa/en). The extractor prefills D_AGE / D_SEX from the
  statement, and intake values override it with origin `intake`. The CLI has `--age/--sex` flags and asks for anything still
  missing before action 1. The API and UI require both fields. Vignettes may carry `intake:`.
- **Applicability is three-valued**: when a source's `applies_when` is undecidable only because a demographic is missing, the
  rule still fires. Its chain is marked `applicability: unknown (missing D_AGE)`, the line is kept with a warning, and
  the case is listed in the ledger. Safety rules are never dropped for a missing demographic.
- **Phased selection** (§1.2): every action has a `phase` (safety → core → discriminating → lab) and an optional
  `always_ask`. The selector picks from the lowest phase that has an action with A>0 or `always_ask`, and ranks by U inside it.
  The selection trace records the phase, the phase reason and a per-phase status, and the stop reason and report list which
  phases were exhausted and why.
- **always_ask guard** (owner amendment): an always_ask action must cite `always_ask_source` = a claim with a fetched verbatim
  `quote`, and the whole KB may have at most 2. Both rules are KB validation errors.
- **Token budget** (owner amendment): `config.yaml -> max_total_tokens: 200000`. CostMeter enforces it before and after
  each call, even with `--allow-unpriced`.
- **Web UI at `/`** (§1.3, vanilla HTML/JS, no new deps):
  - A pinned Case banner showing the default case from `config.yaml -> default_case`.
  - Start, interview and result screens, the findings ledger, "Why this question?", the source viewer and downloads.
  - The UI and API never answer on their own: `Answer` accepts only `{answer}` and forbids extra fields.
  - New endpoints `/config`, `/prefill`, `/sources/{id}` and `/sessions/{id}/files/{name}`.
  - `scripts/serve.ps1` opens `/`, and there is a new `scripts/serve.sh`.
- **KB hygiene** (§1.4): fixed the duplicate `status:` in `S_NICE_CG113` (source-level status is now verified_secondary).
  `--kb-lenient` is no longer needed by any script, doc, test or CI step. It is kept only as a hidden escape hatch.
- Tests: 72 passing, with new coverage for intake, applicability-unknown, phases, always_ask, the token budget, the UI endpoints
  and the no-auto-answer API guard.
- Known limitation at the end of Phase 1: the real KB has no `core` actions yet, because those come from fetched sources in Phase 2.
  So «نصف شب از خواب پریدم» still gets few questions.

## Phase 2 — Evidence-built KB (BUILD_SPEC v3 §2)
- **Sources fetched on 2026-12-01:**
  - NICE CG113 and CG109, read in the built-in browser because NICE refuses automated fetches.
  - MSD Manual "Panic Attacks and Panic Disorder".
  - StatPearls "Panic Disorder" (NBK430973).
  - Craske 2017, Nat Rev Dis Primers (PMC11009418, Table 1: differential).
  - AASM 2017 OSA full text (PMC5337595).
  - Endotext "Non-Diabetic Hypoglycemia" (NBK355894).
  - AAFP palpitations 2024 (abstract and SORT table).
  - PubMed abstracts: Craske 2005, Cryer 2009, Kapur 2017, Lenders 2014, Dizon 1999, Royant-Parola 2026, Lopez 2023 and Mainieri 2023.
- Every claim in `kb/sources.yaml` now has a verbatim quote of ≤25 words, a URL and `fetched_on`, or an explicit `quote: PLACEHOLDER`.
  New claims are marked `review: {status: ai_draft}`. Excerpts are in `kb/corpus/<source_id>.md`, which the Source viewer shows.
- `kb/approach.yaml` holds the published approach as an ordered algorithm (safety → core → discriminating per hypothesis → tests).
  The loader assigns each action's phase from it and refuses a mismatch.
- **Hypotheses:** each one is in scope only because a fetched source lists it as a differential (`differential_source`), and each has `prove` and
  `how_to_rule_out`. H_ARRHYTHMIA got `prove`. Added: H_PANIC_DISORDER (real), H_OSA, H_SUBSTANCE_OR_WITHDRAWAL, H_THYROTOXICOSIS,
  H_NOCTURNAL_SEIZURE, H_PARASOMNIA and H_PHEOCHROMOCYTOMA (gated, second tier). Not added, for lack of a source: H_ANEMIA, H_PE.
- **Actions:** 21 atomic history actions in fa and en, with `phase`, `updates`, `separates` and `source`. A_H_SUBSTANCE_USE is the one
  `always_ask` item (NICE CG113 1.3.2). A_E_PULSE_BP is split into A_E_HR, A_E_SBP and A_E_DBP, which stay inert PLACEHOLDERs because no threshold source was found.
- **Rules:** 23 new ordinal rules (−2..+2, with `basis`; no likelihood ratios), so every action's finding is used by a rule.
- **Plan and safety-net:**
  - Plan: P_TLOC_INITIAL (real), P_MIN_INVESTIGATIONS, P_ECG, P_TSH_ROUTINE, P_OSA_TESTING, P_NOCTURNAL_EVENT_STUDY,
    P_SUBSTANCE_REVIEW and P_PHEO_SECOND_TIER, all with IF/THEN branches and `must_not` in fa and en.
  - Safety-net: SN_CHEST_PAIN and SN_SEIZURE_FEATURES added, and SN_LOC fixed.
- **Report and UI:** an "Unexplained findings — needs clinician review" section (present findings that no included hypothesis
  accounts for, plus unmapped phrases), an "AI-drafted, pending physician review" badge, and how-to-rule-out items.
- `labs.yaml`: CBC, iron, LFT and renal labs added as PLACEHOLDER candidates (`organizer_list: pending`). A lab without a reference range is
  `indeterminate`, never normal.
- `scripts/kb_tools.py` generates `REVIEW_QUEUE.md` (177 rows) and `kb/corpus/`. Its `check` command is a test.
- Results:
  - Official case (mock): Q1 LOC, Q2 peak within minutes, Q3 substances, Q4 eating relieves, Q5 palpitations.
    DDx: hypoglycemia +2, nocturnal panic +1, arrhythmia 0.
  - «نصف شب از خواب پریدم» (30 F): 5 questions, DDx = hypoglycemia, plan = P_HYPO_CAPTURE.
- Tests: 84 passing.

## Phase 3 — Micro-step traceability + LLM efficiency (BUILD_SPEC v3 §3)
- `runs/<ts>/steps.jsonl` has one JSON line per pipeline step:
  - Steps logged: kb_load, lang_detect, normalize, extract (kind `llm`, `code` or `replay`), validate, store_update, intake,
    safety_rules, applicability, scoring, gates, plan, select, ask, stop, audit and render.
  - Each line carries seq, an input hash and summary, an output summary, rule_ids, tokens, cost_usd and ms.
  - The web UI shows the file as "Pipeline log", and it is downloadable.
- `gloss_en` is an optional field per extracted finding: the English meaning of a non-English span. The input stays the original text, and spans
  stay verbatim. The gloss appears next to spans in traces, the report and the UI ledger.
- `allowed_ids(kb, action)`: a statement is matched against every finding, but an answer only against the action's `updates` plus demographics.
  The LLM prompt for an answer is now less than a third of the statement prompt, and every call's size is logged
  (`prompt_chars`, `allowed_ids`). The mock extractor follows the same rule.
- Prices: `claude-haiku-5-5` = $0.10 input / $0.50 output per MTok (prompts ≤100K tokens), read on 2026-12-01 from the official
  pricing page https://claude.com/pricing#api (recorded in `config.yaml -> llm.prices_source`). Other models stay null and need
  `--allow-unpriced`. The `max_total_tokens` budget always applies.
- Tests: 88 passing (steps.jsonl, allowed_ids, gloss and prompt-size logging with a fake LLM client, no network).

## Phase 4 — Eval + docs (BUILD_SPEC v3 §4)
- **15 vignettes** in `eval/vignettes/`, each with scripted answers and `expected: PLACEHOLDER` for the physician:
  official case, true nocturnal panic, hypoglycemia, arrhythmia, OSA, substance/withdrawal, thyrotoxicosis, seizure,
  Persian negation, Finglish, unknown≠absent, missing age, noisy lab, early stop, LOC uncertain.
  `eval/run_eval.py` now applies `intake:` and the extractor prefill.
- **Selector refinements**, found while running the vignettes:
  - D now also counts a `separates` pair that some answer would bring into the DDx, weighted by
    `selector.reachable_pair_weight` (0.5, an engineering default).
  - Ties inside a phase go round-robin over the approach's hypothesis groups, so one hypothesis cannot use up all 5 questions.
  - The official case still asks LOC (Q1) and eating (Q4).
- **Mock extractor:** plain-language en and Finglish synonyms (the vocabulary, not medical content). It no longer splits "3.1" into two clauses, and
  an answer can only set the findings its action updates.
- **Tests:** 111 passing. New coverage: the vignettes (end-to-end runs with complete traces, Persian negation, unknown≠absent,
  missing age → applicability unknown, LOC uncertain → TLOC pathway, noisy lab unit, early-stop phases) and evidence
  (every cited claim quoted, every action updates a finding used by a rule).
- **Docs:** README now has "How to run the interview" first, plus the UI/API table, the evidence-built KB, steps.jsonl, prices and token budget.
  PLACEHOLDERS.md was rewritten for v0.2. `REVIEW_QUEUE.md` has 177 rows. CI also runs `kb_tools.py check` and a short-statement run.
- **Not done:** the real-key runs (approved by the owner) could not be made, because there is no `.env` with an API key in the worktree or the
  main checkout. Commands for the owner are in the final summary.

## v0.3 — Physician review changes
1. **Default case:** the statement now says «ولی بیهوش نشدم» (in config.yaml and official_case.yaml). F_ACTUAL_LOC is read as absent
   from the statement, so A_H_ACTUAL_LOC is no longer asked; a test checks this. Its scripted answer was removed.
2. **De-anchoring** (basis: physician_opinion + S_CRYER_2009/C1):
   - A hypothesis reaches +2 only with exam/lab evidence or ≥2 independent history findings from different rules. Otherwise it is capped
     at +1, and the cap shows in the trace and report.
   - R_HYPO_WHIPPLE_01 is now +1.
   - Coverage-first in the discriminating phase: an untested gated must-not-miss/high-urgency hypothesis comes first,
     and the reason is recorded in the selection.
3. **"Considered, not prioritised":** every KB hypothesis outside the DDx, with a traced reason: gate not met (which finding is unknown,
   or which answer refuted it), blocked, or out of scope. The DDx itself stays gated-only.
4. **Mandatory steps:** a plan step is `mandatory: true` only with a fetched `mandatory_source`, which is validated: P_MIN_INVESTIGATIONS
   (NICE CG113 1.3.6) and P_TLOC_INITIAL (NICE CG109 1.1.2.2). A new section, "Not indicated now (and why)", lists the steps and labs that did not fire and their unmet indications.
5. **Labs:** a reference range typed with the value ("(12-16)", "ref 12-16", "reference range: 12 to 16") is used first, then labs.yaml,
   otherwise the result is indeterminate.
6. **Audit:** a line whose only problem is a false source scope (e.g. SN_LOC when LOC is absent) is "not triggered", not "dropped".
7. **REVIEW_QUEUE.md** is sorted by impact (tier 1 official-case output = 36, tier 2 used by a rule/plan = 115, tier 3 = 26) and has a ✓ column.
- Tests: 123 passing.
