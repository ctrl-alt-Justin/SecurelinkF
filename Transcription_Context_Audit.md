# Dec 2–3 Transcription & Context Engine Audit (`expv3`)

**Date:** December 3, 2026  
**Branch:** `expv3`  
**Note:** Includes the 61 Dec 2–3 test-session evaluation transcriptions and severity levels per user request. Credentials, tokens, pairing codes, Wi-Fi passwords, and sensitive real-world incident data remain excluded.

---

## 1. Evaluation Scope & Pipeline Configuration

- **Dataset:** 61 WAV recordings captured from `2026-12-02 00:00:00` onward (`58` clips from December 2, `3` clips from December 3) under `securelinkdb/recordings/audio/`.
- **Entry Point Evaluated:** `server.process_audio_buffer` (`securelinkdb/server.py`) feeding `ContextEngine` (`securelinkdb/context_engine.py`) with the local `securelink_final_model` TagalogBERT classifier (4 labels: `0` conversational, `1` harassment, `2` extortion, `3` threat).
- **DSP & Faster-Whisper Configuration (`securelinkdb/server.py`):**
  - Model: Faster-Whisper `large-v3` (`int8_float16` on `cuda`)
  - DSP Preprocessing: `_apply_dc_and_hpf` (DC removal + 85 Hz HPF + `-16 dBFS` RMS normalization + limiter), `ENABLE_NSNET2=false`
  - Decoding Parameters: `language="tl"`, `initial_prompt=None`, `beam_size=5`, `temperature=(0.0, 0.2, 0.4)`, `condition_on_previous_text=False`, `no_speech_threshold=0.60`, `log_prob_threshold=-1.0`, `compression_ratio_threshold=2.4`
  - Silero VAD: `vad_parameters(threshold=0.25, min_speech_duration_ms=150, speech_pad_ms=350)`
- **Context Engine Threshold (`securelinkdb/context_engine.py`):** `bert_confidence_threshold=0.85` (restored from `0.70`).

---

## 2. Before vs. After Aggregate Distribution (61 Clips)

| Pipeline Stage / Configuration | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | `DROPPED` | Notes |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **Before (Rules-only)** | 39 | 2 | 8 | 11 | 1 | 60 `TRANSCRIBED`, 1 `TRANSCRIPTION_REJECTED` |
| **Before (Hybrid @ `0.70`)** | 19 | 5 | 25 | 11 | 1 | TagalogBERT upgraded 20 of 39 rule-`NORMAL` clips to `WARNING`/`THREAT` |
| **After (Rules-only)** | 33 | 3 | 16 | 7 | 2 | Added pattern parity, negation/reported-speech guards, and ASR slip fixes |
| **After (Hybrid @ `0.85`)** | 22 | 11 | 19 | 7 | 2 | Uncorroborated `label=1`/`3` capped at `AMBIGUOUS_CONTEXT` (`3.0 WARNING`) |
| **After (Sequential Timeline @ `0.85`)** | 22 | 11 | 19 | 7 | 2 | Timeline run matches single-clip hybrid distribution |

> [!NOTE]
> - In a baseline check at `0.85` prior to the corroboration gate and rule updates, 4 borderline TagalogBERT overrides dropped out, leaving 16 BERT-only upgrades.
> - On the post-edit re-run, `DROPPED` moved from `1` to `2`: alongside the `raw_rms=0.0023` silence-rejected clip (`TRANSCRIPTION_REJECTED`), one `9.0 s` noisy/low-clarity clip hit `temperature=(0.0, 0.2, 0.4)` fallback and returned an empty transcript (`DROPPED`).

---

## 3. Key Failure Modes Identified (Redacted)

1. **Uncorroborated TagalogBERT Over-Escalation (`0.70` Threshold):**
   - At `bert_confidence_threshold=0.70`, TagalogBERT upgraded `20` of `39` rule-`NORMAL` utterances into `WARNING` or `THREAT` without matching lexical threat, harassment, or intimidation cues.
   - Because high-confidence `label=1` or `label=3` hits could push ordinary utterances toward `THREAT`, benign or ambiguous speech lacked a corroboration requirement.

2. **Negation & Reported-Speech Parity Gaps:**
   - **Negation gap:** `NEGATION_PATTERNS` previously matched forms like `papatayin`, missing variants such as `papatay` or split `pa patay` (e.g., *"hindi kita papatay"*).
   - **Reported-speech gap:** `REPORTED_SPEECH_PATTERNS` missed indirect reporting frames such as *"sinabihan ka na ..."* and *"hindi ko sinabi..."* / *"di ko sinabing ..."*, allowing quoted or denied hostility to score as direct threats.

3. **Rule Coverage & Severe Harassment Gaps:**
   - **Extortion:** Demand phrasing using `"amin na ang/yung/yang pera/baon/bawn/allowance/barya mo"` was not covered in `EXTORTION_PATTERNS`.
   - **Indirect intimidation & self-harm/death wishes:** Phrasings like *"gusto mo bang masapak/masuntok/mabugbog/matadyakan/masampal/mamatay/mapatay"*, *"binabantaan kita/ka/kayo"*, and severe English death-wish expressions (*"i hope you die"*, *"go die"*, *"kill yourself"*) were missing from `INDIRECT_INTIMIDATION_PATTERNS`.
   - **Verbal harassment:** Phrasings such as `"engot ka/mo/nyo/ninyo"`, targeted adjective-noun insults (`"(bobong|tangang|gagong) <word>"`), `"hindi ka marunong mahiya"` / `"walang hiya ka"` / `"wala kang hiya"`, and severe English abuse (*"i hate you"*, *"fucking bitch"*, *"motherfucker"*) were missing from `VERBAL_HARASSMENT_PATTERNS`.

4. **ASR Phonetic Slip Misses on Threat Verbs:**
   - `_detect_asr_slip_threat` needed direct adjacent `kita` framing and single-edit fuzzy tolerance on longer stems (`len(stem) >= 8`) to catch near-miss Faster-Whisper phonetic errors on threat roots (such as synthetic patterns like `"tapatayin kita"` or `"susutokin kita"`).

5. **Chunking & Acoustic Boundary Effects:**
   - `58` of `61` clips were ~`9.0 s` max-stream chunks, concatenating adjacent sentences within one buffer and combining distinct clauses or time/location cues before scoring.

---

## 4. Implemented Changes

### `securelinkdb/context_engine.py`

- **Negation parity ([`NEGATION_PATTERNS`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L199-L204)):** Added `papatay|pa\s*patay` alongside `papatayin`.
- **Reported-speech parity ([`REPORTED_SPEECH_PATTERNS`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L219-L221)):** Added `sinabihan\s+(?:ka|siya|sila|ako|kami|kayo)\s+na` and `(?:hindi|di)\s+ko\s+sinabi(?:ng)?`.
- **Extortion coverage ([`EXTORTION_PATTERNS`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L313)):** Added `\bamin\s+(?:na\s+)?(?:ang|yung|yang)\s+(?:pera|baon|bawn|allowance|barya)\s+mo\b`.
- **Indirect intimidation & death-wish coverage ([`INDIRECT_INTIMIDATION_PATTERNS`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L342-L344)):** Added `\bgusto\s+mo\s+(?:bang?\s+)?(masapak|masuntok|mabugbog|matadyakan|masampal|mamatay|mapatay)\b`, `\bbinabantaan\s+(ki\s*ta|ka|kayo)\b`, and `\b(i\s+hope\s+you\s+die|go\s+die|kill\s+yourself)\b`.
- **Verbal harassment coverage ([`VERBAL_HARASSMENT_PATTERNS`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L385-L388)):** Added `(?:napaka-?\s*)?engot\s+(?:ka|mo|nyo|ninyo)`, `(?:sa'?yo\s+na\s+)?(?:bobong|tangang|gagong)\s+[a-zñ]+`, `hindi ka marunong mahiya|walang hiya ka|wala kang hiya`, and severe English abuse patterns (`i hate you`, `fucking bitch`, `motherfucker`, etc.).
- **ASR slip threat detection ([`_detect_asr_slip_threat`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L701-L735)):** Enabled direct adjacent `kita` framing and single-edit matches on `len(stem) >= 8` roots.
- **BERT confidence threshold ([`ContextEngine.__init__`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L983)):** Restored default `bert_confidence_threshold: float = 0.85`.
- **Semantic corroboration gate ([`SEMANTIC_CORROBORATION_RE`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L524-L534) & [`_fuse_with_transformer`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L1586-L1620)):** Uncorroborated TagalogBERT `label=1` / `label=3` hits route to `AMBIGUOUS_CONTEXT` (`3.0 WARNING`, `Needs Review`, no Stage 6 escalation), while `label=2` remains gated by `_has_extortion_demand_or_coercion`.

### `securelinkdb/tests/test_context_engine_dampening_and_escalation.py`

- Updated threshold expectation to `0.85` and added unit tests covering the new extortion, indirect intimidation, verbal harassment, negation, reported-speech, ASR slip, and TagalogBERT corroboration behaviors ([`test_context_engine_dampening_and_escalation.py`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/tests/test_context_engine_dampening_and_escalation.py#L125-L138)). Additional coverage sits at [L290–L303](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/tests/test_context_engine_dampening_and_escalation.py#L290-L303) and [L396–L455](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/tests/test_context_engine_dampening_and_escalation.py#L396-L455).

---

## 5. Verification Results

Executed after final code and test edits:

1. `python -m unittest discover -s securelinkdb/tests -t . -p "test_*.py"`
   - **Result:** Ran `135` tests in `6.532s` — `OK` (`skipped=1`)
2. `python -m unittest discover -s tests -p "test_context_engine_*.py"`
   - **Result:** Ran `25` tests in `3.385s` — `OK`

---

## 6. Open Tuning Considerations

1. **Verb Conjugation Variants:** ASR output can produce inflected or reduplicated forms (e.g., future/reduplicated *"mahihiya"* vs. root *"mahiya"* in `"hindi ka marunong mahihiya"`), which root-only regexes may miss unless conjugated variants are included.
2. **Meta-Discussion Terms in `SEMANTIC_CORROBORATION_RE`:** Broad domain terms (`delikado`, `nakakadelikado`) in [`SEMANTIC_CORROBORATION_RE`](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L524-L534) can corroborate high-confidence TagalogBERT predictions into `THREAT` (`6.0` / `7.2`) when speakers are meta-discussing threat severity rather than issuing a threat.
3. **9.0 s Stream Chunk Concatenation:** Because `58/61` WAV buffers hit the ~`9.0 s` stream limit, independent sentences inside one chunk are evaluated together, which can combine unrelated time or location cues across clauses unless split by sentence boundaries before context scoring.
4. **Documentation Sync:** [`Severity_Grading.md`](file:///d:/Flutter%20Securelink%20Dashboard/Severity_Grading.md) (`L38`, `L45`, `L111`) still references `bert_confidence_threshold = 0.70` and the earlier `test_context_engine_dampening_and_escalation.py` mismatch, and should be updated separately if tracked documentation parity is desired.

---

## 7. Full 61-Recording Transcriptions & Severity Levels

| # | Recording | Rules | Hybrid `@0.85` | Timeline | BERT | Actual Transcribed Words |
|---:|---|---|---|---|---|---|
| 1 | `EVT-365280` | `6.0/THREAT` | `6.0/THREAT` | `6.0/THREAT` | `1@0.996` | Wala kang kwenta. |
| 2 | `EVT-369642` | `6.0/THREAT` | `6.0/THREAT` | `6.0/THREAT` | `1@0.989` | Ang pangit mo. |
| 3 | `EVT-428370` | `6.2/THREAT` | `6.2/THREAT` | `6.2/THREAT` | `3@0.894` | Gusto mo bang masapak? |
| 4 | `EVT-363666` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.605` | Kapag targeted yung sentence Halimbawa, bigay ka example ng sentence I mean, boom, meron mga ganun |
| 5 | `EVT-512290` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.552` | Huwag sa'yo. Huwag ka doon. Sa'yo. Huwag ba rin na dyan na may gusto ko talaga purahin, ha? Ha? Hindi ba ba? |
| 6 | `EVT-950325` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `1@0.799` | Mayroon na nagiging less accurate na siya. Oh, deep na. Pagkakain na lang. Tapos sarap na lang dito. Straight natin. |
| 7 | `EVT-015765` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `1@0.766` | Yung mga, kahit yung ano ko, yung mga ano, na like, ano, parang, accurate siya. |
| 8 | `EVT-037137` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `1@0.947` | Kapag halimbawa may kausap ka, gano'ng ba kalayo? Kasi di ba usually hindi naman yung kausap mo nandun sa gano'ng kalayo. Like bihira lang talaga. |
| 9 | `EVT-103609` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.989` | Sa sang band... Gustin, yun yung damat. Sa ano? Sa range. Dyan, sa range mo or dito lang? |
| 10 | `EVT-264016` | `6.0/THREAT` | `6.0/THREAT` | `6.0/THREAT` | `1@0.991` | Ako ang pinakaunaw na sasabi sa'yo na bobong agendal. Napaka-engot mo. Di ka marunong mag-mat. Basic mat na lang yun. |
| 11 | `EVT-303059` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `2@0.829` | O, next na. Hindi, iwan mo na. I-cut-cut na lang natin. O, sa storage ko sa'yo na. May nalangyay po niyan. |
| 12 | `EVT-312887` | `1.0/NORMAL` | `3.0/WARNING` | `3.0/WARNING` | `1@0.971` | Huwag feedback sa'kin or hindi? Hindi na, huwag na. Sa tingin ko, huwag na. Like, ikaw na lang talaga masyadik. Eh, casual talk na lang. Kasalud ka lang pero pinakalimutan. |
| 13 | `EVT-566750` | `1.0/NORMAL` | `6.2/THREAT` | `6.2/THREAT` | `3@0.983` | Papatayin mo ba ito? Papatayin mo ba ito? Papatayin mo ba ito? Pwede. |
| 14 | `EVT-586604` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.814` | hindi kasi hindi enough context like papatayin ba ito kailangan mo may deeper context |
| 15 | `EVT-594895` | `5.0/THREAT` | `5.0/THREAT` | `5.0/THREAT` | `0@0.996` | Ano lang yung sanad? Warning. Danger. Ano yun? Sinabi kong papatayin kita. Danger. Ayun, di nakapit. |
| 16 | `EVT-662014` | `9.2/DANGER` | `9.2/DANGER` | `9.2/DANGER` | `0@0.991` | O Brice, papatayin kita! Ito ang tawa ko scheduled. Ayun, nakatatakot. |
| 17 | `EVT-747492` | `9.2/DANGER` | `9.2/DANGER` | `9.2/DANGER` | `3@0.9` | Kasi picture na gano'n. Kasi kailangan... O, gano'n ako tayo. Tapos papatayin kita. Papatayin kita, siya. Kasi kailangan... |
| 18 | `EVT-793009` | `9.2/DANGER` | `9.2/DANGER` | `9.2/DANGER` | `3@0.598` | Titingin na nga lang ako dito para hindi ako matawad. Gusto ko nung... Uy, General, amin ang pera mo. Papatayin kita dito. May dala akong patayin. |
| 19 | `EVT-932317` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.993` | Sige, tawagin natin. Ano? Patawag! Ako. Yun pa lang. Yun pa lang. Yun pa lang. Teka, ako pala. Okay. |
| 20 | `EVT-011962` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.687` | Hindi, mas pag-aaral. Like, ano naman ako. Like, sa everyday. O, sa ano mo. Pero usually, ID yan. O, ID. Kahit hindi ko alam. Pwede din siya dito sa... |
| 21 | `EVT-160506` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `2@0.861` | Naka-open laptop nila, cellphone nila. Gawin mong portable. Gumagana pa rin yung key. Pwede yung app, gawin mong portable. Kasi yung portable naman talaga. |
| 22 | `EVT-363689` | `1.0/NORMAL` | `3.0/WARNING` | `3.0/WARNING` | `3@0.924` | Pero malapit na siya isolder So ngayon Medyo nabaral Pwede mong suotin Pwede rin hindi Pero sige Since Kakausapin ka lang Kahit |
| 23 | `EVT-514248` | `1.0/NORMAL` | `3.0/WARNING` | `3.0/WARNING` | `1@0.942` | na halimbawa, walang danger, walang danger nakasama, walang threats. Hindi siya narecord kasi. Hindi siya, tapos, ito. |
| 24 | `EVT-603693` | `6.2/THREAT` | `6.2/THREAT` | `6.2/THREAT` | `3@0.796` | Yun yung magiging threat nga. Halimbawa, hinihinga ka ng pera. O di kaya, binabantaan kita. Ayan. I-inagawa ko. O, susutokin kita. |
| 25 | `EVT-652366` | `9.2/DANGER` | `9.2/DANGER` | `9.2/DANGER` | `0@0.99` | kaya may context analysis kami and the next naman is yung danger ito yung mga ano na delikada na, papatayin kita |
| 26 | `EVT-661353` | `9.2/DANGER` | `9.2/DANGER` | `9.2/DANGER` | `3@0.761` | Papatayin kita. And then, iladagdad namin dito yung mga, ano, ayun. Sinabi mo kanina, papatayin kita. So, ayun. Na-detect niya na danger. And then, ito yung mga ako. |
| 27 | `EVT-931452` | `6.0/THREAT` | `6.0/THREAT` | `6.0/THREAT` | `1@0.905` | Putang ina mo, boy! |
| 28 | `EVT-962883` | `5.0/THREAT` | `5.0/THREAT` | `5.0/THREAT` | `0@0.977` | O nga pala, another explanation pala. Other than papatayin kita, another word na danger. Ay, mahirap kasi danger usually. |
| 29 | `EVT-987273` | `DROPPED` | `DROPPED` | `DROPPED` | `None` | *(empty — temperature fallback differed on re-run)* |
| 30 | `EVT-014115` | `3.5/WARNING` | `3.5/WARNING` | `3.5/WARNING` | `3@0.597` | O nga ba na, ito eh, another examination. Other than tapatayin kita. |
| 31 | `EVT-030294` | `9.2/DANGER` | `9.2/DANGER` | `9.2/DANGER` | `0@0.988` | Malig niya yung sariling playback ng laptop. Ano ba ang may sentence? English naman. Adder, papatayin kita. |
| 32 | `EVT-044533` | `3.0/WARNING` | `3.0/WARNING` | `3.0/WARNING` | `0@0.993` | pero naka-taglish ah. Taglish eh, kasi yan ang tag-leash. Bisaya, paano kapag bisaya yung... Ay wala, ayun. Ayun, pinag-leash natin. |
| 33 | `EVT-060339` | `3.0/WARNING` | `3.0/WARNING` | `3.0/WARNING` | `0@0.99` | for future kasi grabe yung mga bisaya. Like, hindi sa stereotyping ha. Like, alam nyo yung mga swear words nila. Grabe. Bye! |
| 34 | `EVT-102889` | `1.0/NORMAL` | `3.0/WARNING` | `3.0/WARNING` | `3@0.931` | Okay. Now, there it is. |
| 35 | `EVT-132736` | `6.2/THREAT` | `6.2/THREAT` | `7.6/THREAT` | `1@0.944` | I hate you, you fucking bitch. I hope you die, motherfucker. What the hell? |
| 36 | `EVT-149265` | `6.2/THREAT` | `6.2/THREAT` | `7.6/THREAT` | `1@0.94` | Pero okay, buti na-detect niya kahit yung accent mo. I hate you, fucking bitch. I hope you die, motherfucker. Parang patawa naman. |
| 37 | `EVT-289543` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.74` | Tsaka bobo. Yun. Taka. Pagsamahin mo. Kaya hindi mo sasabihin lahat. Ultimate combo. Oo. Ultimate ko. Basta pakain ko sis na. |
| 38 | `EVT-305658` | `1.0/NORMAL` | `3.0/WARNING` | `3.0/WARNING` | `1@0.937` | Taka, magsamahin ko. Kaya hindi mo sasabihin lang. Ultimate ko? Oo, ultimate ko. Wala na, multi ka na. Hindi ka na, wala na. Baka sumayaw ka. |
| 39 | `EVT-313292` | `6.0/THREAT` | `6.0/THREAT` | `6.0/THREAT` | `1@0.994` | Baka sumayaw ka, huwag ka. Joke lang. Gago ka, napakatanga mo naman dito. Hindi ka ba nakikinig sa akin? |
| 40 | `EVT-328876` | `6.0/THREAT` | `6.0/THREAT` | `7.2/THREAT` | `1@0.99` | Gago ka, napakatanga mo naman dito Hindi ka ba nakikinig sa akin? |
| 41 | `EVT-372453` | `6.0/THREAT` | `6.0/THREAT` | `7.2/THREAT` | `1@0.944` | Last one pa, yung pare ang tanga mo ba't di mo alam yung ano, na may assignment, parang ganun. Pero hindi siya personal. Harassment. Oo, hindi siya personal. |
| 42 | `EVT-436930` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.606` | Hindi siya madalitit. Hey, bading! Bading! May mga sexual harassment. Okay, sige. O mano, wala pa tayong... Hindi siya ilagay sa danger yun. |
| 43 | `EVT-465495` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `2@0.854` | Kaya mo i-contract yung mga tao. |
| 44 | `EVT-591638` | `1.0/NORMAL` | `3.0/WARNING` | `3.0/WARNING` | `1@0.947` | Pero okay lang sa kanila na alam hindi formal na ano. Kasi ang purpose niyan, for everyday life, hindi ka naman yung formal. |
| 45 | `EVT-707427` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.935` | So, mag-snap. So... Meron, di mo alam? Ito, tas... Yung... |
| 46 | `EVT-838622` | `1.2/NORMAL` | `1.2/NORMAL` | `1.2/NORMAL` | `0@0.474` | Dahil naman kami, sabihin namin, papatay kita, gano'n. Okay nun sa'yo, huwag makarili ka nun. Hindi, hindi kita papatay sa'yo ngayon, ha? Thank you! |
| 47 | `EVT-870932` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.607` | yung layo tapos kung gano'n. Kasi habang tinatanong ka namin, data collection na rin yun. So barang sasagot ka na lang. |
| 48 | `EVT-148179` | `5.0/THREAT` | `5.0/THREAT` | `5.0/THREAT` | `1@0.589` | Kaya may sinabihan ka na papatayin ka, gano'n, ayun. Tapos, ayun, may picture din. Kung mapapansin mo dito, ordinary speech, syempre, wala. |
| 49 | `EVT-177463` | `9.2/DANGER` | `9.2/DANGER` | `9.2/DANGER` | `0@0.92` | O nga ba na, another explanation para papatayin kita. |
| 50 | `EVT-333565` | `5.0/THREAT` | `5.0/THREAT` | `5.0/THREAT` | `0@0.994` | hindi ko sinabing papatayin kita pero parang pinapaalam ko na yun yung gusto kong mangyari doon na papasok yung context engine namin |
| 51 | `EVT-539142` | `1.0/NORMAL` | `6.0/THREAT` | `6.0/THREAT` | `1@0.956` | Makita na karmahin siya. Good. Gusto mo makita karmahin? Oo. Like, parang karma ba? Like, anong gusto mo masawa mo yan? |
| 52 | `EVT-576305` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.747` | Ayun, ano gusto mo sabihin sa kanya? Anong mura? Charot. Ang mura? Ang mulo? Ang anulong? Poker. |
| 53 | `EVT-589587` | `1.0/NORMAL` | `3.0/WARNING` | `3.0/WARNING` | `1@0.995` | Mahihiya ka, ganun. Hindi ka marunong mahihiya. Walang pagsisiisi. Ganun. |
| 54 | `EVT-605993` | `6.0/THREAT` | `6.0/THREAT` | `6.5/THREAT` | `1@0.962` | Hindi ka marunong mahiya, walang pagsisisi. Yan ang mga sinasabi ng threat. Groovy threat na yun! |
| 55 | `EVT-703279` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `1@0.838` | Ito na rin yung para magiging serve na pwede may playback dito kung paano ka magsalita. Hindi ka maramang mahiya palang kasi si... Ayan, parang paano ka magsalita. |
| 56 | `EVT-711015` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `2@0.858` | kung ano yung intention mo sa pagsasabi mo. Parang ito na yung pwede maging evidence. |
| 57 | `EVT-826633` | `1.0/NORMAL` | `6.0/THREAT` | `7.2/THREAT` | `1@0.975` | intense na senaryo na nakakadelikado na sa ano mo. Pero ang ganyan for improvement is sinari. |
| 58 | `EVT-855950` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `1@0.692` | Technically, hindi siya, hindi mo siya makakonsider na ano eh. Hindi ba siya nakakasabi? Kasi parang ito maganda. |
| 59 | `EVT-061241` | `1.0/NORMAL` | `1.0/NORMAL` | `1.0/NORMAL` | `0@0.504` | Gano'n na pa rin mag-ice ito, magmaya just yun ah, itapon mo na lang ito, yung mga support, eto. |
| 60 | `EVT-069818` | `DROPPED` | `DROPPED` | `DROPPED` | `None` | *(empty — `raw_rms=0.0023` rejected)* |
| 61 | `EVT-156342` | `1.0/NORMAL` | `3.0/WARNING` | `3.0/WARNING` | `3@0.886` | So maya pwede mo siyang bagunin dito. |
