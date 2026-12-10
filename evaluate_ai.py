"""Standalone SecureLink AI Model Evaluation Script (Unified 4-Level Taxonomy).

Supports:
  - Text-Only Mode (--mode text): evaluates Stage 1 (TagalogBERT + ContextEngine v4_score)
    on a labeled CSV (`text,true_label`) with zero Gemini API calls.
  - End-to-End Audio Mode (--mode audio): evaluates labeled WAV clips against
    Faster-Whisper -> Stage 1 -> Stage 2 Gemini across unified 4-level classes
    (NORMAL, WARNING, THREAT, DANGER), supporting paired A/B execution:
      - Run A (Stage 1 Only, STAGE2_ENABLED=False)
      - Run B (Stage 1 + Stage 2 Gemini, STAGE2_ENABLED=True)

Exports JSON metrics (`eval_results_4level.json`), per-sample CSV (`eval_report_4level.csv`),
and an IMRaD-ready Markdown comparison (`STAGE2_4LEVEL_SUMMARY.md`).
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
import os
import re
import statistics
import sys
import time
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if torch.cuda.is_available():
        torch_lib_dir = os.path.join(os.path.dirname(torch.__file__), "lib")
        if os.path.exists(torch_lib_dir):
            try:
                os.add_dll_directory(torch_lib_dir)
            except Exception:
                pass

REPO_ROOT = Path(__file__).resolve().parent
SECURELINK_DIR = REPO_ROOT / "securelinkdb"
for _p in (str(REPO_ROOT), str(SECURELINK_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from eval.metrics import compute_wer  # noqa: E402

CLASSES = ["NORMAL", "WARNING", "THREAT", "DANGER"]
POSITIVE_HARMFUL_CLASSES = {"THREAT", "DANGER"}


def normalize_label(raw: Any) -> str:
    """Map dataset / backend labels into unified 4-class taxonomy: NORMAL, WARNING, THREAT, DANGER."""
    val = str(raw or "").strip().upper()
    if val in ("NORMAL", "SAFE", "ORDINARY", "BENIGN", "0"):
        return "NORMAL"
    if val in ("WARNING", "WARN", "1"):
        return "WARNING"
    if val in ("THREAT", "2"):
        return "THREAT"
    if val in ("DANGER", "3"):
        return "DANGER"
    raise ValueError(
        f"Unsupported label {raw!r}; expected one of NORMAL, WARNING, THREAT, DANGER (or SAFE)."
    )


def parse_bool_flag(raw: Any) -> bool:
    """Parse boolean CSV cells safely."""
    if isinstance(raw, bool):
        return raw
    text = str(raw or "").strip().lower()
    return text in ("1", "true", "yes", "y")


def stage1_to_4class(score: float, level: Any = None, category: str = "Conversational") -> str:
    """Map Stage 1 (v4_score, v4_level, category) into NORMAL, WARNING, THREAT, or DANGER."""
    lvl = str(level or "").strip().upper()
    if lvl in CLASSES:
        return lvl
    s = float(score)
    if s >= 8.0:
        return "DANGER"
    if s >= 4.0:
        return "THREAT"
    if s >= 2.0 or (category or "Conversational") != "Conversational":
        return "WARNING"
    return "NORMAL"


def _safe_percentile(values: Sequence[float], pct: float) -> float:
    if not values:
        return 0.0
    return round(float(np.percentile(np.asarray(values, dtype=np.float64), pct)), 2)


def _safe_mean(values: Sequence[float]) -> Optional[float]:
    if not values:
        return None
    return round(float(sum(values) / len(values)), 4)


def _safe_median(values: Sequence[float]) -> Optional[float]:
    if not values:
        return None
    return round(float(statistics.median(values)), 4)


def compute_metrics_bundle(sample_rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute 4-class metrics, binary harmful metrics, FPR/FNR, ASR/WER, and Stage 2 stats."""
    rows = list(sample_rows)
    y_true = [r["true_label"] for r in rows]
    y_pred = [r["pred_label"] for r in rows]
    latencies_ms = [float(r["latency_ms"]) for r in rows]
    gate_flags = [bool(r["stage2_gate"]) for r in rows]

    total = len(rows)
    acc = float(accuracy_score(y_true, y_pred)) if total else 0.0
    macro_p, macro_r, macro_f1, _ = (
        precision_recall_fscore_support(y_true, y_pred, labels=CLASSES, average="macro", zero_division=0)
        if total
        else (0.0, 0.0, 0.0, None)
    )
    weighted_f1 = (
        float(f1_score(y_true, y_pred, labels=CLASSES, average="weighted", zero_division=0))
        if total
        else 0.0
    )
    cm = confusion_matrix(y_true, y_pred, labels=CLASSES) if total else np.zeros((4, 4), dtype=int)
    prec, rec, f1_arr, supp = (
        precision_recall_fscore_support(y_true, y_pred, labels=CLASSES, zero_division=0)
        if total
        else (np.zeros(4), np.zeros(4), np.zeros(4), np.zeros(4, dtype=int))
    )

    per_class: Dict[str, Dict[str, Any]] = {}
    for idx, cls in enumerate(CLASSES):
        per_class[cls] = {
            "precision": round(float(prec[idx]), 4),
            "recall": round(float(rec[idx]), 4),
            "f1": round(float(f1_arr[idx]), 4),
            "support": int(supp[idx]),
        }

    # Binary Harmful Analysis: Positive = THREAT/DANGER, Negative = NORMAL/WARNING
    bin_true = [1 if lbl in POSITIVE_HARMFUL_CLASSES else 0 for lbl in y_true]
    bin_pred = [1 if lbl in POSITIVE_HARMFUL_CLASSES else 0 for lbl in y_pred]
    if total:
        bin_acc = float(accuracy_score(bin_true, bin_pred))
        b_prec, b_rec, b_f1, _ = precision_recall_fscore_support(
            bin_true, bin_pred, pos_label=1, average="binary", zero_division=0
        )
    else:
        bin_acc, b_prec, b_rec, b_f1 = 0.0, 0.0, 0.0, 0.0

    # NORMAL False Positive Rate: true NORMAL predicted != NORMAL
    normal_rows = [r for r in rows if r["true_label"] == "NORMAL"]
    normal_total = len(normal_rows)
    normal_fp = sum(1 for r in normal_rows if r["pred_label"] != "NORMAL")
    normal_fpr: Optional[float] = round(normal_fp / normal_total, 4) if normal_total > 0 else None

    # Playful Banter False Positive Rate: is_banter == True predicted != NORMAL
    banter_rows = [r for r in rows if r.get("is_banter")]
    banter_total = len(banter_rows)
    banter_fp = sum(1 for r in banter_rows if r["pred_label"] != "NORMAL")
    banter_fpr: Optional[float] = round(banter_fp / banter_total, 4) if banter_total > 0 else None

    # DANGER False Negative Rate: true DANGER predicted != DANGER
    danger_rows = [r for r in rows if r["true_label"] == "DANGER"]
    danger_total = len(danger_rows)
    danger_fn = sum(1 for r in danger_rows if r["pred_label"] != "DANGER")
    danger_fnr: Optional[float] = round(danger_fn / danger_total, 4) if danger_total > 0 else None

    # Custom slang accuracy slice
    slang_rows = [r for r in rows if r.get("has_custom_slang")]
    slang_total = len(slang_rows)
    slang_correct = sum(1 for r in slang_rows if r["pred_label"] == r["true_label"])
    slang_acc: Optional[float] = round(slang_correct / slang_total, 4) if slang_total > 0 else None

    # ASR Acceptance Rate & WER metrics (for clips with status / transcript_ref)
    asr_statuses = [str(r.get("asr_status") or "") for r in rows if r.get("asr_status")]
    asr_total = len(asr_statuses)
    asr_transcribed = sum(1 for s in asr_statuses if s == "TRANSCRIBED")
    asr_uncertain = sum(1 for s in asr_statuses if s == "UNCERTAIN_TRANSCRIPTION")
    asr_rejected = asr_total - asr_transcribed - asr_uncertain
    asr_acceptance_rate_pct: Optional[float] = (
        round(100.0 * asr_transcribed / asr_total, 2) if asr_total > 0 else None
    )

    all_wers: List[float] = []
    accepted_wers: List[float] = []
    for r in rows:
        ref = (r.get("transcript_ref") or "").strip()
        if not ref:
            continue
        w = r.get("wer")
        if w is None:
            w = compute_wer(ref, str(r.get("effective_transcript") or r.get("transcript") or ""))
        if w is not None:
            all_wers.append(float(w))
            if r.get("asr_status") == "TRANSCRIBED":
                accepted_wers.append(float(w))

    # Stage 2 operational telemetry
    triggered_count = sum(1 for g in gate_flags if g)
    gate_rate_pct = round(100.0 * triggered_count / total, 2) if total else 0.0
    verified_count = sum(1 for r in rows if r.get("stage2_status") == "VERIFIED")
    failed_fallback_count = sum(1 for r in rows if r.get("stage2_status") == "FAILED_FALLBACK")
    model_counts = dict(
        sorted(
            Counter(
                str(r["stage2_model"])
                for r in rows
                if r.get("stage2_status") == "VERIFIED" and r.get("stage2_model")
            ).items()
        )
    )

    avg_latency_ms = round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0
    median_latency_ms = round(float(statistics.median(latencies_ms)), 2) if latencies_ms else 0.0
    p95_latency_ms = _safe_percentile(latencies_ms, 95)

    report_text = (
        classification_report(
            y_true,
            y_pred,
            labels=CLASSES,
            target_names=CLASSES,
            digits=4,
            zero_division=0,
        )
        if total
        else "(no samples)"
    )

    return {
        "total_samples": total,
        "accuracy": round(acc, 4),
        "macro_precision": round(float(macro_p), 4),
        "macro_recall": round(float(macro_r), 4),
        "macro_f1": round(float(macro_f1), 4),
        "weighted_f1": round(weighted_f1, 4),
        "binary_harmful": {
            "accuracy": round(bin_acc, 4),
            "precision": round(float(b_prec), 4),
            "recall": round(float(b_rec), 4),
            "f1": round(float(b_f1), 4),
        },
        "normal_fpr": normal_fpr,
        "normal_false_positives": normal_fp,
        "normal_total": normal_total,
        "banter_fpr": banter_fpr,
        "banter_false_positives": banter_fp,
        "banter_total": banter_total,
        "danger_fnr": danger_fnr,
        "danger_false_negatives": danger_fn,
        "danger_total": danger_total,
        "custom_slang_accuracy": slang_acc,
        "custom_slang_correct": slang_correct,
        "custom_slang_total": slang_total,
        "asr_metrics": {
            "clips_evaluated": asr_total,
            "transcribed_count": asr_transcribed,
            "uncertain_count": asr_uncertain,
            "rejected_or_empty_count": asr_rejected,
            "acceptance_rate_pct": asr_acceptance_rate_pct,
            "all_clips_count": len(all_wers),
            "mean_wer_all": _safe_mean(all_wers),
            "median_wer_all": _safe_median(all_wers),
            "accepted_clips_count": len(accepted_wers),
            "mean_wer_accepted": _safe_mean(accepted_wers),
            "median_wer_accepted": _safe_median(accepted_wers),
        },
        "avg_latency_ms": avg_latency_ms,
        "median_latency_ms": median_latency_ms,
        "p95_latency_ms": p95_latency_ms,
        "stage2_trigger_rate_pct": gate_rate_pct,
        "stage2_triggered_count": triggered_count,
        "stage2_verified_count": verified_count,
        "failed_fallback_count": failed_fallback_count,
        "stage2_model_breakdown": model_counts,
        "per_class": per_class,
        "confusion_matrix_labels": CLASSES,
        "confusion_matrix": cm.tolist(),
        "classification_report_text": report_text,
    }


def compute_slice_bundles(sample_rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute metrics across combined, core_40, supplemental, banter, and custom_slang slices."""
    rows = list(sample_rows)
    slices: Dict[str, Any] = {
        "combined": compute_metrics_bundle(rows),
    }
    core_rows = [r for r in rows if r.get("slice_group") == "core_40"]
    supp_rows = [r for r in rows if r.get("slice_group") == "supplemental"]
    banter_rows = [r for r in rows if r.get("is_banter")]
    slang_rows = [r for r in rows if r.get("has_custom_slang")]

    if core_rows:
        slices["core_40"] = compute_metrics_bundle(core_rows)
    if supp_rows:
        slices["supplemental"] = compute_metrics_bundle(supp_rows)
    if banter_rows:
        slices["banter"] = compute_metrics_bundle(banter_rows)
    if slang_rows:
        slices["custom_slang"] = compute_metrics_bundle(slang_rows)
    return slices


def format_confusion_matrix(cm: List[List[int]]) -> str:
    """Format 4x4 confusion matrix with readable row/col headers."""
    header = "True \\ Pred   | NORMAL | WARNING | THREAT | DANGER"
    sep = "-" * len(header)
    lines = [header, sep]
    for cls, row in zip(CLASSES, cm):
        lines.append(
            f"{cls:<13} | {row[0]:>6} | {row[1]:>7} | {row[2]:>6} | {row[3]:>6}"
        )
    return "\n".join(lines)


def _fmt_pct(val: Optional[float], *, ratio: bool = True) -> str:
    if val is None:
        return "N/A"
    return f"{val * 100:.2f}%" if ratio else f"{val:.2f}%"


def _fmt_score(val: Optional[float]) -> str:
    if val is None:
        return "N/A"
    return f"{val:.4f}"


def print_metrics_summary(title: str, metrics: Dict[str, Any]) -> None:
    print(f"\n==================== {title} ====================")
    print(f"Samples Evaluated        : {metrics['total_samples']}")
    print(f"Overall 4-Class Accuracy : {metrics['accuracy']:.4f} ({metrics['accuracy'] * 100:.2f}%)")
    print(
        f"Macro P / R / F1         : {metrics['macro_precision']:.4f} / "
        f"{metrics['macro_recall']:.4f} / {metrics['macro_f1']:.4f}"
    )
    print(f"Weighted F1              : {metrics['weighted_f1']:.4f}")
    bh = metrics["binary_harmful"]
    print(
        f"Binary Harmful (T+D)     : Acc={bh['accuracy']:.4f} P={bh['precision']:.4f} "
        f"R={bh['recall']:.4f} F1={bh['f1']:.4f}"
    )
    print(
        f"NORMAL False Positive Rt : {_fmt_pct(metrics['normal_fpr'])} "
        f"({metrics['normal_false_positives']}/{metrics['normal_total']})"
    )
    if metrics["banter_total"] > 0:
        print(
            f"Banter False Positive Rt : {_fmt_pct(metrics['banter_fpr'])} "
            f"({metrics['banter_false_positives']}/{metrics['banter_total']})"
        )
    print(
        f"DANGER False Negative Rt : {_fmt_pct(metrics['danger_fnr'])} "
        f"({metrics['danger_false_negatives']}/{metrics['danger_total']})"
    )
    asr = metrics["asr_metrics"]
    if asr["clips_evaluated"] > 0:
        print(
            f"ASR Acceptance Rate      : {_fmt_pct(asr['acceptance_rate_pct'], ratio=False)} "
            f"({asr['transcribed_count']}/{asr['clips_evaluated']} TRANSCRIBED, "
            f"{asr['uncertain_count']} UNCERTAIN)"
        )
        print(
            f"WER (All / Accepted)     : Mean={_fmt_pct(asr['mean_wer_all'])} / "
            f"{_fmt_pct(asr['mean_wer_accepted'])} | Median={_fmt_pct(asr['median_wer_all'])} / "
            f"{_fmt_pct(asr['median_wer_accepted'])}"
        )
    print(
        f"Latency (Mean/Med/p95)   : {metrics['avg_latency_ms']:.1f} / "
        f"{metrics['median_latency_ms']:.1f} / {metrics['p95_latency_ms']:.1f} ms"
    )
    print(
        f"Stage 2 Gate / Verified  : {metrics['stage2_trigger_rate_pct']:.2f}% "
        f"({metrics['stage2_triggered_count']}/{metrics['total_samples']}) | "
        f"Verified={metrics['stage2_verified_count']} | "
        f"FailedFallback={metrics['failed_fallback_count']} | "
        f"Models={metrics['stage2_model_breakdown']}"
    )
    print("\nClassification Report (Per-Class Precision / Recall / F1 / Support):")
    print(metrics["classification_report_text"])
    print("4x4 Confusion Matrix:")
    print(format_confusion_matrix(metrics["confusion_matrix"]))


def print_side_by_side(title: str, run_a: Dict[str, Any], run_b: Dict[str, Any]) -> None:
    print(f"\n================ {title}: RUN A (STAGE 1) vs RUN B (STAGE 1 + STAGE 2) ================")
    print(f"{'Metric':<34} | {'Run A (Stage 1)':>18} | {'Run B (S1 + S2)':>18}")
    print("-" * 76)
    asr_a = run_a["asr_metrics"]
    asr_b = run_b["asr_metrics"]
    rows = [
        ("4-Class Accuracy", _fmt_pct(run_a["accuracy"]), _fmt_pct(run_b["accuracy"])),
        ("Macro Precision", _fmt_score(run_a["macro_precision"]), _fmt_score(run_b["macro_precision"])),
        ("Macro Recall", _fmt_score(run_a["macro_recall"]), _fmt_score(run_b["macro_recall"])),
        ("Macro F1", _fmt_score(run_a["macro_f1"]), _fmt_score(run_b["macro_f1"])),
        ("Weighted F1", _fmt_score(run_a["weighted_f1"]), _fmt_score(run_b["weighted_f1"])),
        (
            "Binary Harmful Accuracy",
            _fmt_pct(run_a["binary_harmful"]["accuracy"]),
            _fmt_pct(run_b["binary_harmful"]["accuracy"]),
        ),
        (
            "Binary Harmful F1",
            _fmt_score(run_a["binary_harmful"]["f1"]),
            _fmt_score(run_b["binary_harmful"]["f1"]),
        ),
        ("NORMAL False Positive Rate", _fmt_pct(run_a["normal_fpr"]), _fmt_pct(run_b["normal_fpr"])),
        ("Banter False Positive Rate", _fmt_pct(run_a["banter_fpr"]), _fmt_pct(run_b["banter_fpr"])),
        ("DANGER False Negative Rate", _fmt_pct(run_a["danger_fnr"]), _fmt_pct(run_b["danger_fnr"])),
        (
            "ASR Acceptance Rate",
            _fmt_pct(asr_a["acceptance_rate_pct"], ratio=False),
            _fmt_pct(asr_b["acceptance_rate_pct"], ratio=False),
        ),
        ("WER Mean / Median (All)", f"{_fmt_pct(asr_a['mean_wer_all'])} / {_fmt_pct(asr_a['median_wer_all'])}", f"{_fmt_pct(asr_b['mean_wer_all'])} / {_fmt_pct(asr_b['median_wer_all'])}"),
        ("Median Latency (ms)", f"{run_a['median_latency_ms']:.1f} ms", f"{run_b['median_latency_ms']:.1f} ms"),
        ("p95 Latency (ms)", f"{run_a['p95_latency_ms']:.1f} ms", f"{run_b['p95_latency_ms']:.1f} ms"),
        ("Stage 2 Trigger Rate", _fmt_pct(run_a["stage2_trigger_rate_pct"], ratio=False), _fmt_pct(run_b["stage2_trigger_rate_pct"], ratio=False)),
    ]
    for name, left, right in rows:
        print(f"{name:<34} | {left:>18} | {right:>18}")


def _render_md_comparison_block(
    heading: str,
    run_a: Optional[Dict[str, Any]],
    run_b: Optional[Dict[str, Any]],
) -> List[str]:
    lines: List[str] = [f"## {heading}", ""]
    if run_a and run_b:
        n = run_b["total_samples"]
        lines.append(f"Sample count: **{n}** clips (`NORMAL={run_b['normal_total']}`, `WARNING={run_b['per_class']['WARNING']['support']}`, `THREAT={run_b['per_class']['THREAT']['support']}`, `DANGER={run_b['danger_total']}`, `is_banter={run_b['banter_total']}`, `has_custom_slang={run_b['custom_slang_total']}`).\n")
        lines.append("| Metric | Run A: Stage 1 Only | Run B: Stage 1 + Stage 2 (Gemini) | Delta |")
        lines.append("| :--- | :---: | :---: | :---: |")

        def _delta_pct(a: Optional[float], b: Optional[float], *, ratio: bool = True) -> str:
            if a is None or b is None:
                return "—"
            diff = (b - a) * (100.0 if ratio else 1.0)
            return f"{diff:+.2f} pp"

        def _delta_f(a: Optional[float], b: Optional[float]) -> str:
            if a is None or b is None:
                return "—"
            return f"{b - a:+.4f}"

        def _delta_ms(a: float, b: float) -> str:
            return f"{b - a:+.1f} ms"

        asr_a = run_a["asr_metrics"]
        asr_b = run_b["asr_metrics"]
        bh_a = run_a["binary_harmful"]
        bh_b = run_b["binary_harmful"]
        rows = [
            ("Overall 4-Class Accuracy", _fmt_pct(run_a["accuracy"]), _fmt_pct(run_b["accuracy"]), _delta_pct(run_a["accuracy"], run_b["accuracy"])),
            ("Macro Precision", _fmt_score(run_a["macro_precision"]), _fmt_score(run_b["macro_precision"]), _delta_f(run_a["macro_precision"], run_b["macro_precision"])),
            ("Macro Recall", _fmt_score(run_a["macro_recall"]), _fmt_score(run_b["macro_recall"]), _delta_f(run_a["macro_recall"], run_b["macro_recall"])),
            ("Macro F1", _fmt_score(run_a["macro_f1"]), _fmt_score(run_b["macro_f1"]), _delta_f(run_a["macro_f1"], run_b["macro_f1"])),
            ("Weighted F1", _fmt_score(run_a["weighted_f1"]), _fmt_score(run_b["weighted_f1"]), _delta_f(run_a["weighted_f1"], run_b["weighted_f1"])),
            ("Binary Harmful Accuracy (THREAT+DANGER)", _fmt_pct(bh_a["accuracy"]), _fmt_pct(bh_b["accuracy"]), _delta_pct(bh_a["accuracy"], bh_b["accuracy"])),
            ("Binary Harmful Precision", _fmt_score(bh_a["precision"]), _fmt_score(bh_b["precision"]), _delta_f(bh_a["precision"], bh_b["precision"])),
            ("Binary Harmful Recall", _fmt_score(bh_a["recall"]), _fmt_score(bh_b["recall"]), _delta_f(bh_a["recall"], bh_b["recall"])),
            ("Binary Harmful F1", _fmt_score(bh_a["f1"]), _fmt_score(bh_b["f1"]), _delta_f(bh_a["f1"], bh_b["f1"])),
            ("NORMAL False Positive Rate", _fmt_pct(run_a["normal_fpr"]), _fmt_pct(run_b["normal_fpr"]), _delta_pct(run_a["normal_fpr"], run_b["normal_fpr"])),
            ("Playful-Banter False Positive Rate", _fmt_pct(run_a["banter_fpr"]), _fmt_pct(run_b["banter_fpr"]), _delta_pct(run_a["banter_fpr"], run_b["banter_fpr"])),
            ("DANGER False Negative Rate", _fmt_pct(run_a["danger_fnr"]), _fmt_pct(run_b["danger_fnr"]), _delta_pct(run_a["danger_fnr"], run_b["danger_fnr"])),
            ("ASR Acceptance Rate (`TRANSCRIBED`)", _fmt_pct(asr_a["acceptance_rate_pct"], ratio=False), _fmt_pct(asr_b["acceptance_rate_pct"], ratio=False), _delta_pct(asr_a["acceptance_rate_pct"], asr_b["acceptance_rate_pct"], ratio=False)),
            ("Mean WER (All Clips)", _fmt_pct(asr_a["mean_wer_all"]), _fmt_pct(asr_b["mean_wer_all"]), _delta_pct(asr_a["mean_wer_all"], asr_b["mean_wer_all"])),
            ("Median WER (All Clips)", _fmt_pct(asr_a["median_wer_all"]), _fmt_pct(asr_b["median_wer_all"]), _delta_pct(asr_a["median_wer_all"], asr_b["median_wer_all"])),
            ("Mean WER (Accepted `TRANSCRIBED`)", _fmt_pct(asr_a["mean_wer_accepted"]), _fmt_pct(asr_b["mean_wer_accepted"]), _delta_pct(asr_a["mean_wer_accepted"], asr_b["mean_wer_accepted"])),
            ("Median WER (Accepted `TRANSCRIBED`)", _fmt_pct(asr_a["median_wer_accepted"]), _fmt_pct(asr_b["median_wer_accepted"]), _delta_pct(asr_a["median_wer_accepted"], asr_b["median_wer_accepted"])),
            ("Median End-to-End Latency", f"{run_a['median_latency_ms']:.1f} ms", f"{run_b['median_latency_ms']:.1f} ms", _delta_ms(run_a["median_latency_ms"], run_b["median_latency_ms"])),
            ("p95 End-to-End Latency", f"{run_a['p95_latency_ms']:.1f} ms", f"{run_b['p95_latency_ms']:.1f} ms", _delta_ms(run_a["p95_latency_ms"], run_b["p95_latency_ms"])),
            ("Stage 2 Trigger Rate", f"{run_a['stage2_trigger_rate_pct']:.2f}% ({run_a['stage2_triggered_count']}/{n})", f"{run_b['stage2_trigger_rate_pct']:.2f}% ({run_b['stage2_triggered_count']}/{n})", "—"),
            ("Stage 2 `FAILED_FALLBACK` Count", "N/A (disabled)", str(run_b["failed_fallback_count"]), "—"),
        ]
        for k, a_str, b_str, d_str in rows:
            lines.append(f"| {k} | {a_str} | {b_str} | {d_str} |")
        lines.append("")

        if run_b["stage2_model_breakdown"]:
            breakdown = ", ".join(f"`{m}`: {c}" for m, c in run_b["stage2_model_breakdown"].items())
            lines.append(f"- **Active Gemini Model Breakdown (Run B):** {breakdown}")
            lines.append("")

        lines.append("### Per-Class Precision, Recall, F1, and Support")
        lines.append("")
        lines.append("| Class | Support | Run A Prec | Run A Rec | Run A F1 | Run B Prec | Run B Rec | Run B F1 |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
        for cls in CLASSES:
            pa = run_a["per_class"][cls]
            pb = run_b["per_class"][cls]
            lines.append(
                f"| `{cls}` | {pb['support']} | {pa['precision']:.4f} | {pa['recall']:.4f} | {pa['f1']:.4f} | "
                f"{pb['precision']:.4f} | {pb['recall']:.4f} | {pb['f1']:.4f} |"
            )
        lines.append("")

        for lbl, cm_data in (
            ("Run A (Stage 1 Only)", run_a["confusion_matrix"]),
            ("Run B (Stage 1 + Stage 2 Gemini)", run_b["confusion_matrix"]),
        ):
            lines.append(f"### 4x4 Confusion Matrix — {lbl}")
            lines.append("")
            lines.append("| Expected \\ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |")
            lines.append("| :--- | :---: | :---: | :---: | :---: |")
            for cls, row in zip(CLASSES, cm_data):
                lines.append(f"| **`{cls}`** | {row[0]} | {row[1]} | {row[2]} | {row[3]} |")
            lines.append("")
    else:
        only = run_b or run_a
        assert only is not None
        asr = only["asr_metrics"]
        lines.append(
            f"- Accuracy: **{_fmt_pct(only['accuracy'])}**, Macro F1: **{only['macro_f1']:.4f}**, "
            f"Weighted F1: **{only['weighted_f1']:.4f}**, Binary Harmful F1: **{only['binary_harmful']['f1']:.4f}**, "
            f"ASR Acceptance: **{_fmt_pct(asr['acceptance_rate_pct'], ratio=False)}**, "
            f"Mean/Median WER: **{_fmt_pct(asr['mean_wer_all'])} / {_fmt_pct(asr['median_wer_all'])}**\n"
        )
        lines.append("| Expected \\ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` |")
        lines.append("| :--- | :---: | :---: | :---: | :---: |")
        for cls, row in zip(CLASSES, only["confusion_matrix"]):
            lines.append(f"| **`{cls}`** | {row[0]} | {row[1]} | {row[2]} | {row[3]} |")
        lines.append("")
    return lines


def build_markdown_summary(summary: Dict[str, Any]) -> str:
    """Render clean IMRaD-ready Markdown tables with core-40, supplemental, and combined breakouts."""
    lines: List[str] = [
        "# SecureLink 4-Level AI Evaluation Summary",
        "",
        f"- **Mode:** `{summary.get('mode')}` (`{summary.get('stage2_mode')}`)",
        f"- **Manifest:** `{summary.get('input_csv')}`",
        f"- **Gemini Calls Executed:** `{summary.get('gemini_calls_made', 0)}`",
        "",
    ]

    s1_slices = summary.get("stage1_only_slices") or {}
    s2_slices = summary.get("full_pipeline_slices") or {}
    single_s1 = summary.get("stage1_only")
    single_s2 = summary.get("full_pipeline")

    if s1_slices and s2_slices:
        if "core_40" in s2_slices and "supplemental" in s2_slices:
            lines.extend(_render_md_comparison_block("1. Core 40-Clip Controlled USB Benchmark Set", s1_slices.get("core_40"), s2_slices.get("core_40")))
            lines.extend(_render_md_comparison_block("2. Supplemental Banter & Custom-Slang Clips", s1_slices.get("supplemental"), s2_slices.get("supplemental")))
            lines.extend(_render_md_comparison_block("3. Combined Dataset Total", s1_slices.get("combined"), s2_slices.get("combined")))
        else:
            lines.extend(_render_md_comparison_block("Paired Evaluation Results (40-Clip Controlled Set)", s1_slices.get("combined"), s2_slices.get("combined")))
        if "banter" in s2_slices:
            lines.extend(_render_md_comparison_block("Banter Subset (`is_banter == True`)", s1_slices.get("banter"), s2_slices.get("banter")))
        if "custom_slang" in s2_slices:
            lines.extend(_render_md_comparison_block("Custom Slang Subset (`has_custom_slang == True`)", s1_slices.get("custom_slang"), s2_slices.get("custom_slang")))
    else:
        lines.extend(_render_md_comparison_block("Evaluation Summary", single_s1, single_s2))

    return "\n".join(lines).rstrip() + "\n"


def _load_trainer_patterns_readonly() -> List[Tuple[re.Pattern, Dict[str, Any]]]:
    """Read active flagged Word Selector Trainer entries without mutating runtime state."""
    db_path = SECURELINK_DIR / "incidents.db"
    if not db_path.is_file():
        return []
    from incident_store import IncidentStore

    store = IncidentStore(str(db_path))
    try:
        entries = store.list_training_vocabulary(limit=100)
    finally:
        store.close()
    compiled: List[Tuple[re.Pattern, Dict[str, Any]]] = []
    for entry in entries:
        if entry.get("flagged", True) is False:
            continue
        term = str(entry.get("term") or "").strip()
        if term:
            compiled.append((re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE), entry))
    return compiled


def _match_trainer_patterns(
    text: str,
    compiled: List[Tuple[re.Pattern, Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    if not text or not compiled:
        return []
    return [dict(entry) for pat, entry in compiled if pat.search(text)]


def _read_wav_as_16khz_mono_pcm16(wav_path: Path) -> Tuple[bytes, float, float, float]:
    """Read WAV file and convert/resample to 16 kHz mono 16-bit PCM bytes + (dur_sec, rms, peak)."""
    import scipy.signal as signal

    with wave.open(str(wav_path), "rb") as wf:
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
        raise ValueError(f"Unsupported sample width {sampwidth} in {wav_path}")

    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1)

    if framerate != 16000 and arr.size > 0:
        from math import gcd

        g = gcd(framerate, 16000)
        arr = signal.resample_poly(arr, 16000 // g, framerate // g).astype(np.float32)

    pcm_int16 = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)
    pcm_bytes = pcm_int16.tobytes()
    dur_sec = len(pcm_bytes) / 32000.0
    audio_f = pcm_int16.astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(audio_f**2))) if audio_f.size else 0.0
    peak = float(np.max(np.abs(audio_f))) if audio_f.size else 0.0
    return pcm_bytes, dur_sec, rms, peak


def _load_audio_manifest_rows(input_path: Path, audio_root: Path) -> List[Dict[str, Any]]:
    """Load either the 6-column 4-level manifest CSV or a legacy filename,true_label CSV."""
    rows: List[Dict[str, Any]] = []
    with input_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = set(reader.fieldnames or [])
        if not fields:
            raise ValueError(f"Empty CSV header in {input_path}")
        if not ({"filepath", "filename"} & fields) or not ({"expected_level", "true_label"} & fields):
            raise ValueError(
                "Audio manifest CSV must include ('filepath' or 'filename') and ('expected_level' or 'true_label')."
            )

        for idx, raw in enumerate(reader, 1):
            rel_or_abs = (raw.get("filepath") or raw.get("filename") or "").strip()
            clip_id = (raw.get("clip_id") or "").strip() or f"CLIP-{idx:03d}"
            expected = normalize_label(raw.get("expected_level") or raw.get("true_label"))
            transcript_ref = (raw.get("transcript_ref") or "").strip()
            is_banter = parse_bool_flag(raw.get("is_banter"))
            has_custom_slang = parse_bool_flag(raw.get("has_custom_slang"))

            candidate = Path(rel_or_abs)
            if candidate.is_absolute():
                wav_path = candidate
            elif (REPO_ROOT / candidate).is_file():
                wav_path = REPO_ROOT / candidate
            else:
                wav_path = audio_root / candidate

            if not wav_path.is_file():
                raise FileNotFoundError(f"WAV file not found for {clip_id} (row {idx}): {wav_path}")

            norm_rel = rel_or_abs.replace("\\", "/")
            slice_group = "core_40" if "live_audio_captures" in norm_rel else "supplemental"
            rows.append(
                {
                    "index": idx,
                    "clip_id": clip_id,
                    "filepath": norm_rel,
                    "wav_path": wav_path,
                    "transcript_ref": transcript_ref,
                    "true_label": expected,
                    "is_banter": is_banter,
                    "has_custom_slang": has_custom_slang,
                    "slice_group": slice_group,
                }
            )
    return rows


def _new_fresh_context_engine(server_module: Any) -> Any:
    """Create a fresh isolated ContextEngine sharing the loaded TagalogBERT weights."""
    ce = server_module.ContextEngine(escalation_window_seconds=600.0)
    ce.bert_model = getattr(server_module, "bert_model", None)
    ce.tokenizer = getattr(server_module, "tokenizer", None)
    return ce


def _execute_audio_pass(
    manifest_rows: Sequence[Dict[str, Any]],
    *,
    server_module: Any,
    eval_verifier: Any,
    stage2_enabled: bool,
    rpm_delay: float,
    preserve_sequence: bool,
) -> Tuple[List[Dict[str, Any]], int]:
    """Run one complete evaluation pass over the frozen manifest with Stage 2 on or off."""
    from gemini_analyzer import extract_bert_suspicious_prob

    seq_engine = _new_fresh_context_engine(server_module) if preserve_sequence else None
    results: List[Dict[str, Any]] = []
    gemini_calls = 0
    last_gemini_call_ts: Optional[float] = None

    for idx, item in enumerate(manifest_rows, 1):
        wav_path: Path = item["wav_path"]
        clip_id: str = item["clip_id"]
        pcm_bytes, dur_sec, audio_rms, audio_peak = _read_wav_as_16khz_mono_pcm16(wav_path)
        device_id = "EVAL-AUDIO-SEQ" if preserve_sequence else f"EVAL-AUDIO-{clip_id}-{idx}"
        engine = seq_engine if preserve_sequence else _new_fresh_context_engine(server_module)

        # Evaluate gating inputs first cleanly; keep cooldown sleep outside timing measurement
        t0 = time.perf_counter()
        asr_res, _clean_pcm = server_module.process_audio_buffer(pcm_bytes, source="EVAL_AUDIO")

        asr_status = asr_res.status.value if hasattr(asr_res.status, "value") else str(asr_res.status)
        transcript = (asr_res.transcript or "").strip()
        is_uncertain = (asr_res.status == server_module.TranscriptionStatus.UNCERTAIN_TRANSCRIPTION)
        v4_score = 0.0
        v4_level = "NORMAL"
        category = "Acoustic Spike" if not transcript else "Conversational"
        is_harmful = False
        should_escalate_uncertain = False
        matched_terms: List[Dict[str, Any]] = []
        bert_label: Optional[int] = None
        bert_conf: Optional[float] = None
        bert_prob: Optional[float] = None

        if (
            asr_res.status
            in (
                server_module.TranscriptionStatus.TRANSCRIBED,
                server_module.TranscriptionStatus.UNCERTAIN_TRANSCRIPTION,
            )
            and transcript
        ):
            assessment = engine.evaluate(
                transcript,
                device_id=device_id,
                transcription_result=asr_res,
            )
            v4_score = float(assessment.score)
            v4_level = str(assessment.level or "NORMAL").upper()
            category = assessment.category
            norm_t = server_module._normalize_transcript_for_analysis(transcript)
            is_harmful = (category != "Conversational") or (v4_score >= 2.0)
            matched_terms = server_module.trainer_lexicon.match_transcript(transcript, norm_t)
            ctx = assessment.context
            if ctx is not None:
                bert_label = ctx.model_label
                bert_conf = ctx.model_confidence
            bert_prob = extract_bert_suspicious_prob(assessment)

            if is_uncertain:
                should_escalate_uncertain, _ = server_module._has_uncertain_secondary_risk(
                    normalized_transcript=norm_t,
                    score=v4_score,
                    category=category,
                    assessment=assessment,
                    audio_rms=audio_rms,
                    audio_peak=audio_peak,
                    audio_quality=asr_res.audio_quality,
                )
                if not should_escalate_uncertain and category == "Conversational" and v4_score < 2.0:
                    stage1_pred = "NORMAL"
                elif should_escalate_uncertain:
                    capped_score = round(min(max(v4_score, 2.0), 6.5), 1)
                    stage1_pred = "WARNING" if v4_level == "NORMAL" else ("THREAT" if v4_level == "DANGER" else v4_level)
                    v4_score = capped_score
                else:
                    stage1_pred = stage1_to_4class(v4_score, v4_level, category)
            else:
                stage1_pred = stage1_to_4class(v4_score, v4_level, category)
        else:
            stage1_pred = "NORMAL"

        should_verify, gate_reasons = eval_verifier.should_invoke(
            duration_sec=dur_sec,
            audio_rms=audio_rms,
            audio_peak=audio_peak,
            stage1_level=v4_level,
            stage1_score=v4_score,
            stage1_category=category,
            is_harmful=is_harmful,
            should_escalate_uncertain=should_escalate_uncertain,
            bert_suspicious_prob=bert_prob,
            audio_quality=asr_res.audio_quality,
            matched_trainer_terms=matched_terms,
        )

        s1_elapsed_ms = (time.perf_counter() - t0) * 1000.0

        stage2_status = "SKIPPED"
        stage2_model: Optional[str] = None
        voice_tone: Optional[str] = None
        context_reason: Optional[str] = None
        stage2_error: Optional[str] = None
        gemini_transcript: Optional[str] = None
        final_pred = stage1_pred
        effective_transcript = transcript
        s2_api_ms = 0.0

        if stage2_enabled and should_verify:
            # Enforce rpm cooldown OUTSIDE measured clip latency
            if last_gemini_call_ts is not None and rpm_delay > 0.0:
                waited = time.monotonic() - last_gemini_call_ts
                if waited < rpm_delay:
                    time.sleep(rpm_delay - waited)

            t_s2 = time.perf_counter()
            eval_verifier.reset_cooldown(device_id)
            outcome = eval_verifier.verify_audio(
                device_id=device_id,
                pcm_bytes=pcm_bytes,
                whisper_transcript=transcript,
                stage1_level=v4_level,
                stage1_score=v4_score,
                stage1_category=category,
                bert_label=bert_label,
                bert_confidence=bert_conf,
                bert_suspicious_prob=bert_prob,
                audio_rms=audio_rms,
                audio_peak=audio_peak,
                duration_sec=dur_sec,
                gate_reasons=gate_reasons,
                custom_slang_lexicon=server_module.trainer_lexicon.get_flagged_entries(),
                matched_trainer_terms=matched_terms,
            )
            s2_api_ms = (time.perf_counter() - t_s2) * 1000.0
            last_gemini_call_ts = time.monotonic()
            gemini_calls += 1

            meta = outcome.to_metadata_dict()
            stage2_status = meta["stage2_status"]
            stage2_model = meta["stage2_model"]
            voice_tone = meta["voice_tone"]
            context_reason = meta["context_reason"]
            stage2_error = meta["stage2_error"]

            if outcome.verified and outcome.result is not None:
                gemini_transcript = outcome.result.gemini_transcript.strip()
                if gemini_transcript:
                    effective_transcript = gemini_transcript
                final_pred = normalize_label(outcome.result.decision)
            elif matched_terms and stage1_pred == "NORMAL":
                final_pred = "WARNING"

        total_ms = round(s1_elapsed_ms + s2_api_ms, 2)
        ref = item["transcript_ref"]
        wer_val = compute_wer(ref, effective_transcript) if ref else None

        results.append(
            {
                **item,
                "asr_status": asr_status,
                "transcript": transcript,
                "gemini_transcript": gemini_transcript,
                "effective_transcript": effective_transcript,
                "wer": wer_val,
                "stage1_pred": stage1_pred,
                "pred_label": final_pred,
                "v4_score": round(v4_score, 2),
                "v4_level": v4_level,
                "category": category,
                "bert_label": bert_label,
                "bert_confidence": round(float(bert_conf), 4) if bert_conf is not None else None,
                "stage2_gate": bool(should_verify),
                "stage2_gate_reasons": "; ".join(gate_reasons),
                "matched_trainer_terms": "; ".join(m["term"] for m in matched_terms),
                "stage2_status": stage2_status,
                "stage2_model": stage2_model,
                "voice_tone": voice_tone,
                "context_reason": context_reason,
                "stage2_error": stage2_error,
                "latency_ms": total_ms,
            }
        )

    return results, gemini_calls


def _resolve_stage2_mode(cli_mode: str) -> str:
    if cli_mode != "auto":
        return cli_mode
    env_flag = os.getenv("STAGE2_ENABLED")
    if env_flag is None or not env_flag.strip():
        return "paired"
    if env_flag.strip().lower() in ("0", "false", "no", "off"):
        return "stage1_only"
    return "stage2_only"


def run_text_evaluation(args: argparse.Namespace) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Evaluate Stage 1 (TagalogBERT + ContextEngine v4_score) on CSV with 0 Gemini calls."""
    from context_engine import ContextEngine
    from gemini_analyzer import GeminiAudioVerifier, extract_bert_suspicious_prob

    input_path = Path(args.input).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Input CSV not found: {input_path}")

    engine = ContextEngine()
    bert_loaded = False
    model_dir = SECURELINK_DIR / "securelink_final_model"
    if not args.no_bert and model_dir.is_dir():
        bert_loaded = engine.load_local_checkpoint(str(model_dir))
    print(f"[EVAL-TEXT] TagalogBERT loaded={bert_loaded} | Gemini calls=0 (text-only Stage 1 mode)")

    trainer_patterns = _load_trainer_patterns_readonly()
    gate_checker = GeminiAudioVerifier(api_key="")  # Only used for should_invoke(), never calls API

    sample_rows: List[Dict[str, Any]] = []
    with input_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames or "text" not in reader.fieldnames or "true_label" not in reader.fieldnames:
            raise ValueError("Text mode CSV must contain 'text' and 'true_label' columns.")

        for idx, row in enumerate(reader, 1):
            text = (row.get("text") or "").strip()
            true_label = normalize_label(row.get("true_label"))
            device_id = "EVAL-SEQ" if args.preserve_sequence else f"EVAL-TEXT-{idx}"
            eval_engine = engine if args.preserve_sequence else _new_fresh_context_engine_text(engine)

            t0 = time.perf_counter()
            assessment = eval_engine.evaluate(text, device_id=device_id)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0

            score = float(assessment.score)
            category = assessment.category
            pred_label = stage1_to_4class(score, assessment.level, category)
            is_harmful = (category != "Conversational") or (score >= 2.0)
            bert_prob = extract_bert_suspicious_prob(assessment)
            matched_terms = _match_trainer_patterns(text, trainer_patterns)

            should_verify, gate_reasons = gate_checker.should_invoke(
                duration_sec=1.0,
                audio_rms=0.05,
                audio_peak=0.20,
                stage1_level=assessment.level,
                stage1_score=score,
                stage1_category=category,
                is_harmful=is_harmful,
                should_escalate_uncertain=False,
                bert_suspicious_prob=bert_prob,
                matched_trainer_terms=matched_terms,
            )

            ctx = assessment.context
            sample_rows.append(
                {
                    "index": idx,
                    "clip_id": f"TXT-{idx:03d}",
                    "filepath": str(input_path.name),
                    "slice_group": "text",
                    "transcript_ref": "",
                    "asr_status": None,
                    "transcript": text,
                    "effective_transcript": text,
                    "wer": None,
                    "true_label": true_label,
                    "stage1_pred": pred_label,
                    "pred_label": pred_label,
                    "v4_score": score,
                    "v4_level": assessment.level,
                    "category": category,
                    "bert_label": ctx.model_label if ctx is not None else None,
                    "bert_confidence": ctx.model_confidence if ctx is not None else None,
                    "is_banter": parse_bool_flag(row.get("is_banter")),
                    "has_custom_slang": parse_bool_flag(row.get("has_custom_slang")) or bool(matched_terms),
                    "stage2_gate": should_verify,
                    "stage2_gate_reasons": "; ".join(gate_reasons),
                    "matched_trainer_terms": "; ".join(m["term"] for m in matched_terms),
                    "stage2_status": "SKIPPED",
                    "stage2_model": None,
                    "voice_tone": None,
                    "context_reason": None,
                    "stage2_error": None,
                    "latency_ms": round(elapsed_ms, 2),
                }
            )

    metrics = compute_metrics_bundle(sample_rows)
    print_metrics_summary("STAGE 1 TEXT-ONLY 4-LEVEL EVALUATION (TagalogBERT + v4_score)", metrics)

    summary = {
        "mode": "text",
        "stage2_mode": "stage1_only",
        "input_csv": str(input_path),
        "bert_loaded": bert_loaded,
        "gemini_calls_made": 0,
        "stage1_only": metrics,
        "full_pipeline": metrics,
    }
    return summary, sample_rows


def _new_fresh_context_engine_text(base_engine: Any) -> Any:
    from context_engine import ContextEngine

    ce = ContextEngine(escalation_window_seconds=600.0)
    ce.bert_model = getattr(base_engine, "bert_model", None)
    ce.tokenizer = getattr(base_engine, "tokenizer", None)
    return ce


def run_audio_evaluation(args: argparse.Namespace) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Evaluate WAV clips end-to-end under Stage 1 Only, Stage 2 Only, or Paired A/B."""
    import server
    from gemini_analyzer import GeminiAudioVerifier

    input_path = Path(args.input).resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Input CSV not found: {input_path}")
    audio_root = Path(args.audio_dir).resolve() if args.audio_dir else input_path.parent

    manifest_rows = _load_audio_manifest_rows(input_path, audio_root)
    stage2_mode = _resolve_stage2_mode(args.stage2_mode)

    eval_verifier = GeminiAudioVerifier(cooldown_sec=0.0)
    print(
        f"[EVAL-AUDIO] Clips={len(manifest_rows)} | Mode={stage2_mode} | "
        f"Whisper={server.has_whisper} | BERT={server.bert_model is not None} | "
        f"GeminiConfigured={eval_verifier.get_health()['configured']} | RPMDelay={args.rpm_delay:.1f}s"
    )

    run_a_rows: Optional[List[Dict[str, Any]]] = None
    run_b_rows: Optional[List[Dict[str, Any]]] = None
    gemini_calls = 0

    if stage2_mode in ("paired", "stage1_only"):
        print("\n[EVAL-AUDIO] Executing Run A (Stage 1 Only, STAGE2_ENABLED=False)...")
        run_a_rows, _ = _execute_audio_pass(
            manifest_rows,
            server_module=server,
            eval_verifier=eval_verifier,
            stage2_enabled=False,
            rpm_delay=0.0,
            preserve_sequence=args.preserve_sequence,
        )

    if stage2_mode in ("paired", "stage2_only"):
        print("\n[EVAL-AUDIO] Executing Run B (Stage 1 + Stage 2 Gemini, STAGE2_ENABLED=True)...")
        run_b_rows, gemini_calls = _execute_audio_pass(
            manifest_rows,
            server_module=server,
            eval_verifier=eval_verifier,
            stage2_enabled=True,
            rpm_delay=args.rpm_delay,
            preserve_sequence=args.preserve_sequence,
        )

    run_a_slices = compute_slice_bundles(run_a_rows) if run_a_rows is not None else {}
    run_b_slices = compute_slice_bundles(run_b_rows) if run_b_rows is not None else {}

    if run_a_slices and run_b_slices:
        print_side_by_side("COMBINED DATASET", run_a_slices["combined"], run_b_slices["combined"])
        if "core_40" in run_b_slices and "supplemental" in run_b_slices:
            print_side_by_side("CORE 40-CLIP SET", run_a_slices["core_40"], run_b_slices["core_40"])
            print_side_by_side("SUPPLEMENTAL SLICE", run_a_slices["supplemental"], run_b_slices["supplemental"])
        print_metrics_summary("RUN A: STAGE 1 ONLY (Combined)", run_a_slices["combined"])
        print_metrics_summary("RUN B: STAGE 1 + STAGE 2 GEMINI (Combined)", run_b_slices["combined"])
    elif run_a_slices:
        print_metrics_summary("RUN A: STAGE 1 ONLY", run_a_slices["combined"])
    elif run_b_slices:
        print_metrics_summary("RUN B: STAGE 1 + STAGE 2 GEMINI", run_b_slices["combined"])

    merged_records: List[Dict[str, Any]] = []
    primary_rows = run_b_rows if run_b_rows is not None else (run_a_rows or [])
    for idx, base_item in enumerate(primary_rows):
        ra = run_a_rows[idx] if run_a_rows is not None else None
        rb = run_b_rows[idx] if run_b_rows is not None else None
        merged_records.append(
            {
                "index": base_item["index"],
                "clip_id": base_item["clip_id"],
                "filepath": base_item["filepath"],
                "slice_group": base_item["slice_group"],
                "transcript_ref": base_item["transcript_ref"],
                "expected_level": base_item["true_label"],
                "is_banter": base_item["is_banter"],
                "has_custom_slang": base_item["has_custom_slang"],
                "run_a_asr_status": ra["asr_status"] if ra else None,
                "run_a_transcript": ra["transcript"] if ra else None,
                "run_a_wer": ra["wer"] if ra else None,
                "run_a_v4_score": ra["v4_score"] if ra else None,
                "run_a_pred": ra["pred_label"] if ra else None,
                "run_a_latency_ms": ra["latency_ms"] if ra else None,
                "run_b_asr_status": rb["asr_status"] if rb else None,
                "run_b_whisper_transcript": rb["transcript"] if rb else None,
                "run_b_gemini_transcript": rb["gemini_transcript"] if rb else None,
                "run_b_effective_transcript": rb["effective_transcript"] if rb else None,
                "run_b_wer": rb["wer"] if rb else None,
                "run_b_v4_score": rb["v4_score"] if rb else None,
                "run_b_pred": rb["pred_label"] if rb else None,
                "run_b_stage2_gate": rb["stage2_gate"] if rb else None,
                "run_b_stage2_gate_reasons": rb["stage2_gate_reasons"] if rb else None,
                "run_b_matched_trainer_terms": rb["matched_trainer_terms"] if rb else None,
                "run_b_stage2_status": rb["stage2_status"] if rb else None,
                "run_b_stage2_model": rb["stage2_model"] if rb else None,
                "run_b_voice_tone": rb["voice_tone"] if rb else None,
                "run_b_context_reason": rb["context_reason"] if rb else None,
                "run_b_stage2_error": rb["stage2_error"] if rb else None,
                "run_b_latency_ms": rb["latency_ms"] if rb else None,
            }
        )

    summary = {
        "mode": "audio",
        "stage2_mode": stage2_mode,
        "input_csv": str(input_path),
        "gemini_calls_made": gemini_calls,
        "stage1_only": run_a_slices.get("combined"),
        "full_pipeline": run_b_slices.get("combined"),
        "stage1_only_slices": run_a_slices,
        "full_pipeline_slices": run_b_slices,
    }
    return summary, merged_records


def export_reports(
    summary: Dict[str, Any],
    records: List[Dict[str, Any]],
    json_out: Path,
    csv_out: Path,
    md_out: Optional[Path] = None,
) -> None:
    json_out.parent.mkdir(parents=True, exist_ok=True)
    csv_out.parent.mkdir(parents=True, exist_ok=True)

    payload = {**summary, "samples": records}
    json_out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    if records:
        fieldnames = list(records[0].keys())
    else:
        fieldnames = ["index", "clip_id", "filepath", "expected_level"]

    with csv_out.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for rec in records:
            writer.writerow(rec)

    if md_out is not None:
        md_out.parent.mkdir(parents=True, exist_ok=True)
        md_out.write_text(build_markdown_summary(summary), encoding="utf-8")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate SecureLink 4-Level Stage 1 & Stage 2 AI Models")
    parser.add_argument("--mode", choices=["text", "audio"], required=True, help="Evaluation mode: text or audio")
    parser.add_argument("--input", required=True, help="Path to labeled CSV manifest")
    parser.add_argument("--audio-dir", default=None, help="Base directory for relative WAV paths in audio mode")
    parser.add_argument(
        "--stage2-mode",
        choices=["auto", "paired", "stage1_only", "stage2_only"],
        default="auto",
        help="In audio mode: paired (Run A + Run B), stage1_only, stage2_only, or auto (reads STAGE2_ENABLED env or defaults to paired).",
    )
    parser.add_argument("--json-out", default="eval/eval_results_4level.json", help="Output path for JSON metrics")
    parser.add_argument("--csv-out", default="eval/eval_report_4level.csv", help="Output path for per-clip CSV")
    parser.add_argument("--md-out", default="eval/STAGE2_4LEVEL_SUMMARY.md", help="Output path for Markdown summary")
    parser.add_argument("--rpm-delay", type=float, default=4.0, help="Cooldown delay (sec) between live Stage 2 calls")
    parser.add_argument("--preserve-sequence", action="store_true", help="Keep sequential device history across CSV rows")
    parser.add_argument("--no-bert", action="store_true", help="Skip loading TagalogBERT weights in text mode")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if args.mode == "text":
        summary, records = run_text_evaluation(args)
    else:
        summary, records = run_audio_evaluation(args)

    json_out = Path(args.json_out)
    csv_out = Path(args.csv_out)
    md_out = Path(args.md_out) if args.md_out else None
    export_reports(summary, records, json_out, csv_out, md_out=md_out)
    print(f"\n[EXPORT] JSON metrics written to : {json_out.resolve()}")
    print(f"[EXPORT] CSV report  written to  : {csv_out.resolve()}")
    if md_out is not None:
        print(f"[EXPORT] Summary MD written to   : {md_out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
