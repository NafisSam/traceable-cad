# Review matrix

Generated from scripts.yaml for row-by-row physician review.
Record approval in each cell's review metadata. Weights are ordinal.

## H_PANIC_ATTACK_NOCTURNAL

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_DREAD<br>When F_EPISODE_TIMING in [wakes_from_sleep, both] | 1 |  | S_CRASKE_2005/C1 | Nocturnal panic (NP), waking from sleep in a state of panic, is a common occurrence among patients with panic disorder, with 44-71% reporting |
| [ ] | F_PEAK_WITHIN_MINUTES | 1 | -1 | S_STATPEARLS_PANIC/C1 | reaching a peak within minutes. Four or more of a specific set of physical symptoms accompany a panic attack. |
| [ ] | F_EVENT_AMNESIA<br>When H_PANIC_ATTACK_NOCTURNAL gated |  | 1 | S_CRASKE_2005/C2 | NP is a non-REM event that is distinct from sleep terrors, sleep apnea, nightmares or dream-induced arousals. |
| [ ] | F_SUBSTANCE_USE | -1 |  | S_MSD_PANIC/C3 | not be better explained by a general medical condition (such as hyperthyroidism or an acute coronary syndrome) or by substance use or withdrawal |

## H_PANIC_DISORDER

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_ANTICIPATORY_WORRY_1MONTH | 1 |  | S_MSD_PANIC/C5 | Persistent worry about having additional panic attacks or worry about their consequences (eg, losing control, going crazy) |

## H_HYPOGLYCEMIA

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_RELIEF_AFTER_EATING<br>When F_EPISODE_TIMING in [wakes_from_sleep, both] | 1 |  | S_CRYER_2009/C1, S_DIZON_1999/C1 | We recommend evaluation and management of hypoglycemia only in patients in whom Whipple's triad<br>Food ingestion relieved symptoms in 71% of patients; 39% reported weight gain. |
| [ ] | F_GLUCOSE_LOWERING_DRUG_ACCESS | 2 |  | S_CRYER_2009/C4 | Insulin or insulin secretagogue treatment of diabetes mellitus is the most common cause of hypoglycemia. |
| [ ] | F_HOURS_SINCE_MEAL<br>When F_EPISODE_TIMING in [wakes_from_sleep, both] |  | > 5: 1 | S_ENDOTEXT_HYPO/C3 | the details about timing (relationship to food ingestion, physical activities, day versus nocturnal time) |
| [ ] | F_L_GLUCOSE |  | low: 2, normal: -2 | S_CRYER_2009/C1 | We recommend evaluation and management of hypoglycemia only in patients in whom Whipple's triad |

## H_ARRHYTHMIA

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_PALPITATIONS | 1 |  | S_MSD_PANIC/C4, S_AAFP_PALP_2024/C2 | Common comorbid medical conditions include cardiac arrhythmias, hyperthyroidism, asthma, and chronic obstructive pulmonary disease (COPD).<br>All patients with palpitations should have a 12-lead ECG as part of the initial evaluation to screen for structural and ischemic heart disease |
| [ ] | F_CHEST_PAIN | 1 |  | S_NRDP_ANXIETY_2017/C8 | Cardiac disease (for example, angina, myocardial infarction or arrhythmia) Palpitations or chest pain Electrocardiogram |

## H_OSA

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_SNORING | 1 |  | S_KAPUR_2017/C3 | The examiner should pay particular attention to observations regarding snoring, witnessed apneas, nocturnal choking or gasping, restlessness, and excessive sleepiness. |
| [ ] | F_WITNESSED_APNEA_GASPING | 1 |  | S_KAPUR_2017/C3 | The examiner should pay particular attention to observations regarding snoring, witnessed apneas, nocturnal choking or gasping, restlessness, and excessive sleepiness. |
| [ ] | F_DAYTIME_SLEEPINESS<br>When F_SNORING = present OR F_WITNESSED_APNEA_GASPING = present | 1 |  | S_KAPUR_2017/C4 | excessive daytime sleepiness and at least two of the following three criteria: habitual loud snoring; witnessed apnea or gasping or choking |
| [ ] | F_E_OBESITY_NECK | 1 |  | S_KAPUR_2017/C5 | medical conditions associated with increased risk for OSA, such as obesity, hypertension, stroke, and congestive heart failure should be identified |
| [ ] | F_E_BP |  | high: 1 | S_KAPUR_2017/C5 | medical conditions associated with increased risk for OSA, such as obesity, hypertension, stroke, and congestive heart failure should be identified |

## H_SUBSTANCE_OR_WITHDRAWAL

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_SUBSTANCE_USE | 1 |  | S_NRDP_ANXIETY_2017/C2 | Clinical interview to determine whether the patient has a history of substance abuse or acute intoxication |
| [ ] | F_CAFFEINE_STIMULANT_USE | 1 |  | S_NRDP_ANXIETY_2017/C3 | Clinical interview to determine whether the patient has a history of caffeine or other stimulant |
| [ ] | F_ALCOHOL_SEDATIVE_WITHDRAWAL | 2 |  | S_NRDP_ANXIETY_2017/C2 | Clinical interview to determine whether the patient has a history of substance abuse or acute intoxication |

## H_THYROTOXICOSIS

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_HEAT_INTOLERANCE | 1 |  | S_NRDP_ANXIETY_2017/C10 | Heat intolerance, weight loss, tremor, palpitations, ocular signs (with Graves disease, an autoimmune cause of hyperthyroidism), panic attacks or persistent anxiety |
| [ ] | F_WEIGHT_LOSS | 1 |  | S_NRDP_ANXIETY_2017/C10 | Heat intolerance, weight loss, tremor, palpitations, ocular signs (with Graves disease, an autoimmune cause of hyperthyroidism), panic attacks or persistent anxiety |
| [ ] | F_E_TREMOR | 1 |  | S_MSD_HYPERTHYROID/C1 | Signs may include warm, moist skin, tremor, tachycardia, widened pulse pressure, and atrial fibrillation. |
| [ ] | F_E_RESTING_HR |  | high: 1 | S_MSD_HYPERTHYROID/C1 | Signs may include warm, moist skin, tremor, tachycardia, widened pulse pressure, and atrial fibrillation. |
| [ ] | F_E_THYROID_SIGNS | 2 |  | S_MSD_HYPERTHYROID/C2 | Graves disease (toxic diffuse goiter), the most common cause of hyperthyroidism, is characterized by hyperthyroidism and one or more of the following: Goiter Exophthalmos |
| [ ] | F_L_TSH |  | low: 2, normal: -2 | S_NRDP_ANXIETY_2017/C4 | Laboratory measurement of plasma thyroid-stimulating hormone; routine testing is indicated because thyroid disorders are relatively common |

## H_NOCTURNAL_SEIZURE

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_TONGUE_BITE | 2 |  | S_NICE_CG109/C3 | Refer people who present with 1 or more of the following features (that is, features that are strongly suggestive of epileptic seizures) |
| [ ] | F_POST_EVENT_CONFUSION | 1 |  | S_NICE_CG109/C3 | Refer people who present with 1 or more of the following features (that is, features that are strongly suggestive of epileptic seizures) |

## H_PARASOMNIA

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_EVENT_AMNESIA | 1 | -1 | S_LOPEZ_2023/C2 | involve non-stereotyped, clumsy behaviors with frequent amnesia |

## H_PHEOCHROMOCYTOMA

| ✓ | Feature | If present | If absent / outcomes | Source | Quote |
|---|---|---|---|---|---|
| [ ] | F_EPISODIC_HEADACHE<br>When F_PALPITATIONS = present | 1 |  | S_NRDP_ANXIETY_2017/C9 | Diaphoresis, headaches, palpitations, hypertension and panic attacks |
| [ ] | F_KNOWN_HYPERTENSION<br>When F_EPISODIC_HEADACHE = present | 1 |  | S_NRDP_ANXIETY_2017/C9 | Diaphoresis, headaches, palpitations, hypertension and panic attacks |
| [ ] | F_E_BP<br>When F_EPISODIC_HEADACHE = present |  | high: 1 | S_NRDP_ANXIETY_2017/C9 | Diaphoresis, headaches, palpitations, hypertension and panic attacks |
