"""4-way A/B ASR benchmark across Faster-Whisper model size and NSNet2 toggle.

Reads raw 16 kHz mono PCM16 WAV files captured in ``securelinkdb/ab_samples/``
and evaluates every clip through ``server.py``'s DSP + Faster-Whisper pipeline
for all 4 combinations:
  1. large-v3-turbo (float16) + DSP-only (ENABLE_NSNET2=false)
  2. large-v3-turbo (float16) + NSNet2=true
  3. large-v3 (int8_float16) + DSP-only (ENABLE_NSNET2=false)
  4. large-v3 (int8_float16) + NSNet2=true
"""

from __future__ import annotations

import argparse
import csv
import gc
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable
import wave

import torch

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_SAMPLES_DIR = SCRIPT_DIR / "ab_samples"

TOGGLE_COLUMNS: tuple[tuple[str, str], ...] = (
    ("turbo_dsp", "large-v3-turbo | DSP-only"),
    ("turbo_nsnet2", "large-v3-turbo | NSNet2=true"),
    ("large_v3_dsp", "large-v3 | DSP-only"),
    ("large_v3_nsnet2", "large-v3 | NSNet2=true"),
)


def _configure_stdio_utf8() -> None:
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _ensure_cuda_dll_dirs() -> None:
    if torch.cuda.is_available():
        torch_lib_dir = os.path.join(os.path.dirname(torch.__file__), "lib")
        if os.path.exists(torch_lib_dir):
            try:
                os.add_dll_directory(torch_lib_dir)
            except Exception:
                pass
            os.environ["PATH"] = torch_lib_dir + os.path.pathsep + os.environ.get("PATH", "")


def _load_server_module() -> Any:
    _ensure_cuda_dll_dirs()
    script_dir_str = str(SCRIPT_DIR)
    if script_dir_str not in sys.path:
        sys.path.insert(0, script_dir_str)
    os.environ.setdefault("SECURELINK_SKIP_STARTUP_MODELS", "1")
    import server  # type: ignore
    return server


def _default_whisper_loader(model_name: str, device: str, compute_type: str) -> Any:
    from faster_whisper import WhisperModel  # type: ignore

    return WhisperModel(model_name, device=device, compute_type=compute_type)


def _default_nsnet2_loader() -> Any:
    script_dir_str = str(SCRIPT_DIR)
    if script_dir_str not in sys.path:
        sys.path.insert(0, script_dir_str)
    from nsnet2 import NSNet2Denoiser  # type: ignore

    return NSNet2Denoiser()


def _natural_wav_sort_key(path: Path) -> tuple[int, int, str]:
    stem = path.stem
    m = re.match(r"^(\d+)$", stem)
    if m:
        return (0, int(m.group(1)), path.name.lower())
    return (1, 0, path.name.lower())


def _read_pcm16_wav(wav_path: Path) -> tuple[bytes, float]:
    with wave.open(str(wav_path), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        if channels != 1 or sampwidth != 2 or framerate != 16000:
            raise ValueError(
                f"{wav_path.name} must be 16kHz 16-bit mono PCM (got {framerate}Hz, {sampwidth*8}-bit, ch={channels})"
            )
        pcm_bytes = wf.readframes(wf.getnframes())
    duration_s = len(pcm_bytes) / 32000.0
    return pcm_bytes, duration_s


def _format_result_cell(result: Any) -> tuple[str, str]:
    status_obj = getattr(result, "status", None)
    status_val = getattr(status_obj, "value", str(status_obj or "UNKNOWN"))
    transcript = (getattr(result, "transcript", "") or "").strip()
    reason = (getattr(result, "reason", "") or "").strip()

    if status_val == "TRANSCRIBED":
        return (transcript, status_val)
    if status_val == "UNCERTAIN_TRANSCRIPTION":
        return (f"[UNCERTAIN] {transcript}".strip(), status_val)
    if transcript:
        return (f"[{status_val}] {transcript}", status_val)
    return (f"[{status_val}: {reason}]" if reason else f"[{status_val}]", status_val)


def _unload_whisper_model(server_module: Any, model: Any, torch_module: Any = torch) -> None:
    server_module.whisper_model = None
    server_module.has_whisper = False
    del model
    gc.collect()
    if torch_module is not None and torch_module.cuda.is_available():
        torch_module.cuda.empty_cache()


def _truncate_cell(text: str, max_len: int = 34) -> str:
    clean = " ".join(text.split())
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3] + "..."


def _escape_md_cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")


def _print_table(rows: list[dict[str, Any]], device: str) -> None:
    headers = ["File", "Dur"] + [title for _, title in TOGGLE_COLUMNS]
    display_rows: list[list[str]] = []
    for row in rows:
        cells = [row["file"], f"{row['duration_s']:.2f}s"]
        for key, _ in TOGGLE_COLUMNS:
            entry = row["variants"][key]
            cells.append(f"{_truncate_cell(entry['text'], 30)} ({entry['ms']:.0f}ms)")
        display_rows.append(cells)

    avg_cells = ["AVG", "-"]
    for key, _ in TOGGLE_COLUMNS:
        avg_ms = sum(r["variants"][key]["ms"] for r in rows) / max(len(rows), 1)
        avg_cells.append(f"{avg_ms:.1f} ms avg")
    display_rows.append(avg_cells)

    widths = [len(h) for h in headers]
    for r in display_rows:
        for idx, val in enumerate(r):
            widths[idx] = max(widths[idx], len(val))

    sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"
    fmt = "| " + " | ".join(f"{{:<{w}}}" for w in widths) + " |"

    print(f"\n[AB-BENCH] Device: {device.upper()} | Clips: {len(rows)}")
    print(sep)
    print(fmt.format(*headers))
    print(sep)
    for idx, r in enumerate(display_rows):
        if idx == len(display_rows) - 1:
            print(sep)
        print(fmt.format(*r))
    print(sep + "\n")


def _write_markdown(
    output_path: Path,
    rows: list[dict[str, Any]],
    *,
    device: str,
    model_specs: list[tuple[str, str, str]],
    server_module: Any,
) -> None:
    lines: list[str] = [
        "# SecureLink 4-Way ASR A/B Benchmark Results",
        "",
        f"- **Device:** `{device.upper()}`",
        f"- **Files Evaluated:** `{len(rows)}`",
        f"- **Models Tested:** `{model_specs[0][0]} ({model_specs[0][1]})` vs `{model_specs[1][0]} ({model_specs[1][1]})`",
        f"- **Decoding Params:** `language=\"tl\"`, `beam_size=5`, `temperature=0.0`, `condition_on_previous_text=False`, `vad_filter=True`",
        f"- **Prompt:** `{server_module.INITIAL_TAGALOG_PROMPT}`",
        f"- **Hotwords:** `{server_module.TAGALOG_HOTWORDS}`",
        "",
        "| File | Dur (s) | " + " | ".join(title for _, title in TOGGLE_COLUMNS) + " |",
        "| --- | ---: | " + " | ".join("---" for _ in TOGGLE_COLUMNS) + " |",
    ]
    for row in rows:
        cols = [f"`{row['file']}`", f"{row['duration_s']:.2f}"]
        for key, _ in TOGGLE_COLUMNS:
            entry = row["variants"][key]
            cols.append(f"{_escape_md_cell(entry['text'])} *( {entry['ms']:.1f} ms )*")
        lines.append("| " + " | ".join(cols) + " |")

    avg_cols = ["**Average Latency**", "-"]
    for key, _ in TOGGLE_COLUMNS:
        avg_ms = sum(r["variants"][key]["ms"] for r in rows) / max(len(rows), 1)
        avg_cols.append(f"**{avg_ms:.1f} ms**")
    lines.append("| " + " | ".join(avg_cols) + " |")
    lines.append("")

    output_path.write_text("\n".join(lines), encoding="utf-8")


def _write_csv(output_path: Path, rows: list[dict[str, Any]]) -> None:
    fieldnames = [
        "file",
        "duration_s",
        "turbo_dsp_transcript",
        "turbo_dsp_status",
        "turbo_dsp_ms",
        "turbo_nsnet2_transcript",
        "turbo_nsnet2_status",
        "turbo_nsnet2_ms",
        "large_v3_dsp_transcript",
        "large_v3_dsp_status",
        "large_v3_dsp_ms",
        "large_v3_nsnet2_transcript",
        "large_v3_nsnet2_status",
        "large_v3_nsnet2_ms",
    ]
    with open(output_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            flat: dict[str, Any] = {
                "file": row["file"],
                "duration_s": round(row["duration_s"], 3),
            }
            for key, _ in TOGGLE_COLUMNS:
                entry = row["variants"][key]
                flat[f"{key}_transcript"] = entry["text"]
                flat[f"{key}_status"] = entry["status"]
                flat[f"{key}_ms"] = round(entry["ms"], 1)
            writer.writerow(flat)


def run_benchmark(
    samples_dir: Path | str | None = None,
    *,
    server_module: Any = None,
    whisper_loader: Callable[[str, str, str], Any] | None = None,
    nsnet2_loader: Callable[[], Any] | None = None,
    device: str | None = None,
) -> dict[str, Any]:
    target_dir = Path(samples_dir) if samples_dir is not None else DEFAULT_SAMPLES_DIR
    wav_files = (
        sorted(target_dir.glob("*.wav"), key=_natural_wav_sort_key)
        if target_dir.is_dir()
        else []
    )
    if not wav_files:
        print(f"[AB-BENCH] No .wav files found in {target_dir}.")
        print("[AB-BENCH] Start server.py with SAVE_AB_SAMPLES=true first to capture sample clips.")
        return {"files": [], "rows": [], "md_path": None, "csv_path": None}

    srv = server_module if server_module is not None else _load_server_module()
    load_whisper = whisper_loader if whisper_loader is not None else _default_whisper_loader
    load_nsnet2 = nsnet2_loader if nsnet2_loader is not None else _default_nsnet2_loader
    target_device = device or ("cuda" if torch.cuda.is_available() else "cpu")

    clips: list[tuple[str, bytes, float]] = []
    for wav_path in wav_files:
        pcm_bytes, duration_s = _read_pcm16_wav(wav_path)
        clips.append((wav_path.name, pcm_bytes, duration_s))

    rows_by_file: dict[str, dict[str, Any]] = {
        filename: {
            "file": filename,
            "duration_s": duration_s,
            "variants": {},
        }
        for filename, _, duration_s in clips
    }

    saved_state = (
        srv.ENABLE_NSNET2,
        srv.has_nsnet2,
        srv.nsnet2_denoiser,
        srv.has_whisper,
        srv.whisper_model,
    )

    model_groups = [
        ("large-v3-turbo", "turbo_dsp", "turbo_nsnet2"),
        ("large-v3", "large_v3_dsp", "large_v3_nsnet2"),
    ]
    model_specs: list[tuple[str, str, str]] = []

    nsnet2_instance = None
    nsnet2_error: str | None = None
    try:
        nsnet2_instance = load_nsnet2()
    except Exception as exc:
        nsnet2_error = str(exc)
        print(f"[AB-BENCH-WARN] Failed to load NSNet2Denoiser: {exc}")

    try:
        for requested_model, dsp_key, nsnet_key in model_groups:
            resolved_model, resolved_compute = srv._resolve_whisper_config(
                target_device, requested_model, ""
            )
            model_specs.append((resolved_model, resolved_compute, target_device))
            print(
                f"[AB-BENCH] Loading Faster-Whisper ({resolved_model}) "
                f"on {target_device.upper()} ({resolved_compute})..."
            )
            model_obj = load_whisper(resolved_model, target_device, resolved_compute)
            srv.whisper_model = model_obj
            srv.has_whisper = True

            try:
                for variant_key, enable_nsnet2 in ((dsp_key, False), (nsnet_key, True)):
                    srv.ENABLE_NSNET2 = enable_nsnet2
                    if enable_nsnet2 and nsnet2_instance is not None:
                        srv.has_nsnet2 = True
                        srv.nsnet2_denoiser = nsnet2_instance
                    else:
                        srv.has_nsnet2 = False
                        srv.nsnet2_denoiser = None

                    for filename, pcm_bytes, _ in clips:
                        if enable_nsnet2 and nsnet2_instance is None:
                            rows_by_file[filename]["variants"][variant_key] = {
                                "text": f"[NSNET2_UNAVAILABLE: {nsnet2_error or 'not loaded'}]",
                                "status": "NSNET2_UNAVAILABLE",
                                "ms": 0.0,
                            }
                            continue

                        t0 = time.perf_counter()
                        result, _ = srv.process_audio_buffer(pcm_bytes)
                        elapsed_ms = (time.perf_counter() - t0) * 1000.0
                        display_text, status_val = _format_result_cell(result)
                        rows_by_file[filename]["variants"][variant_key] = {
                            "text": display_text,
                            "status": status_val,
                            "ms": elapsed_ms,
                        }
            finally:
                _unload_whisper_model(srv, model_obj, torch_module=torch)
                model_obj = None
    finally:
        (
            srv.ENABLE_NSNET2,
            srv.has_nsnet2,
            srv.nsnet2_denoiser,
            srv.has_whisper,
            srv.whisper_model,
        ) = saved_state

    ordered_rows = [rows_by_file[name] for name, _, _ in clips]
    md_path = target_dir / "ab_results.md"
    csv_path = target_dir / "ab_results.csv"

    _print_table(ordered_rows, target_device)
    _write_markdown(
        md_path,
        ordered_rows,
        device=target_device,
        model_specs=model_specs,
        server_module=srv,
    )
    _write_csv(csv_path, ordered_rows)
    print(f"[AB-BENCH] Wrote Markdown report -> {md_path}")
    print(f"[AB-BENCH] Wrote CSV report      -> {csv_path}")

    return {
        "files": [name for name, _, _ in clips],
        "rows": ordered_rows,
        "md_path": str(md_path),
        "csv_path": str(csv_path),
        "model_specs": model_specs,
    }


def main(argv: list[str] | None = None) -> int:
    _configure_stdio_utf8()
    parser = argparse.ArgumentParser(
        description="Run a 4-way Faster-Whisper + NSNet2 A/B benchmark on captured WAV clips."
    )
    parser.add_argument(
        "--samples-dir",
        type=Path,
        default=DEFAULT_SAMPLES_DIR,
        help=f"Directory containing captured PCM16 16kHz mono WAVs (default: {DEFAULT_SAMPLES_DIR})",
    )
    args = parser.parse_args(argv)
    run_benchmark(args.samples_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
