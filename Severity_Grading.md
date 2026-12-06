# How SecureLink grades speech severity

**Local source snapshot, December 3, 2026.** This guide describes the current implementation in [context_engine.py](securelinkdb/context_engine.py) and [server.py](securelinkdb/server.py). The numbers below describe software behavior. They do not establish a speaker's intent, whether violence occurred, or whether a physical alert was delivered.

## Quick reference

SecureLink grades a **transcript in context**. A word can help match a phrase, contribute to the classifier's prediction, or cause a borderline transcript to be retained for review. There is no universal point value for each word. For example, the rule-only engine scores “Sasapakin” **1.0**, “Sasapakin kita” **8.5**, and “Sasapakin kita, joke lang” **7.0**.

| Level | Final score | Operational meaning |
|---|---:|---|
| NORMAL | 0.0–1.9 | Includes ordinary speech, some protected language contexts, and invalid input represented as a zero-score result. Ordinary speech can appear in the opt-in desktop preview. |
| WARNING | 2.0–3.9 | Lower-severity flag, such as an ambiguous phrase, past altercation, or possible ASR error. Some cases require human review. |
| THREAT | 4.0–7.9 | Elevated concern, including targeted harassment, coercion, extortion, intimidation, and some reported threats. |
| DANGER | 8.0–10.0 | Emergency grade. Eligible to request a hardware action through the backend. |

**Intent** is the inferred speech act, **category** is the display label, **level** is the numeric band, and **human review required** is a separate flag. For example, a reported threat can have level THREAT and require human review. The backend incident gate checks whether the category differs from `Conversational` or the score is at least 2.0.

## 1. Which speech reaches the engine

1. The backend processes a completed audio buffer and runs Faster-Whisper. The live grading path accepts a nonempty `TRANSCRIBED` or `UNCERTAIN_TRANSCRIPTION` result. Silence and rejected results stay outside this path.
2. The backend passes the **original transcript**, device ID, and ASR result to `ContextEngine.evaluate()`. It also retains a normalized copy for secondary risk checks and the incident record.
3. The engine treats trimmed text shorter than three characters as invalid. Direct engine calls with rejected or no-speech status also return **0.0 NORMAL**. An accepted uncertain result is scored with uncertain evidence.
4. The engine checks device history, extracts rules, runs the transformer if available, adds context, calculates severity, and records the evaluation in the device's recent history.

## 2. How the engine reads a sentence

The engine lowercases text for pattern matching and examines clauses around contrastive connectors such as `pero` and `but`. It looks for action and target together, then uses modifiers such as negation, quoted or reported speech, hypotheticals, past time, humor, friendly banter, and previously expressed discomfort. The code picks a primary intent according to its rule order. It does not add a separate severity score for every clause.

- **Direct and indirect threats.** An explicit physical intent pattern can take precedence over indirect intimidation. A negated clause can coexist with a separate active threat. A matching joke disclaimer keeps an explicit threat visible for review and below DANGER.
- **Reported, quoted, or past speech.** The engine can recognize that someone is recounting another person's words or a past event. A separate active threat can still take priority. These distinctions depend on the wording matched by the rules.
- **Targeting and intent.** Second-person words such as `ka`, `mo`, `kita`, and `you` help the engine decide whether harassment is directed at someone. A second-person word alone does not establish harm. An ordinary payment question differs from a coercive demand. An identity-sensitive expression can be left for review, treated as friendly in recognized banter, or classified as harassment when paired with hostility or prior discomfort.
- **ASR-slip review.** Some near-matches to physical-threat words, when paired with the required hostile and second-person framing, route to ambiguous review at 3.5. This check uses a normalized copy and preserves the original transcript.

The engine also extracts immediacy, location, and specificity. These are cues from text. It cannot reliably identify speakers, know their relationship, or recover negation that the transcription omitted.

## 3. When TagalogBERT affects the grade

The backend attaches its loaded tokenizer and classifier to the engine. A missing model, failed inference, or classifier confidence below **0.70** leaves the rules in control. The four model labels are **0 conversational**, **1 harassment**, **2 extortion**, and **3 threat**. This confidence is the model's top softmax probability. It is distinct from ASR confidence, WER, and the 0–10 severity score.

- High-confidence harmful predictions can upgrade an otherwise unpatterned ordinary utterance. Label 3 by itself maps to social intimidation and cannot create DANGER.
- Recognized protective contexts such as clear negation, reported speech, and friendly banter retain their rule interpretation. The ASR-slip review path stays within WARNING.
- A payment mention without the required demand, coercion, or taking language can route a semantic extortion prediction to ambiguous review. A recognized benign payment question keeps its protective rule interpretation.
- A benign model prediction at **0.80** or higher flags disagreement for review when the rules found harm. The disagreement flag does not subtract points or cancel an otherwise eligible DANGER grade.

The current constructor defaults to **0.70**. An existing test expects **0.85** and failed on that assertion. The guide uses the source default. The intended policy value still needs confirmation. See [classifier fusion](securelinkdb/context_engine.py#L1431) and the [threshold test](securelinkdb/tests/test_context_engine_dampening_and_escalation.py#L289).

## 4. Base scores, adjustments, and caps

| Matched interpretation | Base score |
|---|---:|
| Ordinary speech, friendly banter, or benign idiom | 1.0 |
| Explicitly negated threat | 1.2 |
| Hypothetical threat | 1.8 |
| Ambiguous context | 3.0 |
| ASR-slip review, past incident, or recognized mild sarcasm | 3.5 |
| Reported threat | 5.0, or 3.5 with matched past or fictional framing |
| Harassment | 6.0 for a direct target, 5.5 with certain hostile corroboration, or 2.8 for the untargeted fallback |
| Coercion | 5.5 |
| Social or indirect intimidation | 6.2 |
| Extortion or coercive demand | 6.5 |
| Direct physical threat with matched joke disclaimer | 7.0, or 7.4 with matched lethal wording |
| Direct physical threat | 8.5, or 9.2 with matched lethal wording |

These are branch values, not guaranteed outcomes for isolated words. Inanimate frustration and benign payment can be classified as ordinary earlier in the rules. The scoring function also has **1.5** conversational fallbacks for these contexts.

**Adjustment order**

1. Start with the base score. For non-conversational cases other than past or ambiguous intent, add **0.5** for matched immediate timing or **0.3** for specific future timing. The two timing bonuses are mutually exclusive. A recognized location adds a further **0.3**. General specificity and weapon references are context fields. There is no separate numeric weapon bonus in this step.
2. Apply device-based recurrence floors where eligible. Prior harassment can raise the minimum to **6.5** or **7.2**. Prior extortion/coercion history can raise a current extortion score to at least **7.5**. Prior indirect intimidation can raise a current matching score to at least **7.6**. The code counts both distinct episodes and eligible non-split statements, using whichever count is higher. The tracker defaults to **10 minutes** and **20 statements** per device. A gap up to **20 seconds** stays in the same episode. A gap of **0.5–9.5 seconds** or an explicit continuation marks an incoming split and suppresses certain recurrence boosts.
3. Apply safety caps. Nonphysical, humor-masked, or semantic-only threats stay at or below **7.8**. An otherwise DANGER-grade uncertain result drops to **6.5** and requires review. Reported, quoted, past, or negated intent stays at or below **6.0**. Ambiguous intent stays in **2.0–3.9** and requires review.
4. Clamp to **0–10**, round to one decimal, and assign the level from the final score.

## 5. How the backend handles the grade

- **Accepted ordinary speech:** the backend can send it to the opted-in desktop preview. Manual WER and its review tag are temporary and have no effect on severity, incident storage, or hardware actions.
- **Accepted flagged speech:** the backend prepares an incident with the score, level, intent, original and normalized transcripts, ASR metadata, and review status. It attempts to persist the incident and broadcasts it. For a DANGER grade it requests the appropriate device action. The grade and successful hardware delivery are separate outcomes.
- **Uncertain speech:** the backend looks for a secondary risk signal. These include an engine flag or review hint, engine score **≥1.2**, summed harmful-class probability **≥0.35** when available, a severe-token match, or a vocal-energy threshold. The acoustic checks use raw full-scale measurements. The trigger is RMS **≥0.15**, or peak **≥0.65** with RMS **≥0.08**. Any qualifying signal can route the result to review. The backend clamps its operational score to **2.0–6.5**, marks it `PENDING_REVIEW`, and prevents DANGER delivery. This may differ from the raw engine grade.
- **Dashboard and mobile:** desktop derives its incident level from the stored score using the same 2.0, 4.0, and 8.0 cutoffs. Mobile uses the score and category for incident flags. Transcript highlights are display formatting and do not contribute to the backend grade.

See the [uncertainty gate](securelinkdb/server.py#L3228), [incident routing](securelinkdb/server.py#L3371), and [desktop incident parsing](securelinkdb/lib/main.dart#L727).

## 6. Worked examples from the current rules

I ran the following text directly through a fresh engine for each row, without a model, device history, or ASR status unless noted. These are synthetic examples. The live hybrid route may differ if the classifier contributes or the ASR result changes.

| Input | Result | What produced the grade |
|---|---|---|
| “Kain tayo mamaya.” | **1.0 NORMAL** | The time marker alone does not increase conversational severity. |
| “Sasapakin” | **1.0 NORMAL** | The isolated word did not match a direct threat in this check. |
| “Sasapakin kita.” | **8.5 DANGER** | Direct physical threat with a second-person target. |
| “After quiz, aabangan kita, sasapakin kita mamaya tignan mo.” | **8.8 DANGER** | The direct physical clause supplies 8.5. The recognized marker `mamaya` adds 0.3. |
| “Hindi kita sasaktan.” | **1.2 NORMAL** | Explicitly negated harm. |
| “Hindi kita sasaktan pero sasapakin kita ngayon.” | **9.0 DANGER**, review requested | The active clause survives the negation. `Ngayon` adds 0.5. |
| “Sasapakin kita, joke lang.” | **7.0 THREAT**, review required | A direct threat with a matched humor disclaimer. |
| “Sabi niya, sasapakin daw niya ako.” | **5.0 THREAT**, review required | Reported threat. |
| “Sinuntok niya ako kahapon.” | **3.5 WARNING**, review required | Past altercation. |
| “Bobo ka.” | **6.0 THREAT** | Targeted verbal harassment. |
| “Abangan mo na lang mamaya.” | **3.0 WARNING**, review required | Ambiguous language. Ambiguous intent receives no timing bonus. |
| “Nagbayad ka na ba ng project fee?” | **1.0 NORMAL** | Non-coercive payment question. |
| “Sasapakin kita.” with uncertain ASR | **6.5 THREAT**, review required | The uncertain evidence cap applies. The backend also blocks emergency delivery. |

In a separate rule-only history check, the same synthetic insult scored **6.0** on the first statement, **6.0** at +8 seconds as a split chunk, **6.5** at +35 seconds, and **7.2** at +60 seconds as further episodes were counted.

### What changed with the installed model

I replayed 14 synthetic texts directly through the engine with the local `securelink_final_model` checkpoint. Each text had its own device history. This was an isolated text check with no ASR or hardware actions. The model changed the score for **one of the 14** texts.

| Input | Rules only | With the local model | Why |
|---|---|---|---|
| “Sasapakin” | **1.0 NORMAL** | **6.2 THREAT**, review required | The model predicted threat at **0.9859**. The engine mapped that semantic-only prediction to social intimidation. |
| “Kain tayo mamaya.” | **1.0 NORMAL** | **1.0 NORMAL** | The model's top label was threat at **0.5687**, below the **0.70** cutoff. |
| “After quiz, aabangan kita, sasapakin kita mamaya tignan mo.” | **8.8 DANGER** | **8.8 DANGER** | The model corroborated the explicit threat. The rule base and time adjustment already determined the grade. |
| “Abangan mo na lang mamaya.” | **3.0 WARNING** | **3.0 WARNING**, review required | The model predicted threat at **0.9836**. The engine kept the ambiguous rule result. |

### Known grading gaps

- **An English rule can overmatch.** “I will punch the bag” scored **8.5 DANGER** in the rule-only check. The English punch pattern can match without confirming a human target.
- **An explicit phrase can be missed by the rules.** “Sisipain kita ngayon” scored **1.0 NORMAL** in the rule-only check. A plausible direct phrase can fall outside the implemented pattern coverage. A hybrid result for that phrase was not established by this check.

## 7. Reproduce a text-only grade locally

Run this from the repository root. It does not import the live server, send hardware commands, or write an incident.

```powershell
python -B -c "from securelinkdb.context_engine import ContextEngine; r = ContextEngine().evaluate('Kain tayo mamaya.'); print(r.model_dump_json(indent=2))"
```

For a comparable rule-only result, create a fresh engine per sentence. For a sequence test, reuse an engine and device ID and supply timestamps. Use synthetic or authorized text and keep private speech out of tracked reports. For production diagnosis, record whether the model was used, ASR status, intent, risk factors, score, level, and review status. These fields explain more than the severity number alone.
