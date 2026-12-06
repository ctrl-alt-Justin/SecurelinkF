"""Fail-closed incident media responses and local operator authorization."""

import base64
import io
import os
from pathlib import Path
import secrets
import wave

from fastapi import HTTPException, Request, Response


NO_CACHE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
MAX_MEDIA_BYTES = 8 * 1024 * 1024
# A black JPEG placeholder. No source image pixels or metadata reach the client.
MASKED_SNAPSHOT = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof"
    "Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAAJABABAREA/8QAFQAB"
    "AQAAAAAAAAAAAAAAAAAAAAj/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAA/AJ/Af//Z"
)


def require_local_operator(request: Request, *, authority: bool = False) -> None:
    if (
        request.client is None
        or request.client.host not in {"127.0.0.1", "::1"}
        or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
        or any(
            name in request.headers
            for name in ("origin", "forwarded", "x-forwarded-for", "x-forwarded-host", "cf-connecting-ip")
        )
    ):
        raise HTTPException(403, "Use the local SecureLink dashboard")
    if authority:
        expected = os.getenv("SECURELINK_EVIDENCE_AUTHORITY_KEY", "")
        provided = request.headers.get("x-evidence-authority", "")
        if not expected or not secrets.compare_digest(expected.encode(), provided.encode()):
            raise HTTPException(403, "Investigation access is disabled or the authority key is invalid")


def evidence_file(directory: str, filename: str, extension: str) -> Path:
    root = Path(directory).resolve()
    if (
        not filename
        or "/" in filename
        or "\\" in filename
        or ":" in filename
        or not filename.lower().endswith(extension)
    ):
        raise HTTPException(404, "Evidence file unavailable")
    path = (root / filename).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(404, "Evidence file unavailable")
    return path


def read_evidence(path: Path) -> bytes:
    try:
        with path.open("rb") as evidence:
            data = evidence.read(MAX_MEDIA_BYTES + 1)
    except OSError:
        raise HTTPException(404, "Evidence file unavailable") from None
    if len(data) > MAX_MEDIA_BYTES:
        raise HTTPException(413, "Evidence file exceeds the playback limit")
    return data


def masked_wav(path: Path) -> bytes:
    try:
        with wave.open(str(path), "rb") as source:
            params = source.getparams()
            size = params.nframes * params.nchannels * params.sampwidth
            if size > MAX_MEDIA_BYTES:
                raise HTTPException(413, "Evidence file exceeds the playback limit")
    except (OSError, EOFError, wave.Error):
        raise HTTPException(404, "Audio evidence unavailable") from None

    output = io.BytesIO()
    with wave.open(output, "wb") as masked:
        masked.setparams(params)
        masked.writeframes((b"\x80" if params.sampwidth == 1 else b"\x00") * size)
    return output.getvalue()


def media_response(data: bytes, media_type: str, request: Request) -> Response:
    if request.method == "HEAD":
        return Response(media_type=media_type, headers={**NO_CACHE, "Content-Length": str(len(data))})
    return Response(data, media_type=media_type, headers=NO_CACHE)
