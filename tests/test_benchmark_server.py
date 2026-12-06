import asyncio
import io
import json
import logging
from pathlib import Path
import sys
import tempfile
import unittest
import wave

import httpx
import numpy as np

from eval import benchmark_server


def _pcm(duration_s: float = 1.0) -> bytes:
    n = int(16000 * duration_s)
    t = np.arange(n, dtype=np.float32) / 16000.0
    return (np.sin(2.0 * np.pi * 300.0 * t) * 4000.0).astype(np.int16).tobytes()


class _MockUSBDeviceManager:
    def __init__(
        self,
        on_audio_complete=None,
        verify_credential_fn=None,
        on_device_update=None,
    ):
        self.on_audio_complete = on_audio_complete
        self.verify_credential_fn = verify_credential_fn
        self.on_device_update = on_device_update
        self.is_authenticated = True
        self.device_id = "PIN-F360"
        self.current_port_name = "COM5"
        self.fw_version = "2.1"
        self.audio_streaming = False
        self.current_stream_seq = 0
        self.missing_chunks = 0
        self.duplicate_chunks = 0
        self.audio_chunks_received = 0
        self.stopped = False

    def connect(self, port):
        self.current_port_name = port
        return True, "Connected"

    def start(self):
        return None

    def stop(self):
        self.stopped = True


class _MockPipelineRunner:
    def get_metadata(self):
        return {
            "whisper_model": "large-v3",
            "whisper_compute_type": "int8_float16",
            "gpu_name": "TestGPU",
        }

    def evaluate_pcm(self, pcm_bytes, *, trial_id, distance):
        return {
            "asr_status": "TRANSCRIBED",
            "asr_transcript": "magandang umaga po",
            "asr_reason": "ok",
            "predicted_level": "NORMAL",
            "predicted_score": 0.0,
            "dsp_ms": 2.0,
            "asr_ms": 140.0,
            "context_ms": 8.0,
            "total_ms": 150.0,
        }


class TestBenchmarkServerBridge(unittest.IsolatedAsyncioTestCase):
    def _manifest(self):
        return [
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
        ]

    def test_usb_log_redirector_isolates_usb_spam_from_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "usb_benchmark.log"
            fake_terminal = io.StringIO()
            fake_err = io.StringIO()
            orig_out, orig_err = sys.stdout, sys.stderr
            sys.stdout = fake_terminal
            sys.stderr = fake_err
            try:
                with benchmark_server.USBLogRedirector(log_path) as redirector:
                    usb_logger = logging.getLogger("securelink.usb")
                    usb_logger.info("[PING-RAW] Received: SL:PING:88")
                    print("[USB-SERIAL] Heartbeat frame")
                    print("[BRIDGE] Clean prompt status line")
                    redirector.reroute_loggers()
            finally:
                sys.stdout = orig_out
                sys.stderr = orig_err

            terminal_out = fake_terminal.getvalue()
            log_out = log_path.read_text(encoding="utf-8")
            self.assertIn("[BRIDGE] Clean prompt status line", terminal_out)
            self.assertNotIn("[PING-RAW]", terminal_out)
            self.assertNotIn("[USB-SERIAL]", terminal_out)
            self.assertIn("[PING-RAW] Received: SL:PING:88", log_out)
            self.assertIn("[USB-SERIAL] Heartbeat frame", log_out)

    async def test_endpoints_stray_filter_interruption_accept_and_save_and_quit(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            captures_dir = tmp_path / "captures"
            reports_dir = tmp_path / "reports"
            shutdown_called = {"count": 0}

            now_val = [100.0]

            def _mono():
                now_val[0] += 0.01
                return now_val[0]

            engine = benchmark_server.BenchmarkEngine(
                manifest_trials=self._manifest(),
                pipeline_runner=_MockPipelineRunner(),
                usb_manager_cls=_MockUSBDeviceManager,
                verify_credential_fn=lambda _d, _m=None: (True, None),
                distance="0.3m",
                noise_condition="fan_on",
                captures_dir=captures_dir,
                reports_dir=reports_dir,
                monotonic_fn=_mono,
                sleep_fn=lambda _s: None,
            )
            # Initial auth handshake completes once at startup
            engine._wrapped_verify_credential("PIN-F360", "AA:BB:CC:DD:EE:FF")

            app = benchmark_server.create_app(
                engine,
                shutdown_fn=lambda: shutdown_called.__setitem__(
                    "count", shutdown_called["count"] + 1
                ),
            )
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                # 1. Initial GET /state
                st = (await client.get("/state")).json()
                self.assertEqual(st["status"], "IDLE")
                self.assertEqual(st["current_trial"]["trial_id"], "T-01")
                self.assertEqual(st["total_trials"], 2)

                # 2. Stray unarmed stream is silently ignored
                engine._usb.current_stream_seq = 1
                engine._usb.on_device_update({"state": "STREAMING AUDIO (USB)", "online": True})
                engine._usb.on_audio_complete("PIN-F360", _pcm(1.0))
                st = (await client.get("/state")).json()
                self.assertEqual(st["status"], "IDLE")

                # 3. Arm capture, then simulate mid-stream re-authentication -> INTERRUPTED
                st = (await client.post("/arm")).json()
                self.assertEqual(st["status"], "ARMED")
                engine._usb.current_stream_seq = 2
                engine._usb.on_device_update({"state": "STREAMING AUDIO (USB)", "online": True})
                engine._wrapped_verify_credential("PIN-F360", "AA:BB:CC:DD:EE:FF")
                st = (await client.get("/state")).json()
                self.assertEqual(st["status"], "INTERRUPTED")
                self.assertEqual(st["interruption_reason"], "re-handshake")
                self.assertEqual(st["counters"]["interrupted_usb_streams"], 1)

                # 4. Restart / re-arm same trial (still T-01), capture complete stream
                st = (await client.post("/restart")).json()
                self.assertEqual(st["status"], "ARMED")
                self.assertEqual(st["counters"]["retries_current_trial"], 1)

                # Pre-arm old stream (started earlier) must be ignored
                engine._current_stream_started_at = engine._armed_at - 1.0
                engine._usb.on_audio_complete("PIN-F360", _pcm(0.6))
                self.assertEqual((await client.get("/state")).json()["status"], "ARMED")

                # Real armed stream arrives
                engine._usb.current_stream_seq = 3
                engine._usb.on_device_update({"state": "STREAMING AUDIO (USB)", "online": True})
                engine._usb.audio_chunks_received += 5
                engine._usb.on_audio_complete("PIN-F360", _pcm(1.1))

                for _ in range(30):
                    st = (await client.get("/state")).json()
                    if st["status"] == "READY_FOR_REVIEW":
                        break
                    await asyncio.sleep(0.02)

                self.assertEqual(st["status"], "READY_FOR_REVIEW")
                self.assertEqual(st["last_result"]["asr_transcript"], "magandang umaga po")
                self.assertEqual(st["last_result"]["wer"], 0.0)

                # 5. Accept writes WAV + JSON and advances to T-02
                st = (await client.post("/accept")).json()
                self.assertEqual(st["status"], "IDLE")
                self.assertEqual(st["completed_count"], 1)
                self.assertEqual(st["current_trial"]["trial_id"], "T-02")

                wav_file = captures_dir / "0.3m" / "T-01.wav"
                self.assertTrue(wav_file.exists())
                with wave.open(str(wav_file), "rb") as wf:
                    self.assertEqual((wf.getnchannels(), wf.getsampwidth(), wf.getframerate()), (1, 2, 16000))

                json_file = reports_dir / "live_audio_0.3m.json"
                self.assertTrue(json_file.exists())
                report_data = json.loads(json_file.read_text(encoding="utf-8"))
                self.assertEqual(report_data["trials"][0]["interrupted_usb_streams"], 1)
                self.assertEqual(report_data["vad_capture_stats"]["interrupted_usb_streams_total"], 1)

                # 6. POST /config switches distance and resets index for new distance
                st_cfg = (await client.post("/config", json={"distance": "1.0m", "noise_condition": "fan_on"})).json()
                self.assertEqual(st_cfg["distance"], "1.0m")
                self.assertEqual(st_cfg["completed_count"], 0)

                # Switch back to 0.3m and verify saved progress resumes at T-02
                st_back = (await client.post("/config", json={"distance": "0.3m", "noise_condition": "fan_on"})).json()
                self.assertEqual(st_back["completed_count"], 1)
                self.assertEqual(st_back["current_trial"]["trial_id"], "T-02")

                # 7. POST /save_and_quit writes summary markdown and schedules shutdown
                quit_resp = (await client.post("/save_and_quit")).json()
                self.assertEqual(quit_resp["status"], "shutting_down")
                self.assertTrue((reports_dir / "live_audio_benchmark_summary.md").exists())
                await asyncio.sleep(0.35)
                self.assertEqual(shutdown_called["count"], 1)


if __name__ == "__main__":
    unittest.main()
