"""Read-only review of a proposed hub retention policy. Never deletes data."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import json
import math
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import time

DAY = 86400
MEDIA = (
    ("audio", Path("recordings/audio"), {".wav"}),
    ("snapshots", Path("recordings/snapshots"), {".jpg", ".jpeg"}),
    ("review_audio", Path("recordings_review"), {".wav"}),
)
NOT_COVERED = (
    "pin queue", "hub archive spool", "training feedback",
    "audit logs", "SQLite backup and WAL cleanup", "external copies",
)


def safe_entry(path: Path, *, directory: bool = False):
    """Reject links and Windows reparse points instead of following them."""
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode) or
            getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
        return None
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    return info if expected(info.st_mode) else None


def safe_dir(root: Path, parts: tuple[str, ...]):
    for part in parts:
        root = root / part
        try:
            if safe_entry(root, directory=True) is None:
                return None
        except OSError:
            return None
    return root


def media_key(kind: str, name: object):
    if not isinstance(name, str) or name in ("", ".", "..") or any(c in name for c in "/\\:\0"):
        return None
    # Honor host filesystem case behavior when comparing DB references.
    return kind, os.path.normcase(name)


def preview(root: Path, *, media_days: int, record_days: int,
            now: float | None = None, hold_ids: frozenset[str] = frozenset()):
    """Return aggregate counts only; do not select transcript content."""
    if any(type(days) is not int or not 1 <= days <= 3650 for days in (media_days, record_days)):
        raise ValueError("Use retention periods between 1 and 3650 days.")
    now = time.time() if now is None else now
    if not math.isfinite(now):
        raise ValueError("The evaluation time must be finite.")
    root = root.absolute()
    db = root / "incidents.db"
    if safe_entry(root, directory=True) is None or safe_entry(db) is None:
        raise ValueError("Choose a hub data directory with a regular incidents.db.")
    record_cutoff = now - record_days * DAY
    media_cutoff = now - media_days * DAY
    outcomes = ("eligible", "retained", "protected", "needs_review")
    records = Counter(dict.fromkeys(outcomes, 0))
    refs = defaultdict(list)

    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=3)) as con:
        con.execute("PRAGMA query_only = ON")
        for incident_id, created_ts, review_status, needs_review, audio_file, review_audio, snapshot_file in con.execute(
            "SELECT id, created_ts, review_status, human_review_required, "
            "audio_file, audio_authorized, snapshot_file FROM incidents"
        ):
            protected = (incident_id in hold_ids or bool(needs_review) or review_status == "PENDING_REVIEW")
            valid_time = isinstance(created_ts, (int, float)) and math.isfinite(created_ts) and 0 < created_ts <= now
            if protected:
                records["protected"] += 1
            elif not valid_time:
                records["needs_review"] += 1
            else:
                records["eligible" if created_ts < record_cutoff else "retained"] += 1

            for kind, name in (("review_audio" if review_audio else "audio", audio_file),
                               ("snapshots", snapshot_file)):
                if key := media_key(kind, name):
                    refs[key].append((protected, created_ts if valid_time else None))

    media_counts = {}
    for kind, rel, suffixes in MEDIA:
        counts = Counter(dict.fromkeys(outcomes, 0))
        folder = safe_dir(root, rel.parts)
        if folder is None:
            media_counts[kind] = {"status": "not_scanned", **counts}
            continue
        for path in folder.iterdir():
            if path.suffix.lower() not in suffixes:
                continue
            try:
                info = safe_entry(path)
            except OSError:
                info = None
            linked = refs.get(media_key(kind, path.name), [])
            if info is None:
                counts["needs_review"] += 1
            elif any(protected for protected, _ in linked):
                counts["protected"] += 1
            elif not linked or any(ts is None for _, ts in linked) or info.st_mtime > now:
                counts["needs_review"] += 1
            elif max(info.st_mtime, *(ts for _, ts in linked)) < media_cutoff:
                counts["eligible"] += 1
            else:
                counts["retained"] += 1
        media_counts[kind] = {"status": "scanned", **counts}
    return {
        "mode": "preview_only",
        "policy_days": {"records": record_days, "media": media_days},
        "incident_records": dict(records),
        "media_files": media_counts,
        "not_covered": list(NOT_COVERED),
    }


def demo(*, media_days: int, record_days: int):
    """Use throwaway fictional data; never inspect an installed hub."""
    from incident_store import IncidentStore

    now = time.time()
    with tempfile.TemporaryDirectory(prefix="securelink-retention-demo-") as temp:
        root = Path(temp)
        for _, folder, _ in MEDIA:
            (root / folder).mkdir(parents=True)
        store = IncidentStore(str(root / "incidents.db"))
        try:
            for key, days_old, status in (("old", 45, "NONE"),
                                          ("new", 2, "NONE"),
                                          ("pending", 50, "PENDING_REVIEW"),
                                          ("hold", 50, "NONE")):
                stamp = now - days_old * DAY
                filename = f"{key}.wav"
                store._conn.execute(
                    "INSERT INTO incidents (id, device_id, score, level, category,"
                    "transcript, original_transcript, normalized_transcript, transcription_status,"
                    "confidence_json, review_status, created_at, created_ts, audio_file, payload_json)"
                    " VALUES (?, ?, 4, 'THREAT', 'Sample', '', '', '', 'TEST', '{}', ?, '', ?, ?, '{}')",
                    (key, "DEMO", status, stamp, filename),
                )
                media = root / "recordings" / "audio" / filename
                media.write_bytes(b"fictional media")
                os.utime(media, (stamp, stamp))
            store._conn.commit()
        finally:
            store.close()
        result = preview(root, media_days=media_days, record_days=record_days,
                         now=now, hold_ids=frozenset({"hold"}))
        return {"source": "fictional_demo", **result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="Run safely with fictional records.")
    source.add_argument("--hub-data", type=Path, help="Explicit hub data directory for read-only counts.")
    parser.add_argument("--media-days", type=int)
    parser.add_argument("--record-days", type=int)
    parser.add_argument("--hold-file", type=Path, help="JSON array of incident IDs to preserve in a hub preview.")
    args = parser.parse_args(argv)
    try:
        if args.demo:
            if args.hold_file is not None:
                parser.error("--hold-file is for a hub preview, not the fictional demo.")
            result = demo(media_days=14 if args.media_days is None else args.media_days,
                          record_days=30 if args.record_days is None else args.record_days)
        else:
            if args.media_days is None or args.record_days is None:
                parser.error("A hub preview requires both periods explicitly.")
            holds = []
            if args.hold_file is not None:
                holds = json.loads(args.hold_file.read_text(encoding="utf-8"))
                if not isinstance(holds, list) or any(not isinstance(x, str) or not x.strip() for x in holds):
                    raise ValueError("The hold file must contain a JSON array of nonempty incident IDs.")
            result = preview(args.hub_data, media_days=args.media_days,
                             record_days=args.record_days, hold_ids=frozenset(holds))
    except (OSError, sqlite3.Error, ValueError):
        parser.exit(2, "Retention preview could not run. Check the source, periods, and hold file.\n")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
