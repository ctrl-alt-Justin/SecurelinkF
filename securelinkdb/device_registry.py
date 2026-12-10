"""Persistent credential registry for the desktop service (never in the bundle)."""
import json
import os
import shutil
import tempfile
from pathlib import Path


def registry_path(filename: str, legacy_dir: str) -> str:
    explicit = os.environ.get("SECURELINK_DATA_DIR")
    local = os.environ.get("LOCALAPPDATA")
    xdg = os.environ.get("XDG_DATA_HOME")
    root = Path(explicit) if explicit else (
        Path(local) / "SecureLink" if local else
        (Path(xdg) if xdg else Path.home() / ".local" / "share") / "securelink"
    )
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = root / filename
    legacy = Path(legacy_dir) / filename
    if not target.exists() and legacy.is_file() and legacy.resolve() != target.resolve():
        # Exclusive creation avoids replacing an existing registry, even during migration.
        fd = None
        try:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as out, legacy.open("rb") as src:
                fd = None
                shutil.copyfileobj(src, out)
                out.flush()
                os.fsync(out.fileno())
        except FileExistsError:
            pass
        finally:
            if fd is not None:
                os.close(fd)
    return str(target)


def write_registry(path: str, records: dict) -> None:
    target = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=".securelink-", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(records, out, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
