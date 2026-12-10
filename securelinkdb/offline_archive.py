"""Durable, single-worker inbox for PCM spooled by authenticated offline pins."""
from dataclasses import dataclass
import hashlib
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Optional

MIN_ARCHIVE_BYTES = 4800
MAX_ARCHIVE_BYTES = 120 * 32000
MAX_PENDING_BYTES = 64 * 1024 * 1024
_PATH = re.compile(r"/(?:inc_|offline_inc_)[A-Za-z0-9_-]{1,48}\.pcm")


def valid_archive_path(path: str) -> bool:
    return _PATH.fullmatch(path) is not None


def valid_archive_size(size: int) -> bool:
    return MIN_ARCHIVE_BYTES <= size <= MAX_ARCHIVE_BYTES and size % 2 == 0


@dataclass(frozen=True)
class ArchiveClip:
    key: str
    device_id: str
    pcm: bytes

    @property
    def incident_id(self) -> str:
        return "EVT-ARCH-" + self.key[:24].upper()


class ArchiveInbox:
    """An ACK means a completed durable DB transaction, never just socket delivery."""

    def __init__(self, path):
        self.path = Path(path)

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=5)
        try:
            conn.execute("PRAGMA synchronous=FULL")
            conn.execute("PRAGMA secure_delete=ON")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS archive_clips (
                    clip_key TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    pcm BLOB,
                    received REAL NOT NULL,
                    retry_at REAL NOT NULL DEFAULT 0
                )
            """)
        except BaseException:
            conn.close()
            raise
        return conn

    def accept(self, device_id: str, path: str, pcm: bytes) -> str:
        if not valid_archive_path(path) or not valid_archive_size(len(pcm)):
            raise ValueError("Invalid archive path or size")
        # Include content so legacy filenames reused after reboot are still distinct.
        key = hashlib.sha256(device_id.encode() + b"\0" + path.encode() + b"\0" + pcm).hexdigest()
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM archive_clips WHERE clip_key=?", (key,)).fetchone():
                return key
            queued = conn.execute("SELECT COALESCE(SUM(length(pcm)), 0) FROM archive_clips").fetchone()[0]
            if queued + len(pcm) > MAX_PENDING_BYTES:
                raise OSError("Offline inbox full")
            conn.execute(
                "INSERT INTO archive_clips (clip_key, device_id, pcm, received) VALUES (?, ?, ?, ?)",
                (key, device_id, pcm, time.time()),
            )
        return key

    def next_pending(self) -> Optional[ArchiveClip]:
        with closing(self._connect()) as conn:
            row = conn.execute(
                """SELECT clip_key, device_id, pcm FROM archive_clips
                   WHERE pcm IS NOT NULL AND retry_at <= ?
                   ORDER BY received LIMIT 1""",
                (time.time(),),
            ).fetchone()
        return ArchiveClip(*row) if row is not None else None

    def complete(self, key: str) -> None:
        # Keep only the dedupe receipt after processing.
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE archive_clips SET pcm=NULL WHERE clip_key=?", (key,))

    def defer(self, key: str, seconds: int = 15) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("UPDATE archive_clips SET retry_at=? WHERE clip_key=?", (time.time() + seconds, key))
