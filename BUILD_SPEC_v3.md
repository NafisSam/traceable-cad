# BUILD_SPEC v3 — traceable-cad (read fully before coding)

You are working in the existing repo `traceable-cad` (Python 3.11, FastAPI, pydantic, YAML KB). Keep the
architecture: deterministic engine; the LLM is used ONLY for extraction. Do NOT git commit or push — the owner
pushes after testing. Work in 4 phases; after EACH phase run `python -m pytest -q` and the mock demo, write a short
entry in `CHANGELOG.md`, then continue.

## Observed bug (must be fixed first)
Input «نصف شب از خواب پریدم» (no age) -> 0 questions asked, empty output, 3 lines dropped:
`S_CRYER_2009/C1: not applicable (applies_when false: D_AGE > 17 ...)`.
Root causes:
1. Missing demographics silently make every age-gated source inapplicable.
2. Actions are only eligible when a specific finding is already present; there are no "opening" questions, so a
   short statement gives the selector nothing to ask.
3. A=0 for every action because the thin KB has no rule that any answer could change.

---

## Phase 1 — Fixes + UI (ship this first)

### 1.1 Intake (demographics are NOT one of the 5 actions)
- Intake fields: `age` (int), `sex` (female/male/other), `language` (auto/fa/en). Prefill from the statement by the
  extractor (D_AGE, D_SEX); the user can correct them. If age or sex is still missing, the CLI asks before action 1
  and the UI requires them. Origin in traces: `intake`.
- Applicability: an unknown demographic must never silently drop a line. If still unknown, mark the chain
  `applicability: unknown (missing D_AGE)` and show it in the ledger; do not drop safety rules.

### 1.2 Phased action selection (algorithm order, not only U)
Add `phase` to every action: `safety` -> `core` -> `discriminating` -> `lab`.
- `core` actions are the guideline-defined characterisation of a panic-like episode (see Phase 2). They are
  eligible from the start (`eligible_when: TRUE` unless already known) so a 1-line statement always gets questions.
- Selector: choose from the lowest phase that still has an action with A>0 or with `always_ask: true`
  (a source-backed must-ask item); inside a phase use U = D x A x C - B. Record the phase and the reason in the
  selection trace. Stop only when all phases are exhausted/stable or 5 actions are used.
- When the selector stops early, the report must say which phases were exhausted and why.

### 1.3 Web UI at `/` (simple, no build step, no new dependencies)
Single static page served by `cad.api` (vanilla HTML/CSS/JS, RTL when lang=fa, Vazirmatn via system fallback is fine):
0. Default case: the official case (statement from README "Sample case", age 30, sex female, lang fa) is
   loaded from `config.yaml -> default_case` and shown as a pinned "Case" banner at the TOP of every screen
   (start, interview, result). All questions and answers refer to it. A small "Use a different case" link
   lets the user replace it; otherwise it cannot change mid-interview.
   The UI NEVER answers questions itself: no scripted answers, no auto-fill, no vignette answers in the UI or
   API. Every answer is typed by the human (the judge playing the patient). Scripted answers stay CLI/eval-only.
1. Start screen: the case banner (prefilled statement, age, sex, language), provider badge (mock / LLM model id), "Start".
2. Interview screen: one question at a time, counter `Q n/5`, phase label, answer box, "Send".
   Collapsible "Why this question?" = chosen action, U/D/A/C/B, the 2 rejected actions with reasons, source.
   Side panel: live findings ledger (present / absent / unknown) with the patient span for each.
3. Result screen: DDx table (priority -2..+2, urgency, for/against, prove, rule-out), conditional plan tree,
   safety-net, dropped lines, uncertainty ledger. Every line has an expandable trace; every source id opens a
   "Source viewer" (citation, claim, verbatim quote, locator, URL/DOI, status). Buttons: download report.html,
   transcript.json, steps.jsonl, manifest.json. "New case" button.
- `scripts/serve.ps1` opens `http://127.0.0.1:8000/` (not /docs). Add `scripts/serve.sh`.
- README: "How to run the interview" section first, with screenshots-free step list.

### 1.4 KB hygiene (non-medical)
- Fix the duplicate `status:` key in `S_NICE_CG113` (keep the claim-level status; source-level status = verified_secondary).
- Remove the need for `--kb-lenient` in all scripts/docs.

---

## Phase 2 — Evidence-built KB (real sources, real algorithm)

Goal: the questions, differential and plan follow a published approach, not our guesses. You MAY now write
medical content, but ONLY under these rules:
- Every new/changed medical item cites a claim that you actually fetched in this session (web fetch / PubMed /
  official guideline page). Store in `kb/sources.yaml`: citation, URL or DOI/PMID, locator (section/recommendation/
  table), a verbatim quote of <=25 words, `fetched_on`, and `status: ai_draft`. No quote you did not read = no claim.
- Never cite from memory. If you cannot fetch a source, mark the item `PLACEHOLDER` and list it.
- Each claim must have `applies_when` (population/scope). Respect it.
- Every new item gets `review: {status: ai_draft}`. Generate `REVIEW_QUEUE.md`: one row per new item
  (file, id, claim, quote, URL) so the physician can approve/reject fast. The report shows an "AI-drafted,
  pending physician review" badge on lines that depend on ai_draft items.
- Ordinal weights only (-2..+2) with `basis`; never invent likelihood ratios or percentages.

### 2.1 Source search order (fetch, read, quote)
1. NICE CG113 (panic disorder; rec on minimum investigations to exclude physical causes; current numbering).
2. DSM-5-TR panic attack / panic disorder criteria and listed medical/substance exclusions (via a reliable
   secondary such as StatPearls/NCBI Bookshelf or MSD Manual Professional if the manual is not accessible).
3. MSD Manual Professional "Panic attacks and panic disorder"; StatPearls "Panic disorder" (NCBI Bookshelf).
4. Craske & Tsao 2005 (nocturnal panic, PMID 15893248) and other PubMed reviews on nocturnal panic differential.
5. Mimic-specific: Endocrine Society hypoglycemia 2009 (PMID 19088155); AASM OSA diagnostic testing 2017
   (PMID 28162150); AAFP palpitations 2024 (PMID 39283849); thyroid (ATA hyperthyroidism guideline);
   pheochromocytoma (Endocrine Society 2014 guideline); nocturnal seizures / parasomnia vs nocturnal panic;
   substance/caffeine/alcohol withdrawal; anemia work-up only if a source supports it for this presentation.
6. Before adding a hypothesis, find a source that lists it as a differential of panic-like or nocturnal
   awakening episodes. If none, do not add it.

### 2.2 What to build from those sources
- `kb/approach.yaml`: the published approach as an ordered algorithm: safety checks -> core characterisation
  -> discriminating questions per hypothesis -> targeted tests. Each node: question/action id, source claim.
  Actions get `phase` from this file.
- Hypotheses (each with gate, urgency, prove, how_to_rule_out, rule_out_limits, sources): at minimum review/
  extend H_PANIC_ATTACK_NOCTURNAL, H_PANIC_DISORDER (blocked <1 month), H_HYPOGLYCEMIA, H_ARRHYTHMIA (add
  `prove`), plus source-supported: H_OSA, H_SUBSTANCE_OR_WITHDRAWAL, H_THYROTOXICOSIS, H_NOCTURNAL_SEIZURE,
  H_PARASOMNIA, H_PHEOCHROMOCYTOMA (gated), H_ANEMIA (only if sourced). Add `how_to_rule_out` to all.
- Atomic actions (one question / one exam item / one lab) for each discriminating feature, with fa + en text,
  `updates`, `separates`, `phase`, `source`. Split A_E_PULSE_BP into single items.
- Rules for every finding an action updates (otherwise the action is useless to the selector).
- Plan steps with IF/THEN branches and `must_not`, safety-net items with triggers — all with fa + en text.
- An "unexplained findings" section in the report: present findings no included hypothesis accounts for, and
  `unmapped` phrases -> "needs clinician review". This is how the system stays honest when the diagnosis is
  not one we anticipated. Never invent a hypothesis at runtime.
- `labs.yaml`: keep L_TEMPLATE; add CBC with differential, iron profile, LFT, renal function as candidates
  (units, reference ranges from a fetched source, `indicated_when` from a fetched source). Mark
  `organizer_list: pending` — the official list may change.

### 2.3 Runtime evidence (no live search at runtime)
- `kb/corpus/<source_id>.md`: the fetched excerpts used (short verbatim quotes + locator + URL). The Source viewer
  shows these. Runtime never calls the web: answers must be reproducible and traceable.

---

## Phase 3 — Micro-step traceability + LLM efficiency
- `runs/<ts>/steps.jsonl`: one line per pipeline step: seq, step (intake, kb_load, lang_detect, normalize,
  extract[llm], validate, store_update, safety_rules, applicability, scoring, gates, plan, select, ask, stop,
  audit, render), kind (code|llm), input hash/summary, output summary, rule_ids fired, tokens, cost_usd, ms.
  Shown in the UI as "Pipeline log".
- Extraction schema: optional `gloss_en` per finding (English meaning of the verbatim span). Input stays the
  original text; spans stay verbatim. Show gloss next to spans in traces.
- `allowed_ids(kb, action)`: for answers send only the findings the action updates (+ demographics); for the
  statement send all. Add a test. Log prompt size per call.
- `config.yaml`: put real prices only if you fetched them from the provider pricing page (record URL + date);
  otherwise keep null and keep `--allow-unpriced` documented.

---

## Phase 4 — Eval + docs
- 15 vignettes in `eval/vignettes/` with scripted answers: official case; true nocturnal panic; hypoglycemia;
  arrhythmia; OSA; substance/withdrawal; thyrotoxicosis; seizure; Persian negation; Finglish; unknown≠absent;
  missing age; noisy lab; early stop; LOC uncertain. `expected` = PLACEHOLDER for the physician.
- Tests: intake/missing age, phase selection asks >=1 question for a 1-line statement, UI endpoints, steps.jsonl,
  gloss, allowed_ids, every action updates >=1 finding used by a rule, every KB claim has a quote+URL.
- Update README (run interview first), PLACEHOLDERS.md, REVIEW_QUEUE.md.

## Definition of done
- `scripts/serve.ps1` -> browser opens `/`, a full interview runs with `--mock-llm` and with a real key.
- «نصف شب از خواب پریدم» with age 30, female -> at least 3 questions, a non-empty DDx and plan, every line traced.
- Official case runs end to end; no `--kb-lenient` anywhere; all tests pass.
- Final message: what changed per phase, test results, REVIEW_QUEUE size, remaining PLACEHOLDERS, and the exact
  git commands for the owner to commit and push (do not run them).
