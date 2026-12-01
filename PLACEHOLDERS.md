# Open PLACEHOLDER items (as of build 0.2, 2026-12-01)

Each item below needs the physician (P), the team (T) or the organizer (O).
The items marked **⚠** change what the system outputs today.
AI-drafted medical content (BUILD_SPEC v3 Phase 2) is **not** a placeholder. It is sourced and quoted, and it is listed
row by row in `REVIEW_QUEUE.md` for approval.

## Resolved in v0.2 (kept for the record)
- `S_NICE_CG113` duplicate `status:` key: fixed. `--kb-lenient` is no longer needed anywhere.
- H_ARRHYTHMIA had no `prove` claim, so it was always dropped. It now has `prove` (S_NRDP_ANXIETY_2017/C8).
- SN_LOC had no claim id and no show_when. It now cites S_NICE_CG109/C5 with a draft show_when.
- P_TLOC_INITIAL, H_PANIC_DISORDER, F_GLUCOSE_LOWERING_DRUG_ACCESS and V_HR/V_SBP/V_DBP were stubs. They are now real (AI-drafted) entries.
- P_PANIC_CARE had a free-text indication. The indication is now machine-readable.
- A missing age silently disabled sources. Now an unknown demographic gives `applicability: unknown (missing D_AGE)`:
  the line is kept and flagged, the case is listed in the ledger, and safety rules are never dropped. The UI and API also require age and sex.
- "How to rule out" was missing. Every hypothesis now has `how_to_rule_out` with a source claim.
- Persian text for plan, branches, `must_not`, prove and rule-out: written (AI-drafted, needs a translator's check).

## Blocking / safety-relevant
1. **⚠ P — Gate citation policy (draft):** a DDx line's gate is traced to the hypothesis' **first `prove` claim**. Confirm,
   or add an explicit `gate_source` per hypothesis. (`differential_source` now records why the hypothesis is in scope.)
2. **⚠ P — Review every AI-drafted item** in `REVIEW_QUEUE.md`. Report lines that depend on them carry the badge
   "AI-drafted, pending physician review".
3. **⚠ P — NICE CG113 date:** the page fetched on 2026-12-01 says "Last updated: 15 June 2020". The v0.1 note about an April 2026
   renumbering was not confirmed. The recommendation numbers used (1.3.2, 1.3.6, 1.3.9, 1.3.12, 1.3.20, 1.3.25, 1.3.36) match
   that page.
4. **⚠ P — CG113 applicability (draft):** extended to `D_AGE > 17 AND (H_PANIC_DISORDER in output OR H_PANIC_ATTACK_NOCTURNAL in
   output)`, reading "(... or panic attacks)" and rec 1.3.6 as covering a panic attack. Confirm.
5. **P — SN_LOC for pure presyncope:** the advice is shown for near-fainting, but its CG109 claim applies only when LOC is present
   or uncertain. So for "felt faint, did not faint" the line is dropped by the audit gate (visible under dropped lines).
   Decide whether another source should back it.

## Claims without a fetched quote (`quote: PLACEHOLDER`)
6. P — `S_ACC_SYNCOPE_2017/C1` (status to_verify, not cited): the full text was not opened.
7. P — `S_AAFP_PALP_2024/C1` (the "about 40%" figure): not found in the abstract or SORT text that were fetched. Not cited by any rule.
8. P — `S_AAFP_FPE_2026_PALP/C1`: the page was not fetched. Not cited by any rule. S_AAFP_PALP_2024/C2 carries the fetched ECG recommendation.
9. P — `S_ENDOTEXT_HYPO/C1` (Whipple threshold <55 mg/dL): NBK355894 mentions <55 mg/dL only as a 72-h fast end-point
   in men. Not cited by any rule.
10. P — `S_DSM5TR` claims are quoted from MSD Manual's account of DSM-5-TR (`quote_via: S_MSD_PANIC`), not from the manual itself.

## Not added (no fetched source supports them for this presentation)
11. P — **H_ANEMIA**: no fetched source lists anemia as a differential of panic-like or nocturnal awakening episodes.
12. P — **H_PE**: StatPearls lists pulmonary embolism in the panic-disorder differential, but there is no trigger finding in
    the KB, and S_AHA_PE_2026 has no claims or machine applicability.
13. P — Thyroid: the ATA 2016 guideline abstract (PMID 27521067) was fetched but has no usable sentence. TSH testing is cited from
    S_NRDP_ANXIETY_2017/C4.

## Labs (`kb/labs.yaml`, `organizer_list: pending`)
14. O/P — L_CBC_DIFF, L_IRON_PROFILE, L_LFT, L_RENAL are candidates. **Reference ranges and `indicated_when` are PLACEHOLDER**
    because the MSD reference-range page did not expose the table and no fetched source gives an indication for this presentation. They are never
    eligible, and any value is interpreted as `indeterminate` (never "normal"). Fill them from the organizer's list.
15. O — `L_TEMPLATE` is kept as the template. TSH is a plan step (P_TSH_ROUTINE), not a lab action, until the organizer's list arrives.

## Exam items
16. P — `A_E_HR`, `A_E_SBP`, `A_E_DBP` (split from A_E_PULSE_BP) are inert PLACEHOLDER actions, because no fetched source gives a threshold
    for this presentation, so no rule can use V_HR/V_SBP/V_DBP.

## Draft machine translations (`kb/_draft_machine_conditions.yaml`)
17. P — Approve every `applies_when` / `do_not_use_when` / `safety_net_show_when` expression. `expr: null` (never applicable):
    S_AHA_PE_2026, S_PHYSICIAN. System-scope sources (MSD, StatPearls, Nat Rev Dis Primers) use `TRUE`.
18. P/linguist — Categorical synonym map: `F_EPISODE_TIMING.wakes_from_sleep` ← «از خواب پریدم», «نصف شب».

## Selector / engineering
19. T — Selector constants in `config.yaml` (C: history 0.9 / exam 1.0 / lab 1.0; B: low 0.1 / medium 0.3 / high 0.6) are
    engineering defaults. `lab_default_burden: medium` is a PLACEHOLDER.
20. T — The 5-action cap and strict phase order: the official case uses Q1 safety, Q2–Q3 core, Q4–Q5 discriminating. More
    core items would crowd out the discriminating questions.

## Organizer / operations
21. T — LLM prices in `config.yaml`: see the Phase 3 entry in CHANGELOG.md. Unpriced models need `--allow-unpriced`, and the token budget
    `max_total_tokens` is always enforced. Confirm the exact OpenRouter id for the Gemma model.
22. P — v0.1 rules keep `review.status: draft`. v0.2 items have `ai_draft`.

## Eval
23. P — `expected` is PLACEHOLDER in every vignette (physician scores blind first). Check the wording of the scripted answers.
