import asyncio
from contextlib import closing
import hashlib
import io
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import wave

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server
from incident_store import IncidentStore
from usb_manager import USBDeviceManager


class TestIncidentPrivacyAndFeedback(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        audio = root / "audio"
        snapshots = root / "snapshots"
        review = root / "review"
        for directory in (audio, snapshots, review):
            directory.mkdir()
        self.server = server
        self.store = IncidentStore(str(root / "incidents.db"))
        self.addCleanup(self.store.close)
        self.original_jpeg = b"\xff\xd8test-only-original\xff\xd9"
        (snapshots / "event.jpg").write_bytes(self.original_jpeg)
        self.server.save_wav(b"\x02\x04" * 80, str(audio / "event.wav"))
        self.server.save_wav(b"\x02\x04" * 80, str(review / "uncertain.wav"))
        self.original_audio = (audio / "event.wav").read_bytes()
        self.store.save_incident({
            "id": "event", "audio_file": "event.wav", "snapshot_file": "event.jpg",
            "transcript": "Pakiabot yung panukat.",
        })
        self.store.save_incident(
            {"id": "uncertain", "audio_file": "uncertain.wav", "audio_authorized": True},
            audio_token_hash=hashlib.sha256(b"test-review-token").hexdigest(),
        )
        for field, value in {
            "incident_store": self.store,
            "AUDIO_RECORDINGS_DIR": str(audio),
            "SNAPSHOTS_RECORDINGS_DIR": str(snapshots),
            "UNCERTAIN_REVIEW_AUDIO_DIR": str(review),
            "authorized_review_audio": {},
        }.items():
            replacement = patch.object(self.server, field, value)
            replacement.start()
            self.addCleanup(replacement.stop)
        settings = patch.dict(os.environ, {
            "SECURELINK_EVIDENCE_AUTHORITY_KEY": "test-authority",
            "OPENAI_API_KEY": "test-provider-key",
            "SECURELINK_CLOUD_REVIEW": "0",
        })
        settings.start()
        self.addCleanup(settings.stop)
        self.client = self.client_for("127.0.0.1")
        self.addAsyncCleanup(self.client.aclose)
        self.authority = {"x-evidence-authority": "test-authority"}
        self.reference = {"reference": "case-123"}

    def client_for(self, host):
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.server.app, client=(host, 43210)),
            base_url="http://127.0.0.1:8080",
        )

    async def test_masked_routes_and_scoped_audited_originals(self):
        snapshot = await self.client.get("/recordings/snapshots/event.jpg")
        self.assertEqual(snapshot.headers["content-type"], "image/jpeg")
        self.assertNotIn(b"test-only-original", snapshot.content)
        self.assertEqual(snapshot.headers["cache-control"], "no-store")
        for path in (
            "/recordings/audio/event.wav",
            "/api/review/audio/uncertain?token=test-review-token",
        ):
            response = await self.client.get(path)
            self.assertEqual(response.status_code, 200)
            with wave.open(io.BytesIO(response.content), "rb") as wav:
                self.assertEqual(wav.getnframes(), 80)
                self.assertEqual(wav.readframes(80), bytes(160))
        self.assertEqual((await self.client.get("/api/review/audio/uncertain")).status_code, 401)
        self.assertEqual((await self.client.get("/recordings/event.wav")).status_code, 404)

        path = "/api/incidents/event/original-evidence/audio"
        for headers in ({}, {**self.authority, "x-forwarded-for": "127.0.0.1"}, {**self.authority, "origin": "https://example.test"}):
            self.assertEqual((await self.client.post(path, headers=headers, json=self.reference)).status_code, 403)
        async with self.client_for("192.0.2.2") as remote:
            self.assertEqual((await remote.post(path, headers=self.authority, json=self.reference)).status_code, 403)
        invalid = await self.client.post(path, headers=self.authority, json={"reference": "invalid ref"})
        self.assertEqual(invalid.status_code, 400)
        response = await self.client.post(path, headers=self.authority, json=self.reference)
        self.assertEqual(response.content, self.original_audio)
        self.assertEqual(response.headers["cache-control"], "no-store")
        response = await self.client.post(
            "/api/incidents/event/original-evidence/snapshot", headers=self.authority, json=self.reference,
        )
        self.assertEqual(response.content, self.original_jpeg)
        with closing(sqlite3.connect(self.store.db_path)) as db:
            self.assertCountEqual(
                db.execute("SELECT action, investigation_ref FROM evidence_access_log").fetchall(),
                [("audio", "case-123"), ("snapshot", "case-123")],
            )

    async def test_cloud_review_requires_opt_in_and_approval(self):
        path = "/api/incidents/event/cloud-review"
        payload = {**self.reference, "approved_transfer": True}
        compare = AsyncMock(return_value={"transcript": "Candidate text", "context_note": "Uncertain."})
        with patch.object(self.server, "compare_incident", compare):
            self.assertEqual((await self.client.post(path, headers=self.authority, json=payload)).status_code, 503)
            with patch.dict(os.environ, {"SECURELINK_CLOUD_REVIEW": "1"}):
                self.assertEqual((await self.client.post(path, headers=self.authority, json=self.reference)).status_code, 400)
                response = await self.client.post(path, headers=self.authority, json=payload)
                compare.assert_awaited_once_with("test-provider-key", self.original_audio)
                self.assertEqual(response.json()["transcript"], "Candidate text")
                self.assertEqual(self.store.get_incident("event")["transcript"], "Pakiabot yung panukat.")
                compare.side_effect = asyncio.TimeoutError
                self.assertEqual((await self.client.post(path, headers=self.authority, json=payload)).status_code, 502)

    async def test_feedback_persists_and_rejects_contradictory_labels(self):
        path = "/api/training-feedback"
        payload = {
            "incident_id": "event", "term": "Panukat", "text": "Pakiabot yung panukat.",
            "label": 0, "approved": True,
        }
        for invalid in ({**payload, "approved": False}, {**payload, "term": "unrelated"}):
            self.assertEqual((await self.client.post(path, json=invalid)).status_code, 400)
        for _ in range(2):
            response = await self.client.post(path, json=payload)
            self.assertEqual(response.status_code, 200)
        self.assertEqual((await self.client.post(path, json={**payload, "label": 3})).status_code, 409)
        restarted = IncidentStore(self.store.db_path)
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.transcription_hotwords(), ["panukat"])
        with closing(sqlite3.connect(restarted.db_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM context_feedback").fetchone()[0], 1)


class TestPhysicalMute(unittest.TestCase):
    def test_mute_discards_pending_stream_and_releases_on_unmute(self):
        completed = MagicMock()
        manager = USBDeviceManager(on_audio_complete=completed)
        manager.is_authenticated = True
        manager.device_id = "test-pin"
        manager._handle_command("SL:STREAM_START:1")
        manager._handle_audio_chunk(1, b"\x01\x00" * 1600)
        manager._handle_command("SL:MIC:MUTED")
        manager._handle_audio_chunk(2, b"\x01\x00" * 1600)
        manager._handle_command("SL:STREAM_END:1:6400")
        self.assertEqual(manager.vad_state, "MIC MUTED")
        self.assertFalse(manager.audio_streaming)
        self.assertEqual(manager.audio_accumulator, b"")
        completed.assert_not_called()
        manager._handle_command("SL:MIC:UNMUTED")
        manager._handle_command("SL:STREAM_START:2")
        manager._handle_audio_chunk(1, b"\x01\x00" * 1600)
        manager._handle_command("SL:STREAM_END:2:3200")
        completed.assert_called_once()

    def test_wifi_mute_telemetry_expires_when_direct_socket_disconnects(self):
        with (
            patch.object(server, "usb_mgr", MagicMock(is_authenticated=False)),
            patch.object(server, "pin_muted_states", {}),
            patch.object(server, "registered_devices", {"TEST-PIN": {"firmware_muted": True}}),
            patch.object(server, "pin_active_sockets", {"TEST-PIN": object()}),
        ):
            self.assertTrue(server.is_pin_muted("TEST-PIN"))
            server.pin_active_sockets.clear()
            self.assertFalse(server.is_pin_muted("TEST-PIN"))
