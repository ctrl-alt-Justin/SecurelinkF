import asyncio
from collections import deque
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import wave
import httpx
import numpy as np

# Ensure torch/lib is in DLL directory for Windows CUDA before importing server
import torch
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

from gemini_analyzer import GeminiAudioVerifier
from incident_store import IncidentStore
import server
from server import (
    TranscriptionStatus,
    TranscriptionResult,
    process_audio_buffer,
    handle_completed_audio,
    context_engine,
    registered_devices,
    active_pins,
)

RECORDINGS_DIR = os.path.join(SECURELINK_DIR, "recordings", "audio")


def fixture_exists(filename: str) -> bool:
    return os.path.exists(os.path.join(RECORDINGS_DIR, filename))


def load_wav_bytes(filename: str) -> bytes:
    path = os.path.join(RECORDINGS_DIR, filename)
    if not os.path.exists(path):
        raise FileNotFoundError(f"Fixture not found: {path}")
    with wave.open(path, "rb") as wf:
        return wf.readframes(wf.getnframes())


class TestTranscriptionReliability(unittest.TestCase):
    """Phase 1 Transcription Reliability & Silence Hallucination Tests."""

    def test_pure_digital_silence(self):
        """Pure zero PCM should return NO_SPEECH immediately."""
        zero_pcm = np.zeros(16000, dtype=np.int16).tobytes() # 1 second of silence
        result, clean_pcm = process_audio_buffer(zero_pcm)
        self.assertIsInstance(result, TranscriptionResult)
        self.assertEqual(result.status, TranscriptionStatus.NO_SPEECH)
        self.assertEqual(result.transcript, "")
        self.assertIn("silence", result.reason.lower())

    def test_buffer_too_short(self):
        """Buffers under 100ms should be dropped as NO_SPEECH."""
        short_pcm = np.zeros(1000, dtype=np.int16).tobytes()
        result, clean_pcm = process_audio_buffer(short_pcm)
        self.assertEqual(result.status, TranscriptionStatus.NO_SPEECH)
        self.assertIn("100ms", result.reason)

    def test_ultra_short_clip_under_450ms_dropped_before_whisper(self):
        """Loud ultra-short clips under 0.45s must be dropped before Whisper inference."""
        t = np.linspace(0, 0.30, 4800, endpoint=False)
        tone = (0.40 * np.sin(2 * np.pi * 440.0 * t) * 32767.0).astype(np.int16).tobytes()
        mock_model = MagicMock()
        with (
            patch.object(server, "has_whisper", True),
            patch.object(server, "whisper_model", mock_model),
        ):
            result, _ = process_audio_buffer(tone)
        self.assertEqual(result.status, TranscriptionStatus.NO_SPEECH)
        self.assertIn("0.45s", result.reason)
        mock_model.transcribe.assert_not_called()

    def test_pre_whisper_dsp_dc_hpf_and_rms_normalization(self):
        """Pre-Whisper DSP removes DC offset, filters <85Hz rumble, and normalizes RMS to ~-16 dBFS with peak limiting."""
        t = np.linspace(0, 1.0, 16000, endpoint=False)
        rumble = 0.20 * np.sin(2 * np.pi * 40.0 * t) + 0.25
        voice = 0.15 * np.sin(2 * np.pi * 500.0 * t)

        rumble_out = server._apply_dc_and_hpf(rumble.astype(np.float32))
        voice_out = server._apply_dc_and_hpf(voice.astype(np.float32))
        self.assertLess(abs(float(np.mean(rumble_out))), 0.01)
        rumble_rms = float(np.sqrt(np.mean(rumble_out[1600:] ** 2)))
        voice_rms = float(np.sqrt(np.mean(voice_out[1600:] ** 2)))
        self.assertLess(rumble_rms, 0.035)
        self.assertGreater(voice_rms, 0.09)

        quiet_speech = (0.042 * np.sin(2 * np.pi * 500.0 * t)).astype(np.float32)  # rms ~ 0.03
        norm_quiet, gain_quiet = server._normalize_rms_with_limiter(quiet_speech)
        norm_quiet_rms = float(np.sqrt(np.mean(norm_quiet**2)))
        self.assertGreater(gain_quiet, 3.0)
        self.assertGreaterEqual(norm_quiet_rms, 0.13)
        self.assertLessEqual(norm_quiet_rms, 0.18)

        spiky = (0.12 * np.sin(2 * np.pi * 500.0 * t)).astype(np.float32)
        spiky[100] = 0.85
        spiky[200] = -0.85
        norm_spiky, _ = server._normalize_rms_with_limiter(spiky)
        self.assertLessEqual(float(np.max(np.abs(norm_spiky))), server.LIMIT_LEVEL)

        room_noise = (0.004 * np.sin(2 * np.pi * 500.0 * t)).astype(np.float32)
        norm_noise, gain_noise = server._normalize_rms_with_limiter(room_noise)
        self.assertEqual(gain_noise, 1.0)
        np.testing.assert_allclose(norm_noise, room_noise, atol=1e-6)

    def test_nsnet2_flag_defaults_false_and_skips_denoising(self):
        """ENABLE_NSNET2 defaults to false and gates NSNet2/NoiseReduce denoising."""
        self.assertFalse(server._parse_env_bool("NONEXISTENT_ENABLE_NSNET2_FLAG", default=False))
        self.assertTrue(server._parse_env_bool("NONEXISTENT_ENABLE_NSNET2_FLAG", default=True))

        t = np.linspace(0, 0.60, 9600, endpoint=False)
        pcm = (0.20 * np.sin(2 * np.pi * 400.0 * t) * 32767.0).astype(np.int16).tobytes()
        mock_nsnet2 = MagicMock()
        mock_nsnet2.enhance.side_effect = lambda audio, **_: audio
        mock_model = MagicMock()
        mock_model.transcribe.side_effect = lambda *args, **kwargs: (
            iter([MagicMock(text="Ayun medyo maayos na", avg_logprob=-0.25, no_speech_prob=0.05, compression_ratio=1.0)]),
            MagicMock(language="tl"),
        )

        with (
            patch.object(server, "ENABLE_NSNET2", False),
            patch.object(server, "has_nsnet2", True),
            patch.object(server, "nsnet2_denoiser", mock_nsnet2),
            patch.object(server, "has_noisereduce", False),
            patch.object(server, "has_whisper", True),
            patch.object(server, "whisper_model", mock_model),
        ):
            res_off, _ = process_audio_buffer(pcm)
        self.assertEqual(res_off.status, TranscriptionStatus.TRANSCRIBED)
        self.assertFalse(res_off.audio_quality["nsnet2_enabled"])
        mock_nsnet2.enhance.assert_not_called()

        with (
            patch.object(server, "ENABLE_NSNET2", True),
            patch.object(server, "has_nsnet2", True),
            patch.object(server, "nsnet2_denoiser", mock_nsnet2),
            patch.object(server, "has_whisper", True),
            patch.object(server, "whisper_model", mock_model),
        ):
            res_on, _ = process_audio_buffer(pcm)
        self.assertEqual(res_on.status, TranscriptionStatus.TRANSCRIBED)
        self.assertTrue(res_on.audio_quality["nsnet2_enabled"])
        mock_nsnet2.enhance.assert_called_once()

    def test_whisper_model_resolution_and_transcribe_parameters(self):
        """WHISPER_MODEL defaults to large-v3 (int8_float16) and decode kwargs use initial_prompt=None without hotwords."""
        self.assertEqual(server._resolve_whisper_config("cuda", "", ""), ("large-v3", "int8_float16"))
        self.assertEqual(server._resolve_whisper_config("cuda", "large-v3-turbo", ""), ("large-v3-turbo", "float16"))
        self.assertEqual(server._resolve_whisper_config("cpu", "", ""), ("medium", "int8"))

        t = np.linspace(0, 0.60, 9600, endpoint=False)
        pcm = (0.20 * np.sin(2 * np.pi * 400.0 * t) * 32767.0).astype(np.int16).tobytes()
        mock_model = MagicMock()
        mock_model.transcribe.return_value = (
            iter([MagicMock(text="Ayan maayos na", avg_logprob=-0.20, no_speech_prob=0.05, compression_ratio=1.0)]),
            MagicMock(language="tl"),
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            empty_store = IncidentStore(os.path.join(tmpdir, "empty.db"))
            try:
                with (
                    patch.object(server, "incident_store", empty_store),
                    patch.object(server, "has_whisper", True),
                    patch.object(server, "whisper_model", mock_model),
                    patch.object(server, "ENABLE_NSNET2", False),
                ):
                    res, _ = process_audio_buffer(pcm)
            finally:
                empty_store.close()

        self.assertEqual(res.status, TranscriptionStatus.TRANSCRIBED)
        _, kwargs = mock_model.transcribe.call_args
        self.assertEqual(kwargs["language"], "tl")
        self.assertEqual(kwargs["beam_size"], 5)
        self.assertEqual(kwargs["temperature"], (0.0, 0.2, 0.4))
        self.assertFalse(kwargs["condition_on_previous_text"])
        self.assertTrue(kwargs["vad_filter"])
        self.assertEqual(
            kwargs["vad_parameters"],
            dict(threshold=0.30, min_speech_duration_ms=150, min_silence_duration_ms=400),
        )
        self.assertIsNone(kwargs["initial_prompt"])
        self.assertNotIn("hotwords", kwargs)

    def test_audio_health_logging_for_usb_and_wifi_sources(self):
        """process_audio_buffer logs one [AUDIO-HEALTH] line per utterance with USB/Wi-Fi source and levels."""
        t = np.linspace(0, 0.60, 9600, endpoint=False)
        pcm = (0.20 * np.sin(2 * np.pi * 400.0 * t) * 32767.0).astype(np.int16).tobytes()
        silent_pcm = np.zeros(9600, dtype=np.int16).tobytes()

        def make_mock_model():
            m = MagicMock()
            m.transcribe.side_effect = lambda *_args, **_kwargs: (
                iter([MagicMock(text="Ayan maayos na", avg_logprob=-0.20, no_speech_prob=0.05, compression_ratio=1.0)]),
                MagicMock(language="tl"),
            )
            return m

        with (
            patch.object(server, "has_whisper", True),
            patch.object(server, "whisper_model", make_mock_model()),
            patch.object(server, "ENABLE_NSNET2", False),
        ):
            usb_buf = io.StringIO()
            with contextlib.redirect_stdout(usb_buf):
                process_audio_buffer(pcm, source="USB")
            usb_health = [line for line in usb_buf.getvalue().splitlines() if line.startswith("[AUDIO-HEALTH]")]
            self.assertEqual(len(usb_health), 1)
            self.assertIn("source=USB", usb_health[0])
            self.assertIn("duration_s=0.60", usb_health[0])
            self.assertIn("raw_rms=", usb_health[0])
            self.assertIn("raw_peak=", usb_health[0])
            self.assertIn("post_dsp_rms=", usb_health[0])
            self.assertIn("post_dsp_peak=", usb_health[0])

            wifi_buf = io.StringIO()
            with contextlib.redirect_stdout(wifi_buf):
                process_audio_buffer(pcm, source="ESP32_DIRECT")
            wifi_health = [line for line in wifi_buf.getvalue().splitlines() if line.startswith("[AUDIO-HEALTH]")]
            self.assertEqual(len(wifi_health), 1)
            self.assertIn("source=Wi-Fi", wifi_health[0])
            self.assertIn("duration_s=0.60", wifi_health[0])
            self.assertIn("raw_rms=", wifi_health[0])
            self.assertIn("raw_peak=", wifi_health[0])
            self.assertIn("post_dsp_rms=", wifi_health[0])
            self.assertIn("post_dsp_peak=", wifi_health[0])

            silent_buf = io.StringIO()
            with contextlib.redirect_stdout(silent_buf):
                res_silent, _ = process_audio_buffer(silent_pcm, source="USB")
            self.assertEqual(res_silent.status, TranscriptionStatus.NO_SPEECH)
            silent_health = [line for line in silent_buf.getvalue().splitlines() if line.startswith("[AUDIO-HEALTH]")]
            self.assertEqual(len(silent_health), 1)
            self.assertIn("source=USB", silent_health[0])
            self.assertIn("post_dsp_rms=0.0000", silent_health[0])
            self.assertIn("post_dsp_peak=0.0000", silent_health[0])

            async_buf = io.StringIO()
            mock_reg = {"PIN-HEALTH": {"id": "PIN-HEALTH", "state": "STREAMING AUDIO", "online": True}}
            with (
                patch.object(context_engine, "evaluate", return_value=(0.1, "Conversational")),
                patch.object(server, "registered_devices", mock_reg),
                patch.object(server, "active_pins", {"ws": "PIN-HEALTH"}),
                patch.object(server, "broadcast_to_ui", new=AsyncMock()),
                contextlib.redirect_stdout(async_buf),
            ):
                asyncio.run(handle_completed_audio("PIN-HEALTH", pcm, source="ESP32_DIRECT"))
            async_health = [line for line in async_buf.getvalue().splitlines() if line.startswith("[AUDIO-HEALTH]")]
            self.assertEqual(len(async_health), 1)
            self.assertIn("source=Wi-Fi", async_health[0])
            self.assertIn("duration_s=0.60", async_health[0])
            self.assertIn("raw_rms=", async_health[0])
            self.assertIn("raw_peak=", async_health[0])
            self.assertIn("post_dsp_rms=", async_health[0])
            self.assertIn("post_dsp_peak=", async_health[0])

    def test_quiet_pdm_bounded_peak_normalization_raises_rms_before_vad(self):
        """Quiet PDM speech (raw_peak ~0.017, raw_rms ~0.002) gets bounded peak boost before NSNet2/Whisper VAD."""
        t = np.linspace(0, 1.0, 16000, endpoint=False)
        # Simulated speech envelope: brief peaks ~0.017 with average RMS ~0.0020 (XIAO ESP32-S3 Sense PDM profile)
        envelope = 0.09 + 0.91 * np.exp(-((t - 0.5) / 0.10) ** 2)
        pdm_float = (0.017 * envelope * np.sin(2 * np.pi * 400.0 * t)).astype(np.float32)
        pcm = (pdm_float * 32767.0).astype(np.int16).tobytes()

        observed_nsnet2_rms = []
        observed_whisper_audio = []

        def fake_enhance(audio, **_kwargs):
            observed_nsnet2_rms.append(float(np.sqrt(np.mean(audio**2))))
            return audio

        mock_nsnet2 = MagicMock()
        mock_nsnet2.enhance.side_effect = fake_enhance

        def fake_transcribe(audio, **kwargs):
            observed_whisper_audio.append((audio.copy(), kwargs))
            return (
                iter([MagicMock(text="Kumain ka na ba sa canteen?", avg_logprob=-0.22, no_speech_prob=0.05, compression_ratio=1.1)]),
                MagicMock(language="tl"),
            )

        mock_model = MagicMock()
        mock_model.transcribe.side_effect = fake_transcribe

        out_buf = io.StringIO()
        with (
            patch.object(server, "ENABLE_NSNET2", True),
            patch.object(server, "has_nsnet2", True),
            patch.object(server, "nsnet2_denoiser", mock_nsnet2),
            patch.object(server, "has_whisper", True),
            patch.object(server, "whisper_model", mock_model),
            contextlib.redirect_stdout(out_buf),
        ):
            res, clean_pcm = process_audio_buffer(pcm, source="ESP32_DIRECT")

        self.assertEqual(res.status, TranscriptionStatus.TRANSCRIBED)
        self.assertEqual(res.transcript, "Kumain ka na ba sa canteen?")
        self.assertEqual(len(observed_nsnet2_rms), 1)
        self.assertGreaterEqual(observed_nsnet2_rms[0], 0.02)
        self.assertLessEqual(observed_nsnet2_rms[0], 0.10)
        self.assertAlmostEqual(res.audio_quality["dsp_gain"], 20.0, places=2)
        self.assertGreaterEqual(res.audio_quality["post_norm_rms"], 0.02)
        self.assertLessEqual(res.audio_quality["post_norm_rms"], 0.10)
        self.assertGreater(res.audio_quality["post_norm_peak"], 0.25)
        self.assertLessEqual(res.audio_quality["post_norm_peak"], 0.60)
        self.assertEqual(len(clean_pcm), len(pcm))

        audio_passed, transcribe_kwargs = observed_whisper_audio[0]
        self.assertTrue(transcribe_kwargs["vad_filter"])
        self.assertEqual(
            transcribe_kwargs["vad_parameters"],
            dict(threshold=0.30, min_speech_duration_ms=150, min_silence_duration_ms=400),
        )
        self.assertGreaterEqual(float(np.sqrt(np.mean(audio_passed**2))), 0.02)

        health_lines = [line for line in out_buf.getvalue().splitlines() if line.startswith("[AUDIO-HEALTH]")]
        self.assertEqual(len(health_lines), 1)
        self.assertIn("post_dsp_rms=", health_lines[0])
        self.assertIn("post_dsp_peak=", health_lines[0])

        # Sub-threshold signal (< 0.004) must remain unboosted (gain=1.0)
        quiet_noise = (0.0035 * np.sin(2 * np.pi * 400.0 * t)).astype(np.float32)
        norm_noise, gain_noise = server._apply_bounded_peak_normalization(quiet_noise)
        self.assertEqual(gain_noise, 1.0)
        np.testing.assert_allclose(norm_noise, quiet_noise, atol=1e-6)

        # Loud speech (peak 0.90) scales cleanly down to target peak 0.60 within [-1.0, 1.0]
        loud_signal = (0.90 * np.sin(2 * np.pi * 400.0 * t)).astype(np.float32)
        norm_loud, gain_loud = server._apply_bounded_peak_normalization(loud_signal)
        self.assertAlmostEqual(gain_loud, 0.6 / 0.9, places=4)
        self.assertLessEqual(float(np.max(np.abs(norm_loud))), 0.601)

    def test_save_ab_samples_captures_numbered_raw_wavs_when_enabled(self):
        """SAVE_AB_SAMPLES defaults false and saves numbered raw 16kHz PCM16 WAVs only for ESP32_DIRECT/USB when true."""
        self.assertFalse(server.SAVE_AB_SAMPLES)

        t = np.linspace(0, 0.5, 8000, endpoint=False)
        pcm_wifi = (0.15 * np.sin(2 * np.pi * 350.0 * t) * 32767.0).astype(np.int16).tobytes()
        pcm_usb = (0.20 * np.sin(2 * np.pi * 450.0 * t) * 32767.0).astype(np.int16).tobytes()
        no_speech = TranscriptionResult(status=TranscriptionStatus.NO_SPEECH, reason="test stub")

        with tempfile.TemporaryDirectory() as tmpdir:
            with (
                patch.object(server, "SAVE_AB_SAMPLES", False),
                patch.object(server, "AB_SAMPLES_DIR", tmpdir),
                patch.object(server, "process_audio_buffer", return_value=(no_speech, pcm_wifi)),
                patch.object(server, "broadcast_to_ui", new_callable=AsyncMock),
            ):
                asyncio.run(handle_completed_audio("PIN-OFF", pcm_wifi, source="ESP32_DIRECT"))
            self.assertEqual(os.listdir(tmpdir), [])

            with (
                patch.object(server, "SAVE_AB_SAMPLES", True),
                patch.object(server, "AB_SAMPLES_DIR", tmpdir),
                patch.object(server, "process_audio_buffer", return_value=(no_speech, pcm_wifi)),
                patch.object(server, "broadcast_to_ui", new_callable=AsyncMock),
            ):
                asyncio.run(handle_completed_audio("PIN-WIFI", pcm_wifi, source="ESP32_DIRECT"))
                asyncio.run(handle_completed_audio("PIN-USB", pcm_usb, source="USB"))
                asyncio.run(handle_completed_audio("PIN-BLE", pcm_wifi, source="MOBILE_BLE_RELAY"))

            files = sorted(os.listdir(tmpdir))
            self.assertEqual(files, ["01.wav", "02.wav"])
            for filename, expected_pcm in (("01.wav", pcm_wifi), ("02.wav", pcm_usb)):
                with wave.open(os.path.join(tmpdir, filename), "rb") as wf:
                    self.assertEqual((wf.getnchannels(), wf.getsampwidth(), wf.getframerate()), (1, 2, 16000))
                    self.assertEqual(wf.readframes(wf.getnframes()), expected_pcm)

    def test_benchmark_ab_asr_runs_4_combinations_unloads_and_writes_outputs(self):
        """benchmark_ab_asr evaluates all 4 combinations, unloads Whisper + clears CUDA cache between models, and writes MD/CSV."""
        import csv
        import benchmark_ab_asr  # type: ignore

        t = np.linspace(0, 0.6, 9600, endpoint=False)
        pcm_1 = (0.18 * np.sin(2 * np.pi * 400.0 * t) * 32767.0).astype(np.int16).tobytes()
        pcm_2 = (0.22 * np.sin(2 * np.pi * 520.0 * t) * 32767.0).astype(np.int16).tobytes()

        load_events = []
        decode_calls = []

        class FakeWhisperModel:
            def __init__(self, model_name, device, compute_type):
                self.model_name = model_name
                self.device = device
                self.compute_type = compute_type

            def transcribe(self, audio, **kwargs):
                decode_calls.append((self.model_name, bool(server.ENABLE_NSNET2), kwargs))
                label = f"{self.model_name}-ns{int(bool(server.ENABLE_NSNET2))}"
                seg = MagicMock(
                    text=f"Sample {label}",
                    avg_logprob=-0.22,
                    no_speech_prob=0.05,
                    compression_ratio=1.0,
                )
                return iter([seg]), MagicMock(language="tl")

        def fake_whisper_loader(model_name, device, compute_type):
            load_events.append(("load", model_name, device, compute_type))
            return FakeWhisperModel(model_name, device, compute_type)

        nsnet2_mock = MagicMock()
        nsnet2_mock.enhance.side_effect = lambda audio, **_: audio

        def fake_gc_collect():
            load_events.append(("gc_collect", None, None, None))
            return 0

        def fake_empty_cache():
            load_events.append(("empty_cache", None, None, None))

        with tempfile.TemporaryDirectory() as tmpdir:
            for name, raw_pcm in (("01.wav", pcm_1), ("02.wav", pcm_2)):
                server.save_wav(raw_pcm, os.path.join(tmpdir, name))

            empty_store = IncidentStore(os.path.join(tmpdir, "empty.db"))
            try:
                with (
                    patch.object(server, "incident_store", empty_store),
                    patch.object(benchmark_ab_asr.gc, "collect", side_effect=fake_gc_collect),
                    patch.object(benchmark_ab_asr.torch.cuda, "is_available", return_value=True),
                    patch.object(benchmark_ab_asr.torch.cuda, "empty_cache", side_effect=fake_empty_cache),
                ):
                    summary = benchmark_ab_asr.run_benchmark(
                        tmpdir,
                        server_module=server,
                        whisper_loader=fake_whisper_loader,
                        nsnet2_loader=lambda: nsnet2_mock,
                        device="cuda",
                    )
            finally:
                empty_store.close()

            loaded_models = [e[1:] for e in load_events if e[0] == "load"]
            self.assertEqual(
                loaded_models,
                [("large-v3-turbo", "cuda", "float16"), ("large-v3", "cuda", "int8_float16")],
            )
            first_unload_idx = load_events.index(("gc_collect", None, None, None))
            second_load_idx = [i for i, e in enumerate(load_events) if e[0] == "load"][1]
            self.assertLess(first_unload_idx, second_load_idx)
            self.assertIn(("empty_cache", None, None, None), load_events[:second_load_idx])

            self.assertEqual(len(decode_calls), 8)  # 2 files x 4 combinations
            self.assertEqual(nsnet2_mock.enhance.call_count, 4)  # 2 files x 2 NSNet2=true passes
            for _, _, kwargs in decode_calls:
                self.assertEqual(kwargs["language"], "tl")
                self.assertEqual(kwargs["beam_size"], 5)
                self.assertEqual(kwargs["temperature"], (0.0, 0.2, 0.4))
                self.assertIsNone(kwargs["initial_prompt"])
                self.assertNotIn("hotwords", kwargs)

            md_path = os.path.join(tmpdir, "ab_results.md")
            csv_path = os.path.join(tmpdir, "ab_results.csv")
            self.assertTrue(os.path.exists(md_path))
            self.assertTrue(os.path.exists(csv_path))
            self.assertEqual(summary["files"], ["01.wav", "02.wav"])
            with open(csv_path, "r", encoding="utf-8") as fh:
                csv_rows = list(csv.DictReader(fh))
            self.assertEqual([r["file"] for r in csv_rows], ["01.wav", "02.wav"])
            self.assertEqual(csv_rows[0]["turbo_dsp_transcript"], "Sample large-v3-turbo-ns0")
            self.assertEqual(csv_rows[0]["large_v3_nsnet2_transcript"], "Sample large-v3-ns1")

    def test_synthetic_fan_hum_and_hiss(self):
        """Low-level stationary fan hum/hiss should not generate transcripts."""
        t = np.linspace(0, 2.0, 32000, endpoint=False)
        # 60Hz hum + 120Hz harmonic + mild noise, scaled to peak ~0.008
        hum = 0.005 * np.sin(2 * np.pi * 60 * t) + 0.002 * np.sin(2 * np.pi * 120 * t)
        noise = np.random.normal(0, 0.001, 32000)
        synth_signal = (hum + noise).astype(np.float32)
        synth_pcm = (synth_signal * 32767.0).astype(np.int16).tobytes()

        result, _ = process_audio_buffer(synth_pcm)
        self.assertIn(
            result.status,
            (TranscriptionStatus.NO_SPEECH, TranscriptionStatus.TRANSCRIPTION_REJECTED),
        )
        self.assertEqual(result.transcript, "")

    @unittest.skipIf(not fixture_exists("EVT-135503.wav"), "Fixture EVT-135503.wav not on disk")
    def test_near_silence_real_fixture_evt135503(self):
        """EVT-135503.wav contains background room ambience (near-silence). Must not hallucinate."""
        pcm = load_wav_bytes("EVT-135503.wav")
        result, _ = process_audio_buffer(pcm)
        self.assertIn(
            result.status,
            (TranscriptionStatus.NO_SPEECH, TranscriptionStatus.TRANSCRIPTION_REJECTED),
        )
        self.assertEqual(result.transcript, "")

    @unittest.skipIf(not fixture_exists("EVT-236767.wav"), "Fixture EVT-236767.wav not on disk")
    def test_loud_acoustic_burst_not_hallucinated_as_danger_evt236767(self):
        """
        EVT-236767.wav previously hallucinated a 19-word threat hotword string.
        Under the updated pipeline, hotwords are disabled and segment checks reject non-speech.
        Must be TRANSCRIPTION_REJECTED and must never produce threat words.
        """
        pcm = load_wav_bytes("EVT-236767.wav")
        result, _ = process_audio_buffer(pcm)
        self.assertEqual(result.status, TranscriptionStatus.TRANSCRIPTION_REJECTED)
        # Verify fabricated threat string is completely absent
        threat_leak = any(
            w in result.transcript.lower()
            for w in ["patayin", "holdap", "bugbog", "sapakan", "nakaw", "suntan"]
        )
        self.assertFalse(threat_leak, f"Threat words leaked into rejected audio: '{result.transcript}'")

    @unittest.skipIf(not fixture_exists("EVT-1664.wav"), "Fixture EVT-1664.wav not on disk")
    def test_repetition_loop_rejected_evt1664(self):
        """EVT-1664.wav previously had runaway hallucination loops (cr=7.435). Must be blocked."""
        pcm = load_wav_bytes("EVT-1664.wav")
        result, _ = process_audio_buffer(pcm)
        self.assertIn(
            result.status,
            (TranscriptionStatus.NO_SPEECH, TranscriptionStatus.TRANSCRIPTION_REJECTED),
        )
        self.assertEqual(result.transcript, "")

    @unittest.skipIf(not fixture_exists("EVT-146419.wav"), "Fixture EVT-146419.wav not on disk")
    def test_quiet_genuine_speech_preserved_evt146419(self):
        """EVT-146419.wav is quiet genuine speech (peak=0.0359). Must NOT be dropped."""
        pcm = load_wav_bytes("EVT-146419.wav")
        result, _ = process_audio_buffer(pcm)
        self.assertEqual(result.status, TranscriptionStatus.TRANSCRIBED)
        self.assertTrue(len(result.transcript) > 0)
        self.assertGreater(result.metrics.get("avg_logprob", -2.0), -1.10)

    @unittest.skipIf(not fixture_exists("EVT-187083.wav"), "Fixture EVT-187083.wav not on disk")
    def test_tagalog_speech_preserved_evt187083(self):
        """EVT-187083.wav is genuine Tagalog speech ('Walang pasok')."""
        pcm = load_wav_bytes("EVT-187083.wav")
        result, _ = process_audio_buffer(pcm)
        self.assertEqual(result.status, TranscriptionStatus.TRANSCRIBED)
        self.assertIn("walang", result.transcript.lower())

    @unittest.skipIf(not fixture_exists("EVT-192827.wav"), "Fixture EVT-192827.wav not on disk")
    def test_english_speech_preserved_evt192827(self):
        """EVT-192827.wav is genuine English speech ('Mic test')."""
        pcm = load_wav_bytes("EVT-192827.wav")
        result, _ = process_audio_buffer(pcm)
        self.assertEqual(result.status, TranscriptionStatus.TRANSCRIBED)
        self.assertIn("test", result.transcript.lower())

    @unittest.skipIf(not fixture_exists("EVT-117465.wav"), "Fixture EVT-117465.wav not on disk")
    def test_taglish_speech_preserved_evt117465(self):
        """EVT-117465.wav is genuine Taglish speech ('hello mic check so ito...')."""
        pcm = load_wav_bytes("EVT-117465.wav")
        result, _ = process_audio_buffer(pcm)
        self.assertEqual(result.status, TranscriptionStatus.TRANSCRIBED)
        self.assertTrue(len(result.transcript) > 0)


class TestDangerGatingAndMockDeviceCommands(unittest.IsolatedAsyncioTestCase):
    """Verifies that non-transcribed statuses never trigger danger or dispatch hardware commands."""

    def setUp(self):
        patcher = patch.object(server, "gemini_verifier", GeminiAudioVerifier(api_key=""))
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_rejected_transcription_never_calls_evaluate_or_triggers_danger(self):
        """
        When process_audio_buffer returns TRANSCRIPTION_REJECTED (e.g. EVT-236767),
        context_engine.evaluate() must NOT be called, and TRIGGER:DANGER must NEVER be sent.
        """
        mock_ws = AsyncMock()
        device_id = "TEST-PIN-001"
        pcm = np.zeros(16000, dtype=np.int16).tobytes()
        rejected_res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
            transcript="",
            reason="Repetition loop rejected",
            metrics={"avg_logprob": -1.5}
        )

        with patch("server.process_audio_buffer", return_value=(rejected_res, pcm)):
            with patch.object(context_engine, "evaluate", wraps=context_engine.evaluate) as mock_eval:
                await handle_completed_audio(device_id, pcm, mock_ws)
                mock_eval.assert_not_called()

        # Ensure no TRIGGER:DANGER was dispatched
        for call in mock_ws.send_text.call_args_list:
            self.assertNotEqual(call[0][0], "TRIGGER:DANGER")

    async def test_uncertain_transcription_routes_for_human_review_without_danger(self):
        """
        When a result is UNCERTAIN_TRANSCRIPTION, it must route for human review with original + normalized text,
        confidence metrics, and authorized audio linkage, while NEVER triggering DANGER or emergency hardware.
        """
        mock_ws = AsyncMock()
        device_id = "TEST-PIN-002"
        pcm = np.zeros(16000, dtype=np.int16).tobytes()

        uncertain_res = TranscriptionResult(
            status=TranscriptionStatus.UNCERTAIN_TRANSCRIPTION,
            transcript="Papatayin kita mamaya!",
            reason="Borderline acoustic confidence (avg_logprob=-1.250 < -1.10)",
            metrics={"avg_logprob": -1.25, "no_speech_prob": 0.12, "compression_ratio": 1.15},
        )

        # Direct WebSocket source verification
        direct_incidents = deque()
        direct_reviews = deque()
        direct_auth_audio = {}
        direct_broadcast = AsyncMock()
        direct_preview = MagicMock()
        with tempfile.TemporaryDirectory() as tmpdir:
            iso_store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch("server.process_audio_buffer", return_value=(uncertain_res, pcm)),
                    patch("server.broadcast_to_ui", direct_broadcast),
                    patch("server.save_wav") as mock_save,
                    patch("server.incident_store", iso_store),
                    patch("server.recent_incidents", direct_incidents),
                    patch("server.recent_uncertain_reviews", direct_reviews),
                    patch("server.authorized_review_audio", direct_auth_audio),
                    patch("server.ordinary_speech_preview", direct_preview),
                    patch("server.UNCERTAIN_REVIEW_AUDIO_DIR", tmpdir),
                ):
                    await handle_completed_audio(device_id, pcm, mock_ws, source="ESP32_DIRECT")
            finally:
                iso_store.close()

        for call in mock_ws.send_text.call_args_list:
            self.assertNotEqual(call[0][0], "TRIGGER:DANGER")
        mock_save.assert_called_once()
        saved_path = mock_save.call_args[0][1]
        self.assertTrue(os.path.dirname(saved_path).endswith(os.path.basename(tmpdir)))
        direct_preview.publish.assert_not_called()

        self.assertEqual(len(direct_incidents), 1)
        self.assertEqual(len(direct_reviews), 1)
        payload = direct_incidents[0]
        self.assertLess(payload["score"], 8.0)
        self.assertFalse(payload["video"])
        self.assertTrue(payload["human_review_required"])
        self.assertEqual(payload["review_status"], "PENDING_REVIEW")
        self.assertEqual(payload["transcription_status"], "UNCERTAIN_TRANSCRIPTION")
        self.assertEqual(payload["original_transcript"], "Papatayin kita mamaya!")
        self.assertEqual(payload["normalized_transcript"], "papatayin kita mamaya")
        self.assertEqual(payload["confidence"]["avg_logprob"], -1.25)
        self.assertTrue(payload["audio_authorized"])
        self.assertTrue(payload["audio_review_url"].startswith("/api/review/audio/"))

        # USB source verification: must NEVER invoke USB danger hardware methods
        usb_mock = MagicMock()
        usb_mock.is_authenticated = True
        usb_mock.device_id = device_id
        with tempfile.TemporaryDirectory() as tmpdir:
            iso_store_usb = IncidentStore(os.path.join(tmpdir, "incidents_usb.db"))
            try:
                with (
                    patch("server.process_audio_buffer", return_value=(uncertain_res, pcm)),
                    patch("server.broadcast_to_ui", new_callable=AsyncMock),
                    patch("server.save_wav"),
                    patch("server.usb_mgr", usb_mock),
                    patch("server.incident_store", iso_store_usb),
                    patch("server.recent_incidents", deque()),
                    patch("server.recent_uncertain_reviews", deque()),
                    patch("server.authorized_review_audio", {}),
                    patch("server.UNCERTAIN_REVIEW_AUDIO_DIR", tmpdir),
                ):
                    await handle_completed_audio(device_id, pcm, websocket=None, source="USB")
            finally:
                iso_store_usb.close()
        usb_mock.send_line.assert_not_called()
        usb_mock.send_danger_trigger.assert_not_called()
        usb_mock._send_text.assert_not_called()

    async def test_review_audio_endpoint_requires_valid_token(self):
        """Uncertain review audio endpoint must reject missing/bad tokens and serve WAV only to valid tokens."""
        with tempfile.TemporaryDirectory() as tmpdir:
            wav_name = "EVT-TESTREV.wav"
            wav_path = os.path.join(tmpdir, wav_name)
            with wave.open(wav_path, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(np.zeros(1600, dtype=np.int16).tobytes())

            auth_store = {}
            iso_store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch.object(server, "UNCERTAIN_REVIEW_AUDIO_DIR", tmpdir),
                    patch.object(server, "authorized_review_audio", auth_store),
                    patch.object(server, "incident_store", iso_store),
                    patch.object(server, "recent_uncertain_reviews", deque()),
                ):
                    token = server._register_authorized_review_audio("EVT-TESTREV", wav_name, "PIN-001")
                    transport = httpx.ASGITransport(app=server.app)
                    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8080") as client:
                        r_no_tok = await client.get("/api/review/audio/EVT-TESTREV")
                        r_bad_tok = await client.get("/api/review/audio/EVT-TESTREV?token=wrongtoken")
                        r_query_ok = await client.get(f"/api/review/audio/EVT-TESTREV?token={token}")
                        r_bearer_ok = await client.get(
                            "/api/review/audio/EVT-TESTREV",
                            headers={"Authorization": f"Bearer {token}"},
                        )
                        r_list = await client.get("/api/review/uncertain")

                    self.assertEqual(r_no_tok.status_code, 401)
                    self.assertEqual(r_bad_tok.status_code, 401)
                    self.assertEqual(r_query_ok.status_code, 200)
                    self.assertEqual(r_query_ok.headers.get("content-type"), "audio/wav")
                    self.assertEqual(r_bearer_ok.status_code, 200)
                    self.assertEqual(r_list.status_code, 200)
                    self.assertEqual(r_list.json()["status"], "success")
            finally:
                iso_store.close()

    async def test_genuine_threat_transcribed_triggers_danger_safely_mocked(self):
        """
        When genuine threat speech IS TRANSCRIBED with high score, TRIGGER:DANGER is sent
        to the mocked websocket without contacting physical hardware.
        """
        mock_ws = AsyncMock()
        device_id = "TEST-PIN-003"
        pcm = np.zeros(16000, dtype=np.int16).tobytes()

        threat_res = TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIBED,
            transcript="Sasapakin kita at papatayin kita gago ka",
            reason="Speech transcribed with high confidence",
            metrics={"avg_logprob": -0.35}
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            iso_store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch("server.process_audio_buffer", return_value=(threat_res, pcm)),
                    patch("server.broadcast_to_ui", new_callable=AsyncMock),
                    patch("server.save_wav"),
                    patch("server.incident_store", iso_store),
                    patch("server.recent_incidents", deque(maxlen=50)),
                ):
                    await handle_completed_audio(device_id, pcm, mock_ws)
            finally:
                iso_store.close()

        # Mock websocket should have received TRIGGER:DANGER
        dispatched_messages = [c[0][0] for c in mock_ws.send_text.call_args_list]
        self.assertIn("TRIGGER:DANGER", dispatched_messages)

    async def test_harmless_low_confidence_speech_discarded_as_ordinary(self):
        """Low-confidence benign speech without shouting, borderline BERT, or partial threat keywords must NOT trigger WARNING."""
        mock_ws = AsyncMock()
        device_id = "TEST-PIN-ORD"
        # Quiet conversational PCM (rms ~ 0.03, peak ~ 0.03)
        pcm = (np.ones(16000, dtype=np.int16) * 980).tobytes()

        harmless_uncertain = TranscriptionResult(
            status=TranscriptionStatus.UNCERTAIN_TRANSCRIPTION,
            transcript="Mecama ayusta",
            reason="Borderline acoustic confidence (avg_logprob=-1.250 < -1.10)",
            metrics={"avg_logprob": -1.25, "no_speech_prob": 0.15, "compression_ratio": 1.1},
            audio_quality={"raw_peak": 0.03, "raw_rms": 0.03},
        )
        harmless_assessment = server.SeverityAssessment(
            score=0.2,
            level="NORMAL",
            category="Conversational",
            intent=server.ThreatIntent.ORDINARY_CONVERSATION,
            threat_type=server.ThreatType.NONE,
            targetedness=server.Targetedness.UNTARGETED,
            imminence=server.Imminence.NONE,
            human_review_required=False,
            context=server.ContextExtraction(
                model_used=True,
                model_label=0,
                model_confidence=0.92,
                model_probabilities={"0": 0.92, "1": 0.04, "2": 0.02, "3": 0.02},
            ),
        )

        incidents_buf = deque()
        reviews_buf = deque()
        broadcast_mock = AsyncMock()
        preview_mock = MagicMock()
        with tempfile.TemporaryDirectory() as tmpdir:
            iso_store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
            try:
                with (
                    patch("server.process_audio_buffer", return_value=(harmless_uncertain, pcm)),
                    patch.object(server.context_engine, "evaluate", return_value=harmless_assessment),
                    patch("server.broadcast_to_ui", broadcast_mock),
                    patch("server.save_wav") as mock_save,
                    patch("server.incident_store", iso_store),
                    patch("server.recent_incidents", incidents_buf),
                    patch("server.recent_uncertain_reviews", reviews_buf),
                    patch("server.ordinary_speech_preview", preview_mock),
                    patch("server.UNCERTAIN_REVIEW_AUDIO_DIR", tmpdir),
                ):
                    await handle_completed_audio(device_id, pcm, mock_ws, source="ESP32_DIRECT")
            finally:
                iso_store.close()

        mock_save.assert_not_called()
        preview_mock.publish.assert_called_once_with("Mecama ayusta", "Conversational", 0.2)
        self.assertEqual(len(incidents_buf), 0)
        self.assertEqual(len(reviews_buf), 0)
        incident_broadcasts = [
            c.args[0] for c in broadcast_mock.call_args_list
            if c.args and c.args[0].get("event_type") == "incident"
        ]
        self.assertEqual(incident_broadcasts, [])

    async def test_uncertain_with_shouting_or_borderline_bert_or_keyword_routes_to_warning(self):
        """Low-confidence speech with shouting, borderline BERT score, or partial severe keyword still routes to WARNING review."""
        mock_ws = AsyncMock()
        device_id = "TEST-PIN-WARN"

        cases = [
            (
                "shouting_energy",
                (np.ones(16000, dtype=np.int16) * 9000).tobytes(),  # rms ~ 0.275
                TranscriptionResult(
                    status=TranscriptionStatus.UNCERTAIN_TRANSCRIPTION,
                    transcript="Mecama ayusta",
                    reason="Low confidence",
                    metrics={"avg_logprob": -1.3},
                    audio_quality={"raw_peak": 0.80, "raw_rms": 0.275},
                ),
                server.SeverityAssessment(
                    score=0.2,
                    level="NORMAL",
                    category="Conversational",
                    intent=server.ThreatIntent.ORDINARY_CONVERSATION,
                    threat_type=server.ThreatType.NONE,
                    targetedness=server.Targetedness.UNTARGETED,
                    imminence=server.Imminence.NONE,
                    human_review_required=False,
                    context=server.ContextExtraction(
                        model_used=True,
                        model_label=0,
                        model_confidence=0.90,
                        model_probabilities={"0": 0.90, "1": 0.05, "2": 0.03, "3": 0.02},
                    ),
                ),
            ),
            (
                "borderline_bert_prob",
                (np.ones(16000, dtype=np.int16) * 500).tobytes(),
                TranscriptionResult(
                    status=TranscriptionStatus.UNCERTAIN_TRANSCRIPTION,
                    transcript="Mecama ayusta",
                    reason="Low confidence",
                    metrics={"avg_logprob": -1.25},
                ),
                server.SeverityAssessment(
                    score=0.4,
                    level="NORMAL",
                    category="Conversational",
                    intent=server.ThreatIntent.ORDINARY_CONVERSATION,
                    threat_type=server.ThreatType.NONE,
                    targetedness=server.Targetedness.UNTARGETED,
                    imminence=server.Imminence.NONE,
                    human_review_required=False,
                    context=server.ContextExtraction(
                        model_used=True,
                        model_label=0,
                        model_confidence=0.55,
                        model_probabilities={"0": 0.55, "1": 0.15, "2": 0.10, "3": 0.20},
                    ),
                ),
            ),
            (
                "partial_severe_keyword",
                (np.ones(16000, dtype=np.int16) * 500).tobytes(),
                TranscriptionResult(
                    status=TranscriptionStatus.UNCERTAIN_TRANSCRIPTION,
                    transcript="papatayn mo",
                    reason="Low confidence",
                    metrics={"avg_logprob": -1.25},
                ),
                server.SeverityAssessment(
                    score=0.4,
                    level="NORMAL",
                    category="Conversational",
                    intent=server.ThreatIntent.ORDINARY_CONVERSATION,
                    threat_type=server.ThreatType.NONE,
                    targetedness=server.Targetedness.UNTARGETED,
                    imminence=server.Imminence.NONE,
                    human_review_required=False,
                    context=None,
                ),
            ),
        ]

        for label, pcm, unc_res, assessment in cases:
            with self.subTest(case=label):
                incidents_buf = deque()
                reviews_buf = deque()
                preview_mock = MagicMock()
                with tempfile.TemporaryDirectory() as tmpdir:
                    iso_store = IncidentStore(os.path.join(tmpdir, "incidents.db"))
                    try:
                        with (
                            patch("server.process_audio_buffer", return_value=(unc_res, pcm)),
                            patch.object(server.context_engine, "evaluate", return_value=assessment),
                            patch("server.broadcast_to_ui", new_callable=AsyncMock),
                            patch("server.save_wav") as mock_save,
                            patch("server.incident_store", iso_store),
                            patch("server.recent_incidents", incidents_buf),
                            patch("server.recent_uncertain_reviews", reviews_buf),
                            patch("server.authorized_review_audio", {}),
                            patch("server.ordinary_speech_preview", preview_mock),
                            patch("server.UNCERTAIN_REVIEW_AUDIO_DIR", tmpdir),
                        ):
                            await handle_completed_audio(device_id, pcm, mock_ws, source="ESP32_DIRECT")
                    finally:
                        iso_store.close()

                mock_save.assert_called_once()
                preview_mock.publish.assert_not_called()
                self.assertEqual(len(incidents_buf), 1)
                payload = incidents_buf[0]
                self.assertGreaterEqual(payload["score"], 2.0)
                self.assertLess(payload["score"], 8.0)
                self.assertEqual(payload["level"], "WARNING")
                self.assertEqual(payload["category"], "Uncertain Transcription (Needs Review)")
                self.assertTrue(payload["human_review_required"])
                self.assertEqual(payload["review_status"], "PENDING_REVIEW")
                self.assertFalse(payload["video"])


if __name__ == "__main__":
    unittest.main()
