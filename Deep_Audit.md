# SecureLink Deep System Audit — Branch `securelinkv6`

- **Audit Date:** 2026-11-30
- **Branch / Head:** `securelinkv6` @ `bd16876` (with current working-tree fixes in `context_engine.py`, `mobile_server_service.dart`, and `tests/test_transcription_reliability.py`)
- **Scope:** Read-only code inspection across [esp32code.txt](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt), [server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py), [context_engine.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py), [tunnel_manager.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/tunnel_manager.py), and `securelinkdb/lib/` (Desktop & Mobile).

---

## 1. Speech Detection & Transcription Reliability — **PARTIAL**

### What Is Genuinely Implemented
- **ESP32-S3 Audio & Speex VAD ([esp32code.txt](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt)):**
  - PDM RX on pins `42, 41`, 16 kHz 16-bit mono, `FRAME_SIZE = 320` (20 ms), pinned to Core 1 Priority 5 (`setupMicrophone` [L1087-L1115](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1087-L1115), `audioRecordTask` [L1641-L1715](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1641-L1715)).
  - Per-sample `applyHighPass` + Speex VAD (`PROB_START = 75`, `PROB_CONTINUE = 55`, `SPEEX_PREPROCESS_SET_DENOISE = 0`), speech gate `((isSpeech != 0 && currentPeak > ambientFloor + 35 && currentPeak >= 135) || currentPeak >= 380)`, `SPEECH_STREAK_REQUIRED = 2` (40 ms), `hangoverFrames = 20` (400 ms), dynamic `ambientFloor` `[20, 160]`.
  - PSRAM ring buffer `128,000 B` (4.0 s; SRAM fallback `32,000 B`), `BATCH_SIZE = 3200 B` (100 ms), `WIFI_PRE_ROLL_BYTES = 12800 B` (400 ms), `WIFI_TAIL_PAD_MS = 280 ms` ([L565-L618](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L565-L618), [L2094-L2135](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2094-L2135)).
- **Server DSP & Faster-Whisper ([server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py)):**
  - CUDA default `large-v3` (`int8_float16`), CPU fallback `medium` (`int8`) ([L164-L190](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L164-L190)).
  - Zero-latency DSP: DC mean removal + 85 Hz 2nd-order Butterworth SOS HPF (`_apply_dc_and_hpf`), `ENABLE_NSNET2` default `False` (`DENOISE_STRENGTH = 0.50`), `-16.0 dBFS` RMS normalization (`peak >= 0.01`, `rms >= 0.003`, gain `[0.1, 12.0]`) + `tanh` soft-knee limiter `0.85..0.99` (`_normalize_rms_with_limiter`), plus single-line `[AUDIO-HEALTH]` logging ([L2643-L2839](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2643-L2839)).
  - Decoding (`transcribe_kwargs`, [L2851-L2862](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2851-L2862)): `language="tl"`, `beam_size=5`, `temperature=(0.0, 0.2, 0.4)`, `initial_prompt=None`, `hotwords` omitted, `condition_on_previous_text=False`, `vad_filter=True`, `vad_parameters=dict(threshold=0.25, min_speech_duration_ms=150, speech_pad_ms=350)`.
  - Drop/quality gates: `< 150 ms` (`handle_completed_audio`), `< 0.45 s` (`14400 B`), `hpf_peak < 0.003`, segment thresholds (`no_speech_prob >= 0.60`, `cr > 2.4`, `avg_logprob < -1.40`), loop/diversity/hallucination checks, and `mean_logprob < -1.10` -> `UNCERTAIN_TRANSCRIPTION` ([L2857-L3060](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L2857-L3060)).

### Edge Cases & What Breaks in Real-World Use
1. **Mid-sentence hard cuts at 8 s:** Firmware forces stream termination at `millis() - streamStartMs > 8000` ([esp32code.txt:L2131](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2131)), chopping continuous speech mid-word with zero cross-chunk audio overlap (`condition_on_previous_text=False` means Whisper has no context across the split).
2. **USB vs. Wi-Fi behavioral divergence:** USB uses `1000 ms` pre-roll + `1400 ms` silence timeout with per-chunk ACK (`SL:AUDIO:ACK`), whereas Wi-Fi uses `400 ms` pre-roll + `280 ms` tail pad (`min(SILENCE_TIMEOUT, 280)`), meaning `CONFIG:BUFFER:<sec>` from the dashboard only changes USB/offline timeout and never increases Wi-Fi tail padding ([esp32code.txt:L938-L943](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L938-L943), [L2132-L2134](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2132-L2134)).
3. **Flashed firmware mismatch:** `esp32code.txt` is out of sync with `D:\Downloads\bullying_pin_v2\bullying_pin_v2.ino` (`MATCH=False`); physical hardware may not yet be running the 400 ms pre-roll / 280 ms tail-pad changes.
4. **Silent speech loss during Wi-Fi reconnect & USB dropout:** In `esp32code.txt:L2109`, offline recording is skipped while `wifiConnectInProgress == true` (up to `8 s` per attempt), and in [L1856-L1873](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1856-L1873), a mid-speech USB unplug aborts the stream and resets the ring tail, losing the utterance.
5. **Single global `ai_inference_lock`:** All pins serialize through one `asyncio.Lock` ([server.py:L3117](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L3117), [L3257](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L3257)), so multi-pin bursts queue behind `large-v3` inference latency.

---

## 2. Context Analysis & Alert Trigger Logic — **SOLID (Core Rules/Scoring) / PARTIAL (End-to-End Snapshot Triggers)**

### What Is Genuinely Implemented
- **Hybrid Rules + TagalogBERT ([context_engine.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py)):**
  - Contrastive clause splitting (`_extract_rule_signals`, [L884-L1220](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L884-L1220)) with protective modifiers (`has_modifier=True` for negation, hypotheticals, reported/quoted speech, past incidents, banter, and Priority 13B inanimate frustration) that `_fuse_with_transformer` ([L1290-L1353](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L1290-L1353)) refuses to override even when `TagalogBERT` predicts a threat (`conf >= 0.65`).
  - Inanimate-object dampening (`INANIMATE_FRUSTRATION_PATTERNS` / `_is_inanimate_frustration`, [L416-L458](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L416-L458)) keeps `"Napakawalang kwenta ng exam."` as `ORDINARY_CONVERSATION` (`NORMAL`), while `VERBAL_HARASSMENT_PATTERNS` ([L342-L343](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L342-L343)) + `TARGET_PRONOUNS` (`ka`, `kang`, `mo`, `mong`, `kayo`, `kayong`, [L460](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L460)) keep `"wala kang kwenta"` / `"walang kwenta ka"` as `Verbal Harassment` (`THREAT`, `6.0`).
  - Rolling escalation (`DeviceIncidentTracker`, 600 s window, 20 s episode gap, 0.5–9.5 s split-stream protection) is gated by `MIN_ESCALATION_BASE_SCORE = 4.0` and `category != "Conversational"` ([L683-L684](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L683-L684), [L1636-L1673](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L1636-L1673)) — zero carry-over onto benign/dampened utterances.
  - Strict safety caps: non-physical, humor-masked, semantic-only BERT label `3`, and uncertain evidence can never reach `DANGER` (`>= 8.0`).
- **Secondary-Risk Gate for `UNCERTAIN_TRANSCRIPTION` ([server.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L3133-L3344)):** Low-confidence transcripts (`mean_logprob < -1.10`) are discarded unless corroborated by flagged context, `score >= 1.2`, BERT non-normal prob `>= 0.35`, severe keyword/Levenshtein-1 hit, or vocal spike (`rms >= 0.15` or `peak >= 0.65 & rms >= 0.08`); corroborated items clamp to `[2.0, 6.5]`, `PENDING_REVIEW`, token-gated audio.

### Remaining Logical Flaws & Trigger Gaps
1. **Camera snapshots only work on live Wi-Fi WebSocket — BROKEN on USB and Offline:**
   - On `DANGER` (`score >= 8.0`), `server.py:L3350-L3356` sends `SL:TRIGGER:DANGER` over USB, **but [esp32code.txt:L1609-L1610](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1609-L1610) only calls `Serial.println(...)` — it does NOT call `captureIncidentSnapshot()`**, and `readySnapshotFb` ([L1926-L1946](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1926-L1946)) has no USB transport (only Wi-Fi WS or stubbed BLE).
   - Offline archives synced later (`ARCHIVE_END`) also cannot produce a contemporaneous scene snapshot; if a `DANGER` triggers on an archive, `TRIGGER:DANGER` snaps whatever is in front of the pin minutes/hours later.
2. **Camera sensor mismatch in copy vs. firmware:** Firmware tunes `OV3660_PID` ([esp32code.txt:L802](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L802), [L816-L826](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L816-L826)), while Mobile UI hardcodes `"OV2640 DANGER SNAPSHOT CAPTURED"` ([incidents_screen.dart:L523](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/screens/incidents_screen.dart#L523)).
3. **Uncommitted `context_engine.py` fixes:** The inanimate-dampening & carry-over fixes are currently uncommitted on `securelinkv6`.
4. **Hardcoded inanimate noun list boundary:** Unlisted inanimate targets (e.g., `"walang kwenta ng bus"` / `"ng kuryente"`) fall back to untargeted `VERBAL_HARASSMENT` if TagalogBERT predicts label `1`, though `base_score = 2.8` + Stage 6 gate keeps them from escalating to `THREAT` (`HOSTILE_CORROBORATION_RE` on [L369](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/context_engine.py#L369) still matches bare `"walang kwenta"` for unlisted nouns -> `5.5` `THREAT`).

---

## 3. Mobile & Desktop UX Intuitiveness (`securelinkdb/lib/`) — **PARTIAL**

### Dead / No-Op Controls
1. **`FLAGGED` / `ALL` (`harmful_words_only`) toggle is a complete no-op on backend:** Present in Mobile AppBar ([securelink_mobile_app.dart:L197-L248](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/securelink_mobile_app.dart#L197-L248)) and `server.py` (`/api/toggle-harmful-only` [L1059-L1072](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L1059-L1072), WS `set_harmful_only` [L1616-L1622](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L1616-L1622)), **but `handle_completed_audio` never reads `harmful_words_only`** — ordinary speech is always filtered out regardless of toggle state.
2. **`autoDangerSnapshot` switch in Desktop Configuration is ignored by backend:** [main.dart:L783](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/main.dart#L783), [L1277](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/main.dart#L1277), [L1710](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/main.dart#L1710) sends `'auto_danger_snapshot'` in `fleet_config`, but [server.py:L1588-L1595](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L1588-L1595) only reads `buffer_duration`.
3. **BLE scan & connect controls in Mobile UI always find nothing:** [pins_overview_screen.dart:L755](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/screens/pins_overview_screen.dart#L755) and `PairPinModal` ([mobile_components.dart:L1229](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/widgets/mobile_components.dart#L1229), [L1242](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/widgets/mobile_components.dart#L1242), [L1770](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/widgets/mobile_components.dart#L1770), [L1806](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/widgets/mobile_components.dart#L1806)) start BLE scans against firmware where `setupBLE()` is disabled.
4. **Reset/Forget Wi-Fi modal promises false reboot behavior:** [wifi_config_screen.dart:L380](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/screens/wifi_config_screen.dart#L380), [L648](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/screens/wifi_config_screen.dart#L648) tells the user `CMD:FORGET_WIFI` puts pins into `"SecureLink-Setup" AP (192.168.4.1)` — **in firmware, rebooting after `CMD:FORGET_WIFI` never enters SoftAP** (see Section 5).

### Confusing Flows & Heavy B2B / Engineering Jargon Visible to Consumers
- **Mobile navigation & chrome ([securelink_mobile_app.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/securelink_mobile_app.dart#L170-L428)):** Tabs are `Pins`, `Incidents`, `Battery`, `Wi-Fi` (not consumer `Home / My Pin / Settings`), while the crowded AppBar packs 4 tiny controls: `FLAGGED/ALL`, `QR`, `+link` (Pair Pin), and `CS LIVE / SYNC CS` (raw `"CS"` jargon).
- **Mobile jargon throughout screens:**
  - `PinsOverviewScreen`: `"Central System Active • CS-CAMPUS-01"`, `"VAD Standby"`, `"BLE Bridge Disconnected"`, `"Push Wi-Fi"`, `"All Active Smart Pins (Fleet Broadcast)"`.
  - `WifiConfigScreen` ([wifi_config_screen.dart:L42-L343](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/screens/wifi_config_screen.dart#L42-L343)): `"Add Wi-Fi Checkpoint"`, `"AI Server Target IP"`, `"AI Server Port"`, `"Set as Default Campus AP"`, `"OTA Wi-Fi Provisioning"`, `"CMD:FORGET_WIFI"`, `"NVS Flash"`.
  - `IncidentsScreen`: `"OV2640 DANGER SNAPSHOT CAPTURED"`, `"DANGER SNAPSHOT PENDING"`, `"Total Transcripts"`.
- **Desktop jargon & clutter ([main.dart](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/main.dart)):** Overview header/diagnostics were simplified on `securelinkv6`, but modals and Configuration/Devices tabs still expose `"Central System Gateway (Priority 1)"`, `"Faster-Whisper STT & TagalogBERT"`, `"Bypasses Campus AP Isolation over TLS/WSS Port 443"`, `"cloudflared Binary Not Found"`, `"Campus AP"`, and `"Checkpoints"`.

---

## 4. Multi-Network & Offline Resilience — **PARTIAL (LAN Works) / BROKEN (School, Cellular Tunnel Recovery & Offline Sync Edge Cases)**

1. **Home Wi-Fi (Standard LAN + UDP 8888): SOLID**
   - Pin broadcasts `"SECURELINK_PIN_V1"` to `255.255.255.255:8888` ([esp32code.txt:L1383-L1399](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1383-L1399)); `server.py` replies and pin caches `cachedServerIP` and connects to `ws://<ip>:8080/`.
2. **School Wi-Fi (AP Isolation / Blocked UDP / Captive Portal / WPA2-Enterprise): BROKEN / FRAGILE**
   - **AP isolation / blocked UDP 8888:** UDP discovery fails silently; requires a Cloudflare Quick Tunnel URL provisioned as `server_host` (TLS CA bundle for GTS/ISRG/DigiCert is embedded in [esp32code.txt:L183-L302](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L183-L302)).
   - **Critical Tunnel Wipe Bug ([esp32code.txt:L2032-L2040](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2032-L2040)):** If WS disconnects for `> 20 s` (`WS_RECOVERY_WATCHDOG_MS`), the watchdog **erases `server`, `server_ip`, `server_host` from NVS** and falls back to UDP 8888 — permanently bricking Cloudflare Tunnel / cross-subnet connectivity until manually re-provisioned.
   - **No WPA2-Enterprise (802.1X) or captive-portal login support:** Only `WiFi.begin(ssid, pass)` WPA-PSK is implemented ([L1373](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1373), [L1812](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1812)).
3. **Mobile Data / Phone Hotspot & Cloudflare Tunnel ([tunnel_manager.py](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/tunnel_manager.py)):** **PARTIAL / FRAGILE**
   - `CloudflareTunnelManager` spawns `cloudflared tunnel --url http://127.0.0.1:8080 --protocol http2` with auto-restart backoff (`2..30 s`, [L138](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/tunnel_manager.py#L138), [L196-L216](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/tunnel_manager.py#L196-L216)).
   - **Fatal Quick Tunnel limitation:** Every restart or laptop reboot generates a **brand-new random `*.trycloudflare.com` hostname**. There is no push mechanism or registry to inform already-deployed pins or disconnected mobile apps of the new URL, so both lose connection permanently until re-paired/re-provisioned.
   - **Backup Wi-Fi (`wifi_ssid2`) is dead code:** Saved on [esp32code.txt:L960-L965](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L960-L965) and loaded on [L1121-L1122](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1121-L1122), **never referenced by `WiFi.begin(...)` anywhere** — a pin provisioned for Home Wi-Fi will never roam to a saved Hotspot/School backup SSID.
4. **Offline / Downtime LittleFS Recording & Auto-Upload: PARTIAL (with data-loss bugs)**
   - **Implemented:** LittleFS mounts (`LittleFS.begin(true)`, [L1795](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1795)); offline speech records to `/inc_<millis>.pcm` ([L2109-L2118](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2109-L2118)); `processArchiveUpload()` ([L1459-L1532](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1459-L1532), called every `loop()` on [L2336](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2336)) streams `.pcm` chunks at `51.2 KB/s` (`ARCHIVE_START` / binary / `ARCHIVE_END`) when idle and authenticated on Wi-Fi; [server.py:L3912-L3923](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L3912-L3923) genuinely processes `ARCHIVE_END` through `_dispatch_wifi_audio` -> `handle_completed_audio`.
   - **Real-world bugs:**
     - **Storage eviction bug (`enforceFreeSpace`, [L1403-L1446](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1403-L1446)):** Keeps `400 KB` free (~12.5 s of 16 kHz PCM16 headroom; ~256 KB per 8 s clip on ~1.4 MB typical LittleFS = ~3–4 clips max), and **only deletes `inc_*.pcm`**, never `offline_inc_*.pcm` created during USB failures ([L2171](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2171), [L2275](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2275)), which can fill flash permanently.
     - **Premature deletion without ACK ([L1523-L1527](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1523-L1527)):** Calls `LittleFS.remove(finishedPath)` *before* `ws.sendTXT("ARCHIVE_END:...")` and without waiting for server confirmation — a mid-upload drop destroys the evidence.
     - **Wi-Fi-only sync:** `processArchiveUpload()` explicitly exits when `usbAuthenticated` is true ([L1468](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1468)); plugging a pin into the laptop via USB does **not** sync offline recordings.

---

## 5. Universal Pairing Matrix (Any Network) — **PARTIAL (2 of 4 Paths Broken)**

| Pairing / Re-provisioning Path | Status | Exact Code Evidence |
| --- | --- | --- |
| **1. Dashboard -> Pin (USB & Wi-Fi Provisioning)** | **SOLID** | USB serial provisioning (`POST /api/provision-pin`, [server.py:L1346](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L1346) -> `{"cmd":"provision",...}` JSON in [esp32code.txt:L1611-L1632](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1611-L1632)) writes SSID/pass/server/port/`pcode_pending` to NVS; Pin pairs via `{"type":"pair",...}` on WS connect ([L922-L927](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L922-L927)). USB direct auth (`SL:IDENT` / `SL:AUTH`) works cleanly. |
| **2. Dashboard <-> Mobile (QR / Tunnel / LAN)** | **SOLID (while tunnel URL holds)** | Desktop generates QR/8-digit code (`/api/mobile-pairing/create`); Mobile scans/redeems via `PairMobileCentralSystemModal` ([pair_mobile_modal.dart:L82-L145](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/widgets/pair_mobile_modal.dart#L82-L145)), Desktop approves (`/api/mobile-pairing/approve`), token saved in `flutter_secure_storage`. Fails if Quick Tunnel restarts and changes URL. |
| **3. Mobile -> Pin (Direct BLE / SoftAP without Laptop)** | **BROKEN** | **BLE path:** `setupBLE()` in [esp32code.txt:L554-L556](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L554-L556) is disabled (`DummyBLEServer`), so `PairPinModal` BLE scanning finds nothing.<br>**SoftAP (`192.168.4.1`) path:** Requires physically holding the ESP32 Boot button for 2 s ([L1753](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1753), [L1903-L1909](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1903-L1909)). Even if entered, `MobileServerService.provisionPinWifiSetup()` ([mobile_server_service.dart:L1605-L1608](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/services/mobile_server_service.dart#L1605-L1608)) sends HTTP **GET** `/save?ssid=...` while firmware only registers `HTTP_POST` `/save` ([esp32code.txt:L1244](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1244)), causing a `302` redirect instead of saving! (Using a phone browser directly at `http://192.168.4.1/` works via HTML form POST.) |
| **4. Switching Networks After Pairing (Home -> School / Hotspot)** | **BROKEN / FRAGILE** | **While still on old Wi-Fi:** OTA `CONFIG:WIFI:<ssid>:<pass>:<server>:<port>` ([server.py:L1295](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/server.py#L1295) -> [esp32code.txt:L944-L984](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L944-L984)) works **only** for plain IPv4 servers and passwords without `:` (naive colon splitting breaks `https://...trycloudflare.com` and `:` in passwords).<br>**Once away from old Wi-Fi:** `wifi_ssid2` roaming is unimplemented; `CMD:FORGET_WIFI` erases NVS and reboots back into hardcoded default SSID (`loadPreferences` [L1119-L1120](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1119-L1120)) instead of launching SoftAP; user must hold physical Boot button 2 s and use a browser at `192.168.4.1` (or plug into laptop USB). |

---

## 6. Desktop-Off / Standalone B2C Operation (Pin + Phone Only) — **BROKEN/MISSING**

If the user leaves home with only the Pin and their Phone while the Desktop/Laptop (`server.py`) is turned off:

1. **Can the Pin connect to the Phone directly (BLE / Wi-Fi)? — NO.**
   - **BLE:** Completely disabled in firmware (`DummyBLEServer` [esp32code.txt:L29-L34](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L29-L34), `setupBLE()` [L554-L556](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L554-L556), `sendBleText()` [L436](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L436), `sendBleChunk()` returns `false` [L558-L560](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L558-L560)).
   - **Wi-Fi:** Even if connected to the Phone's Wi-Fi hotspot, the Flutter Mobile app does **not** run a WebSocket server for pins; the Pin broadcasts UDP 8888 looking for `server.py` ([esp32code.txt:L1383-L1399](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L1383-L1399)), gets no reply, and after 20 s wipes its saved `server_host` ([L2032-L2040](file:///d:/Flutter%20Securelink%20Dashboard/esp32code.txt#L2032-L2040)).
2. **Can the Phone receive audio, transcribe, alert, or buffer recordings? — NO.**
   - [ble_pin_relay_service.dart:L498-L507](file:///d:/Flutter%20Securelink%20Dashboard/securelinkdb/lib/mobile/services/ble_pin_relay_service.dart#L498-L507) is strictly a **pass-through forwarder** (`MobileServerService().relayBleAudio(devId, bytes)`).
   - There is **zero** on-device ASR, **zero** cloud ASR API integration, **zero** on-device `ContextEngine`/classification, **zero** local alert generation, and **zero** phone-side PCM audio buffering when `server.py` is unreachable.
3. **What actually happens when Desktop is off:**
   - The Phone shows `"Central System Offline"` (`SYNC CS`), displays only cached history, and cannot trigger new alerts.
   - The Pin can only record short utterances locally to LittleFS (`/inc_*.pcm`, ~3–4 clips of 8 s before FIFO overwrite, subject to the `wifiConnectInProgress` recording gap and premature-delete-on-sync risk noted in Section 4) until it eventually reconnects over Wi-Fi to a running `server.py`.

---

## Summary Scorecard

| # | Area | Verdict | Top Blocker |
| --- | --- | --- | --- |
| 1 | Speech Detection & Transcription | **PARTIAL** | 8 s mid-sentence splits; `.ino` out of sync with `esp32code.txt` |
| 2 | Context Analysis & Alert Logic | **SOLID / PARTIAL** | `SL:TRIGGER:DANGER` on USB never captures/sends snapshots |
| 3 | Mobile & Desktop UX | **PARTIAL** | No-op `FLAGGED/ALL` & `autoDangerSnapshot` toggles; dead BLE UI; heavy B2B jargon |
| 4 | Multi-Network & Offline Resilience | **PARTIAL / BROKEN** | 20 s watchdog wipes tunnel URL; `wifi_ssid2` unused; random Quick Tunnel URLs; LittleFS deletes before ACK |
| 5 | Universal Pairing Matrix | **PARTIAL** | Mobile->Pin BLE stubbed & SoftAP sends `GET /save` instead of `POST /save`; `CONFIG:WIFI:` breaks on `https://` |
| 6 | Desktop-Off Standalone (Pin + Phone) | **BROKEN/MISSING** | BLE disabled in firmware; zero on-phone ASR/buffering/alerts without `server.py` |
