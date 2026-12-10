"""Offline inbox tests use synthetic PCM and a disposable file."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from securelinkdb.offline_archive import ArchiveInbox, MIN_ARCHIVE_BYTES


class ArchiveInboxTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "archive.db"
        self.pcm = b"\x00\x00" * (MIN_ARCHIVE_BYTES // 2)

    def test_accept_survives_restart_and_lost_ack_deduplicates(self):
        key = ArchiveInbox(self.path).accept("pin-a", "/inc_valid.pcm", self.pcm)
        reopened = ArchiveInbox(self.path)
        self.assertEqual(reopened.accept("pin-a", "/inc_valid.pcm", self.pcm), key)
        clip = reopened.next_pending()
        self.assertEqual(clip.key, key)
        self.assertEqual(clip.pcm, self.pcm)
        self.assertEqual(clip.incident_id, "EVT-ARCH-" + key[:24].upper())
        reopened.complete(clip.key)
        restarted = ArchiveInbox(self.path)
        self.assertEqual(restarted.accept("pin-a", "/inc_valid.pcm", self.pcm), key)
        self.assertIsNone(restarted.next_pending())

    def test_legacy_filename_reuse_with_different_content_is_not_lost(self):
        inbox = ArchiveInbox(self.path)
        old = inbox.accept("pin-a", "/inc_1024.pcm", self.pcm)
        new = inbox.accept("pin-a", "/inc_1024.pcm", b"\x01" * len(self.pcm))
        other = inbox.accept("pin-b", "/inc_1024.pcm", self.pcm)
        self.assertEqual(len({old, new, other}), 3)

    def test_invalid_clip_rejected_and_retry_deferral_survives_restart(self):
        inbox = ArchiveInbox(self.path)
        for path, payload in [
            ("/../clip.pcm", self.pcm),
            ("/inc_valid.pcm", self.pcm[:-1]),
            ("/inc_valid.pcm", self.pcm + b"x"),
        ]:
            with self.assertRaises(ValueError):
                inbox.accept("pin-a", path, payload)
        self.assertIsNone(inbox.next_pending())
        key = inbox.accept("pin-a", "/inc_valid.pcm", self.pcm)
        inbox.defer(key, seconds=20)
        self.assertIsNone(ArchiveInbox(self.path).next_pending())


if __name__ == "__main__":
    unittest.main()
