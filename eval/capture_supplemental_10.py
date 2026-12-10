#!/usr/bin/env python3
"""Lightweight interactive USB WAV capture tool for the 10 supplemental clips (S-01..S-10).

Connects directly to the XIAO ESP32S3 Sense over USB serial using LiveUSBCaptureController
without importing server.py, Faster-Whisper, or TagalogBERT so startup is sub-second.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
SECURELINKDB_DIR = REPO_ROOT / "securelinkdb"
for _p in (str(REPO_ROOT), str(SECURELINKDB_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval.run_live_audio_benchmark import (  # noqa: E402
    LiveUSBCaptureController,
    default_poll_key,
    save_pcm16_wav,
)

DEFAULT_SCRIPT_PATH = REPO_ROOT / "eval" / "supplemental_stage2_clips" / "supplemental_10_script.json"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "eval" / "supplemental_stage2_clips"
DEFAULT_CREDENTIALS_PATH = SECURELINKDB_DIR / "device_credentials.json"


def _verify_usb_credential_from_file(
    device_id: str,
    mac: Optional[str] = None,
    credentials_path: Path = DEFAULT_CREDENTIALS_PATH,
) -> Tuple[bool, Optional[str]]:
    """Verify USB badge ID/MAC against device_credentials.json without importing server.py."""
    if not credentials_path.is_file():
        return False, "CREDENTIALS_FILE_MISSING"
    try:
        creds = json.loads(credentials_path.read_text(encoding="utf-8"))
    except Exception:
        return False, "CREDENTIALS_READ_ERROR"
    if not isinstance(creds, dict) or device_id not in creds:
        return False, "UNREGISTERED_DEVICE"
    dev_entry = creds[device_id] or {}
    cred_mac = str(dev_entry.get("mac") or "").strip().upper()
    if cred_mac and mac:
        clean_cred = cred_mac.replace(":", "").replace("-", "")
        clean_mac = str(mac).strip().upper().replace(":", "").replace("-", "")
        if clean_cred != clean_mac:
            return False, "MAC_MISMATCH"
    return True, None


def compute_pcm_health(pcm_bytes: bytes) -> Dict[str, Any]:
    """Return duration_s, raw_rms, and raw_peak for 16 kHz mono PCM16 bytes."""
    aligned_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if aligned_len < 2:
        return {"duration_s": 0.0, "raw_rms": 0.0, "raw_peak": 0.0}
    arr = np.frombuffer(pcm_bytes[:aligned_len], dtype=np.int16).astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(arr**2))) if arr.size else 0.0
    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    return {
        "duration_s": round(aligned_len / 32000.0, 2),
        "raw_rms": round(rms, 4),
        "raw_peak": round(peak, 4),
    }


def load_supplemental_script(script_path: Path) -> List[Dict[str, Any]]:
    data = json.loads(script_path.read_text(encoding="utf-8"))
    clips = data.get("clips")
    if not isinstance(clips, list) or not clips:
        raise ValueError(f"Script {script_path} contains no 'clips' array.")
    return clips


def run_capture_session(
    *,
    clips: List[Dict[str, Any]],
    output_dir: Path,
    capture_controller: Any,
    capture_timeout_s: float = 20.0,
    start_at: Optional[str] = None,
    resume: bool = False,
    input_fn: Callable[[str], str] = input,
    poll_key_fn: Optional[Callable[[], Optional[str]]] = default_poll_key,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> List[str]:
    """Interactively capture S-01..S-10 over USB and save 16 kHz mono PCM16 WAV files."""
    output_dir.mkdir(parents=True, exist_ok=True)
    started = start_at is None
    total = len(clips)

    for idx, clip in enumerate(clips, start=1):
        clip_id = str(clip["clip_id"])
        filename = str(clip["filename"])
        transcript_ref = str(clip["transcript_ref"])
        expected_level = str(clip["expected_level"])
        is_banter = bool(clip.get("is_banter", False))
        has_custom_slang = bool(clip.get("has_custom_slang", False))
        delivery_tone = str(clip.get("delivery_tone") or "Natural")
        wav_path = output_dir / filename

        if not started:
            if clip_id == start_at:
                started = True
            else:
                continue

        if resume and wav_path.is_file():
            print(f"[SKIP] {clip_id} ({filename}) already exists (--resume).")
            continue

        print("\n" + "=" * 72)
        print(
            f"[{idx}/{total}] {clip_id} ({filename}) | Expected: {expected_level} | "
            f"is_banter={is_banter} | has_custom_slang={has_custom_slang}"
        )
        print(f"TONE PROMPT : {delivery_tone}")
        print(f"READ ALOUD  : \"{transcript_ref}\"")
        print("=" * 72)

        pre_choice = input_fn(
            "Press Enter to ARM USB capture ([s] skip clip, [q] quit): "
        ).strip().lower()
        if pre_choice == "q":
            break
        if pre_choice == "s":
            print(f"[SKIP] Skipped {clip_id}.")
            continue

        while True:
            capture_controller.arm()
            print(
                f"[ARMED] Speak now for {clip_id} "
                f"(timeout={capture_timeout_s:.0f}s; press [r] if badge VAD missed)..."
            )
            pkt, wait_status = capture_controller.wait_for_capture(
                timeout_s=capture_timeout_s,
                poll_key_fn=poll_key_fn,
                monotonic_fn=monotonic_fn,
            )

            if wait_status == "OPERATOR_RETRY":
                print(f"[RETRY] Re-arming {clip_id}...")
                continue

            if wait_status == "TIMEOUT" or pkt is None:
                choice = input_fn(
                    f"[TIMEOUT] No USB stream arrived in {capture_timeout_s:.0f}s. "
                    "Press Enter/[r] to retry, [s] skip, or [q] quit: "
                ).strip().lower()
                if choice in ("", "r"):
                    continue
                if choice == "q":
                    return _summarize_present_files(clips, output_dir)
                break

            health = compute_pcm_health(pkt.pcm_bytes)
            save_pcm16_wav(pkt.pcm_bytes, wav_path, sample_rate=16000)
            print(
                f"[CAPTURED] {filename} | dur={health['duration_s']:.2f}s | "
                f"rms={health['raw_rms']:.4f} | peak={health['raw_peak']:.4f} | "
                f"usb_complete={pkt.usb_complete} | missing_chunks={pkt.missing_chunks}"
            )
            if health["raw_peak"] < 0.004:
                print("[WARN] Very low peak (< 0.004); consider retaking closer to the mic.")

            post_choice = input_fn(
                "Press Enter to accept, or [r] to retake: "
            ).strip().lower()
            if post_choice == "r":
                continue
            break

    return _summarize_present_files(clips, output_dir)


def _summarize_present_files(clips: Sequence[Dict[str, Any]], output_dir: Path) -> List[str]:
    present: List[str] = []
    missing: List[str] = []
    for clip in clips:
        fn = str(clip["filename"])
        if (output_dir / fn).is_file():
            present.append(fn)
        else:
            missing.append(fn)
    print("\n--- SUPPLEMENTAL CAPTURE STATUS ---")
    print(f"Saved ({len(present)}/{len(clips)}): {', '.join(present) if present else 'None'}")
    if missing:
        print(f"Missing ({len(missing)}): {', '.join(missing)}")
    else:
        print("All 10 supplemental WAV clips (S-01.wav..S-10.wav) are ready!")
    return present


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Interactive USB audio capture for 10 supplemental Stage 2 benchmark clips."
    )
    parser.add_argument("--port", default=None, help="Optional COM port override (e.g. COM5).")
    parser.add_argument("--script", type=Path, default=DEFAULT_SCRIPT_PATH, help="Path to supplemental_10_script.json.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Directory to save S-01..S-10 WAVs.")
    parser.add_argument("--capture-timeout", type=float, default=20.0, help="Seconds to wait per capture attempt.")
    parser.add_argument("--connect-timeout", type=float, default=20.0, help="Seconds to wait for USB badge handshake.")
    parser.add_argument("--start-at", default=None, help="Optional clip_id to start at (e.g. S-06).")
    parser.add_argument("--resume", action="store_true", help="Skip clips that already exist in output-dir.")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    clips = load_supplemental_script(args.script)

    controller = LiveUSBCaptureController(
        port=args.port,
        verify_credential_fn=_verify_usb_credential_from_file,
    )
    try:
        print("[USB] Connecting to XIAO ESP32S3 Sense badge...")
        info = controller.connect(timeout_s=args.connect_timeout)
        print(
            f"[USB] Connected: device_id={info['device_id']} port={info['port']} "
            f"fw={info['fw_version']} vad_state={info['vad_state']} armed={info['vad_armed']}"
        )
        run_capture_session(
            clips=clips,
            output_dir=args.output_dir,
            capture_controller=controller,
            capture_timeout_s=args.capture_timeout,
            start_at=args.start_at,
            resume=args.resume,
        )
        return 0
    finally:
        controller.close()


if __name__ == "__main__":
    raise SystemExit(main())
