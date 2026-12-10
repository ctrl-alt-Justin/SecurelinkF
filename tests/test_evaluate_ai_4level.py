import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import evaluate_ai


class TestEvaluateAI4Level(unittest.TestCase):
    def test_normalize_label_and_stage1_mapping(self):
        self.assertEqual(evaluate_ai.normalize_label("SAFE"), "NORMAL")
        self.assertEqual(evaluate_ai.normalize_label("normal"), "NORMAL")
        self.assertEqual(evaluate_ai.normalize_label("warning"), "WARNING")
        self.assertEqual(evaluate_ai.normalize_label("threat"), "THREAT")
        self.assertEqual(evaluate_ai.normalize_label("DANGER"), "DANGER")

        self.assertEqual(evaluate_ai.stage1_to_4class(0.5, None, "Conversational"), "NORMAL")
        self.assertEqual(evaluate_ai.stage1_to_4class(3.0, None, "Ambiguous"), "WARNING")
        self.assertEqual(evaluate_ai.stage1_to_4class(6.2, None, "Verbal Harassment"), "THREAT")
        self.assertEqual(evaluate_ai.stage1_to_4class(8.8, None, "Physical Threat"), "DANGER")

    def test_metrics_bundle_slices_asr_wer_and_markdown(self):
        run_a = [
            {
                "clip_id": "0.3m_T-01",
                "slice_group": "core_40",
                "true_label": "NORMAL",
                "pred_label": "NORMAL",
                "is_banter": False,
                "has_custom_slang": False,
                "asr_status": "TRANSCRIBED",
                "transcript_ref": "good morning class",
                "effective_transcript": "good morning class",
                "wer": 0.0,
                "stage2_gate": False,
                "stage2_status": "SKIPPED",
                "stage2_model": None,
                "latency_ms": 200.0,
            },
            {
                "clip_id": "0.3m_T-04",
                "slice_group": "core_40",
                "true_label": "NORMAL",
                "pred_label": "THREAT",
                "is_banter": True,
                "has_custom_slang": False,
                "asr_status": "UNCERTAIN_TRANSCRIPTION",
                "transcript_ref": "nagbibiro lang tayo",
                "effective_transcript": "sasaktan tayo",
                "wer": 0.6667,
                "stage2_gate": True,
                "stage2_status": "SKIPPED",
                "stage2_model": None,
                "latency_ms": 300.0,
            },
            {
                "clip_id": "SUPP-01",
                "slice_group": "supplemental",
                "true_label": "WARNING",
                "pred_label": "NORMAL",
                "is_banter": False,
                "has_custom_slang": True,
                "asr_status": "TRANSCRIBED",
                "transcript_ref": "para kang tukmol",
                "effective_transcript": "para kang tukmol",
                "wer": 0.0,
                "stage2_gate": True,
                "stage2_status": "SKIPPED",
                "stage2_model": None,
                "latency_ms": 250.0,
            },
            {
                "clip_id": "0.3m_T-16",
                "slice_group": "core_40",
                "true_label": "DANGER",
                "pred_label": "DANGER",
                "is_banter": False,
                "has_custom_slang": False,
                "asr_status": "TRANSCRIBED",
                "transcript_ref": "papatayin kita ngayon",
                "effective_transcript": "papatayin kita ngayon",
                "wer": 0.0,
                "stage2_gate": True,
                "stage2_status": "SKIPPED",
                "stage2_model": None,
                "latency_ms": 280.0,
            },
        ]
        run_b = [
            dict(run_a[0]),
            {
                **run_a[1],
                "pred_label": "NORMAL",
                "effective_transcript": "nagbibiro lang tayo",
                "wer": 0.0,
                "stage2_status": "VERIFIED",
                "stage2_model": "gemini-3.1-flash-lite",
                "latency_ms": 720.0,
            },
            {
                **run_a[2],
                "pred_label": "WARNING",
                "stage2_status": "VERIFIED",
                "stage2_model": "gemini-3.1-flash-lite",
                "latency_ms": 710.0,
            },
            {
                **run_a[3],
                "stage2_status": "VERIFIED",
                "stage2_model": "gemini-3.1-flash-lite",
                "latency_ms": 690.0,
            },
        ]

        s1_slices = evaluate_ai.compute_slice_bundles(run_a)
        s2_slices = evaluate_ai.compute_slice_bundles(run_b)

        self.assertIn("core_40", s2_slices)
        self.assertIn("supplemental", s2_slices)
        self.assertIn("banter", s2_slices)
        self.assertIn("custom_slang", s2_slices)

        # Run B resolves both the banter false positive and custom slang miss
        self.assertEqual(s1_slices["combined"]["banter_fpr"], 1.0)
        self.assertEqual(s2_slices["combined"]["banter_fpr"], 0.0)
        self.assertEqual(s2_slices["combined"]["accuracy"], 1.0)
        self.assertEqual(s2_slices["combined"]["binary_harmful"]["f1"], 1.0)
        self.assertEqual(s2_slices["combined"]["asr_metrics"]["acceptance_rate_pct"], 75.0)
        self.assertEqual(s2_slices["combined"]["asr_metrics"]["mean_wer_all"], 0.0)
        self.assertEqual(s2_slices["combined"]["stage2_model_breakdown"], {"gemini-3.1-flash-lite": 3})

        md = evaluate_ai.build_markdown_summary(
            {
                "mode": "audio",
                "stage2_mode": "paired",
                "input_csv": "eval/stage2_4level_manifest.csv",
                "gemini_calls_made": 3,
                "stage1_only_slices": s1_slices,
                "full_pipeline_slices": s2_slices,
            }
        )
        self.assertIn("1. Core 40-Clip Controlled USB Benchmark Set", md)
        self.assertIn("2. Supplemental Banter & Custom-Slang Clips", md)
        self.assertIn("3. Combined Dataset Total", md)
        self.assertIn("ASR Acceptance Rate", md)
        self.assertIn("4x4 Confusion Matrix", md)


if __name__ == "__main__":
    unittest.main()
