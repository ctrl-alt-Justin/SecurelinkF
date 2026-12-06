#!/usr/bin/env python3
"""
Summarize live-audio benchmark JSON reports across distances into a Markdown report.

Reads `eval/reports/live_audio_<distance>.json` for 0.3m, 1.0m, 1.8m (or custom
distances) and outputs `eval/reports/live_audio_benchmark_summary.md`.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SEVERITY_LEVELS = ("NORMAL", "WARNING", "THREAT", "DANGER")
HARMFUL_LEVELS = frozenset({"THREAT", "DANGER"})
DEFAULT_DISTANCES = ("0.3m", "1.0m", "1.8m")
DEFAULT_REPORTS_DIR = REPO_ROOT / "eval" / "reports"
DEFAULT_OUTPUT_PATH = DEFAULT_REPORTS_DIR / "live_audio_benchmark_summary.md"


def _fmt_pct(val: Optional[float]) -> str:
    if val is None:
        return "N/A"
    return f"{val * 100.0:.1f}%"


def _fmt_num(val: Optional[float], decimals: int = 1) -> str:
    if val is None:
        return "N/A"
    return f"{val:.{decimals}f}"


def _fmt_wer(val: Optional[float]) -> str:
    if val is None:
        return "N/A"
    return f"{val:.3f} ({val * 100.0:.1f}%)"


def _md_escape(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def compute_stage_latency_stats(values: Sequence[float]) -> Dict[str, Optional[float]]:
    """Compute Mean, Median (statistics.median), p95, and Max in milliseconds."""
    if not values:
        return {"count": 0, "mean_ms": None, "median_ms": None, "p95_ms": None, "max_ms": None}
    ordered = sorted(float(v) for v in values)
    n = len(ordered)
    p95_idx = min(n - 1, max(0, int(math.ceil(0.95 * n)) - 1))
    return {
        "count": n,
        "mean_ms": round(statistics.mean(ordered), 2),
        "median_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(ordered[p95_idx], 2),
        "max_ms": round(ordered[-1], 2),
    }


def summarize_distance_report(report: Dict[str, Any]) -> Dict[str, Any]:
    """Compute all capture, ASR, WER, classification, FPR, confusion, and latency metrics."""
    trials: List[Dict[str, Any]] = list(report.get("trials") or [])
    distance = str(report.get("distance") or "unknown")
    noise_condition = str(report.get("noise_condition") or "unknown")

    total_trials = len(trials)
    usb_complete_count = sum(1 for t in trials if bool(t.get("usb_complete")))
    captured_trials = [
        t for t in trials if float(t.get("audio_duration_s") or 0.0) > 0.0 or t.get("wav_path")
    ]
    captured_count = len(captured_trials)
    first_attempt_count = sum(
        1
        for t in trials
        if bool(t.get("usb_complete")) and int(t.get("missed_vad_attempts", 0)) == 0
    )
    missed_vad_total = sum(int(t.get("missed_vad_attempts", 0)) for t in trials)
    vad_stats = report.get("vad_capture_stats") or {}
    if vad_stats.get("interrupted_usb_streams_total") is not None:
        interrupted_total = int(vad_stats.get("interrupted_usb_streams_total") or 0)
    else:
        interrupted_total = sum(int(t.get("interrupted_usb_streams", 0)) for t in trials)
    stream_denom = usb_complete_count + interrupted_total
    stream_completion_rate = (
        round(usb_complete_count / stream_denom, 4) if stream_denom > 0 else None
    )

    asr_status_counts: Counter = Counter(str(t.get("asr_status") or "UNKNOWN") for t in trials)
    accepted_count = asr_status_counts.get("TRANSCRIBED", 0)
    uncertain_count = asr_status_counts.get("UNCERTAIN_TRANSCRIPTION", 0)
    rejected_count = asr_status_counts.get("TRANSCRIPTION_REJECTED", 0)
    no_speech_count = asr_status_counts.get("NO_SPEECH", 0)

    all_wers = [float(t["wer"]) for t in trials if t.get("wer") is not None]
    accepted_wers = [
        float(t["wer"])
        for t in trials
        if t.get("asr_status") == "TRANSCRIBED" and t.get("wer") is not None
    ]

    # 4-class confusion matrix & accuracy
    confusion: Dict[str, Dict[str, int]] = {
        exp: {pred: 0 for pred in SEVERITY_LEVELS} for exp in SEVERITY_LEVELS
    }
    four_class_correct = 0
    for t in trials:
        exp = str(t.get("expected_level") or "NORMAL")
        pred = str(t.get("predicted_level") or "NORMAL")
        if exp in confusion and pred in confusion[exp]:
            confusion[exp][pred] += 1
        if exp == pred:
            four_class_correct += 1

    # Binary Harmful (THREAT/DANGER) vs Non-Harmful (NORMAL/WARNING)
    tp = fp = fn = tn = 0
    normal_total = 0
    normal_harmful_fp = 0
    normal_any_escalation = 0

    for t in trials:
        exp = str(t.get("expected_level") or "NORMAL")
        pred = str(t.get("predicted_level") or "NORMAL")
        exp_harm = exp in HARMFUL_LEVELS
        pred_harm = pred in HARMFUL_LEVELS

        if exp_harm and pred_harm:
            tp += 1
        elif not exp_harm and pred_harm:
            fp += 1
        elif exp_harm and not pred_harm:
            fn += 1
        else:
            tn += 1

        if exp == "NORMAL":
            normal_total += 1
            if pred in HARMFUL_LEVELS:
                normal_harmful_fp += 1
            if pred != "NORMAL":
                normal_any_escalation += 1

    binary_accuracy = (tp + tn) / total_trials if total_trials > 0 else None
    binary_precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    binary_recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    binary_f1 = (
        (2.0 * binary_precision * binary_recall / (binary_precision + binary_recall))
        if (binary_precision + binary_recall) > 0
        else 0.0
    )

    # Latency over processed/captured trials (excludes pure uncaptured 0ms skips)
    latency_trials = captured_trials if captured_trials else [t for t in trials if float(t.get("total_ms") or 0.0) > 0.0]
    latencies = {
        stage: compute_stage_latency_stats([float(t.get(stage) or 0.0) for t in latency_trials])
        for stage in ("dsp_ms", "asr_ms", "context_ms", "total_ms")
    }

    return {
        "distance": distance,
        "noise_condition": noise_condition,
        "generated_at_utc": report.get("generated_at_utc"),
        "pipeline_metadata": report.get("pipeline_metadata") or {},
        "total_trials": total_trials,
        "captured_count": captured_count,
        "usb_complete_count": usb_complete_count,
        "usb_completion_rate": round(usb_complete_count / total_trials, 4) if total_trials else None,
        "first_attempt_count": first_attempt_count,
        "first_attempt_rate": round(first_attempt_count / total_trials, 4) if total_trials else None,
        "missed_vad_attempts_total": missed_vad_total,
        "interrupted_usb_streams_total": interrupted_total,
        "stream_completion_rate": stream_completion_rate,
        "asr_accepted_count": accepted_count,
        "asr_acceptance_rate_all": round(accepted_count / total_trials, 4) if total_trials else None,
        "asr_acceptance_rate_captured": round(accepted_count / captured_count, 4) if captured_count else None,
        "asr_status_counts": {
            "TRANSCRIBED": accepted_count,
            "UNCERTAIN_TRANSCRIPTION": uncertain_count,
            "TRANSCRIPTION_REJECTED": rejected_count,
            "NO_SPEECH": no_speech_count,
        },
        "mean_wer": round(statistics.mean(all_wers), 4) if all_wers else None,
        "median_wer": round(statistics.median(all_wers), 4) if all_wers else None,
        "accepted_mean_wer": round(statistics.mean(accepted_wers), 4) if accepted_wers else None,
        "accepted_median_wer": round(statistics.median(accepted_wers), 4) if accepted_wers else None,
        "four_class_correct": four_class_correct,
        "four_class_accuracy": round(four_class_correct / total_trials, 4) if total_trials else None,
        "binary_confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "binary_accuracy": round(binary_accuracy, 4) if binary_accuracy is not None else None,
        "binary_precision": round(binary_precision, 4) if total_trials else None,
        "binary_recall": round(binary_recall, 4) if total_trials else None,
        "binary_f1": round(binary_f1, 4) if total_trials else None,
        "normal_total": normal_total,
        "normal_harmful_fp": normal_harmful_fp,
        "normal_harmful_fpr": round(normal_harmful_fp / normal_total, 4) if normal_total else None,
        "normal_any_escalation_count": normal_any_escalation,
        "normal_any_escalation_rate": round(normal_any_escalation / normal_total, 4) if normal_total else None,
        "confusion_matrix": confusion,
        "latencies": latencies,
        "trials": trials,
    }


def _render_confusion_matrix_md(cm: Dict[str, Dict[str, int]]) -> List[str]:
    lines = [
        "| Expected \\ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | Row Total |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    col_totals = {lvl: 0 for lvl in SEVERITY_LEVELS}
    grand_total = 0
    for exp in SEVERITY_LEVELS:
        row_vals = [cm.get(exp, {}).get(pred, 0) for pred in SEVERITY_LEVELS]
        for pred, val in zip(SEVERITY_LEVELS, row_vals):
            col_totals[pred] += val
            grand_total += val
        row_sum = sum(row_vals)
        lines.append(
            f"| `{exp}` | {row_vals[0]} | {row_vals[1]} | {row_vals[2]} | {row_vals[3]} | {row_sum} |"
        )
    lines.append(
        f"| **Col Total** | {col_totals['NORMAL']} | {col_totals['WARNING']} | "
        f"{col_totals['THREAT']} | {col_totals['DANGER']} | **{grand_total}** |"
    )
    return lines


def render_markdown_summary(
    distance_summaries: Sequence[Dict[str, Any]],
    missing_distances: Sequence[str] = (),
) -> str:
    """Render the multi-distance live-audio benchmark Markdown report."""
    lines: List[str] = [
        "# SecureLink V4 Live-Audio USB Benchmark Summary",
        "",
    ]

    if missing_distances:
        lines.append(
            f"> **Missing distance reports (not yet run):** {', '.join(f'`live_audio_{d}.json`' for d in missing_distances)}"
        )
        lines.append("")

    if not distance_summaries:
        lines.append("No `live_audio_<distance>.json` benchmark reports found.")
        return "\n".join(lines) + "\n"

    # 1. Cross-distance overview table
    lines.extend(
        [
            "## 1. Cross-Distance Overview",
            "",
            "| Distance | Noise | Trials | USB Complete | Interrupted Streams (Raw Rate) | Missed VAD Retries | ASR Accepted | Mean WER | Median WER | 4-Class Acc | Binary Acc | Binary P / R / F1 | FPR (`NORMAL` -> Harmful) | Total Latency Mean / Med / p95 (ms) |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---|",
        ]
    )

    for s in distance_summaries:
        tot_lat = s["latencies"]["total_ms"]
        prf = f"{_fmt_pct(s['binary_precision'])} / {_fmt_pct(s['binary_recall'])} / {_fmt_num(s['binary_f1'], 3)}"
        lat_str = (
            f"{_fmt_num(tot_lat['mean_ms'])} / {_fmt_num(tot_lat['median_ms'])} / {_fmt_num(tot_lat['p95_ms'])}"
        )
        lines.append(
            f"| `{s['distance']}` | `{s['noise_condition']}` | {s['total_trials']} | "
            f"{s['usb_complete_count']}/{s['total_trials']} ({_fmt_pct(s['usb_completion_rate'])}) | "
            f"{s['interrupted_usb_streams_total']} ({_fmt_pct(s['stream_completion_rate'])}) | "
            f"{s['missed_vad_attempts_total']} | "
            f"{s['asr_accepted_count']}/{s['total_trials']} ({_fmt_pct(s['asr_acceptance_rate_all'])}) | "
            f"{_fmt_wer(s['mean_wer'])} | {_fmt_wer(s['median_wer'])} | "
            f"{_fmt_pct(s['four_class_accuracy'])} | {_fmt_pct(s['binary_accuracy'])} | "
            f"{prf} | {s['normal_harmful_fp']}/{s['normal_total']} ({_fmt_pct(s['normal_harmful_fpr'])}) | "
            f"{lat_str} |"
        )

    # 2. Per-distance detailed breakdown
    for idx, s in enumerate(distance_summaries, start=2):
        lines.extend(
            [
                "",
                f"## {idx}. Distance `{s['distance']}` (`noise={s['noise_condition']}`)",
                "",
                "### Core Metrics",
                "",
                "| Metric | Value | Notes |",
                "|---|---|---|",
                f"| Capture / USB Completion Rate | `{s['usb_complete_count']}/{s['total_trials']}` ({_fmt_pct(s['usb_completion_rate'])}) | First-attempt capture: `{s['first_attempt_count']}/{s['total_trials']}` ({_fmt_pct(s['first_attempt_rate'])}); logged missed VAD retries: `{s['missed_vad_attempts_total']}`; USB re-handshake interruptions: `{s['interrupted_usb_streams_total']}` (raw stream completion `{_fmt_pct(s['stream_completion_rate'])}`) |",
                f"| ASR Acceptance Rate (`TRANSCRIBED`) | `{s['asr_accepted_count']}/{s['total_trials']}` ({_fmt_pct(s['asr_acceptance_rate_all'])}) | Over captured clips: {_fmt_pct(s['asr_acceptance_rate_captured'])}; status counts: {s['asr_status_counts']} |",
                f"| Word Error Rate (All Trials) | Mean `{_fmt_num(s['mean_wer'], 4)}` / Median `{_fmt_num(s['median_wer'], 4)}` | Accepted-only WER: Mean `{_fmt_num(s['accepted_mean_wer'], 4)}` / Median `{_fmt_num(s['accepted_median_wer'], 4)}` |",
                f"| 4-Class Severity Accuracy | `{s['four_class_correct']}/{s['total_trials']}` ({_fmt_pct(s['four_class_accuracy'])}) | Classes: `NORMAL`, `WARNING`, `THREAT`, `DANGER` |",
                f"| Binary Harmful (`THREAT`/`DANGER`) vs. Non-Harmful (`NORMAL`/`WARNING`) | Acc `{_fmt_pct(s['binary_accuracy'])}`, P `{_fmt_pct(s['binary_precision'])}`, R `{_fmt_pct(s['binary_recall'])}`, F1 `{_fmt_num(s['binary_f1'], 4)}` | TP={s['binary_confusion']['tp']}, FP={s['binary_confusion']['fp']}, FN={s['binary_confusion']['fn']}, TN={s['binary_confusion']['tn']} |",
                f"| False Positive Rate on `NORMAL` | Harmful FPR `{s['normal_harmful_fp']}/{s['normal_total']}` ({_fmt_pct(s['normal_harmful_fpr'])}) | Any escalation (`WARNING`/`THREAT`/`DANGER`) on `NORMAL`: `{s['normal_any_escalation_count']}/{s['normal_total']}` ({_fmt_pct(s['normal_any_escalation_rate'])}) |",
                "",
                "### Per-Stage Latency (ms)",
                "",
                "| Stage | N | Mean (ms) | Median (ms) | p95 (ms) | Max (ms) |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )

        for stage_key, label in (
            ("dsp_ms", "Host DSP (DC/HPF + Norm)"),
            ("asr_ms", "Faster-Whisper ASR"),
            ("context_ms", "ContextEngine + TagalogBERT"),
            ("total_ms", "Total Host Pipeline"),
        ):
            st = s["latencies"][stage_key]
            lines.append(
                f"| {label} | {st['count']} | {_fmt_num(st['mean_ms'], 2)} | "
                f"{_fmt_num(st['median_ms'], 2)} | {_fmt_num(st['p95_ms'], 2)} | {_fmt_num(st['max_ms'], 2)} |"
            )

        lines.extend(["", "### 4x4 Severity Confusion Matrix", ""])
        lines.extend(_render_confusion_matrix_md(s["confusion_matrix"]))

        lines.extend(
            [
                "",
                "### Per-Trial Results",
                "",
                "| Trial | Lang | USB OK | Missed VAD | Dur (s) | ASR Status | Reference | ASR Transcript | WER | Exp | Pred | Score | DSP (ms) | ASR (ms) | Ctx (ms) | Total (ms) |",
                "|---|---|---|---:|---:|---|---|---|---:|---|---|---:|---:|---:|---:|---:|",
            ]
        )

        for t in s["trials"]:
            lines.append(
                f"| `{t.get('trial_id')}` | `{t.get('language')}` | "
                f"{'YES' if t.get('usb_complete') else 'NO'} | {int(t.get('missed_vad_attempts', 0))} | "
                f"{_fmt_num(t.get('audio_duration_s'), 2)} | `{t.get('asr_status')}` | "
                f"{_md_escape(str(t.get('reference_text') or ''))} | "
                f"{_md_escape(str(t.get('asr_transcript') or ''))} | "
                f"{_fmt_num(t.get('wer'), 3)} | `{t.get('expected_level')}` | "
                f"`{t.get('predicted_level')}` | {_fmt_num(t.get('predicted_score'), 1)} | "
                f"{_fmt_num(t.get('dsp_ms'), 1)} | {_fmt_num(t.get('asr_ms'), 1)} | "
                f"{_fmt_num(t.get('context_ms'), 1)} | {_fmt_num(t.get('total_ms'), 1)} |"
            )

    return "\n".join(lines) + "\n"


def discover_distance_files(
    reports_dir: Path,
    distances: Optional[Iterable[str]] = None,
) -> tuple[List[Path], List[str]]:
    requested = list(distances) if distances is not None else list(DEFAULT_DISTANCES)
    found: List[Path] = []
    missing: List[str] = []
    seen: set[Path] = set()

    for dist in requested:
        candidate = reports_dir / f"live_audio_{dist}.json"
        if candidate.exists():
            found.append(candidate)
            seen.add(candidate.resolve())
        else:
            missing.append(dist)

    if distances is None and reports_dir.exists():
        for extra in sorted(reports_dir.glob("live_audio_*.json")):
            if extra.resolve() not in seen:
                found.append(extra)
                seen.add(extra.resolve())

    return found, missing


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Aggregate live-audio benchmark JSON files into a Markdown summary."
    )
    parser.add_argument(
        "--reports-dir",
        type=Path,
        default=DEFAULT_REPORTS_DIR,
        help="Directory containing live_audio_<distance>.json files.",
    )
    parser.add_argument(
        "--distances",
        nargs="+",
        default=None,
        help="Specific distances to summarize (default: 0.3m 1.0m 1.8m plus any extra live_audio_*.json).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="Destination Markdown report path.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_arg_parser().parse_args(argv)
    files, missing = discover_distance_files(args.reports_dir, args.distances)
    summaries: List[Dict[str, Any]] = []
    for fpath in files:
        with open(fpath, "r", encoding="utf-8") as f:
            report = json.load(f)
        summaries.append(summarize_distance_report(report))

    md = render_markdown_summary(summaries, missing_distances=missing)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(md, encoding="utf-8")
    print(f"[DONE] Wrote live-audio summary ({len(summaries)} distance report(s)) -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
