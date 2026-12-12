from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hub_retention_preview import DAY, preview


class HubRetentionPreviewTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.now = 1_800_000_000
        self.audio = self.root / "recordings" / "audio"
        self.audio.mkdir(parents=True)
        self.db = self.root / "incidents.db"
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute(
                "CREATE TABLE incidents(id TEXT, created_ts REAL, review_status TEXT, "
                "human_review_required INTEGER, audio_file TEXT, audio_authorized INTEGER, snapshot_file TEXT)"
            )

    def row(self, id, days, name, status="NONE", needs_review=0):
        with closing(sqlite3.connect(self.db)) as con, con:
            con.execute("INSERT INTO incidents VALUES (?,?,?,?,?,?,?)",
                        (id, self.now - days * DAY, status, needs_review, name, 0, None))

    def file(self, name, days):
        target = self.audio / name
        target.write_bytes(b"fictional content")
        stamp = self.now - days * DAY
        os.utime(target, (stamp, stamp))
        return target

    def report(self, holds=()):
        return preview(self.root, media_days=14, record_days=30,
                       now=self.now, hold_ids=frozenset(holds))

    def test_expired_recent_pending_held_and_orphan(self):
        self.row("expired", 45, "first.wav")
        self.row("recent", 1, "second.wav")
        self.row("pending", 45, "third.wav", "PENDING_REVIEW")
        self.row("held", 45, "fourth.wav")
        self.row("review_flag", 45, "fifth.wav", needs_review=1)
        originals = [self.file(name, 45) for name in (
            "first.wav", "second.wav", "third.wav", "fourth.wav", "fifth.wav", "orphan.wav"
        )]
        before = self.db.read_bytes()
        report = self.report(["held"])
        self.assertEqual(report["incident_records"],
                         dict(eligible=1, retained=1, protected=3, needs_review=0))
        self.assertEqual(report["media_files"]["audio"],
                         dict(status="scanned", eligible=1, retained=1, protected=3, needs_review=1))
        self.assertEqual(report["media_files"]["snapshots"]["status"], "not_scanned")
        self.assertEqual(self.db.read_bytes(), before)
        self.assertTrue(all(path.read_bytes() == b"fictional content" for path in originals))
        self.assertNotIn("first.wav", json.dumps(report))

    def test_shared_recent_reference_and_new_file_are_retained(self):
        self.row("old", 40, "shared.wav")
        self.row("recent", 1, "shared.wav")
        self.row("updated", 40, "updated.wav")
        self.file("shared.wav", 40)
        self.file("updated.wav", 1)
        self.assertEqual(self.report()["media_files"]["audio"]["retained"], 2)

    def test_cutoff_is_exclusive_and_future_records_need_review(self):
        self.row("equal", 30, "equal.wav")
        self.row("future", -1, "future.wav")
        self.file("equal.wav", 14)
        self.file("future.wav", 50)
        report = self.report()
        self.assertEqual(report["incident_records"]["retained"], 1)
        self.assertEqual(report["incident_records"]["needs_review"], 1)
        self.assertEqual(report["media_files"]["audio"]["retained"], 1)
        self.assertEqual(report["media_files"]["audio"]["needs_review"], 1)

    def test_missing_db_not_created_and_bad_policy_rejected(self):
        missing = self.root / "missing"
        missing.mkdir()
        with self.assertRaises(OSError):
            preview(missing, media_days=14, record_days=30, now=self.now)
        self.assertFalse((missing / "incidents.db").exists())
        with self.assertRaises(ValueError):
            preview(self.root, media_days=0, record_days=30, now=self.now)

    def test_fictional_demo_is_usable_and_aggregate_only(self):
        script = Path(__file__).resolve().parents[1] / "hub_retention_preview.py"
        result = subprocess.run([sys.executable, str(script), "--demo"], check=True,
                                capture_output=True, text=True)
        data = json.loads(result.stdout)
        self.assertEqual(data["source"], "fictional_demo")
        self.assertEqual(data["mode"], "preview_only")
        self.assertEqual(data["incident_records"]["eligible"], 1)
        self.assertEqual(data["incident_records"]["protected"], 2)
        self.assertNotIn(".wav", result.stdout)
