"""Measure host-side SecureLink replay on sampled simulation-video audio.

Run from any directory with the project's Python runtime, FFmpeg, and local
Whisper and Tagalog RoBERTa weights. Audio and transcripts are held in memory.
"""
from __future__ import annotations

import contextlib
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import importlib.util
import io
import json
import logging
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "securelinkdb"
VIDEOS = ROOT / "Video Recordings Simulation"
OUTPUT = Path(__file__).resolve().parent
WINDOW_SECONDS = 8
WINDOWS_PER_VIDEO = 12
REPEAT_SLOTS = {3, 7, 11}
SAMPLE_RATE = 16000


def run_command(*command: str) -> bytes:
    return subprocess.run(command, check=True, capture_output=True).stdout


def metadata(video: Path) -> dict:
    result = json.loads(run_command(
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "format=duration:stream=codec_name,sample_rate,channels",
        "-of", "json", str(video),
    ))
    return {"file": video.name, "duration_s": float(result["format"]["duration"]),
            "audio": result["streams"][0]}


def sample_audio(video: Path, start: float) -> bytes:
    return run_command(
        "ffmpeg", "-v", "error", "-nostdin", "-ss", f"{start:.3f}",
        "-i", str(video), "-t", str(WINDOW_SECONDS), "-map", "0:a:0",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "-acodec", "pcm_s16le",
        "-f", "s16le", "pipe:1",
    )


def import_isolated_server(work: Path):
    # BASE_DIR resolves from the copied module, so its SQLite and media
    # directories are disposable. No backend startup event is invoked.
    copy = work / "server.py"
    copy.write_bytes((BACKEND / "server.py").read_bytes())
    checkpoint = work / "securelink_final_model"
    checkpoint.mkdir()
    source_checkpoint = BACKEND / checkpoint.name
    for file in source_checkpoint.iterdir():
        if file.is_file():
            os.link(file, checkpoint / file.name)
    sys.path.insert(0, str(BACKEND))
    spec = importlib.util.spec_from_file_location("securelink_replay_server", copy)
    server = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = server
    spec.loader.exec_module(server)
    return server


def measure(server, pcm: bytes, key: str) -> dict:
    import numpy as np

    signal = np.frombuffer(pcm, dtype="<i2").astype(np.float64) / 32768
    levels = {
        "peak_dbfs": round(20 * math.log10(max(float(np.max(np.abs(signal))), 1e-9)), 2),
        "rms_dbfs": round(20 * math.log10(max(float(np.sqrt(np.mean(signal**2))), 1e-9)), 2),
    }
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        start = time.perf_counter()
        result, _ = server.process_audio_buffer(pcm, source="USB")
        asr_ms = (time.perf_counter() - start) * 1000
        assessment = None
        score_ms = None
        if result.transcript and result.status in (
            server.TranscriptionStatus.TRANSCRIBED,
            server.TranscriptionStatus.UNCERTAIN_TRANSCRIPTION,
        ):
            start = time.perf_counter()
            assessment = server.context_engine.evaluate(
                result.transcript, device_id=key, transcription_result=result
            )
            if server.torch.cuda.is_available():
                server.torch.cuda.synchronize()
            score_ms = (time.perf_counter() - start) * 1000

    ctx = getattr(assessment, "context", None)
    return {
        **levels, "decoded_seconds": round(len(pcm) / (2 * SAMPLE_RATE), 4),
        "asr_status": result.status.value,
        "asr_language": result.metrics.get("detected_language"),
        "transcript_word_count": len(result.transcript.split()),
        "asr_ms": round(asr_ms, 3),
        "score_ms": round(score_ms, 3) if score_ms is not None else None,
        "host_ms": round(asr_ms + (score_ms or 0), 3),
        "score": getattr(assessment, "score", None),
        "level": getattr(assessment, "level", None),
        "model_used": getattr(ctx, "model_used", None),
        "human_review": getattr(assessment, "human_review_required", None),
    }


def latency(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "median_ms": None, "p95_ms": None}
    ordered = sorted(values)
    return {
        "n": len(ordered), "median_ms": round(statistics.median(ordered), 3),
        "p95_ms": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "p95_method": "nearest rank",
    }


def summarize(rows: list[dict]) -> dict:
    primary = [row for row in rows if row["run"] == 1]
    outcomes = [row for row in primary if "asr_status" in row]
    scored = [row for row in outcomes if row["score_ms"] is not None]
    pairs = {row["clip_id"]: row for row in outcomes}
    repeated = [row for row in rows if row["run"] == 2 and row["clip_id"] in pairs
                and "asr_status" in row]
    metric_fields = ("asr_status", "score", "level")
    return {
        "unique_attempts": len(primary), "processed": len(outcomes),
        "full_8_second_windows": sum(row["decoded_seconds"] == WINDOW_SECONDS for row in outcomes),
        "failures": sum("error_type" in row for row in primary),
        "asr_statuses": dict(Counter(row["asr_status"] for row in outcomes)),
        "levels": dict(Counter(row["level"] for row in scored)),
        "model_used": sum(row["model_used"] is True for row in scored),
        "all_host_latency": latency([row["host_ms"] for row in outcomes]),
        "accepted_asr_latency": latency([row["asr_ms"] for row in outcomes
                                         if row["asr_status"] == "TRANSCRIBED"]),
        "scoring_latency": latency([row["score_ms"] for row in scored]),
        "scored_host_latency": latency([row["host_ms"] for row in scored]),
        "repeat_pairs": len(repeated),
        "repeat_pairs_with_scores": sum(row["score"] is not None and pairs[row["clip_id"]]["score"] is not None
                                       for row in repeated),
        "repeat_pairs_agree": sum(all(row[k] == pairs[row["clip_id"]][k] for k in metric_fields)
                                  for row in repeated),
    }


def run() -> None:
    os.environ.update({
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
        "SECURELINK_SKIP_STARTUP_MODELS": "false",
        "SECURELINK_USB_AUDIO_DIAGNOSTICS": "0", "ENABLE_NSNET2": "false",
        "PYTHONDONTWRITEBYTECODE": "1", "TF_CPP_MIN_LOG_LEVEL": "3",
    })
    sys.dont_write_bytecode = True
    logging.disable(logging.CRITICAL)
    videos = sorted(VIDEOS.glob("*.mp4"))
    if not videos:
        raise RuntimeError("No simulation MP4 files found")
    sources = [metadata(video) for video in videos]
    rows = []
    with tempfile.TemporaryDirectory(prefix=".securelink-replay-", dir=ROOT) as path:
        work = Path(path).resolve()
        if work.parent != ROOT.resolve():
            raise RuntimeError("Temporary directory is outside the intended workspace")
        server = import_isolated_server(work)
        try:
            if not server.has_whisper or server.context_engine.bert_model is None:
                raise RuntimeError("The replay requires both real local models; no fallback was used")
            weights_path = BACKEND / "securelink_final_model" / "model.safetensors"
            with weights_path.open("rb") as weights:
                weights_sha256 = hashlib.file_digest(weights, "sha256").hexdigest()
            config = {
                "git_head": run_command("git", "-C", str(ROOT), "rev-parse", "HEAD").decode().strip(),
                "source_sha256": {name: hashlib.sha256((BACKEND / name).read_bytes()).hexdigest()
                                  for name in ("server.py", "context_engine.py")},
                "whisper_model": server.WHISPER_MODEL_NAME,
                "whisper_device": server.WHISPER_DEVICE,
                "whisper_compute_type": server.WHISPER_COMPUTE_TYPE,
                "tagalog_checkpoint": "securelink_final_model",
                "tagalog_weights_sha256": weights_sha256,
                "nsnet2_enabled": server.ENABLE_NSNET2,
                "gpu": server.torch.cuda.get_device_name(0) if server.torch.cuda.is_available() else None,
                "faster_whisper_version": importlib.metadata.version("faster-whisper"),
            }
            for video_number, (video, source) in enumerate(zip(videos, sources), 1):
                if video_number == 1:
                    warmup = sample_audio(video, source["duration_s"] / 2 - WINDOW_SECONDS / 2)
                    measure(server, warmup, "warmup")
                for slot in range(1, WINDOWS_PER_VIDEO + 1):
                    center = (slot - 0.5) * source["duration_s"] / WINDOWS_PER_VIDEO
                    start = round(center - WINDOW_SECONDS / 2, 3)
                    key = f"V{video_number:02d}-W{slot:02d}"
                    pcm = sample_audio(video, start)
                    if not pcm:
                        raise RuntimeError(f"{key} did not decode audio")
                    runs = (1, 2) if slot in REPEAT_SLOTS else (1,)
                    for run_no in runs:
                        row = {"clip_id": key, "video": video.name, "start_s": start,
                               "end_s": round(start + WINDOW_SECONDS, 3), "run": run_no}
                        try:
                            row.update(measure(server, pcm, f"{key}-{run_no}"))
                        except Exception as exc:
                            row["error_type"] = type(exc).__name__
                        rows.append(row)
                print(f"Processed {video_number}/{len(videos)} recordings", flush=True)
        finally:
            server.incident_store.close()

    report = {
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "protocol": {
            "input": "48 kHz AAC screen-recording audio decoded to 16 kHz mono PCM",
            "sampling": "Twelve 8-second windows centered in equal time bins per file",
            "repeat_sampling": f"Repeat slots {sorted(REPEAT_SLOTS)} within each video; independent scorer history",
            "warmup": "One untimed midpoint window from the first recording",
            "scope": "Host DSP and ASR, followed by direct ContextEngine scoring where eligible",
            "excluded": ["badge microphone and firmware VAD", "live USB transfer",
                         "full incident dispatch and Flutter rendering", "battery runtime",
                         "independent classification labels and human reference transcripts"],
        },
        "configuration": config,
        "recordings": sources,
        "summary": summarize(rows),
        "by_recording": {video.name: summarize([row for row in rows if row["video"] == video.name])
                         for video in videos},
        "trials": rows,
    }
    result = OUTPUT / "replay_results.json"
    result.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    run()

