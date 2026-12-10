# SecureLink revision1 technical audit

Reviewed branch `revision1` at `0924fa8`. Source inspection and a reproduced dataset audit. Physical BLE behavior, cloud calls, and incident playback were not exercised.

## 1. ESP32 BLE visibility and stale Cloudflare tunnel lockout

**The lockout is in firmware recovery.** In `esp32code.txt:140,1592,1645–1660`, `onWebSocketEvent()` counts disconnects while USB is unauthenticated. The constant is 3. At the threshold the code resets the counter, preserves the remote host in the RAM cache, and calls `ws.disconnect()`.

```cpp
Serial.printf("[WS] %d consecutive disconnects on tunnel/remote host; preserving saved host '%s'.\n", WS_MAX_CONSECUTIVE_DISCONNECTS, server_host.c_str());
cachedServerIP = server_host;
```

`discoverCheckpoint()` returns after trying a populated cache. Even with an empty cache, it reconnects to a saved remote host and returns before broadcasting on UDP 8888. The connection timeout and 20-second watchdog in `loop()` also restore the remote cache. `isRemoteOrTunnelHost()` includes HTTPS/WSS URLs, TryCloudflare hosts, and parsed hostnames containing letters. See `esp32code.txt:398–410,2053–2067,2760–2774,2787–2817`.

```cpp
if (isRemoteOrTunnelHost(server_host)) {
    cachedServerIP = server_host;
    connectWebSocket(server_host, server_port);
    return;
}
```

**Advertising configuration.** `esp32code.txt:34,108–117,567–613`, `initDeviceIdentity()` and `startBleProvisioning()`. The advertised name is `SecureLink-` plus the last two Wi-Fi MAC bytes as four uppercase hex digits. Initialization disables Wi-Fi before starting BLE. Selected verbatim lines follow.

```cpp
static const char* BLE_PROV_SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b";
snprintf(nameBuf, sizeof(nameBuf), "SecureLink-%02X%02X", mac[4], mac[5]);
BLEDevice::init(ble_device_name.c_str());
BLEDevice::setMTU(512);
BLEDevice::setPower(ESP_PWR_LVL_P9);
pBleServer = BLEDevice::createServer();
pBleServer->setCallbacks(new BleProvServerCallbacks());
BLEService* pService = pBleServer->createService(BLE_PROV_SERVICE_UUID);
pAdvertising->addServiceUUID(BLE_PROV_SERVICE_UUID);
pAdvertising->setScanResponse(true);
bool advStarted = pAdvertising->start();
```

`esp32code.txt:543–552`, `BleProvServerCallbacks::onDisconnect()`.

```cpp
void onDisconnect(BLEServer* pServer) override {
    bleClientConnected = false;
    if (bleProvisioningActive && !bleShutdownScheduled) {
        bleReAdvertiseRequested = true;
        bleReAdvertiseAtMs = millis() + BLE_PROV_READVERTISE_DELAY_MS;
        Serial.printf("[BLE-PROV] Phone disconnected. Scheduling advertising restart in %lums...\n", BLE_PROV_READVERTISE_DELAY_MS);
    } else {
        Serial.println("[BLE-PROV] Phone disconnected.");
    }
}
```

**Flutter filters match the firmware.** `securelinkdb/lib/services/ble_provisioning_service.dart:76–79,109–126,297–305`, `matchesScanAdvert()` and `scanForNearbyPins()`. The preferred name is advertisement name, then device advertisement name, then platform name. The name and normalized UUID checks are alternatives.

```dart
final matchesName =
    bestName.toLowerCase().startsWith(namePrefix.toLowerCase());
final normalizedTarget = normalizeUuid(serviceUuid);
final matchesUuid = serviceUuids.any(
  (u) => normalizeUuid(u) == normalizedTarget,
);
return matchesName || matchesUuid;
```

`securelinkdb/lib/mobile/services/ble_pin_relay_service.dart:78–80,142,173–188,233,271–286`, `startScan()` accepts either the provisioning UUID or Nordic UART UUID `6e400001-b5a3-f393-e0a9-e50e24dcca9e`, plus the following name checks. Discovery can therefore list the provisioning firmware, while `connectToPin()` still requires Nordic UART TX/RX characteristics for relay.

```dart
return advName.contains('securelink') ||
    devAdvName.contains('securelink') ||
    devName.contains('securelink') ||
    advName.contains('pin') ||
    devName.contains('pin') ||
    hasKnownService;
```

**Why `wifiStatus=3` matters.** `processBleProvisioningLoop()` treats `WL_CONNECTED` plus a valid IP as success and schedules active BLE provisioning to shut down after 500 ms. It does so before confirming WebSocket connectivity. BLE starts on an unconfigured boot or saved Wi-Fi timeout, and can be entered via the Wi-Fi reset path. WebSocket recovery retries the host without invoking provisioning. A pin with healthy LAN Wi-Fi and a stale tunnel can thus remain absent from both BLE setup and LAN discovery. See `esp32code.txt:39,668–680,780–817,1540,2520–2527,2787–2817`.

## 2. Cloud LLM review

**Provider contract.** `securelinkdb/cloud_review.py:6–55`, `compare_incident(api_key, audio)` uses an OpenAI client with bearer auth and a 15-second HTTP timeout. The module receives the key as an argument. `securelinkdb/server.py:1042–1057` reads `OPENAI_API_KEY` and requires `SECURELINK_CLOUD_REVIEW=1`.

```python
base_url="https://api.openai.com/v1/",
headers={"Authorization": f"Bearer {api_key}"},
timeout=15.0,
```

- **First call, lines 12–24.** `POST audio/transcriptions` sends multipart `model=gpt-transcribe`, a Philippines school and code-switching prompt, and `file=("evidence.wav", audio, "audio/wav")`. It expects a nonempty JSON `text` string and caps it at 4,000 characters.
- **Second call, lines 26–55.** `POST responses` sends `model=gpt-5.4-mini`, `store=False`, `max_output_tokens=320`, `reasoning={"effort": "none"}`, review instructions, and `input=candidate`. It joins `output[].content[].text` from `message` items and `output_text` parts, capped at 2,000 characters. A handled second-call failure leaves the context note blank.

```python
return {"transcript": candidate, "context_note": context_note}
```

**Backend and UI hooks.** `review_incident_with_cloud()` is the sole caller, at `POST /api/incidents/{incident_id}/cloud-review` in `securelinkdb/server.py:1042–1057`. It requires local authority, an investigation reference, and JSON `approved_transfer: true`, logs the request, and wraps the provider call in a 40-second timeout. The adjacent `POST /api/incidents/{incident_id}/original-evidence/{kind}` uses the same evidence resolver and serves originals locally. See `server.py:1017–1039`.

```python
if payload.get("approved_transfer") is not True:
    raise HTTPException(400, "Confirm the approved transfer of original audio")
```

`securelinkdb/lib/incident_review.dart:9–29,261–276,313–338,393–439`: `showInvestigationReview()` opens the dialog. The approval checkbox enables **Compare with cloud AI**, which invokes `_open('cloud')`. `_post()` sends the authority header and JSON to loopback. The UI displays the returned `transcript` and `context_note`. A single-call Gemini adapter can preserve those response fields and the existing route. Update the approval text at line 397, which explicitly names OpenAI. The requested `gemini-3.8-flash` ID has no configured integration in this checkout. Its provider availability was outside this code audit.

## 3. Dataset overlaps and rejected one-epoch retrain

**Training defaults.** `securelinkdb/train.py:38,43–86,99–112,167–173,177–187,195–197,235–243,281–292`. `load_and_prepare_dataset()` makes a label-stratified 80/20 split with seed 42. The default corpus produces 612 train and 153 validation rows. `compute_balanced_class_weights()` calculates inverse-frequency weights from the training partition using scikit-learn's balanced formula, then `WeightedLossTrainer.compute_loss()` applies them to cross-entropy. Train and eval batch size are both per-device. Checkpoint selection uses internal macro F1.

```python
DEFAULT_TRAINING_CSV = Path(__file__).with_name("dataset_v4_train.csv")
model_name: str = "jcblaise/roberta-tagalog-base",
epochs: int = 5,
batch_size: int = 8,
learning_rate: float = 2e-5,
val_size: float = 0.2,
seed: int = 42,
```

**Reproduced overlap.** `eval/validate_training_dataset.py:13–51`, `audit()`, found **236 of 300 development scenarios (78.7%)** matching `securelinkdb/dataset_v4_train.csv`. A scenario counts once if normalized text matches its utterance, reference transcript, or any turn. The CSV has 765 unique normalized texts. The two checked held-out files, `eval/datasets/v4_school_held_out_review_final.json` and `eval/datasets/held_out_sample.json`, returned zero exact matches. The validator reports dev overlaps and only fails for overlap with inputs designated held-out, among other structural checks. `train.py` deduplicates CSV text/label pairs before splitting and has no external dev exclusion. Overlap therefore remains eligible for fitting and internal validation, contaminating use of `v4_dev_300.json` as an independent benchmark.

```python
if any(
    normalize_text(text) in by_text
    for text in (scenario.utterance, scenario.reference_transcript, *(turn.utterance for turn in scenario.turns))
    if text
)
```

**Trial result and cause.** `securelinkdb/README.md:42` records **0.739 internal macro F1**, **19/24 missed serious threats** for the one-epoch trial, and **6/24** for the deployed checkpoint on the provisional 60-case school set. That is 13 additional misses despite the internal aggregate score. The exact cause is unverified. In `_fuse_with_transformer()`, the code falls back to rules when the transformer is below the confidence threshold (default `0.85`) or supplies no label, so low confidence is one mechanism to check against per-case trial predictions. The separate manuscript table uses the same 19/24 figure for **rules-only** and supplies no trial-level evidence that the one-epoch model took that path. See `securelinkdb/context_engine.py:983–988,1516–1536` and `eval/reports/manuscript_results_evidence.md:245–257`.

## 4. Evidence privacy and authority unlock

**Default HTTP evidence.** `securelinkdb/server.py:976–1014`: `get_masked_audio()` and token-gated `get_authorized_review_audio()` return silent WAVs. `get_masked_snapshot()` checks that the JPG exists and returns a fixed black JPEG. `securelinkdb/incident_media.py:13–20,68–88`: `masked_wav()` copies WAV format and duration and synthesizes silence. `media_response()` sends `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.

```python
masked.writeframes((b"\x80" if params.sampwidth == 1 else b"\x00") * size)
```

```python
return media_response(MASKED_SNAPSHOT, "image/jpeg", request)
```

**Original access.** `securelinkdb/incident_media.py:23–38`, `require_local_operator()` checks both peer and URL loopback, rejects forwarding and Origin headers, and uses `secrets.compare_digest()` for `x-evidence-authority` against `SECURELINK_EVIDENCE_AUTHORITY_KEY`. `securelinkdb/server.py:1017–1039`, `investigation_evidence()` requires a 3–80 character case reference matching `[A-Za-z0-9_-]{3,80}` and resolves a file from the incident row. `get_original_evidence()` logs before sending bytes. `securelinkdb/incident_store.py:108–113,142–147`, `log_evidence_access()` records UTC time, incident ID, action, and reference in SQLite.

```python
original = await asyncio.to_thread(read_evidence, path)
incident_store.log_evidence_access(incident_id, kind, reference)
return media_response(original, content_type, request)
```

**Exposure and legacy gaps.**

- **Originals on disk.** HTTP masking does not change the stored media. Snapshots are written as received and WAVs contain recorded samples. Anyone with sufficient local file or backup access can read them outside the HTTP authority and audit flow. The cloud-review path intentionally sends original audio after the same authority check and explicit transfer approval. See `securelinkdb/server.py:606–611,1042–1057,3410–3416,3735–3752`.
- **Identity and case lookup.** The shared key establishes possession. The case reference is syntactically validated, and the audit record contains neither a verified case lookup nor an individual operator ID. Incident payloads also carry `transcript` and `original_transcript`; masking the media leaves that text available wherever the payload is delivered. See `securelinkdb/server.py:1017–1022`, `securelinkdb/incident_store.py:108–113,142–146,172–174`.
- **Legacy media can return 404.** `evidence_file()` requires a basename and the expected `.wav` or `.jpg` extension, rejects resolved paths outside the target directory, and requires a file. `investigation_evidence()` has no URL fallback for records missing `audio_file` or `snapshot_file`. Older audio stored outside the directory implied by `audio_authorized` also fails. The snapshot-column migration adds columns without backfilling paths. Malformed or unsupported WAVs can fail masking. Oversized reads return 413, and normal retention cleanup can leave a historical row without its media file. See `securelinkdb/incident_media.py:41–76`, `securelinkdb/server.py:1017–1029,2818–2839`, and `securelinkdb/incident_store.py:86–91`.
