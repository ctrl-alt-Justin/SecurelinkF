"""Audit classifier CSV structure and normalized overlap with evaluation splits."""

import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path

from eval.metrics import normalize_text
from eval.schema import load_dataset


def audit(path: Path, comparisons: list[Path]) -> dict:
    labels = Counter()
    by_text = defaultdict(set)
    invalid = []
    duplicate_rows = 0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != ["text", "label"]:
            raise ValueError("Expected text,label CSV headers")
        for number, row in enumerate(rows, 2):
            text = normalize_text(row.get("text") or "")
            label = row.get("label")
            if not text or label not in ("0", "1", "2", "3") or None in row:
                invalid.append(number)
                continue
            labels[label] += 1
            duplicate_rows += label in by_text[text]
            by_text[text].add(label)

    overlap = {}
    for comparison in comparisons:
        dataset = load_dataset(str(comparison))
        overlap[comparison.name] = [
            scenario.id
            for scenario in dataset.scenarios
            if any(
                normalize_text(text) in by_text
                for text in (scenario.utterance, scenario.reference_transcript, *(turn.utterance for turn in scenario.turns))
                if text
            )
        ]
    return {
        "labels": dict(sorted(labels.items())),
        "invalid_rows": invalid,
        "duplicate_rows": duplicate_rows,
        "conflicting_label_texts": sum(len(values) > 1 for values in by_text.values()),
        "unique_texts": len(by_text),
        "vocabulary": len({word for text in by_text for word in text.split()}),
        "evaluation_overlap_ids": overlap,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--dev", type=Path, action="append", default=[])
    parser.add_argument("--held-out", type=Path, action="append", default=[])
    options = parser.parse_args()
    result = audit(options.csv, options.dev + options.held_out)
    print(json.dumps(result, indent=2))
    return int(
        bool(result["invalid_rows"] or result["duplicate_rows"] or result["conflicting_label_texts"])
        or len(result["labels"]) != 4
        or any(result["evaluation_overlap_ids"][path.name] for path in options.held_out)
    )


if __name__ == "__main__":
    raise SystemExit(main())
