# SecureLink System Audit — Branch `securelinkv6`

- **Audit Date:** 2026-11-30
- **Active Branch / HEAD:** `securelinkv6` @ `bd16876` (`Better Transcription, Context to Fix`)
- **Scope:** Read-only code & git inspection across [esp32code.txt](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt), [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py), [context_engine.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py), [incident_store.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/incident_store.py), [ordinary_speech_preview.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/ordinary_speech_preview.py), and Flutter sources under `securelinkdb/lib/`. No source edits or builds were performed.

---

## 1. End-to-End System Flow

```text
XIAO ESP32-S3 Sense (esp32code.txt)
  └─ PDM Mic (I2S pins 42/41, 16 kHz PCM16 mono, 20 ms / 320-sample frames) [Core 1]
       └─ applyHighPass + Speex VAD (denoise OFF, 40 ms streak, 400 ms hangover)
            └─ PSRAM Ring Buffer (128,000 B / 4.0 s; SRAM fallback 32,000 B)
                 ├─ USB CDC Serial (priority): 1000 ms pre-roll, 1400 ms tail, SL:AUDIO:<size>:<seq> + ACK
                 ├─ Wi-Fi WebSocket (/): 400 ms pre-roll (12,800 B), 280 ms tail pad, 3200 B binary chunks
                 └─ LittleFS Fallback: /inc_*.pcm when offline (BLE relay stubbed via DummyBLEServer)
                      ▼
FastAPI Server (securelinkdb/server.py, TCP 8080, UDP 8888 discovery)
  └─ handle_completed_audio (under ai_inference_lock asyncio.Lock)
       └─ process_audio_buffer (asyncio.to_thread)
            ├─ Zero-latency DSP (DC removal + 85 Hz HPF -> optional NSNet2 -> -16 dBFS RMS + limiter)
            └─ Faster-Whisper ASR (large-v3 int8_float16 on CUDA)
                 ▼
ContextEngine + TagalogBERT (securelinkdb/context_engine.py)
  ├─ Ordinary Speech (not harmful & no secondary risk) -> TCP 127.0.0.1:8081 (OrdinarySpeechPreview)
  ├─ Flagged / Uncertain Review -> WAV (recordings/audio/ or token-gated recordings/uncertain_review/)
  │                             + SQLite WAL (securelinkdb/incidents.db via IncidentStore)
  └─ DANGER (score >= 8.0) -> TRIGGER:DANGER -> Wi-Fi OV3660/camera QVGA JPEG (SNAP:<len> + bin)
                                                    └─ recordings/snapshots/ + snapshot_ready event
       ▼
WebSocket Fan-out (/ui & /mobile) + Optional Cloudflare Quick Tunnel
  ├─ Flutter Desktop (lib/main.dart + backend_launcher.dart): ws://127.0.0.1:8080/ui + TCP 8081 preview
  └─ Flutter Mobile (lib/main_mobile.dart + mobile_server_service.dart): /mobile via LAN or Tunnel
```

### Key Stage Details
1. **XIAO ESP32-S3 Sense ([esp32code.txt](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt)):**
   - **Capture & Core 1 DSP/VAD:** `setupMicrophone()` ([L1087-L1115](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1087-L1115)) initializes PDM RX on pins `42, 41` at `16000` Hz, 16-bit mono (`FRAME_SIZE = 320`, 20 ms). `audioRecordTask` runs pinned to Core 1 (`Priority 5`, [L1641-L1715](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1641-L1715)), applying `applyHighPass` and Speex VAD (`SPEEX_PREPROCESS_SET_VAD = 1`, `PROB_START = 75`, `PROB_CONTINUE = 55`, `SPEEX_PREPROCESS_SET_DENOISE = 0`).
   - **Trigger & Padding:** Speech triggers when `((isSpeech != 0 && currentPeak > ambientFloor + 35 && currentPeak >= 135) || currentPeak >= 380)` with `SPEECH_STREAK_REQUIRED = 2` (40 ms) and `hangoverFrames = 20` (400 ms); `ambientFloor` adapts in `[20, 160]`.
   - **Pre-Roll, Tail Pad & Chunks:** Writes to a 128,000 B PSRAM ring buffer (32,000 B SRAM fallback) and drains in `BATCH_SIZE = 3200` B (100 ms) frames ([L565-L618](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L565-L618)). Over Wi-Fi WS, firmware uses `WIFI_PRE_ROLL_BYTES = 12800` B (400 ms, [L2094](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2094)) and `WIFI_TAIL_PAD_MS = 280` ms ([L610-L611](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L610-L611), [L2132-L2134](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2132-L2134)); over USB/offline, it uses `PRE_ROLL_BYTES = 32000` B (1000 ms) and `SILENCE_TIMEOUT = 1400` ms. Streams cap at `8000` ms per chunk ([L2131](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2131)).
   - **Transport Priority:** Authenticated USB CDC serial (`SL:STREAM_START:<seq>`, `SL:AUDIO:<size>:<seq>`, `SL:STREAM_END:<seq>:<bytes>`) preempts Wi-Fi WS (`/`). BLE is currently stubbed (`DummyBLEServer`, [L32-L34](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L32-L34)).
2. **Backend Ingestion, Evidence & Fan-out ([server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py), [incident_store.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/incident_store.py)):**
   - Completed buffers enter `handle_completed_audio` ([L3197-L3500](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L3197-L3500)) under `ai_inference_lock`. Raw A/B WAV capture is off by default (`SAVE_AB_SAMPLES = false`, [L192](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L192)).
   - Ordinary utterances publish transiently over loopback TCP `127.0.0.1:8081` (`OrdinarySpeechPreview`, [ordinary_speech_preview.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/ordinary_speech_preview.py)) and are excluded from `incidents.db`.
   - Flagged events save post-DSP WAVs (`recordings/audio/` or token-gated `recordings/uncertain_review/` served via `/api/review/audio/{incident_id}?token=...`), persist to `incidents.db` (SQLite WAL), and broadcast `incident` / `device_update` over `/ui` and `/mobile` (supporting Cloudflare Quick Tunnel URLs).
   - On `DANGER` (`score >= 8.0`), the server sends `TRIGGER:DANGER` (WS) or `SL:TRIGGER:DANGER` (USB). On Wi-Fi WS, firmware spawns non-blocking Core 0 `snapshotWorkerTask` ([L844-L894](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L844-L894)), initializes camera at `FRAMESIZE_QVGA` JPEG (`jpeg_quality = 12`, tuned for `OV3660_PID` with generic sensor fallback, [L802-L835](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L802-L835)), and uploads `SNAP:<len>` + binary JPEG ([L1926-L1936](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1926-L1936)), triggering `snapshot_ready` ([L3909-L3962](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L3909-L3962)).

---

## 2. Audio & Transcription Pipeline (`securelinkdb/server.py`)

| Setting / Stage | Active Value on `securelinkv6` | Reference |
| --- | --- | --- |
| **Whisper Model (`_resolve_whisper_config`)** | CUDA default `"large-v3"` (CPU fallback `"medium"`) | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L164-L190) |
| **Compute Type** | CUDA `"int8_float16"` for `large-v3`/`large-v2`/`large` (`"float16"` for others); CPU `"int8"` | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L171-L182) |
| **Language / Beam / Context** | `language="tl"`, `beam_size=5`, `condition_on_previous_text=False`, `word_timestamps=False` | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2851-L2862) |
| **Temperature Fallback** | `temperature=(0.0, 0.2, 0.4)` | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2855) |
| **Prompt & Hotwords** | `initial_prompt=None`; `hotwords` **not passed** in `transcribe_kwargs` (`TAGALOG_HOTWORDS` constant unused) | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L225-L231), [L2851-L2862](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2851-L2862) |
| **Server Silero VAD** | `vad_filter=True`, `vad_parameters=dict(threshold=0.25, min_speech_duration_ms=150, speech_pad_ms=350)` | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2861), [L2869](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2869) |
| **Pre-Whisper DSP** | 1) Mean subtraction (DC removal)<br>2) 85 Hz 2nd-order Butterworth SOS HPF (`_apply_dc_and_hpf`)<br>3) RMS norm toward `-16.0 dBFS` (`~0.1585`, gain `[0.1, 12.0]` when `peak >= 0.01` and `rms >= 0.003`) + `tanh` soft-knee limiter above `0.85` & hard clip `±0.99` (`_normalize_rms_with_limiter`)<br>4) `[AUDIO-HEALTH]` single-line log per utterance | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2645-L2696), [L2734-L2839](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2734-L2839) |
| **NSNet2 Denoising** | `ENABLE_NSNET2` defaults `False` (`DENOISE_STRENGTH=0.50`; `noisereduce` fallback also gated behind `ENABLE_NSNET2`) | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L242-L270), [L2784-L2811](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2784-L2811) |
| **Short-Clip & Silence Gates** | `handle_completed_audio`: `< 4800 B` (`150 ms`) dropped<br>`process_audio_buffer`: `< 3200 B` (`100 ms`) & `< 14400 B` (`MIN_ASR_DURATION_SEC=0.45 s`) -> `NO_SPEECH`<br>Electrical silence: `hpf_peak < 0.003` -> `NO_SPEECH` | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2643-L2644), [L2738-L2781](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2738-L2781), [L3205](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L3205) |
| **Post-ASR Quality & Loop Gates** | Segment reject: `no_speech_prob >= 0.60`, `compression_ratio > 2.4`, `avg_logprob < -1.40`<br>Lang fallback: non-`tl`/`en` >= `2.5 s` retried as `tl`; < `2.5 s` rejected<br>Word gates: hallucination set, streak loops (`>=4` or `>=3` in `<=5` words), lexical diversity `< 0.35` (`>=6` words), token concentration `>50%`, prompt-echo `>=50%`<br>Uncertain gate: `mean_logprob < -1.10` -> `UNCERTAIN_TRANSCRIPTION` | [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2857-L3060) |

---

## 3. Detection & Routing Logic (`context_engine.py` & `server.py`)

### Scoring & Classification (`ContextEngine.evaluate`)
1. **Validation & Compositional Rules (`_extract_rule_signals`, [context_engine.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L884-L1220)):** Splits on contrastive conjunctions so benign clauses cannot mask active threats, then checks ordered priorities: reported/quoted threats -> direct physical violence -> immediate rhetorical assault -> extortion -> coercion -> indirect intimidation -> hypotheticals -> explicit negation -> past incidents -> targeted verbal harassment (friendly banter-exempt unless `recent_discomfort`) -> identity terms -> banter -> idioms/humor -> **inanimate-object frustration (Priority 13B)** -> ambiguous cues -> conservative ASR-slip rescue (Levenshtein-1 on severe roots, locked below `DANGER`) -> untargeted profanity.
2. **TagalogBERT Hybrid Fusion (`_fuse_with_transformer`, [L1290-L1353](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L1290-L1353)):** Active `TagalogBERT` checkpoint (`bert_confidence_threshold = 0.65`, labels `0=Conversational`, `1=Verbal Harassment`, `2=Extortion`, `3=Semantic Threat`). Upgrades unpatterned ordinary speech when `conf >= 0.65`, never overrides `has_modifier=True` protective contexts (negation, hypothetical, reported, past, banter, inanimate frustration) or ASR-slip rescue, and caps semantic-only label `3` strictly below `DANGER` (`< 8.0`).
3. **Targetedness, Modifiers & Score Bands (`extract_context` & `score_threat`, [L1358-L1713](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L1358-L1713)):**
   - `TARGET_PRONOUNS` ([L460](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L460)) detects second-person targets (`ka`, `kang`, `mo`, `mong`, `ikaw`, `kita`, `sayo`, `kayo`, `kayong`, `niyo`, `ninyo`, `you`, `your`).
   - Time & location boosts: `+0.5` immediate, `+0.3` future-specific, `+0.3` campus location (skipped on `Conversational`, `PAST_INCIDENT`, `AMBIGUOUS_CONTEXT`).
   - **Severity Bands:**
     - `NORMAL` (`< 2.0`): `ORDINARY_CONVERSATION` (`1.0`), `NEGATED_THREAT` (`1.2`), dampened inanimate frustration (`1.5`), `HYPOTHETICAL_THREAT` (`1.8`).
     - `WARNING` (`2.0–3.9`): untargeted venting (`2.8`, `Conversational`), `AMBIGUOUS_CONTEXT` (`3.0`), `PAST_INCIDENT` / ASR-slip rescue / mild sarcasm (`3.5`).
     - `THREAT` (`4.0–7.9`): `REPORTED_THREAT` (`3.5`–`5.0`), `COERCION` (`5.5`), targeted `VERBAL_HARASSMENT` (`6.0`, or `5.5` 3rd-person hostile), social intimidation (`6.2`), `EXTORTION` (`6.5`), humor-masked physical threat (`7.0`/`7.4`). Non-physical, humor-masked, semantic-only, and uncertain events cap at `<= 7.8` (uncertain caps at `6.5`).
     - `DANGER` (`>= 8.0`): Direct physical violence (`8.5` battery / `9.2` lethal).
4. **Inanimate-Object Dampening:** `INANIMATE_FRUSTRATION_PATTERNS` / `_is_inanimate_frustration` ([L416-L458](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L416-L458)) classifies non-human complaints (`"Napakawalang kwenta ng exam."`, `"walang kwenta yung wifi"`) as `ORDINARY_CONVERSATION` with `has_modifier=True` (plus a `score_threat` fallback to `1.5` / `Conversational`), while updated `VERBAL_HARASSMENT_PATTERNS` ([L342-L343](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L342-L343)) and `TARGET_PRONOUNS` keep `"wala kang kwenta"` and `"walang kwenta ka"` firing as `Verbal Harassment` (`6.0` / `THREAT`).
5. **Rolling Escalation Rules (Stage 6):** Per-device 600 s window (`episode_gap_seconds = 20.0`, 0.5–9.5 s firmware split-chunk grouping). Both `DeviceIncidentTracker.get_escalation_metrics` ([L683-L684](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L683-L684)) and `score_threat` (`eligible_for_escalation`, [L1636-L1673](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L1636-L1673)) require `base_score >= MIN_ESCALATION_BASE_SCORE` (`4.0`) and `category != "Conversational"` so prior alerts never carry over onto benign or dampened speech. Repeated separate threat episodes escalate within `THREAT`: harassment (`6.5` -> `7.2` `"Escalated Harassment"`), extortion (`7.5`), intimidation (`7.6` `"Escalated Intimidation"`).
6. **Uncertain Secondary-Risk Gate (`server.py`, [L3133-L3344](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L3133-L3344)):** `UNCERTAIN_TRANSCRIPTION` is discarded as ordinary unless `_has_uncertain_secondary_risk` finds at least one corroborating cue (`category != "Conversational"` / `score >= 2.0` / review flag, `score >= 1.2`, BERT non-normal prob `>= 0.35`, partial severe keyword or Levenshtein-1 match, or vocal energy spike `rms >= 0.15` or `peak >= 0.65` with `rms >= 0.08`). Corroborated uncertain items clamp to `[2.0, 6.5]`, `is_danger = False`, `review_status = "PENDING_REVIEW"`.

---

## 4. Frontend & Process Architecture (`securelinkdb/lib/`)

- **Desktop Backend Supervision ([backend_launcher.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/backend_launcher.dart), [main.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/main.dart)):**
  - `DashboardShell` calls `ServerManager.startServerIfNeeded` on launch (and background reconnect). It probes `GET http://127.0.0.1:8080/api/usb/status` (~500 ms + TCP fallback) and validates `/api/system/info` (`usb_endpoints_available` / `/api/usb/connect`). On Windows, stale `server.py` listeners on port 8080 are identified via `netstat` + `Win32_Process` and terminated safely.
  - `resolveBackendLaunchTarget()` prefers bundled `server.exe`, otherwise resolves `securelinkdb/server.py` and `.venv`/`venv` Python (filtering Windows Store stubs), passes `SECURELINK_PARENT_PID` + `SECURELINK_SHUTDOWN_TOKEN`, and tears down owned processes cleanly on window close via `POST /api/system/shutdown`.
- **Desktop vs. Mobile Routing:**
  - [main.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/main.dart#L44-L70) switches between Desktop `DashboardShell` (5 tabs: Overview, Incidents, Devices, Analytics, Configuration) and Android/iOS `SecureLinkMobileApp`.
  - [main_mobile.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/main_mobile.dart) initializes `MobileServerService` and launches `SecureLinkMobileApp` directly (440×880 window when previewed on desktop). [main_emerald.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/main_emerald.dart) remains as an unused alternate entry.
- **UI Workflows:**
  - **Pairing:** Desktop consolidates USB/Wi-Fi Pin Pairing (`/api/pairing-code/*`, `/api/provision-pin`) and Mobile QR/Tunnel Pairing (`/api/mobile-pairing/*`, `/api/cloud-tunnel/*`, `qr_flutter`) under one `PAIR DEVICE` chooser; Mobile uses `PairMobileCentralSystemModal` / `PairPinModal` with `flutter_secure_storage` tokens.
  - **Live Alerts & Evidence Playback:** Desktop uses `ws://127.0.0.1:8080/ui` and `audioplayers` (`AudioPlayer`) for `/recordings/audio/*.wav` and `/api/review/audio/{id}?token=...`, plus `snapshot_ready` image linking for `DANGER` incidents. Mobile uses `/mobile` over `PinServerRouteMode` (`automatic`, `cloudflareTunnel`, `localLan`).
  - **Ordinary Speech Preview:** Desktop-only [ordinary_speech_preview.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/ordinary_speech_preview.dart) streams temporary ordinary transcripts over private loopback TCP `127.0.0.1:8081` (`securelink-desktop-preview/1`) with live WER measurement ([word_error_rate.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/word_error_rate.dart)).

---

## 5. Current Repo & Defense Readiness (Pre-December 5)

### Git State (`git status -s` & `git log -n 5 --oneline`)
```text
Branch: securelinkv6
Status:
 M securelinkdb/context_engine.py
?? securelinkdb/tests/test_context_engine_dampening_and_escalation.py

Recent commits:
bd16876 Better Transcription, Context to Fix
040593e Starting Wifi Implementation
83877e5 Good Transcription Accuracy
c226012 V1
dc14709 USB Connection Working
```

### Open Bugs, Mismatches & Pre-Defense Gaps
1. **Uncommitted ContextEngine Changes:** [context_engine.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py) and [test_context_engine_dampening_and_escalation.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/tests/test_context_engine_dampening_and_escalation.py) are currently uncommitted on `securelinkv6`.
2. **Firmware `.ino` Out of Sync:** `esp32code.txt` hash differs from `D:\Downloads\bullying_pin_v2\bullying_pin_v2.ino` (`MATCH=False`). Flash/sync the latest firmware (including 400 ms Wi-Fi pre-roll and 280 ms tail-pad) onto the XIAO ESP32-S3 Sense before defense.
3. **2 Broken Root Tests After `hotwords` Removal (`bd16876`):** `tests/test_transcription_reliability.py` (L193, L376) fails with `KeyError: 'hotwords'` because `"hotwords"` was removed from `transcribe_kwargs` in [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2851-L2862) while `TAGALOG_HOTWORDS` remains unused.
4. **No Camera Snapshot Capture/Transfer in USB Mode & Sensor ID Check:** In [esp32code.txt](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1609-L1610), `SL:TRIGGER:DANGER` only logs to Serial rather than calling `captureIncidentSnapshot()`, and `readySnapshotFb` only sends snapshots over Wi-Fi WS or stubbed BLE ([L1926-L1946](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1926-L1946)). Additionally, firmware configures/logs `OV3660` (`OV3660_PID`, generic fallback supported); verify physical camera sensor and test `DANGER` snapshots over Wi-Fi.
5. **Mobile Uncertain-Review Audio URL Precedence Bug:** In [mobile_server_service.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/services/mobile_server_service.dart#L92-L104), `IncidentReport.fromJson` prefers `audio_file` (`/recordings/audio/<id>.wav`) ahead of `audio_url`, so `PENDING_REVIEW` uncertain-review items (stored under `/api/review/audio/<id>?token=...`) fail playback on mobile.
6. **BLE Relay Currently Stubbed in Firmware:** `esp32code.txt` uses `DummyBLEServer`; mobile BLE relay ([ble_pin_relay_service.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/services/ble_pin_relay_service.dart)) is inactive unless BLE firmware is restored (use Wi-Fi Direct or USB for defense).
7. **Deployment & Hygiene Items:** Hardcoded fallback Wi-Fi SSID/credentials in [esp32code.txt](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L58-L61), `pyserial`/`scipy` omitted from `securelinkdb/requirements.txt` (per `AGENTS.md`), and unused legacy [main_emerald.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/main_emerald.dart).
8. **Pending Live Hardware & Packaging Verification:** Run end-to-end live hardware tests with `python server.py` + ESP32-S3 (`[AUDIO-HEALTH]` metrics, live Whisper `large-v3` Tagalog/Taglish accuracy, TagalogBERT fusion, OV3660/OV2640 snapshot upload over Wi-Fi), `flutter analyze`, and Release Windows/APK builds + Inno Setup installer check before December 5.
