"""Unit tests for configurable maximum audio stream duration in USBDeviceManager."""

import os
import sys
import unittest

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from usb_manager import (
    PCM16_BYTES_PER_SEC,
    USBDeviceManager,
    VALID_MAX_STREAM_DURATIONS,
)


class TestStreamDurationConfig(unittest.TestCase):
    def setUp(self):
        self.completed = []
        self.sent_lines = []
        self.mgr = USBDeviceManager(
            on_audio_complete=lambda dev_id, pcm: self.completed.append((dev_id, pcm)),
            verify_credential_fn=lambda dev_id, mac: (True, None),
        )
        self.mgr._send_text = lambda text: self.sent_lines.append(text)

    def _authenticate(self, dev_id="PIN-001", mac="AA:BB:CC:DD:EE:FF"):
        self.mgr._handle_command(f"SL:IDENT:{dev_id}:{mac}:2.1")

    def test_valid_and_invalid_durations(self):
        self._authenticate()
        # Auth pushes current setting (0 by default) right after SL:AUTH:OK
        self.assertIn("SL:AUTH:OK\n", self.sent_lines)
        self.assertIn("SL:CONFIG:MAX_STREAM:0\n", self.sent_lines)
        self.assertEqual(self.mgr.get_status()["max_stream_duration_sec"], 0)

        for sec in VALID_MAX_STREAM_DURATIONS:
            self.sent_lines.clear()
            self.assertEqual(self.mgr.set_max_stream_duration(sec), sec)
            self.assertEqual(self.mgr.max_stream_duration_sec, sec)
            self.assertEqual(self.sent_lines, [f"SL:CONFIG:MAX_STREAM:{sec}\n"])

        for bad in (-1, 1, 4, 13, 20):
            with self.assertRaises(ValueError):
                self.mgr.set_max_stream_duration(bad)

    def test_default_unlimited_waits_for_stream_end(self):
        self._authenticate()
        self.mgr.set_max_stream_duration(0)
        self.mgr._handle_command("SL:STREAM_START:1")

        # Stream 10 seconds (10 * 32000 bytes) in 1s chunks without hitting a cap
        chunk = b"\x01\x00" * (PCM16_BYTES_PER_SEC // 2)
        for seq in range(1, 11):
            self.mgr._handle_audio_chunk(seq, chunk)

        self.assertEqual(len(self.completed), 0)
        self.assertTrue(self.mgr.audio_streaming)
        self.assertEqual(len(self.mgr.audio_accumulator), 10 * PCM16_BYTES_PER_SEC)

        self.mgr._handle_command("SL:STREAM_END:1:320000")
        self.assertEqual(len(self.completed), 1)
        self.assertEqual(len(self.completed[0][1]), 10 * PCM16_BYTES_PER_SEC)
        self.assertFalse(self.mgr.audio_streaming)

    def test_5s_limit_flushes_immediately_and_ignores_trailing_end(self):
        self._authenticate()
        self.mgr.set_max_stream_duration(5)
        self.mgr._handle_command("SL:STREAM_START:2")

        chunk_1s = b"\x02\x00" * (PCM16_BYTES_PER_SEC // 2)
        for seq in range(1, 5):
            self.mgr._handle_audio_chunk(seq, chunk_1s)
        self.assertEqual(len(self.completed), 0)

        # 5th second reaches exact 160000-byte limit and flushes immediately
        self.mgr._handle_audio_chunk(5, chunk_1s)
        self.assertEqual(len(self.completed), 1)
        self.assertEqual(len(self.completed[0][1]), 5 * PCM16_BYTES_PER_SEC)
        self.assertFalse(self.mgr.audio_streaming)

        # Trailing chunk + STREAM_END for the already-flushed stream must not re-trigger analysis
        self.mgr._handle_audio_chunk(6, chunk_1s)
        self.mgr._handle_command("SL:STREAM_END:2:192000")
        self.assertEqual(len(self.completed), 1)


if __name__ == "__main__":
    unittest.main()
