#!/usr/bin/env python3
"""Lightweight FastAPI Supplemental Clip Studio (http://127.0.0.1:8098).

Lets the operator monitor XIAO ESP32-S3 Sense USB connection/VAD health,
capture S-01.wav..S-10.wav over USB serial OR PC microphone, preview audio,
and manage retakes before running Phase 2 Stage 2 evaluation.
"""

from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime
import io
from math import gcd
from pathlib import Path
import sys
import threading
from typing import Any, Deque, Dict, List, Optional, Tuple
import wave

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
import numpy as np
from pydantic import BaseModel
import scipy.signal as signal
import uvicorn

REPO_ROOT = Path(__file__).resolve().parent.parent
SECURELINKDB_DIR = REPO_ROOT / "securelinkdb"
for _p in (str(REPO_ROOT), str(SECURELINKDB_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval.capture_supplemental_10 import (  # noqa: E402
    DEFAULT_CREDENTIALS_PATH,
    DEFAULT_OUTPUT_DIR,
    DEFAULT_SCRIPT_PATH,
    _verify_usb_credential_from_file,
    compute_pcm_health,
    load_supplemental_script,
)
from eval.run_live_audio_benchmark import _import_usb_manager_cls, save_pcm16_wav  # noqa: E402

DEFAULT_HTML_PATH = REPO_ROOT / "eval" / "supplemental_studio.html"


class ConnectRequest(BaseModel):
    port: Optional[str] = None


class ArmRequest(BaseModel):
    clip_id: str


def decode_and_normalize_wav_to_16khz_mono(raw_wav: bytes) -> Tuple[bytes, Dict[str, Any]]:
    """Decode WAV bytes of any standard PCM rate/channels to 16 kHz / 16-bit / mono PCM16."""
    if not raw_wav or len(raw_wav) < 44:
        raise ValueError("Uploaded WAV payload is empty or too short.")

    with wave.open(io.BytesIO(raw_wav), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        raw_frames = wf.readframes(wf.getnframes())

    if sampwidth == 2:
        arr = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 4:
        arr = np.frombuffer(raw_frames, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif sampwidth == 1:
        arr = (np.frombuffer(raw_frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes")

    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1)

    if framerate != 16000 and arr.size > 0:
        g = gcd(framerate, 16000)
        arr = signal.resample_poly(arr, 16000 // g, framerate // g).astype(np.float32)

    pcm_int16 = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)
    pcm_bytes = pcm_int16.tobytes()
    health = compute_pcm_health(pcm_bytes)
    return pcm_bytes, health


def inspect_wav_file(wav_path: Path) -> Dict[str, Any]:
    """Read header and health metrics from an existing WAV file cleanly."""
    if not wav_path.is_file():
        return {
            "exists": False,
            "duration_s": None,
            "raw_rms": None,
            "raw_peak": None,
            "sample_rate": None,
            "channels": None,
            "file_size": 0,
        }
    try:
        with wave.open(str(wav_path), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            nf = wf.getnframes()
            raw = wf.readframes(nf)
        if sw == 2 and raw:
            arr = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            if ch > 1:
                arr = arr.reshape(-1, ch).mean(axis=1)
            rms = round(float(np.sqrt(np.mean(arr**2))), 4) if arr.size else 0.0
            peak = round(float(np.max(np.abs(arr))), 4) if arr.size else 0.0
        else:
            rms, peak = 0.0, 0.0
        return {
            "exists": True,
            "duration_s": round(nf / sr, 2) if sr else 0.0,
            "raw_rms": rms,
            "raw_peak": peak,
            "sample_rate": sr,
            "channels": ch,
            "file_size": wav_path.stat().st_size,
        }
    except Exception:
        return {
            "exists": True,
            "duration_s": 0.0,
            "raw_rms": 0.0,
            "raw_peak": 0.0,
            "sample_rate": None,
            "channels": None,
            "file_size": wav_path.stat().st_size,
        }


class USBStudioBridge:
    """Thread-safe wrapper around USBDeviceManager for the local browser UI."""

    def __init__(
        self,
        *,
        clips_by_id: Dict[str, Dict[str, Any]],
        output_dir: Path,
        credentials_path: Path,
        usb_manager_cls: Optional[Any] = None,
    ) -> None:
        self._clips_by_id = clips_by_id
        self._output_dir = output_dir
        self._credentials_path = credentials_path
        cls = usb_manager_cls or _import_usb_manager_cls()
        self._lock = threading.Lock()
        self._logs: Deque[str] = deque(maxlen=60)
        self._armed_clip_id: Optional[str] = None
        self._baseline_missing: int = 0
        self._last_capture: Optional[Dict[str, Any]] = None
        self._usb = cls(
            on_audio_complete=self._on_audio_complete,
            verify_credential_fn=lambda dev_id, mac=None: _verify_usb_credential_from_file(
                dev_id, mac, credentials_path=self._credentials_path
            ),
        )
        self.add_log("Studio initialized. Select USB Badge or PC Microphone to begin.")

    def add_log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            self._logs.append(f"[{ts}] {msg}")

    def list_ports(self) -> List[Dict[str, Any]]:
        try:
            return self._usb.scan_ports()
        except Exception as exc:
            self.add_log(f"Port scan error: {exc}")
            return []

    def connect(self, port: Optional[str] = None) -> Dict[str, Any]:
        clean_port = (port or "").strip() or None
        if clean_port:
            self.add_log(f"Connecting to {clean_port}...")
            ok, msg = self._usb.connect(clean_port)
            self.add_log(f"Connect ({clean_port}): {msg}")
            if not ok:
                raise HTTPException(status_code=400, detail=msg)
            return {"ok": True, "message": msg}
        self.add_log("Auto-scanning for XIAO ESP32-S3 Sense (303A:1001)...")
        self._usb.start()
        return {"ok": True, "message": "Auto-scan started."}

    def disconnect(self) -> Dict[str, Any]:
        with self._lock:
            self._armed_clip_id = None
        try:
            self._usb.stop()
        except Exception:
            pass
        self.add_log("USB disconnected.")
        return {"ok": True}

    def arm(self, clip_id: str) -> Dict[str, Any]:
        if clip_id not in self._clips_by_id:
            raise HTTPException(status_code=404, detail=f"Unknown clip_id: {clip_id}")
        with self._lock:
            self._armed_clip_id = clip_id
            self._baseline_missing = int(getattr(self._usb, "missing_chunks", 0) or 0)
        self.add_log(f"Armed USB capture for {clip_id} ({self._clips_by_id[clip_id]['filename']}). Speak now...")
        return {"ok": True, "armed_clip_id": clip_id}

    def disarm(self) -> Dict[str, Any]:
        with self._lock:
            prev = self._armed_clip_id
            self._armed_clip_id = None
        if prev:
            self.add_log(f"Disarmed USB capture for {prev}.")
        return {"ok": True}

    def _on_audio_complete(self, device_id: str, pcm_bytes: bytes) -> None:
        with self._lock:
            clip_id = self._armed_clip_id
            baseline_missing = self._baseline_missing
            self._armed_clip_id = None

        health = compute_pcm_health(pcm_bytes)
        if not clip_id or clip_id not in self._clips_by_id:
            self.add_log(
                f"Ignored unarmed USB stream from {device_id} (dur={health['duration_s']:.2f}s, peak={health['raw_peak']:.4f})."
            )
            return

        clip = self._clips_by_id[clip_id]
        wav_path = self._output_dir / str(clip["filename"])
        save_pcm16_wav(pcm_bytes, wav_path, sample_rate=16000)

        missing_delta = max(0, int(getattr(self._usb, "missing_chunks", 0) or 0) - baseline_missing)
        usb_complete = (len(pcm_bytes) >= 3200) and (missing_delta == 0)
        capture_info = {
            "clip_id": clip_id,
            "filename": clip["filename"],
            "source": f"USB ({device_id})",
            "usb_complete": usb_complete,
            "missing_chunks": missing_delta,
            **health,
            "saved_at": datetime.now().isoformat(timespec="seconds"),
        }
        with self._lock:
            self._last_capture = capture_info

        self.add_log(
            f"Saved {clip['filename']} via USB | dur={health['duration_s']:.2f}s | "
            f"rms={health['raw_rms']:.4f} | peak={health['raw_peak']:.4f} | complete={usb_complete}"
        )

    def record_mic_capture(self, clip_id: str, health: Dict[str, Any]) -> None:
        clip = self._clips_by_id[clip_id]
        info = {
            "clip_id": clip_id,
            "filename": clip["filename"],
            "source": "PC Microphone",
            "usb_complete": True,
            "missing_chunks": 0,
            **health,
            "saved_at": datetime.now().isoformat(timespec="seconds"),
        }
        with self._lock:
            self._last_capture = info
        self.add_log(
            f"Saved {clip['filename']} via PC Mic | dur={health['duration_s']:.2f}s | "
            f"rms={health['raw_rms']:.4f} | peak={health['raw_peak']:.4f}"
        )

    def get_status(self) -> Dict[str, Any]:
        raw = self._usb.get_status()
        with self._lock:
            armed = self._armed_clip_id
            last_cap = dict(self._last_capture) if self._last_capture else None
            logs = list(self._logs)
        return {
            "status": raw.get("status", "disconnected"),
            "connection_state": raw.get("connection_state", "OFFLINE"),
            "worker_running": bool(raw.get("worker_running", False)),
            "port": raw.get("port"),
            "device_id": raw.get("device_id"),
            "fw_version": raw.get("fw_version"),
            "is_authenticated": bool(raw.get("is_authenticated", False)),
            "is_online": bool(raw.get("is_online", False)),
            "vad_state": raw.get("vad_state", "OFFLINE"),
            "vad_armed": bool(raw.get("vad_armed", False)),
            "speech_detected": bool(raw.get("speech_detected", False)),
            "audio_streaming": bool(raw.get("audio_streaming", False)),
            "battery_pct": raw.get("battery"),
            "battery_mv": raw.get("battery_mv"),
            "last_error": raw.get("last_error"),
            "armed_clip_id": armed,
            "last_capture": last_cap,
            "logs": logs,
        }

    def close(self) -> None:
        self.disconnect()


def create_app(
    *,
    script_path: Path = DEFAULT_SCRIPT_PATH,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    credentials_path: Path = DEFAULT_CREDENTIALS_PATH,
    html_path: Path = DEFAULT_HTML_PATH,
    usb_manager_cls: Optional[Any] = None,
) -> FastAPI:
    clips = load_supplemental_script(script_path)
    clips_by_id = {str(c["clip_id"]): c for c in clips}
    output_dir.mkdir(parents=True, exist_ok=True)
    bridge = USBStudioBridge(
        clips_by_id=clips_by_id,
        output_dir=output_dir,
        credentials_path=credentials_path,
        usb_manager_cls=usb_manager_cls,
    )

    app = FastAPI(title="SecureLink Supplemental Clip Studio", version="1.0.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.bridge = bridge

    def _build_clip_payload(clip: Dict[str, Any]) -> Dict[str, Any]:
        cid = str(clip["clip_id"])
        fn = str(clip["filename"])
        wav_path = output_dir / fn
        info = inspect_wav_file(wav_path)
        mtime_ms = int(wav_path.stat().st_mtime * 1000) if info["exists"] else 0
        return {
            **clip,
            **info,
            "audio_url": f"/api/clips/{cid}/audio?v={mtime_ms}" if info["exists"] else None,
        }

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        if not html_path.is_file():
            raise HTTPException(status_code=404, detail=f"UI file not found: {html_path}")
        return HTMLResponse(
            content=html_path.read_text(encoding="utf-8"),
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/clips")
    async def list_clips() -> Dict[str, Any]:
        enriched = [_build_clip_payload(c) for c in clips]
        saved_count = sum(1 for c in enriched if c["exists"])
        return {
            "total": len(enriched),
            "saved_count": saved_count,
            "output_dir": str(output_dir),
            "clips": enriched,
        }

    @app.get("/api/clips/{clip_id}/audio")
    async def get_clip_audio(clip_id: str) -> FileResponse:
        clip = clips_by_id.get(clip_id)
        if not clip:
            raise HTTPException(status_code=404, detail=f"Unknown clip_id: {clip_id}")
        wav_path = output_dir / str(clip["filename"])
        if not wav_path.is_file():
            raise HTTPException(status_code=404, detail=f"Audio not yet recorded for {clip_id}")
        return FileResponse(
            path=str(wav_path),
            media_type="audio/wav",
            filename=str(clip["filename"]),
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/clips/{clip_id}/upload-wav")
    async def upload_clip_wav(clip_id: str, request: Request) -> Dict[str, Any]:
        clip = clips_by_id.get(clip_id)
        if not clip:
            raise HTTPException(status_code=404, detail=f"Unknown clip_id: {clip_id}")
        raw_wav = await request.body()
        try:
            pcm_bytes, health = decode_and_normalize_wav_to_16khz_mono(raw_wav)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid WAV upload: {exc}") from exc

        wav_path = output_dir / str(clip["filename"])
        save_pcm16_wav(pcm_bytes, wav_path, sample_rate=16000)
        bridge.record_mic_capture(clip_id, health)
        return {"ok": True, "clip": _build_clip_payload(clip)}

    @app.delete("/api/clips/{clip_id}")
    async def delete_clip(clip_id: str) -> Dict[str, Any]:
        clip = clips_by_id.get(clip_id)
        if not clip:
            raise HTTPException(status_code=404, detail=f"Unknown clip_id: {clip_id}")
        wav_path = output_dir / str(clip["filename"])
        if wav_path.is_file():
            wav_path.unlink()
            bridge.add_log(f"Deleted {clip['filename']} for retake.")
        return {"ok": True, "clip": _build_clip_payload(clip)}

    @app.get("/api/usb/ports")
    async def usb_ports() -> Dict[str, Any]:
        ports = bridge.list_ports()
        return {"ports": ports, "count": len(ports)}

    @app.post("/api/usb/connect")
    async def usb_connect(req: ConnectRequest) -> Dict[str, Any]:
        return bridge.connect(req.port)

    @app.post("/api/usb/disconnect")
    async def usb_disconnect() -> Dict[str, Any]:
        return bridge.disconnect()

    @app.post("/api/usb/arm")
    async def usb_arm(req: ArmRequest) -> Dict[str, Any]:
        return bridge.arm(req.clip_id)

    @app.post("/api/usb/disarm")
    async def usb_disarm() -> Dict[str, Any]:
        return bridge.disarm()

    @app.get("/api/status")
    async def get_status() -> Dict[str, Any]:
        status = bridge.get_status()
        saved_count = sum(1 for c in clips if (output_dir / str(c["filename"])).is_file())
        status["saved_count"] = saved_count
        status["total_clips"] = len(clips)
        return status

    @app.on_event("shutdown")
    def _on_shutdown() -> None:
        bridge.close()

    return app


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run SecureLink Supplemental Clip Studio web UI.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8098)
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = parse_args()
    app_instance = create_app()
    uvicorn.run(app_instance, host=args.host, port=args.port, log_level="warning")
