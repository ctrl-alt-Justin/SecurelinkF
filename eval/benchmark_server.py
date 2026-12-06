#!/usr/bin/env python3
"""
Lightweight local FastAPI bridge for the standalone SecureLink live-audio benchmark UI.

Runs on http://127.0.0.1:8099 with CORS enabled, importing USBDeviceManager,
host DSP, Faster-Whisper, TagalogBERT, and ContextEngine read-only from
`securelinkdb/` without altering any production file, database, or recordings dir.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import inspect
import json
import logging
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, TextIO

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from eval import summarize_live_audio  # noqa: E402
from eval.metrics import compute_wer  # noqa: E402
from eval.run_live_audio_benchmark import (  # noqa: E402
    DEFAULT_CAPTURES_DIR,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_REPORTS_DIR,
    CapturePacket,
    ProductionPipelineRunner,
    _atomic_write_json,
    _import_usb_manager_cls,
    _relative_or_str,
    compute_vad_capture_stats,
    load_manifest,
    save_pcm16_wav,
)


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8099
DEFAULT_USB_LOG_PATH = DEFAULT_REPORTS_DIR / "usb_benchmark.log"

USB_SPAM_PREFIXES = (
    "[USB-SERIAL]",
    "[PING-RAW]",
    "[USB-AUDIO]",
    "[USB-AUTH]",
    "[USB-TX]",
    "[USB-ERR]",
    "[USB-SNAP]",
    "[PIN-FW]",
    "[AUDIO-HEALTH]",
    "[VAD-STATE]",
    "[ASR-ORDINARY]",
    "[WIFI-DEBUG]",
)


class _SelectiveStreamFilter:
    """Routes verbose hardware/audio print() lines into usb_benchmark.log."""

    def __init__(
        self,
        terminal_stream: TextIO,
        log_file: TextIO,
        log_lock: threading.Lock,
    ) -> None:
        self._terminal = terminal_stream
        self._log_file = log_file
        self._lock = log_lock
        self._buf = ""

    def write(self, data: str) -> int:
        if not data:
            return 0
        with self._lock:
            self._buf += data
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                self._dispatch_line(line + "\n")
        return len(data)

    def _dispatch_line(self, line: str) -> None:
        stripped = line.lstrip()
        if any(stripped.startswith(prefix) for prefix in USB_SPAM_PREFIXES):
            self._log_file.write(line)
            self._log_file.flush()
        else:
            self._terminal.write(line)
            self._terminal.flush()

    def flush(self) -> None:
        with self._lock:
            if self._buf:
                self._dispatch_line(self._buf)
                self._buf = ""
            self._terminal.flush()
            self._log_file.flush()

    def isatty(self) -> bool:
        return bool(getattr(self._terminal, "isatty", lambda: False)())

    @property
    def encoding(self) -> str:
        return getattr(self._terminal, "encoding", "utf-8")


class USBLogRedirector:
    """Redirects `securelink.usb` logger + raw USB print() lines to usb_benchmark.log."""

    def __init__(self, log_path: Path = DEFAULT_USB_LOG_PATH) -> None:
        self.log_path = log_path
        self._file: Optional[TextIO] = None
        self._file_handler: Optional[logging.Handler] = None
        self._orig_stdout: Optional[TextIO] = None
        self._orig_stderr: Optional[TextIO] = None
        self._lock = threading.Lock()

    def __enter__(self) -> "USBLogRedirector":
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(self.log_path, "a", encoding="utf-8", buffering=1)
        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr

        sys.stdout = _SelectiveStreamFilter(self._orig_stdout, self._file, self._lock)  # type: ignore[assignment]
        sys.stderr = _SelectiveStreamFilter(self._orig_stderr, self._file, self._lock)  # type: ignore[assignment]
        self.reroute_loggers()
        return self

    def reroute_loggers(self) -> None:
        if self._file is None:
            return
        if self._file_handler is None:
            handler = logging.StreamHandler(self._file)
            handler.setFormatter(
                logging.Formatter("%(asctime)s [%(name)s] %(levelname)s: %(message)s")
            )
            self._file_handler = handler

        usb_logger = logging.getLogger("securelink.usb")
        usb_logger.setLevel(logging.INFO)
        usb_logger.propagate = False
        for existing in list(usb_logger.handlers):
            usb_logger.removeHandler(existing)
        usb_logger.addHandler(self._file_handler)

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if sys.stdout is not None and isinstance(sys.stdout, _SelectiveStreamFilter):
            sys.stdout.flush()
        if sys.stderr is not None and isinstance(sys.stderr, _SelectiveStreamFilter):
            sys.stderr.flush()

        if self._orig_stdout is not None:
            sys.stdout = self._orig_stdout
        if self._orig_stderr is not None:
            sys.stderr = self._orig_stderr

        usb_logger = logging.getLogger("securelink.usb")
        if self._file_handler is not None and self._file_handler in usb_logger.handlers:
            usb_logger.removeHandler(self._file_handler)
        if self._file is not None:
            self._file.close()
            self._file = None


class ConfigRequest(BaseModel):
    distance: str
    noise_condition: str = "fan_on"


class BenchmarkEngine:
    """Thread-safe controller bridging USB capture, ASR/ContextEngine, and JSON/WAV storage."""

    def __init__(
        self,
        *,
        manifest_trials: List[Dict[str, str]],
        pipeline_runner: Optional[Any] = None,
        usb_manager_cls: Optional[Any] = None,
        verify_credential_fn: Optional[Callable[..., Any]] = None,
        port: Optional[str] = None,
        distance: str = "0.3m",
        noise_condition: str = "fan_on",
        captures_dir: Path = DEFAULT_CAPTURES_DIR,
        reports_dir: Path = DEFAULT_REPORTS_DIR,
        manifest_path: Path = DEFAULT_MANIFEST_PATH,
        monotonic_fn: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._manifest_trials = list(manifest_trials)
        self._ordered_ids = [str(t["trial_id"]) for t in self._manifest_trials]
        self._pipeline = pipeline_runner
        self._port_override = port
        self._captures_dir = Path(captures_dir)
        self._reports_dir = Path(reports_dir)
        self._manifest_path = Path(manifest_path)
        self._monotonic = monotonic_fn
        self._sleep = sleep_fn

        self._verify_fn = verify_credential_fn
        self._usb_logger = logging.getLogger("securelink.usb")

        self._lock = threading.Lock()
        self._distance = str(distance)
        self._noise_condition = str(noise_condition)
        self._records_by_id: Dict[str, Dict[str, Any]] = {}
        self._trial_index = 0
        self._status = "IDLE"
        self._interruption_reason: Optional[str] = None

        # USB capture & interruption state
        self._armed = False
        self._armed_at = 0.0
        self._is_streaming = False
        self._has_authenticated_once = False
        self._current_stream_seq: Optional[int] = None
        self._current_stream_started_at: Optional[float] = None
        self._active_stream_id: Optional[int] = None
        self._ignored_pre_arm_seq: Optional[int] = None
        self._baseline_missing = 0
        self._baseline_duplicate = 0
        self._baseline_chunks = 0

        self._capture_gen = 0
        self._interrupted_usb_streams_total = 0
        self._interrupted_usb_streams_trial = 0
        self._missed_vad_trial = 0
        self._retries_trial = 0
        self._attempt_count_trial = 0
        self._attempt_history_trial: List[Dict[str, Any]] = []

        self._pending_pcm_bytes: Optional[bytes] = None
        self._pending_entry: Optional[Dict[str, Any]] = None
        self._last_result: Optional[Dict[str, Any]] = None
        self._recent_logs: List[str] = []

        cls = usb_manager_cls or _import_usb_manager_cls()
        sig = inspect.signature(cls.__init__)
        usb_kwargs: Dict[str, Any] = {
            "on_audio_complete": self._on_audio_complete,
            "verify_credential_fn": self._wrapped_verify_credential,
        }
        if "on_device_update" in sig.parameters:
            usb_kwargs["on_device_update"] = self._on_device_update
        self._usb = cls(**usb_kwargs)

        self._load_existing_distance_progress_locked()

    @staticmethod
    def _now_hms() -> str:
        return datetime.now().strftime("%H:%M:%S")

    def _append_log_locked(self, msg: str) -> None:
        self._recent_logs.append(f"[{self._now_hms()}] {msg}")
        if len(self._recent_logs) > 80:
            self._recent_logs = self._recent_logs[-80:]

    def _report_path_for(self, distance: str) -> Path:
        return self._reports_dir / f"live_audio_{distance}.json"

    def _reset_trial_attempt_state_locked(self) -> None:
        self._interrupted_usb_streams_trial = 0
        self._missed_vad_trial = 0
        self._retries_trial = 0
        self._attempt_count_trial = 0
        self._attempt_history_trial = []
        self._pending_pcm_bytes = None
        self._pending_entry = None
        self._interruption_reason = None

    def _advance_to_next_unrecorded_locked(self) -> None:
        for idx, tid in enumerate(self._ordered_ids):
            if tid not in self._records_by_id:
                self._trial_index = idx
                self._status = "IDLE"
                self._reset_trial_attempt_state_locked()
                return
        self._trial_index = len(self._ordered_ids)
        self._status = "DONE"
        self._reset_trial_attempt_state_locked()

    def _load_existing_distance_progress_locked(self) -> None:
        self._records_by_id = {}
        report_path = self._report_path_for(self._distance)
        if report_path.exists():
            try:
                with open(report_path, "r", encoding="utf-8") as f:
                    prev = json.load(f)
                for item in prev.get("trials", []):
                    tid = item.get("trial_id")
                    if tid:
                        self._records_by_id[str(tid)] = item
                prev_stats = prev.get("vad_capture_stats") or {}
                if "interrupted_usb_streams_total" in prev_stats:
                    self._interrupted_usb_streams_total = int(
                        prev_stats.get("interrupted_usb_streams_total") or 0
                    )
                else:
                    self._interrupted_usb_streams_total = sum(
                        int(item.get("interrupted_usb_streams", 0))
                        for item in self._records_by_id.values()
                    )
            except Exception as exc:
                self._append_log_locked(
                    f"Warning: failed loading existing {report_path.name}: {exc}"
                )
        else:
            self._interrupted_usb_streams_total = 0

        self._advance_to_next_unrecorded_locked()

    def _build_report_payload_locked(self) -> Dict[str, Any]:
        ordered_trials = [
            self._records_by_id[tid]
            for tid in self._ordered_ids
            if tid in self._records_by_id
        ]
        meta = (
            self._pipeline.get_metadata()
            if self._pipeline is not None and hasattr(self._pipeline, "get_metadata")
            else {}
        )
        vad_stats = compute_vad_capture_stats(ordered_trials, len(self._manifest_trials))
        usb_complete = int(vad_stats.get("usb_complete_count") or 0)
        interrupted = int(self._interrupted_usb_streams_total)
        vad_stats["interrupted_usb_streams_total"] = interrupted
        denom = usb_complete + interrupted
        vad_stats["stream_completion_rate"] = round(usb_complete / denom, 4) if denom > 0 else None

        return {
            "schema_version": "1.0.0",
            "distance": self._distance,
            "noise_condition": self._noise_condition,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "manifest_path": _relative_or_str(self._manifest_path),
            "pipeline_metadata": meta,
            "vad_capture_stats": vad_stats,
            "trials": ordered_trials,
        }

    def connect_usb(self, timeout_s: float = 20.0) -> Dict[str, Any]:
        if self._port_override:
            ok, msg = self._usb.connect(self._port_override)
            if not ok:
                raise RuntimeError(f"Failed to open USB port '{self._port_override}': {msg}")
        else:
            self._usb.start()

        deadline = self._monotonic() + timeout_s
        while self._monotonic() < deadline:
            if getattr(self._usb, "is_authenticated", False) and getattr(self._usb, "device_id", None):
                with self._lock:
                    self._has_authenticated_once = True
                    self._append_log_locked(
                        f"USB connected: {self._usb.device_id} on {self._usb.current_port_name}"
                    )
                return {
                    "device_id": self._usb.device_id,
                    "port": self._usb.current_port_name,
                    "fw_version": getattr(self._usb, "fw_version", ""),
                }
            self._sleep(0.1)

        raise TimeoutError(
            f"Timed out after {timeout_s:.1f}s waiting for SecureLink USB badge authentication."
        )

    def close(self) -> None:
        try:
            self._usb.stop()
        except Exception:
            pass

    def _wrapped_verify_credential(self, device_id: str, mac: Optional[str] = None) -> Any:
        is_valid: Any = (True, None)
        if self._verify_fn is not None:
            sig = inspect.signature(self._verify_fn)
            if len(sig.parameters) >= 2:
                is_valid = self._verify_fn(device_id, mac)
            else:
                is_valid = self._verify_fn(device_id)

        auth_ok = is_valid[0] if isinstance(is_valid, tuple) else bool(is_valid)
        with self._lock:
            was_authed = self._has_authenticated_once
            if was_authed and (self._armed or self._active_stream_id is not None):
                self._interrupted_usb_streams_total += 1
                self._interrupted_usb_streams_trial += 1
                self._armed = False
                self._active_stream_id = None
                self._is_streaming = False
                self._status = "INTERRUPTED"
                self._interruption_reason = "re-handshake"
                self._capture_gen += 1
                self._attempt_history_trial.append(
                    {
                        "attempt": self._attempt_count_trial,
                        "outcome": "USB_STREAM_INTERRUPTED",
                        "reason": "re-handshake",
                        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    }
                )
                self._usb_logger.warning(
                    "[USB-BENCHMARK] Interrupted armed stream for %s due to re-handshake (IDENT).",
                    device_id,
                )
                self._append_log_locked(
                    "USB INTERRUPTED (re-handshake during armed capture)"
                )
            if auth_ok:
                self._has_authenticated_once = True
        return is_valid

    def _on_device_update(self, dev_dict: Dict[str, Any]) -> None:
        state = str(dev_dict.get("state") or "")
        online = bool(dev_dict.get("online", True))
        seq = getattr(self._usb, "current_stream_seq", None)
        now = self._monotonic()

        with self._lock:
            if state == "STREAMING AUDIO (USB)":
                self._is_streaming = True
                if not self._armed:
                    # Stray stream while idle: update start tracking silently.
                    if self._current_stream_seq != seq or self._current_stream_started_at is None:
                        self._current_stream_seq = seq
                        self._current_stream_started_at = now
                else:
                    if self._active_stream_id is None:
                        self._active_stream_id = seq if seq is not None else -1
                        self._current_stream_seq = seq
                        self._current_stream_started_at = now
                        self._ignored_pre_arm_seq = None
                        self._baseline_missing = int(getattr(self._usb, "missing_chunks", 0))
                        self._baseline_duplicate = int(getattr(self._usb, "duplicate_chunks", 0))
                        self._baseline_chunks = int(getattr(self._usb, "audio_chunks_received", 0))
                    elif seq is not None and seq != self._active_stream_id:
                        self._interrupted_usb_streams_total += 1
                        self._interrupted_usb_streams_trial += 1
                        self._armed = False
                        self._active_stream_id = None
                        self._status = "INTERRUPTED"
                        self._interruption_reason = "new stream started"
                        self._capture_gen += 1
                        self._attempt_history_trial.append(
                            {
                                "attempt": self._attempt_count_trial,
                                "outcome": "USB_STREAM_INTERRUPTED",
                                "reason": "new stream started",
                                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                            }
                        )
                        self._usb_logger.warning(
                            "[USB-BENCHMARK] Interrupted armed stream (new stream #%s started).",
                            seq,
                        )
                        self._append_log_locked(
                            f"USB INTERRUPTED (new stream #{seq} started)"
                        )
            elif state in ("VAD ARMED", "VAD DISARMED", "OFFLINE", "MIC MUTED"):
                self._is_streaming = False

            if not online and (self._armed and self._active_stream_id is not None):
                self._interrupted_usb_streams_total += 1
                self._interrupted_usb_streams_trial += 1
                self._armed = False
                self._active_stream_id = None
                self._is_streaming = False
                self._status = "INTERRUPTED"
                self._interruption_reason = "usb disconnected"
                self._capture_gen += 1
                self._attempt_history_trial.append(
                    {
                        "attempt": self._attempt_count_trial,
                        "outcome": "USB_STREAM_INTERRUPTED",
                        "reason": "usb disconnected",
                        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                    }
                )
                self._usb_logger.warning("[USB-BENCHMARK] USB disconnected during armed stream.")
                self._append_log_locked("USB INTERRUPTED (device went offline)")

    def _on_audio_complete(self, device_id: str, pcm_bytes: bytes) -> None:
        stream_seq = getattr(self._usb, "current_stream_seq", None)

        with self._lock:
            self._is_streaming = False
            if not self._armed:
                # Silently ignore unarmed stray streams (file log only).
                self._usb_logger.info(
                    "[USB-BENCHMARK] Silently ignored unarmed stray stream from %s (%dB).",
                    device_id,
                    len(pcm_bytes),
                )
                return

            if (
                self._ignored_pre_arm_seq is not None
                and stream_seq is not None
                and stream_seq == self._ignored_pre_arm_seq
            ):
                self._ignored_pre_arm_seq = None
                self._usb_logger.info(
                    "[USB-BENCHMARK] Ignored pre-arm in-flight stream #%s.",
                    stream_seq,
                )
                return

            if (
                self._current_stream_started_at is not None
                and self._current_stream_started_at < self._armed_at
            ):
                self._usb_logger.info(
                    "[USB-BENCHMARK] Ignored stream started before armed_at (%.3f < %.3f).",
                    self._current_stream_started_at,
                    self._armed_at,
                )
                self._current_stream_started_at = None
                return

            if self._trial_index >= len(self._manifest_trials):
                self._armed = False
                return

            missing_delta = max(0, int(getattr(self._usb, "missing_chunks", 0)) - self._baseline_missing)
            duplicate_delta = max(
                0, int(getattr(self._usb, "duplicate_chunks", 0)) - self._baseline_duplicate
            )
            chunks_delta = max(
                0, int(getattr(self._usb, "audio_chunks_received", 0)) - self._baseline_chunks
            )
            usb_complete = (len(pcm_bytes) >= 3200) and (missing_delta == 0)

            pkt = CapturePacket(
                device_id=device_id,
                pcm_bytes=bytes(pcm_bytes),
                missing_chunks=missing_delta,
                duplicate_chunks=duplicate_delta,
                audio_chunks_received=chunks_delta,
                usb_complete=usb_complete,
            )

            trial = dict(self._manifest_trials[self._trial_index])
            distance = self._distance
            noise_condition = self._noise_condition
            capture_gen = self._capture_gen
            attempt_num = self._attempt_count_trial
            missed_vad_trial = self._missed_vad_trial
            interrupted_trial = self._interrupted_usb_streams_trial
            attempt_history = list(self._attempt_history_trial)

            self._armed = False
            self._active_stream_id = None
            self._status = "PROCESSING"
            self._pending_pcm_bytes = pkt.pcm_bytes
            self._pending_entry = None
            self._append_log_locked(
                f"{trial['trial_id']}: captured {len(pkt.pcm_bytes) / 32000.0:.2f}s PCM, processing ASR+BERT..."
            )

        worker = threading.Thread(
            target=self._process_capture_worker,
            args=(
                capture_gen,
                trial,
                distance,
                noise_condition,
                pkt,
                attempt_num,
                missed_vad_trial,
                interrupted_trial,
                attempt_history,
            ),
            daemon=True,
        )
        worker.start()

    def _process_capture_worker(
        self,
        capture_gen: int,
        trial: Dict[str, str],
        distance: str,
        noise_condition: str,
        pkt: CapturePacket,
        attempt_num: int,
        missed_vad_trial: int,
        interrupted_trial: int,
        attempt_history: List[Dict[str, Any]],
    ) -> None:
        trial_id = str(trial["trial_id"])
        reference_text = str(trial["reference_text"])
        duration_s = round(len(pkt.pcm_bytes) / 32000.0, 3)

        try:
            if self._pipeline is None:
                raise RuntimeError("ProductionPipelineRunner not initialized.")
            eval_out = self._pipeline.evaluate_pcm(
                pkt.pcm_bytes,
                trial_id=trial_id,
                distance=distance,
            )
            asr_transcript = str(eval_out.get("asr_transcript", "") or "")
            wer = compute_wer(reference_text, asr_transcript)

            wav_rel = _relative_or_str(self._captures_dir / distance / f"{trial_id}.wav")
            history = list(attempt_history) + [
                {
                    "attempt": attempt_num,
                    "outcome": "CAPTURED",
                    "usb_complete": pkt.usb_complete,
                    "missing_chunks": pkt.missing_chunks,
                    "audio_duration_s": duration_s,
                    "asr_status": eval_out.get("asr_status"),
                    "timestamp_utc": pkt.captured_at_utc,
                }
            ]

            entry = {
                "trial_id": trial_id,
                "language": trial["language"],
                "distance": distance,
                "noise_condition": noise_condition,
                "usb_complete": bool(pkt.usb_complete),
                "audio_duration_s": duration_s,
                "asr_status": eval_out["asr_status"],
                "asr_reason": eval_out.get("asr_reason", ""),
                "reference_text": reference_text,
                "asr_transcript": asr_transcript,
                "wer": wer,
                "expected_level": trial["expected_level"],
                "predicted_level": eval_out["predicted_level"],
                "predicted_score": float(eval_out["predicted_score"]),
                "dsp_ms": float(eval_out["dsp_ms"]),
                "asr_ms": float(eval_out["asr_ms"]),
                "context_ms": float(eval_out["context_ms"]),
                "total_ms": float(eval_out["total_ms"]),
                "missed_vad_attempts": missed_vad_trial,
                "interrupted_usb_streams": interrupted_trial,
                "attempt_count": attempt_num,
                "missing_chunks": pkt.missing_chunks,
                "duplicate_chunks": pkt.duplicate_chunks,
                "audio_chunks_received": pkt.audio_chunks_received,
                "wav_path": wav_rel,
                "attempt_history": history,
            }

            result_summary = {
                "trial_id": trial_id,
                "duration_s": duration_s,
                "usb_complete": bool(pkt.usb_complete),
                "missing_chunks": pkt.missing_chunks,
                "asr_status": eval_out["asr_status"],
                "asr_transcript": asr_transcript,
                "wer": wer,
                "expected_level": trial["expected_level"],
                "predicted_level": eval_out["predicted_level"],
                "predicted_score": float(eval_out["predicted_score"]),
                "dsp_ms": float(eval_out["dsp_ms"]),
                "asr_ms": float(eval_out["asr_ms"]),
                "context_ms": float(eval_out["context_ms"]),
                "total_ms": float(eval_out["total_ms"]),
            }

            with self._lock:
                if capture_gen != self._capture_gen:
                    return
                self._pending_entry = entry
                self._last_result = result_summary
                self._status = "READY_FOR_REVIEW"
                wer_pct = f"{wer * 100.0:.1f}%" if wer is not None else "N/A"
                self._append_log_locked(
                    f"{trial_id} READY: {eval_out['asr_status']} | WER {wer_pct} | "
                    f"{eval_out['predicted_level']} ({eval_out['predicted_score']}) | {eval_out['total_ms']}ms"
                )
        except Exception as exc:
            with self._lock:
                if capture_gen != self._capture_gen:
                    return
                self._status = "IDLE"
                self._pending_pcm_bytes = None
                self._pending_entry = None
                self._append_log_locked(f"{trial_id} ERROR: {exc}")

    def wait_for_idle(self, timeout_s: float = 3.0) -> bool:
        deadline = self._monotonic() + timeout_s
        while self._monotonic() < deadline:
            with self._lock:
                busy = self._is_streaming or bool(getattr(self._usb, "audio_streaming", False))
            if not busy:
                return True
            self._sleep(0.05)
        return False

    def _arm_locked(self) -> None:
        in_flight = self._is_streaming or bool(getattr(self._usb, "audio_streaming", False))
        self._ignored_pre_arm_seq = (
            getattr(self._usb, "current_stream_seq", None) if in_flight else None
        )
        self._armed_at = self._monotonic()
        self._active_stream_id = None
        self._interruption_reason = None
        self._baseline_missing = int(getattr(self._usb, "missing_chunks", 0))
        self._baseline_duplicate = int(getattr(self._usb, "duplicate_chunks", 0))
        self._baseline_chunks = int(getattr(self._usb, "audio_chunks_received", 0))
        self._attempt_count_trial += 1
        self._capture_gen += 1
        self._pending_pcm_bytes = None
        self._pending_entry = None
        self._armed = True
        self._status = "ARMED"

    def arm(self, wait_idle_s: float = 3.0) -> Dict[str, Any]:
        with self._lock:
            if self._status == "DONE" or self._trial_index >= len(self._manifest_trials):
                raise ValueError("All 20 trials for this distance are already completed.")
            if self._status == "PROCESSING":
                raise ValueError("Still processing the current capture.")

        self.wait_for_idle(timeout_s=wait_idle_s)
        with self._lock:
            if self._status == "DONE" or self._trial_index >= len(self._manifest_trials):
                raise ValueError("All 20 trials for this distance are already completed.")
            self._arm_locked()
            tid = self._manifest_trials[self._trial_index]["trial_id"]
            self._append_log_locked(
                f"{tid} ARMED (attempt #{self._attempt_count_trial})"
            )
            return self.get_state_locked()

    def restart(self, wait_idle_s: float = 3.0) -> Dict[str, Any]:
        with self._lock:
            if self._status == "DONE" or self._trial_index >= len(self._manifest_trials):
                raise ValueError("All 20 trials for this distance are already completed.")
            self._armed = False
            self._active_stream_id = None
            if self._status in ("ARMED", "PROCESSING", "READY_FOR_REVIEW"):
                self._missed_vad_trial += 1
            self._retries_trial += 1
            tid = self._manifest_trials[self._trial_index]["trial_id"]
            self._attempt_history_trial.append(
                {
                    "attempt": max(1, self._attempt_count_trial),
                    "outcome": "OPERATOR_RESTART",
                    "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                }
            )
            self._append_log_locked(f"{tid} RESTART requested (retry #{self._retries_trial})")

        self.wait_for_idle(timeout_s=wait_idle_s)
        with self._lock:
            self._arm_locked()
            tid = self._manifest_trials[self._trial_index]["trial_id"]
            self._append_log_locked(
                f"{tid} RE-ARMED (attempt #{self._attempt_count_trial})"
            )
            return self.get_state_locked()

    def accept(self) -> Dict[str, Any]:
        with self._lock:
            if self._status != "READY_FOR_REVIEW" or self._pending_entry is None or self._pending_pcm_bytes is None:
                raise ValueError("No evaluated capture ready for review.")

            entry = dict(self._pending_entry)
            pcm_bytes = self._pending_pcm_bytes
            trial_id = str(entry["trial_id"])
            distance = self._distance

            wav_path = self._captures_dir / distance / f"{trial_id}.wav"
            save_pcm16_wav(pcm_bytes, wav_path)

            self._records_by_id[trial_id] = entry
            report_path = self._report_path_for(distance)
            _atomic_write_json(report_path, self._build_report_payload_locked())
            self._append_log_locked(
                f"{trial_id} ACCEPTED -> saved WAV & {report_path.name}"
            )
            self._advance_to_next_unrecorded_locked()
            return self.get_state_locked()

    def set_config(self, distance: str, noise_condition: str) -> Dict[str, Any]:
        with self._lock:
            self._armed = False
            self._active_stream_id = None
            self._capture_gen += 1
            self._distance = str(distance).strip()
            self._noise_condition = str(noise_condition).strip() or "fan_on"
            self._last_result = None
            self._load_existing_distance_progress_locked()
            self._append_log_locked(
                f"Config updated: distance={self._distance}, noise={self._noise_condition} "
                f"({len(self._records_by_id)}/{len(self._manifest_trials)} recorded)"
            )
            return self.get_state_locked()

    def save_and_quit(self) -> Path:
        with self._lock:
            self._armed = False
            self._active_stream_id = None
            self._capture_gen += 1
            if self._records_by_id:
                _atomic_write_json(
                    self._report_path_for(self._distance),
                    self._build_report_payload_locked(),
                )
            output_md = self._reports_dir / "live_audio_benchmark_summary.md"
            self._append_log_locked("Generating summary report and shutting down...")

        summarize_live_audio.main(
            [
                "--reports-dir",
                str(self._reports_dir),
                "--output",
                str(output_md),
            ]
        )
        return output_md

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            return self.get_state_locked()

    def get_state_locked(self) -> Dict[str, Any]:
        current_trial: Optional[Dict[str, Any]] = None
        if 0 <= self._trial_index < len(self._manifest_trials):
            current_trial = dict(self._manifest_trials[self._trial_index])

        ordered_trials = [
            self._records_by_id[tid]
            for tid in self._ordered_ids
            if tid in self._records_by_id
        ]
        usb_complete_count = sum(1 for t in ordered_trials if bool(t.get("usb_complete")))
        missed_total = sum(int(t.get("missed_vad_attempts", 0)) for t in ordered_trials)
        first_attempt = sum(
            1
            for t in ordered_trials
            if bool(t.get("usb_complete")) and int(t.get("missed_vad_attempts", 0)) == 0
        )

        return {
            "distance": self._distance,
            "noise_condition": self._noise_condition,
            "trial_index": min(self._trial_index, len(self._manifest_trials) - 1)
            if self._manifest_trials
            else 0,
            "total_trials": len(self._manifest_trials),
            "completed_count": len(self._records_by_id),
            "current_trial": current_trial,
            "status": self._status,
            "interruption_reason": self._interruption_reason,
            "usb_connected": bool(getattr(self._usb, "is_authenticated", False)),
            "usb_device_id": getattr(self._usb, "device_id", None),
            "usb_port": getattr(self._usb, "current_port_name", None),
            "last_result": self._last_result,
            "counters": {
                "usb_complete_count": usb_complete_count,
                "first_attempt_captures": first_attempt,
                "missed_vad_attempts_total": missed_total,
                "interrupted_usb_streams": self._interrupted_usb_streams_total,
                "interrupted_current_trial": self._interrupted_usb_streams_trial,
                "retries_current_trial": self._retries_trial,
                "attempt_count_current_trial": self._attempt_count_trial,
            },
            "recent_logs": list(self._recent_logs[-30:]),
        }


def create_app(
    engine: BenchmarkEngine,
    shutdown_fn: Optional[Callable[[], None]] = None,
) -> FastAPI:
    app = FastAPI(title="SecureLink Live Audio Benchmark Bridge")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/state")
    async def get_state() -> Dict[str, Any]:
        return engine.get_state()

    @app.post("/config")
    async def post_config(req: ConfigRequest) -> Dict[str, Any]:
        try:
            return engine.set_config(req.distance, req.noise_condition)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/arm")
    async def post_arm() -> Dict[str, Any]:
        try:
            return await asyncio.to_thread(engine.arm)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/restart")
    async def post_restart() -> Dict[str, Any]:
        try:
            return await asyncio.to_thread(engine.restart)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/accept")
    async def post_accept() -> Dict[str, Any]:
        try:
            return engine.accept()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/save_and_quit")
    async def post_save_and_quit() -> Dict[str, Any]:
        summary_path = await asyncio.to_thread(engine.save_and_quit)
        if shutdown_fn is not None:
            timer = threading.Timer(0.25, shutdown_fn)
            timer.daemon = True
            timer.start()
        return {
            "status": "shutting_down",
            "summary_path": _relative_or_str(summary_path),
        }

    return app


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Local FastAPI bridge on 127.0.0.1:8099 for the Flutter live-audio benchmark UI."
    )
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--distance",
        default="0.3m",
        help="Initial microphone-to-speaker distance (0.3m, 1.0m, 1.8m).",
    )
    parser.add_argument(
        "--noise",
        default="fan_on",
        help="Initial ambient noise label (e.g., fan_on, quiet).",
    )
    parser.add_argument(
        "--usb-port",
        default=None,
        help="Optional COM port override (e.g., COM5). Auto-scans ESP32-S3 if omitted.",
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--captures-dir", type=Path, default=DEFAULT_CAPTURES_DIR)
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS_DIR)
    parser.add_argument("--connect-timeout", type=float, default=20.0)
    parser.add_argument(
        "--allow-unregistered-pin",
        action="store_true",
        help="Allow USB handshake even if the pin is absent from device_credentials.json.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    log_path = args.reports_dir / "usb_benchmark.log"
    manifest_trials = load_manifest(args.manifest)

    with USBLogRedirector(log_path) as redirector:
        print(f"[BRIDGE] USB debug logs redirected to {log_path}")
        print("[BRIDGE] Loading production host pipeline (DSP, Faster-Whisper, TagalogBERT, ContextEngine)...")
        pipeline = ProductionPipelineRunner()
        redirector.reroute_loggers()
        print("[BRIDGE] Warming up CUDA inference kernels...")
        pipeline.warmup()

        verify_fn = (
            (lambda _dev_id, _mac=None: (True, None))
            if args.allow_unregistered_pin
            else pipeline.verify_usb_credential
        )
        engine = BenchmarkEngine(
            manifest_trials=manifest_trials,
            pipeline_runner=pipeline,
            verify_credential_fn=verify_fn,
            port=args.usb_port,
            distance=args.distance,
            noise_condition=args.noise,
            captures_dir=args.captures_dir,
            reports_dir=args.reports_dir,
            manifest_path=args.manifest,
        )
        redirector.reroute_loggers()

        try:
            print(f"[BRIDGE] Waiting for USB SecureLink badge (timeout={args.connect_timeout:.0f}s)...")
            conn = engine.connect_usb(timeout_s=args.connect_timeout)
            print(f"[BRIDGE] USB authenticated: {conn['device_id']} on {conn['port']}")
        except Exception as exc:
            print(f"[BRIDGE] Warning: USB not yet authenticated at startup ({exc}); auto-scan remains active.")

        server_ref: Dict[str, Optional[uvicorn.Server]] = {"server": None}

        def _request_shutdown() -> None:
            srv = server_ref.get("server")
            if srv is not None:
                srv.should_exit = True

        app = create_app(engine, shutdown_fn=_request_shutdown)
        config = uvicorn.Config(
            app,
            host=args.host,
            port=args.port,
            access_log=False,
            log_level="warning",
        )
        server = uvicorn.Server(config)
        server_ref["server"] = server
        print(f"[BRIDGE] Listening on http://{args.host}:{args.port} (polling /state silently)")
        try:
            server.run()
        finally:
            engine.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
