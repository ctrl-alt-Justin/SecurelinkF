"""Tests for 2-Stage Gated Gemini Audio Verification (gemini-3.5-flash-lite)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import wave
from collections import deque
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

import numpy as np
import torch
from google.genai import errors as genai_errors

if torch.cuda.is_available():
    torch_lib_dir = os.path.join(os.path.dirname(torch.__file__), "lib")
    if os.path.exists(torch_lib_dir):
        try:
            os.add_dll_directory(torch_lib_dir)
        except Exception:
            pass

WORKSPACE_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SECURELINK_DIR = os.path.join(WORKSPACE_ROOT, "securelinkdb")
if SECURELINK_DIR not in sys.path:
    sys.path.insert(0, SECURELINK_DIR)

import server  # noqa: E402
from gemini_analyzer import (  # noqa: E402
    GeminiAudioAssessment,
    GeminiAudioVerifier,
    extract_bert_suspicious_prob,
    pcm16_to_wav_bytes,
)
from incident_store import IncidentStore  # noqa: E402
from ordinary_speech_preview import OrdinarySpeechPreview  # noqa: E402
from server import TranscriptionResult, TranscriptionStatus, handle_completed_audio  # noqa: E402
from usb_manager import USBDeviceManager  # noqa: E402


def _make_pcm(duration_sec: float = 1.0, amplitude: int = 800) -> bytes:
    """Create deterministic 16 kHz mono 16-bit PCM sine wave bytes."""
    n_samples = int(16000 * duration_sec)
    t = np.linspace(0.0, duration_sec, n_samples, endpoint=False)
    samples = (amplitude * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.int16)
    return samples.tobytes()


class _FakeGeminiClient:
    """Minimal mock for google.genai.Client recording generate_content calls."""

    def __init__(self, handler):
        self.calls = []
        self._handler = handler
        self.models = self

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        return self._handler(model=model, contents=contents, config=config)


class _RateLimit429Error(Exception):
    def __init__(self, message: str = "429 RESOURCE_EXHAUSTED"):
        super().__init__(message)
        self.code = 429
        self.status_code = 429


class TestGeminiAnalyzerUnit(unittest.TestCase):
    def test_pcm16_to_wav_bytes_valid_16khz_mono(self):
        pcm = _make_pcm(duration_sec=0.8, amplitude=1200)
        wav_bytes = pcm16_to_wav_bytes(pcm)
        self.assertTrue(wav_bytes.startswith(b"RIFF"))
        self.assertEqual(wav_bytes[8:12], b"WAVE")
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.readframes(wf.getnframes()), pcm)

    def test_short_clip_skips_gemini_even_when_loud(self):
        verifier = GeminiAudioVerifier(api_key="test-key", shouting_rms_threshold=0.15)
        should_call, reasons = verifier.should_invoke(
            duration_sec=0.45,
            audio_rms=0.45,
            audio_peak=0.95,
            stage1_level="DANGER",
            stage1_score=9.0,
            is_harmful=True,
            bert_suspicious_prob=0.90,
        )
        self.assertFalse(should_call)
        self.assertEqual(reasons, [])

    def test_suspicious_bert_probability_gates_in(self):
        fake_assessment = SimpleNamespace(
            context=SimpleNamespace(
                model_used=True,
                model_label=1,
                model_confidence=0.42,
                model_probabilities={"0": 0.58, "1": 0.30, "2": 0.08, "3": 0.04},
            )
        )
        prob = extract_bert_suspicious_prob(fake_assessment)
        self.assertIsNotNone(prob)
        self.assertAlmostEqual(prob, 0.42, places=3)

        verifier = GeminiAudioVerifier(api_key="test-key")
        should_call, reasons = verifier.should_invoke(
            duration_sec=1.0,
            audio_rms=0.05,
            audio_peak=0.12,
            stage1_level="NORMAL",
            stage1_score=1.1,
            is_harmful=False,
            bert_suspicious_prob=prob,
        )
        self.assertTrue(should_call)
        self.assertTrue(any("bert_suspicious_prob" in r for r in reasons))

    def test_per_pin_cooldown_guards_rate_limit(self):
        clock = [100.0]

        def make_ok(**_kwargs):
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Tulungan niyo ako!",
                    voice_tone="distressed",
                    context_reason="Distressed call for help with tense delivery.",
                    decision="DANGER",
                    confidence=0.92,
                )
            )

        client = _FakeGeminiClient(make_ok)
        verifier = GeminiAudioVerifier(
            api_key="test-key",
            client=client,
            cooldown_sec=4.0,
            time_fn=lambda: clock[0],
        )
        pcm = _make_pcm(1.0, amplitude=3000)

        out1 = verifier.verify_audio(
            device_id="PIN-COOL-1",
            pcm_bytes=pcm,
            whisper_transcript="Tulungan niyo ako!",
            stage1_level="DANGER",
            stage1_score=8.5,
        )
        self.assertTrue(out1.invoked)
        self.assertTrue(out1.verified)
        self.assertEqual(len(client.calls), 1)

        # Within 4s cooldown for same pin -> skipped without calling client
        clock[0] = 102.0
        out2 = verifier.verify_audio(
            device_id="PIN-COOL-1",
            pcm_bytes=pcm,
            whisper_transcript="Tulungan niyo ako!",
            stage1_level="DANGER",
            stage1_score=8.5,
        )
        self.assertFalse(out2.invoked)
        self.assertFalse(out2.verified)
        self.assertTrue(out2.used_fallback)
        self.assertEqual(out2.fallback_reason, "cooldown_active")
        self.assertEqual(len(client.calls), 1)

        # Separate pin is unaffected by PIN-COOL-1's cooldown
        out_other = verifier.verify_audio(
            device_id="PIN-COOL-2",
            pcm_bytes=pcm,
            whisper_transcript="Tulungan niyo ako!",
            stage1_level="DANGER",
            stage1_score=8.5,
        )
        self.assertTrue(out_other.verified)
        self.assertEqual(len(client.calls), 2)

        # After 4s elapsed -> PIN-COOL-1 calls Gemini again
        clock[0] = 104.5
        out3 = verifier.verify_audio(
            device_id="PIN-COOL-1",
            pcm_bytes=pcm,
            whisper_transcript="Tulungan niyo ako!",
            stage1_level="DANGER",
            stage1_score=8.5,
        )
        self.assertTrue(out3.verified)
        self.assertEqual(len(client.calls), 3)

    def test_http_429_falls_back_across_chain(self):
        def handler(*, model, contents, config):
            if model in ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite"):
                raise genai_errors.APIError(
                    429,
                    {"error": {"code": 429, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}},
                )
            return SimpleNamespace(
                text=json.dumps({
                    "gemini_transcript": "Sige subukan mo!",
                    "voice_tone": "aggressive",
                    "context_reason": "Aggressive vocal challenge escalating conflict.",
                    "decision": "DANGER",
                    "confidence": 0.91,
                })
            )

        sleeps = []
        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client, sleep_fn=sleeps.append)
        pcm = _make_pcm(1.0, amplitude=4000)

        out = verifier.verify_audio(
            device_id="PIN-429",
            pcm_bytes=pcm,
            whisper_transcript="Sige subukan mo!",
            stage1_level="WARNING",
            stage1_score=3.5,
        )
        self.assertTrue(out.invoked)
        self.assertTrue(out.verified)
        self.assertFalse(out.used_fallback)
        self.assertEqual(out.model_used, "gemini-2.5-flash-lite")
        self.assertEqual(
            [c["model"] for c in client.calls],
            ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"],
        )
        self.assertEqual(sleeps, [])
        self.assertIsNotNone(out.result)
        self.assertEqual(out.result.decision, "DANGER")

    def test_503_single_retry_succeeds_after_1s_delay(self):
        attempts = 0

        def handler(*, model, contents, config):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise genai_errors.ServerError(
                    503,
                    {"error": {"code": 503, "message": "Service Unavailable", "status": "UNAVAILABLE"}},
                )
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Tulungan niyo ako!",
                    voice_tone="distressed",
                    context_reason="Distressed plea for help.",
                    decision="DANGER",
                    confidence=0.93,
                )
            )

        sleeps = []
        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client, sleep_fn=sleeps.append)
        out = verifier.verify_audio(
            device_id="PIN-503-RETRY",
            pcm_bytes=_make_pcm(1.0, amplitude=3500),
            whisper_transcript="Tulungan niyo ako!",
            stage1_level="DANGER",
            stage1_score=8.5,
        )
        self.assertTrue(out.verified)
        self.assertEqual(out.model_used, "gemini-3.1-flash-lite")
        self.assertEqual([c["model"] for c in client.calls], ["gemini-3.1-flash-lite", "gemini-3.1-flash-lite"])
        self.assertEqual(sleeps, [1.0])

    def test_503_failover_across_full_chain(self):
        def handler(*, model, contents, config):
            if model in ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite"):
                raise genai_errors.ServerError(
                    503,
                    {"error": {"code": 503, "message": "Service Unavailable", "status": "UNAVAILABLE"}},
                )
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Patay ka sakin mamaya!",
                    voice_tone="aggressive",
                    context_reason="Direct aggressive threat.",
                    decision="DANGER",
                    confidence=0.95,
                )
            )

        sleeps = []
        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client, sleep_fn=sleeps.append)
        self.assertEqual(
            verifier.model_chain,
            ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"],
        )

        out = verifier.verify_audio(
            device_id="PIN-503-CHAIN",
            pcm_bytes=_make_pcm(1.0, amplitude=4000),
            whisper_transcript="Patay ka sakin mamaya!",
            stage1_level="DANGER",
            stage1_score=8.5,
        )
        self.assertTrue(out.invoked)
        self.assertTrue(out.verified)
        self.assertFalse(out.used_fallback)
        self.assertEqual(out.model_used, "gemini-2.5-flash-lite")
        self.assertEqual(
            [c["model"] for c in client.calls],
            [
                "gemini-3.1-flash-lite",
                "gemini-3.1-flash-lite",
                "gemini-3.5-flash-lite",
                "gemini-3.5-flash-lite",
                "gemini-2.5-flash-lite",
            ],
        )
        self.assertEqual(sleeps, [1.0, 1.0])

    def test_500_504_and_timeout_immediate_failover_without_delay(self):
        def handler(*, model, contents, config):
            if model == "gemini-3.1-flash-lite":
                raise genai_errors.ServerError(500, {"error": {"code": 500, "message": "Internal Error"}})
            if model == "gemini-3.5-flash-lite":
                raise TimeoutError("Request timed out")
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Biro lang!",
                    voice_tone="joking",
                    context_reason="Playful joke.",
                    decision="SAFE",
                    confidence=0.90,
                )
            )

        sleeps = []
        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client, sleep_fn=sleeps.append)
        out = verifier.verify_audio(
            device_id="PIN-TIMEOUT",
            pcm_bytes=_make_pcm(1.0, amplitude=2500),
            whisper_transcript="Biro lang!",
            stage1_level="WARNING",
            stage1_score=3.0,
        )
        self.assertTrue(out.verified)
        self.assertEqual(out.model_used, "gemini-2.5-flash-lite")
        self.assertEqual(
            [c["model"] for c in client.calls],
            ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"],
        )
        self.assertEqual(sleeps, [])

    def test_all_models_exhausted_falls_back_to_stage1(self):
        def handler(*, model, contents, config):
            if model == "gemini-3.1-flash-lite":
                raise genai_errors.ServerError(503, {"error": {"code": 503, "message": "Unavailable"}})
            if model == "gemini-3.5-flash-lite":
                raise genai_errors.ServerError(504, {"error": {"code": 504, "message": "Gateway Timeout"}})
            raise genai_errors.APIError(429, {"error": {"code": 429, "message": "Rate limited"}})

        sleeps = []
        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client, sleep_fn=sleeps.append)
        out = verifier.verify_audio(
            device_id="PIN-ALL-FAIL",
            pcm_bytes=_make_pcm(1.0, amplitude=3500),
            whisper_transcript="Papatayin kita!",
            stage1_level="DANGER",
            stage1_score=8.5,
        )
        self.assertTrue(out.invoked)
        self.assertFalse(out.verified)
        self.assertTrue(out.used_fallback)
        self.assertEqual(out.model_used, "gemini-2.5-flash-lite")
        self.assertEqual(out.fallback_reason, "api_error:APIError")
        self.assertEqual(
            [c["model"] for c in client.calls],
            ["gemini-3.1-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"],
        )
        self.assertEqual(sleeps, [1.0])
        meta = out.to_metadata_dict()
        self.assertEqual(meta["stage2_status"], "FAILED_FALLBACK")
        self.assertEqual(meta["stage2_model"], "gemini-2.5-flash-lite")
        self.assertEqual(meta["stage2_error"], "429 Quota Exceeded")
        self.assertEqual(meta["stage2"]["stage2_error"], "429 Quota Exceeded")
        health = verifier.get_health()
        self.assertFalse(health["healthy"])
        self.assertEqual(health["last_status"], "FAILED_FALLBACK")
        self.assertEqual(health["last_error"], "429 Quota Exceeded")
        self.assertEqual(health["today_call_count"], 1)

    def test_missing_api_key_falls_back_without_consuming_cooldown(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            verifier = GeminiAudioVerifier(api_key="")
            pcm = _make_pcm(1.0, amplitude=3000)
            out = verifier.verify_audio(
                device_id="PIN-NOKEY",
                pcm_bytes=pcm,
                whisper_transcript="Papatayin kita!",
                stage1_level="DANGER",
                stage1_score=8.5,
            )
            self.assertFalse(out.invoked)
            self.assertFalse(out.verified)
            self.assertTrue(out.used_fallback)
            self.assertEqual(out.fallback_reason, "missing_api_key")
            self.assertNotIn("PIN-NOKEY", verifier._last_call_by_pin)


class TestTwoStagePipelineIntegration(unittest.IsolatedAsyncioTestCase):
    async def test_a_calm_normal_speech_makes_zero_gemini_calls(self):
        """(a) Calm normal speech -> confirm 0 Gemini calls made and marked SAFE locally."""
        pcm = _make_pcm(duration_sec=1.2, amplitude=900)  # rms ~ 0.019 (< shouting threshold)
        client = _FakeGeminiClient(lambda **_k: (_ for _ in ()).throw(AssertionError("Gemini must not be called")))
        verifier = GeminiAudioVerifier(api_key="test-key", client=client)

        res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Kumain ka na ba sa canteen kanina?",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.18},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        preview = OrdinarySpeechPreview()
        mock_reg = {"PIN-CALM": {"id": "PIN-CALM", "state": "VAD ARMED", "online": True}}

        with tempfile.TemporaryDirectory() as tmpdir:
            store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch.object(server, "gemini_verifier", verifier),
                    patch.object(server, "incident_store", store),
                    patch.object(server, "ordinary_speech_preview", preview),
                    patch.object(server, "process_audio_buffer", return_value=(res, pcm)),
                    patch.object(server, "broadcast_to_ui", bcast),
                    patch.object(server, "AUDIO_RECORDINGS_DIR", tmpdir),
                    patch.object(server, "registered_devices", mock_reg),
                    patch.object(server, "active_pins", {ws: "PIN-CALM"}),
                    patch.object(server, "recent_incidents", deque(maxlen=50)),
                    patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
                ):
                    await handle_completed_audio("PIN-CALM", pcm, websocket=ws, source="ESP32_DIRECT")
                self.assertEqual(store.count_incidents(), 0)
            finally:
                store.close()

        self.assertEqual(len(client.calls), 0)
        ws.send_text.assert_not_called()
        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(incident_events, [])

    async def test_b_flagged_phrase_joking_tone_downgrades_to_safe(self):
        """(b) Flagged phrase in a joking tone -> Gemini runs once and downgrades to SAFE."""
        pcm = _make_pcm(duration_sec=1.2, amplitude=1500)

        def handler(*, model, contents, config):
            self.assertEqual(model, "gemini-3.1-flash-lite")
            self.assertEqual(config.response_mime_type, "application/json")
            audio_part = contents[1]
            self.assertEqual(audio_part.inline_data.mime_type, "audio/wav")
            self.assertTrue(audio_part.inline_data.data.startswith(b"RIFF"))
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Papatayin kita mamaya sa ML hahaha!",
                    voice_tone="joking",
                    context_reason="Speaker is laughing playfully about a Mobile Legends game match.",
                    decision="SAFE",
                    confidence=0.95,
                )
            )

        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client)

        res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Papatayin kita mamaya!",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.22},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        preview = MagicMock()
        mock_reg = {"PIN-JOKE": {"id": "PIN-JOKE", "state": "VAD ARMED", "online": True}}

        with tempfile.TemporaryDirectory() as tmpdir:
            store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch.object(server, "gemini_verifier", verifier),
                    patch.object(server, "incident_store", store),
                    patch.object(server, "ordinary_speech_preview", preview),
                    patch.object(server, "process_audio_buffer", return_value=(res, pcm)),
                    patch.object(server, "broadcast_to_ui", bcast),
                    patch.object(server, "AUDIO_RECORDINGS_DIR", tmpdir),
                    patch.object(server, "registered_devices", mock_reg),
                    patch.object(server, "active_pins", {ws: "PIN-JOKE"}),
                    patch.object(server, "recent_incidents", deque(maxlen=50)),
                    patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
                ):
                    await handle_completed_audio("PIN-JOKE", pcm, websocket=ws, source="ESP32_DIRECT")
                self.assertEqual(store.count_incidents(), 0)
            finally:
                store.close()

        preview.publish.assert_called_once()
        pub_kwargs = preview.publish.call_args.kwargs
        self.assertEqual(pub_kwargs["stage2"]["stage2_status"], "VERIFIED")
        self.assertEqual(pub_kwargs["stage2"]["stage2_model"], "gemini-3.1-flash-lite")
        self.assertEqual(pub_kwargs["stage2"]["voice_tone"], "joking")
        self.assertIn("Mobile Legends", pub_kwargs["stage2"]["context_reason"])
        health_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "gemini_health_update"]
        self.assertEqual(len(health_events), 1)
        self.assertTrue(health_events[0]["gemini_health"]["healthy"])
        self.assertEqual(health_events[0]["gemini_health"]["today_call_count"], 1)

        self.assertEqual(len(client.calls), 1)
        ws.send_text.assert_not_called()
        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(incident_events, [])

    async def test_c_flagged_phrase_aggressive_tone_confirms_danger_and_triggers(self):
        """(c) Flagged phrase in aggressive/shouting tone -> Gemini confirms DANGER and sends TRIGGER:DANGER."""
        pcm = _make_pcm(duration_sec=1.2, amplitude=6500)

        def handler(*, model, contents, config):
            self.assertEqual(model, "gemini-3.1-flash-lite")
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Papatayin kita mamaya sa gate!",
                    voice_tone="aggressive",
                    context_reason="Angry shouting threat of physical violence directed at someone.",
                    decision="DANGER",
                    confidence=0.98,
                )
            )

        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client)

        res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Papatayin kita mamaya sa gate!",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.20},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        mock_reg = {"PIN-DANGER": {"id": "PIN-DANGER", "state": "VAD ARMED", "online": True}}

        with tempfile.TemporaryDirectory() as tmpdir:
            store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch.object(server, "gemini_verifier", verifier),
                    patch.object(server, "incident_store", store),
                    patch.object(server, "process_audio_buffer", return_value=(res, pcm)),
                    patch.object(server, "broadcast_to_ui", bcast),
                    patch.object(server, "AUDIO_RECORDINGS_DIR", tmpdir),
                    patch.object(server, "registered_devices", mock_reg),
                    patch.object(server, "active_pins", {ws: "PIN-DANGER"}),
                    patch.object(server, "recent_incidents", deque(maxlen=50)),
                    patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
                ):
                    await handle_completed_audio("PIN-DANGER", pcm, websocket=ws, source="ESP32_DIRECT")
                self.assertEqual(store.count_incidents(), 1)
            finally:
                store.close()

        self.assertEqual(len(client.calls), 1)
        ws.send_text.assert_awaited_once_with("TRIGGER:DANGER")
        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(len(incident_events), 1)
        evt = incident_events[0]
        self.assertEqual(evt["level"], "DANGER")
        self.assertTrue(evt["gemini_verified"])
        self.assertEqual(evt["gemini_model"], "gemini-3.1-flash-lite")
        self.assertEqual(evt["voice_tone"], "aggressive")
        self.assertEqual(evt["gemini_decision"], "DANGER")

    async def test_warning_decision_does_not_fire_trigger_danger(self):
        """WARNING verification saves for review without waking the OV3660 camera."""
        pcm = _make_pcm(duration_sec=1.0, amplitude=3000)

        def handler(*, model, contents, config):
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Akin na baon mo kung ayaw mong mapahiya.",
                    voice_tone="tense",
                    context_reason="Tense extortionate bullying without an immediate physical attack.",
                    decision="WARNING",
                    confidence=0.86,
                )
            )

        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client)

        res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Akin na baon mo!",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.25},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        mock_reg = {"PIN-WARN": {"id": "PIN-WARN", "state": "VAD ARMED", "online": True}}

        with tempfile.TemporaryDirectory() as tmpdir:
            store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch.object(server, "gemini_verifier", verifier),
                    patch.object(server, "incident_store", store),
                    patch.object(server, "process_audio_buffer", return_value=(res, pcm)),
                    patch.object(server, "broadcast_to_ui", bcast),
                    patch.object(server, "AUDIO_RECORDINGS_DIR", tmpdir),
                    patch.object(server, "registered_devices", mock_reg),
                    patch.object(server, "active_pins", {ws: "PIN-WARN"}),
                    patch.object(server, "recent_incidents", deque(maxlen=50)),
                    patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
                ):
                    await handle_completed_audio("PIN-WARN", pcm, websocket=ws, source="ESP32_DIRECT")
                self.assertEqual(store.count_incidents(), 1)
            finally:
                store.close()

        ws.send_text.assert_not_called()
        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(len(incident_events), 1)
        self.assertEqual(incident_events[0]["level"], "WARNING")
        self.assertFalse(incident_events[0]["video"])
        self.assertTrue(incident_events[0]["human_review_required"])
        self.assertEqual(incident_events[0]["transcript"], "Akin na baon mo kung ayaw mong mapahiya.")

    async def test_threat_decision_saves_threat_without_trigger_danger(self):
        """THREAT verification saves a non-camera THREAT (4.0-7.8) for counselor review."""
        pcm = _make_pcm(duration_sec=1.0, amplitude=3500)

        def handler(*, model, contents, config):
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Wala kang kwenta, ang bobo mo naman sa klase.",
                    voice_tone="tense",
                    context_reason="Targeted verbal harassment with condescending hostile tone.",
                    decision="THREAT",
                    confidence=0.91,
                )
            )

        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client)

        res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Wala kang kwenta, ang bobo mo!",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.21},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        mock_reg = {"PIN-THREAT": {"id": "PIN-THREAT", "state": "VAD ARMED", "online": True}}

        with tempfile.TemporaryDirectory() as tmpdir:
            store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch.object(server, "gemini_verifier", verifier),
                    patch.object(server, "incident_store", store),
                    patch.object(server, "process_audio_buffer", return_value=(res, pcm)),
                    patch.object(server, "broadcast_to_ui", bcast),
                    patch.object(server, "AUDIO_RECORDINGS_DIR", tmpdir),
                    patch.object(server, "registered_devices", mock_reg),
                    patch.object(server, "active_pins", {ws: "PIN-THREAT"}),
                    patch.object(server, "recent_incidents", deque(maxlen=50)),
                    patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
                ):
                    await handle_completed_audio("PIN-THREAT", pcm, websocket=ws, source="ESP32_DIRECT")
                self.assertEqual(store.count_incidents(), 1)
            finally:
                store.close()

        ws.send_text.assert_not_called()
        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(len(incident_events), 1)
        evt = incident_events[0]
        self.assertEqual(evt["level"], "THREAT")
        self.assertGreaterEqual(evt["score"], 4.0)
        self.assertLess(evt["score"], 8.0)
        self.assertFalse(evt["video"])
        self.assertEqual(evt["gemini_decision"], "THREAT")

    def test_normal_and_legacy_safe_coercion(self):
        """GeminiAudioAssessment accepts NORMAL directly and coerces legacy SAFE to NORMAL."""
        direct = GeminiAudioAssessment(
            gemini_transcript="Tara kain na tayo",
            voice_tone="calm",
            context_reason="Friendly lunchtime invitation.",
            decision="NORMAL",
            confidence=0.95,
        )
        legacy = GeminiAudioAssessment(
            gemini_transcript="Tara kain na tayo",
            voice_tone="joking",
            context_reason="Friendly playful banter.",
            decision="SAFE",
            confidence=0.92,
        )
        self.assertEqual(direct.decision, "NORMAL")
        self.assertEqual(legacy.decision, "NORMAL")

    async def test_untranscribed_loud_shouting_triggers_gemini_and_danger(self):
        """Loud shouting/crying with empty Whisper output still reaches Gemini and triggers DANGER."""
        pcm = _make_pcm(duration_sec=1.1, amplitude=10000)  # rms ~ 0.216 (>= 0.15)

        def handler(*, model, contents, config):
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Tulong! Bitawan mo ako!",
                    voice_tone="shouting",
                    context_reason="Loud distressed screaming for help detected directly from waveform.",
                    decision="DANGER",
                    confidence=0.94,
                )
            )

        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client, shouting_rms_threshold=0.15)

        # Whisper returned NO_SPEECH despite shouting audio
        res = TranscriptionResult(
            status=TranscriptionStatus.NO_SPEECH,
            transcript="",
            reason="Whisper found no speech segments",
            metrics={},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        mock_reg = {"PIN-SHOUT": {"id": "PIN-SHOUT", "state": "VAD ARMED", "online": True}}

        with tempfile.TemporaryDirectory() as tmpdir:
            store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch.object(server, "gemini_verifier", verifier),
                    patch.object(server, "incident_store", store),
                    patch.object(server, "process_audio_buffer", return_value=(res, pcm)),
                    patch.object(server, "broadcast_to_ui", bcast),
                    patch.object(server, "AUDIO_RECORDINGS_DIR", tmpdir),
                    patch.object(server, "registered_devices", mock_reg),
                    patch.object(server, "active_pins", {ws: "PIN-SHOUT"}),
                    patch.object(server, "recent_incidents", deque(maxlen=50)),
                    patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
                ):
                    await handle_completed_audio("PIN-SHOUT", pcm, websocket=ws, source="ESP32_DIRECT")
                self.assertEqual(store.count_incidents(), 1)
            finally:
                store.close()

        self.assertEqual(len(client.calls), 1)
        ws.send_text.assert_awaited_once_with("TRIGGER:DANGER")
        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(len(incident_events), 1)
        self.assertEqual(incident_events[0]["level"], "DANGER")
        self.assertEqual(incident_events[0]["voice_tone"], "shouting")
        self.assertEqual(incident_events[0]["transcript"], "Tulong! Bitawan mo ako!")

    async def test_offline_fallback_preserves_stage1_decision(self):
        """Offline or missing GEMINI_API_KEY preserves Stage 1 TagalogBERT / ContextEngine verdict."""
        pcm = _make_pcm(duration_sec=1.0, amplitude=2500)
        def raise_offline(**_kwargs):
            raise ConnectionError("Network unreachable")

        client = _FakeGeminiClient(raise_offline)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client)

        res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Papatayin kita mamaya sa gate!",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.25},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        mock_reg = {"PIN-OFFLINE": {"id": "PIN-OFFLINE", "state": "VAD ARMED", "online": True}}

        with tempfile.TemporaryDirectory() as tmpdir:
            store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch.object(server, "gemini_verifier", verifier),
                    patch.object(server, "incident_store", store),
                    patch.object(server, "process_audio_buffer", return_value=(res, pcm)),
                    patch.object(server, "broadcast_to_ui", bcast),
                    patch.object(server, "AUDIO_RECORDINGS_DIR", tmpdir),
                    patch.object(server, "registered_devices", mock_reg),
                    patch.object(server, "active_pins", {ws: "PIN-OFFLINE"}),
                    patch.object(server, "recent_incidents", deque(maxlen=50)),
                    patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
                ):
                    await handle_completed_audio("PIN-OFFLINE", pcm, websocket=ws, source="ESP32_DIRECT")
                self.assertEqual(store.count_incidents(), 1)
            finally:
                store.close()

        ws.send_text.assert_awaited_once_with("TRIGGER:DANGER")
        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(len(incident_events), 1)
        self.assertFalse(incident_events[0]["gemini_verified"])
        self.assertEqual(incident_events[0]["gemini_fallback_reason"], "api_error:ConnectionError")
        self.assertEqual(incident_events[0]["level"], "DANGER")

    async def test_e2e_503_failover_logs_succeeded_model_and_verifies_danger(self):
        """When primary model returns 503 twice, failover model completes Stage 2 and logs model=<used>."""
        pcm = _make_pcm(duration_sec=1.2, amplitude=6500)

        def handler(*, model, contents, config):
            if model == "gemini-3.1-flash-lite":
                raise genai_errors.ServerError(
                    503,
                    {"error": {"code": 503, "message": "Service Unavailable", "status": "UNAVAILABLE"}},
                )
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Papatayin kita mamaya sa gate!",
                    voice_tone="aggressive",
                    context_reason="Hostile shouted threat verified on failover model.",
                    decision="DANGER",
                    confidence=0.97,
                )
            )

        sleeps = []
        client = _FakeGeminiClient(handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client, sleep_fn=sleeps.append)
        res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Papatayin kita mamaya sa gate!",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.20},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        mock_reg = {"PIN-F360": {"id": "PIN-F360", "state": "VAD ARMED", "online": True}}
        out_buf = io.StringIO()

        with tempfile.TemporaryDirectory() as tmpdir:
            store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch.object(server, "gemini_verifier", verifier),
                    patch.object(server, "incident_store", store),
                    patch.object(server, "process_audio_buffer", return_value=(res, pcm)),
                    patch.object(server, "broadcast_to_ui", bcast),
                    patch.object(server, "AUDIO_RECORDINGS_DIR", tmpdir),
                    patch.object(server, "registered_devices", mock_reg),
                    patch.object(server, "active_pins", {ws: "PIN-F360"}),
                    patch.object(server, "recent_incidents", deque(maxlen=50)),
                    patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
                    contextlib.redirect_stdout(out_buf),
                ):
                    await handle_completed_audio("PIN-F360", pcm, websocket=ws, source="ESP32_DIRECT")
                self.assertEqual(store.count_incidents(), 1)
            finally:
                store.close()

        ws.send_text.assert_awaited_once_with("TRIGGER:DANGER")
        self.assertEqual(sleeps, [1.0])
        self.assertEqual(
            [c["model"] for c in client.calls],
            ["gemini-3.1-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash-lite"],
        )
        stage2_logs = [line for line in out_buf.getvalue().splitlines() if line.startswith("[GEMINI-STAGE2]")]
        self.assertEqual(len(stage2_logs), 1)
        self.assertIn("model=gemini-3.5-flash-lite", stage2_logs[0])
        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(incident_events[0]["gemini_model"], "gemini-3.5-flash-lite")
        self.assertEqual(incident_events[0]["stage2_status"], "VERIFIED")
        self.assertEqual(incident_events[0]["stage2_model"], "gemini-3.5-flash-lite")
        self.assertEqual(incident_events[0]["voice_tone"], "aggressive")
        self.assertIn("failover model", incident_events[0]["context_reason"])
        self.assertIsNone(incident_events[0]["stage2_error"])
        self.assertEqual(incident_events[0]["stage2"]["stage2_model"], "gemini-3.5-flash-lite")

    async def test_health_and_system_info_expose_gemini_health(self):
        client = _FakeGeminiClient(
            lambda **_k: (_ for _ in ()).throw(
                genai_errors.ServerError(503, {"error": {"code": 503, "message": "Service Unavailable"}})
            )
        )
        verifier = GeminiAudioVerifier(api_key="test-key", client=client, sleep_fn=lambda _s: None)
        out = verifier.verify_audio(
            device_id="PIN-HEALTH",
            pcm_bytes=_make_pcm(1.0, amplitude=3500),
            whisper_transcript="Papatayin kita!",
            stage1_level="DANGER",
            stage1_score=8.5,
        )
        self.assertEqual(out.stage2_status, "FAILED_FALLBACK")
        self.assertEqual(out.stage2_error, "503 Service Unavailable")

        transport = httpx.ASGITransport(app=server.app)
        with patch.object(server, "gemini_verifier", verifier):
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8080") as http:
                r_health = await http.get("/health")
                r_info = await http.get("/api/system/info")

        self.assertEqual(r_health.status_code, 200)
        self.assertEqual(r_info.status_code, 200)
        for body in (r_health.json(), r_info.json()):
            gh = body["gemini_health"]
            self.assertEqual(gh["last_model"], "gemini-2.5-flash-lite")
            self.assertEqual(gh["last_status"], "FAILED_FALLBACK")
            self.assertEqual(gh["last_error"], "503 Service Unavailable")
            self.assertEqual(gh["today_call_count"], 1)


if __name__ == "__main__":
    unittest.main()
