# SecureLink Severity Scorer Formula & Stage 2 Verification Specification

This document specifies the exact implemented scoring mathematics, numeric cutoffs, temporal accumulation/decay rules, Stage 2 gating conditions, and Gemini override behavior across [`context_engine.py`](securelinkdb/context_engine.py), [`gemini_analyzer.py`](securelinkdb/gemini_analyzer.py), [`incident_store.py`](securelinkdb/incident_store.py), and [`server.py`](securelinkdb/server.py).

---

## End-to-End Decision Pipeline

```mermaid
flowchart LR
    Audio["16 kHz PCM16 Stream"] --> Prep["DC/85 Hz HPF + Bounded Peak Norm + Faster-Whisper (with <=25 Trainer Hotwords)"]
    Prep -->|"NO_SPEECH / REJECTED"| AcousticGate{"dur >= 0.6s and Shouting RMS/Peak?"}
    AcousticGate -->|"No"| Discard["0.0 SAFE (No Incident)"]
    AcousticGate -->|"Yes"| Gemini["Stage 2 Gemini Audio Verifier"]
    Prep -->|"TRANSCRIBED / UNCERTAIN"| Stage1["Stage 1: Compositional Rules + TagalogBERT + Device History"]
    Stage1 -->|"v4_score, v4_level, category"| Gate{"stage2_gate?"}
    Gate -->|"False (Calm & Unflagged)"| SafeLocal["Local Only (SAFE), 0 Gemini Calls"]
    Gate -->|"True"| Gemini
    Gemini -->|"VERIFIED SAFE"| SafeDown["Downgrade to SAFE (0.0), Ordinary Preview"]
    Gemini -->|"VERIFIED WARNING"| WarnOut["WARNING (2.5–3.9), Pending Review, No Camera"]
    Gemini -->|"VERIFIED DANGER"| DangerOut["DANGER (>= 8.5), Dispatch TRIGGER:DANGER (Camera)"]
    Gemini -->|"FAILED_FALLBACK"| Stage1Fallback["Fallback to Stage 1 v4_level (or WARNING 3.0 if Trainer Match)"]
```

---

## Part 1 — Stage 1 `v4_score` Mathematical Formula

For a transcribed utterance $T$ on device $d$ at timestamp $t$, [`ContextEngine.evaluate`](securelinkdb/context_engine.py#L2004-L2105) produces `v4_score` $\in [0.0, 10.0]$ (`round(..., 1)`):

$$\text{v4\_score} = \text{round}\!\Big(\text{clamp}_{[0.0,\,10.0]}\big(\text{Cap}(\text{Esc}(\text{Base}(I, \tau, p, c) + \Delta_{\text{time}} + \Delta_{\text{loc}},\, H_{d,t}))\big),\, 1\Big)$$

### 1.1 Input Validation Gate (`validate_transcript`)

If $|T.\text{strip}()| < 3$ characters, or Whisper status $\in \{\texttt{NO\_SPEECH}, \texttt{TRANSCRIPTION\_REJECTED}\}$:

$$\text{v4\_score} = 0.0, \quad \text{v4\_level} = \texttt{NORMAL}, \quad \text{category} = \texttt{"Conversational"}$$

When Whisper status is $\texttt{UNCERTAIN\_TRANSCRIPTION}$, reliability is marked `EvidenceReliability.UNCERTAIN`, which later caps `v4_score < 8.0`.

---

### 1.2 TagalogBERT Confidence Weighting & Rule Fusion (`predict_transformer`, `_fuse_with_transformer`)

TagalogBERT (`securelink_final_model`, 4-class sequence classifier, `max_length = 128`) produces softmax probabilities:

$$P(y \mid T) = \text{softmax}(\text{logits}), \quad y \in \{0, 1, 2, 3\}$$

where label mapping is:

| TagalogBERT Label | Mapped `ThreatIntent` | Mapped `ThreatType` | Category |
| :-: | :--- | :--- | :--- |
| `0` | `ORDINARY_CONVERSATION` | `NONE` | `Conversational` |
| `1` | `VERBAL_HARASSMENT` | `VERBAL_HARASSMENT` | `Verbal Harassment` |
| `2` | `EXTORTION` | `EXTORTION` | `Extortion / Demand` |
| `3` | `DIRECT_THREAT` | `SOCIAL_INTIMIDATION` | `Semantic Threat Alert` |

And the total non-normal TagalogBERT probability used by Stage 2 gating is:

$$P_{\text{suspicious}} = \text{clamp}_{[0.0, 1.0]}\!\left(\sum_{k \in \{1, 2, 3\}} P(y = k \mid T)\right)$$

**Confidence-Gated Fusion Rules (`bert_confidence_threshold = 0.85`):**

1. **Low model confidence ($c_{\text{BERT}} < 0.85$):** Rule signals are used directly; TagalogBERT cannot upgrade or alter intent.
2. **ASR-slip lock:** If compositional rules matched an edit-distance-1 physical threat stem with second-person hostile framing (`asr_slip_rescue`), $\text{semantic\_cap} = \text{True}$ prevents TagalogBERT from escalating to `DANGER`.
3. **Protective linguistic modifier lock:** Explicit negation, hypotheticals, reported/quoted speech, past references, banter, idioms, humor disclaimers, or benign tagalog questions (`has_modifier == True` with non-active intent) cannot be overridden by TagalogBERT.
4. **Rule = `ORDINARY_CONVERSATION` and $c_{\text{BERT}} \ge 0.85$:**
   - Label `2` (Extortion) requires explicit demand/coercion verbs (`_has_extortion_demand_or_coercion`); otherwise physical consequence phrases upgrade to `DIRECT_THREAT` (`SOCIAL_INTIMIDATION`, capped), conditional coercion phrases upgrade to `COERCION` (capped), payment mentions become `AMBIGUOUS_CONTEXT` (`review_hint`), and neutral text remains `ORDINARY_CONVERSATION`.
   - Labels `1` or `3` without lexical semantic/hostile corroboration become `AMBIGUOUS_CONTEXT` (`semantic_cap = True`, WARNING review).
   - Corroborated label `1`, `2`, or `3` adopts `BERT_LABEL_TO_INTENT[label]` with `review_hint = True` and `semantic_cap = (label == 3)`.
5. **Active rule threat + TagalogBERT label `0` ($c_{\text{BERT}} \ge 0.80$):** Flags `human_review = True` without suppressing the rule score.

Note: `bert_confidence_threshold = 0.85` acts as a **hard discrete gate** on intent fusion rather than a continuous multiplier inside `Base(...)`.

---

### 1.3 Base Weights (`Base`) & Second-Person Pronoun Multiplier Effect

Base scores are determined by `ThreatIntent`, `ThreatType`, `Targetedness` (`TARGET_PRONOUNS = {ka, kang, mo, mong, ikaw, kita, sayo, sa'yo, kayo, kayong, ninyo, ni yo, you, your, u}`), humor disclaimers, and lethality cues:

| Intent / Condition | Base Score | Assigned Category | Review Flag |
| :--- | :---: | :--- | :---: |
| Invalid / Silence / Rejected ASR | `0.0` | `Conversational` | `False` |
| `ORDINARY_CONVERSATION` | `1.0` | `Conversational` | `False` |
| `NEGATED_THREAT` | `1.2` | `Conversational` | `False` |
| `VERBAL_HARASSMENT` + inanimate target frustration | `1.5` | `Conversational` | `False` |
| `EXTORTION` + benign payment/school-fee context | `1.5` | `Conversational` | `False` |
| `HYPOTHETICAL_THREAT` | `1.8` | `Conversational` | `False` |
| `VERBAL_HARASSMENT` (untargeted / 3rd-person, no hostile corroboration) | `2.8` | `Conversational` | `review_hint` |
| `AMBIGUOUS_CONTEXT` (standard / semantic-uncorroborated / identity alone) | `3.0` | `Ambiguous Context (Needs Review)` | `True` |
| `AMBIGUOUS_CONTEXT` (ASR-slip threat rescue) | `3.5` | `ASR-Slip Threat Review` | `True` |
| `PAST_INCIDENT` | `3.5` | `Warning / Incident Report` | `True` |
| `REPORTED_THREAT` (fiction/media or past-timeframe reference) | `3.5` | `Reported Threat` | `True` |
| `VERBAL_HARASSMENT` (mild sarcasm e.g. *"wow, ang talino"*) | `3.5` | `Verbal Harassment (Mild / Sarcasm)` | `True` |
| `REPORTED_THREAT` (present / non-past quote or hearsay) | `5.0` | `Reported Threat` | `True` |
| `VERBAL_HARASSMENT` (3rd-person + `HOSTILE_CORROBORATION_RE`) | `5.5` | `Verbal Harassment` | `review_hint` |
| `COERCION` | `5.5` | `Coercion / Intimidation` | `True` |
| **`VERBAL_HARASSMENT` + `DIRECT_SECOND_PERSON` (`TARGET_PRONOUNS`)** | **`6.0`** | `Verbal Harassment` | `review_hint` |
| `DIRECT_THREAT` (`SOCIAL_INTIMIDATION`) | `6.2` | `Social Intimidation` | `True` |
| `EXTORTION` (explicit demand) | `6.5` | `Extortion / Demand` | `True` |
| `DIRECT_THREAT` (`PHYSICAL_VIOLENCE`, humor-masked, non-lethal) | `7.0` | `Physical Threat (Humor-Masked)` | `True` |
| `DIRECT_THREAT` (`PHYSICAL_VIOLENCE`, humor-masked, lethal keyword) | `7.4` | `Physical Threat (Humor-Masked)` | `True` |
| `DIRECT_THREAT` (`PHYSICAL_VIOLENCE`, non-lethal e.g. *sapak/suntok/bugbog*) | **`8.5`** | `Physical Threat` | `False` |
| `DIRECT_THREAT` (`PHYSICAL_VIOLENCE`, lethal e.g. *papatayin/kill/sasaksakin/baril*) | **`9.2`** | `Physical Threat` | `False` |

> **Pronoun Targeting & Custom Slang Effect:**
> - Direct second-person targeting (`TARGET_PRONOUNS`) elevates generic `VERBAL_HARASSMENT` from `2.8` to **`6.0`** ($\approx 2.14\times$ higher base severity).
> - Word Selector Trainer custom slang terms (`label != 0`, e.g., `bisakol`, `tukmol`) do **not** alter `Base(...)` directly inside `ContextEngine`; instead, [`TrainerLexiconCache.match_transcript`](securelinkdb/server.py#L580) sets `matched_trainer_terms`, which forces `stage2_gate = True`, injects the school-flagged slang into Gemini's prompt, and promotes `FAILED_FALLBACK` results with normal Stage 1 scores to `WARNING` (`3.0`).

---

### 1.4 Temporal & Campus-Location Additive Adjustments ($\Delta_{\text{time}}, \Delta_{\text{loc}}$)

Applied **only** when `category != "Conversational"` and `intent` $\notin \{\texttt{PAST\_INCIDENT}, \texttt{AMBIGUOUS\_CONTEXT}\}$:

$$\Delta_{\text{time}} = \begin{cases} +0.5 & \text{if } \text{imminence} = \texttt{IMMEDIATE} \text{ (e.g., ngayon, right now)} \\ +0.3 & \text{if } \text{imminence} = \texttt{FUTURE\_SPECIFIC} \text{ (e.g., mamaya, sa gate, after school)} \\ 0.0 & \text{otherwise} \end{cases}$$

$$\Delta_{\text{loc}} = \begin{cases} +0.3 & \text{if } \text{LOCATION\_RE matches } \{gate, labas, classroom, canteen, banyo, hallway, school, locker\} \\ 0.0 & \text{otherwise} \end{cases}$$

Maximum combined contextual boost: $+0.8$.

---

### 1.5 Consecutive-Utterance Accumulation & Sliding-Window Decay (`DeviceIncidentTracker`)

Per-device history (`H_{d,t}`) maintains a bounded rolling window with automatic time-based decay:

- **Decay / Pruning:** `window_seconds = 600.0` seconds (10 minutes) and `max_history = 20`. At timestamp $t$, any prior statement with $t_i < t - 600.0$ is evicted (decays to zero contribution).
- **Split-Stream Chunk Protection:** If consecutive audio chunks arrive within $0.5 \le t - t_{\text{prev}} \le 9.5$ seconds (or `stream_continuation = True`), they share the same `episode_id` and `is_split_chunk = True`, preventing a single ~8s streamed utterance from self-escalating. Gaps $\le 20.0\text{ s}$ stay in the same episode; gaps $> 20.0\text{ s}$ start a new episode (`episode_id + 1`).
- **Discomfort Carry-Over:** Any statement with a discomfort/stop marker (`tigil`, `ayoko na`, `tama na`, etc.) sets `recent_discomfort = True` for the remaining 600s window, disabling friendly banter dampening on subsequent turns.
- **Escalation Floor Rules (`Esc`):** Eligible statements satisfy $\text{base\_score} \ge 4.0$ (`MIN_ESCALATION_BASE_SCORE`), non-conversational category, and non-split delivery ($n = \max(\text{episode\_count}, \text{non\_split\_count})$ in the 600s window):

$$\text{Esc}(s) = \begin{cases}
\max(s,\, 6.5) & \text{if } \texttt{VERBAL\_HARASSMENT} \text{ and } n = 1 \\
\max(s,\, 7.2) & \text{if } \texttt{VERBAL\_HARASSMENT} \text{ and } n \ge 2 \quad (\text{category} \to \texttt{"Escalated Harassment"}) \\
\max(s,\, 7.5) & \text{if } \texttt{EXTORTION} \text{ and } n \ge 1 \\
\max(s,\, 7.6) & \text{if } \texttt{DIRECT\_THREAT (SOCIAL\_INTIMIDATION)} \text{ and } n \ge 1 \quad (\text{category} \to \texttt{"Escalated Intimidation"}) \\
s & \text{otherwise}
\end{cases}$$

---

### 1.6 Hard Safety Caps (`Cap`)

Before final clamping to $[0.0, 10.0]$ and rounding to 1 decimal place:

1. If `intent != DIRECT_THREAT` OR `threat_type != PHYSICAL_VIOLENCE` OR `humor_marker` OR `semantic_cap_below_danger`:
   $$\text{score} = \min(\text{score},\, 7.8)$$
2. If `evidence_reliability == UNCERTAIN` and `score >= 8.0`:
   $$\text{score} = 6.5, \quad \text{human\_review} = \text{True}$$
   (In [`server.py`](securelinkdb/server.py#L4066), escalated uncertain transcripts are additionally bounded to $[2.0, 6.5]$ and tagged `(Uncertain)`.)
3. If `intent` $\in \{\texttt{REPORTED\_THREAT}, \texttt{QUOTED\_THREAT}, \texttt{PAST\_INCIDENT}, \texttt{NEGATED\_THREAT}\}$:
   $$\text{score} = \min(\text{score},\, 6.0)$$
4. If `intent == AMBIGUOUS_CONTEXT`:
   $$\text{score} = \text{clamp}_{[2.0,\,3.9]}(\text{score}), \quad \text{human\_review} = \text{True}$$

---

## Part 2 — Numeric Cutoffs (`v4_level` & Operational Labels)

Inside `ContextEngine` and `_finalize_incident_record`:

| `v4_score` Range | Internal `v4_level` | 3-Class Operational Label | Hardware / Dashboard Action |
| :---: | :---: | :---: | :--- |
| `0.0 – 1.9` | `NORMAL` | `SAFE` | Suppressed locally; optional `OrdinarySpeechPreview` only |
| `2.0 – 3.9` | `WARNING` | `WARNING` | Saved to SQLite + UI broadcast; no camera trigger |
| `4.0 – 7.9` | `THREAT` | `WARNING` *(alert / review tier)* | Saved to SQLite + UI broadcast; no camera trigger (`score < 8.0`) |
| `8.0 – 10.0` | `DANGER` | `DANGER` | Saved to SQLite + UI broadcast + **fires `TRIGGER:DANGER`** (wakes OV3660 camera) |

*(Note: when Whisper status is `UNCERTAIN_TRANSCRIPTION` and `_has_uncertain_secondary_risk` returns `False`, harmless utterances are discarded as `SAFE` / `ORDINARY_CONVERSATION` regardless of minor score variations.)*

---

## Part 3 — Stage 2 Gate (`stage2_gate`) & Gemini Override Rules

### 3.1 Exact `stage2_gate` Trigger Conditions (`GeminiAudioVerifier.should_invoke`)

Given clip duration $D$ (seconds), raw/post-quality acoustic amplitudes $(\text{rms}_{\text{eff}}, \text{peak}_{\text{eff}})$, Stage 1 outputs, TagalogBERT non-normal probability $P_{\text{suspicious}}$, and Word Selector Trainer matches $M_{\text{trainer}}$:

$$\text{effective\_rms} = \max(\text{audio\_rms},\, \text{raw\_rms}), \qquad \text{effective\_peak} = \max(\text{audio\_peak},\, \text{raw\_peak})$$

`stage2_gate = True` **if and only if**:

1. **Trainer-flagged custom slang match** ($|M_{\text{trainer}}| > 0$, for any active trainer term with `label != 0`), **regardless of duration**, **OR**
2. **Duration $\ge 0.6\text{ s}$** (`GEMINI_MIN_DURATION_SEC = 0.6`) **AND at least one** of:
   - **Stage 1 flagged:** `v4_level` $\in \{\texttt{WARNING}, \texttt{THREAT}, \texttt{DANGER}\}$, OR `is_harmful` (`category != "Conversational"` or `v4_score >= 2.0`), OR `should_escalate_uncertain == True`.
   - **Suspicious TagalogBERT probability:** $P_{\text{suspicious}} \ge 0.35$ (`GEMINI_SUSPICIOUS_PROB_THRESHOLD = 0.35`).
   - **Acoustic shouting / distress spike** (checked even if Whisper returns `NO_SPEECH` or empty transcript):
     $$\text{effective\_rms} \ge 0.15 \quad \lor \quad \big(\text{effective\_peak} \ge 0.85 \;\land\; \text{effective\_rms} \ge 0.08\big)$$

**Rate-Guard & Multi-Model Failover:**
- Per-pin cooldown: **max 1 Gemini call per `4.0` seconds** per `device_id` (`GEMINI_COOLDOWN_SEC = 4.0`). Hits inside cooldown yield `FAILED_FALLBACK` (`"Rate Guard Cooldown"`).
- Failover chain: `["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"]`. HTTP `503` gets **1 retry after `1.0 s`**, then immediately fails over on `5xx`, `429`, or timeout.

### 3.2 Final Decision Resolution (Stage 2 Override vs Stage 1 Fallback)

When Stage 2 runs (`stage2_gate = True`), the raw 16 kHz PCM16 waveform is wrapped as in-memory `audio/wav` and evaluated by Gemini for both **words** and **vocal delivery** (`voice_tone` $\in \{\texttt{calm}, \texttt{joking}, \texttt{tense}, \texttt{shouting}, \texttt{aggressive}, \texttt{distressed}\}$):

| Stage 2 Outcome | Final Decision | Final `score` Adjustment | Category / Review / Metadata | `TRIGGER:DANGER` (Camera) |
| :--- | :---: | :--- | :--- | :---: |
| `VERIFIED` (`decision == "SAFE"`) | **`SAFE`** | Override $\to 0.0$ | Downgraded; sent to `ordinary_speech_preview` (no incident saved) | **No** |
| `VERIFIED` (`decision == "WARNING"`) | **`WARNING`** | $\text{clamp}_{[2.5,\,3.9]}(\text{v4\_score})$ (or `3.2` for acoustic spike) | `human_review_required = True`, `PENDING_REVIEW`; uses trainer category if `Conversational` | **No** |
| `VERIFIED` (`decision == "DANGER"`) | **`DANGER`** | $\max(\text{v4\_score},\, 8.5)$ | Category promoted to `Verified Physical Threat / Distress` (or trainer category); prefers `gemini_transcript` | **Yes** |
| `FAILED_FALLBACK` (Trainer term matched & Stage 1 was `NORMAL`) | **`WARNING`** | `3.0` | `human_review_required = True`, `PENDING_REVIEW`, uses matched trainer category | **No** |
| `FAILED_FALLBACK` (Otherwise) | **Stage 1 `v4_level`** | Preserves Stage 1 `v4_score` | `stage2_error` recorded on incident (`503 Service Unavailable`, `429 Quota Exceeded`, `Timeout`, etc.) | **Only if Stage 1 `v4_score >= 8.0`** |
