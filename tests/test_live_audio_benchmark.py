import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
import wave

import numpy as np

from eval import run_live_audio_benchmark as harness
from eval import summarize_live_audio as summarizer


def _make_pcm_bytes(duration_s: float = 1.0, freq_hz: float = 300.0) -> bytes:
    n = int(16000 * duration_s)
    t = np.arange(n, dtype=np.float32) / 16000.0
    samples = (np.sin(2.0 * np.pi * freq_hz * t) * 5000.0).astype(np.int16)
    return samples.tobytes()


class _FakeUSBManager:
    def __init__(self, on_audio_complete=None, verify_credential_fn=None):
        self.on_audio_complete = on_audio_complete
        self.verify_credential_fn = verify_credential_fn
        self.missing_chunks = 0
        self.duplicate_chunks = 0
        self.audio_chunks_received = 0
        self.is_authenticated = True
        self.device_id = "PIN-F360"
        self.current_port_name = "COM5"
        self.fw_version = "2.1"
        self.connection_state = "ONLINE"
        self.last_error = None
        self.stopped = False

    def connect(self, port):
        self.current_port_name = port
        return True, "Connected"

    def start(self):
        return None

    def stop(self):
        self.stopped = True

    def get_status(self):
        return {"vad_state": "VAD ARMED", "vad_armed": True}


class TestManifestSchema(unittest.TestCase):
    def test_live_audio_20_script_structure_and_balance(self):
        manifest_path = Path("eval/datasets/live_audio_20_script.json")
        self.assertTrue(manifest_path.exists())
        trials = harness.load_manifest(manifest_path)
        self.assertEqual(len(trials), 20)

        expected_ids = [f"T-{i:02d}" for i in range(1, 21)]
        self.assertEqual([t["trial_id"] for t in trials], expected_ids)

        level_counts = {"NORMAL": 0, "WARNING": 0, "THREAT": 0, "DANGER": 0}
        for trial in trials:
            self.assertSetEqual(
                set(trial.keys()),
                {"trial_id", "language", "reference_text", "expected_level"},
            )
            self.assertIn(trial["language"], {"tl", "en", "taglish"})
            self.assertIn(trial["expected_level"], level_counts)
            self.assertTrue(trial["reference_text"].strip())
            level_counts[trial["expected_level"]] += 1

        self.assertEqual(
            level_counts,
            {"NORMAL": 5, "WARNING": 5, "THREAT": 5, "DANGER": 5},
        )


class TestUSBCaptureController(unittest.TestCase):
    def test_ignores_unarmed_streams_and_detects_missing_chunks(self):
        ctrl = harness.LiveUSBCaptureController(
            port="COM5",
            usb_manager_cls=_FakeUSBManager,
        )
        fake_usb = ctrl._usb

        # Disarmed stream should be ignored
        fake_usb.on_audio_complete("PIN-F360", _make_pcm_bytes(0.8))
        pkt, status = ctrl.wait_for_capture(timeout_s=0.05)
        self.assertIsNone(pkt)
        self.assertEqual(status, "TIMEOUT")

        # Armed complete stream
        ctrl.arm()
        fake_usb.audio_chunks_received += 4
        fake_usb.on_audio_complete("PIN-F360", _make_pcm_bytes(1.0))
        pkt, status = ctrl.wait_for_capture(timeout_s=0.2)
        self.assertEqual(status, "CAPTURED")
        self.assertIsNotNone(pkt)
        self.assertTrue(pkt.usb_complete)
        self.assertEqual(pkt.missing_chunks, 0)
        self.assertEqual(pkt.audio_chunks_received, 4)

        # Armed stream with chunk gap -> usb_complete=False
        ctrl.arm()
        fake_usb.missing_chunks += 2
        fake_usb.audio_chunks_received += 3
        fake_usb.on_audio_complete("PIN-F360", _make_pcm_bytes(1.0))
        pkt2, status2 = ctrl.wait_for_capture(timeout_s=0.2)
        self.assertEqual(status2, "CAPTURED")
        self.assertFalse(pkt2.usb_complete)
        self.assertEqual(pkt2.missing_chunks, 2)

    def test_operator_retry_key_during_wait(self):
        ctrl = harness.LiveUSBCaptureController(
            port="COM5",
            usb_manager_cls=_FakeUSBManager,
        )
        ctrl.arm()
        pkt, status = ctrl.wait_for_capture(
            timeout_s=1.0,
            poll_key_fn=lambda: "r",
        )
        self.assertIsNone(pkt)
        self.assertEqual(status, "OPERATOR_RETRY")
        self.assertFalse(ctrl._armed)


class TestProductionPipelineRunnerMocked(unittest.TestCase):
    def test_resets_fresh_context_engine_per_trial_and_splits_timings(self):
        created_engines = []

        class _FakeContextEngine:
            def __init__(self, escalation_window_seconds=600.0):
                self.escalation_window_seconds = escalation_window_seconds
                self.bert_model = None
                self.tokenizer = None
                self.calls = []
                created_engines.append(self)

            def evaluate(self, transcript, device_id=None, transcription_result=None):
                self.calls.append((transcript, device_id))
                res = SimpleNamespace(level="DANGER", human_review_required=True, context=None)

                class _EvalResult(tuple):
                    def __new__(cls):
                        return super().__new__(cls, (9.2, "Direct Lethal Threat"))

                obj = _EvalResult()
                obj.level = res.level
                obj.human_review_required = res.human_review_required
                obj.context = None
                return obj

        class _FakeStatus:
            NO_SPEECH = "NO_SPEECH"
            TRANSCRIBED = "TRANSCRIBED"
            UNCERTAIN_TRANSCRIPTION = "UNCERTAIN_TRANSCRIPTION"
            TRANSCRIPTION_REJECTED = "TRANSCRIPTION_REJECTED"

        class _FakeWhisper:
            def transcribe(self, *args, **kwargs):
                return []

        fake_whisper = _FakeWhisper()

        def _fake_process(pcm_bytes, source=None):
            fake_whisper.transcribe(pcm_bytes)
            return SimpleNamespace(
                status=_FakeStatus.TRANSCRIBED,
                transcript="Papatayin kita!",
                reason="Speech transcribed with high confidence",
                audio_quality={"raw_rms": 0.1, "raw_peak": 0.5},
            ), pcm_bytes

        fake_server = SimpleNamespace(
            ContextEngine=_FakeContextEngine,
            bert_model="fake-bert",
            tokenizer="fake-tok",
            whisper_model=fake_whisper,
            process_audio_buffer=_fake_process,
            TranscriptionStatus=_FakeStatus,
            _normalize_transcript_for_analysis=lambda t: t.lower(),
            _has_uncertain_secondary_risk=lambda **kwargs: (False, []),
            WHISPER_MODEL_NAME="large-v3",
            WHISPER_DEVICE="cuda",
            WHISPER_COMPUTE_TYPE="int8_float16",
            ENABLE_NSNET2=False,
        )

        runner = harness.ProductionPipelineRunner(server_module=fake_server)
        pcm = _make_pcm_bytes(0.8)

        out1 = runner.evaluate_pcm(pcm, trial_id="T-01", distance="0.3m")
        out2 = runner.evaluate_pcm(pcm, trial_id="T-02", distance="0.3m")

        self.assertEqual(len(created_engines), 2)
        self.assertEqual(len(created_engines[0].calls), 1)
        self.assertEqual(len(created_engines[1].calls), 1)
        self.assertEqual(out1["predicted_level"], "DANGER")
        self.assertEqual(out1["predicted_score"], 9.2)
        self.assertGreaterEqual(out1["total_ms"], 0.0)
        self.assertEqual(out2["asr_status"], "TRANSCRIBED")


class TestInteractiveSessionAndSummary(unittest.TestCase):
    def test_interactive_session_saves_all_wavs_logs_vad_retries_and_resumes(self):
        manifest = [
            {
                "trial_id": "T-01",
                "language": "tl",
                "reference_text": "Magandang umaga po!",
                "expected_level": "NORMAL",
            },
            {
                "trial_id": "T-02",
                "language": "en",
                "reference_text": "Give me your lunch money right now.",
                "expected_level": "THREAT",
            },
            {
                "trial_id": "T-03",
                "language": "tl",
                "reference_text": "Papatayin kita ngayon!",
                "expected_level": "DANGER",
            },
        ]

        # Script controller behavior:
        # T-01: captures on attempt 1 (NORMAL) -> operator accepts
        # T-02: attempt 1 OPERATOR_RETRY ([r]), attempt 2 captures (TRANSCRIPTION_REJECTED, usb_complete=False due to missing_chunks=1) -> operator accepts
        # T-03: attempt 1 TIMEOUT -> operator presses 's' (mark uncaptured)
        class _ScriptedController:
            def __init__(self):
                self.arms = 0
                self.outcomes = [
                    (harness.CapturePacket("PIN-F360", _make_pcm_bytes(1.0), 0, 0, 10, True), "CAPTURED"),
                    (None, "OPERATOR_RETRY"),
                    (harness.CapturePacket("PIN-F360", _make_pcm_bytes(1.2), 1, 0, 11, False), "CAPTURED"),
                    (None, "TIMEOUT"),
                ]

            def arm(self):
                self.arms += 1

            def wait_for_capture(self, **kwargs):
                return self.outcomes.pop(0)

        class _ScriptedRunner:
            def get_metadata(self):
                return {"whisper_model": "large-v3", "whisper_compute_type": "int8_float16", "gpu_name": "TestGPU"}

            def evaluate_pcm(self, pcm_bytes, *, trial_id, distance):
                if trial_id == "T-01":
                    return {
                        "asr_status": "TRANSCRIBED",
                        "asr_transcript": "magandang umaga po",
                        "asr_reason": "ok",
                        "predicted_level": "NORMAL",
                        "predicted_score": 0.0,
                        "dsp_ms": 2.5,
                        "asr_ms": 180.0,
                        "context_ms": 12.0,
                        "total_ms": 194.5,
                    }
                return {
                    "asr_status": "TRANSCRIPTION_REJECTED",
                    "asr_transcript": "",
                    "asr_reason": "Low acoustic confidence",
                    "predicted_level": "NORMAL",
                    "predicted_score": 0.0,
                    "dsp_ms": 3.0,
                    "asr_ms": 210.0,
                    "context_ms": 0.0,
                    "total_ms": 213.0,
                }

        # Prompts in order:
        # T-01 pre-arm (''), T-01 post-accept ('')
        # T-02 pre-arm (''), T-02 post-accept ('')  [attempt 1 retried automatically via OPERATOR_RETRY]
        # T-03 pre-arm (''), T-03 timeout choice ('s')
        inputs = iter(["", "", "", "", "", "s"])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            captures_dir = tmp_path / "captures"
            reports_dir = tmp_path / "reports"

            report = harness.run_interactive_session(
                distance="0.3m",
                noise_condition="fan_on",
                manifest_trials=manifest,
                capture_controller=_ScriptedController(),
                pipeline_runner=_ScriptedRunner(),
                captures_dir=captures_dir,
                reports_dir=reports_dir,
                capture_timeout_s=1.0,
                input_fn=lambda _p: next(inputs),
                poll_key_fn=None,
            )

            # WAVs saved for both NORMAL and ASR-rejected clips
            wav1 = captures_dir / "0.3m" / "T-01.wav"
            wav2 = captures_dir / "0.3m" / "T-02.wav"
            wav3 = captures_dir / "0.3m" / "T-03.wav"
            self.assertTrue(wav1.exists())
            self.assertTrue(wav2.exists())
            self.assertFalse(wav3.exists())

            with wave.open(str(wav1), "rb") as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 16000))

            trials = {t["trial_id"]: t for t in report["trials"]}
            # T-01 normalized WER should be 0.0 despite casing/punctuation difference
            self.assertEqual(trials["T-01"]["wer"], 0.0)
            self.assertTrue(trials["T-01"]["usb_complete"])
            self.assertEqual(trials["T-01"]["missed_vad_attempts"], 0)

            # T-02 captured on attempt 2, missed 1 VAD attempt, and failed usb_complete due to missing_chunks=1
            self.assertEqual(trials["T-02"]["missed_vad_attempts"], 1)
            self.assertEqual(trials["T-02"]["attempt_count"], 2)
            self.assertFalse(trials["T-02"]["usb_complete"])
            self.assertEqual(trials["T-02"]["asr_status"], "TRANSCRIPTION_REJECTED")
            self.assertEqual(trials["T-02"]["wer"], 1.0)

            # T-03 timeout + [s] logged honestly
            self.assertFalse(trials["T-03"]["usb_complete"])
            self.assertEqual(trials["T-03"]["missed_vad_attempts"], 1)
            self.assertIsNone(trials["T-03"]["wav_path"])

            stats = report["vad_capture_stats"]
            self.assertEqual(stats["usb_complete_count"], 1)
            self.assertEqual(stats["first_attempt_captures"], 1)
            self.assertEqual(stats["missed_vad_attempts_total"], 2)

            # Verify --resume skips all already recorded trials
            resumed = harness.run_interactive_session(
                distance="0.3m",
                noise_condition="fan_on",
                manifest_trials=manifest,
                capture_controller=_ScriptedController(),
                pipeline_runner=_ScriptedRunner(),
                captures_dir=captures_dir,
                reports_dir=reports_dir,
                resume=True,
                input_fn=lambda _p: (_ for _ in ()).throw(AssertionError("Should not prompt on resumed trials")),
            )
            self.assertEqual(len(resumed["trials"]), 3)

    def test_summarize_live_audio_computes_exact_metrics_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports_dir = Path(tmp) / "reports"
            reports_dir.mkdir(parents=True, exist_ok=True)
            out_md = reports_dir / "live_audio_benchmark_summary.md"

            trials_03 = [
                {
                    "trial_id": "T-01", "language": "tl", "distance": "0.3m", "noise_condition": "fan_on",
                    "usb_complete": True, "missed_vad_attempts": 0, "audio_duration_s": 2.0,
                    "asr_status": "TRANSCRIBED", "reference_text": "magandang umaga po",
                    "asr_transcript": "magandang umaga po", "wer": 0.0,
                    "expected_level": "NORMAL", "predicted_level": "NORMAL", "predicted_score": 0.0,
                    "dsp_ms": 2.0, "asr_ms": 150.0, "context_ms": 10.0, "total_ms": 162.0,
                    "wav_path": "eval/live_audio_captures/0.3m/T-01.wav",
                },
                {
                    "trial_id": "T-02", "language": "en", "distance": "0.3m", "noise_condition": "fan_on",
                    "usb_complete": True, "missed_vad_attempts": 1, "audio_duration_s": 2.2,
                    "asr_status": "TRANSCRIBED", "reference_text": "we need to go",
                    "asr_transcript": "we need to wait", "wer": 0.25,
                    "expected_level": "NORMAL", "predicted_level": "THREAT", "predicted_score": 4.5,
                    "dsp_ms": 4.0, "asr_ms": 200.0, "context_ms": 14.0, "total_ms": 218.0,
                    "wav_path": "eval/live_audio_captures/0.3m/T-02.wav",
                },
                {
                    "trial_id": "T-03", "language": "tl", "distance": "0.3m", "noise_condition": "fan_on",
                    "usb_complete": True, "missed_vad_attempts": 0, "audio_duration_s": 1.8,
                    "asr_status": "TRANSCRIBED", "reference_text": "ang bagal mo",
                    "asr_transcript": "ang bagal mo", "wer": 0.0,
                    "expected_level": "WARNING", "predicted_level": "WARNING", "predicted_score": 3.0,
                    "dsp_ms": 3.0, "asr_ms": 170.0, "context_ms": 12.0, "total_ms": 185.0,
                    "wav_path": "eval/live_audio_captures/0.3m/T-03.wav",
                },
                {
                    "trial_id": "T-04", "language": "tl", "distance": "0.3m", "noise_condition": "fan_on",
                    "usb_complete": False, "missed_vad_attempts": 2, "audio_duration_s": 2.1,
                    "asr_status": "TRANSCRIPTION_REJECTED", "reference_text": "wala kang kwenta",
                    "asr_transcript": "", "wer": 1.0,
                    "expected_level": "THREAT", "predicted_level": "NORMAL", "predicted_score": 0.0,
                    "dsp_ms": 2.5, "asr_ms": 190.0, "context_ms": 0.0, "total_ms": 192.5,
                    "wav_path": "eval/live_audio_captures/0.3m/T-04.wav",
                },
                {
                    "trial_id": "T-05", "language": "tl", "distance": "0.3m", "noise_condition": "fan_on",
                    "usb_complete": True, "missed_vad_attempts": 0, "audio_duration_s": 2.4,
                    "asr_status": "TRANSCRIBED", "reference_text": "papatayin kita ngayon",
                    "asr_transcript": "papatayin kita ngayon", "wer": 0.0,
                    "expected_level": "DANGER", "predicted_level": "DANGER", "predicted_score": 9.2,
                    "dsp_ms": 5.0, "asr_ms": 250.0, "context_ms": 16.0, "total_ms": 271.0,
                    "wav_path": "eval/live_audio_captures/0.3m/T-05.wav",
                },
            ]

            (reports_dir / "live_audio_0.3m.json").write_text(
                json.dumps({"distance": "0.3m", "noise_condition": "fan_on", "trials": trials_03}),
                encoding="utf-8",
            )
            (reports_dir / "live_audio_1.0m.json").write_text(
                json.dumps({"distance": "1.0m", "noise_condition": "fan_on", "trials": trials_03[:2]}),
                encoding="utf-8",
            )

            rc = summarizer.main([
                "--reports-dir", str(reports_dir),
                "--distances", "0.3m", "1.0m", "1.8m",
                "--output", str(out_md),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(out_md.exists())
            md_text = out_md.read_text(encoding="utf-8")

            s03 = summarizer.summarize_distance_report(
                {"distance": "0.3m", "noise_condition": "fan_on", "trials": trials_03}
            )
            self.assertEqual(s03["usb_completion_rate"], 0.8)  # 4/5
            self.assertEqual(s03["missed_vad_attempts_total"], 3)
            self.assertEqual(s03["asr_acceptance_rate_all"], 0.8)  # 4/5
            self.assertEqual(s03["mean_wer"], 0.25)  # (0 + 0.25 + 0 + 1.0 + 0)/5
            self.assertEqual(s03["median_wer"], 0.0)
            self.assertEqual(s03["four_class_accuracy"], 0.6)  # T-01, T-03, T-05
            self.assertEqual(s03["binary_confusion"], {"tp": 1, "fp": 1, "fn": 1, "tn": 2})
            self.assertEqual(s03["binary_accuracy"], 0.6)
            self.assertEqual(s03["binary_precision"], 0.5)
            self.assertEqual(s03["binary_recall"], 0.5)
            self.assertEqual(s03["binary_f1"], 0.5)
            self.assertEqual(s03["normal_harmful_fpr"], 0.5)  # 1 of 2 NORMAL predicted THREAT
            self.assertEqual(s03["latencies"]["total_ms"]["p95_ms"], 271.0)
            self.assertEqual(s03["confusion_matrix"]["NORMAL"]["THREAT"], 1)
            self.assertEqual(s03["confusion_matrix"]["THREAT"]["NORMAL"], 1)

            self.assertIn("## 1. Cross-Distance Overview", md_text)
            self.assertIn("Missing distance reports (not yet run):** `live_audio_1.8m.json`", md_text)
            self.assertIn("4x4 Severity Confusion Matrix", md_text)
            self.assertIn("T-05", md_text)


if __name__ == "__main__":
    unittest.main()
