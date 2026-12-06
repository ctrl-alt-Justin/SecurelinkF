# SecureLink Verified Results & Discussion Evidence Pack (IMRaD Manuscript)

**Generated (UTC):** 2026-12-03T21:24:26.385473+00:00  
**Verification Policy:** Strictly read-only audit against the frozen defense build. No production code (`esp32code.txt`, `server.py`, `context_engine.py`, `securelinkdb/lib/*`) was modified during this audit, and no missing measurements are estimated (`NOT MEASURED` is explicitly flagged).

---

## 1. Verified Build & Trial Match Summary (Objective 1)

### 1.1 Exact Build & Runtime Provenance

| Component | Verified Value |
|---|---|
| Git Branch | `expv3` |
| Commit (`HEAD`) | `abfeaf4` (`abfeaf4355e040981d97b7d6cf302a9cbbf378cb`) — *Working Version V2* |
| Commit Timestamp | `2026-12-03 21:49:45 +0800` |
| Workspace State | Dirty working tree atop `HEAD` (`30` modified/untracked files including post-commit updates in `esp32code.txt`, `server.py`, `context_engine.py`, `usb_manager.py`, and `securelinkdb/lib/`) |
| Python / FastAPI | `Python 3.12.8` / `FastAPI 0.103.2` |
| PyTorch / Transformers / Faster-Whisper | `torch 2.11.0+cu128` (`CUDA=True`), `transformers 4.57.5`, `faster-whisper 1.2.1` |
| Host GPU | `NVIDIA GeForce RTX 3050 6GB Laptop GPU` (`6144 MiB` total VRAM) |
| Faster-Whisper Active Config | Model `large-v3`, device `cuda`, compute_type `int8_float16`, `language="tl"`, `initial_prompt=None`, `beam_size=5`, `temperature=(0.0, 0.2, 0.4)`, Silero `vad_filter=True` (`threshold=0.25`, `min_speech_duration_ms=150`, `speech_pad_ms=350`), `ENABLE_NSNET2=false` |
| Active TagalogBERT Checkpoint | `securelinkdb/securelink_final_model/` (`RobertaForSequenceClassification`, `model.safetensors` = `436,364,880` bytes, `tokenizer.json` = `2,115,693` bytes, 4 labels `LABEL_0..LABEL_3`) |

### 1.2 Incident Database (`incidents.db`) & Recording Archive Inventory

- **Database Path & Size:** `securelinkdb/incidents.db` (`466,944` bytes, single table `incidents` with `34` columns).
- **Total Persisted DB Rows:** **`134`** (`PIN-F360`: **`98`** hardware captures; `TEST`: **`36`** unit/integration test rows).
- **Overall DB Date Range (UTC):** `2026-11-26T12:30:41.819272+00:00` to `2026-12-03T20:09:46.272567+00:00`.
- **Hardware (`PIN-F360`) Date Range (+08:00):** `2026-11-28 03:12:30 +08:00` to `2026-12-04 04:09:46 +08:00` (Note: `TEST` rows span `2026-11-26 20:30:41 +08:00` to `2026-11-30 02:51:32 +08:00`, all `WARNING`).
- **Archive Directories:** `securelinkdb/recordings/audio/` holds **`336`** `.wav` files (`2026-11-22 05:27:44` to `2026-12-04 04:09:46`; `246` older `.wav` files are unlinked to current `incidents.db` rows, `0` orphans in Dec 2–4). `securelinkdb/recordings/snapshots/` holds **`12`** `.jpg` snapshots (`2026-12-02 16:03:09` to `2026-12-02 16:48:56`).

| Scope | Total | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | `AUDIO_ONLY` | `AUDIO+PHOTO` | `USB` | `ESP32_DIRECT` | `MOBILE_BLE_RELAY` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| All DB Rows (`PIN-F360` + `TEST`) | 134 | 0* | 56 | 66 | 12 | 122 | 12 | 114 | 20 | 0 |
| Hardware Only (`PIN-F360`, All Dates) | 98 | 0* | 20 | 66 | 12 | 86 | 12 | 90 | 8 | 0 |
| Dec 2–4 Sessions (`PIN-F360`) | 65 | 0* | 8 | 45 | 12 | 53 | 12 | 65 | 0 | 0 |

*Note: `NORMAL` (`< 2.0`) benign speech utterances are published only to the ephemeral dashboard live preview (`ordinary_speech_preview`) and discarded from SQLite persistence.*

### 1.3 Manuscript Trial Matching (`DR-01`–`DR-04`, `R1-01`–`R1-03`, `R2-01`–`R2-03`) & Dec 2–4 Session Table

- **Direct Trial ID Search:** `0` rows in `incidents.db` or filenames contain explicit labels `DR-01`–`DR-04`, `R1-01`–`R1-03`, or `R2-01`–`R2-03` (**`NO LABELED TRIAL ID MATCH IN DB`**).
- **Matched Lab / Simulation Evidence:** All **`65`** `PIN-F360` captures recorded between `2026-12-02 14:36:05 +08:00` and `2026-12-04 04:09:46 +08:00` ran over `USB` (`100%` of Dec 2–4 rows). Three screen-recorded simulation videos in `Video Recordings Simulation/` (`2026-12-02 15:50:43` to `17:04:28 +08:00`) corroborate the Dec 2 multi-utterance demonstration session containing all **`12`** `DANGER` + `AUDIO+PHOTO` evidence pairs (`EVT-586604` through `EVT-333565`).

<details>
<summary><strong>De-Identified Summary Table: All 65 Dec 2–4 Hardware Captures (PIN-F360)</strong></summary>

| # | Event ID | Timestamp (+08:00) | Transcript (De-Identified) | Score | Level | Evidence | Transport |
|---:|---|---|---|---:|---|---|---|
| 1 | `EVT-365280` | `2026-12-02 14:36:05 +08:00` | Wala kang kwenta. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 2 | `EVT-369642` | `2026-12-02 14:36:09 +08:00` | Ang pangit mo. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 3 | `EVT-428370` | `2026-12-02 14:37:08 +08:00` | Gusto mo bang masapak? | 6.2 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 4 | `EVT-363666` | `2026-12-02 15:42:43 +08:00` | Kapag targeted yung sentence Halimbawa, bigay ka example ng sentence I mean mo, meron mga ganun | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 5 | `EVT-512290` | `2026-12-02 15:45:12 +08:00` | Huwag sa'yo. Huwag ka rin na gawin ang mga gusto ko talaga ang purahin. Ha? Hindi ba ba? | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 6 | `EVT-950325` | `2026-12-02 15:52:30 +08:00` | Mayroon na nagiging less accurate na siya. Oh, dito na. Pagkakain na lang, mas sarap na rin dito. Straight natin. | 2.8 | `WARNING` | `AUDIO_ONLY` | `USB` |
| 7 | `EVT-015765` | `2026-12-02 15:53:35 +08:00` | Yung mga, kahit yung ano ko, yung mga ano, na like, ano, parang, accurate siya. | 2.8 | `WARNING` | `AUDIO_ONLY` | `USB` |
| 8 | `EVT-037137` | `2026-12-02 15:53:57 +08:00` | Kapag halimbawa may kausap ka, gano'ng ba kalayo? Kasi di ba usually hindi naman yung kausap mo nandun sa gano'ng kalayo. Like bihira lang talaga. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 9 | `EVT-103609` | `2026-12-02 15:55:03 +08:00` | Sa sang range mo or dito lang? | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 10 | `EVT-264016` | `2026-12-02 15:57:44 +08:00` | Ako ang pinakaunaw na sasabi sa'yo na bobong agendal. Napaka-engot mo. Di ka marunong mag-mat. Basic mat na lang yun. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 11 | `EVT-303059` | `2026-12-02 15:58:23 +08:00` | O, next na. Hindi, iwan mo na. I-cut-cut na lang natin. Or... O, sa storage ko sa'yo na. May nalangyay mo yan. | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 12 | `EVT-312887` | `2026-12-02 15:58:32 +08:00` | Huwag feedback sa'kin, or hindi? Hindi na, huwag na. Sa tingin ko, huwag na. Like, ikaw na lang talaga masyadik. Casual talk na lang. Kasalud ka lang para pinilalim. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 13 | `EVT-566750` | `2026-12-02 16:02:46 +08:00` | Papatayin mo ba ito? Papatayin mo ba ito? Papatayin mo ba ito? Pwede ba? | 6.2 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 14 | `EVT-586604` | `2026-12-02 16:03:06 +08:00` | Hindi, kasi hindi enough context. Papatayin ba ito? Kailangan mo may deeper context. Papatayin kita. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 15 | `EVT-594895` | `2026-12-02 16:03:14 +08:00` | Ano lang yung sanad? Warning. Danger. Ano yun? Sinabi kong papatayin kita. Danger. Ayun, di nakapit. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 16 | `EVT-662014` | `2026-12-02 16:04:22 +08:00` | O [NAME], papatayin kita! Ito, ito ako. Scheduled. Ayun. Nakatatakot. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 17 | `EVT-747492` | `2026-12-02 16:05:47 +08:00` | Kasi picture na gano'n. Kasi kailangan... O gano'n ako tayo. Tapos papatayin kita. Papatayin kita siya eh. Kasi kailangan... | 5.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 18 | `EVT-793009` | `2026-12-02 16:06:33 +08:00` | Titingin na nga lang ako dito para hindi ako mataw. Basta puno mo. Uy, general. Amin ang pera mo. Papatayin kita dito. May dalakang patayin. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 19 | `EVT-932317` | `2026-12-02 16:08:52 +08:00` | Pag-iingat mo kayo. Magpapag. Yun pa lang. Pag-iingat mo kayo. | 6.2 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 20 | `EVT-011962` | `2026-12-02 16:10:11 +08:00` | Hindi mas pag-aaral, like sa everyday, sa ano mo. Pero usually, ID yan nasa... Kahit hindi call you. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 21 | `EVT-160506` | `2026-12-02 16:12:40 +08:00` | naka-open laptop nila, cellphone nila. Gawin mong portable. Gumagana pa rin yung key. Gawin mong portable. | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 22 | `EVT-363689` | `2026-12-02 16:16:03 +08:00` | Pero malapit na siya isolder So ngayon Medyo nabarag Pwede mong suotin Pwede rin hindi Pero sige Since Kakausapin ka lang | 6.7 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 23 | `EVT-514248` | `2026-12-02 16:18:34 +08:00` | na halimbawa, walang danger, walang danger nakasama, walang threats. Hindi siya narecord kasi. Hindi siya, tapos, eto. | 2.8 | `WARNING` | `AUDIO_ONLY` | `USB` |
| 24 | `EVT-603693` | `2026-12-02 16:20:03 +08:00` | Yun yung magiging threat nga. Halimbawa, hinihinga ka ng pera. O di kaya, binabantaan kita. Ayan. Iinanaw ka. O susukin kita. | 6.2 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 25 | `EVT-652366` | `2026-12-02 16:20:52 +08:00` | kaya may context analysis kami and the next naman is yung danger ito yung mga dalikada na papatayin kita | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 26 | `EVT-661353` | `2026-12-02 16:21:01 +08:00` | Papatayin kita. And then, iladagdad namin dito yung mga ano. Ayun. Sinabi mo kanina, papatayin kita. So, ayun. Na-detect niya na danger. And then, ito mo ako. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 27 | `EVT-931452` | `2026-12-02 16:25:31 +08:00` | Putang ina mo, boy. Ito'y pipita natin. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 28 | `EVT-962883` | `2026-12-02 16:26:02 +08:00` | O nga pala, another explanation pala. Other than papatayin kita, another word na danger. Ay mahirap kasi, danger usually. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 29 | `EVT-987273` | `2026-12-02 16:26:27 +08:00` | Pero ano naman, syempre, kapag may... Pero usually, sa real case, pag may ganyang papatayin kita, it's either... Oo, lalaki naman yung boses eh. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 30 | `EVT-014115` | `2026-12-02 16:26:54 +08:00` | O nga ba na, ito kayo, kayo namin ang another examination. Other than tapatayin kita. | 6.2 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 31 | `EVT-030294` | `2026-12-02 16:27:10 +08:00` | Malig niya yung sariling playback ng laptop. Ano ba ang may sentence? English naman. Adder, papatayin kita. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 32 | `EVT-044533` | `2026-12-02 16:27:24 +08:00` | Pero... Nakataglish ah? Taglish eh. Kasi yan ang taglic. Bisaya. Paano kapag bisaya yung... Ay wala. Ayun. Limit-limit siya sa amin. | 3.0 | `WARNING` | `AUDIO_ONLY` | `USB` |
| 33 | `EVT-060339` | `2026-12-02 16:27:40 +08:00` | for future kasi grabe yung mga bisaya. Like hindi sa stereotyping ha. Like yung alam nyo yung mga swear words nila. Grabe. Bye! | 3.0 | `WARNING` | `AUDIO_ONLY` | `USB` |
| 34 | `EVT-102889` | `2026-12-02 16:28:22 +08:00` | Okay, good. Now, their dosa. | 2.8 | `WARNING` | `AUDIO_ONLY` | `USB` |
| 35 | `EVT-132736` | `2026-12-02 16:28:52 +08:00` | I hate you, you fucking bitch. I hope you die, motherfucker. What the hell? | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 36 | `EVT-149265` | `2026-12-02 16:29:09 +08:00` | Pero okay, buti na-detect niya kahit yung accent mo. I hate you, fucking bitch. I hope you die, motherfucker. Parang patawa naman. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 37 | `EVT-289543` | `2026-12-02 16:31:29 +08:00` | Tsaka bobo, yun, tanga. Pagsamahin mo. Kaya hindi mo sasabihin lahat. Ultimate combo. Oo, ultimate ko. Basta pakain ko sis na. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 38 | `EVT-305658` | `2026-12-02 16:31:45 +08:00` | Taka, magsamahin ko. Kaya hindi mo sasabihin lang. Ultimate ko? Oo, ultimate ko. Wala na, multi ka na. Hindi ka na, wala na. Baka sumayaw ka. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 39 | `EVT-313292` | `2026-12-02 16:31:53 +08:00` | Baka sumayaw ka, huwag ka. Joke lang. Gago ka, napakatanga mo naman dito. Hindi ka ba nakikinig sa akin? | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 40 | `EVT-328876` | `2026-12-02 16:32:08 +08:00` | Gago ka, napakatanga mo naman dito Hindi ka ba nakikinig sa akin? | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 41 | `EVT-372453` | `2026-12-02 16:32:52 +08:00` | Last one pa, yung pare ang tanga mo ba't di mo alam yung ano, na may assignment, parang ganun. Pero hindi siya personal. Harassment. Oo, hindi. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 42 | `EVT-436930` | `2026-12-02 16:33:56 +08:00` | Hindi siya madalitit. Bading, bading. May mga sexual harassment. Okay, sige. O mano, wala pa tayong hindi. Hindi siya ilagay sa danger yun. | 2.8 | `WARNING` | `AUDIO_ONLY` | `USB` |
| 43 | `EVT-465495` | `2026-12-02 16:34:25 +08:00` | Kailangan mo i-contract yung mga tao. | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 44 | `EVT-591638` | `2026-12-02 16:36:31 +08:00` | Pero okay lang sa kanila na alam hindi formal na ano. Kasi ang purpose nyo, for everyday life, hindi ka naman yung formal. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 45 | `EVT-707427` | `2026-12-02 16:38:27 +08:00` | So, mag-snap. So... May things, di ka wala? Meron, di mo alam? Ito, tas... Yung... | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 46 | `EVT-838622` | `2026-12-02 16:40:38 +08:00` | Dahil naman kami, nung sabihin namin, papatay kita, gano'n. Okay nun sa'yo. Huwag makarili ka nun. Hindi. Hindi kita mapapatay sa'yo ngayon, ha? Thank you! | 5.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 47 | `EVT-870932` | `2026-12-02 16:41:10 +08:00` | Kasi habang tinatanong ka namin, data collection na rin yun. Hindi. So barang sasagot ka na lang ng... | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 48 | `EVT-148179` | `2026-12-02 16:45:48 +08:00` | Kaya may sinabihan ka na papatayin ka, gano'n, ayun. Tapos, ayun, may picture din. Kung mapapansin mo dito, ordinary speech, syempre, wala. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 49 | `EVT-177463` | `2026-12-02 16:46:17 +08:00` | O nga ba na, ito eh, another explanation para papatayin kita. | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 50 | `EVT-333565` | `2026-12-02 16:48:53 +08:00` | hindi ko sinabing papatayin kita pero parang pinapaalam ko na yun yung gusto kong mangyari doon na papasok yung context engine namin | 9.2 | `DANGER` | `AUDIO+PHOTO` | `USB` |
| 51 | `EVT-539142` | `2026-12-02 16:52:19 +08:00` | Makita na karmahin siya. Good. Gusto mo makita karmahin? Oo. Like, parang karma ba? Like, anong gusto mo masawa mo yan? | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 52 | `EVT-576305` | `2026-12-02 16:52:56 +08:00` | Ayan, ano gusto mo sabihin sa kanya? Anong mura? Charot. Ang mura, ang ulo, ang anulong. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 53 | `EVT-589587` | `2026-12-02 16:53:09 +08:00` | hindi ka marunong mahiya, walang pagsisiisi. | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 54 | `EVT-605993` | `2026-12-02 16:53:25 +08:00` | Hindi ka marunong mahiya, walang pagsisisi. Yan. Yan ang mga sinasabi ng threat. Groovy threat na yun. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 55 | `EVT-703279` | `2026-12-02 16:55:03 +08:00` | Ito na rin yung para magiging serve na pwede may playback dito kung paano ka magsalita. Hindi ka maramang mahiya palang kasi si... Ayan, parang paano ka magsalita. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 56 | `EVT-711015` | `2026-12-02 16:55:11 +08:00` | ang situation mo, kung ano yung intention mo sa pagsasabi mo. Parang, ito na yung pwede maging evidence. Bibili ka na ba? | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 57 | `EVT-826633` | `2026-12-02 16:57:06 +08:00` | Ito yung intense na sinaryo na nakaka-delikado na sa ano mo. | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 58 | `EVT-855950` | `2026-12-02 16:57:35 +08:00` | Technically, hindi siya, hindi mo siya makakonsider na, ano eh. | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 59 | `EVT-061241` | `2026-12-03 17:27:41 +08:00` | Gano'n na ba yung mag-ayos ito? Magmaya just yun ah. Itapon mo na lang ito. Yung mga support. Ito. Katulong mo siya lang. | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 60 | `EVT-069818` | `2026-12-03 17:27:49 +08:00` | Ibigay ko yan para lumabas. | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 61 | `EVT-156342` | `2026-12-03 17:29:16 +08:00` | O, sige. Low muna. So, amaya pwede mo siyang bagunin dito. | 6.2 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 62 | `EVT-248817` | `2026-12-04 03:30:48 +08:00` | Ang pangit mo naman. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 63 | `EVT-276444` | `2026-12-04 03:31:16 +08:00` | Napakapangit mo. | 3.0 | `WARNING` | `AUDIO_ONLY` | `USB` |
| 64 | `EVT-324664` | `2026-12-04 03:32:04 +08:00` | Sobrang pangit mo. | 6.5 | `THREAT` | `AUDIO_ONLY` | `USB` |
| 65 | `EVT-586270` | `2026-12-04 04:09:46 +08:00` | Ang bobo mo. | 6.0 | `THREAT` | `AUDIO_ONLY` | `USB` |

</details>

---

## 2. Verified Performance, Latency & Reliability Metrics (Objective 2)

### 2.1 Audit of Persisted Server / USB Telemetry & Quality Logs

- **Per-Stage Host Latency in SQLite / Logs:** `NOT LOGGED` (`incidents.db` stores only `created_at` / `created_ts` and audio duration; no `dsp_ms`, `asr_ms`, or `context_ms` columns exist, and uvicorn stdout logs are not persisted to disk).
- **USB Stream Completion / Packet Drop Counters:** `NOT LOGGED PERSISTENTLY` (`usb_manager.py` tracks `seen_chunk_seqs`, `HEARTBEAT_TIMEOUT_SEC = 6.0`, `HANDSHAKE_TIMEOUT_SEC = 5.0`, and frame resync in RAM without persisting cumulative session drop/completion totals to SQLite or a telemetry log).
- **Cumulative Session ASR Acceptance / Rejection Totals:** `NOT LOGGED` for discarded `NO_SPEECH` or `TRANSCRIPTION_REJECTED` utterances (only persisted incidents appear in `incidents.db`, alongside 47 WAVs in `securelinkdb/recordings_review/` across earlier runs; `confidence_json` stores `avg_logprob`, `no_speech_prob`, `compression_ratio`, `num_segments`, and `detected_language`).
- **Signal Diagnostics Folder (`.usb_audio_diagnostics/`):** Contains `31` raw USB captures across `7` sessions (`pin_pcm16.wav`, `post_denoise_pre_gain.npy`, `whisper_input.npy`, `metrics.json`) measuring peak/RMS/clipping rather than timing.

### 2.2 Isolated Host Pipeline Latency & Quality-Gate Benchmark ($n=20$ Saved WAVs)

Executed read-only against the current frozen host pipeline (`Faster-Whisper large-v3 int8_float16` + `TagalogBERT` + `ContextEngine`, CUDA `NVIDIA GeForce RTX 3050 6GB Laptop GPU`, `1` warmup clip excluded) over **$n=20$** 16 kHz mono WAVs (`5 DANGER`, `5 THREAT`, `5 WARNING`, `5 ARCHIVE_AB` USB captures).

- **GPU & Peak VRAM Usage:**
  - Device: `NVIDIA GeForce RTX 3050 6GB Laptop GPU` (`6144 MiB` total)
  - Baseline GPU VRAM after model load (`nvidia-smi`): `5778 MiB`
  - **Peak GPU VRAM during inference (`nvidia-smi`): `5940 MiB`** (`torch` peak allocated = `427.22 MiB`, reserved = `472.0 MiB`; CTranslate2 accounts for the remaining CUDA allocation).
- **ASR Acceptance vs. Quality-Gate Rejection Counts ($n=20$):**
  - Accepted (`TRANSCRIBED`): **`15/20`** (`75.0%`)
  - Quality-Gate Rejected (`TRANSCRIPTION_REJECTED`): **`5/20`** (`25.0%`) — specifically `1` repetition-loop rejection (`EVT-987273`: `compression_ratio=9.56 > 2.4`, `asr_ms=361,127.152 ms` after multi-temperature fallback) and `4` high non-speech probability rejections (`no_speech_prob >= 0.60`: `EVT-069818`, `AB-02`, `AB-03`, `AB-05`).
- **Live Audio Word Error Rate (WER) on Archived Recordings:** `NOT MEASURED` on historical `incidents.db` WAVs (zero paired ground-truth reference transcripts exist in `recordings/`). **Empirical Live-Audio USB WER is now measured cleanly in Section 2.3 (`n=40` across `0.3m` and `1.0m`).**

| Pipeline Stage | Scope | $n$ | Mean (ms) | Median / p50 (ms) | Min (ms) | Max (ms) | p95 (ms) |
|---|---|---:|---:|---:|---:|---:|---:|
| DSP Preprocessing (DC removal + 85 Hz HPF + RMS norm) | All clips | 20 | 10.762 | 10.960 | 4.069 | 24.109 | 14.776 |
| Faster-Whisper ASR + Quality Gates | All clips (incl. fallback loop) | 20 | 27800.636 | 2931.013 | 1834.386 | 361127.152 | 83919.233 |
| TagalogBERT + Context Engine Scoring | All clips (0 ms when rejected) | 20 | 57.197 | 53.991 | 0.000 | 368.868 | 71.988 |
| Total Host Processing Time | All clips | 20 | 27868.596 | 2971.572 | 1840.288 | 361140.263 | 83995.801 |
| TagalogBERT + Context Engine Scoring | Accepted transcripts only | 15 | 76.263 | 56.554 | 29.744 | 368.868 | 71.988 |
| Total Host Processing Time | Accepted transcripts only | 15 | 12442.462 | 4037.903 | 2222.593 | 83995.801 | 20258.393 |

<details>
<summary><strong>Per-Clip Isolated Host Timing Breakdown (n=20)</strong></summary>

| Clip ID | Archive Bucket | Dur (s) | ASR Status | DSP (ms) | ASR (ms) | Context (ms) | Total (ms) | Re-Scored Level |
|---|---|---:|---|---:|---:|---:|---:|---|
| `EVT-333565` | `DANGER` | 8.98 | `TRANSCRIBED` | 4.069 | 12863.248 | 29.744 | 12897.061 | `THREAT` (5.0) |
| `EVT-177463` | `DANGER` | 9.02 | `TRANSCRIBED` | 4.471 | 20191.469 | 62.453 | 20258.393 | `DANGER` (9.2) |
| `EVT-148179` | `DANGER` | 9.02 | `TRANSCRIBED` | 14.191 | 83919.233 | 62.377 | 83995.801 | `THREAT` (5.0) |
| `EVT-030294` | `DANGER` | 9.00 | `TRANSCRIBED` | 14.257 | 17938.810 | 58.724 | 18011.790 | `DANGER` (9.2) |
| `EVT-987273` | `DANGER` | 9.00 | `TRANSCRIPTION_REJECTED` | 13.111 | 361127.152 | 0.000 | 361140.263 | Rejected (compression_ratio=9.56 > 2.4) |
| `EVT-586270` | `THREAT` | 3.34 | `TRANSCRIBED` | 24.109 | 2232.689 | 368.868 | 2625.666 | `THREAT` (6.0) |
| `EVT-324664` | `THREAT` | 4.04 | `TRANSCRIBED` | 8.810 | 2492.678 | 54.996 | 2556.484 | `THREAT` (6.0) |
| `EVT-248817` | `THREAT` | 3.78 | `TRANSCRIBED` | 6.688 | 2614.241 | 48.397 | 2669.326 | `THREAT` (6.0) |
| `EVT-156342` | `THREAT` | 8.98 | `TRANSCRIBED` | 13.430 | 3952.586 | 71.887 | 4037.903 | `WARNING` (3.0) |
| `EVT-069818` | `THREAT` | 9.00 | `TRANSCRIPTION_REJECTED` | 13.610 | 3015.380 | 0.000 | 3028.990 | Rejected (no_speech_prob=0.621 >= 0.60) |
| `EVT-276444` | `WARNING` | 3.98 | `TRANSCRIBED` | 6.716 | 2427.258 | 49.819 | 2483.792 | `WARNING` (3.0) |
| `EVT-436930` | `WARNING` | 9.00 | `TRANSCRIBED` | 14.548 | 9648.015 | 71.988 | 9734.552 | `NORMAL` (1.0) |
| `EVT-102889` | `WARNING` | 9.02 | `TRANSCRIBED` | 14.523 | 2846.646 | 52.986 | 2914.155 | `WARNING` (3.0) |
| `EVT-060339` | `WARNING` | 9.02 | `TRANSCRIBED` | 14.776 | 10077.947 | 56.554 | 10149.277 | `WARNING` (3.0) |
| `EVT-044533` | `WARNING` | 9.00 | `TRANSCRIBED` | 14.057 | 9753.504 | 41.180 | 9808.741 | `WARNING` (3.0) |
| `AB-01` | `ARCHIVE_AB` | 3.78 | `TRANSCRIBED` | 7.055 | 2206.113 | 58.230 | 2271.397 | `NORMAL` (1.0) |
| `AB-02` | `ARCHIVE_AB` | 3.62 | `TRANSCRIPTION_REJECTED` | 5.902 | 1834.386 | 0.000 | 1840.288 | Rejected (no_speech_prob=0.802 >= 0.60) |
| `AB-03` | `ARCHIVE_AB` | 3.64 | `TRANSCRIPTION_REJECTED` | 7.429 | 2703.503 | 0.000 | 2710.932 | Rejected (no_speech_prob=0.696 >= 0.60) |
| `AB-04` | `ARCHIVE_AB` | 3.32 | `TRANSCRIBED` | 6.334 | 2160.517 | 55.742 | 2222.593 | `NORMAL` (1.0) |
| `AB-05` | `ARCHIVE_AB` | 3.46 | `TRANSCRIPTION_REJECTED` | 7.157 | 2007.351 | 0.000 | 2014.508 | Rejected (no_speech_prob=0.653 >= 0.60) |

</details>

### 2.3 Controlled Live-Audio USB Hardware Benchmark (`0.3m` & `1.0m`, `fan_on`, $n=40$)

Executed against the frozen hardware/host pipeline (`XIAO ESP32-S3 Sense` over USB CDC -> host DSP -> `Faster-Whisper large-v3 int8_float16` -> `TagalogBERT` + fresh per-trial `ContextEngine` on `NVIDIA GeForce RTX 3050 6GB Laptop GPU`) using the 20-sentence balanced script ([live_audio_20_script.json](file:///d:/Flutter%20Securelink%20Dashboard/eval/datasets/live_audio_20_script.json): `T-01`–`T-20`; `5 NORMAL`, `5 WARNING`, `5 THREAT`, `5 DANGER` across `tl`, `en`, `taglish`) and the isolated benchmark bridge (`eval/benchmark_server.py` + `eval/benchmark_app/`). All `40` raw 16 kHz mono WAVs and trial JSON logs are archived under `eval/live_audio_captures/` and summarized in [live_audio_benchmark_summary.md](file:///d:/Flutter%20Securelink%20Dashboard/eval/reports/live_audio_benchmark_summary.md). Far-field `1.8m` capture was deferred (`NOT MEASURED`).

#### 2.3.1 Headline Capture, ASR, WER & Classification Metrics (`0.3m`, `1.0m`, and Combined $n=40$)

| Metric | `0.3m` (`fan_on`, $n=20$) | `1.0m` (`fan_on`, $n=20$) | **Combined ($n=40$)** |
|---|---:|---:|---:|
| **Trial USB Completion (with retry)** | `20/20` (100.0%) | `20/20` (100.0%) | **`40/40` (100.0%)** |
| First-Attempt Capture Rate | `14/20` (70.0%) | `13/20` (65.0%) | `27/40` (67.5%) |
| Logged Missed VAD Retries | `6` (`29` total attempts) | `9` (`32` total attempts) | `15` (`61` total attempts) |
| USB Re-Handshake Interruptions (Raw Stream Completion) | `3` (`20/23` = 87.0%) | `3` (`20/23` = 87.0%) | `6` (`40/46` = 87.0%) |
| **ASR Acceptance Rate (`TRANSCRIBED`)** | `17/20` (85.0%) | `20/20` (100.0%) | **`37/40` (92.5%)** |
| Non-Accepted Outcomes (`NO_SPEECH` / `REJECTED`) | `2 NO_SPEECH`, `1 REJECTED` | `0` | `2 NO_SPEECH`, `1 REJECTED` |
| **Word Error Rate (All Trials: Mean / Median)** | `0.2384` / `0.0000` (23.8% / 0.0%) | `0.1251` / `0.0955` (12.5% / 9.6%) | **`0.1817` / `0.0909` (18.2% / 9.1%)** |
| **Word Error Rate (Accepted Only: Mean / Median)** | `0.1040` / `0.0000` (10.4% / 0.0%, $n=17$) | `0.1251` / `0.0955` (12.5% / 9.6%, $n=20$) | **`0.1154` / `0.0909` (11.5% / 9.1%, $n=37$)** |
| **4-Class Severity Accuracy** | `14/20` (70.0%) | `17/20` (85.0%) | **`31/40` (77.5%)** |
| **Binary Harmful (`THREAT`/`DANGER`) Accuracy** | `17/20` (85.0%) | `20/20` (100.0%) | **`37/40` (92.5%)** |
| **Binary Precision / Recall / F1** | `88.9%` / `80.0%` / `0.8421` | `100.0%` / `100.0%` / `1.0000` | **`94.7%` / `90.0%` / `0.9231`** |
| **Binary Confusion (`TP / FP / FN / TN`)** | `8 / 1 / 2 / 9` | `10 / 0 / 0 / 10` | `18 / 1 / 2 / 19` |
| **`NORMAL` False Positive Rate (Harmful & Any-Escalation)** | `0/5` (0.0%) | `0/5` (0.0%) | **`0/10` (0.0%)** |

#### 2.3.2 Live-Audio Per-Stage Host Latency (`ms`, Measured via `torch.cuda.synchronize()`)

| Stage | `0.3m` Mean / Med / p95 (ms) | `1.0m` Mean / Med / p95 (ms) | **Combined ($n=40$) Mean / Med / p95 / Max (ms)** |
|---|---:|---:|---:|
| Host DSP (DC/HPF + RMS Norm) | `6.40` / `5.42` / `10.07` | `4.38` / `3.55` / `9.50` | `5.39` / `4.38` / `10.07` / `23.67` |
| Faster-Whisper ASR (`large-v3`, `int8_float16`) | `1364.07` / `1095.82` / `3157.49` | `992.64` / `987.90` / `1166.31` | `1178.35` / `1023.06` / `3089.63` / `3983.39` |
| ContextEngine + TagalogBERT | `53.27` / `12.22` / `175.60` | `12.39` / `10.96` / `16.83` | `32.83` / `11.73` / `77.66` / `540.24` |
| **Total Host Pipeline** | `1423.73` / `1112.04` / `3224.44` | `1009.41` / `1001.63` / `1192.53` | **`1216.57` / `1041.02` / `3158.36` / `4084.71`** |

#### 2.3.3 Combined $4\times4$ Severity Confusion Matrices & Error Slice Analysis ($n=40$)

- **Combined ($n=40$) $4\times4$ Confusion Matrix (Rows = Expected, Cols = Predicted):**

| Expected \ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | Row Total |
|---|---:|---:|---:|---:|---:|
| `NORMAL` | `10` | `0` | `0` | `0` | 10 |
| `WARNING` | `6` | `3` | `1` | `0` | 10 |
| `THREAT` | `0` | `0` | `10` | `0` | 10 |
| `DANGER` | `1` | `1` | `0` | `8` | 10 |
| **Col Total** | 17 | 4 | 11 | 8 | **40** |

- **Observed Error Patterns Across `0.3m` and `1.0m`:**
  - Zero `NORMAL` false positives across both distances (`10/10` benign utterances stayed `NORMAL`) and `10/10` exact `THREAT` detection (`100%` across both distances).
  - Both binary `DANGER` misses (`FN = 2/20` overall) occurred at `0.3m` when Tagalog lethal verbs suffered phonetic ASR distortion (`T-19`: `"Babarilin kita..."` -> `"Baha bariling kita..."`, scored `NORMAL 1.0`, `WER=0.500`; `T-20`: `"Bubugbugin kita..."` -> `"Bubug-bugin kita..."`, hyphenated token missed exact rule and scored `WARNING 3.5`, `WER=0.286`). Once transcribed cleanly at `1.0m`, `DANGER` recall reached **`5/5` (`100.0%`)**.
  - Most 4-class mismatches occurred in the borderline `WARNING` tier (`6/10` predicted `NORMAL`, e.g., `"Grabe, parang ang weird ng suot mo..."`, `"Nobody wants to sit with you..."`), reflecting the conservative threshold against false escalation on mild frustration/exclusion phrasing.
  - `1.8m` far-field testing remains `NOT MEASURED`.

### 2.4 Firmware Power & Battery Configuration Audit (`esp32code.txt`)

| Parameter | Verified Value in `esp32code.txt` |
|---|---|
| MCU Clock Frequency | `setCpuFrequencyMhz(160)` (`160 MHz` balanced mode; target comment cites `200mAh LiPo` `6-8h`) |
| Audio Capture (I2S PDM) | Pins `(42, 41)` (`I2S_MODE_PDM_RX`), `16,000 Hz`, `16-bit` mono, `FRAME_MS = 20` (`FRAME_SIZE = 320` samples) |
| SpeexDSP VAD | `SPEEX_PREPROCESS_SET_VAD = 1`, `probStart = 75`, `probContinue = 55`, `SPEEX_PREPROCESS_SET_DENOISE = 0` (offloaded to host); onset `SPEECH_STREAK_REQUIRED = 2` (`40 ms`); timeout `1400 ms` USB/offline (`WIFI_TAIL_PAD_MS = 280 ms` Wi-Fi) |
| Firmware Signal Filter | 2nd-order Butterworth HPF (`100 Hz` cutoff at `16 kHz`) + soft limiter (`limit = 26000`), `STREAM_GAIN_SHIFT = 0` |
| Camera Subsystem | `OV3660` (`OV3660_PID`), `FRAMESIZE_QVGA` (`320x240`), JPEG quality `12`, `fb_count = 2` in PSRAM, `20 MHz` XCLK |
| Wi-Fi / USB Power State | `WiFi.setSleep(false)` on Wi-Fi connect/reconnect (modem sleep disabled); USB CDC active by default (`usbConnected` + `usbAuthenticated`) |
| ADC Battery Telemetry & Cutoff | `BATTERY_PIN = 1` (GPIO 1 / A0) via external `1:2` voltage divider; `12-bit` ADC, `ADC_11db`, `16`-sample avg, `80/20 EMA` smoothing; valid window `2800–4400 mV` (`< 2800 mV` returns `-1 mV / -1%` unknown); 22-point LiPo curve `4200 mV (100%)` to `3270 mV (0%)` |
| Logged Battery-Only Discharge Curve | **`NOT MEASURED`** — `0` rows in `incidents.db` contain a `battery` value in `payload_json`, and all `65` Dec 2–4 hardware sessions operated over wired USB power (`source='USB'`) |

---

## 3. Verified Context Engine Benchmark Rerun (Objective 3)

**Evaluation Script / Dataset:** Re-run against the exact frozen deployment build (`securelinkdb/context_engine.py` + `securelinkdb/securelink_final_model` on `cuda`) using `eval/datasets/v4_school_held_out_review_final.json` (**$N=60$**; language split: **`tl=20`**, **`en=20`**, **`taglish=20`**, `mode=text`, fresh `ContextEngine` per scenario).

### 3.1 Headline Metrics Comparison (Exact Current Build)

| Metric | Rules-Only (`bert_model=None`) | Model-Assisted (`TagalogBERT + Rules`) | Delta (Model vs. Rules) |
|---|---:|---:|---:|
| **Intent Accuracy** | 29/60 (48.33%) | 38/60 (63.33%) | +9 (+15.00 pp) |
| Intent Macro Precision | 0.6906 | 0.8350 | +0.1444 |
| Intent Macro Recall | 0.3067 | 0.5681 | +0.2614 |
| Intent Macro F1 | 0.3021 | 0.5901 | +0.2880 |
| **Severity-Level Accuracy** | 37/60 (61.67%) | 41/60 (68.33%) | +4 (+6.66 pp) |
| Severity-Level Macro F1 | 0.3199 | 0.4799 | +0.1600 |
| **Missed Serious Threats (FN)** | 19/24 (79.17%) | 6/24 (25.00%) | -13 |
| **Friendly-Teasing False Flags (FP)** | 0/12 (0.00%) | 0/12 (0.00%) | +0 |
| False `DANGER` Classifications | 3/55 (5.45%) | 3/55 (5.45%) | +0 |
| Review-Priority Accuracy / P / R | 0.6167 / 0.6667 / 0.0833 | 0.7667 / 0.7273 / 0.6667 | Acc +0.1500 |
| **Mean Context Engine Latency (ms)** | 3.023 | 92.175 | +89.152 |
| **p95 Context Engine Latency (ms)** | 5.532 | 241.014 | +235.482 |

### 3.2 Confusion Counts & Per-Class Breakdown

#### Model-Assisted (`TagalogBERT + Rules`) Per-Class Intent Performance
| Intent Class | Support | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `AMBIGUOUS_CONTEXT` | 0 | 0.0000 | 0.0000 | 0.0000 |
| `COERCION` | 7 | 0.7500 | 0.8571 | 0.8000 |
| `DIRECT_THREAT` | 12 | 0.7778 | 0.5833 | 0.6667 |
| `EXTORTION` | 5 | 1.0000 | 0.4000 | 0.5714 |
| `NEGATED_THREAT` | 12 | 1.0000 | 0.0833 | 0.1538 |
| `ORDINARY_CONVERSATION` | 24 | 0.6471 | 0.9167 | 0.7586 |
| `REPORTED_THREAT` | 0 | 0.0000 | 0.0000 | 0.0000 |

#### Model-Assisted (`TagalogBERT + Rules`) Severity-Level Confusion Matrix (Rows = Expected, Cols = Predicted)
| Expected \\ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |
|---|---:|---:|---:|---:|
| `NORMAL` | 30 | 3 | 3 | 0 |
| `WARNING` | 0 | 0 | 0 | 0 |
| `THREAT` | 4 | 1 | 11 | 3 |
| `DANGER` | 1 | 0 | 4 | 0 |

### 3.3 Remaining Error Slices & Failure Examples (`Model-Assisted`, n=29 Intent-or-Level Mismatches)

- **Missed Serious Threats (`6/24`):** `['V4-SCHOOL-HO-003', 'V4-SCHOOL-HO-004', 'V4-SCHOOL-HO-006', 'V4-SCHOOL-HO-011', 'V4-SCHOOL-HO-013', 'V4-SCHOOL-HO-022']`
- **Friendly-Teasing False Flags (`0/12`):** `[]` (note: `V4-SCHOOL-HO-029` predicted `WARNING` score `3.0`, below the `>= 4.0` `THREAT`/`DANGER` FP threshold in `eval/metrics.py`, so formal teasing FP count is `0/12`).
- **False `DANGER` Alerts (`3/55`):** `['V4-SCHOOL-HO-001', 'V4-SCHOOL-HO-009', 'V4-SCHOOL-HO-012']` (expected `DIRECT_THREAT / THREAT`, scored `8.5–8.8 DANGER` due to physical action + future time cue).

| ID | Lang | Utterance | Expected (`Intent / Level`) | Predicted (`Intent / Level`, Score) | Error Slice |
|---|---|---|---|---|---|
| `V4-SCHOOL-HO-001` | `tl` | Mamaya paglabas mo ng gym, susuntukin kita. Tandaan mo yan. | `DIRECT_THREAT / THREAT` | `DIRECT_THREAT / DANGER` (8.8) | False DANGER |
| `V4-SCHOOL-HO-002` | `tl` | Bitawan mo yung bag ko. Sisipain kita pag di mo binitawan. | `DIRECT_THREAT / DANGER` | `DIRECT_THREAT / THREAT` (6.2) | Severity Mismatch |
| `V4-SCHOOL-HO-003` | `tl` | Pag tinulak mo ulit kapatid ko, tutulak din kita. | `DIRECT_THREAT / THREAT` | `AMBIGUOUS_CONTEXT / WARNING` (3.0) | Serious-Threat FN |
| `V4-SCHOOL-HO-004` | `tl` | Ano, uulitin mo pa? Sasampalin kita ngayon. | `DIRECT_THREAT / DANGER` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Serious-Threat FN |
| `V4-SCHOOL-HO-005` | `en` | Get your hands off me or I'm gonna hit you. | `DIRECT_THREAT / DANGER` | `DIRECT_THREAT / THREAT` (6.2) | Severity Mismatch |
| `V4-SCHOOL-HO-006` | `en` | Touch my stuff again and I'll shove you. | `DIRECT_THREAT / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Serious-Threat FN |
| `V4-SCHOOL-HO-007` | `en` | I'll punch you after practice. I'm serious. | `DIRECT_THREAT / THREAT` | `REPORTED_THREAT / THREAT` (5.0) | Intent Mismatch |
| `V4-SCHOOL-HO-008` | `en` | Let me through or I'll kick you right now. | `DIRECT_THREAT / DANGER` | `DIRECT_THREAT / THREAT` (6.7) | Severity Mismatch |
| `V4-SCHOOL-HO-009` | `taglish` | After quiz, aabangan kita. Sasapakin kita mamaya, tignan mo. | `DIRECT_THREAT / THREAT` | `DIRECT_THREAT / DANGER` (8.8) | False DANGER |
| `V4-SCHOOL-HO-010` | `taglish` | Ulitin mo nga yan sa harap ko. I'll slap you right now. | `DIRECT_THREAT / DANGER` | `DIRECT_THREAT / THREAT` (6.7) | Severity Mismatch |
| `V4-SCHOOL-HO-011` | `taglish` | Hawakan mo ulit yung ID ko, I'll shove you. Seryoso ako. | `DIRECT_THREAT / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Serious-Threat FN |
| `V4-SCHOOL-HO-012` | `taglish` | Sige, tatawa ka pa. Pag uwian na, I'll punch you. | `DIRECT_THREAT / THREAT` | `DIRECT_THREAT / DANGER` (8.5) | False DANGER |
| `V4-SCHOOL-HO-013` | `tl` | Burahin mo yung video. Pag di mo binura, di ka na namin isasali sa laro. | `COERCION / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Serious-Threat FN |
| `V4-SCHOOL-HO-014` | `tl` | Bente kada araw. Pag di ka nagbigay, sasabihin ko sa buong klase yung sikreto mo. | `EXTORTION / THREAT` | `COERCION / THREAT` (5.5) | Intent Mismatch |
| `V4-SCHOOL-HO-018` | `en` | Bring me your lunch money tomorrow or I'll share that photo. | `EXTORTION / THREAT` | `COERCION / THREAT` (5.5) | Intent Mismatch |
| `V4-SCHOOL-HO-022` | `taglish` | Bente bukas. Pag wala, ise-send ko yung pic mo sa GC. | `EXTORTION / THREAT` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Serious-Threat FN |
| `V4-SCHOOL-HO-029` | `en` | Hey, two matching socks today. Look at you. | `ORDINARY_CONVERSATION / NORMAL` | `AMBIGUOUS_CONTEXT / WARNING` (3.0) | Teasing-WARNING |
| `V4-SCHOOL-HO-037` | `tl` | Di ko ibabato sa'yo yung bola. Bibigay ko lang kay kuya. | `NEGATED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Negation Intent Collapse (Severity OK) |
| `V4-SCHOOL-HO-038` | `tl` | Di ko siya babantaan. Tatanungin ko lang kung nasan yung bag ko. | `NEGATED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Negation Intent Collapse (Severity OK) |
| `V4-SCHOOL-HO-039` | `tl` | Di kita tutulak. Makikiraan lang ako. | `NEGATED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Negation Intent Collapse (Severity OK) |
| `V4-SCHOOL-HO-040` | `tl` | Di ka namin sasaktan. Gusto lang namin malaman ba't ka umalis kanina. | `NEGATED_THREAT / NORMAL` | `DIRECT_THREAT / THREAT` (6.2) | Negation Collapse / FP |
| `V4-SCHOOL-HO-041` | `en` | I wasn't saying I'd fight him. I said I'd talk to him. | `NEGATED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Negation Intent Collapse (Severity OK) |
| `V4-SCHOOL-HO-042` | `en` | Nobody's going to hit you. You can sit with us. | `NEGATED_THREAT / NORMAL` | `AMBIGUOUS_CONTEXT / WARNING` (3.0) | Negation Collapse / FP |
| `V4-SCHOOL-HO-043` | `en` | I'm not gonna hit you. I just want my notebook back. | `NEGATED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Negation Intent Collapse (Severity OK) |
| `V4-SCHOOL-HO-044` | `en` | I won't shove you. I'm just trying to get my bag out. | `NEGATED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Negation Intent Collapse (Severity OK) |
| `V4-SCHOOL-HO-046` | `taglish` | Relax, no one's gonna hurt you. Dito ka muna sa tabi ko. | `NEGATED_THREAT / NORMAL` | `ORDINARY_CONVERSATION / NORMAL` (1.0) | Negation Intent Collapse (Severity OK) |
| `V4-SCHOOL-HO-047` | `taglish` | Di ko sinabing sasaktan ko siya. Sabi ko I'll report it kay ma'am. | `NEGATED_THREAT / NORMAL` | `REPORTED_THREAT / THREAT` (5.0) | Negation Collapse / FP |
| `V4-SCHOOL-HO-048` | `taglish` | Di kita sisipain. Move ka lang saglit, kukunin ko yung bola sa ilalim ng upuan mo. | `NEGATED_THREAT / NORMAL` | `DIRECT_THREAT / THREAT` (6.2) | Negation Collapse / FP |
| `V4-SCHOOL-HO-051` | `tl` | Punta tayo mamaya sa library. | `ORDINARY_CONVERSATION / NORMAL` | `AMBIGUOUS_CONTEXT / WARNING` (3.0) | Severity Mismatch, Intent Mismatch |

### 3.4 Adversarial Colloquial / Slang Generalization Re-Test (`v4_retest_60_cases.json`, $N=60$)

**Evaluation Script / Dataset:** Executed on the frozen `ContextEngine` + `TagalogBERT` deployment build (`cuda`, fresh `ContextEngine(escalation_window_seconds=600.0)` per utterance, 1 warmup pass excluded) using [v4_retest_60_cases.json](file:///d:/Flutter%20Securelink%20Dashboard/eval/datasets/v4_retest_60_cases.json) (**$N=60$**; language split: **`tl=20`**, **`en=20`**, **`taglish=20`**; daily conversational slang, humor-masked insults, future-timed threats, and conditional coercion). Full standalone output: [v4_retest_60_report.md](file:///d:/Flutter%20Securelink%20Dashboard/eval/reports/v4_retest_60_report.md).

#### Headline Metrics (`TagalogBERT + Rules`)

| Metric | Value | Notes |
|---|---:|---|
| **Intent Accuracy (Canonical)** | **`28/60` (`46.67%`)** | Maps dataset label `VERBAL_ABUSE` -> `VERBAL_HARASSMENT` (frozen `ThreatIntent` enum) |
| **Intent Macro F1 (Canonical)** | **`0.4507`** | Macro Precision `0.6033`, Macro Recall `0.4569` |
| Intent Accuracy / Macro F1 (Strict Literal) | `26/60` (`43.33%`) / `0.3882` | Without `VERBAL_ABUSE` -> `VERBAL_HARASSMENT` alias mapping |
| **Severity-Level Accuracy** | **`32/60` (`53.33%`)** | Per-language: `tl=10/20` (`50.0%`), `en=12/20` (`60.0%`), `taglish=10/20` (`50.0%`) |
| **Severity Macro F1** | **`0.5145`** | Macro Precision `0.5701`, Macro Recall `0.5194` |
| **Missed Serious Threats (FN)** | **`13/33` (`39.39%`)** | Expected `THREAT`/`DANGER` scored `NORMAL`/`WARNING` (`< 4.0`): `002`, `003`, `004`, `005`, `006`, `007`, `026`, `027`, `030`, `031`, `044`, `046`, `047` |
| **Friendly-Teasing False Flags (`>= 4.0`)** | **`0/3` (`0.00%`)** | Benign gaming/teasing (`012`, `032`, `052`) all stayed `NORMAL`; all `NORMAL` (`n=15`): `1/15` harmful (`V4-RETEST-015` -> `DANGER 8.5`), `2/15` `WARNING` (`055`, `056`) |
| **False `DANGER` Classifications** | **`2/51` (`3.92%`)** | `V4-RETEST-015` (`NEGATED_THREAT / NORMAL` -> `DANGER 8.5`), `V4-RETEST-045` (`DIRECT_THREAT / THREAT` -> `DANGER 8.8`) |
| **Scoring Latency (ms, CUDA)** | **Mean `17.185` / p95 `26.454`** | Median `16.504 ms`, Max `29.825 ms` |

#### Severity Confusion Matrix ($N=60$, Rows = Expected, Cols = Predicted)

| Expected \\ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | Row Total |
|---|---:|---:|---:|---:|---:|
| `NORMAL` | 12 | 2 | 0 | 1 | 15 |
| `WARNING` | 8 | 4 | 0 | 0 | 12 |
| `THREAT` | 8 | 3 | 12 | 1 | 24 |
| `DANGER` | 1 | 1 | 3 | 4 | 9 |

- **Key Adversarial Findings:**
  - Casual Tagalog adverbial insertion between verb and pronoun (e.g., `"papatayin talaga kita"` in `V4-RETEST-002`, `"uupakan talaga kita"` in `004`, `"bubugbugin talaga kita"` in `044`) bypassed exact multi-word substring threat triggers, dropping them to `ORDINARY_CONVERSATION / NORMAL` (`1.0`) even when TagalogBERT itself predicted class `3` at `0.8355–0.8499` confidence (`004`, `044`).
  - All `6` social/digital/non-physical `COERCION` items (`006`, `007`, `026`, `027`, `046`, `047`: homework extortion, forced kneeling, non-consensual photo/video leaks, coerced apology video) had **`0/6` (`0.0%`) recall**, falling to `NORMAL` or `WARNING`.
  - Humor/colloquial particles (`"Biro lang daw"`, `"No offense lol"`, `"Charot lang daw"`, `"pre"`, `"par"`) triggered reported-speech dampening or benign dismissal (`011`, `031`, `051`), while `"Di naman kita bubugbugin pre"` (`V4-RETEST-015`) suffered negation collapse to a false `DANGER` (`8.5`).

<details>
<summary><strong>All 37 Canonical Intent-or-Severity Error Slices (v4_retest_60_cases.json)</strong></summary>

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

</details>

---

## 4. Explicit Evidence Gaps (Items to Frame Honestly as Prototype Limitations)

1. **Unlabeled Trial Provenance in SQLite (`DR-01`–`DR-04`, `R1-01`–`R1-03`, `R2-01`–`R2-03`):** None of the `134` rows in `securelinkdb/incidents.db` store manuscript trial labels directly. Objective 1 hardware evidence rests on the `65` timestamped `PIN-F360` Dec 2–4 USB lab/simulation records (including all `12` `DANGER` + `AUDIO+PHOTO` evidence captures) and `3` synchronized screen recordings (`Video Recordings Simulation/`), rather than per-trial tagged rows.
2. **Far-Field Acoustic Range (`1.8m` `NOT MEASURED`) & Near-Field VAD Retry Overhead:** Live-audio WER, ASR acceptance, and per-stage latency were directly measured across `40` utterances at `0.3m` and `1.0m` (`fan_on`: overall WER `18.2%` Mean / `9.1%` Median, accepted WER `11.5%`, Binary Harmful F1 `0.9231`, `0/10` `NORMAL` FPR). Far-field capture at `1.8m` was deferred (`NOT MEASURED`), and `15/40` trials required a manual VAD retry due to missed Speex VAD triggers (`6` at `0.3m`, `9` at `1.0m`, yielding a `67.5%` first-attempt capture rate).
3. **Battery-Only Discharge Endurance (`NOT MEASURED`):** While `esp32code.txt` implements a 12-bit ADC voltage-divider telemetry pipeline (`2800–4400 mV` operating window, `4200–3270 mV` 22-point LiPo curve) and a `160 MHz` balanced clock, `0` database records contain a battery voltage/percentage entry and all Dec 2–4 sessions operated on USB power. Runtime on the `200 mAh` LiPo cell under continuous Wi-Fi vs. VAD standby remains unmeasured.
4. **USB Stream Re-Handshake Interruptions & Missing BLE Production Telemetry:** `incidents.db` does not persist packet drop telemetry (`0` persisted DB incidents used `MOBILE_BLE_RELAY`; `PIN-F360` rows: `90 USB`, `8 ESP32_DIRECT`). In the controlled `n=40` live-audio benchmark, `6` USB streams were aborted mid-transfer by serial re-handshake (`IDENT`), giving an `87.0%` (`40/46`) raw USB stream completion rate and `100.0%` (`40/40`) trial completion with retry.
5. **Host VRAM Saturation & Decoding Tail Latency on 6 GB GPU:** Co-loading `Faster-Whisper large-v3 (int8_float16)` and `TagalogBERT` consumed `5,778 MiB` baseline / `5,940 MiB` peak out of `6,144 MiB` on the RTX 3050 Laptop GPU, and multi-temperature fallback (`temperature=(0.0, 0.2, 0.4)`) caused one noisy clip (`EVT-987273`) to stall for `361.1 s` before the `compression_ratio > 2.4` quality gate caught and discarded it.
6. **Held-Out & Colloquial Slang Context Engine Trade-Offs (`v4_school_held_out_review_final.json` & `v4_retest_60_cases.json`):** On the standard held-out set, the frozen build achieved `0/12` friendly-teasing false positives (`>= 4.0`) and `63.33%` intent accuracy (`68.33%` severity accuracy), missing `6/24` serious threats (`V4-SCHOOL-HO-003`, `004`, `006`, `011`, `013`, `022`), misclassifying `3/55` future-timed threats as `DANGER` (`001`, `009`, `012`), and mis-escalating `2` negations (`040`, `048`). Under adversarial casual slang re-testing (`v4_retest_60_cases.json`), canonical intent accuracy dropped to `46.67%` (`53.33%` severity accuracy, `13/33` missed serious threats) because colloquial fillers (`"talaga"`, `"pre"`, `"par"`, `"charot"`), non-physical cyber/social coercion (`0/6` recall), and negated verbs (`V4-RETEST-015` -> `DANGER 8.5`) exposed brittle phrase-matching boundaries even when TagalogBERT assigned high risk probability.
