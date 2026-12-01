# Open PLACEHOLDER items (as of build 0.1.0, 2026-11-24)

The software adds no medical content. Each item below needs the physician (P), the team (T) or the organizer (O).
The items marked **⚠** change what the official case outputs today.

## Blocking / safety-relevant
1. **⚠ P — `sources.yaml` S_NICE_CG113 has `status:` twice** (`verified_secondary`, then `verified_primary`). The KB is refused until this is fixed (`--kb-lenient` keeps the last value).
2. **⚠ P — H_ARRHYTHMIA has no `prove` claim.** Its gate has no claim-level citation, so the audit gate **drops this must-not-miss item** from every output. Add `prove` (or a dedicated gate citation).
3. **⚠ P — Gate citation policy (plan Q4, draft):** a DDx line's gate is traced to the hypothesis' **first `prove` claim**. Confirm, or add an explicit `gate_source` per hypothesis.
4. **⚠ P — SN_LOC** cites `S_NICE_CG109` without a claim id, and has no machine "when to show" condition. It is **never shown**. Add a claim id and fill `safety_net_show_when.SN_LOC` in `kb/_draft_machine_conditions.yaml`.
5. **⚠ P — P_TLOC_INITIAL** (forced by R_SAFETY_LOC_UNCERTAIN_01) is a stub with no text or source. When LOC is present/uncertain, the TLOC pathway fires but the plan step is dropped. Also define what pathway `TLOC` means for the output.
6. **⚠ P — P_PANIC_CARE** indication contains free text (`acute physical causes addressed`), so it never fires. Also, CG113's `applies_when` ("adults with GAD or panic disorder") requires H_PANIC_DISORDER, which is a stub.
7. **P — Missing age disables sources.** Draft applicability uses `D_AGE`. If the statement gives no age, sources with an age condition don't apply, so their rules (including the safety rule R_SAFETY_LOC_UNCERTAIN_01) do not fire. The event is logged. Decide whether that is acceptable.

## KB stubs (`kb/_placeholders.yaml`)
8. P — `F_GLUCOSE_LOWERING_DRUG_ACCESS` (used in the H_HYPOGLYCEMIA gate), `V_HR`, `V_SBP`, `V_DBP` (units?), `H_PANIC_DISORDER`, `P_TLOC_INITIAL`.
9. P — Hypotheses and findings listed in the KB comments are not yet written: H_OSA, H_SUBSTANCE_OR_WITHDRAWAL, H_THYROTOXICOSIS, H_NOCTURNAL_SEIZURE, H_ANEMIA, H_PHEOCHROMOCYTOMA, H_PE; F_SNORING_WITNESSED_APNEA, F_STIMULANT_OR_DRUG_USE, … (see `findings.yaml`).

## Draft machine translations (`kb/_draft_machine_conditions.yaml`)
10. P — Approve every `applies_when` / `do_not_use_when` expression. `expr: null` (never applicable): S_KAPUR_2017, S_NRDP_ANXIETY_2017, S_AHA_PE_2026, S_PHYSICIAN.
11. P — `SN_HYPO_CHECK` is shown when `H_HYPOGLYCEMIA in output` (draft).
12. P/linguist — Categorical synonym map: `F_EPISODE_TIMING.wakes_from_sleep` ← «از خواب پریدم», «نصف شب».

## Missing fields the output format needs
13. P — "How to rule out" is missing for every hypothesis; only `rule_out_limits` exists.
14. P/translator — Persian text is missing for plan `do`/branches/`must_not`, `prove.how` and `rule_out_limits`. The fa report shows the English text tagged `[EN — PLACEHOLDER fa]`.
15. P — `S_PHYSICIAN` has no claims and status `n/a`. It is cited by A_E_PULSE_BP.

## Selector consequences of the current draft KB
16. P — No rule uses `F_HOURS_SINCE_MEAL`, `V_*` or `F_PALPITATIONS` as a finding to update. So `A_H_HOURS_SINCE_MEAL` and `A_E_PULSE_BP` can never change the decision, and are never asked.
17. P — `A_E_PULSE_BP` asks for pulse **and** blood pressure (3 findings). Should it be split to follow "one action = one item"?
18. T — Selector constants in `config.yaml` (C: history 0.9 / exam 1.0 / lab 1.0; B: low 0.1 / medium 0.3 / high 0.6) are engineering defaults. `lab_default_burden: medium` is a PLACEHOLDER.

## Organizer / operations
19. O — `labs.yaml` holds only `L_TEMPLATE`. Fill it from the organizer's lab list (unit, alt_units, ref_range, noise_band, yields_findings, indicated_when, source).
20. T — LLM prices in `config.yaml` are null (unverified). Confirm the exact OpenRouter id for the Gemma model.
21. P — Every rule has `review.status: draft`, or no review at all.

## Eval
22. P — Three adversarial vignettes are PLACEHOLDER: Persian negation, unknown≠absent, LOC uncertain. README asks for 15–20 vignettes in total (noisy labs, early stop, …).
23. P — `official_case.yaml`: `expected` is PLACEHOLDER; check the wording of the scripted answers.
