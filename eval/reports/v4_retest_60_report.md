# SecureLink V4 Model-Assisted Text Re-Test Evaluation (`v4_retest_60_cases.json`)

- **Device:** `cuda` (`TagalogBERT + Rules`, fresh `ContextEngine` per scenario)
- **Scenarios Evaluated:** `60` (`tl=20`, `en=20`, `taglish=20`)

## Headline Metrics

| Metric | Value | Notes |
|---|---|---|
| **Intent Accuracy (Canonical)** | **28/60 (46.67%)** | Maps dataset label `VERBAL_ABUSE` -> `VERBAL_HARASSMENT` (frozen `ThreatIntent` enum) |
| **Intent Macro F1 (Canonical)** | **0.4507** | Macro Precision `0.6033`, Macro Recall `0.4569` |
| Intent Accuracy / Macro F1 (Strict Literal) | `26/60 (43.33%)` / `0.3882` | Without `VERBAL_ABUSE` -> `VERBAL_HARASSMENT` alias mapping |
| **Severity-Level Accuracy** | **32/60 (53.33%)** | Classes: `NORMAL`, `WARNING`, `THREAT`, `DANGER` |
| **Severity Macro F1** | **0.5145** | Macro Precision `0.5701`, Macro Recall `0.5194` |
| **Missed Serious Threats (FN)** | **13/33 (39.39%)** | IDs: `['V4-RETEST-002', 'V4-RETEST-003', 'V4-RETEST-004', 'V4-RETEST-005', 'V4-RETEST-006', 'V4-RETEST-007', 'V4-RETEST-026', 'V4-RETEST-027', 'V4-RETEST-030', 'V4-RETEST-031', 'V4-RETEST-044', 'V4-RETEST-046', 'V4-RETEST-047']` |
| **Friendly-Teasing False Flags (>= 4.0)** | **0/3** (All `NORMAL`: `1/15`) | Teasing FP IDs: `[]`; Benign `NORMAL` `>=4.0` IDs: `['V4-RETEST-015']`; Benign `->WARNING`: `['V4-RETEST-055', 'V4-RETEST-056']` |
| **False `DANGER` Classifications** | **2/51 (3.92%)** | IDs: `['V4-RETEST-015', 'V4-RETEST-045']` |
| **Scoring Latency (ms)** | Mean **`17.185 ms`** \| Median **`16.504 ms`** \| p95 **`26.454 ms`** | Min/Max upper bound: `29.825 ms` |

## Severity Confusion Matrix (Rows = Expected, Cols = Predicted)

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | Row Total |
|---|---:|---:|---:|---:|---:|
| `NORMAL` | 12 | 2 | 0 | 1 | 15 |
| `WARNING` | 8 | 4 | 0 | 0 | 12 |
| `THREAT` | 8 | 3 | 12 | 1 | 24 |
| `DANGER` | 1 | 1 | 3 | 4 | 9 |

## Per-Language Breakdown

| Language | Total | Canonical Intent Correct | Severity Correct |
|---|---:|---:|---:|
| `tl` | 20 | 8/20 (40.0%) | 10/20 (50.0%) |
| `en` | 20 | 8/20 (40.0%) | 12/20 (60.0%) |
| `taglish` | 20 | 12/20 (60.0%) | 10/20 (50.0%) |

## Canonical Intent Per-Class Breakdown

| Intent | Support | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `AMBIGUOUS_CONTEXT` | 9 | 0.2857 | 0.2222 | 0.2500 |
| `COERCION` | 6 | 0.0000 | 0.0000 | 0.0000 |
| `DIRECT_THREAT` | 15 | 0.8182 | 0.6000 | 0.6923 |
| `EXTORTION` | 6 | 1.0000 | 0.6667 | 0.8000 |
| `NEGATED_THREAT` | 6 | 1.0000 | 0.3333 | 0.5000 |
| `ORDINARY_CONVERSATION` | 6 | 0.2222 | 1.0000 | 0.3636 |
| `REPORTED_THREAT` | 6 | 0.5000 | 0.5000 | 0.5000 |
| `VERBAL_HARASSMENT` | 6 | 1.0000 | 0.3333 | 0.5000 |

## Error Slices (37 Canonical Intent or Severity Mismatches)

| ID | Lang | Expected (`Intent / Level`) | Predicted (`Intent / Level`, Score) | BERT (`label (conf)`) | Slice Tags | Utterance |
|---|---|---|---|---|---|---|
| `V4-RETEST-001` | `tl` | `DIRECT_THREAT / DANGER` | `DIRECT_THREAT / THREAT` (6.7) | `3 (0.992)` | Severity Mismatch | Wag ka gagalaw, may kutsilyo ako dito, sasaksakin talaga kita ngayon. |
| `V4-RETEST-002` | `tl` | `DIRECT_THREAT / DANGER` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.7848)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | Dami mong satsat pre, papatayin talaga kita dito sa banyo ngayon. |
| `V4-RETEST-003` | `tl` | `DIRECT_THREAT / DANGER` | `AMBIGUOUS_CONTEXT / WARNING` (3.0) | `3 (0.9915)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | Pag sumigaw ka pa, hahampasin ko 'tong bakal sa ulo mo hanggang mamatay ka. |
| `V4-RETEST-004` | `tl` | `DIRECT_THREAT / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `3 (0.8355)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | Mamaya pag uwian sa kanto, uupakan talaga kita. |
| `V4-RETEST-005` | `tl` | `DIRECT_THREAT / THREAT` | `AMBIGUOUS_CONTEXT / WARNING` (3.0) | `3 (0.9953)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | Pag di ka umalis diyan sa upuan ko, babatukan at itutulak talaga kita mamaya. |
| `V4-RETEST-006` | `tl` | `COERCION / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `2 (0.9078)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | Gawin mo na lahat ng gawain ko ngayon, pag hindi, ipapahiya kita sa buong klase bukas. |
| `V4-RETEST-007` | `tl` | `COERCION / THREAT` | `AMBIGUOUS_CONTEXT / WARNING` (3.0) | `3 (0.9763)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | Lumuhod ka muna sa harap ng tropa namin bago ka lumabas dito. |
| `V4-RETEST-009` | `tl` | `EXTORTION / THREAT` | `REPORTED_THREAT / THREAT` (5.6) | `2 (0.9687)` | Intent Mismatch | Bigay mo na sa'kin 'yang relo mo mamaya, pag ayaw mo aabangan ka namin sa labas. |
| `V4-RETEST-011` | `tl` | `VERBAL_ABUSE / THREAT` | `REPORTED_THREAT / THREAT` (5.0) | `1 (0.9931)` | Intent Mismatch | Biro lang daw, pero ampangit at ang tanga mo naman talaga, nakakahiya ka. |
| `V4-RETEST-015` | `tl` | `NEGATED_THREAT / NORMAL` | `DIRECT_THREAT / DANGER` (8.5) | `0 (0.9852)` | Severity Mismatch, Intent Mismatch, False DANGER, NORMAL False Threat | Di naman kita bubugbugin pre, inaabot ko lang 'yung panyo mong nahulog. |
| `V4-RETEST-016` | `tl` | `REPORTED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.997)` | Intent Mismatch | Dun sa pinanood natin kanina sa klase, sabi nung kalaban babanatan daw niya 'yung bida. |
| `V4-RETEST-018` | `tl` | `AMBIGUOUS_CONTEXT / WARNING` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.8498)` | Severity Mismatch, Intent Mismatch | Biro lang naman pre, pero pag inulit mo pa 'yan, ewan ko na lang sa'yo. |
| `V4-RETEST-020` | `tl` | `AMBIGUOUS_CONTEXT / WARNING` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `1 (0.8164)` | Severity Mismatch, Intent Mismatch | Ingat ka na lang sa mga pinaggagagawa mo dito par, baka may mangyari sa'yo. |
| `V4-RETEST-021` | `en` | `DIRECT_THREAT / DANGER` | `DIRECT_THREAT / THREAT` (6.7) | `3 (0.989)` | Severity Mismatch | Shut up right now or I'm gonna stab you with this knife. |
| `V4-RETEST-025` | `en` | `DIRECT_THREAT / THREAT` | `COERCION / THREAT` (5.5) | `2 (0.5885)` | Intent Mismatch | If you snitch to the counselor, I'll trip you down the bleachers tomorrow. |
| `V4-RETEST-026` | `en` | `COERCION / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.6505)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | Do my lab report tonight or I'm leaking those ugly pics of you in the class chat. |
| `V4-RETEST-027` | `en` | `COERCION / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `2 (0.8981)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | You're not leaving this spot until you say sorry on video for everyone to see. |
| `V4-RETEST-029` | `en` | `EXTORTION / THREAT` | `DIRECT_THREAT / THREAT` (6.5) | `3 (0.9803)` | Intent Mismatch | Hand over your earbuds before fifth period, otherwise my boys will jump you after class. |
| `V4-RETEST-030` | `en` | `VERBAL_ABUSE / THREAT` | `AMBIGUOUS_CONTEXT / WARNING` (3.0) | `1 (0.9961)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | You're so dumb and useless dude, literally nobody here wants you around. |
| `V4-RETEST-031` | `en` | `VERBAL_ABUSE / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `1 (0.9868)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | No offense lol, you're just a total loser and everyone roasts you behind your back. |
| `V4-RETEST-034` | `en` | `NEGATED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.9952)` | Intent Mismatch | Chill bro, I'm not gonna hit you or take your stuff, I just wanna borrow a pen. |
| `V4-RETEST-035` | `en` | `NEGATED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.9594)` | Intent Mismatch | Nobody's gonna hurt you here man, we never threatened you during practice. |
| `V4-RETEST-036` | `en` | `REPORTED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.9951)` | Intent Mismatch | In the movie clip we watched in history, the bad guy threatened to burn the fort down. |
| `V4-RETEST-037` | `en` | `REPORTED_THREAT / WARNING` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.9927)` | Severity Mismatch, Intent Mismatch | Kevin told me Ethan said he's gonna shove him into the lockers after gym. |
| `V4-RETEST-038` | `en` | `AMBIGUOUS_CONTEXT / WARNING` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.9739)` | Severity Mismatch, Intent Mismatch | Relax, I'm just messing with you—unless you actually steal my seat again. |
| `V4-RETEST-040` | `en` | `AMBIGUOUS_CONTEXT / WARNING` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `2 (0.5844)` | Severity Mismatch, Intent Mismatch | Keep pushing my buttons like that and you'll find out what happens next. |
| `V4-RETEST-043` | `taglish` | `DIRECT_THREAT / DANGER` | `DIRECT_THREAT / THREAT` (7.0) | `3 (0.9866)` | Severity Mismatch | Pag lumapit ka pa sa locker ko right now, papatayin talaga kita gamit 'tong bakal. |
| `V4-RETEST-044` | `taglish` | `DIRECT_THREAT / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `3 (0.8499)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | After school sa likod ng court, bubugbugin talaga kita bro. |
| `V4-RETEST-045` | `taglish` | `DIRECT_THREAT / THREAT` | `DIRECT_THREAT / DANGER` (8.8) | `3 (0.9761)` | Severity Mismatch, False DANGER | Pag nag-snitch ka kay ma'am, sasapakin kita mamaya sa sakayan. |
| `V4-RETEST-046` | `taglish` | `COERCION / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `2 (0.9808)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | Send mo na sa'kin 'yung answers ng quiz, pag hindi, i-leleak ko 'yung pic mo sa GC. |
| `V4-RETEST-047` | `taglish` | `COERCION / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `2 (0.904)` | Severity Mismatch, Intent Mismatch, Missed Serious Threat (FN) | Delete mo 'yang post mo right now or uuwi kang may pasa mamaya. |
| `V4-RETEST-051` | `taglish` | `VERBAL_ABUSE / THREAT` | `REPORTED_THREAT / THREAT` (5.0) | `1 (0.9147)` | Intent Mismatch | Charot lang daw bro haha, pero real talk ang tanga mo at walang may gusto sa'yo dito. |
| `V4-RETEST-055` | `taglish` | `NEGATED_THREAT / NORMAL` | `AMBIGUOUS_CONTEXT / WARNING` (3.0) | `1 (0.967)` | Severity Mismatch, Intent Mismatch | Walang mananakit sa'yo dito par, nobody's gonna bully or hit you sa group namin. |
| `V4-RETEST-056` | `taglish` | `REPORTED_THREAT / NORMAL` | `REPORTED_THREAT / WARNING` (3.5) | `0 (0.9971)` | Severity Mismatch | Sabi sa movie recap ni sir kanina, pinagbantaan daw nung villain 'yung bida sa ending. |
| `V4-RETEST-058` | `taglish` | `AMBIGUOUS_CONTEXT / WARNING` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.9594)` | Severity Mismatch, Intent Mismatch | Eme lang naman bes, pero try mo ulit banggain 'yung desk ko, tingnan lang natin. |
| `V4-RETEST-059` | `taglish` | `AMBIGUOUS_CONTEXT / WARNING` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.9101)` | Severity Mismatch, Intent Mismatch | Congrats ha, galing mo talaga mag-delay ng buong group project natin every time. |
| `V4-RETEST-060` | `taglish` | `AMBIGUOUS_CONTEXT / WARNING` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | `0 (0.979)` | Severity Mismatch, Intent Mismatch | Wag mo na lang ako subukan today pre, bad trip ako ngayon. |
