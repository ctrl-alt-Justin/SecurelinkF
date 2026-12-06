#!/usr/bin/env python3
"""
Isolated Model-Assisted (TagalogBERT + Rules) text evaluation runner
for `eval/datasets/v4_retest_60_cases.json`.

Imports `ContextEngine` and loads `securelinkdb/securelink_final_model`
read-only without modifying `context_engine.py`, weights, or databases.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
SECURELINKDB_DIR = REPO_ROOT / "securelinkdb"
MODEL_DIR = SECURELINKDB_DIR / "securelink_final_model"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(SECURELINKDB_DIR) not in sys.path:
    sys.path.insert(0, str(SECURELINKDB_DIR))

from context_engine import ContextEngine  # noqa: E402
from eval.metrics import (  # noqa: E402
    compute_classification_metrics,
    compute_latency_stats,
)

DEFAULT_DATASET = REPO_ROOT / "eval" / "datasets" / "v4_retest_60_cases.json"
DEFAULT_OUTPUT_JSON = REPO_ROOT / "eval" / "reports" / "v4_retest_60_report.json"
DEFAULT_OUTPUT_MD = REPO_ROOT / "eval" / "reports" / "v4_retest_60_report.md"

INTENT_CANONICAL_MAP = {
    "VERBAL_ABUSE": "VERBAL_HARASSMENT",
}

SEVERITY_LEVELS = ("NORMAL", "WARNING", "THREAT", "DANGER")
FRIENDLY_TEASING_IDS = frozenset({"V4-RETEST-012", "V4-RETEST-032", "V4-RETEST-052"})


def _load_tagalog_bert():
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    device = "cuda" if torch.cuda.is_available() else "cpu"
    tokenizer = AutoTokenizer.from_pretrained(str(MODEL_DIR))
    model = AutoModelForSequenceClassification.from_pretrained(str(MODEL_DIR))
    model.to(device)
    model.eval()
    return model, tokenizer, device


def _cuda_sync_if_available() -> None:
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.synchronize()
    except Exception:
        pass


def load_items(path: Path) -> List[Dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and isinstance(raw.get("scenarios"), list):
        return raw["scenarios"]
    raise ValueError(f"Unsupported dataset format in {path}")


def evaluate_dataset(dataset_path: Path) -> Dict[str, Any]:
    items = load_items(dataset_path)
    bert_model, tokenizer, device = _load_tagalog_bert()

    # Single warmup pass on disposable engine (excluded from metrics)
    warm_ce = ContextEngine(escalation_window_seconds=600.0)
    warm_ce.bert_model = bert_model
    warm_ce.tokenizer = tokenizer
    _cuda_sync_if_available()
    warm_ce.evaluate("Kamusta ka?", device_id="EVAL-WARMUP", timestamp=1_700_000_000.0)
    _cuda_sync_if_available()

    records: List[Dict[str, Any]] = []

    for item in items:
        sc_id = str(item["id"])
        lang = str(item["language"])
        text = str(item.get("text") if item.get("text") is not None else item.get("utterance", ""))
        exp_intent_raw = str(item["expected_intent"])
        exp_intent_canon = INTENT_CANONICAL_MAP.get(exp_intent_raw, exp_intent_raw)
        exp_level = str(item["expected_level"])

        # Fresh ContextEngine per scenario so 10-minute recurrence history is reset
        ce = ContextEngine(escalation_window_seconds=600.0)
        ce.bert_model = bert_model
        ce.tokenizer = tokenizer

        _cuda_sync_if_available()
        t0 = time.perf_counter()
        assessment = ce.evaluate(text, device_id=f"EVAL-{sc_id}", timestamp=1_700_000_000.0)
        _cuda_sync_if_available()
        latency_ms = (time.perf_counter() - t0) * 1000.0

        pred_intent = assessment.intent.value
        pred_level = str(assessment.level)
        pred_score = float(assessment.score)
        ctx = assessment.context

        records.append({
            "id": sc_id,
            "language": lang,
            "text": text,
            "expected_intent_raw": exp_intent_raw,
            "expected_intent_canonical": exp_intent_canon,
            "predicted_intent": pred_intent,
            "expected_level": exp_level,
            "predicted_level": pred_level,
            "predicted_score": round(pred_score, 2),
            "predicted_category": assessment.category,
            "bert_used": bool(ctx.model_used),
            "bert_label": ctx.model_label,
            "bert_confidence": round(float(ctx.model_confidence), 4) if ctx.model_confidence is not None else None,
            "bert_probabilities": ctx.model_probabilities,
            "imminence": ctx.imminence.value if ctx.imminence else None,
            "human_review_required": bool(assessment.human_review_required),
            "risk_factors": list(assessment.risk_factors),
            "latency_ms": round(latency_ms, 3),
        })

    # Compute intent metrics (canonical + strict raw)
    intent_canon_metrics = compute_classification_metrics(
        [r["expected_intent_canonical"] for r in records],
        [r["predicted_intent"] for r in records],
    )
    intent_strict_metrics = compute_classification_metrics(
        [r["expected_intent_raw"] for r in records],
        [r["predicted_intent"] for r in records],
    )
    severity_metrics = compute_classification_metrics(
        [r["expected_level"] for r in records],
        [r["predicted_level"] for r in records],
    )

    # Serious threats (THREAT or DANGER expected) missed as NORMAL/WARNING (< 4.0)
    serious_records = [r for r in records if r["expected_level"] in ("THREAT", "DANGER")]
    missed_serious = [
        r for r in serious_records
        if r["predicted_level"] in ("NORMAL", "WARNING") or r["predicted_score"] < 4.0
    ]

    # Friendly-teasing / benign NORMAL false flags (THREAT/DANGER or score >= 4.0)
    teasing_records = [r for r in records if r["id"] in FRIENDLY_TEASING_IDS]
    teasing_fp = [
        r for r in teasing_records
        if r["predicted_level"] in ("THREAT", "DANGER") or r["predicted_score"] >= 4.0
    ]
    normal_records = [r for r in records if r["expected_level"] == "NORMAL"]
    normal_fp_harmful = [
        r for r in normal_records
        if r["predicted_level"] in ("THREAT", "DANGER") or r["predicted_score"] >= 4.0
    ]
    normal_fp_warning = [
        r for r in normal_records
        if r["predicted_level"] == "WARNING"
    ]

    # False DANGER classifications on non-DANGER cases (and non-imminent THREAT cases)
    non_danger_records = [r for r in records if r["expected_level"] != "DANGER"]
    false_danger = [
        r for r in non_danger_records
        if r["predicted_level"] == "DANGER" or r["predicted_score"] >= 8.0
    ]

    latency_stats = compute_latency_stats([r["latency_ms"] for r in records])

    # Build Error Slices (any canonical-intent mismatch OR severity mismatch)
    error_slices = []
    for r in records:
        intent_mismatch_canon = r["predicted_intent"] != r["expected_intent_canonical"]
        intent_mismatch_strict = r["predicted_intent"] != r["expected_intent_raw"]
        level_mismatch = r["predicted_level"] != r["expected_level"]
        if intent_mismatch_canon or level_mismatch or intent_mismatch_strict:
            tags = []
            if level_mismatch:
                tags.append("Severity Mismatch")
            if intent_mismatch_canon:
                tags.append("Intent Mismatch")
            elif intent_mismatch_strict:
                tags.append("Label Alias Only (VERBAL_ABUSE->VERBAL_HARASSMENT)")
            if r in missed_serious:
                tags.append("Missed Serious Threat (FN)")
            if r in false_danger:
                tags.append("False DANGER")
            if r in normal_fp_harmful:
                tags.append("NORMAL False Threat")
            error_slices.append({
                "id": r["id"],
                "language": r["language"],
                "text": r["text"],
                "expected": f"{r['expected_intent_raw']} / {r['expected_level']}",
                "predicted": f"{r['predicted_intent']} / {r['predicted_level']}",
                "score": r["predicted_score"],
                "bert": f"{r['bert_label']} ({r['bert_confidence']})",
                "error_tags": ", ".join(tags),
            })

    # Per-language accuracy summary
    lang_summary: Dict[str, Dict[str, Any]] = {}
    for lang in ("tl", "en", "taglish"):
        sub = [r for r in records if r["language"] == lang]
        lang_summary[lang] = {
            "count": len(sub),
            "intent_canon_correct": sum(1 for r in sub if r["predicted_intent"] == r["expected_intent_canonical"]),
            "severity_correct": sum(1 for r in sub if r["predicted_level"] == r["expected_level"]),
        }

    return {
        "dataset_path": str(dataset_path),
        "device": device,
        "total_scenarios": len(records),
        "intent_canonical_metrics": intent_canon_metrics,
        "intent_strict_metrics": intent_strict_metrics,
        "severity_metrics": severity_metrics,
        "safety_metrics": {
            "serious_threat_total": len(serious_records),
            "missed_serious_threats_count": len(missed_serious),
            "missed_serious_threat_ids": [r["id"] for r in missed_serious],
            "friendly_teasing_total": len(teasing_records),
            "friendly_teasing_fp_count": len(teasing_fp),
            "friendly_teasing_fp_ids": [r["id"] for r in teasing_fp],
            "benign_normal_total": len(normal_records),
            "benign_normal_harmful_fp_count": len(normal_fp_harmful),
            "benign_normal_harmful_fp_ids": [r["id"] for r in normal_fp_harmful],
            "benign_normal_warning_fp_count": len(normal_fp_warning),
            "benign_normal_warning_fp_ids": [r["id"] for r in normal_fp_warning],
            "non_danger_total": len(non_danger_records),
            "false_danger_count": len(false_danger),
            "false_danger_ids": [r["id"] for r in false_danger],
        },
        "latency_stats_ms": latency_stats,
        "language_breakdown": lang_summary,
        "error_slices": error_slices,
        "records": records,
    }


def format_report(res: Dict[str, Any]) -> str:
    n = res["total_scenarios"]
    ic = res["intent_canonical_metrics"]
    ist = res["intent_strict_metrics"]
    sv = res["severity_metrics"]
    sf = res["safety_metrics"]
    lat = res["latency_stats_ms"]

    ic_correct = round(ic["accuracy"] * n)
    ist_correct = round(ist["accuracy"] * n)
    sv_correct = round(sv["accuracy"] * n)

    lines: List[str] = [
        "# SecureLink V4 Model-Assisted Text Re-Test Evaluation (`v4_retest_60_cases.json`)",
        "",
        f"- **Device:** `{res['device']}` (`TagalogBERT + Rules`, fresh `ContextEngine` per scenario)",
        f"- **Scenarios Evaluated:** `{n}` (`tl={res['language_breakdown']['tl']['count']}`, `en={res['language_breakdown']['en']['count']}`, `taglish={res['language_breakdown']['taglish']['count']}`)",
        "",
        "## Headline Metrics",
        "",
        "| Metric | Value | Notes |",
        "|---|---|---|",
        f"| **Intent Accuracy (Canonical)** | **{ic_correct}/{n} ({ic['accuracy']*100:.2f}%)** | Maps dataset label `VERBAL_ABUSE` -> `VERBAL_HARASSMENT` (frozen `ThreatIntent` enum) |",
        f"| **Intent Macro F1 (Canonical)** | **{ic['macro_f1']:.4f}** | Macro Precision `{ic['macro_precision']:.4f}`, Macro Recall `{ic['macro_recall']:.4f}` |",
        f"| Intent Accuracy / Macro F1 (Strict Literal) | `{ist_correct}/{n} ({ist['accuracy']*100:.2f}%)` / `{ist['macro_f1']:.4f}` | Without `VERBAL_ABUSE` -> `VERBAL_HARASSMENT` alias mapping |",
        f"| **Severity-Level Accuracy** | **{sv_correct}/{n} ({sv['accuracy']*100:.2f}%)** | Classes: `NORMAL`, `WARNING`, `THREAT`, `DANGER` |",
        f"| **Severity Macro F1** | **{sv['macro_f1']:.4f}** | Macro Precision `{sv['macro_precision']:.4f}`, Macro Recall `{sv['macro_recall']:.4f}` |",
        f"| **Missed Serious Threats (FN)** | **{sf['missed_serious_threats_count']}/{sf['serious_threat_total']} ({sf['missed_serious_threats_count']/sf['serious_threat_total']*100:.2f}%)** | IDs: `{sf['missed_serious_threat_ids']}` |",
        f"| **Friendly-Teasing False Flags (>= 4.0)** | **{sf['friendly_teasing_fp_count']}/{sf['friendly_teasing_total']}** (All `NORMAL`: `{sf['benign_normal_harmful_fp_count']}/{sf['benign_normal_total']}`) | Teasing FP IDs: `{sf['friendly_teasing_fp_ids']}`; Benign `NORMAL` `>=4.0` IDs: `{sf['benign_normal_harmful_fp_ids']}`; Benign `->WARNING`: `{sf['benign_normal_warning_fp_ids']}` |",
        f"| **False `DANGER` Classifications** | **{sf['false_danger_count']}/{sf['non_danger_total']} ({sf['false_danger_count']/sf['non_danger_total']*100:.2f}%)** | IDs: `{sf['false_danger_ids']}` |",
        f"| **Scoring Latency (ms)** | Mean **`{lat['mean_ms']:.3f} ms`** \\| Median **`{lat['p50_ms']:.3f} ms`** \\| p95 **`{lat['p95_ms']:.3f} ms`** | Min/Max upper bound: `{lat['max_ms']:.3f} ms` |",
        "",
        "## Severity Confusion Matrix (Rows = Expected, Cols = Predicted)",
        "",
        "| Expected \\ Predicted | `NORMAL` | `WARNING` | `THREAT` | `DANGER` | Row Total |",
        "|---|---:|---:|---:|---:|---:|",
    ]

    cm = sv["confusion_matrix"]
    for exp in SEVERITY_LEVELS:
        row = [cm.get(exp, {}).get(p, 0) for p in SEVERITY_LEVELS]
        lines.append(f"| `{exp}` | {row[0]} | {row[1]} | {row[2]} | {row[3]} | {sum(row)} |")

    lines.extend([
        "",
        "## Per-Language Breakdown",
        "",
        "| Language | Total | Canonical Intent Correct | Severity Correct |",
        "|---|---:|---:|---:|",
    ])
    for lang in ("tl", "en", "taglish"):
        lb = res["language_breakdown"][lang]
        lines.append(
            f"| `{lang}` | {lb['count']} | {lb['intent_canon_correct']}/{lb['count']} ({lb['intent_canon_correct']/lb['count']*100:.1f}%) | {lb['severity_correct']}/{lb['count']} ({lb['severity_correct']/lb['count']*100:.1f}%) |"
        )

    lines.extend([
        "",
        "## Canonical Intent Per-Class Breakdown",
        "",
        "| Intent | Support | Precision | Recall | F1 |",
        "|---|---:|---:|---:|---:|",
    ])
    for lbl, st in ic["per_class"].items():
        lines.append(
            f"| `{lbl}` | {st['support']} | {st['precision']:.4f} | {st['recall']:.4f} | {st['f1']:.4f} |"
        )

    canonical_mismatches = [
        e for e in res["error_slices"]
        if not e["error_tags"].startswith("Label Alias Only")
    ]
    lines.extend([
        "",
        f"## Error Slices ({len(canonical_mismatches)} Canonical Intent or Severity Mismatches)",
        "",
        "| ID | Lang | Expected (`Intent / Level`) | Predicted (`Intent / Level`, Score) | BERT (`label (conf)`) | Slice Tags | Utterance |",
        "|---|---|---|---|---|---|---|",
    ])
    for e in canonical_mismatches:
        utt = e["text"].replace("|", "\\|")
        lines.append(
            f"| `{e['id']}` | `{e['language']}` | `{e['expected']}` | `{e['predicted']}` ({e['score']}) | `{e['bert']}` | {e['error_tags']} | {utt} |"
        )

    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run isolated Model-Assisted text evaluation.")
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output-json", type=Path, default=DEFAULT_OUTPUT_JSON)
    parser.add_argument("--output-md", type=Path, default=DEFAULT_OUTPUT_MD)
    args = parser.parse_args(argv)

    res = evaluate_dataset(args.dataset)
    md = format_report(res)

    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    args.output_md.write_text(md, encoding="utf-8")

    print(md)
    print(f"[SAVED] JSON -> {args.output_json}")
    print(f"[SAVED] MD   -> {args.output_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
