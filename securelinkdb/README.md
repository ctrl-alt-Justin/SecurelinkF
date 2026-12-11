# SecureLink Dashboard & Mobile Companion

SecureLink is an AI-powered campus safety and threat-detection platform designed for Philippine educational institutions. It pairs wearable smart pins (XIAO ESP32-S3 Sense) with a central system inference server (Faster-Whisper + NSNet2 + fine-tuned TagalogBERT) and mobile companion applications.

## Key Capabilities (Phase 4)

- **QR & 8-Digit Mobile Companion Pairing:**
  - One-click pairing modal on dashboard with 90-second single-use pairing codes.
  - Camera QR scanner in mobile app with instant session negotiation.
  - Mandatory administrator approval gate with assigned roles (`Responder`, `Investigator`, `Viewer`, `Admin`).
  - Cryptographic 32-byte authorization tokens stored securely via `flutter_secure_storage`.
  - Device revocation with immediate WebSocket disconnect.
- **Automated Cloudflare Quick Tunnel:**
  - Zero-domain, zero-account remote access via dynamic `trycloudflare.com` tunnels.
  - Automated process management, health validation, and exponential backoff self-healing.
  - Purged all hardcoded fallback URLs.
- **Local-First Cross-Network Synchronization:**
  - Prioritizes fast local Wi-Fi when on campus.
  - Automatically fails over to active Cloudflare Quick Tunnel when on cellular/remote networks.
  - Background 15-second watchdog seamlessly switches back to local Wi-Fi without re-pairing.
- **BLE Smart Pin Onboarding:**
  - ESP32-S3 BLE GATT provisioning without physical buttons.
  - Redacted credential logging and `WiFiClientSecure` HTTPS support.

## Project Structure

- `server.py`: FastAPI server handling ASR, TagalogBERT classification, WebSocket channels (`/ui`, `/mobile`, `/`), and REST APIs.
- `tunnel_manager.py`: Cloudflare Quick Tunnel process manager.
- `mobile_pairing.py`: Mobile companion pairing session, hashing, and rate limiting manager.
- `lib/main.dart`: Central System Flutter Desktop Dashboard.
- `lib/main_mobile.dart`: Mobile Companion Flutter Application entrypoint.
- `lib/mobile/`: Mobile Companion application codebase and widgets.
- `esp32code.txt`: XIAO ESP32-S3 firmware with microphone capture, VAD, BLE, and camera streaming.
- `changes/`: Phase-by-phase implementation and architectural records.

## Transcript review and training

Open **Incidents & Evidence**, select an incident, and choose **Mark training word**. Select the word in the transcript and enter the corrected form, or type a missing word. Use **Add training word** when speech produced no incident. An optional de-identified, labeled sentence goes into the context classifier's training set. Only include material approved for that use.

The default classifier corpus includes 765 samples. The 48 added examples are synthetic and await independent label review. The structural audit found 236 exact normalized matches in the 300-case development evaluation set and none in either repository held-out split checked. Report development scores separately from held-out scores. The 60-case school set still needs human validation before using it as independent accuracy evidence.

A one-epoch trial reached 0.739 macro F1 on its 153-sample internal validation split. On the provisional 60-case school set, the trial missed 19 of 24 serious threats and the current checkpoint missed 6. The trial was rejected for deployment.

From the repository root, run the structural audit and a dry-run training split:

```powershell
python -m eval.validate_training_dataset securelinkdb/dataset_v4_train.csv --dev eval/datasets/v4_dev_300.json --held-out eval/datasets/v4_school_held_out_review_final.json --held-out eval/datasets/held_out_sample.json
cd securelinkdb
python train.py --dry-run --feedback-db incidents.db
```

Use a separate `--output-dir` and `--checkpoint-dir` for a trial training run. Approved feedback enters the training split only. To test approved vocabulary as Faster-Whisper hints, set `SECURELINK_USE_REVIEWED_HOTWORDS=1` on the test backend. Compare word error rate and threat false positives with and without hints before deploying.

## Evidence privacy and investigation access

The default incident view serves silent recordings with their original duration and fully masked snapshots. This also applies to legacy files viewed through the current backend. Restrict Windows filesystem and backup access to `recordings/`, `recordings_review/`, and the incident database. Authorized originals are retained in those folders under the existing retention settings. Production deployment also needs an approved retention period, privacy notices, and review of local access and external processing.

Set a high-entropy `SECURELINK_EVIDENCE_AUTHORITY_KEY` in the backend process environment. The designated authority can open **Investigation access** from the local dashboard, enter the key and a case reference, then play the original or view the original snapshot. Access is logged in `evidence_access_log` with the UTC time, incident ID, action and case reference. The authority key is shared by the designated role. Keep it in the deployment secret store and restrict backend host accounts.

For approved cloud comparison, set `SECURELINK_CLOUD_REVIEW=1` and configure `OPENAI_API_KEY` in the backend environment. The authority must approve each upload in the dialog. The comparison sends the original WAV to `gpt-transcribe` and its returned transcript to `gpt-5.4-mini`. Results appear beside the local transcript for review. Automatic incident scoring continues to use local inference.

## Prototype indicators

Wire a latching mute switch between D1 (GPIO 2) and GND, and an external LED from D3 (GPIO 4) through a 330 Ω resistor to GND, observing the LED polarity. The switch takes precedence over the dashboard's unmute command. Physical mute stays off in firmware builds for boards without a separate switch; enable ENABLE_PHYSICAL_MUTE_SWITCH=1 only for a wired test unit. Before sign-off, close the switch during a staged clip, verify the partial stream is discarded and an app unmute stays muted, then reconnect and confirm that the switch still wins. The LED repeats every four seconds with one flash at 0–20%, two at 21–50%, and three above 50%. An unavailable battery reading leaves it off. Battery measurement uses the existing divider on D0 (GPIO 1).

## Local USB Audio Diagnostics

For local USB audio diagnostics, stop the current backend and run these commands from `securelinkdb/` in PowerShell:

```powershell
$env:SECURELINK_USB_AUDIO_DIAGNOSTICS = '1'
python server.py
```

Start the dashboard after the backend is ready. To disable capture, stop the backend, run `Remove-Item Env:SECURELINK_USB_AUDIO_DIAGNOSTICS -ErrorAction SilentlyContinue`, then restart the backend. The variable is read at startup and capture is off by default.

The diagnostic captures up to five completed USB utterances of up to 16 seconds each per backend run. Each capture has one numbered folder under `.usb_audio_diagnostics/<session-id>/`. This private, Git-ignored directory is outside the HTTP media routes. Captures include the PIN's exact PCM16 WAV, the post-denoise/pre-gain array, and the exact pre-VAD Faster-Whisper input array. The two NumPy `.npy` files preserve the original floating-point samples. The pre-gain file represents the output of whichever denoising path actually ran. Short or electrically silent utterances can stop before denoising. An unavailable Whisper model can stop before the final input stage. `metrics.json` identifies missing stages.

Metrics are written by a background worker. They use the same unpadded VAD windows detected on the PIN signal for each stage with the same sample count. The speech-to-background figure is an estimate from windowed RMS. It is unavailable when there is insufficient speech or background, unreliable separation, or no common timeline. The report distinguishes PIN PCM16 rails, pre-gain nominal full scale, and samples changed by the desktop limiter. It does not contain transcripts.

To clear the captures, stop the backend, open `securelinkdb/` in File Explorer, and delete only the `.usb_audio_diagnostics` folder. Existing incident WAVs are in the separate `recordings/` folder.

## Automated Testing

Run the full test suite:
```bash
python -m unittest discover -s tests -p "test_*.py"
```
