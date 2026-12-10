# SecureLink IMRaD Manuscript — Image Update Guide

Reference copy: [CpE3 - COEN4202 FOD IMRaD Manuscript (Updated Copy)](https://docs.google.com/document/d/1dyMPV6rBygo20gYw2uqUZ7pJHwREuHkGkwVSXe-46J8/edit)

All **23 embedded images** from the original manuscript were preserved in the updated copy. Replace the diagrams and UI screenshots listed below so every figure matches the current multi-transport, Stage 2 Gemini, Word Selector Trainer, and privacy-hardened codebase.

> [!TIP]
> **General Diagram Formatting Rules**
> - **Omit baked-in `"Figure X. ..."` titles** inside generated diagrams because Google Docs already provides editable captions underneath each image (avoids duplicate titles).
> - **Close all arrows cleanly**—no dangling output arrows into empty space.
> - Use standard hyphens (`school-slang`) rather than en-dashes in compound terms.

---

## 1. High Priority — Replace These 6 Figures

### Figure 1. Theoretical Model
*(Currently `"Figure 1. Original Theoretical Model"`)*

- **Why replace:** Currently shows legacy pre-implementation model names and single-stage text-only scoring.
- **Expected contents:**
  - **Behavioral & Policy Foundation:** Bandura's Social Learning Theory + Republic Act No. 10627 (Anti-Bullying Act of 2013) + Republic Act No. 10173 (Data Privacy Act of 2012).
  - **Speech-to-Text:** Faster-Whisper ASR (`large-v3` on CUDA / `medium` on CPU) + dynamic school-slang `hotwords`.
  - **Stage 1 (Local):** Fine-tuned Tagalog RoBERTa (`TagalogBERT`, 4-class softmax, `c_BERT >= 0.85`) fused with compositional rules and `600 s` sliding-window escalation (`v4_score`).
  - **Stage 2 (Gated Multimodal):** Google Gemini Flash-Lite audio tone & intent verifier (`calm / joking / tense / shouting / aggressive / distressed`) separating playful banter from genuine harassment/threats.
  - **Closed Human-in-the-Loop Feedback:** Stage 2 / Stage 1 output → **Authorized Counselor Review** → **Word Selector Trainer** feedback loop → feeding upward into **Speech-to-Text** (`hotwords`), **Stage 1** (`stage2_gate`), and **Stage 2** (custom school-slang glossary).

---

### Figure 2. Conceptual Design (System Architecture)
*(Currently `"Figure 2. Original Conceptual Design"`)*

- **Why replace:** Depicts the older USB-only, single-stage architecture without wireless transport failover, on-demand OV3660 camera power shutdown, or fail-closed privacy masking.
- **Expected contents (Input → Transport → Backend → Dashboard):**
  - **Wearable Badge (`Seeed Studio XIAO ESP32S3 Sense`):** `16 kHz` PDM microphone → SpeexDSP VAD (onset `75` / continuation `55`) → RAM rolling buffer / LittleFS offline fallback + on-demand OV3660 camera (`esp_camera_deinit()` after 1 JPEG snapshot).
  - **Prioritized Transport Layer:**
    1. Authenticated USB CDC (`115200` baud, highest priority)
    2. Direct Wi-Fi WebSocket (`/` on TCP `8080`, `WIFI_PS_MAX_MODEM`)
    3. Flutter BLE Mobile Companion Relay (`/mobile` + optional Cloudflare Quick Tunnel)
  - **Local Host Backend (`FastAPI`):** DC removal, `85 Hz` HPF, bounded peak normalization → optional NSNet2 → Faster-Whisper (`vad_filter=True`, `threshold=0.30`, trainer `hotwords`) → Stage 1 (`ContextEngine` + `TagalogBERT`) → `stage2_gate` → Gemini Flash-Lite failover chain (`gemini-3.1-flash-lite` → `gemini-3.5-flash-lite` → `gemini-2.5-flash-lite`) → SQLite (`incidents.db`) + fail-closed masked media store.
  - **Flutter Desktop Dashboard:** Incident feed with Stage 2 status chips, top-bar `GeminiHealthPill`, interactive Word Selector Trainer, opt-in Ordinary Speech Preview (`127.0.0.1:8081`), and key-audited Investigation Access unlock.

---

### Figure 4. Badge Firmware Flowchart
*(Currently `"Figure 4. Original Badge Flowchart"`)*

- **Why replace:** Missing prioritized multi-transport failover, offline BLE mute/LittleFS recording, and single-shot OV3660 camera shutdown.
- **Expected contents:**
  1. **Boot & Init:** Initialize I2S PDM mic (`16 kHz / 16-bit / mono`, `20 ms` frames of `320` samples), SpeexDSP VAD, BLE GATT, and keep **OV3660 camera OFF** (`cameraReady = false`).
  2. **Mute Gate:** Check remote mute flag (USB / BLE / software) → if muted, discard audio frames immediately and remain idle.
  3. **VAD Armed Loop:** Maintain `~1 s` pre-roll RAM buffer → on speech onset, stream framed PCM over the highest-priority active link (**USB CDC > Wi-Fi WebSocket > BLE Companion**), or write offline recordings to **LittleFS** when the host is unreachable.
  4. **DANGER Trigger Branch (`TRIGGER:DANGER` / `CMD:CAPTURE_SNAPSHOT`):** Power on OV3660 → discard `2` auto-exposure warmup frames → capture `1` JPEG → transmit → immediately call `esp_camera_deinit()` to shut down the `20 MHz` XCLK and sensor power draw.
  5. **Background Loops:** Periodic ADC battery voltage telemetry + `15 s` Wi-Fi heartbeat (`WIFI_PS_MAX_MODEM` outside active streaming).

---

### Figure 5. System Data-Flow Diagram (DFD)
*(Currently `"Figure 5. Original Data-Flow Diagram"`)*

- **Why replace:** Missing bounded peak normalization, Word Selector Trainer data store, external Gemini API trust boundary, and masked vs. audited-original media routes.
- **Expected contents:**
  - **External Entities:** Wearer / Badge, Mobile Companion App, Authorized Counselor / Reviewer, Google Gemini API (optional gated Stage 2).
  - **Processes & Data Flows:**
    - `16 kHz PCM` → **DSP Preprocessing** (DC removal → `85 Hz` HPF → Bounded Peak Normalization: `peak >= 0.004`, `gain = min(0.6 / peak, 20.0)`, clipped `[-1.0, 1.0]`) → optional NSNet2.
    - **ASR (`Faster-Whisper`):** Reads up to `25` active `hotwords` from `SQLite: vocabulary_feedback` → outputs transcript + quality-gate status.
    - **Stage 1 (`ContextEngine` + `TagalogBERT`):** Outputs `v4_score`, `v4_level`, and `stage2_gate` (`True` on Stage 1 flag, trainer slang match, TagalogBERT non-normal `>= 0.35`, or acoustic shout spike `>= 0.6 s`).
    - **Stage 2 (`GeminiAudioVerifier`):** Sends gated `16 kHz` WAV clip + transcript + custom school-slang glossary over HTTPS → returns `SAFE / WARNING / DANGER`, `voice_tone`, `context_reason`, `stage2_model` (or `FAILED_FALLBACK` → automatic Stage 1 fallback).
    - **Storage & Privacy Boundary:** Ordinary unflagged speech is discarded (opt-in loopback `127.0.0.1:8081` preview only). Flagged incidents persist to SQLite (`incidents.db`) + masked WAV/JPEG served on `/recordings/*` and `/api/review/audio/*` (`Cache-Control: no-store`). Unmasked originals require loopback `127.0.0.1` + `SECURELINK_EVIDENCE_AUTHORITY_KEY` + investigation reference → audited in `evidence_access_log`.

---

### Figure 8. Detection Workflow Example
- **Why replace:** Currently illustrates the older single-stage rule/classifier workflow without Stage 2 Gemini vocal-tone verification or Word Selector Trainer slang gating.
- **Expected contents:** Side-by-side workflow comparison matching *Results → Objective 3* Examples 1–4:
  - **Case A (True Escalation):** *"Bubugbugin kita sa gate mamaya!"* (aggressive/shouting tone) → Stage 1 `9.1 (DANGER)` → Stage 2 Gemini confirms `DANGER` (`AI Verified • Tone: aggressive`) → incident logged + `1` OV3660 snapshot captured.
  - **Case B (Playful Banter Suppression):** *"Papatayin kita sa ML mamaya!"* (calm/laughing tone) → Stage 1 `9.5 (DANGER)` triggers `stage2_gate` → Stage 2 Gemini recognizes joking gaming context → downgrades to `0.0 (SAFE)` → no incident saved, camera stays off.
  - **Case C (Custom School Slang — Optional):** *"Bisakol ka ba?"* (mocking tone) → Word Selector Trainer term forces `stage2_gate=True` even if Stage 1 base is `1.0` → Stage 2 Gemini evaluates using injected slang glossary → resolves as `WARNING` (`2.5–3.9`).

---

### Figure 9. Dashboard Classification Example
- **Why replace:** Current screenshot predates the Stage 2 verification UI, health pill, Word Selector Trainer, and masked evidence controls.
- **Expected contents (screenshot of the running Flutter Desktop Dashboard):**
  - Top bar displaying the live **`GeminiHealthPill`** (healthy/failing status, active model, daily Stage 2 call count).
  - Incident/transcript cards showing compact **Stage 2 status chips**:
    - `AI Verified • Tone: <voice_tone> • <stage2_model>` with Gemini's 1-sentence `context_reason` below the transcript,
    - `Local Only (Safe)` muted tag confirming Stage 1 gating saves API quota, and
    - *(Optional inset/card)* `AI Failed (Stage 1 Fallback): <stage2_error>`.
  - Visible access points for the **Word Selector Trainer** (`Mark training word` / `Add training word`) and **Investigation Access** unlock controls.

---

## 2. Optional / Nice-to-Have Visual Updates

- **Figure 6. Original Methodological Plan:** Update only if adding the post-USB Wi-Fi/BLE transport integration, Stage 2 Gemini verification, and `evaluate_ai.py` 3-class regression-testing phases.
- **Figure 10. Project Gantt Chart (2 images):** Update if the panel expects the final sprint covering Stage 2 Gemini failover, Word Selector Trainer integration, and `evaluate_ai.py` to appear on the schedule.
- **Appendix I. Data Analysis Plan (2 images):** Verify the embedded image aligns with *Methodology → Data Analysis* (including `v4_score` and `evaluate_ai.py` 3-class Precision/Recall/F1, 3×3 confusion matrix, SAFE banter FPR, and DANGER FNR).
- **Appendix J (`Application UI`) & Appendix K (`Website UI`) — currently empty placeholders:** Recommended screenshots to add:
  - **Desktop App:** Word Selector Trainer CRUD dialog, Investigation Access modal, Ordinary Speech Preview (`127.0.0.1:8081`) with built-in WER calculator, and Mobile Companion QR/tunnel pairing panel.
  - **Mobile Companion (`lib/main_mobile.dart`):** BLE device pairing screen, offline remote mute toggle, Wi-Fi credential push, and Cloudflare Quick Tunnel connection screen.

---

## 3. Keep As-Is (Do Not Replace — 14 Images)

- **Figure 3** — *Hardware Design of SecureLink Smart Badge* (enclosure CAD `25.20 × 22.98 × 38.812 mm`)
- **Figure 7** (2 images) — *SecureLink Prototype Hardware Setup*
- **Tables 5, 6, 7** (3 images) — Preliminary and Live Controlled Demonstration records
- **Appendix A** (3 images) — *3D Printing Process of Hardware Casing*
- **Appendix M** (3 images) — *XIAO ESP32S3 Sense Schematic Diagram & Pin Configuration*

---

## 4. Caption Cleanup Checklist (After Swapping Images)

Once you replace **Figures 1, 2, 4, and 5** (and **Figure 6** if updated) in the Google Doc copy, remember to remove the word **`Original`** from:
1. Both the **body figure captions** and the **List of Figures** entries (`Figure 1. Theoretical Model`, `Figure 2. Conceptual Design`, `Figure 4. Badge Flowchart`, `Figure 5. Data-Flow Diagram`, and optionally `Figure 6. Methodological Plan`).
2. The short narrative sentences introducing Figures 1, 2, 4, 5, and 6 so they reference the updated figures directly.
