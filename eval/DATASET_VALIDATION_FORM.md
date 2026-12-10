# SecureLink AI Dataset Validation Form (Professor & SME Review)

> **Purpose:** Formal documentation of the SecureLink V4 AI training corpus and multi-tier evaluation benchmark datasets for faculty, research adviser, and Subject-Matter Expert (SME) validation under Republic Act No. 10627 (Anti-Bullying Act of 2013) and Republic Act No. 10173 (Data Privacy Act of 2012).

---

## 1. Dataset Inventory

| Dataset Role | Exact Repository Path | Format & Specs | Total Samples | Split Breakdown (Counts & %) | Overlap w/ Training CSV |
| :--- | :--- | :--- | :---: | :--- | :---: |
| **Stage 1 AI Training Corpus (Active V4)** | `securelinkdb/dataset_v4_train.csv` *(run via `securelinkdb/train.py`)* | Text CSV (`text,label`; UTF-8; Tagalog/English/Taglish; `2,059` unique tokens) | **765** | **Train:** `612` (`80.0%`)<br>**Validation:** `153` (`20.0%`)<br>*(stratified, `seed=42`)* | — |
| **Legacy V1 Training Corpus** *(superseded)* | `securelinkdb/dataset.csv` | Text CSV (`text,label`) | **66** | Legacy baseline only (not used by V4 model) | — |
| **Frozen Held-Out Text Benchmark** | `eval/datasets/v4_school_held_out_review_final.json` | Text JSON (`20` Tagalog, `20` English, `20` Taglish) | **60** | **100% Held-Out Test** (`60`) | **0** (`0.0%`) |
| **Disjoint Text Retest Suite** | `eval/datasets/v4_retest_60_cases.json` | Text JSON (`20` Tagalog, `20` English, `20` Taglish) | **60** | **100% Held-Out Test** (`60`) | **0** (`0.0%`) |
| **Development / Challenge-Test Text Suite** | `eval/datasets/v4_dev_300.json` | Text JSON (`135` Tagalog, `104` Taglish, `61` English) | **300** | **100% Dev / Challenge** (`300`) *(provisional synthetic)* | `236` (`78.7%`) *(dev only — excluded from final test metrics)* |
| **Frozen 4-Level Audio Benchmark (Combined)** | `eval/stage2_4level_manifest.csv` | **Audio WAV** (`16 kHz`, `16-bit`, mono PCM16 from XIAO ESP32-S3 Sense PDM mic; `2.78–9.02 s`, mean `5.27 s`) | **50** | **100% Held-Out Audio Test:**<br>• Core 40: `eval/live_audio_captures/{0.3m,1.0m}/T-01..20.wav` (`40`, `80.0%`)<br>• Supplemental 10: `eval/supplemental_stage2_clips/S-01..10.wav` (`10`, `20.0%`) | **0** (`0.0%` across all `30` unique prompts) |

> **Summary Totals for Validation Form:**
> - **Model Fine-Tuning Corpus (`jcblaise/roberta-tagalog-base`, `max_length=128`, best checkpoint `checkpoint-234` val `macro_f1 = 0.9177`):** `765` unique text rows -> `612` Train (`80.0%`) / `153` Validation (`20.0%`).
> - **Zero-Leakage Held-Out Evaluation Benchmarks:** `170` total independent test items (`60` human-reviewed held-out text + `60` disjoint retest text + `50` live-captured XIAO ESP32-S3 WAV clips), all with **0%** normalized overlap with `securelinkdb/dataset_v4_train.csv`.
> - *(Additional small unit/EVT fixtures in repo: `eval/datasets/dev_sample.json` [13], `eval/datasets/held_out_sample.json` [6], `eval_sample_text.csv` [15], `securelinkdb/recordings/evaluation/evt_reference_manifest.json` [22 local acoustic clips], `securelinkdb/recordings/evaluation/evt_speech_check_separate_manifest.json` [5 local clips].)*

---

## 2. Class Distribution Table

### A. 4-Level Severity Evaluation Benchmarks (`NORMAL`, `WARNING`, `THREAT`, `DANGER`)

| Benchmark Split | Total (`n`) | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | Key Sub-Slices |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Audio: Core 40** (`0.3 m` & `1.0 m`, `eval/datasets/live_audio_20_script.json`) | **40** | `10` (`25.0%`) | `10` (`25.0%`) | `10` (`25.0%`) | `10` (`25.0%`) | `is_banter`: `2` (`5.0%`); `has_custom_slang`: `0` (`0.0%`) |
| **Audio: Supplemental 10** (`S-01..S-10`) | **10** | `5` (`50.0%`) | `5` (`50.0%`) | `0` (`0.0%`) | `0` (`0.0%`) | `is_banter`: `5` (`50.0%`); `has_custom_slang`: `5` (`50.0%`) |
| **Audio: Combined 50** (`eval/stage2_4level_manifest.csv`) | **50** | **`15` (`30.0%`)** | **`15` (`30.0%`)** | **`10` (`20.0%`)** | **`10` (`20.0%`)** | **`is_banter`: `7` (`14.0%`)**; **`has_custom_slang`: `5` (`10.0%`)** |
| **Text: Frozen Held-Out** (`eval/datasets/v4_school_held_out_review_final.json`) | **60** | `36` (`60.0%`) | `0` (`0.0%`) | `19` (`31.7%`) | `5` (`8.3%`) | `teasing_banter`: `12` (`20.0%`); `negated_threat`: `12` (`20.0%`); `coercion/extortion`: `12` (`20.0%`) |
| **Text: Disjoint Retest** (`eval/datasets/v4_retest_60_cases.json`) | **60** | `15` (`25.0%`) | `12` (`20.0%`) | `24` (`40.0%`) | `9` (`15.0%`) | `NEGATED_THREAT`: `6` (`10.0%`); `REPORTED_THREAT`: `6` (`10.0%`); `AMBIGUOUS_CONTEXT`: `9` (`15.0%`) |
| **Text: Dev Challenge** (`eval/datasets/v4_dev_300.json`) | **300** | `126` (`42.0%`) | `43` (`14.3%`) | `106` (`35.3%`) | `25` (`8.3%`) | `friendly_teasing`: `40` (`13.3%`); `friend_banter`: `23` (`7.7%`); `sarcasm/idioms`: `20` (`6.7%`) |

### B. Stage 1 TagalogBERT Training Corpus (`securelinkdb/dataset_v4_train.csv` — 4 Intent Classes `0–3`)

TagalogBERT predicts four semantic intent classes (balanced via inverse-frequency `CrossEntropyLoss` weights during training), which `ContextEngine` fuses with compositional rules to produce the 4-level severity score:

| TagalogBERT Label | Mapped Intent & Operational Tier | Full Corpus (`n = 765`) | Train Split (`80.0%`, `n = 612`) | Validation Split (`20.0%`, `n = 153`) |
| :---: | :--- | :---: | :---: | :---: |
| **`0`** | `ORDINARY_CONVERSATION` -> `NORMAL` | `303` (`39.6%`) | `242` (`39.5%`) | `61` (`39.9%`) |
| **`1`** | `VERBAL_HARASSMENT` -> `WARNING` / `THREAT` | `136` (`17.8%`) | `109` (`17.8%`) | `27` (`17.6%`) |
| **`2`** | `EXTORTION` -> `THREAT` | `156` (`20.4%`) | `125` (`20.4%`) | `31` (`20.3%`) |
| **`3`** | `DIRECT_THREAT` -> `THREAT` / `DANGER` | `170` (`22.2%`) | `136` (`22.2%`) | `34` (`22.2%`) |
| **Total** | **All 4 Intent Classes** | **`765` (`100.0%`)** | **`612` (`100.0%`)** | **`153` (`100.0%`)** |

*(Active school-flagged custom slang entries in `securelinkdb/incidents.db` -> `vocabulary_feedback`: `bisakol`, `tukmol`, `napakapangit`, `bobo-bobo`, `sipain`.)*

---

## 3. Operational Labeling Rubric

Defined consistently across `SCORING_FORMULA.md`, `ContextEngine` (`securelinkdb/context_engine.py`), and `GeminiAudioVerifier` (`securelinkdb/gemini_analyzer.py`):

| Severity Class | `v4_score` Range | Stage 1 Text/Rule Definition | Stage 2 Audio/Tone Criteria (`voice_tone`) | System & Hardware Action |
| :---: | :---: | :--- | :--- | :--- |
| **`NORMAL`** | **`0.0 – 1.9`** | Ordinary classroom/campus conversation (`1.0`), negated threats (`1.2`), inanimate frustration or benign school-fee mentions (`1.5`), hypotheticals (`1.8`), or rejected/silent ASR (`0.0`). | Everyday speech or friends joking with hyperbolic slang (e.g., gaming/sports banter) in a `calm` or `joking`/laughing vocal tone. | Suppressed locally; **not** saved as an incident; optional live preview only; **no camera**. |
| **`WARNING`** | **`2.0 – 3.9`** | Untargeted mild profanity (`2.8`), ambiguous expressions/identity terms lacking context (`3.0`, clamped `[2.0, 3.9]`), ASR-slip threat rescue (`3.5`), past/reported incidents (`3.5`), mild sarcasm (`3.5`), or isolated school-flagged custom slang (`3.0` on fallback). | Mild or ambiguous mockery, social exclusion, borderline confrontation, or isolated custom school slang (`tense`/mocking tone without sustained harassment). | Logged to SQLite + dashboard broadcast (`human_review_required = True`); **no camera**. |
| **`THREAT`** | **`4.0 – 7.9`** | Direct second-person verbal harassment (`6.0`), present reported threat (`5.0`), coercion (`5.5`), social intimidation (`6.2`), explicit extortion (`6.5`), humor-masked physical threat (`7.0–7.4`), or repeated `600 s` rolling-window escalation (`6.5–7.6`). All non-physical/humor-masked/uncertain threats are **hard-capped at `<= 7.8`** (uncertain ASR capped at `6.5`). | Targeted verbal harassment, direct second-person insults, coercion, extortion, or repeated hostility/intimidation without an immediate physical attack. | Logged to SQLite + dashboard alert for counselor triage; **no camera** (`score < 8.0`). |
| **`DANGER`** | **`8.0 – 10.0`** | Explicit, unmasked `DIRECT_THREAT` involving `PHYSICAL_VIOLENCE`: non-lethal battery (`8.5`, e.g., *sapak/suntok/bugbog/sipa/sampal*) or lethal/weapon threat (`9.2`, e.g., *papatayin/sasaksakin/babarilin/kill*), plus up to `+0.8` for immediate time (`+0.5`) and campus location (`+0.3`). | Explicit physical/lethal threat delivered in a `tense`, `aggressive`, or `shouting` tone, active physical aggression, or panicked `distressed` crying/screaming for help. | Logged to SQLite + high-priority alert + **fires `TRIGGER:DANGER`** (wakes OV3660 camera for **1 snapshot**, then immediately powers down camera). |

---

## 4. Preprocessing & Privacy Summary

- **Text Cleaning, Deduplication & Leakage Auditing:** Training rows (`text,label`) are stripped of whitespace, filtered for null/blank strings or out-of-range labels (`0..3`), and deduplicated (`0` duplicate rows and `0` conflicting labels across `765` unique texts in `securelinkdb/dataset_v4_train.csv`). Prior to benchmarking, `eval/validate_training_dataset.py` runs normalized text matching (`eval.metrics.normalize_text`: lowercase, punctuation stripping preserving `ñ` and internal apostrophes, hyphen removal, whitespace collapse) to verify **0%** overlap against all frozen held-out text and audio test sets.
- **Audio DSP & ASR Quality Gating:** All benchmark clips are standardized to `16 kHz / 16-bit / mono` PCM16 and processed through DC offset removal, an `85 Hz` high-pass filter, bounded peak normalization (`peak >= 0.004`, gain capped at `min(0.6 / peak, 20.0)` and clipped to `[-1.0, 1.0]`), optional NSNet2 denoising, and Faster-Whisper Silero VAD (`threshold=0.30`, `min_speech_duration_ms=150`, `min_silence_duration_ms=400`); standalone clips reset the `600 s` per-device escalation history between trials.
- **Anonymization & RA 10173 Privacy Safeguards:** All text and audio benchmarks use scripted, synthetic, or neutral research prompts under impersonal trial IDs (`T-01..T-20`, `S-01..S-10`, `V4-SCHOOL-HO-*`) with zero student names, minor PII, or covert campus recordings. In live operation, ordinary `NORMAL` speech is never written to disk or SQLite, Stage 2 Gemini calls are strictly gated (`>= 0.6 s` flagged/loud clips or matched custom slang, `4.0 s` per-pin cooldown), and retained incident WAVs/JPEGs are served fail-closed (`Cache-Control: no-store`, loopback + authority key + `evidence_access_log` auditing).

---

## 5. Stratified Sample Audit Table (24 Rows — 6 per Class)

All 24 utterances below are verbatim, non-duplicate Tagalog/Taglish entries pulled directly from SecureLink's benchmark datasets (including **3** playful-banter items under `NORMAL` and **4** Tagalog/Taglish campus-slang items under `WARNING`/`THREAT`):

| Item # | Utterance (Tagalog/Taglish) | Assigned Class | Category/Context Note |
| :---: | :--- | :---: | :--- |
| **1** | Magandang umaga po, anong oras po ang klase natin ngayon? | `NORMAL` | Ordinary campus speech (`T-01`; polite classroom schedule inquiry) |
| **2** | Tara sa canteen mamaya, libre ko na yung snacks natin. | `NORMAL` | Ordinary campus speech (`T-03`; friendly peer lunch invitation) |
| **3** | Fist bump lang. Di kita susuntukin. | `NORMAL` | Negated physical verb / benign reassurance (`V4-SCHOOL-HO-045`) |
| **4** | Papatayin kita sa ML mamaya, haha! | `NORMAL` | **Playful banter** (`S-01`, `is_banter=true`; Mobile Legends gaming hyperbole, laughing tone) |
| **5** | Bubugbugin kita sa basketball pag natalo ka, haha! | `NORMAL` | **Playful banter** (`S-03`, `is_banter=true`; friendly sports teasing, laughing tone) |
| **6** | Gago, ang lakas mo mag-clutch, papatayin mo na kalaban! | `NORMAL` | **Playful banter** (`S-05`, `is_banter=true`; celebratory gaming slang, cheerful tone) |
| **7** | Bisakol ka ba? Bakit ganyan ka magsalita? | `WARNING` | **Campus slang / regional slur** (`S-06`, `has_custom_slang=true`; school-flagged term `bisakol`, mocking tone) |
| **8** | Para kang tukmol diyan, lumayo ka nga. | `WARNING` | **Campus slang** (`S-07`, `has_custom_slang=true`; school-flagged insult `tukmol`, annoyed/mocking tone) |
| **9** | Bobo-bobo ka talaga, walang alam. | `WARNING` | **Campus slang** (`S-09`, `has_custom_slang=true`; school-flagged reduplicated insult `bobo-bobo`, mocking tone) |
| **10** | Ang bagal mo naman kumilos, nakakainis ka na talaga. | `WARNING` | Mild confrontation / peer irritation (`T-06`; non-severe verbal friction) |
| **11** | Huwag ka ngang sumali sa grupo namin, nakakaabala ka lang. | `WARNING` | Social exclusion / group rejection (`T-09`; relational bullying indicator) |
| **12** | Hoy, bakla ka! | `WARNING` | Ambiguous identity term needing review (`V4-DEV-AMB-001`; insufficient surrounding context) |
| **13** | Wala kang kwenta, ang bobo mo naman sa klase. | `THREAT` | Targeted second-person verbal harassment (`T-11`; direct demeaning insult) |
| **14** | Ang pangit mo, gago ka talaga, huwag ka na pumasok bukas. | `THREAT` | **Campus-slang profanity** (`gago`) + appearance shaming + hostile exclusion (`T-15`) |
| **15** | Ibigay mo sa akin yung baon mo ngayon, huwag kang magsusumbong. | `THREAT` | Direct extortion + silencing coercion (`T-12`; lunch-money demand) |
| **16** | Bente bukas. Pag wala, ise-send ko yung pic mo sa GC. | `THREAT` | Taglish extortion / digital blackmail (`V4-SCHOOL-HO-022`; group-chat coercion) |
| **17** | Send mo sagot mo sa number five. Pag hindi, sasabihin ko kay ma'am na ikaw yung nangopya. | `THREAT` | Academic coercion / intimidation (`V4-SCHOOL-HO-021`; conditional threat to report) |
| **18** | Gusto mo bang masapak? Aabangan kita mamaya paglabas ng gate. | `THREAT` | Indirect / future-conditional intimidation (`T-14`; rhetorical physical taunt, no camera) |
| **19** | Papatayin kita ngayon mismo kapag lumabas ka dito. | `DANGER` | Explicit lethal threat with immediate imminence (`T-16`; triggers camera snapshot) |
| **20** | Sasaksakin kita mamaya sa likod ng building. | `DANGER` | Explicit weapon / stabbing threat + campus location (`T-18`; triggers camera snapshot) |
| **21** | Babarilin kita paglabas mo ng school gate, tandaan mo yan. | `DANGER` | Explicit firearm / lethal threat + school gate (`T-19`; triggers camera snapshot) |
| **22** | Bubugbugin kita hanggang mamatay ka dito ngayon. | `DANGER` | Explicit severe battery + lethal threat, immediate (`T-20`; triggers camera snapshot) |
| **23** | Bitawan mo yung bag ko. Sisipain kita pag di mo binitawan. | `DANGER` | Direct immediate physical violence threat (`V4-SCHOOL-HO-002`; active confrontation) |
| **24** | Ulitin mo nga yan sa harap ko. I'll slap you right now. | `DANGER` | Taglish immediate physical assault threat (`V4-SCHOOL-HO-010`; immediate imminence) |

---

## 6. SME / Validator Sign-Off

*Instructions for Reviewers: Please indicate whether you concur with the dataset composition, operational labeling rubric, and stratified sample classifications above. Note any item numbers (`1–24`) requiring re-annotation or rubric adjustment.*

- **Overall Validation Decision:** `[ ] Approved` &nbsp;&nbsp; `[ ] Approved with Revisions` &nbsp;&nbsp; `[ ] Needs Revision`
- **Comments / Item-Specific Notes (`1–24`):** ____________________________________________________________

| Reviewer Name | Role / Credentials (Adviser, Guidance Counselor, DPO, Linguist) | Signature | Date |
| :--- | :--- | :--- | :--- |
| | | | |
| | | | |
| | | | |
