#!/usr/bin/env python3
"""
Standalone interactive live-audio benchmark harness for SecureLink V4.

Imports the existing host DSP, Faster-Whisper, TagalogBERT, ContextEngine, and
USBDeviceManager modules read-only from `securelinkdb/` without modifying any
production source file, database, or recording directory.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence
import wave

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
SECURELINKDB_DIR = REPO_ROOT / "securelinkdb"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval.metrics import compute_wer  # noqa: E402


DEFAULT_MANIFEST_PATH = REPO_ROOT / "eval" / "datasets" / "live_audio_20_script.json"
DEFAULT_CAPTURES_DIR = REPO_ROOT / "eval" / "live_audio_captures"
DEFAULT_REPORTS_DIR = REPO_ROOT / "eval" / "reports"


@dataclass
class CapturePacket:
    """Single USB PCM capture returned by the hardware capture controller."""

    device_id: str
    pcm_bytes: bytes
    missing_chunks: int = 0
    duplicate_chunks: int = 0
    audio_chunks_received: int = 0
    usb_complete: bool = True
    captured_at_utc: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


def save_pcm16_wav(pcm_bytes: bytes, filepath: Path, sample_rate: int = 16000) -> str:
    """Save 16 kHz, 16-bit mono PCM bytes to a standard WAV file."""
    filepath.parent.mkdir(parents=True, exist_ok=True)
    aligned_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    payload = pcm_bytes[:aligned_len]
    with wave.open(str(filepath), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(payload)
    return str(filepath)


def _cuda_sync_if_available() -> None:
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.synchronize()
    except Exception:
        pass


def _import_server_module() -> Any:
    """Lazily import `securelinkdb/server.py` with cwd pointed at `securelinkdb/`."""
    if str(SECURELINKDB_DIR) not in sys.path:
        sys.path.insert(0, str(SECURELINKDB_DIR))

    prev_cwd = os.getcwd()
    try:
        os.chdir(str(SECURELINKDB_DIR))
        import server  # type: ignore

        return server
    finally:
        os.chdir(prev_cwd)


def _import_usb_manager_cls() -> Any:
    if str(SECURELINKDB_DIR) not in sys.path:
        sys.path.insert(0, str(SECURELINKDB_DIR))
    from usb_manager import USBDeviceManager  # type: ignore

    return USBDeviceManager


class ProductionPipelineRunner:
    """Runs production DSP -> Faster-Whisper -> fresh ContextEngine read-only."""

    def __init__(self, server_module: Optional[Any] = None) -> None:
        self._server = server_module or _import_server_module()
        self._warmed_up = False

    def get_metadata(self) -> Dict[str, Any]:
        gpu_name = "cpu"
        try:
            import torch

            if torch.cuda.is_available():
                gpu_name = torch.cuda.get_device_name(0)
        except Exception:
            pass
        return {
            "whisper_model": getattr(self._server, "WHISPER_MODEL_NAME", "unknown"),
            "whisper_device": getattr(self._server, "WHISPER_DEVICE", "unknown"),
            "whisper_compute_type": getattr(self._server, "WHISPER_COMPUTE_TYPE", "unknown"),
            "enable_nsnet2": bool(getattr(self._server, "ENABLE_NSNET2", False)),
            "gpu_name": gpu_name,
        }

    def verify_usb_credential(self, device_id: str, mac: Optional[str] = None) -> tuple:
        return self._server._verify_usb_credential(device_id, mac)

    def warmup(self) -> None:
        if self._warmed_up:
            return
        # 0.6s low-level synthetic signal warms Faster-Whisper + TagalogBERT CUDA kernels
        # without leaving state in any trial's ContextEngine.
        t = np.arange(9600, dtype=np.float32) / 16000.0
        warm_wave = (np.sin(2.0 * np.pi * 220.0 * t) * 4000.0).astype(np.int16).tobytes()
        try:
            self.evaluate_pcm(warm_wave, trial_id="WARMUP", distance="warmup")
        except Exception:
            pass
        self._warmed_up = True

    def _new_context_engine(self) -> Any:
        ce = self._server.ContextEngine(escalation_window_seconds=600.0)
        ce.bert_model = self._server.bert_model
        ce.tokenizer = self._server.tokenizer
        return ce

    def evaluate_pcm(self, pcm_bytes: bytes, *, trial_id: str, distance: str) -> Dict[str, Any]:
        aligned_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
        pcm_aligned = pcm_bytes[:aligned_len]
        audio_int16 = np.frombuffer(pcm_aligned, dtype=np.int16) if aligned_len >= 2 else np.array([], dtype=np.int16)
        if audio_int16.size > 0:
            audio_f = audio_int16.astype(np.float32) / 32768.0
            audio_peak = float(np.max(np.abs(audio_f)))
            audio_rms = float(np.sqrt(np.mean(audio_f ** 2)))
        else:
            audio_peak = 0.0
            audio_rms = 0.0

        t_asr_start: Optional[float] = None
        whisper_model = getattr(self._server, "whisper_model", None)
        orig_transcribe = getattr(whisper_model, "transcribe", None) if whisper_model is not None else None

        _cuda_sync_if_available()
        t_start = time.perf_counter()

        if orig_transcribe is not None:

            def _timed_transcribe(*args: Any, **kwargs: Any) -> Any:
                nonlocal t_asr_start
                _cuda_sync_if_available()
                if t_asr_start is None:
                    t_asr_start = time.perf_counter()
                return orig_transcribe(*args, **kwargs)

            whisper_model.transcribe = _timed_transcribe

        try:
            result, _clean_pcm = self._server.process_audio_buffer(pcm_aligned, source="USB")
        finally:
            if orig_transcribe is not None and whisper_model is not None:
                whisper_model.transcribe = orig_transcribe

        _cuda_sync_if_available()
        t_after_asr = time.perf_counter()

        if t_asr_start is None:
            dsp_ms = (t_after_asr - t_start) * 1000.0
            asr_ms = 0.0
        else:
            dsp_ms = (t_asr_start - t_start) * 1000.0
            asr_ms = (t_after_asr - t_asr_start) * 1000.0

        status_enum = getattr(result, "status", None)
        asr_status = status_enum.value if hasattr(status_enum, "value") else str(status_enum)
        transcript = str(getattr(result, "transcript", "") or "").strip()
        asr_reason = str(getattr(result, "reason", "") or "")

        TranscriptionStatus = self._server.TranscriptionStatus
        predicted_level = "NORMAL"
        predicted_score = 0.0
        context_ms = 0.0

        if (
            status_enum in (TranscriptionStatus.TRANSCRIBED, TranscriptionStatus.UNCERTAIN_TRANSCRIPTION)
            and transcript
        ):
            ce = self._new_context_engine()
            _cuda_sync_if_available()
            t_ctx_start = time.perf_counter()
            eval_result = ce.evaluate(
                transcript,
                device_id=f"LIVE-{distance}-{trial_id}",
                transcription_result=result,
            )
            _cuda_sync_if_available()
            context_ms = (time.perf_counter() - t_ctx_start) * 1000.0

            raw_score = float(eval_result[0])
            category = str(eval_result[1])
            assessment = eval_result if hasattr(eval_result, "level") else None
            raw_level = str(getattr(assessment, "level", "NORMAL") or "NORMAL")

            if status_enum == TranscriptionStatus.UNCERTAIN_TRANSCRIPTION:
                norm_transcript = self._server._normalize_transcript_for_analysis(transcript)
                has_risk, _reasons = self._server._has_uncertain_secondary_risk(
                    normalized_transcript=norm_transcript,
                    score=raw_score,
                    category=category,
                    assessment=assessment,
                    audio_rms=audio_rms,
                    audio_peak=audio_peak,
                    audio_quality=getattr(result, "audio_quality", None),
                )
                if not has_risk and category == "Conversational" and raw_score < 2.0:
                    predicted_level = "NORMAL"
                    predicted_score = round(raw_score, 2)
                elif has_risk:
                    predicted_score = round(min(max(raw_score, 2.0), 6.5), 1)
                    predicted_level = "WARNING" if raw_level == "NORMAL" else ("THREAT" if raw_level == "DANGER" else raw_level)
                else:
                    predicted_score = round(raw_score, 2)
                    predicted_level = raw_level
            else:
                predicted_score = round(raw_score, 2)
                predicted_level = raw_level

        dsp_ms = round(max(0.0, dsp_ms), 3)
        asr_ms = round(max(0.0, asr_ms), 3)
        context_ms = round(max(0.0, context_ms), 3)
        total_ms = round(dsp_ms + asr_ms + context_ms, 3)

        return {
            "asr_status": asr_status,
            "asr_transcript": transcript,
            "asr_reason": asr_reason,
            "predicted_level": predicted_level,
            "predicted_score": predicted_score,
            "dsp_ms": dsp_ms,
            "asr_ms": asr_ms,
            "context_ms": context_ms,
            "total_ms": total_ms,
        }


class LiveUSBCaptureController:
    """Standalone USB serial coordinator wrapping USBDeviceManager read-only."""

    def __init__(
        self,
        *,
        port: Optional[str] = None,
        verify_credential_fn: Optional[Callable[..., Any]] = None,
        usb_manager_cls: Optional[Any] = None,
    ) -> None:
        self._port_override = port
        cls = usb_manager_cls or _import_usb_manager_cls()
        self._usb = cls(
            on_audio_complete=self._on_audio_complete,
            verify_credential_fn=verify_credential_fn,
        )
        self._state_lock = threading.Lock()
        self._armed = False
        self._capture_event = threading.Event()
        self._captured_packet: Optional[CapturePacket] = None
        self._baseline_missing = 0
        self._baseline_duplicate = 0
        self._baseline_chunks = 0

    def connect(self, timeout_s: float = 20.0) -> Dict[str, Any]:
        if self._port_override:
            ok, msg = self._usb.connect(self._port_override)
            if not ok:
                raise RuntimeError(f"Failed to open USB port '{self._port_override}': {msg}")
        else:
            self._usb.start()

        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self._usb.is_authenticated and self._usb.device_id:
                status = self._usb.get_status()
                return {
                    "device_id": self._usb.device_id,
                    "port": self._usb.current_port_name,
                    "fw_version": self._usb.fw_version,
                    "vad_state": status.get("vad_state"),
                    "vad_armed": bool(status.get("vad_armed", False)),
                }
            time.sleep(0.1)

        raise TimeoutError(
            f"Timed out after {timeout_s:.1f}s waiting for SecureLink USB badge authentication "
            f"(state={self._usb.connection_state}, last_error={self._usb.last_error})."
        )

    def close(self) -> None:
        try:
            self._usb.stop()
        except Exception:
            pass

    def _on_audio_complete(self, device_id: str, pcm_bytes: bytes) -> None:
        with self._state_lock:
            if not self._armed:
                dur = len(pcm_bytes) / 32000.0
                print(
                    f"\n[USB] Ignored unarmed stray audio stream from {device_id} ({dur:.2f}s)."
                )
                return

            missing_delta = max(0, int(self._usb.missing_chunks) - self._baseline_missing)
            duplicate_delta = max(0, int(self._usb.duplicate_chunks) - self._baseline_duplicate)
            chunks_delta = max(0, int(self._usb.audio_chunks_received) - self._baseline_chunks)
            usb_complete = (len(pcm_bytes) >= 3200) and (missing_delta == 0)

            self._captured_packet = CapturePacket(
                device_id=device_id,
                pcm_bytes=bytes(pcm_bytes),
                missing_chunks=missing_delta,
                duplicate_chunks=duplicate_delta,
                audio_chunks_received=chunks_delta,
                usb_complete=usb_complete,
            )
            self._armed = False
            self._capture_event.set()

    def arm(self) -> None:
        with self._state_lock:
            self._capture_event.clear()
            self._captured_packet = None
            self._baseline_missing = int(getattr(self._usb, "missing_chunks", 0))
            self._baseline_duplicate = int(getattr(self._usb, "duplicate_chunks", 0))
            self._baseline_chunks = int(getattr(self._usb, "audio_chunks_received", 0))
            self._armed = True

    def disarm(self) -> None:
        with self._state_lock:
            self._armed = False

    def wait_for_capture(
        self,
        *,
        timeout_s: float = 20.0,
        poll_key_fn: Optional[Callable[[], Optional[str]]] = None,
        monotonic_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> tuple[Optional[CapturePacket], str]:
        """Wait for the next framed USB stream or an operator `[r]` retry key."""
        deadline = monotonic_fn() + timeout_s
        while monotonic_fn() < deadline:
            if self._capture_event.is_set():
                with self._state_lock:
                    pkt = self._captured_packet
                return pkt, "CAPTURED"

            if poll_key_fn is not None:
                key = poll_key_fn()
                if key is not None and key.lower() == "r":
                    self.disarm()
                    return None, "OPERATOR_RETRY"

            # Wait briefly so background USB threads can deliver without busy-spinning.
            self._capture_event.wait(timeout=0.05)
            if self._capture_event.is_set():
                with self._state_lock:
                    pkt = self._captured_packet
                return pkt, "CAPTURED"
            if poll_key_fn is None:
                sleep_fn(0.01)

        self.disarm()
        return None, "TIMEOUT"


def default_poll_key() -> Optional[str]:
    """Non-blocking single-key poll for Windows console TTYs."""
    if not sys.stdin or not sys.stdin.isatty():
        return None
    try:
        import msvcrt

        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            return ch
    except Exception:
        return None
    return None


def load_manifest(manifest_path: Path) -> List[Dict[str, str]]:
    with open(manifest_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    trials = data.get("trials")
    if not isinstance(trials, list) or not trials:
        raise ValueError(f"Manifest {manifest_path} contains no 'trials' array.")
    return trials


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    os.replace(str(tmp_path), str(path))


def compute_vad_capture_stats(
    trials: Sequence[Dict[str, Any]],
    total_planned: int,
) -> Dict[str, Any]:
    trials_recorded = len(trials)
    usb_complete_count = sum(1 for t in trials if bool(t.get("usb_complete")))
    first_attempt_captures = sum(
        1
        for t in trials
        if bool(t.get("usb_complete")) and int(t.get("missed_vad_attempts", 0)) == 0
    )
    missed_vad_total = sum(int(t.get("missed_vad_attempts", 0)) for t in trials)
    total_attempts = sum(int(t.get("attempt_count", 1)) for t in trials)
    return {
        "total_trials_planned": total_planned,
        "trials_recorded": trials_recorded,
        "usb_complete_count": usb_complete_count,
        "usb_completion_rate": round(usb_complete_count / trials_recorded, 4) if trials_recorded else None,
        "first_attempt_captures": first_attempt_captures,
        "first_attempt_capture_rate": round(first_attempt_captures / trials_recorded, 4) if trials_recorded else None,
        "missed_vad_attempts_total": missed_vad_total,
        "total_attempts": total_attempts,
    }


def _relative_or_str(path: Path) -> str:
    try:
        return path.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def run_interactive_session(
    *,
    distance: str,
    noise_condition: str,
    manifest_trials: List[Dict[str, str]],
    capture_controller: Any,
    pipeline_runner: Any,
    captures_dir: Path = DEFAULT_CAPTURES_DIR,
    reports_dir: Path = DEFAULT_REPORTS_DIR,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    capture_timeout_s: float = 20.0,
    start_at: Optional[str] = None,
    resume: bool = False,
    input_fn: Callable[[str], str] = input,
    poll_key_fn: Optional[Callable[[], Optional[str]]] = default_poll_key,
    monotonic_fn: Callable[[], float] = time.monotonic,
) -> Dict[str, Any]:
    """Run the 20-utterance interactive prompt, capture, inference, and JSON log loop."""
    report_path = reports_dir / f"live_audio_{distance}.json"
    distance_capture_dir = captures_dir / distance
    distance_capture_dir.mkdir(parents=True, exist_ok=True)

    existing_records: Dict[str, Dict[str, Any]] = {}
    if resume and report_path.exists():
        with open(report_path, "r", encoding="utf-8") as f:
            prev = json.load(f)
        for item in prev.get("trials", []):
            tid = item.get("trial_id")
            if tid:
                existing_records[str(tid)] = item

    ordered_ids = [str(t["trial_id"]) for t in manifest_trials]
    started = start_at is None
    records_by_id: Dict[str, Dict[str, Any]] = dict(existing_records)

    meta = pipeline_runner.get_metadata() if hasattr(pipeline_runner, "get_metadata") else {}

    def _build_report_payload() -> Dict[str, Any]:
        ordered_trials = [records_by_id[tid] for tid in ordered_ids if tid in records_by_id]
        return {
            "schema_version": "1.0.0",
            "distance": distance,
            "noise_condition": noise_condition,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "manifest_path": _relative_or_str(manifest_path),
            "pipeline_metadata": meta,
            "vad_capture_stats": compute_vad_capture_stats(ordered_trials, len(manifest_trials)),
            "trials": ordered_trials,
        }

    total_trials = len(manifest_trials)
    quit_requested = False

    for idx, trial in enumerate(manifest_trials, start=1):
        trial_id = str(trial["trial_id"])
        language = str(trial["language"])
        reference_text = str(trial["reference_text"])
        expected_level = str(trial["expected_level"])

        if not started:
            if trial_id == start_at:
                started = True
            else:
                continue

        if resume and trial_id in records_by_id:
            print(f"[SKIP] {trial_id} already recorded (--resume).")
            continue

        print("\n" + "=" * 72)
        print(f"[{idx}/{total_trials}] Trial {trial_id} | Language: {language} | Expected: {expected_level}")
        print(f"READ ALOUD: \"{reference_text}\"")
        print("=" * 72)

        pre_choice = input_fn(
            "Press Enter to ARM USB capture ([s] record as missed/uncaptured, [q] save & quit): "
        ).strip().lower()

        if pre_choice == "q":
            quit_requested = True
            break

        missed_vad_attempts = 0
        attempt_history: List[Dict[str, Any]] = []
        recorded_entry: Optional[Dict[str, Any]] = None

        if pre_choice == "s":
            attempt_history.append(
                {
                    "attempt": 1,
                    "outcome": "SKIPPED_BEFORE_ARM",
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                }
            )
            recorded_entry = {
                "trial_id": trial_id,
                "language": language,
                "distance": distance,
                "noise_condition": noise_condition,
                "usb_complete": False,
                "audio_duration_s": 0.0,
                "asr_status": "NO_SPEECH",
                "asr_reason": "Operator marked skipped before arming",
                "reference_text": reference_text,
                "asr_transcript": "",
                "wer": compute_wer(reference_text, ""),
                "expected_level": expected_level,
                "predicted_level": "NORMAL",
                "predicted_score": 0.0,
                "dsp_ms": 0.0,
                "asr_ms": 0.0,
                "context_ms": 0.0,
                "total_ms": 0.0,
                "missed_vad_attempts": 0,
                "attempt_count": 1,
                "missing_chunks": 0,
                "duplicate_chunks": 0,
                "audio_chunks_received": 0,
                "wav_path": None,
                "attempt_history": attempt_history,
            }
        else:
            attempt_num = 0
            while True:
                attempt_num += 1
                capture_controller.arm()
                print(
                    f"[ARMED] Attempt #{attempt_num} for {trial_id} — speak now "
                    f"(timeout={capture_timeout_s:.0f}s; press [r] if badge VAD missed)..."
                )
                pkt, wait_status = capture_controller.wait_for_capture(
                    timeout_s=capture_timeout_s,
                    poll_key_fn=poll_key_fn,
                    monotonic_fn=monotonic_fn,
                )

                if wait_status == "OPERATOR_RETRY":
                    missed_vad_attempts += 1
                    attempt_history.append(
                        {
                            "attempt": attempt_num,
                            "outcome": "MISSED_VAD_OPERATOR_RETRY",
                            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                    print(
                        f"[RETRY] Logged missed VAD attempt #{missed_vad_attempts} for {trial_id}. Re-arming..."
                    )
                    continue

                if wait_status == "TIMEOUT" or pkt is None:
                    missed_vad_attempts += 1
                    attempt_history.append(
                        {
                            "attempt": attempt_num,
                            "outcome": "TIMEOUT_NO_STREAM",
                            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                    timeout_choice = input_fn(
                        f"[TIMEOUT] No USB stream arrived in {capture_timeout_s:.0f}s. "
                        "Press [r] to retry, [s] record as uncaptured, or [q] quit: "
                    ).strip().lower()
                    if timeout_choice in ("", "r"):
                        print(f"[RETRY] Re-arming {trial_id} (missed VAD attempts: {missed_vad_attempts})...")
                        continue
                    if timeout_choice == "q":
                        quit_requested = True
                        break

                    recorded_entry = {
                        "trial_id": trial_id,
                        "language": language,
                        "distance": distance,
                        "noise_condition": noise_condition,
                        "usb_complete": False,
                        "audio_duration_s": 0.0,
                        "asr_status": "NO_SPEECH",
                        "asr_reason": f"USB capture timeout after {attempt_num} attempt(s)",
                        "reference_text": reference_text,
                        "asr_transcript": "",
                        "wer": compute_wer(reference_text, ""),
                        "expected_level": expected_level,
                        "predicted_level": "NORMAL",
                        "predicted_score": 0.0,
                        "dsp_ms": 0.0,
                        "asr_ms": 0.0,
                        "context_ms": 0.0,
                        "total_ms": 0.0,
                        "missed_vad_attempts": missed_vad_attempts,
                        "attempt_count": attempt_num,
                        "missing_chunks": 0,
                        "duplicate_chunks": 0,
                        "audio_chunks_received": 0,
                        "wav_path": None,
                        "attempt_history": attempt_history,
                    }
                    break

                # Captured a USB PCM stream: save WAV immediately (even NORMAL or ASR-rejected).
                wav_path = distance_capture_dir / f"{trial_id}.wav"
                save_pcm16_wav(pkt.pcm_bytes, wav_path)
                duration_s = round(len(pkt.pcm_bytes) / 32000.0, 3)

                eval_out = pipeline_runner.evaluate_pcm(
                    pkt.pcm_bytes, trial_id=trial_id, distance=distance
                )
                asr_transcript = str(eval_out.get("asr_transcript", "") or "")
                wer = compute_wer(reference_text, asr_transcript)

                attempt_history.append(
                    {
                        "attempt": attempt_num,
                        "outcome": "CAPTURED",
                        "usb_complete": pkt.usb_complete,
                        "missing_chunks": pkt.missing_chunks,
                        "audio_duration_s": duration_s,
                        "asr_status": eval_out.get("asr_status"),
                        "timestamp_utc": pkt.captured_at_utc,
                    }
                )

                print(
                    f"[RESULT] {trial_id} | usb_complete={pkt.usb_complete} (missing={pkt.missing_chunks}) "
                    f"| dur={duration_s:.2f}s | status={eval_out.get('asr_status')}"
                )
                print(
                    f"         transcript=\"{asr_transcript}\" | WER={wer} "
                    f"| pred={eval_out.get('predicted_level')} ({eval_out.get('predicted_score')}) "
                    f"[exp={expected_level}] | total={eval_out.get('total_ms')}ms"
                )

                post_choice = input_fn(
                    "Press Enter to accept capture, or [r] to mark clipped/missed VAD & retry: "
                ).strip().lower()

                if post_choice == "r":
                    missed_vad_attempts += 1
                    attempt_history[-1]["outcome"] = "REJECTED_BY_OPERATOR_FOR_RETRY"
                    print(
                        f"[RETRY] Logged attempt #{attempt_num} as missed/clipped VAD (total missed={missed_vad_attempts}). Re-arming..."
                    )
                    continue

                recorded_entry = {
                    "trial_id": trial_id,
                    "language": language,
                    "distance": distance,
                    "noise_condition": noise_condition,
                    "usb_complete": bool(pkt.usb_complete),
                    "audio_duration_s": duration_s,
                    "asr_status": eval_out["asr_status"],
                    "asr_reason": eval_out.get("asr_reason", ""),
                    "reference_text": reference_text,
                    "asr_transcript": asr_transcript,
                    "wer": wer,
                    "expected_level": expected_level,
                    "predicted_level": eval_out["predicted_level"],
                    "predicted_score": float(eval_out["predicted_score"]),
                    "dsp_ms": float(eval_out["dsp_ms"]),
                    "asr_ms": float(eval_out["asr_ms"]),
                    "context_ms": float(eval_out["context_ms"]),
                    "total_ms": float(eval_out["total_ms"]),
                    "missed_vad_attempts": missed_vad_attempts,
                    "attempt_count": attempt_num,
                    "missing_chunks": pkt.missing_chunks,
                    "duplicate_chunks": pkt.duplicate_chunks,
                    "audio_chunks_received": pkt.audio_chunks_received,
                    "wav_path": _relative_or_str(wav_path),
                    "attempt_history": attempt_history,
                }
                break

        if recorded_entry is not None:
            records_by_id[trial_id] = recorded_entry
            _atomic_write_json(report_path, _build_report_payload())
            print(f"[SAVED] Updated {report_path}")

        if quit_requested:
            break

    final_payload = _build_report_payload()
    _atomic_write_json(report_path, final_payload)
    print(f"\n[DONE] Saved live-audio benchmark results to {report_path}")
    return final_payload


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Interactive live-audio USB benchmark harness for SecureLink V4."
    )
    parser.add_argument(
        "--distance",
        required=True,
        help="Microphone-to-speaker distance label (e.g., 0.3m, 1.0m, 1.8m).",
    )
    parser.add_argument(
        "--noise",
        required=True,
        help="Ambient noise condition label (e.g., fan_on, quiet).",
    )
    parser.add_argument(
        "--port",
        default=None,
        help="Optional COM port override (e.g., COM5). Auto-scans ESP32-S3 if omitted.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Path to the 20-utterance live-audio manifest JSON.",
    )
    parser.add_argument(
        "--captures-dir",
        type=Path,
        default=DEFAULT_CAPTURES_DIR,
        help="Root directory to save captured 16 kHz mono WAV files.",
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=DEFAULT_REPORTS_DIR,
        help="Output directory for live_audio_<distance>.json reports.",
    )
    parser.add_argument(
        "--capture-timeout",
        type=float,
        default=20.0,
        help="Seconds to wait for a framed USB audio stream per armed attempt.",
    )
    parser.add_argument(
        "--connect-timeout",
        type=float,
        default=20.0,
        help="Seconds to wait for USB badge handshake/authentication.",
    )
    parser.add_argument(
        "--start-at",
        default=None,
        help="Optional trial_id to start from (e.g., T-05).",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Load existing live_audio_<distance>.json and skip already recorded trials.",
    )
    parser.add_argument(
        "--allow-unregistered-pin",
        action="store_true",
        help="Allow USB handshake even if the connected pin is absent from device_credentials.json.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    manifest_trials = load_manifest(args.manifest)

    print("[INIT] Loading production host pipeline (DSP, Faster-Whisper, TagalogBERT, ContextEngine)...")
    pipeline = ProductionPipelineRunner()
    print("[INIT] Warming up CUDA inference kernels...")
    pipeline.warmup()

    verify_fn = (
        (lambda _dev_id, _mac=None: (True, None))
        if args.allow_unregistered_pin
        else pipeline.verify_usb_credential
    )
    usb_ctrl = LiveUSBCaptureController(
        port=args.port,
        verify_credential_fn=verify_fn,
    )

    try:
        print(f"[USB] Waiting for SecureLink badge over USB (timeout={args.connect_timeout:.0f}s)...")
        conn = usb_ctrl.connect(timeout_s=args.connect_timeout)
        print(
            f"[USB] Authenticated {conn['device_id']} on {conn['port']} "
            f"(fw={conn['fw_version']}, vad_state={conn['vad_state']}, vad_armed={conn['vad_armed']})."
        )
        run_interactive_session(
            distance=args.distance,
            noise_condition=args.noise,
            manifest_trials=manifest_trials,
            capture_controller=usb_ctrl,
            pipeline_runner=pipeline,
            captures_dir=args.captures_dir,
            reports_dir=args.reports_dir,
            manifest_path=args.manifest,
            capture_timeout_s=args.capture_timeout,
            start_at=args.start_at,
            resume=args.resume,
        )
    finally:
        usb_ctrl.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
