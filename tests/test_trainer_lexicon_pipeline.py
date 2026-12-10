"""End-to-end tests connecting Word Selector Trainer -> Faster-Whisper hotwords -> Stage 1 Gate -> Gemini Stage 2."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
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
from gemini_analyzer import GeminiAudioAssessment, GeminiAudioVerifier  # noqa: E402
from incident_store import IncidentStore  # noqa: E402
from server import (  # noqa: E402
    TranscriptionResult,
    TranscriptionStatus,
    handle_completed_audio,
    process_audio_buffer,
)


def _make_pcm(duration_sec: float = 1.0, amplitude: int = 1800) -> bytes:
    n_samples = int(16000 * duration_sec)
    t = np.linspace(0.0, duration_sec, n_samples, endpoint=False)
    samples = (amplitude * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.int16)
    return samples.tobytes()


class _FakeGeminiClient:
    def __init__(self, handler):
        self.calls = []
        self._handler = handler
        self.models = self

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        return self._handler(model=model, contents=contents, config=config)


class TestTrainerLexiconPipeline(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.store = IncidentStore(os.path.join(self._tmpdir.name, "incidents.db"))
        self.addCleanup(self.store.close)
        store_patch = patch.object(server, "incident_store", self.store)
        store_patch.start()
        self.addCleanup(store_patch.stop)
        server.trainer_lexicon.refresh()
        self.http = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server.app, client=("127.0.0.1", 45678)),
            base_url="http://127.0.0.1:8080",
        )
        self.addAsyncCleanup(self.http.aclose)

    async def test_trainer_crud_hotwords_cap_and_live_cache_refresh(self):
        """Adding, editing, and deleting trainer words refreshes cache and injects <=25 space-separated Whisper hotwords."""
        for idx in range(30):
            suffix = chr(ord("a") + (idx // 26)) + chr(ord("a") + (idx % 26))
            r = await self.http.post(
                "/api/training-feedback",
                json={"term": f"slang{suffix}", "text": "", "label": None, "approved": True},
            )
            self.assertEqual(r.status_code, 200)

        r_bisakol = await self.http.post(
            "/api/training-feedback",
            json={
                "term": "Bisakol",
                "text": "Bisakol ka ba talaga?",
                "label": 1,
                "approved": True,
            },
        )
        self.assertEqual(r_bisakol.status_code, 200)
        r_tukmol = await self.http.post(
            "/api/training-feedback",
            json={"term": "tukmol", "text": "", "label": None, "approved": True},
        )
        self.assertEqual(r_tukmol.status_code, 200)

        # Verify Whisper receives top 25 space-separated hotwords and keeps initial_prompt=None
        pcm = _make_pcm(duration_sec=0.8, amplitude=3000)
        mock_whisper = MagicMock()
        mock_whisper.transcribe.return_value = (
            iter([MagicMock(text="Bisakol ka ba?", avg_logprob=-0.20, no_speech_prob=0.05, compression_ratio=1.0)]),
            MagicMock(language="tl"),
        )
        with (
            patch.object(server, "has_whisper", True),
            patch.object(server, "whisper_model", mock_whisper),
            patch.object(server, "ENABLE_NSNET2", False),
        ):
            process_audio_buffer(pcm)

        _, kwargs = mock_whisper.transcribe.call_args
        self.assertIsNone(kwargs["initial_prompt"])
        self.assertIn("hotwords", kwargs)
        hw_tokens = kwargs["hotwords"].split()
        self.assertEqual(len(hw_tokens), 25)
        self.assertIn("tukmol", hw_tokens)
        self.assertIn("bisakol", hw_tokens)

        # Edit tukmol via PUT -> reflects immediately in cache
        r_put = await self.http.put(
            "/api/training-feedback/tukmol",
            json={"label": 1, "notes": "Frequent school insult"},
        )
        self.assertEqual(r_put.status_code, 200)
        matches = server.trainer_lexicon.match_transcript("Para kang tukmol!")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["category"], "Verbal Bullying/Slur")
        self.assertEqual(matches[0]["notes"], "Frequent school insult")

        # Delete tukmol -> immediately removed from hotwords and Stage 1 matches
        r_del = await self.http.delete("/api/training-feedback/tukmol")
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(server.trainer_lexicon.match_transcript("Para kang tukmol!"), [])
        self.assertNotIn("tukmol", server.trainer_lexicon.get_hotwords(limit=25))

    async def test_trainer_slang_aggressive_triggers_stage2_with_dynamic_prompt(self):
        """'Bisakol ka ba?' trips stage2_gate=True even when Stage 1 BERT=NORMAL, injects custom slang section, and verifies WARNING."""
        await self.http.post(
            "/api/training-feedback",
            json={
                "term": "bisakol",
                "text": "Bisakol ka ba talaga?",
                "label": 1,
                "approved": True,
            },
        )

        captured_prompts = []

        def gemini_handler(*, model, contents, config):
            captured_prompts.append(contents[0])
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Bisakol ka ba?",
                    voice_tone="aggressive",
                    context_reason="Mocking regional slur delivered in a hostile tone.",
                    decision="WARNING",
                    confidence=0.92,
                )
            )

        client = _FakeGeminiClient(gemini_handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client)
        pcm = _make_pcm(duration_sec=1.0, amplitude=1200)
        whisper_res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Bisakol ka ba?",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.20},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        mock_reg = {"PIN-SLANG": {"id": "PIN-SLANG", "state": "VAD ARMED", "online": True}}

        # Force Stage 1 context_engine to return NORMAL (score=0.5) so we prove trainer match trips stage2_gate=True
        with (
            patch.object(server, "gemini_verifier", verifier),
            patch.object(server.context_engine, "evaluate", return_value=(0.5, "Conversational")),
            patch.object(server, "process_audio_buffer", return_value=(whisper_res, pcm)),
            patch.object(server, "broadcast_to_ui", bcast),
            patch.object(server, "AUDIO_RECORDINGS_DIR", self._tmpdir.name),
            patch.object(server, "registered_devices", mock_reg),
            patch.object(server, "active_pins", {ws: "PIN-SLANG"}),
            patch.object(server, "recent_incidents", deque(maxlen=50)),
            patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
        ):
            await handle_completed_audio("PIN-SLANG", pcm, websocket=ws, source="ESP32_DIRECT")

        self.assertEqual(len(client.calls), 1)
        prompt = captured_prompts[0]
        self.assertIn("School-Flagged Custom Slang & Insults", prompt)
        self.assertIn("bisakol (flagged by school as Verbal Bullying/Slur)", prompt)
        self.assertIn("Matched School-Flagged Terms: bisakol (Verbal Bullying/Slur)", prompt)

        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(len(incident_events), 1)
        evt = incident_events[0]
        self.assertEqual(evt["level"], "WARNING")
        self.assertEqual(evt["category"], "Verbal Bullying/Slur")
        self.assertEqual(evt["matched_trainer_terms"], ["bisakol"])
        self.assertEqual(evt["stage2_status"], "VERIFIED")
        self.assertEqual(evt["voice_tone"], "aggressive")
        ws.send_text.assert_not_called()

    async def test_trainer_slang_joking_tone_downgrades_to_safe(self):
        """'Para kang tukmol' in a joking tone trips stage2_gate=True and Gemini downgrades it cleanly to SAFE."""
        await self.http.post(
            "/api/training-feedback",
            json={"term": "tukmol", "text": "", "label": None, "approved": True},
        )

        captured_prompts = []

        def gemini_handler(*, model, contents, config):
            captured_prompts.append(contents[0])
            return SimpleNamespace(
                parsed=GeminiAudioAssessment(
                    gemini_transcript="Para kang tukmol hahaha",
                    voice_tone="joking",
                    context_reason="Friends teasing playfully with audible laughter.",
                    decision="SAFE",
                    confidence=0.94,
                )
            )

        client = _FakeGeminiClient(gemini_handler)
        verifier = GeminiAudioVerifier(api_key="test-key", client=client)
        pcm = _make_pcm(duration_sec=1.0, amplitude=1200)
        whisper_res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Para kang tukmol",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.20},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        preview = MagicMock()
        mock_reg = {"PIN-JOKE-SLANG": {"id": "PIN-JOKE-SLANG", "state": "VAD ARMED", "online": True}}

        with (
            patch.object(server, "gemini_verifier", verifier),
            patch.object(server.context_engine, "evaluate", return_value=(0.5, "Conversational")),
            patch.object(server, "process_audio_buffer", return_value=(whisper_res, pcm)),
            patch.object(server, "broadcast_to_ui", bcast),
            patch.object(server, "ordinary_speech_preview", preview),
            patch.object(server, "AUDIO_RECORDINGS_DIR", self._tmpdir.name),
            patch.object(server, "registered_devices", mock_reg),
            patch.object(server, "active_pins", {ws: "PIN-JOKE-SLANG"}),
            patch.object(server, "recent_incidents", deque(maxlen=50)),
            patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
        ):
            await handle_completed_audio("PIN-JOKE-SLANG", pcm, websocket=ws, source="ESP32_DIRECT")

        self.assertEqual(len(client.calls), 1)
        self.assertIn("tukmol (flagged by school as School-Flagged Custom Slang)", captured_prompts[0])
        self.assertEqual(self.store.count_incidents(), 0)
        ws.send_text.assert_not_called()
        preview.publish.assert_called_once()
        self.assertEqual(preview.publish.call_args.kwargs["stage2"]["stage2_status"], "VERIFIED")
        self.assertEqual(preview.publish.call_args.kwargs["stage2"]["voice_tone"], "joking")

    async def test_ordinary_label_zero_term_improves_hotwords_without_tripping_gate(self):
        """A label=0 ordinary word enters Whisper hotwords but does NOT trip stage2_gate or insult prompt."""
        await self.http.post(
            "/api/training-feedback",
            json={"term": "panukat", "text": "Pakiabot yung panukat.", "label": 0, "approved": True},
        )
        self.assertIn("panukat", server.trainer_lexicon.get_hotwords())
        self.assertEqual(server.trainer_lexicon.match_transcript("Pakiabot yung panukat."), [])
        self.assertEqual(server.trainer_lexicon.get_flagged_entries(), [])

    async def test_trainer_match_routes_to_warning_if_gemini_fails(self):
        """If Gemini returns FAILED_FALLBACK on a school-flagged term, route safely to WARNING review without TRIGGER:DANGER."""
        await self.http.post(
            "/api/training-feedback",
            json={"term": "bisakol", "text": "", "label": 1, "approved": True},
        )
        client = _FakeGeminiClient(
            lambda **_k: (_ for _ in ()).throw(genai_errors.ServerError(503, {"error": {"code": 503}}))
        )
        verifier = GeminiAudioVerifier(api_key="test-key", client=client, sleep_fn=lambda _s: None)
        pcm = _make_pcm(duration_sec=1.0, amplitude=1200)
        whisper_res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Bisakol ka ba?",
            reason="High confidence speech",
            metrics={"avg_logprob": -0.20},
        )
        ws = AsyncMock()
        bcast = AsyncMock()
        mock_reg = {"PIN-OUTAGE": {"id": "PIN-OUTAGE", "state": "VAD ARMED", "online": True}}

        with (
            patch.object(server, "gemini_verifier", verifier),
            patch.object(server.context_engine, "evaluate", return_value=(0.5, "Conversational")),
            patch.object(server, "process_audio_buffer", return_value=(whisper_res, pcm)),
            patch.object(server, "broadcast_to_ui", bcast),
            patch.object(server, "AUDIO_RECORDINGS_DIR", self._tmpdir.name),
            patch.object(server, "registered_devices", mock_reg),
            patch.object(server, "active_pins", {ws: "PIN-OUTAGE"}),
            patch.object(server, "recent_incidents", deque(maxlen=50)),
            patch.object(server, "usb_audio_diagnostics", MagicMock(enabled=False)),
        ):
            await handle_completed_audio("PIN-OUTAGE", pcm, websocket=ws, source="ESP32_DIRECT")

        ws.send_text.assert_not_called()
        incident_events = [c.args[0] for c in bcast.call_args_list if c.args and c.args[0].get("event_type") == "incident"]
        self.assertEqual(len(incident_events), 1)
        self.assertEqual(incident_events[0]["level"], "WARNING")
        self.assertEqual(incident_events[0]["category"], "Verbal Bullying/Slur")
        self.assertEqual(incident_events[0]["stage2_status"], "FAILED_FALLBACK")
        self.assertEqual(incident_events[0]["stage2_error"], "503 Service Unavailable")


if __name__ == "__main__":
    unittest.main()
