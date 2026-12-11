import asyncio
import contextvars
import hashlib
import io
import json
import logging
import os
import re
import secrets
import socket
import struct
import subprocess
import threading
import time
import traceback
import unicodedata
import wave
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import collections
import base64

import numpy as np
import scipy.signal as signal
import torch
import torch.nn.functional as F
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, Response, HTTPException
import httpx
from transformers import AutoModelForSequenceClassification, AutoTokenizer
import uvicorn

from tunnel_manager import CloudflareTunnelManager, TunnelState
from mobile_pairing import MobilePairingManager, PairingState
from ordinary_speech_preview import OrdinarySpeechPreview
from offline_archive import ArchiveInbox, MAX_ARCHIVE_BYTES, valid_archive_path, valid_archive_size
from usb_audio_diagnostics import AudioCapture, LIMIT_LEVEL, USBAudioDiagnostics
from incident_store import IncidentStore, VALID_REVIEW_STATUSES
from incident_media import (
    MASKED_SNAPSHOT, NO_CACHE, evidence_file, masked_wav, media_response,
    read_evidence, require_local_operator,
)
from cloud_review import compare_incident
from gemini_analyzer import (
    GeminiAudioVerifier,
    GeminiVerificationOutcome,
    extract_bert_suspicious_prob,
    skipped_stage2_metadata,
)

import sys

# Prevent Windows CP1252 UnicodeEncodeError crashes on emojis/special characters
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

BACKEND_NAME = "SecureLink AI Inference Server"
BACKEND_VERSION = "2.1-usbonly"
PROJECT_DIR = BASE_DIR

def _get_git_commit_sha() -> str:
    try:
        import subprocess
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=BASE_DIR,
            stderr=subprocess.DEVNULL,
            text=True
        ).strip()
    except Exception:
        return "unknown"

GIT_COMMIT_SHA = _get_git_commit_sha()

# Ensure Windows locates cuBLAS and cuDNN DLLs from PyTorch package for CTranslate2 / Faster-Whisper
if torch.cuda.is_available():
    torch_lib_dir = os.path.join(os.path.dirname(torch.__file__), "lib")
    if os.path.exists(torch_lib_dir):
        try:
            os.add_dll_directory(torch_lib_dir)
        except Exception:
            pass
        os.environ["PATH"] = torch_lib_dir + os.path.pathsep + os.environ.get("PATH", "")

# Suppress verbose websocket protocol logs
logging.getLogger("websockets.server").setLevel(logging.CRITICAL)
logging.getLogger("websockets.protocol").setLevel(logging.CRITICAL)


class TranscriptionStatus(str, Enum):
    NO_SPEECH = "NO_SPEECH"
    SPEECH_DETECTED = "SPEECH_DETECTED"
    TRANSCRIBED = "TRANSCRIBED"
    UNCERTAIN_TRANSCRIPTION = "UNCERTAIN_TRANSCRIPTION"
    TRANSCRIPTION_REJECTED = "TRANSCRIPTION_REJECTED"


@dataclass
class TranscriptionResult:
    status: TranscriptionStatus
    transcript: str = ""
    reason: str = ""
    metrics: Dict[str, Any] = field(default_factory=dict)
    audio_quality: Dict[str, Any] = field(default_factory=dict)
    processing_info: Dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        return self.transcript

    def __bool__(self) -> bool:
        return bool(self.transcript)

SERVER_PORT = int(os.environ.get("SECURELINK_PORT", "8080"))
PREVIEW_PORT_CFG = int(os.environ.get("SECURELINK_PREVIEW_PORT", "8081"))
UDP_DISCOVERY_PORT = int(os.environ.get("SECURELINK_UDP_PORT", "8888"))

app = FastAPI(title="SecureLink AI Inference Server")

udp_discovery_transport: Optional[asyncio.BaseTransport] = None
uvicorn_server: Optional[uvicorn.Server] = None
_background_tasks: List[asyncio.Task] = []

# Ensure required storage directories exist
RECORDINGS_DIR = os.path.join(BASE_DIR, "recordings")
usb_audio_diagnostics = USBAudioDiagnostics(
    Path(BASE_DIR) / ".usb_audio_diagnostics",
    enabled=os.getenv("SECURELINK_USB_AUDIO_DIAGNOSTICS") == "1",
)
ordinary_speech_preview = OrdinarySpeechPreview()
gemini_verifier = GeminiAudioVerifier()
AUDIO_RECORDINGS_DIR = os.path.join(RECORDINGS_DIR, "audio")
SNAPSHOTS_RECORDINGS_DIR = os.path.join(RECORDINGS_DIR, "snapshots")
UNCERTAIN_REVIEW_AUDIO_DIR = os.path.join(BASE_DIR, "recordings_review")
os.makedirs(AUDIO_RECORDINGS_DIR, exist_ok=True)
os.makedirs(SNAPSHOTS_RECORDINGS_DIR, exist_ok=True)
os.makedirs(UNCERTAIN_REVIEW_AUDIO_DIR, exist_ok=True)

@app.on_event("startup")
async def startup_route_logging():
    usb_routes = []
    for r in app.routes:
        if hasattr(r, "path") and r.path.startswith("/api/usb"):
            methods = ",".join(sorted(r.methods)) if hasattr(r, "methods") else "ANY"
            usb_routes.append(f"{methods} {r.path}")
    print("\n=======================================================")
    print(f" [SYS] {BACKEND_NAME} v{BACKEND_VERSION} (Commit: {GIT_COMMIT_SHA[:7]})")
    print(f" [SYS] PID: {os.getpid()} | Executable: {sys.executable}")
    print(f" [SYS] Project Directory: {PROJECT_DIR}")
    print(" [SYS] Registered USB Routes:")
    for ur in sorted(usb_routes):
        print(f"   - {ur}")
    print("=======================================================\n")

# =========================================================================
# 1. FASTER-WHISPER SPEECH-TO-TEXT SETUP
# =========================================================================
def _parse_env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _resolve_whisper_config(
    device: str,
    model_env: str = "",
    compute_env: str = "",
) -> tuple[str, str]:
    model_override = (model_env or "").strip()
    compute_override = (compute_env or "").strip()
    if device == "cuda":
        resolved_model = model_override or "large-v3"
        if compute_override:
            resolved_compute = compute_override
        elif resolved_model.lower() in ("large-v3", "large-v2", "large"):
            resolved_compute = "int8_float16"
        else:
            resolved_compute = "float16"
    else:
        resolved_model = model_override or "medium"
        resolved_compute = compute_override or "int8"
    return resolved_model, resolved_compute


WHISPER_DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
WHISPER_MODEL_NAME, WHISPER_COMPUTE_TYPE = _resolve_whisper_config(
    WHISPER_DEVICE,
    os.environ.get("WHISPER_MODEL", ""),
    os.environ.get("WHISPER_COMPUTE_TYPE", ""),
)
SKIP_STARTUP_MODELS = _parse_env_bool("SECURELINK_SKIP_STARTUP_MODELS", default=False)
SAVE_AB_SAMPLES = _parse_env_bool("SAVE_AB_SAMPLES", default=False)
AB_SAMPLES_DIR = os.path.join(BASE_DIR, "ab_samples")
_ab_sample_lock = threading.Lock()

if SKIP_STARTUP_MODELS:
    print("\n[SYS] SECURELINK_SKIP_STARTUP_MODELS=true -> Skipping startup Whisper load.")
    has_whisper = False
    whisper_model = None
else:
    print("\n[SYS] Initializing Faster-Whisper ASR Engine...")
    try:
        from faster_whisper import WhisperModel  # type: ignore
        device = WHISPER_DEVICE
        local_whisper_dir = os.path.join(BASE_DIR, "whisper_model")
        if not os.environ.get("WHISPER_MODEL") and os.path.isdir(local_whisper_dir):
            model_size = local_whisper_dir
        else:
            model_size = WHISPER_MODEL_NAME
        compute_type = WHISPER_COMPUTE_TYPE

        print(f"[SYS] Loading Faster-Whisper ({model_size}) on {device.upper()} ({compute_type})...")
        whisper_model = WhisperModel(model_size, device=device, compute_type=compute_type)
        has_whisper = True
        print(f"[SYS] Faster-Whisper ({model_size}) loaded successfully on {device.upper()}!")
    except Exception as e:
        print(f"[WARN] Failed to load Faster-Whisper: {e}")
        print("[WARN] Running with fallback transcription stub.")
        has_whisper = False
        whisper_model = None

if SAVE_AB_SAMPLES and not SKIP_STARTUP_MODELS:
    print(f"[SYS] SAVE_AB_SAMPLES=true -> Raw ESP32_DIRECT/USB utterances will be saved to {AB_SAMPLES_DIR}")

# =========================================================================
# 1.1 TAGALOG / TAGLISH DECODING & ANTI-HALLUCINATION CONFIGURATION
# =========================================================================
# Disabled to prevent prompt phrase bleed into unclear utterances
INITIAL_TAGALOG_PROMPT = None

# Concise hotwords: common Filipino conversational words and key safety/bullying terms
TAGALOG_HOTWORDS = (
    "ayun medyo maayos naman talaga pare pre tol kuya ate "
    "tulong huwag tigil bobo tanga gago ulol suntok sapak bugbog patayin saksakin"
)

# Content words from common prompt-echo regurgitations to discard immediately
PROMPT_ECHO_WORDS = {
    "magandang", "araw", "umaga", "hapon", "gabi", "kumusta", "usapan",
    "tagalog", "filipino", "paaralan", "silid-aralan", "sandali", "opo", "tara"
}

# =========================================================================
# 2. SERVER-SIDE ACOUSTIC DENOISING SETUP (MICROSOFT NSNet2 + NOISEREDUCE)
# =========================================================================
ENABLE_NSNET2 = _parse_env_bool("ENABLE_NSNET2", default=False)
has_nsnet2 = False
nsnet2_denoiser = None

if SKIP_STARTUP_MODELS:
    has_nsnet2 = False
    nsnet2_denoiser = None
elif ENABLE_NSNET2:
    print("\n[SYS] Initializing Server-side Acoustic Denoising (Microsoft NSNet2)...")
    try:
        from nsnet2 import NSNet2Denoiser
        nsnet2_denoiser = NSNet2Denoiser()
        has_nsnet2 = True
        print("[SYS] Microsoft NSNet2 Neural Noise Suppression loaded! Fan/AC isolation ACTIVE.")
    except Exception as e:
        print(f"[WARN] Failed to initialize NSNet2 ({e}).")
        has_nsnet2 = False
else:
    print("\n[SYS] Microsoft NSNet2 disabled by default (ENABLE_NSNET2=false). Using zero-latency pre-Whisper DSP.")

# Adjustable noise reduction strength (0.0 = transparent/off, 1.0 = maximum suppression)
# 0.50 is the balanced sweet spot: fan noise is eliminated while trailing syllables decay smoothly
DENOISE_STRENGTH = 0.50

try:
    import noisereduce as nr  # type: ignore
    has_noisereduce = True
except Exception:
    has_noisereduce = False

# =========================================================================
# 3. TAGALOG BERT THREAT CLASSIFIER SETUP
# =========================================================================
MODEL_PATH = os.path.join(BASE_DIR, "securelink_final_model")
if not os.path.exists(MODEL_PATH):
    alt_path = os.path.join(BASE_DIR, "securelink_tagalogbert")
    if os.path.exists(alt_path):
        MODEL_PATH = alt_path

if SKIP_STARTUP_MODELS:
    print("\n[SYS] SECURELINK_SKIP_STARTUP_MODELS=true -> Skipping startup TagalogBERT load.")
    tokenizer = None
    bert_model = None
else:
    print("\n[SYS] Loading fine-tuned TagalogBERT into memory...")
    try:
        if os.path.isdir(MODEL_PATH):
            tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH, local_files_only=True)
            bert_model = AutoModelForSequenceClassification.from_pretrained(MODEL_PATH, local_files_only=True)
        else:
            tokenizer = AutoTokenizer.from_pretrained(MODEL_PATH)
            bert_model = AutoModelForSequenceClassification.from_pretrained(MODEL_PATH)
        if torch.cuda.is_available():
            bert_model = bert_model.to("cuda")
            print("[SYS] TagalogBERT loaded successfully on CUDA!")
        else:
            print("[SYS] TagalogBERT loaded successfully on CPU.")
        bert_model.eval()
    except Exception as e:
        print(f"[ERR] Failed to load fine-tuned model from {MODEL_PATH}: {e}")
        tokenizer = None
        bert_model = None

# =========================================================================
# 4. CONTEXT ENGINE (NLP CLASSIFICATION + INTENT & SEVERITY ASSESSMENT V3)
# =========================================================================
from context_engine import (
    ASR_SLIP_ALL_STEMS,
    ASR_SLIP_BENIGN_EXCLUSIONS,
    _bounded_levenshtein_1,
    ContextEngine,
    ThreatIntent,
    ThreatType,
    Targetedness,
    Imminence,
    EvidenceReliability,
    IncidentLevel,
    ContextExtraction,
    SeverityAssessment,
    context_engine,
)

# Connect fine-tuned TagalogBERT and tokenizer to the ContextEngine instance
context_engine.bert_model = bert_model
context_engine.tokenizer = tokenizer

# =========================================================================
# 5. WEBSOCKET & DEVICE FLEET ORCHESTRATION & AUTHENTICATION
# =========================================================================
ui_clients = set()
registered_devices = {}
active_pins = {} # Map of websocket -> device_id
pin_active_sockets = {} # Authoritative map of device_id -> newest active websocket
pin_muted_states: Dict[str, bool] = {} # In-memory per-pin mic mute state (default False)
pending_mute_commands = {}


def _resolve_mute_command(pin_id, request_id, transport, actual_muted):
    pending = pending_mute_commands.get(pin_id)
    if pending and pending[0] == request_id and pending[1] is transport and not pending[2].done():
        pending[2].set_result(actual_muted)


def _on_usb_mute_ack(pin_id, request_id, actual_muted):
    if fastapi_event_loop and fastapi_event_loop.is_running():
        fastapi_event_loop.call_soon_threadsafe(
            _resolve_mute_command, str(pin_id or "").upper(), request_id, usb_mgr, actual_muted
        )


harmful_words_only = False # Default False so all speech during testing is visible on the dashboard!


def is_pin_muted(pin_id: Optional[str]) -> bool:
    clean_id = str(pin_id or "").strip().upper()
    if not clean_id:
        return False
    if pin_muted_states.get(clean_id, False):
        return True
    if usb_mgr.is_authenticated and str(usb_mgr.device_id or "").upper() == clean_id:
        return usb_mgr.vad_state == "MIC MUTED"
    return clean_id in pin_active_sockets and bool(
        registered_devices.get(clean_id, {}).get("firmware_muted", False)
    )

# --- SECURE DEVICE PAIRING & TOKEN PERSISTENCE ---
from device_registry import registry_path, write_registry

DEVICE_CREDENTIALS_FILE = registry_path("device_credentials.json", BASE_DIR)
ACTIVE_PAIRING_CODES_FILE = os.path.join(os.path.dirname(DEVICE_CREDENTIALS_FILE), "active_pairing_codes.json")
credential_lock = threading.RLock()

def load_active_pairing_codes() -> Dict[str, Dict[str, Any]]:
    if os.path.exists(ACTIVE_PAIRING_CODES_FILE):
        try:
            with open(ACTIVE_PAIRING_CODES_FILE, "r", encoding="utf-8") as f:
                codes = json.load(f)
                now = time.time()
                return {k: v for k, v in codes.items() if now <= v.get("expires_at", 0)}
        except Exception:
            pass
    return {}

def save_active_pairing_codes():
    try:
        now = time.time()
        valid = {k: v for k, v in active_pairing_codes.items()
                 if now <= v.get("expires_at", 0) and not v.get("wireless_enrollment")}
        with open(ACTIVE_PAIRING_CODES_FILE, "w", encoding="utf-8") as f:
            json.dump(valid, f, indent=2)
    except Exception as e:
        print(f"[PAIRING] Error saving active pairing codes: {e}")

active_pairing_codes: Dict[str, Dict[str, Any]] = load_active_pairing_codes()
pairing_code_rate_limit: Dict[str, List[float]] = {}  # ip -> list of timestamps

class PinRegistrationState:
    UNPROVISIONED = "UNPROVISIONED"
    PROVISIONING = "PROVISIONING"
    WIFI_CONNECTED = "WIFI_CONNECTED"
    REGISTERING = "REGISTERING"
    AUTHENTICATING = "AUTHENTICATING"
    PAIRED = "PAIRED"
    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    PROVISIONING_FAILED = "PROVISIONING_FAILED"

    # Compatibility aliases
    UNREGISTERED = "UNREGISTERED"
    PENDING = "PENDING"

PENDING_REGISTRATION_TIMEOUT = 180.0  # seconds (3 minutes)
pending_registrations: Dict[str, Dict[str, Any]] = {}  # in-memory pending registrations awaiting WS authentication
pin_registration_lock = asyncio.Lock()

def cleanup_expired_pending_registrations():
    now = time.time()
    expired = [k for k, v in list(pending_registrations.items()) if now > v.get("expires_at", 0)]
    for k in expired:
        print(f"[PAIRING] Pending registration for '{k}' expired after {int(PENDING_REGISTRATION_TIMEOUT)}s without WebSocket authentication.")
        pending_registrations.pop(k, None)

def get_device_registration_state(device_id: str) -> str:
    clean_id = device_id.strip().upper()
    if clean_id in registered_devices and registered_devices[clean_id].get("paired", False):
        if any(d_id == clean_id for d_id in active_pins.values()):
            return PinRegistrationState.PAIRED
        return PinRegistrationState.OFFLINE
    cleanup_expired_pending_registrations()
    if clean_id in pending_registrations:
        return PinRegistrationState.PENDING
    creds = load_device_credentials()
    if clean_id in creds and not creds[clean_id].get("revoked"):
        return PinRegistrationState.OFFLINE
    return PinRegistrationState.UNREGISTERED

def load_device_credentials() -> Dict[str, Any]:
    if os.path.exists(DEVICE_CREDENTIALS_FILE):
        try:
            with open(DEVICE_CREDENTIALS_FILE, "r", encoding="utf-8") as f:
                result = json.load(f)
                if not isinstance(result, dict) or any(not isinstance(v, dict) for v in result.values()):
                    raise ValueError("Invalid registry format")
                return result
        except (OSError, ValueError) as e:
            raise RuntimeError("SecureLink's device registry could not be read") from e
    return {}

def save_device_credentials(creds: Dict[str, Any]):
    write_registry(DEVICE_CREDENTIALS_FILE, creds)

def save_device_credential(device_id: str, entry: dict):
    with credential_lock:
        creds = load_device_credentials()
        creds[device_id] = entry
        save_device_credentials(creds)

def require_desktop_pairing_admin(request: Request):
    expected = os.environ.get("SECURELINK_SHUTDOWN_TOKEN", "")
    presented = request.headers.get("x-securelink-desktop-token", "")
    if (not request.client or request.client.host not in {"127.0.0.1", "::1"}
        or not expected or not secrets.compare_digest(expected, presented)):
        raise HTTPException(status_code=403, detail="Open SecureLink using the desktop app it manages to change enrollment")

def hash_device_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

def verify_device_token(device_id: str, token: str) -> bool:
    if not device_id or not token:
        return False
    creds = load_device_credentials()
    dev_entry = creds.get(device_id)
    if not dev_entry or dev_entry.get("revoked"):
        return False
    expected_hash = dev_entry.get("token_hash", "")
    actual_hash = hash_device_token(token)
    return bool(expected_hash) and secrets.compare_digest(expected_hash, actual_hash)


def diagnose_device_token_failure(device_id: str, token: str) -> str:
    if not device_id:
        return "MISSING_DEVICE_ID"
    if not token:
        return "MISSING_TOKEN"
    creds = load_device_credentials()
    dev_entry = creds.get(device_id)
    if not dev_entry:
        return "UNREGISTERED_DEVICE"
    expected_hash = dev_entry.get("token_hash", "")
    if not expected_hash:
        return "EMPTY_STORED_HASH"
    actual_hash = hash_device_token(token)
    if secrets.compare_digest(expected_hash, actual_hash):
        return "OK"
    return "TOKEN_MISMATCH"

def init_registered_devices_from_credentials():
    creds = load_device_credentials()
    for dev_id, info in creds.items():
        if not info.get("revoked") and dev_id not in registered_devices:
            registered_devices[dev_id] = {
                "id": dev_id,
                "online": False,
                "battery": -1,
                "state": "OFFLINE",
                "network": "Campus Wi-Fi",
                "lastSeen": info.get("registered_at", "Registered"),
                "cpuMhz": 160,
                "rssi": -70,
                "estRuntime": "--",
                "paired": True,
            }


# --- CLOUDFLARE QUICK TUNNEL, MOBILE PAIRING & SQLITE INCIDENT STORE ---
TUNNEL_CONFIG_FILE = os.path.join(BASE_DIR, "tunnel_config.json")
INCIDENTS_DB_FILE = os.getenv("SECURELINK_INCIDENTS_DB") or os.path.join(BASE_DIR, "incidents.db")
incident_store = IncidentStore(INCIDENTS_DB_FILE)
archive_inbox = ArchiveInbox(Path(INCIDENTS_DB_FILE).with_name("offline_archive.db"))
current_cloud_tunnel_url: Optional[str] = None
active_mobile_clients: Dict[WebSocket, dict] = {}
relayed_audio_accumulators: Dict[str, bytearray] = {}
recent_incidents: collections.deque = collections.deque(maxlen=50)
recent_uncertain_reviews: collections.deque = collections.deque(maxlen=50)
authorized_review_audio: Dict[str, Dict[str, Any]] = {}


def _hydrate_recent_incidents_from_store() -> None:
    """Load persisted incidents & pending uncertain reviews into in-memory caches."""
    try:
        persisted = incident_store.list_incidents(limit=50, newest_first=False)
        recent_incidents.clear()
        recent_incidents.extend(persisted)

        uncertain = incident_store.list_incidents(limit=50, uncertain_only=True, newest_first=False)
        recent_uncertain_reviews.clear()
        recent_uncertain_reviews.extend(uncertain)
    except Exception as exc:
        print(f"[STORE-WARN] Could not hydrate recent incidents from SQLite: {exc}")


class TrainerLexiconCache:
    """In-memory Word Selector Trainer vocabulary cache synced to IncidentStore."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._store_id: Optional[int] = None
        self._entries: List[Dict[str, Any]] = []
        self._hotwords: List[str] = []
        self._flagged_patterns: List[Tuple[re.Pattern, Dict[str, Any]]] = []

    def _reload_locked(self) -> None:
        store = incident_store
        self._store_id = id(store)
        try:
            raw_entries = store.list_training_vocabulary(limit=100)
        except Exception:
            raw_entries = []
        entries = list(raw_entries) if isinstance(raw_entries, list) else []
        self._entries = entries
        self._hotwords = [str(e["term"]) for e in entries[:25] if isinstance(e, dict) and e.get("term")]
        compiled: List[Tuple[re.Pattern, Dict[str, Any]]] = []
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("flagged", True) is False:
                continue
            term = str(entry.get("term") or "").strip()
            if not term:
                continue
            pat = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)
            compiled.append((pat, entry))
        self._flagged_patterns = compiled

    def _ensure_synced_locked(self) -> None:
        if self._store_id != id(incident_store):
            self._reload_locked()

    def refresh(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._reload_locked()
            return [dict(e) for e in self._entries]

    def get_entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._ensure_synced_locked()
            return [dict(e) for e in self._entries]

    def get_flagged_entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            self._ensure_synced_locked()
            return [dict(e) for e in self._entries if isinstance(e, dict) and e.get("flagged", True) is not False]

    def get_hotwords(self, limit: int = 25) -> List[str]:
        with self._lock:
            self._ensure_synced_locked()
            return list(self._hotwords[:max(1, int(limit))])

    def match_transcript(
        self,
        transcript: str,
        normalized_transcript: str = "",
    ) -> List[Dict[str, Any]]:
        with self._lock:
            self._ensure_synced_locked()
            if not self._flagged_patterns:
                return []
            candidates = [t for t in (transcript, normalized_transcript) if t]
            if not candidates:
                return []
            matched: List[Dict[str, Any]] = []
            seen = set()
            for pat, entry in self._flagged_patterns:
                term_key = str(entry.get("term") or "").casefold()
                if not term_key or term_key in seen:
                    continue
                if any(pat.search(text) for text in candidates):
                    seen.add(term_key)
                    matched.append(dict(entry))
            return matched


_hydrate_recent_incidents_from_store()
trainer_lexicon = TrainerLexiconCache()
trainer_lexicon.refresh()


async def _drain_offline_archive():
    """Only the hub processes received clips, even after the sender is gone."""
    while True:
        try:
            clip = await asyncio.to_thread(archive_inbox.next_pending)
            if clip is None:
                await asyncio.sleep(1)
                continue
            try:
                old_incident = await asyncio.to_thread(incident_store.get_incident, clip.incident_id)
                if old_incident is None:
                    if is_pin_muted(clip.device_id) or not (has_whisper and whisper_model is not None):
                        await asyncio.to_thread(archive_inbox.defer, clip.key)
                        continue
                    await handle_completed_audio(
                        clip.device_id, clip.pcm,
                        source="ESP32_ARCHIVE", archive_incident_id=clip.incident_id,
                    )
                await asyncio.to_thread(archive_inbox.complete, clip.key)
            except Exception as err:
                print(f"[ARCHIVE-WARN] Offline processing will retry: {type(err).__name__}")
                await asyncio.to_thread(archive_inbox.defer, clip.key)
        except Exception as err:
            print(f"[ARCHIVE-WARN] Offline inbox unavailable: {type(err).__name__}")
            await asyncio.sleep(5)


def _generate_incident_id() -> str:
    candidate = f"EVT-{int(time.time() * 1000) % 1000000:06d}"
    if incident_store.get_incident(candidate) is not None:
        return f"{candidate}-{secrets.token_hex(2).upper()}"
    return candidate


def _normalize_transcript_for_analysis(text: str) -> str:
    """Non-destructive normalization preserving original transcript separately for analysis."""
    if not text:
        return ""
    cleaned = text.lower().strip()
    cleaned = re.sub(r"[^a-z0-9ñ'\s-]", " ", cleaned)
    cleaned = cleaned.replace("-", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _register_authorized_review_audio(incident_id: str, wav_filename: str, device_id: str) -> str:
    """Register a short-lived SHA-256-verified bearer token for uncertain review audio access."""
    token = secrets.token_urlsafe(24)
    authorized_review_audio[incident_id] = {
        "token_hash": hashlib.sha256(token.encode("utf-8")).hexdigest(),
        "wav_filename": os.path.basename(wav_filename),
        "device_id": device_id,
        "created_at": time.time(),
    }
    while len(authorized_review_audio) > 200:
        oldest_key = next(iter(authorized_review_audio))
        authorized_review_audio.pop(oldest_key, None)
    return token

# --- USB SERIAL DEVICE MANAGER (DIRECT HARDWARE PIPELINE) ---
from usb_manager import USBDeviceManager, HEARTBEAT_TIMEOUT_SEC

logger = logging.getLogger("securelink")
fastapi_event_loop: Optional[asyncio.AbstractEventLoop] = None

def _on_usb_device_update(dev_dict: dict):
    dev_id = dev_dict.get("id")
    if dev_id:
        clean_id = str(dev_id).strip().upper()
        prev_online = bool(registered_devices.get(clean_id, {}).get("online", False))
        muted = bool(pin_muted_states.get(clean_id) or dev_dict.get("state") == "MIC MUTED")
        dev_dict["muted"] = muted
        if dev_dict.get("online") and muted:
            dev_dict["state"] = "MIC MUTED"
        if clean_id in pin_active_sockets and clean_id in registered_devices:
            dev_dict = recalculate_pin_connection_state(clean_id)
        else:
            registered_devices[clean_id] = dev_dict
        if not prev_online and dev_dict.get("online") and pin_muted_states.get(clean_id):
            try:
                usb_mgr.send_mute_command(True, device_id=clean_id)
            except Exception as mute_err:
                logger.warning(f"[USB] Failed to re-apply SL:MUTE on reconnect for {clean_id}: {mute_err}")
        global fastapi_event_loop
        if fastapi_event_loop and fastapi_event_loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(
                    broadcast_to_clients({"event_type": "device_update", "device": dev_dict}),
                    fastapi_event_loop
                )
            except Exception as e:
                logger.error(f"[USB] Error scheduling device_update broadcast: {e}", exc_info=True)
        else:
            logger.debug("[USB] Event loop not active; stored device_update in registered_devices")

def _on_usb_audio_complete(device_id: str, pcm_bytes: bytes):
    if is_pin_muted(device_id):
        logger.info(f"[USB-MUTE] Ignoring completed USB audio from muted pin '{device_id}' ({len(pcm_bytes)} bytes).")
        return
    global fastapi_event_loop
    if fastapi_event_loop and fastapi_event_loop.is_running():
        try:
            asyncio.run_coroutine_threadsafe(
                handle_completed_audio(device_id, pcm_bytes, websocket=None, source="USB"),
                fastapi_event_loop
            )
        except Exception as e:
            logger.error(f"[USB] Error scheduling handle_completed_audio: {e}", exc_info=True)
    else:
        logger.error("[USB] Cannot dispatch completed audio: FastAPI main event loop is not running")


async def handle_received_snapshot(
    device_id: str, jpeg_bytes: bytes, source: str = "USB", relayed_by: Optional[str] = None,
) -> Optional[dict]:
    """Save an incoming JPEG snapshot, link it to the latest DANGER incident, and broadcast snapshot_ready."""
    if not jpeg_bytes.startswith(b"\xff\xd8"):
        return None

    device_id = device_id.strip().upper()
    os.makedirs(SNAPSHOTS_RECORDINGS_DIR, exist_ok=True)
    safe_device_id = re.sub(r"[^A-Z0-9_-]", "_", device_id)[:60]
    snap_id = f"snap_{safe_device_id}_{time.time_ns()}.jpg"
    snap_path = os.path.join(SNAPSHOTS_RECORDINGS_DIR, snap_id)
    with open(snap_path, "wb") as snap_file:
        snap_file.write(jpeg_bytes)
    print(f"[CAM] DANGER Snapshot saved to {snap_path} ({len(jpeg_bytes)} bytes)")

    latest_incident_id = registered_devices.get(device_id, {}).get("latest_incident_id", "")
    if not latest_incident_id:
        for inc in reversed(recent_incidents):
            if inc.get("source") != "ESP32_ARCHIVE" and str(inc.get("device_id", "")).strip().upper() == device_id and inc.get("level") == "DANGER":
                latest_incident_id = inc.get("incident_id") or inc.get("id") or ""
                if latest_incident_id:
                    break
    if not latest_incident_id:
        for inc in reversed(recent_incidents):
            if inc.get("source") != "ESP32_ARCHIVE" and str(inc.get("device_id", "")).strip().upper() == device_id:
                latest_incident_id = inc.get("incident_id") or inc.get("id") or ""
                if latest_incident_id:
                    break
    if not latest_incident_id:
        try:
            persisted_recent = incident_store.list_incidents(limit=20, newest_first=True)
            for inc in persisted_recent:
                if inc.get("source") != "ESP32_ARCHIVE" and str(inc.get("device_id", "")).strip().upper() == device_id and inc.get("level") == "DANGER":
                    latest_incident_id = inc.get("incident_id") or inc.get("id") or ""
                    if latest_incident_id:
                        break
            if not latest_incident_id:
                for inc in persisted_recent:
                    if inc.get("source") != "ESP32_ARCHIVE" and str(inc.get("device_id", "")).strip().upper() == device_id:
                        latest_incident_id = inc.get("incident_id") or inc.get("id") or ""
                        if latest_incident_id:
                            break
        except Exception as store_lookup_err:
            print(f"[CAM-WARN] Could not query SQLite for latest incident: {store_lookup_err}")

    primary_ip = get_primary_ip()
    active_tunnel = get_active_tunnel_url()
    base_url = active_tunnel if active_tunnel else f"http://{primary_ip}:8080"
    snapshot_url = f"{base_url}/recordings/snapshots/{snap_id}"
    local_url = f"http://127.0.0.1:8080/recordings/snapshots/{snap_id}"
    lan_url = f"http://{primary_ip}:8080/recordings/snapshots/{snap_id}"

    if latest_incident_id:
        for inc in recent_incidents:
            if (inc.get("incident_id") or inc.get("id")) == latest_incident_id:
                inc["snapshot_file"] = snap_id
                inc["snapshot_url"] = snapshot_url
                inc["local_snapshot_url"] = local_url
                inc["lan_snapshot_url"] = lan_url
                break
        try:
            incident_store.update_snapshot(
                latest_incident_id,
                snapshot_file=snap_id,
                snapshot_url=snapshot_url,
                local_url=local_url,
                lan_url=lan_url,
            )
        except Exception as store_err:
            print(f"[CAM-WARN] Could not persist snapshot to SQLite for {latest_incident_id}: {store_err}")

    payload = {
        "event_type": "snapshot_ready",
        "device_id": device_id,
        "incident_id": latest_incident_id,
        "snapshot_file": snap_id,
        "snapshot_url": snapshot_url,
        "local_url": local_url,
        "lan_url": lan_url,
        "source": source,
        "timestamp": datetime.now().strftime("%H:%M:%S"),
    }
    if relayed_by is not None:
        payload["relayed_by"] = relayed_by
    await broadcast_to_ui(payload)
    print(f"[CAM] Successfully broadcast snapshot_ready to UI/Mobile: {snapshot_url} (local: {local_url})")
    return payload


def _on_usb_snapshot_received(device_id: str, jpeg_bytes: bytes):
    global fastapi_event_loop
    if fastapi_event_loop and fastapi_event_loop.is_running():
        try:
            asyncio.run_coroutine_threadsafe(
                handle_received_snapshot(device_id, jpeg_bytes, source="USB"),
                fastapi_event_loop
            )
        except Exception as e:
            logger.error(f"[USB] Error scheduling handle_received_snapshot: {e}", exc_info=True)
    else:
        logger.error("[USB] Cannot dispatch snapshot: FastAPI main event loop is not running")


def _enroll_usb_credential(device_id: str, mac: str, fw: str) -> tuple:
    normalized = re.sub(r"[:-]", "", mac).upper()
    if not re.fullmatch(r"PIN-[A-Z0-9]{1,24}", device_id) or not re.fullmatch(r"[0-9A-F]{12}", normalized):
        return False, "INVALID_PIN_IDENTITY"
    with credential_lock:
        creds = load_device_credentials()
        existing = creds.get(device_id)
        if existing and not existing.get("revoked"):
            return _verify_usb_credential(device_id, mac)
        if existing and re.sub(r"[:-]", "", existing.get("mac") or "").upper() not in ("", normalized):
            return False, "MAC_MISMATCH"
        creds[device_id] = {
            "registered_at": datetime.now().isoformat(timespec="seconds"),
            "fw_version": fw[:24],
            "mac": mac.upper(),
            "enrolled_via": "usb",
        }
        save_device_credentials(creds)
    return True, None


def _verify_usb_credential(device_id: str, mac: Optional[str] = None) -> tuple:
    creds = load_device_credentials()
    if device_id not in creds:
        err = f"Device ID '{device_id}' not found in device_credentials.json"
        logger.warning(f"[USB-AUTH] {err}. Denying USB connection.")
        return False, "UNREGISTERED_DEVICE"
    dev_entry = creds[device_id]
    cred_mac = (dev_entry.get("mac") or "").strip().upper()
    if dev_entry.get("revoked"):
        return False, "REVOKED"
    if cred_mac and not mac:
        return False, "MISSING_MAC"
    if cred_mac and mac:
        clean_cred_mac = cred_mac.replace(":", "").replace("-", "")
        clean_mac = mac.strip().upper().replace(":", "").replace("-", "")
        if clean_cred_mac != clean_mac:
            err = f"Device ID '{device_id}' MAC mismatch: expected '{cred_mac}', received '{mac}'"
            logger.warning(f"[USB-AUTH] {err}. Denying USB connection.")
            return False, "MAC_MISMATCH"
    logger.info(f"[USB-AUTH] Device ID '{device_id}' authorized via matching credential record.")
    return True, None

usb_mgr = USBDeviceManager(
    on_device_update=_on_usb_device_update,
    on_audio_complete=_on_usb_audio_complete,
    verify_credential_fn=_verify_usb_credential,
    enroll_credential_fn=_enroll_usb_credential,
    on_snapshot_received=_on_usb_snapshot_received,
)

usb_mgr.on_mute_ack = _on_usb_mute_ack

AUDIO_STREAM_CONFIG_FILE = "audio_stream_config.json"
VALID_MAX_STREAM_DURATIONS = (0, 5, 6, 7, 8, 9, 10, 11, 12)


def load_audio_stream_config() -> int:
    if os.path.exists(AUDIO_STREAM_CONFIG_FILE):
        try:
            with open(AUDIO_STREAM_CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            val = int(data.get("max_stream_duration_sec", 0))
            if val in VALID_MAX_STREAM_DURATIONS:
                return val
        except Exception as e:
            print(f"[CFG] Could not load {AUDIO_STREAM_CONFIG_FILE}: {e}")
    return 0


def save_audio_stream_config(seconds: int) -> None:
    try:
        with open(AUDIO_STREAM_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({"max_stream_duration_sec": int(seconds)}, f, indent=2)
    except Exception as e:
        print(f"[CFG] Could not save {AUDIO_STREAM_CONFIG_FILE}: {e}")


max_stream_duration_sec: int = load_audio_stream_config()
usb_mgr.set_max_stream_duration(max_stream_duration_sec)

# --- PIN CONNECTION STATE & BLE RELAY TRACKING ---
BLE_RELAY_TIMEOUT_SEC = 15.0
active_ble_relays: Dict[str, Dict[str, dict]] = {}  # pin_id -> {mobile_id: {timestamp, rssi, battery, battery_mv, last_seen_str}}
telemetry_diagnostic_counters = {
    "ble_relay_presence_received": 0,
    "ble_relay_disconnect_received": 0,
    "direct_pings_received": 0,
    "device_updates_broadcast": 0,
    "pin_ble_relayed_broadcast": 0,
}

def recalculate_pin_connection_state(pin_id: str, now_ts: Optional[float] = None) -> dict:
    """
    Centralized, authoritative connection state machine.
    USB Direct takes supreme priority, followed by Direct WebSocket, then BLE Relay.
    """
    if now_ts is None:
        now_ts = time.time()
    pin_id = pin_id.strip().upper()
    if pin_id not in registered_devices:
        creds = load_device_credentials()
        if pin_id in creds and not creds[pin_id].get("revoked"):
            registered_devices[pin_id] = {
                "id": pin_id,
                "online": False,
                "direct_online": False,
                "relay_online": False,
                "battery": -1,
                "batteryMv": -1,
                "battery_valid": False,
                "battery_status": "UNAVAILABLE",
                "state": "OFFLINE",
                "network": "USB Serial",
                "lastSeen": creds[pin_id].get("registered_at", "Registered"),
                "cpuMhz": 160,
                "rssi": -70,
                "estRuntime": "--",
                "paired": True,
            }
        else:
            return {
                "id": pin_id,
                "online": False,
                "direct_online": False,
                "relay_online": False,
                "state": "UNREGISTERED",
                "battery": -1,
                "batteryMv": -1,
                "battery_valid": False,
                "battery_status": "UNAVAILABLE",
                "estRuntime": "--",
                "paired": False,
            }

    dev = registered_devices[pin_id]

    # 0. Supreme Priority: Active Authenticated USB Connection
    usb_online = (
        usb_mgr.serial_port_open
        and usb_mgr.is_authenticated
        and (usb_mgr.device_id == pin_id)
        and (now_ts - usb_mgr.last_heartbeat_ts <= HEARTBEAT_TIMEOUT_SEC)
    )
    wifi_online = (pin_id in pin_active_sockets) or any(d_id == pin_id for d_id in active_pins.values())
    dev["usb_connected"] = usb_online
    dev["hub_authenticated"] = wifi_online
    if usb_online and not wifi_online:
        dev["online"] = True
        dev["direct_online"] = True
        dev["connection_source"] = "USB"
        dev["port"] = usb_mgr.current_port_name
        dev["battery"] = usb_mgr.battery
        dev["batteryMv"] = usb_mgr.battery_mv
        dev["battery_valid"] = usb_mgr.battery_valid
        dev["battery_status"] = usb_mgr.battery_status
        dev["vad_armed"] = usb_mgr.is_vad_armed
        dev["speech_detected"] = usb_mgr.speech_detected
        dev["mic_initialized"] = usb_mgr.mic_initialized
        dev["vad_initialized"] = usb_mgr.vad_initialized
        dev["audio_frames_received"] = usb_mgr.audio_frames_received
        dev["audio_chunks_received"] = usb_mgr.audio_chunks_received
        dev["vad_status_reason"] = usb_mgr.vad_status_reason
        dev["estRuntime"] = "Unknown"
        if usb_mgr.audio_streaming:
            dev["state"] = "STREAMING AUDIO (USB)"
        elif dev.get("state") in ("OFFLINE", None, "STANDBY"):
            dev["state"] = usb_mgr.vad_state or "VAD ARMED"
        muted = is_pin_muted(pin_id)
        dev["muted"] = muted
        if dev.get("online"):
            if muted:
                dev["state"] = "MIC MUTED"
            elif dev.get("state") == "MIC MUTED":
                dev["state"] = "VAD ARMED"
        return dev

    # 1. Direct WebSocket presence
    direct_online = wifi_online

    # 2. Prune and check active BLE relays
    pin_relays = active_ble_relays.setdefault(pin_id, {})
    expired_mobiles = [mid for mid, rinfo in pin_relays.items() if (now_ts - rinfo.get("timestamp", 0)) > BLE_RELAY_TIMEOUT_SEC]
    for mid in expired_mobiles:
        pin_relays.pop(mid, None)

    relay_online = len(pin_relays) > 0

    dev["direct_online"] = direct_online
    dev["relay_online"] = relay_online

    if direct_online:
        dev["online"] = True
        dev["connection_source"] = "ESP32_DIRECT"
        dev["ble_proximity"] = relay_online
        if relay_online:
            latest_mid = max(pin_relays.keys(), key=lambda m: pin_relays[m].get("timestamp", 0))
            dev["relayed_by"] = latest_mid
        if dev.get("state") in ("OFFLINE", None):
            dev["state"] = "VAD ARMED"
    elif relay_online:
        dev["online"] = True
        dev["connection_source"] = "MOBILE_BLE_RELAY"
        dev["ble_proximity"] = True
        latest_mid = max(pin_relays.keys(), key=lambda m: pin_relays[m].get("timestamp", 0))
        latest_relay = pin_relays[latest_mid]
        dev["relayed_by"] = latest_mid
        dev["last_ble_seen"] = latest_relay.get("last_seen_str", datetime.now().strftime("%H:%M:%S"))
        if dev.get("state") in ("OFFLINE", None):
            dev["state"] = "STANDBY"
        # Reflect telemetry from latest relay
        if "battery" in latest_relay and latest_relay["battery"] is not None:
            raw_b = int(latest_relay["battery"])
            if raw_b >= 0:
                dev["battery"] = max(0, min(100, raw_b))
                dev["estRuntime"] = "Unknown"
            else:
                dev["battery"] = -1
                dev["estRuntime"] = "--"
        if "battery_mv" in latest_relay and latest_relay["battery_mv"] is not None:
            raw_mv = int(latest_relay["battery_mv"])
            dev["batteryMv"] = raw_mv if raw_mv >= 2500 else -1
        if "rssi" in latest_relay and latest_relay["rssi"] is not None:
            dev["rssi"] = int(latest_relay["rssi"])
    else:
        dev["online"] = False
        dev["connection_source"] = None
        dev["ble_proximity"] = False
        dev["relayed_by"] = None
        if dev.get("state") not in ("OFFLINE", "UNREGISTERED"):
            dev["state"] = "OFFLINE"

    muted = is_pin_muted(pin_id)
    dev["muted"] = muted
    if dev.get("online"):
        if muted:
            dev["state"] = "MIC MUTED"
        elif dev.get("state") == "MIC MUTED":
            dev["state"] = "VAD ARMED"

    return dev

async def _on_tunnel_url_changed(new_url: Optional[str]):
    global current_cloud_tunnel_url
    current_cloud_tunnel_url = new_url
    await broadcast_to_clients({
        "event_type": "cloud_tunnel_update",
        "cloud_tunnel_url": new_url
    })

tunnel_mgr = CloudflareTunnelManager(port=8080, on_url_change=_on_tunnel_url_changed)
mobile_pairing_mgr = MobilePairingManager(cs_id="CS-CAMPUS-01", cs_name="SecureLink Campus Central System")

def get_active_tunnel_url() -> Optional[str]:
    return tunnel_mgr.active_url or current_cloud_tunnel_url

# In USB-only mode, Cloudflare Tunnel auto-start is disabled
# to ensure local USB connectivity remains the exclusive transport.
# if os.path.exists(TUNNEL_CONFIG_FILE):
#     try:
#         with open(TUNNEL_CONFIG_FILE, "r", encoding="utf-8") as f:
#             cfg = json.load(f)
#             t_url = cfg.get("cloud_tunnel_url")
#             if t_url:
#                 current_cloud_tunnel_url = t_url
#                 tunnel_mgr.active_url = t_url
#                 tunnel_mgr.state = TunnelState.CONNECTED
#                 print(f"[TUNNEL] Loaded active Cloudflare Tunnel: {current_cloud_tunnel_url}")
#     except Exception:
#         pass

async def broadcast_to_clients(payload: dict):
    ev_type = payload.get("event_type")
    if ev_type == "device_update":
        telemetry_diagnostic_counters["device_updates_broadcast"] += 1
    elif ev_type == "pin_ble_relayed":
        telemetry_diagnostic_counters["pin_ble_relayed_broadcast"] += 1

    message = json.dumps(payload)
    # 1. UI Clients (Desktop Dashboard)
    dead_ui = set()
    for client in list(ui_clients):
        try:
            await client.send_text(message)
        except Exception:
            dead_ui.add(client)
    ui_clients.difference_update(dead_ui)

    # 2. Mobile Companion Clients (/mobile)
    dead_mobile = set()
    for mclient, minfo in list(active_mobile_clients.items()):
        try:
            await mclient.send_text(message)
        except Exception:
            dead_mobile.add(mclient)
    for dm in dead_mobile:
        active_mobile_clients.pop(dm, None)

# Alias for backwards compatibility
broadcast_to_ui = broadcast_to_clients

@app.get("/health")
@app.get("/")
async def health_check():
    return {
        "status": "online",
        "app": "SecureLink AI Server",
        "whisper": has_whisper,
        "classifier": bert_model is not None,
        "cloud_tunnel_url": get_active_tunnel_url(),
        "tunnel_state": tunnel_mgr.state,
        "gemini_health": gemini_verifier.get_health(),
    }


@app.post("/api/system/shutdown")
async def request_clean_shutdown(request: Request):
    """Token-gated localhost shutdown hook used by the desktop supervisor."""
    expected_token = os.environ.get("SECURELINK_SHUTDOWN_TOKEN", "")
    provided_token = request.headers.get("x-shutdown-token", "")
    if not expected_token or not secrets.compare_digest(provided_token, expected_token):
        raise HTTPException(status_code=403, detail="Shutdown endpoint disabled or unauthorized")
    if uvicorn_server is not None:
        uvicorn_server.should_exit = True
    return {"status": "shutting_down"}


@app.get("/api/review/audio/{incident_id}")
async def get_authorized_review_audio(
    incident_id: str,
    request: Request,
    token: Optional[str] = None,
):
    """Serve uncertain review audio only when presented with a valid per-incident token."""
    provided = token
    auth_header = request.headers.get("authorization") or ""
    if not provided and auth_header.lower().startswith("bearer "):
        provided = auth_header[7:].strip()

    entry = authorized_review_audio.get(incident_id)
    if not entry:
        try:
            entry = incident_store.get_authorized_audio_record(incident_id)
        except Exception:
            entry = None
    if not entry or not provided:
        raise HTTPException(status_code=401, detail="Unauthorized review audio access")

    provided_hash = hashlib.sha256(provided.encode("utf-8")).hexdigest()
    if not secrets.compare_digest(provided_hash, entry.get("token_hash", "")):
        raise HTTPException(status_code=401, detail="Unauthorized review audio access")

    path = evidence_file(UNCERTAIN_REVIEW_AUDIO_DIR, entry["wav_filename"], ".wav")
    return media_response(await asyncio.to_thread(masked_wav, path), "audio/wav", request)


@app.api_route("/recordings/audio/{filename}", methods=["GET", "HEAD"])
async def get_masked_audio(filename: str, request: Request):
    path = evidence_file(AUDIO_RECORDINGS_DIR, filename, ".wav")
    return media_response(await asyncio.to_thread(masked_wav, path), "audio/wav", request)


@app.api_route("/recordings/snapshots/{filename}", methods=["GET", "HEAD"])
async def get_masked_snapshot(filename: str, request: Request):
    evidence_file(SNAPSHOTS_RECORDINGS_DIR, filename, ".jpg")
    return media_response(MASKED_SNAPSHOT, "image/jpeg", request)


def investigation_evidence(incident_id: str, kind: str, reference: object) -> tuple[Path, str, str]:
    if not isinstance(reference, str) or not re.fullmatch(r"[A-Za-z0-9_-]{3,80}", reference):
        raise HTTPException(400, "Enter an investigation reference using letters, numbers, hyphens or underscores")
    incident = incident_store.get_incident(incident_id)
    if incident is None:
        raise HTTPException(404, "Incident not found")
    if kind == "audio":
        directory = UNCERTAIN_REVIEW_AUDIO_DIR if incident.get("audio_authorized") else AUDIO_RECORDINGS_DIR
        return evidence_file(directory, incident.get("audio_file") or "", ".wav"), "audio/wav", reference
    if kind == "snapshot":
        return evidence_file(
            SNAPSHOTS_RECORDINGS_DIR, incident.get("snapshot_file") or "", ".jpg"
        ), "image/jpeg", reference
    raise HTTPException(404, "Evidence type unavailable")


@app.post("/api/incidents/{incident_id}/original-evidence/{kind}")
async def get_original_evidence(incident_id: str, kind: str, request: Request, payload: dict):
    require_local_operator(request, authority=True)
    path, content_type, reference = investigation_evidence(incident_id, kind, payload.get("reference"))
    original = await asyncio.to_thread(read_evidence, path)
    incident_store.log_evidence_access(incident_id, kind, reference)
    return media_response(original, content_type, request)


@app.post("/api/incidents/{incident_id}/cloud-review")
async def review_incident_with_cloud(incident_id: str, request: Request, payload: dict):
    require_local_operator(request, authority=True)
    key = os.getenv("OPENAI_API_KEY", "")
    if os.getenv("SECURELINK_CLOUD_REVIEW") != "1" or not key:
        raise HTTPException(503, "Cloud review is disabled on this backend")
    if payload.get("approved_transfer") is not True:
        raise HTTPException(400, "Confirm the approved transfer of original audio")
    path, _, reference = investigation_evidence(incident_id, "audio", payload.get("reference"))
    original = await asyncio.to_thread(read_evidence, path)
    incident_store.log_evidence_access(incident_id, "cloud_review_requested", reference)
    try:
        result = await asyncio.wait_for(compare_incident(key, original), timeout=40)
    except (httpx.HTTPError, ValueError, AttributeError, TypeError, TimeoutError):
        raise HTTPException(502, "Cloud transcription unavailable. The local transcript is still available.") from None
    return Response(json.dumps(result, ensure_ascii=False), media_type="application/json", headers=NO_CACHE)


@app.get("/api/training-feedback")
async def list_training_feedback(request: Request):
    require_local_operator(request)
    items = trainer_lexicon.get_entries()
    return {"status": "success", "count": len(items), "items": items}


@app.post("/api/training-feedback")
async def add_training_feedback(request: Request, payload: dict):
    require_local_operator(request)
    incident_id = payload.get("incident_id")
    if incident_id is not None and (
        not isinstance(incident_id, str) or incident_store.get_incident(incident_id) is None
    ):
        raise HTTPException(404, "Incident not found")
    term_input, text_input, label = payload.get("term"), payload.get("text", ""), payload.get("label")
    category_input, notes_input = payload.get("category"), payload.get("notes")
    if not isinstance(term_input, str) or not isinstance(text_input, str) or payload.get("approved") is not True:
        raise HTTPException(400, "Confirm the wording is accurate and approved for training")
    term = " ".join(unicodedata.normalize("NFC", term_input).casefold().split())
    sample = " ".join(unicodedata.normalize("NFC", text_input).split())
    if not re.fullmatch(r"[^\W\d_]+(?:[-'’ ][^\W\d_]+)*", term) or len(term) > 48 or len(term.split()) > 4:
        raise HTTPException(400, "Enter one to four words, up to 48 characters")
    if label is not None and (type(label) is not int or label not in range(4)):
        raise HTTPException(400, "Label must be 0, 1, 2, or 3")
    if sample or label is not None:
        if sample:
            if type(label) is not int or label not in range(4) or not 3 <= len(sample.split()) or len(sample) > 320:
                raise HTTPException(400, "Enter a labeled sample of at least three words and at most 320 characters")
            if not re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", sample.casefold()):
                raise HTTPException(400, "Include the marked term in the sample")
        elif type(label) is not int or label not in range(4):
            raise HTTPException(400, "Label must be 0, 1, 2, or 3")
    try:
        incident_store.save_training_feedback(
            term,
            sample,
            label,
            category=category_input if isinstance(category_input, str) else None,
            notes=notes_input if isinstance(notes_input, str) else None,
        )
    except ValueError as err:
        raise HTTPException(409, str(err)) from None
    trainer_lexicon.refresh()
    return {
        "status": "saved",
        "term": term,
        "context_sample_added": bool(sample and label is not None),
        "hotword_count": len(trainer_lexicon.get_hotwords()),
    }


@app.put("/api/training-feedback/{term}")
async def update_training_feedback(term: str, request: Request, payload: dict):
    require_local_operator(request)
    normalized_term = " ".join(unicodedata.normalize("NFC", term).casefold().split())
    label = payload.get("label")
    if label is not None and (type(label) is not int or label not in range(4)):
        raise HTTPException(400, "Label must be 0, 1, 2, or 3")
    category = payload.get("category")
    notes = payload.get("notes")
    updated = incident_store.update_training_vocabulary(
        normalized_term,
        label=label,
        category=category if isinstance(category, str) else None,
        notes=notes if isinstance(notes, str) else None,
    )
    if not updated:
        raise HTTPException(404, "Training term not found")
    trainer_lexicon.refresh()
    return {"status": "updated", "term": normalized_term}


@app.delete("/api/training-feedback/{term}")
async def delete_training_feedback(term: str, request: Request):
    require_local_operator(request)
    normalized_term = " ".join(unicodedata.normalize("NFC", term).casefold().split())
    deleted = incident_store.delete_training_vocabulary(normalized_term)
    if not deleted:
        raise HTTPException(404, "Training term not found")
    trainer_lexicon.refresh()
    return {"status": "deleted", "term": normalized_term}


@app.get("/api/review/uncertain")
async def get_uncertain_reviews(limit: int = 50):
    """Return bounded queue of uncertain transcripts routed for human review."""
    try:
        items = incident_store.list_incidents(limit=limit, uncertain_only=True, newest_first=True)
    except Exception:
        items = list(recent_uncertain_reviews)
    if not items and recent_uncertain_reviews:
        items = list(recent_uncertain_reviews)
    return {
        "status": "success",
        "count": len(items),
        "items": items,
    }


@app.get("/api/incidents")
async def list_incidents_api(limit: int = 50, review_status: Optional[str] = None):
    """Return persisted incidents (newest first) with optional review_status filter."""
    if review_status:
        cleaned_status = review_status.strip().upper()
        if cleaned_status not in VALID_REVIEW_STATUSES and cleaned_status != "NONE":
            raise HTTPException(status_code=400, detail="Invalid review_status filter")
        review_status = cleaned_status
    items = incident_store.list_incidents(limit=limit, review_status=review_status, newest_first=True)
    return {
        "status": "success",
        "count": len(items),
        "incidents": items,
    }


@app.get("/api/incidents/{incident_id}")
async def get_incident_api(incident_id: str):
    """Fetch a single persisted incident by ID."""
    item = incident_store.get_incident(incident_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    return {
        "status": "success",
        "incident": item,
    }


@app.post("/api/incidents/{incident_id}/review")
async def update_incident_review_api(incident_id: str, payload: dict):
    """Allow an authorized adult reviewer to confirm, dismiss, or hold an incident for review."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="JSON object body required")
    raw_status = str(payload.get("review_status", "")).strip().upper()
    if raw_status not in VALID_REVIEW_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid review_status '{raw_status}'. Must be one of {VALID_REVIEW_STATUSES}.",
        )
    reviewer_notes = payload.get("reviewer_notes")
    reviewed_by = payload.get("reviewed_by")

    updated = incident_store.update_review(
        incident_id=incident_id,
        review_status=raw_status,
        reviewer_notes=reviewer_notes,
        reviewed_by=reviewed_by,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Incident not found")

    for idx, cached in enumerate(list(recent_incidents)):
        if isinstance(cached, dict) and cached.get("id") == incident_id:
            recent_incidents[idx] = updated
    for idx, cached in enumerate(list(recent_uncertain_reviews)):
        if isinstance(cached, dict) and cached.get("id") == incident_id:
            recent_uncertain_reviews[idx] = updated

    await broadcast_to_ui({"event_type": "incident_updated", "incident": updated})
    return {
        "status": "success",
        "incident": updated,
    }

@app.get("/api/cloud-tunnel")
async def get_cloud_tunnel():
    st = tunnel_mgr.get_status()
    # Ensure backwards compatibility for callers expecting cloud_tunnel_url string
    st["cloud_tunnel_url"] = st.get("cloud_tunnel_url") or current_cloud_tunnel_url
    return st

@app.post("/api/cloud-tunnel/start")
async def start_cloud_tunnel_api():
    """Starts the Cloudflare Quick Tunnel forwarding to port 8080."""
    res = await tunnel_mgr.start()
    return res

@app.post("/api/cloud-tunnel/stop")
async def stop_cloud_tunnel_api():
    """Cleanly terminates the Cloudflare Quick Tunnel."""
    res = await tunnel_mgr.stop()
    return res

@app.post("/api/cloud-tunnel")
async def set_cloud_tunnel(payload: dict):
    """Compatibility endpoint to manually register or notify the server of an active tunnel URL."""
    global current_cloud_tunnel_url
    url = payload.get("cloud_tunnel_url")
    if url:
        current_cloud_tunnel_url = str(url).strip()
        tunnel_mgr.active_url = current_cloud_tunnel_url
        tunnel_mgr.state = TunnelState.CONNECTED
        tunnel_mgr._save_config(current_cloud_tunnel_url)
        print(f"[TUNNEL] Cloudflare Tunnel URL updated: {current_cloud_tunnel_url}")
        await broadcast_to_clients({
            "event_type": "cloud_tunnel_update",
            "cloud_tunnel_url": current_cloud_tunnel_url
        })
    return {"status": "success", "cloud_tunnel_url": current_cloud_tunnel_url}

@app.get("/api/network-info")
async def get_network_info():
    import serial.tools.list_ports as lp
    ports = []
    try:
        for p in lp.comports():
            hw = (p.hwid or "").upper()
            desc = (p.description or "")
            is_esp = ("303A" in hw or "ESP" in desc.upper() or "CH340" in desc.upper() or "CP210" in desc.upper() or "SERIAL" in desc.upper())
            ports.append({
                "port": p.device,
                "description": desc,
                "hwid": hw,
                "is_esp": is_esp
            })
    except Exception as e:
        print(f"[SERIAL] Error enumerating ports: {e}")
    
    return {
        "server_ip": get_primary_ip(),
        "server_port": 8080,
        "serial_ports": ports,
        "active_pins": len(active_pins),
        "harmful_words_only": harmful_words_only,
    }

@app.get("/api/system/info")
async def get_system_info():
    """
    Returns diagnostic and version metadata for backend identity verification.
    Does not expose sensitive credentials, keys, or private files.
    """
    usb_routes = [
        route.path
        for route in app.routes
        if hasattr(route, "path") and route.path.startswith("/api/usb")
    ]
    return {
        "status": "success",
        "application": BACKEND_NAME,
        "backend_version": BACKEND_VERSION,
        "git_commit": GIT_COMMIT_SHA,
        "pid": os.getpid(),
        "executable": sys.executable,
        "project_dir": PROJECT_DIR,
        "server_port": 8080,
        "usb_endpoints_available": True,
        "usb_routes": sorted(list(set(usb_routes))),
        "gemini_health": gemini_verifier.get_health(),
    }

@app.get("/api/usb/status")
async def get_usb_status():
    return {"status": "success", "usb": usb_mgr.get_status()}

@app.get("/api/usb/ports")
async def get_usb_ports():
    return {"status": "success", "ports": usb_mgr.scan_ports()}

@app.post("/api/usb/connect")
async def connect_usb_port(payload: dict, request: Request):
    port = str(payload.get("port", "")).strip()
    if not port:
        return {"status": "error", "message": "No port provided"}
    enroll = payload.get("enroll") is True
    if enroll:
        require_desktop_pairing_admin(request)
        if not re.fullmatch(r"COM[1-9][0-9]{0,3}", port.upper()):
            raise HTTPException(status_code=400, detail="Select a valid Windows USB port")
    ok, msg = await asyncio.to_thread(usb_mgr.connect, port, enroll=enroll)
    if not ok:
        return {"status": "error", "message": msg, "port": port}
    return {"status": "success", "message": msg, "port": port}

@app.post("/api/usb/disconnect")
async def disconnect_usb_port():
    ok, msg = await asyncio.to_thread(usb_mgr.disconnect)
    return {"status": "success" if ok else "error", "message": msg}

@app.post("/api/usb/vad/disarm")
async def disarm_usb_vad(payload: Optional[dict] = None):
    reason = (payload or {}).get("reason", "User requested disarm from dashboard")
    ok = await asyncio.to_thread(usb_mgr.disarm_vad, reason)
    return {"status": "success" if ok else "error", "reason": reason}

@app.post("/api/usb/vad/arm")
async def arm_usb_vad():
    ok = await asyncio.to_thread(usb_mgr.arm_vad)
    return {"status": "success" if ok else "error", "armed": ok, "reason": usb_mgr.vad_status_reason}

@app.post("/api/usb/vad/recover")
async def recover_usb_vad():
    ok = await asyncio.to_thread(usb_mgr.recover_audio_vad)
    return {"status": "success" if ok else "error"}

@app.get("/api/devices")
async def get_devices():
    """Returns all currently registered and active smart pins on the network."""
    devices_list = []
    for dev_id in list(registered_devices.keys()):
        dev = recalculate_pin_connection_state(dev_id)
        devices_list.append(dict(dev))
    return {
        "status": "success",
        "devices": devices_list,
        "active_count": len([d for d in devices_list if d.get("online")]),
        "total_count": len(devices_list),
        "timestamp": datetime.now().strftime("%H:%M:%S")
    }

@app.post("/api/toggle-harmful-only")
async def toggle_harmful_only(payload: dict = None):
    global harmful_words_only
    payload = payload or {}
    if "enabled" in payload:
        harmful_words_only = bool(payload["enabled"])
    else:
        harmful_words_only = not harmful_words_only
    print(f"[FILTER] Harmful Words Only Mode toggled to: {harmful_words_only}")
    await broadcast_to_ui({
        "event_type": "harmful_only_update",
        "enabled": harmful_words_only
    })
    return {"status": "success", "harmful_words_only": harmful_words_only}

@app.get("/api/filter-mode")
async def get_filter_mode():
    return {"status": "success", "harmful_words_only": harmful_words_only}

@app.get("/api/denoise-settings")
async def get_denoise_settings():
    return {
        "status": "success",
        "enable_nsnet2": ENABLE_NSNET2,
        "strength": DENOISE_STRENGTH,
        "mingain_db": -18.0,
        "engine": "Microsoft NSNet2" if (ENABLE_NSNET2 and has_nsnet2) else "DSP-Only (DC + HPF + RMS Norm)",
        "description": "0.0 (off) to 1.0 (max). 0.60 protects vowels, nasal consonants ('ng','n','m') and pauses."
    }

@app.post("/api/denoise-settings")
async def set_denoise_settings(payload: dict):
    global DENOISE_STRENGTH
    if "strength" in payload:
        try:
            val = float(payload["strength"])
            DENOISE_STRENGTH = float(np.clip(val, 0.0, 1.0))
            print(f"[DENOISE] Noise reduction strength updated to: {DENOISE_STRENGTH:.2f}")
        except Exception as e:
            return {"status": "error", "message": str(e)}
    return {"status": "success", "strength": DENOISE_STRENGTH}


async def _apply_max_stream_duration_setting(seconds: int) -> int:
    global max_stream_duration_sec
    val = int(seconds)
    if val not in VALID_MAX_STREAM_DURATIONS:
        raise ValueError(
            f"Invalid max_stream_duration_sec={seconds!r}; must be one of {VALID_MAX_STREAM_DURATIONS}"
        )
    max_stream_duration_sec = val
    save_audio_stream_config(val)
    await asyncio.to_thread(usb_mgr.set_max_stream_duration, val)
    for pin_ws in list(active_pins.keys()):
        try:
            await pin_ws.send_text(f"CONFIG:MAX_STREAM:{val}")
        except Exception:
            pass
    await broadcast_to_ui({"event_type": "audio_stream_config", "max_stream_duration_sec": val})
    print(
        f"[CFG] Max audio stream duration updated to: "
        f"{'Default (No Limit)' if val == 0 else f'{val}s'}"
    )
    return val


@app.get("/api/audio-stream-config")
async def get_audio_stream_config():
    return {
        "status": "success",
        "max_stream_duration_sec": max_stream_duration_sec,
        "options": list(VALID_MAX_STREAM_DURATIONS),
    }


@app.post("/api/audio-stream-config")
async def set_audio_stream_config(payload: dict):
    raw_val = payload.get("max_stream_duration_sec") if isinstance(payload, dict) else None
    try:
        if raw_val is None or isinstance(raw_val, bool):
            raise ValueError("Missing 'max_stream_duration_sec'")
        val = await _apply_max_stream_duration_setting(int(raw_val))
        return {
            "status": "success",
            "max_stream_duration_sec": val,
            "options": list(VALID_MAX_STREAM_DURATIONS),
        }
    except (TypeError, ValueError) as e:
        return JSONResponse(status_code=400, content={"status": "error", "message": str(e)})

# =========================================================================
# CHECKPOINTS PERSISTENCE & FLEET WI-FI MANAGEMENT
# =========================================================================
CHECKPOINTS_FILE = "checkpoints.json"
pending_wifi_configs = {} # target ("ALL" or "PIN-001") -> dict

def load_checkpoints() -> list:
    if os.path.exists(CHECKPOINTS_FILE):
        try:
            with open(CHECKPOINTS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[CFG] Error reading {CHECKPOINTS_FILE}: {e}")
    
    server_ip = get_primary_ip()
    default_chks = [
        {
            "id": "chk_main",
            "name": "Main Campus / Admin Office",
            "ssid": "SLTYMTBLLS",
            "pass": "9945SUmaxx!",
            "server_ip": server_ip,
            "server_port": 8080,
            "is_default": True,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "last_deployed": None
        },
        {
            "id": "chk_library",
            "name": "Library & Study Hub",
            "ssid": "Campus-Library-Secure",
            "pass": "LibraryPass2026",
            "server_ip": server_ip,
            "server_port": 8080,
            "is_default": False,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "last_deployed": None
        },
        {
            "id": "chk_gate",
            "name": "Security Gate & Perimeter",
            "ssid": "Security-Gate-AP01",
            "pass": "SecureGate99!",
            "server_ip": server_ip,
            "server_port": 8080,
            "is_default": False,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "last_deployed": None
        }
    ]
    save_checkpoints(default_chks)
    return default_chks

def save_checkpoints(chks: list):
    try:
        with open(CHECKPOINTS_FILE, "w", encoding="utf-8") as f:
            json.dump(chks, f, indent=2)
    except Exception as e:
        print(f"[CFG] Error saving {CHECKPOINTS_FILE}: {e}")

@app.get("/api/checkpoints")
async def get_checkpoints_api():
    chks = load_checkpoints()
    return {
        "status": "success",
        "checkpoints": chks,
        "server_ip": get_primary_ip(),
        "server_port": 8080,
        "registered_pins": list(registered_devices.keys()),
        "active_pins": list(active_pins.values()),
        "pending_configs": pending_wifi_configs
    }

@app.post("/api/checkpoints")
async def save_checkpoint_api(payload: dict):
    chks = load_checkpoints()
    chk_id = payload.get("id") or f"chk_{int(time.time()*1000)}"
    name = str(payload.get("name", "Campus AP")).strip()
    ssid = str(payload.get("ssid", "")).strip()
    password = str(payload.get("pass", "")).strip()
    server_ip = str(payload.get("server_ip") or get_primary_ip()).strip()
    try:
        server_port = int(payload.get("server_port") or 8080)
    except (ValueError, TypeError):
        server_port = 8080
    is_default = bool(payload.get("is_default", False))

    if not ssid:
        return {"status": "error", "message": "Wi-Fi SSID cannot be empty."}

    if is_default:
        for c in chks:
            c["is_default"] = False

    updated = False
    for c in chks:
        if c.get("id") == chk_id:
            c["name"] = name
            c["ssid"] = ssid
            c["pass"] = password
            c["server_ip"] = server_ip
            c["server_port"] = server_port
            c["is_default"] = is_default
            updated = True
            break
    
    if not updated:
        chks.append({
            "id": chk_id,
            "name": name,
            "ssid": ssid,
            "pass": password,
            "server_ip": server_ip,
            "server_port": server_port,
            "is_default": is_default,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "last_deployed": None
        })

    save_checkpoints(chks)
    await broadcast_to_ui({"event_type": "checkpoints_updated", "checkpoints": chks})
    return {"status": "success", "checkpoints": chks}

@app.delete("/api/checkpoints/{chk_id}")
async def delete_checkpoint_api(chk_id: str):
    chks = load_checkpoints()
    chks = [c for c in chks if c.get("id") != chk_id]
    save_checkpoints(chks)
    await broadcast_to_ui({"event_type": "checkpoints_updated", "checkpoints": chks})
    return {"status": "success", "checkpoints": chks}

@app.post("/api/checkpoints/deploy")
async def deploy_checkpoint_api(payload: dict, request: Request = None):
    chks = load_checkpoints()
    chk_id = payload.get("checkpoint_id")
    target = payload.get("target", "ALL") # "ALL" or specific PIN id e.g. "PIN-001"
    method = payload.get("method", "wifi") # "wifi" or "usb"

    chk = next((c for c in chks if c.get("id") == chk_id), None)
    if chk:
        ssid = chk["ssid"]
        pwd = chk["pass"]
        srv_ip = chk.get("server_ip") or get_primary_ip()
        srv_port = int(chk.get("server_port") or 8080)
        chk_name = chk["name"]
        chk["last_deployed"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        save_checkpoints(chks)
    else:
        ssid = str(payload.get("ssid", "")).strip()
        pwd = str(payload.get("pass", "")).strip()
        srv_ip = str(payload.get("server_ip") or get_primary_ip()).strip()
        try:
            srv_port = int(payload.get("server_port") or 8080)
        except (ValueError, TypeError):
            srv_port = 8080
        chk_name = str(payload.get("name") or ssid)

    if not ssid:
        return {"status": "error", "message": "No valid Wi-Fi SSID provided for deployment."}

    if method == "usb":
        port = str(payload.get("com_port") or payload.get("port") or "").strip()
        if not port:
            return {"status": "error", "message": "USB COM port is required for USB deployment."}

        usb_pairing_code = None
        if (request is not None and usb_mgr.is_authenticated
                and usb_mgr.device_id and (usb_mgr.current_port_name or "").upper() == port.upper()):
            pin_id = usb_mgr.device_id
            credential = load_device_credentials().get(pin_id, {})
            if credential and not credential.get("token_hash") and not credential.get("revoked"):
                require_desktop_pairing_admin(request)
                usb_pairing_code = create_pin_pairing_code(pin_id)

        provision_cmd = json.dumps({
            "cmd": "provision",
            **({"pairing_code": usb_pairing_code} if usb_pairing_code else {}),
            "ssid": ssid,
            "password": pwd,
            "server": srv_ip,
            "port": srv_port,
        })

        # If USBDeviceManager already owns this COM port, send directly over its active handle
        # instead of opening a second serial.Serial() handle (which fails with Access is denied).
        if usb_mgr.serial_port_open and (usb_mgr.current_port_name or "").upper() == port.upper():
            print(f"\n[PROVISION-USB] Pushing checkpoint '{chk_name}' over active USB connection ({port})...")
            sent = await asyncio.to_thread(usb_mgr.send_line, provision_cmd)
            if sent:
                return {
                    "status": "success",
                    "message": f"Checkpoint '{chk_name}' pushed to {port} over active USB! Pin is connecting to '{ssid}'...",
                    "logs": ["Sent JSON provision payload via active USBDeviceManager handle."],
                }
            return {"status": "error", "message": f"Failed to write checkpoint '{chk_name}' to active USB port {port}."}

        import serial
        try:
            print(f"\n[PROVISION-USB] Flashing checkpoint '{chk_name}' to {port}...")
            ser = serial.Serial(port, 115200, timeout=1.2)
            time.sleep(0.3)
            ser.reset_input_buffer()
            ser.write((provision_cmd + "\n").encode("utf-8"))
            ser.flush()
            time.sleep(0.3)
            logs = []
            t_end = time.time() + 2.0
            while time.time() < t_end:
                if ser.in_waiting:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if line:
                        logs.append(line)
                        if "OK:CONFIG_SAVED" in line or '"status":"saved"' in line or '"cmd":"provision"' in line:
                            break
                time.sleep(0.04)
            ser.close()
            return {
                "status": "success",
                "message": f"Checkpoint '{chk_name}' flashed to {port} via USB! Pin is connecting to '{ssid}'...",
                "logs": logs
            }
        except Exception as e:
            return {"status": "error", "message": f"USB error on {port}: {e}"}

    # Method == "wifi" (Live OTA WebSocket + Queued Sync)
    cfg_cmd = f"CONFIG:WIFI:{ssid}:{pwd}:{srv_ip}:{srv_port}"
    dispatched_count = 0

    # Save to pending queue so pins in modem sleep receive it immediately upon next transmission
    pending_wifi_configs[target] = {
        "ssid": ssid,
        "pass": pwd,
        "server_ip": srv_ip,
        "server_port": srv_port,
        "checkpoint_name": chk_name,
        "queued_at": datetime.now().strftime("%H:%M:%S")
    }

    # Dispatch to currently connected pins
    for pin_ws, dev_id in list(active_pins.items()):
        if target == "ALL" or target == dev_id:
            try:
                await pin_ws.send_text(cfg_cmd)
                dispatched_count += 1
                if dev_id in registered_devices:
                    registered_devices[dev_id]["network"] = ssid
                    registered_devices[dev_id]["state"] = "UPDATING WI-FI"
                    await broadcast_to_ui({"event_type": "device_update", "device": registered_devices[dev_id]})
            except Exception as e:
                print(f"[CFG] Failed to push Wi-Fi to {dev_id}: {e}")

    # Update network label on registered devices
    if target == "ALL":
        for dev in registered_devices.values():
            dev["network"] = ssid
            await broadcast_to_ui({"event_type": "device_update", "device": dev})
    elif target in registered_devices:
        registered_devices[target]["network"] = ssid
        await broadcast_to_ui({"event_type": "device_update", "device": registered_devices[target]})

    await broadcast_to_ui({
        "event_type": "checkpoint_deployed",
        "checkpoint_name": chk_name,
        "ssid": ssid,
        "target": target,
        "dispatched_count": dispatched_count,
        "message": f"Checkpoint '{chk_name}' sent to {dispatched_count} active pin(s). Queued for offline/sleep pins."
    })

    return {
        "status": "success",
        "target": target,
        "dispatched_count": dispatched_count,
        "message": f"Checkpoint '{chk_name}' sent to {dispatched_count} live pin(s). Queued for next connection."
    }

@app.post("/api/provision-pin")
async def provision_pin_serial(payload: dict, request: Request):
    require_desktop_pairing_admin(request)
    port = str(payload.get("port") or "").strip().upper()
    ssid = str(payload.get("ssid", "")).strip()
    # Preserve exact password without stripping leading/trailing whitespace
    password = str(payload.get("pass", ""))
    raw_ip = str(payload.get("server_ip", "")).strip()
    if not raw_ip or raw_ip in ("127.0.0.1", "localhost", "0.0.0.0", "::1"):
        server_ip = get_primary_ip()
    else:
        server_ip = raw_ip
    try:
        server_port = int(payload.get("server_port", 8080))
    except (ValueError, TypeError):
        server_port = 8080

    if not port:
        return {"status": "error", "stage": "serial_failed", "message": "No USB COM port selected."}
    if not ssid:
        return {"status": "error", "stage": "serial_failed", "message": "Wi-Fi SSID cannot be empty."}

    if usb_mgr.serial_port_open and (usb_mgr.current_port_name or "").upper() == port:
        if not usb_mgr.is_authenticated or not usb_mgr.device_id:
            return {"status": "error", "stage": "serial_failed", "message": "Enroll the connected pin using Add Pin before sending Wi-Fi settings."}
        device_id = usb_mgr.device_id
        entry = load_device_credentials().get(device_id, {})
        if not entry or entry.get("revoked"):
            return {"status": "error", "stage": "serial_failed", "message": "Pin is not enrolled."}
        code = create_pin_pairing_code(device_id) if not entry.get("token_hash") else None
        frame = {
            "cmd": "provision", "ssid": ssid, "password": password,
            "server": server_ip, "port": server_port,
            **({"pairing_code": code} if code else {}),
        }
        sent = await asyncio.to_thread(usb_mgr.send_line, json.dumps(frame))
        message = ("Settings sent. Wait for the pin to authenticate over Wi-Fi."
                   if sent else "Could not send Wi-Fi settings over the current USB connection.")
        return {"status": "success" if sent else "error",
                "stage": "settings_sent" if sent else "serial_failed",
                "message": message, "device_id": device_id}

    import serial
    ser = None
    try:
        print(f"\n[PROVISION] Stage 1: Opening serial port {port} at 115200 baud...")
        ser = serial.Serial(port, 115200, timeout=1.5)
        time.sleep(0.3)
        ser.reset_input_buffer()

        pcode = str(payload.get("pairing_code", "")).strip().replace(" ", "").replace("-", "")

        # Stage 2: Transmit JSON provisioning command
        json_cmd = json.dumps({
            "cmd": "provision",
            "ssid": ssid,
            "password": password,
            "server": server_ip,
            "port": server_port,
            "pairing_code": pcode
        }) + "\n"

        pcode_masked = f"{pcode[:2]}****" if len(pcode) >= 4 else "****"
        print(f"[PROVISION] Stage 2: Transmitting JSON provisioning command (SSID: '{ssid}', Server: {server_ip}:{server_port}, Pairing Code: {pcode_masked})")
        ser.write(json_cmd.encode("utf-8"))
        ser.flush()

        # Stage 3 & 4: Monitor ESP32 acknowledgments
        logs = []
        ack_received = False
        ack_saved = False
        start_ack_t = time.time()

        while time.time() - start_ack_t < 3.5:
            if ser.in_waiting:
                line = ser.readline().decode("utf-8", errors="ignore").strip()
                if line:
                    logs.append(line)
                    print(f"[PIN-SERIAL] {line}")
                    if '"status":"received"' in line:
                        ack_received = True
                    if '"status":"saved"' in line or "OK:CONFIG_SAVED" in line:
                        ack_saved = True
                        break
            time.sleep(0.04)

        # Fallback to legacy protocol if JSON was not acknowledged
        if not ack_saved and not ack_received:
            print("[PROVISION] JSON unacknowledged, transmitting legacy SET_WIFI fallback...")
            legacy_cmd = f"SET_WIFI:{ssid}:{password}:{server_ip}:{server_port}:{pcode}\n"
            ser.write(legacy_cmd.encode("utf-8"))
            ser.flush()
            fallback_t = time.time()
            while time.time() - fallback_t < 2.5:
                if ser.in_waiting:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if line:
                        logs.append(line)
                        print(f"[PIN-SERIAL] {line}")
                        if "OK:CONFIG_SAVED" in line:
                            ack_saved = True
                            break
                time.sleep(0.04)

        if not ack_saved:
            ser.close()
            return {
                "status": "error",
                "stage": "serial_failed",
                "code": "ERR_SERIAL_NO_ACK",
                "message": f"Smart Pin on {port} did not acknowledge provisioning command.",
                "logs": logs
            }

        print("[PROVISION] Stages 3 & 4 Passed: ESP32 acknowledged command and confirmed credentials saved.")

        # Stage 5, 6, 7 & 8: Monitor reboot, Wi-Fi connection, and Central System authentication
        wifi_connected = False
        wifi_failed = False
        wifi_err_msg = ""
        pin_ip = ""
        authenticated = False
        paired_device_id = None

        monitor_start = time.time()
        while time.time() - monitor_start < 18.0:
            # Read serial output if available
            try:
                if ser.in_waiting:
                    line = ser.readline().decode("utf-8", errors="ignore").strip()
                    if line:
                        logs.append(line)
                        print(f"[PIN-SERIAL] {line}")
                        if "Got IP:" in line or "Smart Pin IP:" in line:
                            wifi_connected = True
                            parts = line.split(":")
                            if len(parts) >= 2:
                                pin_ip = parts[-1].strip().split(" ")[0]
                        if "ERR_AUTH_REJECTED" in line or "Authentication rejected" in line:
                            wifi_failed = True
                            wifi_err_msg = "Wi-Fi password rejected by access point."
                        elif "ERR_AP_NOT_FOUND" in line or "not found" in line:
                            wifi_failed = True
                            wifi_err_msg = f"Wi-Fi access point '{ssid}' not found (verify 2.4 GHz network)."
            except Exception:
                pass

            # Check if Central System verified the pairing code and authenticated the WebSocket
            if pcode:
                code_data = active_pairing_codes.get(pcode)
                if code_data:
                    dev_id = code_data.get("device_id")
                    if code_data.get("paired", False) or (dev_id and dev_id in registered_devices and registered_devices[dev_id].get("paired", False)):
                        authenticated = True
                        paired_device_id = dev_id
                        break

            if wifi_failed:
                break

            await asyncio.sleep(0.3)

        try:
            ser.close()
        except Exception:
            pass

        if authenticated:
            print(f"[PROVISION] Full Lifecycle Verified! Smart Pin '{paired_device_id}' authenticated with Central System.")
            return {
                "status": "success",
                "stage": "authenticated",
                "device_id": paired_device_id,
                "server_ip": server_ip,
                "server_port": server_port,
                "message": f"Smart Pin {paired_device_id} successfully provisioned, connected to Wi-Fi '{ssid}', and authenticated with Central System!",
                "logs": logs
            }

        if wifi_failed:
            return {
                "status": "error",
                "stage": "wifi_failed",
                "code": "ERR_WIFI_FAILED",
                "message": f"Credentials saved, but Smart Pin Wi-Fi connection failed: {wifi_err_msg}",
                "logs": logs
            }

        if wifi_connected:
            return {
                "status": "partial",
                "stage": "wifi_connected_unauthenticated",
                "message": f"Credentials saved and Smart Pin connected to Wi-Fi '{ssid}' (IP: {pin_ip}), but Central System WebSocket authentication did not complete within timeout. Verify server address and firewall.",
                "logs": logs
            }

        return {
            "status": "partial",
            "stage": "credentials_saved_pending_reboot",
            "server_ip": server_ip,
            "server_port": server_port,
            "message": f"Wi-Fi credentials flashed to {port}! Pin is rebooting to connect to '{ssid}'. Check Dashboard in a few seconds.",
            "logs": logs
        }
    except Exception as e:
        if ser:
            try:
                ser.close()
            except Exception:
                pass
        print(f"[PROVISION] Error on {port}: {e}")
        return {"status": "error", "stage": "serial_failed", "message": f"Could not communicate with {port}: {str(e)}"}


@app.websocket("/ui")
async def ui_websocket_endpoint(websocket: WebSocket):
    global harmful_words_only
    await websocket.accept()
    ui_clients.add(websocket)
    print(f"\n[UI] Dashboard station connected! Active UI clients: {len(ui_clients)}")
    
    # Immediately send handshake confirmation so Dashboard transitions to ONLINE
    await websocket.send_text(json.dumps({
        "event_type": "server_status",
        "status": "online",
        "message": "SecureLink AI Server Online",
        "whisper": has_whisper,
        "classifier": bert_model is not None,
        "harmful_words_only": harmful_words_only,
        "cloud_tunnel_url": current_cloud_tunnel_url,
        "gemini_health": gemini_verifier.get_health(),
        "max_stream_duration_sec": max_stream_duration_sec,
        "timestamp": datetime.now().strftime("%H:%M:%S")
    }))

    # Send current device states on dashboard connect (authoritative state recalculation)
    for dev_id in list(registered_devices.keys()):
        dev = recalculate_pin_connection_state(dev_id)
        await websocket.send_text(json.dumps({"event_type": "device_update", "device": dev}))
        
    # Send saved checkpoints on connect
    await websocket.send_text(json.dumps({
        "event_type": "checkpoints_updated",
        "checkpoints": load_checkpoints()
    }))

    try:
        while True:
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text(json.dumps({"event_type": "pong"}))
                continue
            if data in ("TRIGGER:DANGER", "CMD:CAPTURE_SNAPSHOT"):
                print(f"[UI] Relay camera snapshot command to all active pins: {data}")
                for pin_ws in list(active_pins.keys()):
                    try:
                        await pin_ws.send_text(data)
                    except Exception:
                        pass
                continue
            
            # Handle fleet configuration deployed from Flutter Configuration Tab
            try:
                msg = json.loads(data)
                ev_type = msg.get("event_type") or msg.get("type")
                if ev_type == "fleet_config":
                    print(f"[CFG] Received fleet configuration from dashboard: {msg}")
                    buf_sec = msg.get("buffer_duration", 4)
                    for pin_ws in list(active_pins.keys()):
                        try:
                            await pin_ws.send_text(f"CONFIG:BUFFER:{buf_sec}")
                        except Exception:
                            pass
                    if "max_stream_duration_sec" in msg and msg["max_stream_duration_sec"] is not None:
                        try:
                            await _apply_max_stream_duration_setting(int(msg["max_stream_duration_sec"]))
                        except (TypeError, ValueError) as e:
                            print(f"[CFG] Ignored invalid max_stream_duration_sec in fleet_config: {e}")
                elif ev_type == "deploy_wifi_checkpoint":
                    # WebSocket deployment trigger
                    await deploy_checkpoint_api(msg)
                elif ev_type in ("forget_wifi", "pin_command"):
                    cmd = msg.get("command", "CMD:FORGET_WIFI")
                    print(f"[UI] Relay command to pins: {cmd}")
                    dispatched = 0
                    for pin_ws in list(active_pins.keys()):
                        try:
                            await pin_ws.send_text(cmd)
                            dispatched += 1
                        except Exception:
                            pass
                    await websocket.send_text(json.dumps({
                        "event_type": "cmd_acknowledgement",
                        "status": "success",
                        "command": cmd,
                        "dispatched_count": dispatched,
                        "message": f"Command {cmd} sent to {dispatched} active smart pin(s). Pin will enter Setup Portal."
                    }))
                elif ev_type == "set_harmful_only":
                    harmful_words_only = bool(msg.get("enabled", False))
                    print(f"\n[FILTER] Harmful Words Only Mode set to: {harmful_words_only}")
                    await broadcast_to_ui({
                        "event_type": "harmful_only_update",
                        "enabled": harmful_words_only
                    })
                elif ev_type == "set_pin_mute":
                    await set_pin_mute_state(
                        str(msg.get("pin_id") or ""),
                        bool(msg.get("muted", False)),
                    )
            except Exception as e:
                print(f"[UI] Error processing message: {e}")
    except WebSocketDisconnect:
        ui_clients.remove(websocket)
        print("\n[UI] Dashboard disconnected gracefully.")
    except Exception:
        if websocket in ui_clients:
            ui_clients.remove(websocket)

# =========================================================================
# 6. UDP AUTO-DISCOVERY (PORT 8888) & CENTRAL SYSTEM GATEWAY
# =========================================================================
def get_primary_ip():
    # Attempt 1: Standard public DNS route probe (doesn't send packets, just probes OS routing table)
    for test_target in [('8.8.8.8', 80), ('1.1.1.1', 80), ('10.255.255.255', 1)]:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(test_target)
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith('127.'):
                return ip
        except Exception:
            pass
    # Attempt 2: Local hostname resolution
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith('127.'):
            return ip
    except Exception:
        pass
    return '127.0.0.1'

def get_local_ip_for_peer(peer_ip: Optional[str]) -> str:
    """Resolve the outbound local IPv4 address facing a specific UDP peer IP."""
    if peer_ip:
        s = None
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect((peer_ip, 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith('127.') and ip != '0.0.0.0':
                return ip
        except Exception:
            pass
        finally:
            if s is not None:
                try:
                    s.close()
                except Exception:
                    pass
    return get_primary_ip()

class DiscoveryProtocol(asyncio.DatagramProtocol):
    def connection_made(self, transport):
        self.transport = transport
        print("[UDP] Central System discovery service listening on port 8888...")

    def datagram_received(self, data, addr):
        message = data.decode('utf-8', errors='ignore')
        if "SECURELINK" in message:
            peer_ip = addr[0] if isinstance(addr, (tuple, list)) and len(addr) > 0 else None
            true_ip = get_local_ip_for_peer(peer_ip)
            print(f"\n[UDP] Discovery broadcast from {addr} ('{message.strip()}'). Replying with server IP: {true_ip}...")
            # 1. Plaintext format for ESP32 Smart Pins (Priority 1: Central System)
            self.transport.sendto(f"ACK:{true_ip}".encode('utf-8'), addr)
            # 2. JSON structured discovery payload for Mobile Companions
            cs_payload = json.dumps({
                "type": "CS_DISCOVERY_ACK",
                "cs_id": "CS-CAMPUS-01",
                "server_ip": true_ip,
                "server_port": 8080,
                "name": "SecureLink Campus Central System",
                "priority": "PRIMARY_CS_1"
            })
            self.transport.sendto(cs_payload.encode('utf-8'), addr)

@app.get("/api/cs-info")
async def get_cs_info():
    """Provides Central System gateway identification and routing information for mobile companions."""
    true_ip = get_primary_ip()
    active_tunnel = get_active_tunnel_url()
    return {
        "status": "online",
        "cs_id": "CS-CAMPUS-01",
        "name": "SecureLink Campus Central System",
        "cloud_tunnel_url": active_tunnel,
        "tunnel_state": tunnel_mgr.state,
        "server_ip": true_ip,
        "server_port": 8080,
        "priority_level": "PRIMARY (Priority 1: Central System, Priority 2: Mobile App)",
        "active_pins_count": len(active_pins),
        "registered_pins": list(registered_devices.keys()),
        "ui_clients_count": len(ui_clients),
        "mobile_clients_count": len(active_mobile_clients),
        "harmful_words_only": harmful_words_only,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

@app.post("/api/mobile-sync")
async def sync_mobile_companion(payload: dict):
    """Registers and synchronizes a mobile companion device with the Central System."""
    mobile_id = str(payload.get("mobile_id", "MOBILE-APP-01")).strip()
    user_name = str(payload.get("user_name", "Teacher / Student")).strip()
    role = str(payload.get("role", "Teacher")).strip()
    paired_pins = payload.get("paired_pins", [])
    if not isinstance(paired_pins, list):
        paired_pins = [str(paired_pins)]

    print(f"\n[MOBILE-SYNC] Mobile Companion '{mobile_id}' ({user_name} [{role}]) paired with pins: {paired_pins}")
    return {
        "status": "success",
        "cs_id": "CS-CAMPUS-01",
        "cs_name": "SecureLink Campus Central System",
        "server_ip": get_primary_ip(),
        "server_port": 8080,
        "paired_pins": paired_pins,
        "message": f"Successfully synchronized with Central System. Pins will route priority updates to CS-1."
    }

# =========================================================================
# SMART PIN ONBOARDING & CRYPTOGRAPHIC PAIRING APIS
# =========================================================================
def create_pin_pairing_code(device_id: Optional[str] = None) -> str:
    now = time.time()
    # Purge expired codes
    expired_codes = [c for c, d in list(active_pairing_codes.items()) if (now > d.get("expires_at", 0) and not d.get("used", False))]
    for ec in expired_codes:
        active_pairing_codes.pop(ec, None)

    # Generate 6-digit cryptographic numeric string
    for _ in range(100):
        code = "".join(secrets.choice("0123456789") for _ in range(6))
        if code not in active_pairing_codes:
            break

    ttl_seconds = 600  # 10 minutes for reliable onboarding
    active_pairing_codes[code] = {
        "created_at": now,
        "expires_at": now + ttl_seconds,
        "used": False,
        "device_id": device_id,
    }
    save_active_pairing_codes()
    return code


@app.post("/api/pairing-code/generate")
async def generate_pairing_code_api(request: Request, payload: Optional[dict] = None):
    """Generates an ephemeral 6-digit pairing code from the school desktop."""
    require_desktop_pairing_admin(request)
    code = create_pin_pairing_code()
    return {
        "status": "success",
        "pairing_code": code,
        "expires_in": 600,
        "expires_at": int(active_pairing_codes[code]["expires_at"]),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    }

def _wireless_invite_state(entry: dict, connected_ids) -> str:
    if time.time() >= entry.get("expires_at", 0):
        return "expired"
    if entry.get("used") and entry.get("device_id") in connected_ids:
        return "ready"
    return "connecting" if entry.get("device_id") else "waiting_for_scan"


@app.post("/api/pin/wireless-invite")
async def create_wireless_pin_invite(request: Request):
    require_desktop_pairing_admin(request)
    from ipaddress import IPv4Address
    ip = get_primary_ip()
    try:
        address = IPv4Address(ip)
        if not address.is_private or address.is_loopback or address.is_unspecified:
            raise ValueError("Not a LAN address")
    except ValueError:
        raise HTTPException(status_code=503, detail="Connect this computer to the school's local network first")
    code = secrets.token_hex(16)
    expiry = int(time.time()) + 300
    async with pin_registration_lock:
        for old, item in list(active_pairing_codes.items()):
            if item.get("wireless_enrollment") and not item.get("used"):
                active_pairing_codes.pop(old, None)
        active_pairing_codes[code] = {
            "expires_at": expiry, "used": False, "device_id": None, "wireless_enrollment": True,
        }
    return {"type": "securelink_pin_enrollment", "code": code,
            "hub": f"http://{ip}:{SERVER_PORT}", "expires_at": expiry}


@app.post("/api/pin/wireless-invite/status")
async def wireless_pin_invite_status(payload: dict):
    code = str(payload.get("code", ""))
    entry = active_pairing_codes.get(code, {}) if re.fullmatch(r"[0-9a-f]{32}", code) else {}
    if not entry.get("wireless_enrollment"):
        raise HTTPException(status_code=404, detail="Setup QR is invalid or expired")
    return {"state": _wireless_invite_state(entry, pin_active_sockets),
            "device_id": entry.get("device_id")}


@app.post("/api/pin/wireless-invite/select")
async def select_wireless_enrollment_pin(payload: dict):
    code = str(payload.get("code", ""))
    device_id = str(payload.get("device_id", "")).strip().upper()
    if not re.fullmatch(r"[0-9a-f]{32}", code) or not re.fullmatch(r"PIN-[A-Z0-9]{1,24}", device_id):
        raise HTTPException(status_code=400, detail="Select a valid SecureLink pin")
    async with pin_registration_lock:
        entry = active_pairing_codes.get(code, {})
        if not entry.get("wireless_enrollment") or time.time() >= entry.get("expires_at", 0) or entry.get("used"):
            raise HTTPException(status_code=410, detail="Ask the dashboard for a new setup QR")
        if entry.get("device_id") not in (None, device_id):
            raise HTTPException(status_code=409, detail="This QR is already assigned to another pin")
        existing = load_device_credentials().get(device_id, {})
        if existing.get("revoked") or existing.get("token_hash"):
            raise HTTPException(status_code=409, detail="This pin is already enrolled or revoked. Ask school IT before resetting it.")
        entry["device_id"] = device_id
    return {"state": "connecting", "device_id": device_id}


@app.get("/api/pairing-code/status/{code}")
async def get_pairing_code_status(code: str):
    """Pollable endpoint for dashboard to check pairing progress for a specific code."""
    cleanup_expired_pending_registrations()
    code_data = active_pairing_codes.get(code.strip()) if re.fullmatch(r"[0-9]{6}", code.strip()) else None
    now = time.time()
    if not code_data:
        return {
            "status": "error",
            "code": "ERR_NOT_FOUND",
            "message": "Pairing code not found or expired.",
            "valid": False,
            "used": False,
            "paired": False,
            "pending": False,
            "device_id": None,
        }
    is_expired = now > code_data.get("expires_at", 0)
    dev_id = code_data.get("device_id")
    is_paired = bool(code_data.get("paired", False) or (dev_id and dev_id in registered_devices and registered_devices[dev_id].get("paired", False)))
    is_pending = bool(dev_id and dev_id in pending_registrations)

    return {
        "status": "success",
        "valid": not is_expired and not code_data.get("used", False),
        "expired": is_expired,
        "used": code_data.get("used", False),
        "paired": is_paired,
        "pending": is_pending,
        "device_id": dev_id,
        "remaining_seconds": max(0, int(code_data.get("expires_at", 0) - now))
    }

@app.post("/api/pin/register")
async def register_pin_api(payload: dict):
    """
    Validates single-use pairing code and creates a temporary pending registration.
    The device is NOT marked paired or added to registered_devices until it
    connects to the physical pin WebSocket endpoint and proves token ownership.
    """
    device_id = str(payload.get("device_id", "")).strip().upper()
    pairing_code = str(payload.get("pairing_code", "")).strip().replace(" ", "").replace("-", "")
    fw_version = str(payload.get("firmware_version", "2.1")).strip()
    mac = str(payload.get("mac", "")).strip()

    if not device_id or not pairing_code:
        return {
            "status": "error",
            "code": "ERR_MISSING_FIELDS",
            "message": "device_id and pairing_code are mandatory."
        }

    now = time.time()

    async with pin_registration_lock:
        cleanup_expired_pending_registrations()
        existing = load_device_credentials().get(device_id, {})
        if existing.get("revoked") or existing.get("token_hash"):
            return {"status": "error", "code": "ERR_ALREADY_PAIRED", "message": "Pin must be transferred by the school desktop before enrolling again."}
        if existing.get("mac") and re.sub(r"[:-]", "", existing["mac"]).upper() != re.sub(r"[:-]", "", mac).upper():
            return {"status": "error", "code": "ERR_PIN_MISMATCH", "message": "Pin identity does not match the registry."}
        code_info = active_pairing_codes.get(pairing_code)
        if code_info and code_info.get("wireless_enrollment"):
            return {"status": "error", "code": "ERR_USE_BLE", "message": "Finish QR setup on the selected Bluetooth pin."}
        
        # Check if code exists and is within TTL
        if not code_info or now > code_info.get("expires_at", 0):
            print(f"\n[PAIRING-ERR] Registration rejected for '{device_id}': Invalid or expired pairing code.")
            return {
                "status": "error",
                "code": "ERR_INVALID_CODE",
                "message": "Pairing code is invalid or expired."
            }

        # If code has already been consumed:
        if code_info.get("used", False):
            # Check for legitimate resumption by the SAME device
            if code_info.get("device_id") == device_id:
                if device_id in pending_registrations:
                    existing_entry = pending_registrations[device_id]
                    existing_token = existing_entry.get("device_token")
                    existing_entry["expires_at"] = now + PENDING_REGISTRATION_TIMEOUT
                else:
                    # In-memory pending timed out, but pairing code is still active for this device!
                    existing_token = secrets.token_hex(32)
                    pending_registrations[device_id] = {
                        "device_id": device_id,
                        "device_token": existing_token,
                        "token_hash": hash_device_token(existing_token),
                        "pairing_code": pairing_code,
                        "fw_version": fw_version,
                        "mac": mac,
                        "created_at": now,
                        "expires_at": now + PENDING_REGISTRATION_TIMEOUT,
                        "state": PinRegistrationState.PENDING,
                    }
                print(f"\n[PAIRING-RESUME] Smart Pin '{device_id}' safely resuming pending registration.")
                return {
                    "status": "success",
                    "registration_state": PinRegistrationState.PENDING,
                    "device_id": device_id,
                    "device_token": existing_token,
                    "cs_id": "CS-CAMPUS-01",
                    "server_ip": get_primary_ip(),
                    "server_port": 8080,
                    "message": f"Resumed pending registration for {device_id}. Connect to WebSocket to complete pairing."
                }

            # Check if device is already paired with this code
            if (code_info.get("device_id") == device_id and 
                device_id in registered_devices and 
                registered_devices[device_id].get("paired", False)):
                print(f"\n[PAIRING-INFO] Smart Pin '{device_id}' is already registered and paired.")
                return {
                    "status": "error",
                    "code": "ERR_ALREADY_PAIRED",
                    "message": "Device is already registered and paired."
                }

            # Code already used by another device or expired pending
            print(f"\n[PAIRING-ERR] Registration rejected for '{device_id}': Pairing code already used by another device.")
            return {
                "status": "error",
                "code": "ERR_INVALID_CODE",
                "message": "Pairing code has already been used by another device."
            }

        # Fresh code: ensure it's not bound to another device
        if code_info.get("device_id") and code_info.get("device_id") != device_id:
            print(f"\n[PAIRING-ERR] Registration rejected for '{device_id}': Code assigned to different device.")
            return {
                "status": "error",
                "code": "ERR_INVALID_CODE",
                "message": "Pairing code is bound to another device."
            }

        # Consume single-use code immediately
        code_info["used"] = True
        code_info["device_id"] = device_id
        code_info["used_at"] = now
        save_active_pairing_codes()

        # Generate cryptographically secure 32-byte hex credential token
        device_token = secrets.token_hex(32)
        token_hash = hash_device_token(device_token)

        # Store in pending registrations (in-memory ONLY with expiration)
        # Note: Do NOT add to registered_devices or device_credentials.json yet!
        # Do NOT broadcast pin_registered to the dashboard until authenticated WebSocket connection!
        pending_registrations[device_id] = {
            "device_id": device_id,
            "device_token": device_token,  # Kept in memory only for resumption before WS promotion
            "token_hash": token_hash,
            "pairing_code": pairing_code,
            "fw_version": fw_version,
            "mac": mac,
            "created_at": now,
            "expires_at": now + PENDING_REGISTRATION_TIMEOUT,
            "state": PinRegistrationState.PENDING,
        }

    print(f"\n[PAIRING-PENDING] Smart Pin '{device_id}' issued pending registration (expires in {int(PENDING_REGISTRATION_TIMEOUT)}s). Awaiting WebSocket authentication.")

    return {
        "status": "success",
        "registration_state": PinRegistrationState.PENDING,
        "device_id": device_id,
        "device_token": device_token,
        "cs_id": "CS-CAMPUS-01",
        "server_ip": get_primary_ip(),
        "server_port": 8080,
        "message": f"Pending registration issued for {device_id}. Connect to WebSocket to complete pairing."
    }

@app.post("/api/pin/{device_id}/revoke")
async def revoke_pin_api(device_id: str, request: Request):
    """Revoke transport credentials, not historical incident records."""
    require_desktop_pairing_admin(request)
    pin_id = device_id.strip().upper()
    async with pin_registration_lock:
        with credential_lock:
            creds = load_device_credentials()
            existing = creds.get(pin_id)
            if not existing:
                raise HTTPException(status_code=404, detail="Pin is not enrolled")
            creds[pin_id] = {
                "mac": existing.get("mac", ""),
                "revoked": True,
                "revoked_at": datetime.now().isoformat(timespec="seconds"),
            }
            save_device_credentials(creds)
        pending_registrations.pop(pin_id, None)
        for code, data in list(active_pairing_codes.items()):
            if data.get("device_id") == pin_id:
                active_pairing_codes.pop(code, None)
        save_active_pairing_codes()
        sockets = [ws for ws, pid in list(active_pins.items()) if pid == pin_id]
        current = pin_active_sockets.pop(pin_id, None)
        if current is not None and current not in sockets:
            sockets.append(current)
        for ws in sockets:
            active_pins.pop(ws, None)
    for ws in sockets:
        try:
            await ws.close(code=1008)
        except (RuntimeError, WebSocketDisconnect):
            pass
    if usb_mgr.device_id == pin_id:
        await asyncio.to_thread(usb_mgr.disconnect)
    active_ble_relays.pop(pin_id, None)
    registered_devices.pop(pin_id, None)
    await broadcast_to_clients({"event_type": "device_update", "device": {
        "id": pin_id, "online": False, "paired": False, "state": "REVOKED",
        "battery": -1, "estRuntime": "Unknown",
    }})
    return {"status": "success", "device_id": pin_id}


@app.get("/api/devices/paired")
async def get_paired_devices_api():
    """Lists all cryptographically paired devices with authoritative online state."""
    creds = load_device_credentials()
    result = []
    for dev_id, info in creds.items():
        if info.get("revoked"):
            continue
        dev = recalculate_pin_connection_state(dev_id)
        result.append({
            "device_id": dev_id,
            "mac": info.get("mac", ""),
            "fw_version": info.get("fw_version", ""),
            "registered_at": info.get("registered_at", ""),
            "online": dev.get("online", False),
            "direct_online": dev.get("direct_online", False),
            "relay_online": dev.get("relay_online", False),
            "connection_source": dev.get("connection_source"),
            "battery": dev.get("battery", -1),
            "battery_mv": dev.get("batteryMv", -1),
        })
    return {"status": "success", "count": len(result), "devices": result}

@app.get("/api/pin/status/{device_id}")
async def get_pin_status(device_id: str):
    """
    Authoritative query endpoint for mobile companion & dashboard.
    Returns whether the device is permanently registered, paired, and currently online.
    """
    clean_id = device_id.strip().upper()
    creds = load_device_credentials()
    is_registered = clean_id in creds and not creds[clean_id].get("revoked")
    dev = recalculate_pin_connection_state(clean_id)
    is_paired = bool(is_registered or dev.get("paired", False))

    return {
        "status": "success",
        "device_id": clean_id,
        "registered": is_registered,
        "paired": is_paired,
        "online": dev.get("online", False),
        "direct_online": dev.get("direct_online", False),
        "relay_online": dev.get("relay_online", False),
        "connection_source": dev.get("connection_source"),
        "state": dev.get("state", "OFFLINE" if is_paired else "UNREGISTERED"),
        "muted": bool(dev.get("muted", False)),
        "battery": dev.get("battery", -1),
        "battery_mv": dev.get("batteryMv", -1),
        "rssi": dev.get("rssi", -60),
        "last_seen": dev.get("lastSeen", ""),
        "last_ble_seen": dev.get("last_ble_seen"),
        "relayed_by": dev.get("relayed_by"),
    }

@app.get("/api/pin/diagnostics/{device_id}")
async def get_pin_diagnostics(device_id: str):
    """Detailed diagnostic view of a specific pin's direct and BLE relay connectivity."""
    clean_id = device_id.strip().upper()
    dev = recalculate_pin_connection_state(clean_id)
    return {
        "status": "success",
        "device_id": clean_id,
        "direct_online": dev.get("direct_online", False),
        "relay_online": dev.get("relay_online", False),
        "online": dev.get("online", False),
        "connection_source": dev.get("connection_source"),
        "state": dev.get("state"),
        "muted": bool(dev.get("muted", False)),
        "battery": dev.get("battery", -1),
        "battery_mv": dev.get("batteryMv", -1),
        "rssi": dev.get("rssi", -60),
        "relayed_by": dev.get("relayed_by"),
        "active_relays": list(active_ble_relays.get(clean_id, {}).keys()),
        "counters": telemetry_diagnostic_counters,
    }


async def set_pin_mute_state(pin_id: str, muted: bool) -> dict:
    """Apply one targeted command and accept only its matching firmware reply."""
    pid = str(pin_id or "").strip().upper()
    def result(status, actual=None):
        return {"status": status, "pin_id": pid, "muted": actual}
    if not pid or pid == "ALL":
        return result("select_pin")
    if pid in pending_mute_commands:
        return result("pending")
    use_usb = usb_mgr.is_authenticated and str(usb_mgr.device_id or "").strip().upper() == pid
    transport = usb_mgr if use_usb else pin_active_sockets.get(pid)
    if transport is None:
        return result("pin_unreachable")
    request_id = secrets.token_hex(12)
    reply = asyncio.get_running_loop().create_future()
    pending_mute_commands[pid] = (request_id, transport, reply)
    try:
        if use_usb:
            if not usb_mgr.send_mute_command(muted, device_id=pid, request_id=request_id):
                return result("pin_unreachable")
        else:
            await asyncio.wait_for(transport.send_text(f"CMD:SET_MUTE:{int(muted)}:{request_id}"), timeout=2)
        actual = await asyncio.wait_for(reply, timeout=4)
        return result("confirmed" if actual == muted else "device_override", actual)
    except Exception:
        return result("not_confirmed")
    finally:
        if not reply.done():
            reply.cancel()
        pending_mute_commands.pop(pid, None)


@app.post("/api/pin/mute")
async def set_pin_mute_api(payload: dict):
    """REST fallback endpoint to mute or unmute a pin microphone."""
    pin_id = str(payload.get("pin_id") or payload.get("device_id") or "")
    muted = bool(payload.get("muted", False))
    return await set_pin_mute_state(pin_id, muted)

@app.get("/api/diagnostics")
async def get_system_diagnostics():
    """Global system diagnostic summary including tunnel, active sockets, and BLE relays."""
    return {
        "status": "success",
        "active_direct_pins": list(pin_active_sockets.keys()),
        "active_ble_relays": {p: list(relays.keys()) for p, relays in active_ble_relays.items() if relays},
        "active_mobile_clients": [
            {"device_id": info.get("device_id"), "role": info.get("role"), "type": info.get("connection_type")}
            for info in active_mobile_clients.values()
        ],
        "counters": telemetry_diagnostic_counters,
        "tunnel": {
            "url": get_active_tunnel_url(),
            "state": tunnel_mgr.state,
        },
        "timestamp": datetime.now().strftime("%H:%M:%S"),
    }

# =========================================================================
# MOBILE COMPANION PAIRING & SYNCHRONIZATION APIS (QR + 8-DIGIT CODE)
# =========================================================================
@app.post("/api/mobile-pairing/create")
async def create_mobile_pairing_session(payload: Optional[dict] = None):
    """Generates an ephemeral 8-digit numeric pairing code with a ~90-second TTL and QR payload."""
    primary_ip = get_primary_ip()
    active_tunnel = get_active_tunnel_url()
    ttl = int(payload.get("ttl_seconds", 90)) if payload else 90
    session_data = await mobile_pairing_mgr.create_session(
        server_ip=primary_ip,
        server_port=8080,
        cloud_tunnel_url=active_tunnel,
        ttl_seconds=ttl
    )
    return session_data

@app.post("/api/mobile-pairing/redeem")
async def redeem_mobile_pairing_code(request: Request, payload: dict):
    """Accepts QR payload or manual 8-digit code, verifies single-use & rate limits, and enqueues approval request."""
    client_ip = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for") or (request.client.host if request.client else "127.0.0.1")
    if "," in client_ip:
        client_ip = client_ip.split(",")[0].strip()

    pairing_code = str(payload.get("pairing_code", "")).strip()
    session_id = payload.get("session_id")
    device_id = str(payload.get("device_id", f"MOBILE-{secrets.token_hex(4)}")).strip().upper()
    device_name = str(payload.get("device_name", "")).strip()
    user_name = str(payload.get("user_name", "Teacher / Student")).strip()
    role = str(payload.get("role", "Teacher")).strip()

    host_hdr = request.headers.get("host", "").lower()
    cf_hdr = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for")
    is_remote = bool(cf_hdr or "trycloudflare.com" in host_hdr)
    conn_type = "remote" if is_remote else "local"

    success, result = await mobile_pairing_mgr.redeem_code(
        pairing_code=pairing_code,
        device_id=device_id,
        device_name=device_name,
        user_name=user_name,
        role=role,
        client_ip=client_ip,
        session_id=session_id,
        connection_type=conn_type
    )

    if success:
        # Broadcast pending approval request to all Dashboard stations
        await broadcast_to_ui({
            "event_type": "mobile_pairing_request",
            "session_id": result.get("session_id"),
            "device": {
                "device_id": device_id,
                "device_name": device_name or f"Mobile Device ({device_id})",
                "user_name": user_name,
                "role": role,
                "connection_type": conn_type,
                "timestamp": datetime.now().strftime("%H:%M:%S")
            }
        })
        return result
    else:
        status_code = 429 if result.get("code") == "ERR_RATE_LIMITED" else 400
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=status_code, content=result)

@app.get("/api/mobile-pairing/status/{session_id}")
async def get_mobile_pairing_status(session_id: str):
    """Pollable endpoint for mobile app and dashboard to monitor pairing session progress."""
    res = await mobile_pairing_mgr.get_session_status(session_id)
    if res.get("status") == "success" and res.get("state") == PairingState.APPROVED:
        res["server_ip"] = get_primary_ip()
        res["server_port"] = 8080
        res["cloud_tunnel_url"] = get_active_tunnel_url()
    return res

@app.post("/api/mobile-pairing/approve")
async def approve_mobile_pairing(payload: dict):
    """Dashboard administrator approves pending mobile device, issuing permanent 32-byte credential."""
    session_id = str(payload.get("session_id", "")).strip()
    role_override = payload.get("role")
    success, res = await mobile_pairing_mgr.approve_session(session_id, role_override)
    if success:
        dev_id = res.get("device_id")
        await broadcast_to_ui({
            "event_type": "mobile_device_approved",
            "device_id": dev_id,
            "role": res.get("role"),
            "timestamp": datetime.now().strftime("%H:%M:%S")
        })
        return res
    else:
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=400, content=res)

@app.post("/api/mobile-pairing/revoke")
async def revoke_mobile_device(payload: dict):
    """Revokes a previously paired mobile device, immediately closing any active WebSockets."""
    device_id = str(payload.get("device_id", "")).strip().upper()
    success, res = await mobile_pairing_mgr.revoke_device(device_id)
    if success:
        # Close any active WebSocket connection for this device
        to_close = [ws for ws, info in list(active_mobile_clients.items()) if info.get("device_id") == device_id]
        for ws in to_close:
            try:
                await ws.close(code=4403, reason="Device revoked by administrator")
            except Exception:
                pass
            active_mobile_clients.pop(ws, None)

        await broadcast_to_ui({
            "event_type": "mobile_device_revoked",
            "device_id": device_id,
            "timestamp": datetime.now().strftime("%H:%M:%S")
        })
        return res
    else:
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=400, content=res)

@app.get("/api/mobile-devices")
async def get_mobile_devices():
    """Lists all paired mobile devices and any currently pending approval requests."""
    active_map = {info["device_id"]: info for info in active_mobile_clients.values() if "device_id" in info}
    devices = mobile_pairing_mgr.list_all_devices(active_map)
    pending = mobile_pairing_mgr.list_pending_requests()
    return {
        "status": "success",
        "devices": devices,
        "pending_requests": pending,
        "count": len(devices),
        "online_count": len([d for d in devices if d.get("online")])
    }

# =========================================================================
# DEDICATED AUTHENTICATED MOBILE WEBSOCKET ENDPOINT
# =========================================================================
@app.websocket("/mobile")
async def mobile_websocket_endpoint(websocket: WebSocket):
    await websocket.accept()

    # Query param token & device_id or wait up to 3.0s for auth frame
    token = websocket.query_params.get("token")
    device_id = websocket.query_params.get("device_id")

    is_authenticated = False
    device_info = None

    if token and device_id:
        is_authenticated, device_info = mobile_pairing_mgr.verify_mobile_token(device_id.strip().upper(), token.strip())

    if not is_authenticated:
        try:
            auth_event = await asyncio.wait_for(websocket.receive(), timeout=3.0)
            if auth_event.get("type") == "websocket.disconnect":
                return
            raw_auth = auth_event.get("text")
            if raw_auth:
                try:
                    auth_data = json.loads(raw_auth)
                    if auth_data.get("type") == "auth":
                        device_id = auth_data.get("device_id", "").strip().upper()
                        token = auth_data.get("token", "").strip()
                        is_authenticated, device_info = mobile_pairing_mgr.verify_mobile_token(device_id, token)
                        if is_authenticated:
                            await websocket.send_text(json.dumps({"type": "auth_ok", "status": "authenticated"}))
                except Exception:
                    pass
        except (asyncio.TimeoutError, WebSocketDisconnect, RuntimeError):
            pass

    if not is_authenticated or not device_info:
        client_ip = websocket.client.host if websocket.client else "unknown"
        print(f"\n[WS-MOBILE-AUTH] Unauthorized mobile connection rejected for '{device_id}' from {client_ip}.")
        try:
            await websocket.close(code=4401, reason="Unauthorized mobile device")
        except Exception:
            pass
        return

    # Determine connection type (remote via Cloudflare tunnel vs local LAN)
    host_hdr = websocket.headers.get("host", "").lower()
    cf_hdr = websocket.headers.get("cf-connecting-ip") or websocket.headers.get("x-forwarded-for")
    is_remote = bool(cf_hdr or "trycloudflare.com" in host_hdr)
    conn_type = "remote" if is_remote else "local"

    mobile_pairing_mgr.update_device_presence(device_id, conn_type)
    active_mobile_clients[websocket] = {
        "device_id": device_id,
        "device_name": device_info.get("device_name", device_id),
        "user_name": device_info.get("user_name", "Teacher / Student"),
        "role": device_info.get("role", "Teacher"),
        "connection_type": conn_type,
        "connected_at": time.time()
    }

    print(f"\n[WS-MOBILE] Mobile Companion '{device_id}' ({device_info.get('user_name')} [{device_info.get('role')}]) connected via {conn_type.upper()}.")

    # Send initial state synchronization payload
    try:
        persisted_recent = incident_store.list_incidents(limit=50, newest_first=False)
    except Exception:
        persisted_recent = []
    initial_sync = {
        "event_type": "mobile_sync_init",
        "cs_id": "CS-CAMPUS-01",
        "name": "SecureLink Campus Central System",
        "role": device_info.get("role", "Teacher"),
        "cloud_tunnel_url": get_active_tunnel_url(),
        "tunnel_state": tunnel_mgr.state,
        "server_ip": get_primary_ip(),
        "server_port": 8080,
        "harmful_words_only": harmful_words_only,
        "pin_muted_states": dict(pin_muted_states),
        "devices": [recalculate_pin_connection_state(p) for p in list(registered_devices.keys())],
        "checkpoints": load_checkpoints(),
        "recent_incidents": persisted_recent if persisted_recent else list(recent_incidents),
        "timestamp": datetime.now().strftime("%H:%M:%S")
    }
    await websocket.send_text(json.dumps(initial_sync))

    # Notify dashboard of mobile connection
    await broadcast_to_ui({
        "event_type": "mobile_client_connected",
        "device_id": device_id,
        "user_name": device_info.get("user_name"),
        "role": device_info.get("role"),
        "connection_type": conn_type
    })

    try:
        while True:
            try:
                event_msg = await websocket.receive()
            except (WebSocketDisconnect, RuntimeError):
                break

            if event_msg.get("type") == "websocket.disconnect":
                break

            data = event_msg.get("text")
            if not data:
                continue

            if data == "ping":
                await websocket.send_text(json.dumps({"event_type": "pong"}))
                continue

            try:
                msg = json.loads(data)
                mtype = msg.get("event_type") or msg.get("type")

                # 1. BLE Relay: Presence and telemetry from nearby Smart Pins
                if mtype == "ble_relay_presence":
                    telemetry_diagnostic_counters["ble_relay_presence_received"] += 1
                    pin_id = str(msg.get("pin_id", "")).strip().upper()
                    if pin_id:
                        if pin_id not in registered_devices:
                            creds = load_device_credentials()
                            if pin_id in creds and not creds[pin_id].get("revoked"):
                                registered_devices[pin_id] = {
                                    "id": pin_id,
                                    "online": False,
                                    "direct_online": False,
                                    "relay_online": False,
                                    "battery": -1,
                                    "batteryMv": -1,
                                    "state": "OFFLINE",
                                    "network": "Campus Wi-Fi",
                                    "lastSeen": creds[pin_id].get("registered_at", "Registered"),
                                    "cpuMhz": 160,
                                    "rssi": -70,
                                    "estRuntime": "--",
                                    "paired": True,
                                }

                        if pin_id in registered_devices:
                            now_ts = time.time()
                            now_str = datetime.now().strftime("%H:%M:%S")

                            raw_b = msg.get("battery")
                            raw_b_int = int(raw_b) if raw_b is not None else None
                            raw_mv = msg.get("battery_mv")
                            raw_mv_int = int(raw_mv) if raw_mv is not None else None
                            raw_rssi = msg.get("rssi")
                            raw_rssi_int = int(raw_rssi) if raw_rssi is not None else -60

                            active_ble_relays.setdefault(pin_id, {})[device_id] = {
                                "timestamp": now_ts,
                                "rssi": raw_rssi_int,
                                "battery": raw_b_int,
                                "battery_mv": raw_mv_int,
                                "last_seen_str": now_str,
                            }

                            dev_record = recalculate_pin_connection_state(pin_id, now_ts)
                            print(f"[BLE-RELAY] Updated presence & telemetry for registered pin '{pin_id}' via mobile '{device_id}' (battery={dev_record.get('battery')}%, source={dev_record.get('connection_source')}).")

                            # 1. Authoritative canonical event to all UI & mobile companions
                            await broadcast_to_clients({
                                "event_type": "device_update",
                                "device": dev_record,
                            })
                            # 2. Secondary backwards-compatible event
                            await broadcast_to_clients({
                                "event_type": "pin_ble_relayed",
                                "pin_id": pin_id,
                                "relayed_by": device_id,
                                "device": dev_record,
                                "timestamp": now_str,
                            })
                        else:
                            print(f"[BLE-RELAY] Rejected presence for unregistered pin '{pin_id}' from mobile '{device_id}'. Only registered pins can relay telemetry.")

                # 2. BLE Relay: BLE Disconnection notification
                elif mtype == "ble_relay_disconnect":
                    telemetry_diagnostic_counters["ble_relay_disconnect_received"] += 1
                    pin_id = str(msg.get("pin_id", "")).strip().upper()
                    if pin_id in active_ble_relays and device_id in active_ble_relays[pin_id]:
                        active_ble_relays[pin_id].pop(device_id, None)
                    if pin_id in registered_devices:
                        dev_record = recalculate_pin_connection_state(pin_id)
                        now_str = datetime.now().strftime("%H:%M:%S")
                        dev_record["last_ble_seen"] = f"BLE Disconnected at {now_str}"
                        await broadcast_to_clients({"event_type": "device_update", "device": dev_record})

                # 3. BLE Relay: Text command (e.g. STREAM_END, PING, etc.)
                elif mtype == "ble_relay_command":
                    pin_id = str(msg.get("pin_id", "")).strip().upper()
                    cmd = str(msg.get("command", "")).strip()
                    if pin_id and cmd:
                        if cmd in ("STREAM_END", "STREAM_STOP"):
                            if is_pin_muted(pin_id):
                                relayed_audio_accumulators[pin_id] = bytearray()
                                continue
                            acc = relayed_audio_accumulators.get(pin_id)
                            if acc and len(acc) >= 4800:
                                final_pcm = bytes(acc)
                                relayed_audio_accumulators[pin_id] = bytearray()
                                asyncio.create_task(handle_completed_audio(pin_id, final_pcm, websocket, source="MOBILE_BLE_RELAY", relayed_by=device_id))
                            elif acc:
                                relayed_audio_accumulators[pin_id] = bytearray()
                        elif cmd.startswith("PING:"):
                            parts = cmd.split(":")
                            if len(parts) >= 2 and pin_id in registered_devices:
                                try:
                                    registered_devices[pin_id]["rssi"] = int(parts[1])
                                except Exception:
                                    pass
                            if len(parts) >= 3 and pin_id in registered_devices:
                                try:
                                    registered_devices[pin_id]["battery"] = int(parts[2])
                                except Exception:
                                    pass

                # 4. BLE Relay: Raw PCM audio chunks
                elif mtype == "ble_relay_audio":
                    pin_id = str(msg.get("pin_id", "")).strip().upper()
                    if is_pin_muted(pin_id):
                        relayed_audio_accumulators[pin_id] = bytearray()
                        continue
                    b64_data = msg.get("pcm_base64", "")
                    if pin_id and b64_data:
                        raw_pcm = base64.b64decode(b64_data)
                        acc = relayed_audio_accumulators.setdefault(pin_id, bytearray())
                        acc.extend(raw_pcm)
                        if registered_devices.get(pin_id, {}).get("state") != "STREAMING AUDIO (BLE RELAY)":
                            if pin_id in registered_devices:
                                registered_devices[pin_id]["state"] = "STREAMING AUDIO (BLE RELAY)"
                                registered_devices[pin_id]["ble_proximity"] = True
                                registered_devices[pin_id]["relayed_by"] = device_id
                                await broadcast_to_ui({"event_type": "device_update", "device": registered_devices[pin_id]})
                        if len(acc) >= 192000:
                            chunk = bytes(acc[:192000])
                            relayed_audio_accumulators[pin_id] = bytearray(acc[192000 - 32000:])
                            asyncio.create_task(handle_completed_audio(pin_id, chunk, websocket, source="MOBILE_BLE_RELAY", relayed_by=device_id))

                # 5. BLE Relay: Camera snapshot
                elif mtype == "ble_relay_snapshot":
                    pin_id = str(msg.get("pin_id", "")).strip().upper()
                    b64_jpeg = msg.get("jpeg_base64", "")
                    if pin_id and b64_jpeg:
                        jpeg_bytes = base64.b64decode(b64_jpeg)
                        await handle_received_snapshot(
                            pin_id, jpeg_bytes, source="MOBILE_BLE_RELAY", relayed_by=device_id,
                        )

                elif mtype == "set_pin_mute":
                    await set_pin_mute_state(
                        str(msg.get("pin_id") or ""),
                        bool(msg.get("muted", False)),
                    )

                # 6. Dashboard commands
                elif mtype in ("TRIGGER:DANGER", "CMD:CAPTURE_SNAPSHOT"):
                    user_role = device_info.get("role", "Teacher")
                    if user_role.lower() != "student":
                        print(f"[WS-MOBILE] Hardware command '{mtype}' authorized from {device_id} ({user_role}). Relaying to pins...")
                        for pin_ws in list(active_pins.keys()):
                            try:
                                await pin_ws.send_text(mtype)
                            except Exception:
                                pass
                    else:
                        print(f"[WS-MOBILE] Blocked unauthorized command '{mtype}' from student device {device_id}.")
            except Exception:
                pass
    except WebSocketDisconnect:
        pass
    except Exception as e:
        print(f"[WS-MOBILE] Connection error: {e}")
    finally:
        active_mobile_clients.pop(websocket, None)
        mobile_pairing_mgr.update_device_presence(device_id, conn_type)

        # Clean up all BLE relays from this disconnected mobile client
        affected_pins = [p for p, relays in list(active_ble_relays.items()) if device_id in relays]
        for p in affected_pins:
            active_ble_relays[p].pop(device_id, None)
            dev_record = recalculate_pin_connection_state(p)
            await broadcast_to_clients({"event_type": "device_update", "device": dev_record})

        await broadcast_to_ui({
            "event_type": "mobile_client_disconnected",
            "device_id": device_id
        })
        print(f"[WS-MOBILE] Mobile device '{device_id}' disconnected. Cleared relays for {len(affected_pins)} pins.")


async def pin_liveness_watchdog():
    """Runs every 3 seconds. Authoritatively verifies and updates pin connection states."""
    while True:
        await asyncio.sleep(3.0)
        try:
            now_ts = time.time()
            for dev_id in list(registered_devices.keys()):
                prev_dev = registered_devices.get(dev_id, {})
                prev_state = (prev_dev.get("online"), prev_dev.get("connection_source"), prev_dev.get("state"))
                dev = recalculate_pin_connection_state(dev_id, now_ts)
                new_state = (dev.get("online"), dev.get("connection_source"), dev.get("state"))
                if prev_state != new_state:
                    if not dev.get("online") and prev_state[0]:
                        now_str = datetime.now().strftime("%H:%M:%S")
                        dev["lastSeen"] = f"Disconnected at {now_str}"
                    await broadcast_to_clients({"event_type": "device_update", "device": dev})
                    print(f"[WATCHDOG] Pin {dev_id} state changed {prev_state} -> {new_state} (source={dev.get('connection_source')})")
        except Exception as e:
            print(f"[WATCHDOG] Error: {e}")

RECORDINGS_RETENTION_DAYS = int(os.getenv("RECORDINGS_RETENTION_DAYS", "30"))

async def periodic_recordings_cleanup():
    """Periodically purges audio recordings and snapshots older than RECORDINGS_RETENTION_DAYS."""
    while True:
        try:
            now = time.time()
            cutoff_sec = now - (RECORDINGS_RETENTION_DAYS * 86400)
            deleted_count = 0
            for folder in [AUDIO_RECORDINGS_DIR, SNAPSHOTS_RECORDINGS_DIR, UNCERTAIN_REVIEW_AUDIO_DIR]:
                if os.path.exists(folder):
                    for fname in os.listdir(folder):
                        fpath = os.path.join(folder, fname)
                        if os.path.isfile(fpath):
                            try:
                                if os.path.getmtime(fpath) < cutoff_sec:
                                    os.remove(fpath)
                                    deleted_count += 1
                            except Exception:
                                pass
            if deleted_count > 0:
                print(f"[CLEANUP] Purged {deleted_count} recording files older than {RECORDINGS_RETENTION_DAYS} days.")
        except Exception as e:
            print(f"[CLEANUP] Error during recordings cleanup: {e}")
        # Run cleanup every 12 hours
        await asyncio.sleep(43200)

def _is_parent_process_alive(parent_pid: int) -> bool:
    if parent_pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        SYNCHRONIZE = 0x00100000
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, parent_pid)
        if not handle:
            return False
        try:
            # WAIT_TIMEOUT (0x102) => process still running
            return kernel32.WaitForSingleObject(handle, 0) == 0x00000102
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(parent_pid, 0)
        return True
    except OSError:
        return False


async def _watch_parent_process(parent_pid: int):
    try:
        while True:
            await asyncio.sleep(0.5)
            if not _is_parent_process_alive(parent_pid):
                print(f"[SYS] Supervisor parent PID {parent_pid} exited. Triggering clean shutdown...")
                if uvicorn_server is not None:
                    uvicorn_server.should_exit = True
                break
    except asyncio.CancelledError:
        pass


@app.on_event("startup")
async def startup_event():
    # Capture FastAPI running event loop for thread-safe cross-thread scheduling
    global fastapi_event_loop, udp_discovery_transport
    fastapi_event_loop = asyncio.get_running_loop()
    print(f"[SYS] Captured FastAPI main event loop: {fastapi_event_loop}")
    await ordinary_speech_preview.start(port=PREVIEW_PORT_CFG)

    # Initialize previously paired devices and persisted incidents
    init_registered_devices_from_credentials()
    _hydrate_recent_incidents_from_store()

    loop = fastapi_event_loop
    try:
        udp_discovery_transport, _ = await loop.create_datagram_endpoint(
            lambda: DiscoveryProtocol(),
            local_addr=('0.0.0.0', UDP_DISCOVERY_PORT)
        )
        print(f"[UDP] Auto-discovery service listening on port {UDP_DISCOVERY_PORT}...")
    except Exception as udp_err:
        print(f"[WARN] UDP port {UDP_DISCOVERY_PORT} busy or unavailable ({udp_err}). Continuing without UDP discovery...")
    
    # Launch background watchdog and cleanup tasks
    _background_tasks.clear()
    _background_tasks.append(asyncio.create_task(pin_liveness_watchdog()))
    _background_tasks.append(asyncio.create_task(periodic_recordings_cleanup()))
    _background_tasks.append(asyncio.create_task(_drain_offline_archive()))

    parent_pid_str = os.environ.get("SECURELINK_PARENT_PID", "").strip()
    if parent_pid_str.isdigit() and int(parent_pid_str) > 0:
        _background_tasks.append(asyncio.create_task(_watch_parent_process(int(parent_pid_str))))

    # Launch USB Serial Device Manager for physical XIAO ESP32-S3 Sense
    print("[USB] Auto-starting SecureLink USB Serial Device Manager...")
    usb_mgr.start()

    print(f"[SYS] WebSocket Server active on port {SERVER_PORT} (UI: /ui | Pins: / | Mobile: /mobile)")
    print("[SYS] USB-Only Direct Pin Connection active!\n")

@app.on_event("shutdown")
async def shutdown_event():
    global udp_discovery_transport
    print("\n[SYS] Server shutting down. Closing sockets, USB Serial, and background tasks...")
    for task in list(_background_tasks):
        if not task.done():
            task.cancel()
    if _background_tasks:
        await asyncio.gather(*_background_tasks, return_exceptions=True)
    _background_tasks.clear()

    if udp_discovery_transport is not None:
        try:
            udp_discovery_transport.close()
        except Exception:
            pass
        udp_discovery_transport = None

    for client_ws in list(ui_clients) + list(active_pins.keys()) + list(active_mobile_clients.keys()):
        try:
            await asyncio.wait_for(client_ws.close(code=1001), timeout=0.5)
        except Exception:
            pass

    try:
        usb_mgr.stop()
    except Exception:
        pass
    try:
        await ordinary_speech_preview.stop()
    except Exception:
        pass
    try:
        await tunnel_mgr.stop()
    except Exception:
        pass
    if usb_audio_diagnostics.enabled:
        try:
            await asyncio.to_thread(usb_audio_diagnostics.close)
        except Exception:
            pass
    try:
        incident_store.close()
    except Exception:
        pass

# =========================================================================
# 7. AUDIO PROCESSING PIPELINE (ZERO-LATENCY DSP + OPTIONAL NSNet2 + WHISPER STT)
# =========================================================================
MIN_ASR_DURATION_SEC = 0.45
MIN_ASR_PCM_BYTES = int(MIN_ASR_DURATION_SEC * 16000 * 2)  # 14400 bytes (450ms)
PRE_WHISPER_HPF_HZ = 85.0  # 80-100 Hz HPF for collar/clothing rumble & breath pops
_PRE_WHISPER_HPF_SOS = signal.butter(
    2, PRE_WHISPER_HPF_HZ / (16000.0 / 2.0), btype="high", output="sos"
)
TARGET_RMS_DBFS = -16.0
TARGET_RMS_LINEAR = float(10.0 ** (TARGET_RMS_DBFS / 20.0))  # ~0.1585
DSP_MIN_NORM_PEAK = 0.01
DSP_MIN_NORM_RMS = 0.003
DSP_MAX_UPWARD_GAIN = 12.0
DSP_SOFT_LIMIT_KNEE = 0.85
PEAK_NORM_MIN_PEAK = 0.004
PEAK_NORM_TARGET_PEAK = 0.6
PEAK_NORM_MAX_GAIN = 20.0


def _apply_dc_and_hpf(audio_float: np.ndarray) -> np.ndarray:
    """Removes DC offset and applies an 85 Hz 2nd-order Butterworth high-pass filter."""
    if audio_float.size == 0:
        return audio_float.astype(np.float32)
    centered = audio_float.astype(np.float32) - np.float32(np.mean(audio_float))
    try:
        return signal.sosfilt(_PRE_WHISPER_HPF_SOS, centered).astype(np.float32)
    except Exception:
        return centered.astype(np.float32)


def _apply_bounded_peak_normalization(audio_float: np.ndarray) -> tuple[np.ndarray, float]:
    """Scale float32 audio toward PEAK_NORM_TARGET_PEAK with capped gain before NSNet2/Whisper."""
    if audio_float.size == 0:
        return audio_float.astype(np.float32), 1.0
    audio_f32 = audio_float.astype(np.float32)
    peak = float(np.max(np.abs(audio_f32)))
    if peak < PEAK_NORM_MIN_PEAK:
        return audio_f32, 1.0
    gain = float(min(PEAK_NORM_TARGET_PEAK / peak, PEAK_NORM_MAX_GAIN))
    normalized = np.clip(audio_f32 * np.float32(gain), -1.0, 1.0).astype(np.float32)
    return normalized, gain


def _normalize_rms_with_limiter(audio_float: np.ndarray) -> tuple[np.ndarray, float]:
    """Normalizes active speech RMS toward -16 dBFS with soft-knee peak limiting."""
    if audio_float.size == 0:
        return audio_float.astype(np.float32), 1.0

    peak = float(np.max(np.abs(audio_float)))
    rms = float(np.sqrt(np.mean(audio_float**2)))
    gain_scale = 1.0

    # Avoid boosting quiet room/fan noise floor when genuine acoustic energy is absent
    if peak >= DSP_MIN_NORM_PEAK and rms >= DSP_MIN_NORM_RMS:
        gain_scale = float(np.clip(TARGET_RMS_LINEAR / (rms + 1e-8), 0.1, DSP_MAX_UPWARD_GAIN))
        scaled = audio_float.astype(np.float32) * np.float32(gain_scale)
    else:
        scaled = audio_float.astype(np.float32)

    abs_scaled = np.abs(scaled)
    if np.any(abs_scaled > DSP_SOFT_LIMIT_KNEE):
        headroom = max(LIMIT_LEVEL - DSP_SOFT_LIMIT_KNEE, 1e-4)
        over_mask = abs_scaled > DSP_SOFT_LIMIT_KNEE
        limited = scaled.copy()
        excess = abs_scaled[over_mask] - DSP_SOFT_LIMIT_KNEE
        compressed = DSP_SOFT_LIMIT_KNEE + headroom * np.tanh(excess / headroom)
        limited[over_mask] = np.sign(scaled[over_mask]) * compressed
    else:
        limited = scaled

    limited = np.clip(limited, -LIMIT_LEVEL, LIMIT_LEVEL).astype(np.float32)
    return limited, gain_scale


_CURRENT_AUDIO_SOURCE: contextvars.ContextVar[str] = contextvars.ContextVar(
    "securelink_audio_source", default="UNKNOWN"
)


def _format_audio_source(source: Optional[str]) -> str:
    raw = (source or "").strip()
    upper = raw.upper()
    if upper == "USB":
        return "USB"
    if upper in ("ESP32_DIRECT", "WIFI", "WI-FI"):
        return "Wi-Fi"
    if upper == "MOBILE_BLE_RELAY":
        return "BLE-Relay"
    return raw or "UNKNOWN"


def process_audio_buffer(
    pcm_bytes: bytes,
    *,
    capture: AudioCapture | None = None,
    source: Optional[str] = None,
) -> tuple[TranscriptionResult, bytes]:
    """Applies DC removal, 85Hz HPF, bounded peak normalization, optional NSNet2 denoising, and Faster-Whisper ASR."""
    if len(pcm_bytes) < 3200:  # Less than 100ms
        return TranscriptionResult(
            status=TranscriptionStatus.NO_SPEECH,
            reason="Buffer shorter than 100ms"
        ), pcm_bytes

    if len(pcm_bytes) < MIN_ASR_PCM_BYTES:  # Drop ultra-short clips under 0.45s before Whisper
        if capture is not None:
            capture.unavailable_reason = "utterance below 0.45s minimum"
        return TranscriptionResult(
            status=TranscriptionStatus.NO_SPEECH,
            reason=f"Ultra-short clip shorter than {MIN_ASR_DURATION_SEC:.2f}s ({len(pcm_bytes) / 32000.0:.2f}s); dropped before Whisper"
        ), pcm_bytes

    duration_s = len(pcm_bytes) / 32000.0
    source_label = _format_audio_source(
        source if source is not None else _CURRENT_AUDIO_SOURCE.get()
    )

    # 1. Convert raw 16kHz 16-bit Mono PCM bytes to float32 NumPy array [-1.0, 1.0]
    audio_int16 = np.frombuffer(pcm_bytes, dtype=np.int16)
    audio_float = audio_int16.astype(np.float32) / 32768.0

    raw_peak = float(np.max(np.abs(audio_float)))
    raw_rms = float(np.sqrt(np.mean(audio_float**2)))
    dc_offset = float(np.mean(audio_float))

    # 2. DC offset removal + 85Hz high-pass filter (collar/clothing rumble & breath pops)
    audio_float = _apply_dc_and_hpf(audio_float)

    hpf_rms = float(np.sqrt(np.mean(audio_float**2)))
    hpf_peak = float(np.max(np.abs(audio_float)))

    # Drop pure electrical silence or dead mic line (peak < 0.003, raw ADC peak < 100)
    if hpf_peak < 0.003:
        if capture is not None:
            capture.unavailable_reason = "electrical silence gate before denoising"
        print(
            f"[AUDIO-HEALTH] source={source_label} duration_s={duration_s:.2f} "
            f"raw_rms={raw_rms:.4f} raw_peak={raw_peak:.4f} "
            f"post_dsp_rms=0.0000 post_dsp_peak=0.0000"
        )
        return TranscriptionResult(
            status=TranscriptionStatus.NO_SPEECH,
            reason=f"Electrical silence below threshold (Peak={hpf_peak:.4f} < 0.003)",
            audio_quality={
                "raw_peak": round(raw_peak, 4),
                "raw_rms": round(raw_rms, 4),
                "hpf_peak": round(hpf_peak, 4),
                "hpf_rms": round(hpf_rms, 4),
                "dc_offset": round(dc_offset, 5),
            }
        ), pcm_bytes

    # 3. Bounded Peak Normalization (before NSNet2 & Faster-Whisper VAD) so quiet PDM speech reaches normal level
    audio_float, gain_scale = _apply_bounded_peak_normalization(audio_float)

    # 4. Optional Server-side Denoising (disabled by default via ENABLE_NSNET2=false for A/B testing)
    if ENABLE_NSNET2 and has_nsnet2 and nsnet2_denoiser is not None:
        try:
            audio_float = nsnet2_denoiser.enhance(audio_float, fs=16000, strength=DENOISE_STRENGTH)
        except Exception as e:
            print(f"[WARN] NSNet2 inference error: {e}")
            if has_noisereduce:
                try:
                    audio_float = nr.reduce_noise(
                        y=audio_float,
                        sr=16000,
                        prop_decrease=0.65,
                        stationary=True,
                        n_std_thresh_stationary=1.5
                    )
                except Exception:
                    pass
    elif ENABLE_NSNET2 and has_noisereduce:
        try:
            audio_float = nr.reduce_noise(
                y=audio_float,
                sr=16000,
                prop_decrease=0.65,
                stationary=True,
                n_std_thresh_stationary=1.5
            )
        except Exception as e:
            print(f"[WARN] NoiseReduce error: {e}")

    audio_float = np.clip(np.asarray(audio_float, dtype=np.float32), -1.0, 1.0).astype(np.float32)
    if capture is not None:
        capture.snapshot("post_denoise_pre_gain", audio_float)
        capture.gain = gain_scale
    denoised_peak = float(np.max(np.abs(audio_float)))
    denoised_rms = float(np.sqrt(np.mean(audio_float**2)))

    post_norm_peak = denoised_peak
    post_norm_rms = denoised_rms

    # 5. Convert clean audio float back to 16-bit PCM bytes for playback in recordings
    clean_int16 = np.clip(audio_float * 32767.0, -32768, 32767).astype(np.int16)
    clean_pcm_bytes = clean_int16.tobytes()

    audio_quality = {
        "raw_peak": round(raw_peak, 4),
        "raw_rms": round(raw_rms, 4),
        "hpf_peak": round(hpf_peak, 4),
        "hpf_rms": round(hpf_rms, 4),
        "denoised_peak": round(denoised_peak, 4),
        "denoised_rms": round(denoised_rms, 4),
        "post_norm_peak": round(post_norm_peak, 4),
        "post_norm_rms": round(post_norm_rms, 4),
        "dsp_gain": round(gain_scale, 3),
        "dc_offset": round(dc_offset, 5),
        "nsnet2_enabled": bool(ENABLE_NSNET2 and has_nsnet2),
    }

    print(
        f"[AUDIO-HEALTH] source={source_label} duration_s={duration_s:.2f} "
        f"raw_rms={raw_rms:.4f} raw_peak={raw_peak:.4f} "
        f"post_dsp_rms={post_norm_rms:.4f} post_dsp_peak={post_norm_peak:.4f}"
    )

    # 6. Faster-Whisper Speech Recognition
    if not (has_whisper and whisper_model is not None):
        if capture is not None:
            capture.unavailable_reason = "Whisper model unavailable"
        return TranscriptionResult(
            status=TranscriptionStatus.NO_SPEECH,
            reason="Whisper model unavailable",
            audio_quality=audio_quality
        ), clean_pcm_bytes

    transcribe_kwargs = {
        "language": "tl",
        "initial_prompt": None,
        "beam_size": 5,
        "temperature": (0.0, 0.2, 0.4),
        "condition_on_previous_text": False,
        "no_speech_threshold": 0.60,
        "log_prob_threshold": -1.0,
        "compression_ratio_threshold": 2.4,
        "word_timestamps": False,
        "vad_parameters": dict(threshold=0.30, min_speech_duration_ms=150, min_silence_duration_ms=400),
    }
    if os.getenv("SECURELINK_USE_REVIEWED_HOTWORDS") != "0":
        try:
            hotwords = trainer_lexicon.get_hotwords(limit=25)
            if hotwords:
                transcribe_kwargs["hotwords"] = " ".join(hotwords)
        except Exception:
            logging.getLogger(__name__).warning("Training vocabulary unavailable for transcription")

    if capture is not None:
        capture.snapshot("whisper_input", audio_float)
    try:
        segments_gen, info = whisper_model.transcribe(
            audio_float,
            vad_filter=True,
            **transcribe_kwargs
        )
        segments = list(segments_gen)
    except Exception as e:
        print(f"[ERR] Whisper transcription error: {e}")
        return TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
            reason=f"Whisper transcription error: {e}",
            audio_quality=audio_quality
        ), clean_pcm_bytes

    if not segments:
        return TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIPTION_REJECTED if raw_peak >= 0.05 else TranscriptionStatus.NO_SPEECH,
            reason="No speech segments detected by VAD",
            audio_quality=audio_quality
        ), clean_pcm_bytes

    # 7. Segment-Level Validation
    valid_segments = []
    seg_reject_reasons = []
    for s in segments:
        txt = s.text.strip()
        if not txt:
            continue
        nsp = getattr(s, 'no_speech_prob', 0.0)
        alp = getattr(s, 'avg_logprob', 0.0)
        cr = getattr(s, 'compression_ratio', 1.0)

        if nsp >= 0.60:
            seg_reject_reasons.append(f"no_speech_prob={nsp:.3f} >= 0.60")
            continue
        if cr > 2.4:
            seg_reject_reasons.append(f"compression_ratio={cr:.2f} > 2.4")
            continue
        if alp < -1.40:
            seg_reject_reasons.append(f"avg_logprob={alp:.3f} < -1.40")
            continue

        valid_segments.append(s)

    if not valid_segments:
        reason_msg = "; ".join(seg_reject_reasons) if seg_reject_reasons else "All segments filtered by quality checks"
        return TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
            reason=reason_msg,
            audio_quality=audio_quality
        ), clean_pcm_bytes

    # 8. Fallback Rule: only force 'tl' if duration >= 2.5s and detected language is non-Philippine
    dur_sec = len(audio_float) / 16000.0
    detected_lang = getattr(info, 'language', 'tl')
    if detected_lang not in ('tl', 'en'):
        if dur_sec >= 2.5:
            print(f"[ASR] Auto-detected '{detected_lang}' on {dur_sec:.1f}s clip. Re-running with forced Tagalog ('tl')...")
            fallback_kwargs = dict(transcribe_kwargs)
            fallback_kwargs["language"] = "tl"
            try:
                fb_segments_gen, _ = whisper_model.transcribe(
                    audio_float,
                    vad_filter=True,
                    **fallback_kwargs
                )
                fb_segs = list(fb_segments_gen)
                fb_valid = [s for s in fb_segs if s.text.strip() and getattr(s, 'no_speech_prob', 0.0) < 0.60 and getattr(s, 'compression_ratio', 1.0) <= 2.4 and getattr(s, 'avg_logprob', 0.0) >= -1.40]
                if fb_valid:
                    valid_segments = fb_valid
            except Exception:
                pass
        else:
            return TranscriptionResult(
                status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
                reason=f"Discarded short noisy clip ({dur_sec:.1f}s) misdetected as '{detected_lang}'",
                audio_quality=audio_quality
            ), clean_pcm_bytes

    transcript = " ".join(s.text.strip() for s in valid_segments).strip()

    # 9. Word-Level Validation (Repetition loops, diversity, prompt-echo)
    words = [re.sub(r'[^a-zA-Z0-9ñÑ]', '', w.lower()) for w in re.split(r'[\s\-]+', transcript)]
    words = [w for w in words if w]

    if not words:
        return TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
            reason="Empty transcript after punctuation normalization",
            audio_quality=audio_quality
        ), clean_pcm_bytes

    # Filter standard mic-check & silence hallucinations
    clean_t = transcript.lower().strip().rstrip(".!?,")
    if clean_t in [
        "hello my check", "hello mic check", "mic check", "my check"
    ]:
        return TranscriptionResult(
            status=TranscriptionStatus.SPEECH_DETECTED,
            transcript=transcript,
            reason="Filtered benign mic-check phrase",
            audio_quality=audio_quality
        ), clean_pcm_bytes

    HALLUCINATION_ARTIFACTS = {
        "thank you", "you", "thanks", "salamat", "maraming salamat",
        "okay", "outro", "subtitles", "subtitle", "bye", "goodbye"
    }
    if clean_t in HALLUCINATION_ARTIFACTS:
        return TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
            transcript="",
            reason=f"Filtered hallucination artifact ('{clean_t}')",
            audio_quality=audio_quality
        ), clean_pcm_bytes

    # Check 1: Consecutive word repetition loop
    streak = 1
    max_streak = 1
    for idx in range(1, len(words)):
        if len(words[idx]) >= 3 and words[idx] == words[idx - 1]:
            streak += 1
            if streak > max_streak:
                max_streak = streak
        else:
            streak = 1
    if max_streak >= 4 or (max_streak >= 3 and len(words) <= 5):
        return TranscriptionResult(
            status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
            transcript=transcript,
            reason=f"Consecutive word repetition loop (streak={max_streak})",
            audio_quality=audio_quality
        ), clean_pcm_bytes

    # Check 2: Lexical diversity (unique words / total words < 0.35 on clips with >= 6 words)
    if len(words) >= 6:
        lexical_diversity = len(set(words)) / len(words)
        if lexical_diversity < 0.35:
            return TranscriptionResult(
                status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
                transcript=transcript,
                reason=f"Low lexical diversity loop (diversity={lexical_diversity:.2f} < 0.35)",
                audio_quality=audio_quality
            ), clean_pcm_bytes

    # Check 3: Token concentration (> 50% of words identical in clip with >= 4 words)
    if len(words) >= 4:
        from collections import Counter
        word_counts = Counter(words)
        most_common_word, count = word_counts.most_common(1)[0]
        if len(most_common_word) >= 3 and (count / len(words)) > 0.50:
            return TranscriptionResult(
                status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
                transcript=transcript,
                reason=f"High token concentration ('{most_common_word}' is {count}/{len(words)} tokens)",
                audio_quality=audio_quality
            ), clean_pcm_bytes

    # Check 4: Prompt-echo filter (if >= 50% of words match prompt echo vocabulary)
    if PROMPT_ECHO_WORDS and len(words) >= 2:
        echo_count = sum(1 for w in words if w in PROMPT_ECHO_WORDS)
        if (echo_count / len(words)) >= 0.50:
            return TranscriptionResult(
                status=TranscriptionStatus.TRANSCRIPTION_REJECTED,
                transcript=transcript,
                reason=f"Prompt-echo filter triggered ({echo_count}/{len(words)} prompt words)",
                audio_quality=audio_quality
            ), clean_pcm_bytes

    # Metrics calculation
    mean_logprob = float(np.mean([getattr(s, 'avg_logprob', 0.0) for s in valid_segments]))
    max_no_speech = float(np.max([getattr(s, 'no_speech_prob', 0.0) for s in valid_segments]))
    mean_cr = float(np.mean([getattr(s, 'compression_ratio', 1.0) for s in valid_segments]))

    metrics = {
        "avg_logprob": round(mean_logprob, 3),
        "no_speech_prob": round(max_no_speech, 3),
        "compression_ratio": round(mean_cr, 2),
        "num_segments": len(valid_segments),
        "detected_language": detected_lang
    }

    # 10. Borderline acoustic confidence check
    if mean_logprob < -1.10:
        return TranscriptionResult(
            status=TranscriptionStatus.UNCERTAIN_TRANSCRIPTION,
            transcript=transcript,
            reason=f"Borderline acoustic confidence (avg_logprob={mean_logprob:.3f} < -1.10)",
            metrics=metrics,
            audio_quality=audio_quality
        ), clean_pcm_bytes

    return TranscriptionResult(
        status=TranscriptionStatus.TRANSCRIBED,
        transcript=transcript,
        reason="Speech transcribed with high confidence",
        metrics=metrics,
        audio_quality=audio_quality
    ), clean_pcm_bytes


def _process_usb_audio_with_diagnostics(pcm_bytes: bytes) -> tuple[TranscriptionResult, bytes]:
    diagnostics = usb_audio_diagnostics
    capture = diagnostics.begin(pcm_bytes)
    if capture is None:
        return process_audio_buffer(pcm_bytes, source="USB")
    try:
        return process_audio_buffer(pcm_bytes, capture=capture, source="USB")
    finally:
        diagnostics.submit(capture)


def save_wav(pcm_bytes: bytes, filepath: str):
    """Saves 16kHz 16-bit PCM bytes to standard WAV format."""
    with wave.open(filepath, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2) # 16-bit
        wav_file.setframerate(16000)
        wav_file.writeframes(pcm_bytes)


def _save_ab_sample_wav(pcm_bytes: bytes, source: str, device_id: str) -> Optional[str]:
    """Saves raw 16kHz PCM16 ESP32_DIRECT/USB utterances as numbered WAVs when SAVE_AB_SAMPLES=true."""
    if not SAVE_AB_SAMPLES or source not in ("ESP32_DIRECT", "USB") or len(pcm_bytes) < 2:
        return None
    try:
        with _ab_sample_lock:
            os.makedirs(AB_SAMPLES_DIR, exist_ok=True)
            existing_nums: List[int] = []
            for entry in os.listdir(AB_SAMPLES_DIR):
                m = re.match(r"^(\d+)\.wav$", entry, re.IGNORECASE)
                if m:
                    existing_nums.append(int(m.group(1)))
            next_idx = max(existing_nums, default=0) + 1
            target_path = os.path.join(AB_SAMPLES_DIR, f"{next_idx:02d}.wav")
            save_wav(pcm_bytes, target_path)
        print(
            f"[AB-CAPTURE] Saved raw {source} sample #{next_idx:02d} "
            f"({len(pcm_bytes) / 32000.0:.2f}s, {len(pcm_bytes)}B) from {device_id} -> {target_path}"
        )
        return target_path
    except Exception as e:
        print(f"[AB-CAPTURE-WARN] Failed to save A/B sample: {e}")
        return None

# Global mutex for AI inference: guarantees single-pipeline execution for NSNet2, Whisper, and BERT
# Prevents concurrent thread race conditions, CUDA memory corruption, and out-of-memory errors
ai_inference_lock = asyncio.Lock()

UNCERTAIN_SHOUT_RMS_THRESHOLD = 0.15
UNCERTAIN_SHOUT_PEAK_THRESHOLD = 0.65
UNCERTAIN_SHOUT_PEAK_MIN_RMS = 0.08
UNCERTAIN_BORDERLINE_SCORE_THRESHOLD = 1.2
UNCERTAIN_BORDERLINE_BERT_PROB = 0.35
UNCERTAIN_SEVERE_KEYWORDS = ASR_SLIP_ALL_STEMS | {
    "kill", "stab", "shoot", "punch", "beat", "murder", "weapon", "knife", "gun",
    "kutsilyo", "baril", "gulpi", "gulpihin", "hampasin", "laslas", "laslasin", "sakalin",
}


def _has_uncertain_secondary_risk(
    normalized_transcript: str,
    score: float,
    category: str,
    assessment: Optional[Any],
    audio_rms: float,
    audio_peak: float,
    audio_quality: Optional[Dict[str, Any]] = None,
) -> tuple[bool, List[str]]:
    """
    Requires a secondary corroborating risk signal before escalating low-confidence
    ASR (UNCERTAIN_TRANSCRIPTION) to WARNING review instead of ORDINARY_CONVERSATION.
    """
    reasons: List[str] = []
    score_val = float(score)

    if (
        category != "Conversational"
        or score_val >= 2.0
        or bool(getattr(assessment, "human_review_required", False))
    ):
        reasons.append("context_engine_flagged")

    if score_val >= UNCERTAIN_BORDERLINE_SCORE_THRESHOLD:
        reasons.append(f"borderline_score({score_val:.2f})")

    ctx = getattr(assessment, "context", None) if assessment is not None else None
    if ctx is not None:
        probs = getattr(ctx, "model_probabilities", None)
        if isinstance(probs, dict) and probs:
            non_normal_prob = sum(float(probs.get(k, 0.0) or 0.0) for k in ("1", "2", "3"))
            if non_normal_prob >= UNCERTAIN_BORDERLINE_BERT_PROB:
                reasons.append(f"borderline_bert_prob({non_normal_prob:.2f})")
        elif (
            bool(getattr(ctx, "model_used", False))
            and getattr(ctx, "model_label", None) in (1, 2, 3)
            and float(getattr(ctx, "model_confidence", 0.0) or 0.0) >= UNCERTAIN_BORDERLINE_BERT_PROB
        ):
            reasons.append("borderline_bert_label")

    tokens = re.findall(r"[a-zñ]+", (normalized_transcript or "").lower())
    for tok in tokens:
        if tok in UNCERTAIN_SEVERE_KEYWORDS:
            reasons.append(f"partial_severe_keyword({tok})")
            break
        if (
            len(tok) >= 5
            and tok not in ASR_SLIP_BENIGN_EXCLUSIONS
            and any(_bounded_levenshtein_1(tok, stem) for stem in ASR_SLIP_ALL_STEMS)
        ):
            reasons.append(f"partial_severe_keyword({tok})")
            break

    aq = audio_quality if isinstance(audio_quality, dict) else {}
    effective_rms = max(float(audio_rms), float(aq.get("raw_rms", 0.0) or 0.0))
    effective_peak = max(float(audio_peak), float(aq.get("raw_peak", 0.0) or 0.0))
    if effective_rms >= UNCERTAIN_SHOUT_RMS_THRESHOLD or (
        effective_peak >= UNCERTAIN_SHOUT_PEAK_THRESHOLD
        and effective_rms >= UNCERTAIN_SHOUT_PEAK_MIN_RMS
    ):
        reasons.append(f"vocal_energy_spike(rms={effective_rms:.3f},peak={effective_peak:.3f})")

    return (len(reasons) > 0), reasons

async def _finalize_incident_record(
    *,
    device_id: str,
    source: str,
    relayed_by: Optional[str],
    websocket: Optional[WebSocket],
    dur_sec: float,
    audio_peak: float,
    infer_dur: float,
    pcm_to_save: bytes,
    transcript: str,
    original_transcript: str,
    normalized_transcript: str,
    score: float,
    category: str,
    intent: Optional[str],
    transcription_status: str,
    transcription_reason: Optional[str],
    confidence_metrics: Dict[str, Any],
    is_danger: bool,
    is_uncertain: bool,
    human_review_required: bool,
    review_status: str,
    stage1_score: float,
    stage1_level: str,
    gemini_outcome: Optional[GeminiVerificationOutcome],
    gate_reasons: List[str],
    matched_trainer_terms: Optional[List[Dict[str, Any]]] = None,
    archive_incident_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Dispatch TRIGGER:DANGER (only when verified DANGER), save WAV, persist SQLite incident, and broadcast."""
    if not is_uncertain:
        print(
            f"[FINAL TRANSCRIPT] ({device_id} via {source} in {infer_dur:.2f}s, dur={dur_sec:.2f}s, peak={audio_peak:.2f}) "
            f"-> \"{transcript}\""
        )
    # An old archive cannot be corroborated by a snapshot of the present moment.
    if is_danger and archive_incident_id is None:
        print(f"[THREAT] DANGER grade detected! Dispatching TRIGGER:DANGER to {device_id} (source: {source})...")
        if source == "USB":
            try:
                delivered = usb_mgr.send_danger_trigger(device_id)
                if not delivered:
                    print(f"[THREAT-WARN] USB TRIGGER:DANGER failed or unavailable for {device_id}; continuing with WAV save and UI broadcast.")
            except Exception as usb_err:
                print(f"[THREAT-WARN] USB TRIGGER:DANGER exception for {device_id}: {usb_err}; continuing with WAV save and UI broadcast.")
        elif source == "MOBILE_BLE_RELAY":
            if websocket is not None:
                try:
                    await websocket.send_text(json.dumps({
                        "event_type": "trigger_danger",
                        "type": "trigger_danger",
                        "pin_id": device_id
                    }))
                except Exception as e:
                    print(f"[THREAT] Error notifying mobile relay: {e}")
        else:
            if websocket is not None:
                try:
                    await websocket.send_text("TRIGGER:DANGER")
                except Exception as e:
                    print(f"[THREAT] Error sending direct TRIGGER:DANGER: {e}")

        for pin_ws, p_id in list(active_pins.items()):
            if p_id == device_id and pin_ws != websocket:
                try:
                    await pin_ws.send_text("TRIGGER:DANGER")
                except Exception:
                    pass

    incident_id = archive_incident_id or _generate_incident_id()
    if archive_incident_id is None:
        if device_id in registered_devices:
            registered_devices[device_id]["latest_incident_id"] = incident_id
        else:
            registered_devices[device_id] = {
                "latest_incident_id": incident_id,
                "state": "ANALYZING SPEECH",
                "online": (source in ("ESP32_DIRECT", "USB")),
            }

    wav_filename = f"{incident_id}.wav"
    primary_ip = get_primary_ip()
    active_tunnel = get_active_tunnel_url()
    base_audio = active_tunnel if active_tunnel else f"http://{primary_ip}:8080"

    audio_token_hash: Optional[str] = None
    if is_uncertain:
        wav_path = os.path.join(UNCERTAIN_REVIEW_AUDIO_DIR, wav_filename)
        await asyncio.to_thread(save_wav, pcm_to_save, wav_path)
        audio_token = _register_authorized_review_audio(incident_id, wav_filename, device_id)
        audio_token_hash = hashlib.sha256(audio_token.encode("utf-8")).hexdigest()
        audio_review_path = f"/api/review/audio/{incident_id}?token={audio_token}"
        audio_url = f"{base_audio}{audio_review_path}"
        local_audio_url = f"http://127.0.0.1:8080{audio_review_path}"
        lan_audio_url = f"http://{primary_ip}:8080{audio_review_path}"
        audio_authorized = True
        avg_lp = confidence_metrics.get("avg_logprob")
        print(
            f"[ASR-REVIEW] Routed {incident_id} ({device_id} via {source}, "
            f"status={transcription_status}, avg_logprob={avg_lp}) for human review"
        )
    else:
        wav_path = os.path.join(AUDIO_RECORDINGS_DIR, wav_filename)
        # Save the clean, denoised audio to WAV so playback is crystal-clear and fan-free
        await asyncio.to_thread(save_wav, pcm_to_save, wav_path)
        audio_review_path = None
        audio_url = f"{base_audio}/recordings/audio/{wav_filename}"
        local_audio_url = f"http://127.0.0.1:8080/recordings/audio/{wav_filename}"
        lan_audio_url = f"http://{primary_ip}:8080/recordings/audio/{wav_filename}"
        audio_authorized = False

    level_str = (
        "DANGER" if is_danger
        else ("THREAT" if float(score) >= 4.0 else ("WARNING" if float(score) >= 2.0 else "NORMAL"))
    )
    gemini_meta = (
        gemini_outcome.to_metadata_dict()
        if gemini_outcome is not None
        else skipped_stage2_metadata(gate_reasons)
    )
    incident_payload = {
        "event_type": "incident",
        "id": incident_id,
        "device_id": device_id,
        "score": float(score),
        "level": level_str,
        "category": category,
        "intent": intent,
        "transcript": transcript,
        "original_transcript": original_transcript,
        "normalized_transcript": normalized_transcript,
        "transcription_status": transcription_status,
        "transcription_reason": transcription_reason,
        "confidence": confidence_metrics,
        "human_review_required": human_review_required,
        "review_status": review_status,
        "reviewer_notes": "",
        "reviewed_by": None,
        "reviewed_at": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "audio": True,
        "audio_authorized": audio_authorized,
        "audio_url": audio_url,
        "local_audio_url": local_audio_url,
        "lan_audio_url": lan_audio_url,
        "audio_file": wav_filename,
        "video": is_danger and archive_incident_id is None,
        "duration": f"00:{max(1, int(dur_sec)):02d}",
        "source": source,
        "relayed_by": relayed_by,
        "stage1_score": float(stage1_score),
        "stage1_level": stage1_level,
        **({"matched_trainer_terms": [str(m.get("term")) for m in matched_trainer_terms if m.get("term")]} if matched_trainer_terms else {}),
        **gemini_meta,
    }
    if audio_review_path is not None:
        incident_payload["audio_review_url"] = audio_review_path

    try:
        incident_payload = incident_store.save_incident(
            incident_payload,
            audio_token_hash=audio_token_hash,
        )
    except Exception as store_err:
        if archive_incident_id is not None:
            raise  # Keep raw clip in durable inbox; retry stable incident identity.
        print(f"[STORE-WARN] Failed to persist incident {incident_id}: {store_err}")

    recent_incidents.append(incident_payload)
    if is_uncertain:
        recent_uncertain_reviews.append(incident_payload)
    await broadcast_to_ui(incident_payload)
    return incident_payload


async def handle_completed_audio(
    device_id: str,
    pcm_bytes: bytes,
    websocket: Optional[WebSocket] = None,
    source: str = "ESP32_DIRECT",
    relayed_by: Optional[str] = None,
    *,
    archive_incident_id: Optional[str] = None,
):
    """Processes accumulated speech audio buffer, runs Faster-Whisper + BERT, and updates UI."""
    if is_pin_muted(device_id):
        if archive_incident_id is not None:
            raise RuntimeError("Archive deferred while pin is muted")
        print(f"[AUDIO-MUTE] Ignoring audio from muted pin '{device_id}' ({len(pcm_bytes)} bytes, source={source}).")
        if device_id in registered_devices:
            registered_devices[device_id]["muted"] = True
            if registered_devices[device_id].get("online"):
                registered_devices[device_id]["state"] = "MIC MUTED"
        return
    if len(pcm_bytes) < 4800: # Less than 150ms
        if source == "USB" and usb_audio_diagnostics.enabled:
            capture = usb_audio_diagnostics.begin(pcm_bytes)
            if capture is not None:
                capture.unavailable_reason = "utterance below the 150 ms processing minimum"
                usb_audio_diagnostics.submit(capture)
        if device_id in registered_devices:
            now_str = datetime.now().strftime("%H:%M:%S")
            if source == "USB":
                is_still_connected = usb_mgr.is_authenticated and (usb_mgr.device_id == device_id)
                registered_devices[device_id]["online"] = is_still_connected
                registered_devices[device_id]["connection_source"] = "USB"
                registered_devices[device_id]["state"] = "VAD ARMED" if is_still_connected else "OFFLINE"
                registered_devices[device_id]["lastSeen"] = f"Active via USB at {now_str}" if is_still_connected else f"Disconnected at {now_str}"
            elif source == "ESP32_DIRECT":
                is_still_connected = any(d_id == device_id for d_id in active_pins.values())
                registered_devices[device_id]["online"] = is_still_connected
                registered_devices[device_id]["state"] = "VAD ARMED" if is_still_connected else "OFFLINE"
                registered_devices[device_id]["lastSeen"] = f"Active at {now_str}" if is_still_connected else f"Disconnected at {now_str}"
            else:
                if registered_devices[device_id].get("state") in ("ANALYZING SPEECH", "STREAMING AUDIO (BLE RELAY)"):
                    registered_devices[device_id]["state"] = "STANDBY"
                registered_devices[device_id]["last_ble_seen"] = f"Relayed speech at {now_str}"
            await broadcast_to_ui({"event_type": "device_update", "device": registered_devices[device_id]})
        return

    if len(pcm_bytes) % 2 != 0:
        print(f"[ASR-WARN] {device_id} ({source}) odd PCM payload ({len(pcm_bytes)} bytes); trimming 1 byte for int16 alignment.")
        pcm_bytes = pcm_bytes[:-1]

    if SAVE_AB_SAMPLES and source in ("ESP32_DIRECT", "USB"):
        await asyncio.to_thread(_save_ab_sample_wav, pcm_bytes, source, device_id)

    dur_sec = len(pcm_bytes) / 32000.0
    audio_int16 = np.frombuffer(pcm_bytes, dtype=np.int16)
    audio_float_norm = audio_int16.astype(np.float32) / 32768.0
    audio_peak = float(np.max(np.abs(audio_float_norm)))
    audio_rms = float(np.sqrt(np.mean(audio_float_norm**2)))

    if source == "USB":
        usb_mgr.audio_analyzing = True
        usb_mgr.vad_state = "ANALYZING SPEECH"

    if archive_incident_id is None and device_id in registered_devices:
        registered_devices[device_id]["state"] = "ANALYZING SPEECH"
        if source == "USB":
            registered_devices[device_id]["online"] = True
            registered_devices[device_id]["connection_source"] = "USB"
            registered_devices[device_id]["lastSeen"] = "USB Whisper inferencing..."
        elif source == "ESP32_DIRECT":
            registered_devices[device_id]["online"] = True
            registered_devices[device_id]["lastSeen"] = "Whisper inferencing..."
        else:
            registered_devices[device_id]["last_ble_seen"] = "Relayed Whisper inferencing..."
        await broadcast_to_ui({"event_type": "device_update", "device": registered_devices[device_id]})

    transcript = ""
    try:
        async with ai_inference_lock:
            t_infer_start = time.time()
            processor = (
                _process_usb_audio_with_diagnostics
                if source == "USB" and usb_audio_diagnostics.enabled else process_audio_buffer
            )
            source_tok = _CURRENT_AUDIO_SOURCE.set(source)
            try:
                result, clean_pcm = await asyncio.to_thread(processor, pcm_bytes)
            finally:
                _CURRENT_AUDIO_SOURCE.reset(source_tok)
            infer_dur = time.time() - t_infer_start

            is_uncertain = (result.status == TranscriptionStatus.UNCERTAIN_TRANSCRIPTION)
            if result.status in (TranscriptionStatus.TRANSCRIBED, TranscriptionStatus.UNCERTAIN_TRANSCRIPTION) and result.transcript:
                original_transcript = result.transcript
                transcript = original_transcript
                normalized_transcript = _normalize_transcript_for_analysis(original_transcript)
                eval_result = await asyncio.to_thread(
                    context_engine.evaluate,
                    original_transcript,
                    device_id=device_id,
                    transcription_result=result,
                )
                score, category = eval_result
                assessment = eval_result if hasattr(eval_result, "level") else None
                stage1_score = float(score)
                ctx = getattr(assessment, "context", None) if assessment is not None else None
                bert_used = bool(getattr(ctx, "model_used", False)) if ctx is not None else False
                bert_label = getattr(ctx, "model_label", None) if ctx is not None else None
                bert_conf = getattr(ctx, "model_confidence", None) if ctx is not None else None
                bert_suspicious_prob = extract_bert_suspicious_prob(assessment)
                stage1_level = (
                    getattr(assessment, "level", "UNKNOWN")
                    if assessment is not None
                    else (
                        "DANGER" if stage1_score >= 8.0
                        else ("THREAT" if stage1_score >= 4.0 else ("WARNING" if stage1_score >= 2.0 else "NORMAL"))
                    )
                )

                is_harmful = (category != "Conversational") or (stage1_score >= 2.0)
                matched_trainer_terms = trainer_lexicon.match_transcript(
                    original_transcript,
                    normalized_transcript,
                )
                has_matched_trainer_term = len(matched_trainer_terms) > 0
                uncertain_risk_reasons: List[str] = []
                should_escalate_uncertain = False
                if is_uncertain:
                    uncertain_has_risk, uncertain_risk_reasons = _has_uncertain_secondary_risk(
                        normalized_transcript=normalized_transcript,
                        score=stage1_score,
                        category=category,
                        assessment=assessment,
                        audio_rms=audio_rms,
                        audio_peak=audio_peak,
                        audio_quality=result.audio_quality,
                    )
                    should_escalate_uncertain = uncertain_has_risk

                should_verify, gate_reasons = gemini_verifier.should_invoke(
                    duration_sec=dur_sec,
                    audio_rms=audio_rms,
                    audio_peak=audio_peak,
                    stage1_level=str(stage1_level),
                    stage1_score=stage1_score,
                    stage1_category=category,
                    is_harmful=is_harmful,
                    should_escalate_uncertain=should_escalate_uncertain,
                    bert_suspicious_prob=bert_suspicious_prob,
                    audio_quality=result.audio_quality,
                    matched_trainer_terms=matched_trainer_terms,
                )

                if source == "ESP32_DIRECT":
                    # Preserve privacy: never echo ordinary/benign speech text to stdout logs
                    transcript_info = (
                        f'transcript="{original_transcript}"'
                        if (is_harmful or should_escalate_uncertain or has_matched_trainer_term)
                        else f"transcript_chars={len(original_transcript)}"
                    )
                    risk_info = f" secondary_risk={uncertain_risk_reasons}" if is_uncertain else ""
                    trainer_info = (
                        f" trainer_matches={[m.get('term') for m in matched_trainer_terms]}"
                        if has_matched_trainer_term
                        else ""
                    )
                    print(
                        f"[WIFI-DEBUG] ({device_id}) pcm_bytes={len(pcm_bytes)} dur={dur_sec:.2f}s "
                        f"peak={audio_peak:.4f} rms={audio_rms:.4f} status={result.status.value} "
                        f"v4_score={stage1_score:.2f} v4_level={stage1_level} category={category} "
                        f"bert_used={bert_used} bert_label={bert_label} bert_conf={bert_conf} "
                        f"stage2_gate={should_verify}{trainer_info}{risk_info} {transcript_info}"
                    )

                if (not should_verify) and (not should_escalate_uncertain) and (not is_harmful):
                    if is_uncertain:
                        print(
                            f"[ASR-ORDINARY] ({device_id} via {source}) Low-confidence utterance discarded as "
                            f"ORDINARY_CONVERSATION (no secondary risk indicator; peak={audio_peak:.3f}, rms={audio_rms:.3f})."
                        )
                    ordinary_speech_preview.publish(original_transcript, "Conversational", stage1_score)
                    transcript = ""
                    return

                gemini_outcome: Optional[GeminiVerificationOutcome] = None
                if should_verify:
                    custom_slang_lexicon = trainer_lexicon.get_flagged_entries()
                    gemini_outcome = await asyncio.to_thread(
                        gemini_verifier.verify_audio,
                        device_id=device_id,
                        pcm_bytes=pcm_bytes,
                        whisper_transcript=original_transcript,
                        stage1_level=str(stage1_level),
                        stage1_score=stage1_score,
                        stage1_category=category,
                        bert_label=bert_label,
                        bert_confidence=bert_conf,
                        bert_suspicious_prob=bert_suspicious_prob,
                        audio_rms=audio_rms,
                        audio_peak=audio_peak,
                        duration_sec=dur_sec,
                        gate_reasons=gate_reasons,
                        custom_slang_lexicon=custom_slang_lexicon,
                        matched_trainer_terms=matched_trainer_terms,
                    )
                    await broadcast_to_ui({
                        "event_type": "gemini_health_update",
                        "gemini_health": gemini_verifier.get_health(),
                    })

                if gemini_outcome is not None and gemini_outcome.verified and gemini_outcome.result is not None:
                    g_res = gemini_outcome.result
                    effective_transcript = g_res.gemini_transcript.strip() or original_transcript
                    if g_res.decision in ("NORMAL", "SAFE"):
                        print(
                            f"[GEMINI-STAGE2] ({device_id} via {source}) Verified NORMAL "
                            f"(model={gemini_outcome.model_used}, tone={g_res.voice_tone}, conf={g_res.confidence:.2f})"
                        )
                        ordinary_speech_preview.publish(
                            effective_transcript,
                            "Conversational",
                            0.0,
                            stage2=gemini_outcome.to_metadata_dict()["stage2"],
                        )
                        transcript = ""
                        return
                    if g_res.decision == "WARNING":
                        is_danger = False
                        score = round(min(max(stage1_score, 2.5), 3.9), 1)
                        if category == "Conversational":
                            category = (
                                str(matched_trainer_terms[0].get("category") or "School-Flagged Custom Slang")
                                if has_matched_trainer_term
                                else "Gemini Tone Verification (Warning)"
                            )
                        human_review_required = True
                        review_status = "PENDING_REVIEW"
                        transcript = effective_transcript
                        print(
                            f"[GEMINI-STAGE2] ({device_id} via {source}) Verified WARNING "
                            f"(model={gemini_outcome.model_used}, tone={g_res.voice_tone}, conf={g_res.confidence:.2f}, reason={g_res.context_reason})"
                        )
                    elif g_res.decision == "THREAT":
                        is_danger = False
                        score = round(min(max(stage1_score, 5.5), 7.8), 1)
                        if category == "Conversational":
                            category = (
                                str(matched_trainer_terms[0].get("category") or "School-Flagged Custom Slang")
                                if has_matched_trainer_term
                                else "Gemini Tone Verification (Threat)"
                            )
                        human_review_required = True
                        review_status = "PENDING_REVIEW"
                        transcript = effective_transcript
                        print(
                            f"[GEMINI-STAGE2] ({device_id} via {source}) Verified THREAT "
                            f"(model={gemini_outcome.model_used}, tone={g_res.voice_tone}, conf={g_res.confidence:.2f}, reason={g_res.context_reason})"
                        )
                    else:
                        is_danger = True
                        score = round(max(stage1_score, 8.5), 1)
                        if category in ("Conversational", "Acoustic Spike") or "(Uncertain)" in category:
                            category = (
                                str(matched_trainer_terms[0].get("category") or "Verified Physical Threat / Distress")
                                if has_matched_trainer_term
                                else "Verified Physical Threat / Distress"
                            )
                        human_review_required = bool(getattr(assessment, "human_review_required", False))
                        review_status = "PENDING_REVIEW" if human_review_required else "NONE"
                        transcript = effective_transcript
                        print(
                            f"[GEMINI-STAGE2] ({device_id} via {source}) Confirmed DANGER "
                            f"(model={gemini_outcome.model_used}, tone={g_res.voice_tone}, conf={g_res.confidence:.2f}, reason={g_res.context_reason})"
                        )
                else:
                    if (not should_escalate_uncertain) and (not is_harmful) and (not has_matched_trainer_term):
                        stage2_fallback = (
                            gemini_outcome.to_metadata_dict()["stage2"]
                            if gemini_outcome is not None
                            else None
                        )
                        ordinary_speech_preview.publish(
                            original_transcript,
                            "Conversational",
                            stage1_score,
                            stage2=stage2_fallback,
                        )
                        transcript = ""
                        return
                    if should_escalate_uncertain:
                        # Uncertain transcripts with secondary risk route for human review and are strictly capped < DANGER.
                        score = round(min(max(stage1_score, 2.0), 6.5), 1)
                        if category == "Conversational":
                            category = "Uncertain Transcription (Needs Review)"
                        elif "(Uncertain)" not in category:
                            category = f"{category} (Uncertain)"
                        is_danger = False
                        human_review_required = True
                        review_status = "PENDING_REVIEW"
                    elif has_matched_trainer_term and not is_harmful:
                        score = 3.0
                        if category == "Conversational":
                            category = str(
                                matched_trainer_terms[0].get("category") or "School-Flagged Custom Slang"
                            )
                        is_danger = False
                        human_review_required = True
                        review_status = "PENDING_REVIEW"
                    else:
                        score = stage1_score
                        is_danger = score >= 8.0
                        human_review_required = bool(getattr(assessment, "human_review_required", False))
                        review_status = "PENDING_REVIEW" if human_review_required else "NONE"

                await _finalize_incident_record(
                    device_id=device_id,
                    source=source,
                    relayed_by=relayed_by,
                    websocket=websocket,
                    dur_sec=dur_sec,
                    audio_peak=audio_peak,
                    infer_dur=infer_dur,
                    pcm_to_save=clean_pcm,
                    transcript=transcript,
                    original_transcript=original_transcript,
                    normalized_transcript=normalized_transcript,
                    score=float(score),
                    category=category,
                    intent=assessment.intent.value if assessment is not None else None,
                    transcription_status=result.status.value,
                    transcription_reason=result.reason,
                    confidence_metrics=dict(result.metrics or {}),
                    is_danger=is_danger,
                    is_uncertain=is_uncertain,
                    human_review_required=human_review_required,
                    review_status=review_status,
                    stage1_score=stage1_score,
                    stage1_level=str(stage1_level),
                    gemini_outcome=gemini_outcome,
                    gate_reasons=gate_reasons,
                    matched_trainer_terms=matched_trainer_terms,
                    archive_incident_id=archive_incident_id,
                )
            else:
                transcript = ""
                should_verify, gate_reasons = gemini_verifier.should_invoke(
                    duration_sec=dur_sec,
                    audio_rms=audio_rms,
                    audio_peak=audio_peak,
                    stage1_level="NORMAL",
                    stage1_score=0.0,
                    stage1_category="Acoustic Spike",
                    is_harmful=False,
                    should_escalate_uncertain=False,
                    bert_suspicious_prob=None,
                    audio_quality=result.audio_quality,
                )
                gemini_outcome = None
                if should_verify:
                    gemini_outcome = await asyncio.to_thread(
                        gemini_verifier.verify_audio,
                        device_id=device_id,
                        pcm_bytes=pcm_bytes,
                        whisper_transcript="",
                        stage1_level="NORMAL",
                        stage1_score=0.0,
                        stage1_category="Acoustic Spike",
                        audio_rms=audio_rms,
                        audio_peak=audio_peak,
                        duration_sec=dur_sec,
                        gate_reasons=gate_reasons,
                        custom_slang_lexicon=trainer_lexicon.get_flagged_entries(),
                    )
                    await broadcast_to_ui({
                        "event_type": "gemini_health_update",
                        "gemini_health": gemini_verifier.get_health(),
                    })

                if (
                    gemini_outcome is not None
                    and gemini_outcome.verified
                    and gemini_outcome.result is not None
                    and gemini_outcome.result.decision in ("WARNING", "THREAT", "DANGER")
                ):
                    g_res = gemini_outcome.result
                    is_danger = (g_res.decision == "DANGER")
                    score = 8.5 if is_danger else (5.5 if g_res.decision == "THREAT" else 3.2)
                    category = (
                        "Verified Acoustic Distress / Threat"
                        if is_danger
                        else ("Acoustic Verbal Threat (Review)" if g_res.decision == "THREAT" else "Acoustic Distress (Warning)")
                    )
                    transcript = g_res.gemini_transcript.strip() or "[Acoustic Distress / Shouting Detected]"
                    pcm_to_save = clean_pcm if len(clean_pcm) >= 2 else pcm_bytes
                    print(
                        f"[GEMINI-STAGE2] ({device_id} via {source}) Acoustic spike verified {g_res.decision} "
                        f"(model={gemini_outcome.model_used}, tone={g_res.voice_tone}, conf={g_res.confidence:.2f})"
                    )
                    await _finalize_incident_record(
                        device_id=device_id,
                        source=source,
                        relayed_by=relayed_by,
                        websocket=websocket,
                        dur_sec=dur_sec,
                        audio_peak=audio_peak,
                        infer_dur=infer_dur,
                        pcm_to_save=pcm_to_save,
                        transcript=transcript,
                        original_transcript=transcript,
                        normalized_transcript=_normalize_transcript_for_analysis(transcript),
                        score=score,
                        category=category,
                        intent=None,
                        transcription_status=result.status.value,
                        transcription_reason=result.reason,
                        confidence_metrics=dict(result.metrics or {}),
                        is_danger=is_danger,
                        is_uncertain=False,
                        human_review_required=(not is_danger),
                        review_status="NONE" if is_danger else "PENDING_REVIEW",
                        stage1_score=0.0,
                        stage1_level="NORMAL",
                        gemini_outcome=gemini_outcome,
                        gate_reasons=gate_reasons,
                        archive_incident_id=archive_incident_id,
                    )
                else:
                    if gemini_outcome is not None and gemini_outcome.verified and gemini_outcome.result is not None:
                        print(
                            f"[GEMINI-STAGE2] ({device_id} via {source}) Acoustic spike verified NORMAL "
                            f"(model={gemini_outcome.model_used}, tone={gemini_outcome.result.voice_tone})"
                        )
                    print(f"[ASR] ({device_id} via {source} in {infer_dur:.2f}s) Audio ({dur_sec:.2f}s, peak={audio_peak:.2f}) -> Status: {result.status.value}")
                    if source == "ESP32_DIRECT":
                        print(
                            f"[WIFI-DEBUG] ({device_id}) pcm_bytes={len(pcm_bytes)} dur={dur_sec:.2f}s "
                            f"peak={audio_peak:.4f} status={result.status.value} reason={result.reason}"
                        )
    except Exception as infer_err:
        print(f"[ASR-ERR] handle_completed_audio failed for {device_id} (source={source}): {infer_err}")
        traceback.print_exc()
        raise
    finally:
        if source == "USB":
            is_still_connected = bool(usb_mgr.is_authenticated and (usb_mgr.device_id == device_id))
            usb_mgr.audio_analyzing = False
            usb_mgr.vad_state = "VAD ARMED" if is_still_connected else "OFFLINE"

        if archive_incident_id is None and device_id in registered_devices:
            now_str = datetime.now().strftime("%H:%M:%S")
            if source == "USB":
                is_still_connected = bool(usb_mgr.is_authenticated and (usb_mgr.device_id == device_id))
                registered_devices[device_id]["online"] = is_still_connected
                registered_devices[device_id]["connection_source"] = "USB"
                if registered_devices[device_id].get("state") == "ANALYZING SPEECH":
                    registered_devices[device_id]["state"] = "VAD ARMED" if is_still_connected else "OFFLINE"
                if is_still_connected:
                    registered_devices[device_id]["lastSeen"] = f'Heard: "{transcript[:25]}..."' if transcript else f"Active via USB at {now_str}"
                else:
                    registered_devices[device_id]["lastSeen"] = f"Disconnected at {now_str}"
            elif source == "ESP32_DIRECT":
                is_still_connected = any(d_id == device_id for d_id in active_pins.values())
                registered_devices[device_id]["online"] = is_still_connected
                if registered_devices[device_id].get("state") == "ANALYZING SPEECH":
                    registered_devices[device_id]["state"] = "VAD ARMED" if is_still_connected else "OFFLINE"
                if is_still_connected:
                    registered_devices[device_id]["lastSeen"] = f'Heard: "{transcript[:25]}..."' if transcript else f"Active at {now_str}"
                else:
                    registered_devices[device_id]["lastSeen"] = f"Disconnected at {now_str}"
            else:
                if registered_devices[device_id].get("state") == "ANALYZING SPEECH":
                    registered_devices[device_id]["state"] = "STANDBY"
                registered_devices[device_id]["last_ble_seen"] = f"Relayed speech finished at {now_str}"

            try:
                await broadcast_to_ui({"event_type": "device_update", "device": registered_devices[device_id]})
            except Exception as bcast_err:
                print(f"[ASR-WARN] Failed to broadcast device_update for {device_id} in cleanup: {bcast_err}")
            except Exception as bcast_err:
                print(f"[UI-WARN] Failed to broadcast final device state for {device_id}: {bcast_err}")

# =========================================================================
# 8. PHYSICAL PIN WEBSOCKET ENDPOINT (AUDIO STREAM & DANGER TRIGGER)
# =========================================================================
@app.websocket("/")
async def pin_websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    
    # Consistent device ID: prioritize explicit query param (?device_id=PIN-001) or header (for Cloudflare Tunnel)
    explicit_dev_id = websocket.query_params.get("device_id") or websocket.headers.get("x-device-id")
    if explicit_dev_id:
        device_id = explicit_dev_id.strip().upper()
    else:
        cf_ip = websocket.headers.get("cf-connecting-ip") or websocket.headers.get("x-forwarded-for")
        if cf_ip:
            ip_clean = cf_ip.split(",")[0].strip()
            pin_suffix = ip_clean.split(".")[-1].zfill(3) if "." in ip_clean else "001"
            device_id = f"PIN-{pin_suffix}"
        else:
            client_host = websocket.client.host if (websocket.client and websocket.client.host) else "001"
            pin_suffix = client_host.split(".")[-1].zfill(3) if "." in client_host else "001"
            device_id = f"PIN-{pin_suffix}"
    
    # Authenticate device using cryptographically registered token
    device_token = websocket.query_params.get("token") or websocket.headers.get("x-device-token") or websocket.headers.get("X-Device-Token")
    client_ip = (
        websocket.headers.get("cf-connecting-ip")
        or websocket.headers.get("x-forwarded-for")
        or (websocket.client.host if websocket.client else "unknown")
    )
    print(f"[WS-PIN] Accepted socket for '{device_id}' from {client_ip} (token_supplied={'yes' if device_token else 'no'}).")

    socket_registered = False
    audio_accumulator = bytearray()
    wifi_stream_start_ts: Optional[float] = None

    try:
        now = time.time()
        is_authenticated = False
        is_pending_promotion = False
        pending_info = None
        auth_failure_reason = "OK"

        async with pin_registration_lock:
            cleanup_expired_pending_registrations()
            if device_id in pending_registrations:
                pending_entry = pending_registrations[device_id]
                expected_hash = pending_entry.get("token_hash", "")
                if device_token and secrets.compare_digest(expected_hash, hash_device_token(device_token)):
                    is_authenticated = True
                    is_pending_promotion = True
                    pending_info = pending_entry
                else:
                    auth_failure_reason = "PENDING_TOKEN_MISMATCH" if device_token else "MISSING_TOKEN"
            elif verify_device_token(device_id, device_token or ""):
                is_authenticated = True
            else:
                auth_failure_reason = diagnose_device_token_failure(device_id, device_token or "")

        if not is_authenticated:
            print(
                f"[WS-AUTH] Handshake auth pending for '{device_id}' from {client_ip} "
                f"(reason={auth_failure_reason}); sending auth_challenge."
            )
            # Prompt device with an auth challenge so it knows to transmit its token frame if query/headers were stripped
            try:
                await websocket.send_text(json.dumps({
                    "type": "auth_challenge",
                    "device_id": device_id,
                    "message": "Authentication required. Please send auth frame with token."
                }))
            except Exception as challenge_err:
                print(f"[WS-AUTH] Failed sending auth_challenge to '{device_id}' from {client_ip}: {challenge_err}")

            # Allow up to 10.0 seconds and process incoming frames (ignoring early PINGs)
            t_auth_deadline = time.time() + 10.0
            while time.time() < t_auth_deadline and not is_authenticated:
                try:
                    remaining = max(0.5, t_auth_deadline - time.time())
                    auth_msg = await asyncio.wait_for(websocket.receive(), timeout=remaining)
                    if auth_msg.get("type") == "websocket.disconnect":
                        close_code = auth_msg.get("code")
                        close_reason = auth_msg.get("reason", "")
                        print(
                            f"[WS-AUTH] Client '{device_id}' from {client_ip} closed socket during auth challenge "
                            f"(code={close_code}, reason={close_reason!r}, last_auth_reason={auth_failure_reason})."
                        )
                        return
                    auth_raw = auth_msg.get("text")
                    if not auth_raw:
                        continue
                    # If device transmitted a heartbeat PING before auth frame, tolerate and continue waiting
                    if auth_raw.startswith("PING"):
                        continue
                    try:
                        auth_json = json.loads(auth_raw)
                        msg_type = auth_json.get("type", "")
                        if msg_type == "auth":
                            auth_tok = auth_json.get("token", "")
                            auth_dev = auth_json.get("device_id", "").strip().upper()
                            target_dev = auth_dev if auth_dev else device_id
                            async with pin_registration_lock:
                                cleanup_expired_pending_registrations()
                                if target_dev in pending_registrations:
                                    expected_hash = pending_registrations[target_dev].get("token_hash", "")
                                    if secrets.compare_digest(expected_hash, hash_device_token(auth_tok)):
                                        is_authenticated = True
                                        is_pending_promotion = True
                                        device_id = target_dev
                                        pending_info = pending_registrations[target_dev]
                                        break
                                    auth_failure_reason = "PENDING_TOKEN_MISMATCH" if auth_tok else "MISSING_TOKEN"
                                elif verify_device_token(target_dev, auth_tok):
                                    is_authenticated = True
                                    device_id = target_dev
                                    break
                                else:
                                    auth_failure_reason = diagnose_device_token_failure(target_dev, auth_tok)
                            print(
                                f"[WS-AUTH] Auth frame rejected for '{target_dev}' from {client_ip} "
                                f"(reason={auth_failure_reason})."
                            )
                        elif msg_type == "pair" or "pairing_code" in auth_json:
                            pcode = str(auth_json.get("pairing_code", "")).strip().replace(" ", "").replace("-", "")
                            now = time.time()
                            code_info = active_pairing_codes.get(pcode)
                            existing = load_device_credentials().get(device_id, {})
                            pair_mac = str(auth_json.get("mac", ""))
                            mac_matches = not existing.get("mac") or re.sub(r"[:-]", "", existing["mac"]).upper() == re.sub(r"[:-]", "", pair_mac).upper()
                            if (code_info and not code_info.get("used", False)
                                    and code_info.get("device_id") in (None, device_id)
                                    and (not code_info.get("wireless_enrollment") or code_info.get("device_id") == device_id)
                                    and not existing.get("revoked") and not existing.get("token_hash")
                                    and mac_matches and now <= code_info.get("expires_at", 0)):
                                code_info["used"] = True
                                code_info["device_id"] = device_id
                                save_active_pairing_codes()
                                new_token = secrets.token_hex(32)
                                creds = load_device_credentials()
                                credential = {
                                    "token_hash": hash_device_token(new_token),
                                    "registered_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                    "fw_version": auth_json.get("firmware_version", "2.1"),
                                    "mac": auth_json.get("mac", ""),
                                    "pairing_code_used": pcode,
                                }
                                save_device_credential(device_id, credential)
                                dev_record = registered_devices.get(device_id, {})
                                dev_record.update({
                                    "id": device_id,
                                    "online": True,
                                    "connection_source": "ESP32_DIRECT",
                                    "battery": dev_record.get("battery", -1),
                                    "state": "CONNECTED",
                                    "network": "Campus Wi-Fi",
                                    "lastSeen": "Just paired",
                                    "paired": True,
                                })
                                registered_devices[device_id] = dev_record
                                await broadcast_to_ui({
                                    "event_type": "pin_registered",
                                    "device_id": device_id,
                                    "device": dev_record,
                                    "timestamp": datetime.now().strftime("%H:%M:%S")
                                })
                                is_authenticated = True
                                await websocket.send_text(json.dumps({
                                    "type": "pairing_success",
                                    "status": "authenticated",
                                    "device_id": device_id,
                                    "device_token": new_token
                                }))
                                print(f"\n[WS-AUTH] Smart Pin '{device_id}' registered and paired live via WebSocket pairing handshake!")
                                break
                            else:
                                auth_failure_reason = "INVALID_OR_EXPIRED_PAIRING_CODE"
                                print(
                                    f"[WS-AUTH] Pairing frame rejected for '{device_id}' from {client_ip} "
                                    f"(reason={auth_failure_reason})."
                                )
                    except Exception as parse_err:
                        print(f"[WS-AUTH] Invalid JSON auth frame from '{device_id}' ({client_ip}): {parse_err}")
                except asyncio.TimeoutError:
                    print(
                        f"[WS-AUTH] Auth challenge timed out for '{device_id}' from {client_ip} "
                        f"(reason={auth_failure_reason})."
                    )
                    break
                except WebSocketDisconnect as e:
                    print(
                        f"[WS-AUTH] WebSocketDisconnect during auth for '{device_id}' from {client_ip}: "
                        f"code={e.code}, reason={getattr(e, 'reason', '')!r}, last_auth_reason={auth_failure_reason}"
                    )
                    return
                except Exception as auth_loop_err:
                    print(
                        f"[WS-AUTH] Error reading auth frame from '{device_id}' ({client_ip}): "
                        f"{type(auth_loop_err).__name__}: {auth_loop_err}"
                    )
                    break

        if not is_authenticated:
            print(
                f"\n[WS-AUTH] Unauthorized connection rejected for '{device_id}' from {client_ip} "
                f"(reason={auth_failure_reason}, closing with code=4401)."
            )
            try:
                await websocket.send_text(json.dumps({
                    "type": "auth_error",
                    "code": "ERR_AUTH_FAILED",
                    "reason": auth_failure_reason,
                    "state": PinRegistrationState.AUTHENTICATION_FAILED,
                    "message": "Unauthorized or expired device token"
                }))
                await websocket.close(code=4401, reason=f"Unauthorized: {auth_failure_reason}")
            except Exception as close_err:
                print(f"[WS-AUTH] Error closing unauthorized socket for '{device_id}': {close_err}")
            return

        # If this was promoted from pending registration, atomically promote now!
        if is_pending_promotion:
            async with pin_registration_lock:
                pending_entry = pending_registrations.pop(device_id, None)
                if not pending_entry or load_device_credentials().get(device_id, {}).get("revoked"):
                    await websocket.close(code=1008)
                    return
                if pending_entry:
                    creds = load_device_credentials()
                    pcode = pending_entry.get("pairing_code", "")
                    credential = {
                        "token_hash": pending_entry["token_hash"],
                        "registered_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "fw_version": pending_entry.get("fw_version", "2.1"),
                        "mac": pending_entry.get("mac", ""),
                        "pairing_code_used": pcode,
                    }
                    save_device_credential(device_id, credential)

                    if pcode and pcode in active_pairing_codes:
                        active_pairing_codes[pcode]["paired"] = True
                        active_pairing_codes[pcode]["device_id"] = device_id
                        save_active_pairing_codes()

                    dev_record = registered_devices.get(device_id, {})
                    dev_record.update({
                        "id": device_id,
                        "online": True,
                        "connection_source": "ESP32_DIRECT",
                        "battery": dev_record.get("battery", -1),
                        "state": "VAD ARMED",
                        "network": "Campus Wi-Fi",
                        "lastSeen": "Just paired & authenticated",
                        "cpuMhz": 160,
                        "rssi": -60,
                        "estRuntime": "--",
                        "paired": True,
                        "mac": pending_entry.get("mac", ""),
                        "fwVersion": pending_entry.get("fw_version", "2.1"),
                    })
                    registered_devices[device_id] = dev_record

                    print(f"\n[PAIRING-PROMOTED] Smart Pin '{device_id}' PROMOTED to PAIRED! Verified via physical WebSocket.")

                    # Broadcast real-time registration event to Dashboard & Mobile Companions
                    await broadcast_to_ui({
                        "event_type": "pin_registered",
                        "device_id": device_id,
                        "mac": dev_record.get("mac", ""),
                        "fw_version": dev_record.get("fwVersion", "2.1"),
                        "device": dev_record,
                        "timestamp": datetime.now().strftime("%H:%M:%S")
                    })

        # Register into active_pins ONLY after authentication succeeds!
        old_ws = pin_active_sockets.get(device_id)
        if old_ws and old_ws != websocket:
            print(f"[WS] Superseding existing socket for '{device_id}' with newer authenticated connection.")
            try:
                active_pins.pop(old_ws, None)
                await old_ws.close(code=1000, reason="Superseded by newer connection")
            except Exception:
                pass
        if load_device_credentials().get(device_id, {}).get("revoked"):
            await websocket.close(code=1008)
            return
        pin_active_sockets[device_id] = websocket
        active_pins[websocket] = device_id
        socket_registered = True
        audio_accumulator = bytearray()
        last_audio_chunk_time = time.time()
        next_expected_snapshot = False
        archive_receiving = False
        archive_path = None
        archive_size = 0
        archive_legacy = False
        archive_pcm = bytearray()

        # Audio rate limiting per device (400 KB/s allows pre-roll drain bursts & LittleFS uploads without dropping audio)
        MAX_BYTES_PER_SECOND = 400000
        rate_window_start = time.time()
        bytes_in_window = 0

        # Streaming audio limit: user-configured 5..12s (32,000 B/s) or 0 = No Limit (120s safety cap)
        WIFI_UNLIMITED_SAFETY_CAP_BYTES = 120 * 32000  # 3,840,000 bytes (120s OOM safety cap)
        wifi_stream_start_ts = None

        async def _dispatch_wifi_audio(pcm_payload: bytes, trigger_label: str, started_ts: Optional[float]):
            t_dispatch = time.monotonic()
            stream_elapsed = (t_dispatch - started_ts) if started_ts is not None else 0.0
            print(
                f"[WIFI-LATENCY] {device_id} {trigger_label} dispatching {len(pcm_payload)} bytes "
                f"(stream={stream_elapsed:.2f}s)"
            )
            try:
                await handle_completed_audio(device_id, pcm_payload, websocket)
            except Exception as audio_err:
                print(f"[WS-AUDIO-ERR] {device_id} ({trigger_label}) inference failed: {audio_err}")
                traceback.print_exc()
                return
            t_done = time.monotonic()
            handle_dur = t_done - t_dispatch
            e2e_dur = (t_done - started_ts) if started_ts is not None else handle_dur
            print(
                f"[WIFI-LATENCY] {device_id} handle_completed_audio done "
                f"({trigger_label}: infer_total={handle_dur:.2f}s, e2e={e2e_dur:.2f}s)"
            )

        print(f"[WS-AUTH] Smart Pin '{device_id}' authenticated successfully.")
        try:
            await websocket.send_text(json.dumps({
                "type": "auth_ok",
                "status": "authenticated",
                "device_id": device_id,
                "state": PinRegistrationState.PAIRED
            }))
            await websocket.send_text("CONFIG:ARCHIVE_RECEIPT:2")
        except Exception as auth_ok_err:
            print(f"[WS-AUTH] Failed sending auth_ok to {device_id}: {auth_ok_err}")

        pending_cfg = None
        if device_id in pending_wifi_configs:
            pending_cfg = pending_wifi_configs.pop(device_id)
        elif "ALL" in pending_wifi_configs:
            all_cfg = pending_wifi_configs["ALL"]
            delivered = all_cfg.setdefault("delivered_devices", set())
            if device_id not in delivered:
                pending_cfg = all_cfg
                delivered.add(device_id)

        if pending_cfg:
            print(f"[CFG] Pushing queued Wi-Fi checkpoint '{pending_cfg.get('checkpoint_name')}' to {device_id}...")
            try:
                await websocket.send_text(f"CONFIG:WIFI:{pending_cfg['ssid']}:{pending_cfg['pass']}:{pending_cfg['server_ip']}:{pending_cfg['server_port']}")
            except Exception as e:
                print(f"[CFG] Error pushing queued config: {e}")

        prev_dev = registered_devices.get(device_id, {})
        prev_net = prev_dev.get("network", "Campus Wi-Fi")
        prev_batt = prev_dev.get("battery", -1)
        prev_runtime = prev_dev.get("estRuntime", "--")
        registered_devices[device_id] = {
            "id": device_id,
            "online": True,
            "direct_online": True,
            "relay_online": len(active_ble_relays.get(device_id, {})) > 0,
            "connection_source": "ESP32_DIRECT",
            "battery": prev_batt,
            "batteryMv": prev_dev.get("batteryMv", -1),
            "state": "VAD ARMED",
            "network": pending_cfg["ssid"] if pending_cfg else prev_net,
            "lastSeen": "Just now",
            "cpuMhz": 160,
            "rssi": -60,
            "estRuntime": prev_runtime,
            "paired": True,
        }
        recalculate_pin_connection_state(device_id)
        if pin_muted_states.get(device_id):
            try:
                await websocket.send_text("CMD:MUTE")
                print(f"[WS-MUTE] Re-applied CMD:MUTE to reconnected pin {device_id}.")
            except Exception as mute_err:
                print(f"[WS-MUTE-ERR] Failed to re-apply CMD:MUTE to {device_id}: {mute_err}")
        try:
            await websocket.send_text(f"CONFIG:MAX_STREAM:{max_stream_duration_sec}")
        except Exception as cfg_err:
            print(f"[CFG-ERR] Failed to sync max stream duration to {device_id}: {cfg_err}")

        await broadcast_to_clients({"event_type": "device_update", "device": registered_devices[device_id]})
        print(f"\n[WS-PIN] {device_id} connected and authenticated from {client_ip}. Audio stream established.")

        while True:
            try:
                # 35-second timeout: generous campus Wi-Fi buffer above ESP32 3s keepalive & 15s WS ping
                message = await asyncio.wait_for(websocket.receive(), timeout=35.0)
            except asyncio.TimeoutError:
                print(f"\n[WS-PIN] {device_id} heartbeat timed out (no data for 35s, pin disconnected or unpowered).")
                break
            except WebSocketDisconnect as e:
                print(f"\n[WS-PIN] {device_id} disconnected (code={e.code}, reason={getattr(e, 'reason', '')!r}).")
                break
            except (RuntimeError, OSError) as sock_err:
                print(f"\n[WS-PIN] {device_id} socket closed ({type(sock_err).__name__}: {sock_err}).")
                break
            except Exception as wsock_err:
                print(f"\n[WS-PIN] {device_id} stream ended ({type(wsock_err).__name__}: {wsock_err}).")
                traceback.print_exc()
                break

            if message.get("type") == "websocket.disconnect":
                print(
                    f"\n[WS-PIN] {device_id} disconnected "
                    f"(code={message.get('code')}, reason={message.get('reason', '')!r})."
                )
                break

            if "text" in message:
                text_msg = message["text"]
                if text_msg.startswith("MUTE_ACK:"):
                    parts = text_msg.split(":")
                    if (len(parts) == 3 and parts[2] in ("0", "1")
                            and pin_active_sockets.get(device_id) is websocket):
                        _resolve_mute_command(device_id, parts[1], websocket, parts[2] == "1")
                    continue
                if text_msg in ("OK:MIC_MUTED", "OK:MIC_UNMUTED"):
                    firmware_muted = text_msg == "OK:MIC_MUTED"
                    registered_devices[device_id]["firmware_muted"] = firmware_muted
                    if firmware_muted:
                        audio_accumulator.clear()
                        wifi_stream_start_ts = None
                    dev_record = recalculate_pin_connection_state(device_id)
                    await broadcast_to_clients({"event_type": "device_update", "device": dev_record})
                    continue
                if text_msg.startswith("PING:"):
                    telemetry_diagnostic_counters["direct_pings_received"] += 1
                    # Standby keep-alive ping from ESP32: PING:<rssi>[:<battery_pct>[:<battery_mv>]]
                    parts = text_msg.split(":")
                    if len(parts) >= 2:
                        try:
                            rssi_val = int(parts[1])
                            registered_devices[device_id]["rssi"] = rssi_val
                        except Exception:
                            pass
                    if len(parts) >= 3:
                        try:
                            raw_b = int(parts[2])
                            if raw_b >= 0:
                                batt_pct = max(0, min(100, raw_b))
                                registered_devices[device_id]["battery"] = batt_pct
                                registered_devices[device_id]["estRuntime"] = "Unknown"
                            else:
                                registered_devices[device_id]["battery"] = -1
                                registered_devices[device_id]["estRuntime"] = "--"
                        except Exception:
                            pass
                    if len(parts) >= 4:
                        try:
                            batt_mv = int(parts[3])
                            registered_devices[device_id]["batteryMv"] = batt_mv if batt_mv >= 2500 else -1
                        except Exception:
                            pass
                    if len(parts) >= 5 and parts[4] in ("0", "1"):
                        registered_devices[device_id]["firmware_muted"] = parts[4] == "1"
                        if parts[4] == "1":
                            audio_accumulator.clear()
                            wifi_stream_start_ts = None
                    now_str = datetime.now().strftime("%H:%M:%S")
                    registered_devices[device_id]["last_direct_seen"] = now_str
                    if registered_devices[device_id].get("state") not in ("STREAMING AUDIO", "ANALYZING SPEECH"):
                        registered_devices[device_id]["state"] = "VAD ARMED"
                    dev_record = recalculate_pin_connection_state(device_id)
                    dev_record["lastSeen"] = f"Active at {now_str}"
                    await broadcast_to_clients({"event_type": "device_update", "device": dev_record})
                    try:
                        await websocket.send_text("PONG")
                    except Exception:
                        pass
                    continue
                elif text_msg == "STREAM_START":
                    archive_receiving = False
                    archive_pcm.clear()
                    if is_pin_muted(device_id):
                        audio_accumulator.clear()
                        wifi_stream_start_ts = None
                        continue
                    # Reset accumulator so live speech never mixes with a preempted archive upload or stale bytes
                    wifi_stream_start_ts = time.monotonic()
                    audio_accumulator.clear()
                    last_audio_chunk_time = time.time()
                    print(f"[WIFI-LATENCY] {device_id} STREAM_START received")
                elif text_msg in ("STREAM_END", "STREAM_STOP"):
                    if is_pin_muted(device_id):
                        audio_accumulator.clear()
                        wifi_stream_start_ts = None
                        continue
                    print(f"\n[STREAM] {device_id} completed speech stream ({len(audio_accumulator)} bytes).")
                    if len(audio_accumulator) >= 4800:
                        final_pcm = bytes(audio_accumulator)
                        audio_accumulator.clear()
                        started_ts = wifi_stream_start_ts
                        wifi_stream_start_ts = None
                        asyncio.create_task(_dispatch_wifi_audio(final_pcm, "STREAM_END", started_ts))
                    else:
                        audio_accumulator.clear()
                        wifi_stream_start_ts = None
                        if device_id in registered_devices:
                            now_str = datetime.now().strftime("%H:%M:%S")
                            registered_devices[device_id]["state"] = "VAD ARMED"
                            registered_devices[device_id]["lastSeen"] = f"Active at {now_str}"
                            await broadcast_to_ui({"event_type": "device_update", "device": registered_devices[device_id]})
                elif text_msg.startswith("SNAP:"):
                    print(f"\n[CAM] Incoming camera frame snapshot from {device_id}...")
                    next_expected_snapshot = True
                elif text_msg.startswith(("ARCHIVE_V2_START:", "ARCHIVE_START:")):
                    archive_receiving = True
                    archive_path = None
                    archive_pcm.clear()
                    audio_accumulator.clear()
                    wifi_stream_start_ts = None
                    archive_legacy = text_msg.startswith("ARCHIVE_START:")
                    # Preserve older pins' input without promising that legacy
                    # firmware waits for an ACK or detects a truncated transfer.
                    if archive_legacy and not is_pin_muted(device_id):
                        candidate = text_msg.removeprefix("ARCHIVE_START:")
                        if valid_archive_path(candidate):
                            archive_path = candidate
                            archive_size = MAX_ARCHIVE_BYTES
                    elif not is_pin_muted(device_id):
                        fields = text_msg.split(":")
                        if len(fields) == 3 and valid_archive_path(fields[1]) and fields[2].isascii() and fields[2].isdigit() and len(fields[2]) <= 8:
                            archive_size = int(fields[2])
                            if valid_archive_size(archive_size):
                                archive_path = fields[1]
                elif text_msg.startswith(("ARCHIVE_V2_END:", "ARCHIVE_END:")):
                    legacy_end = text_msg.startswith("ARCHIVE_END:")
                    finished_path = text_msg.split(":", 1)[1]
                    if (
                        archive_receiving and archive_legacy == legacy_end and archive_path == finished_path
                        and (valid_archive_size(len(archive_pcm)) if legacy_end else len(archive_pcm) == archive_size)
                        and not is_pin_muted(device_id)
                    ):
                        try:
                            await asyncio.to_thread(archive_inbox.accept, device_id, finished_path, bytes(archive_pcm))
                        except Exception as err:
                            print(f"[ARCHIVE-WARN] Receipt withheld ({type(err).__name__}).")
                        else:
                            if not legacy_end:
                                await websocket.send_text(f"ARCHIVE_V2_ACK:{finished_path}")
                    archive_receiving = False
                    archive_path = None
                    archive_pcm.clear()

            elif "bytes" in message:
                binary_data = message["bytes"]

                # If this payload is a JPEG camera snapshot
                if next_expected_snapshot:
                    next_expected_snapshot = False
                    try:
                        await handle_received_snapshot(device_id, binary_data, source="ESP32_DIRECT")
                    except Exception as snap_err:
                        print(f"[CAM] Error processing camera snapshot: {snap_err}")
                    continue

                # Rate limit protection against rogue flooding
                now = time.time()
                if now - rate_window_start >= 1.0:
                    rate_window_start = now
                    bytes_in_window = 0
                bytes_in_window += len(binary_data)
                if bytes_in_window > MAX_BYTES_PER_SECOND:
                    print(f"[WARN] {device_id} exceeded audio rate limit ({bytes_in_window} B/s > {MAX_BYTES_PER_SECOND} B/s). Dropping packet.")
                    continue

                if archive_receiving:
                    if (
                        archive_path is None or is_pin_muted(device_id)
                        or len(binary_data) % 2 or len(archive_pcm) + len(binary_data) > archive_size
                    ):
                        archive_path = None
                        archive_pcm.clear()
                    else:
                        archive_pcm.extend(binary_data)
                    continue

                # Normal 16kHz PCM audio stream
                if is_pin_muted(device_id):
                    audio_accumulator.clear()
                    wifi_stream_start_ts = None
                    continue
                if len(binary_data) % 2 != 0:
                    print(f"[WS-WARN] {device_id} received odd-length binary PCM frame ({len(binary_data)} bytes); truncating 1 byte to preserve int16 alignment.")
                    binary_data = binary_data[:-1]
                if not binary_data:
                    continue
                if wifi_stream_start_ts is None:
                    wifi_stream_start_ts = time.monotonic()
                audio_accumulator.extend(binary_data)
                last_audio_chunk_time = time.time()

                # Reflect STREAMING AUDIO immediately on UI so dashboard is in sync with voice
                if registered_devices.get(device_id, {}).get("state") != "STREAMING AUDIO":
                    registered_devices[device_id]["state"] = "STREAMING AUDIO"
                    registered_devices[device_id]["online"] = True
                    registered_devices[device_id]["lastSeen"] = "Streaming voice..."
                    await broadcast_to_ui({"event_type": "device_update", "device": registered_devices[device_id]})

                # Flush at configured max stream duration (5..12s) or 120s OOM safety cap when set to No Limit (0)
                if max_stream_duration_sec > 0:
                    limit_bytes = max_stream_duration_sec * 32000
                    if len(audio_accumulator) >= limit_bytes:
                        pcm_chunk = bytes(audio_accumulator[:limit_bytes])
                        audio_accumulator = bytearray(audio_accumulator[limit_bytes:])
                        started_ts = wifi_stream_start_ts
                        wifi_stream_start_ts = time.monotonic()
                        asyncio.create_task(_dispatch_wifi_audio(pcm_chunk, "MAX_DURATION_FLUSH", started_ts))
                elif len(audio_accumulator) >= WIFI_UNLIMITED_SAFETY_CAP_BYTES:
                    pcm_chunk = bytes(audio_accumulator[:WIFI_UNLIMITED_SAFETY_CAP_BYTES])
                    audio_accumulator = bytearray(audio_accumulator[WIFI_UNLIMITED_SAFETY_CAP_BYTES:])
                    started_ts = wifi_stream_start_ts
                    wifi_stream_start_ts = time.monotonic()
                    asyncio.create_task(_dispatch_wifi_audio(pcm_chunk, "SAFETY_CAP_FLUSH", started_ts))

    except WebSocketDisconnect as e:
        print(f"\n[WS-PIN] {device_id} WebSocketDisconnect (code={e.code}, reason={getattr(e, 'reason', '')!r}).")
    except (RuntimeError, OSError) as e:
        print(f"\n[WS-PIN] {device_id} transport closed ({type(e).__name__}: {e}).")
    except Exception as ws_err:
        print(f"\n[WS-ERR] Unexpected exception on Wi-Fi socket for {device_id}: {ws_err}")
        traceback.print_exc()
    finally:
        if socket_registered:
            # Remove socket tracking first so stale ESP32_DIRECT sockets never linger
            active_pins.pop(websocket, None)
            if pin_active_sockets.get(device_id) == websocket:
                del pin_active_sockets[device_id]

            # Process any remaining audio in accumulator before closing
            if len(audio_accumulator) >= 4800 and not is_pin_muted(device_id):
                final_pcm = bytes(audio_accumulator)
                audio_accumulator.clear()
                started_ts = wifi_stream_start_ts
                wifi_stream_start_ts = None
                asyncio.create_task(_dispatch_wifi_audio(final_pcm, "DISCONNECT_FLUSH", started_ts))
            else:
                audio_accumulator.clear()
                wifi_stream_start_ts = None

            try:
                dev = recalculate_pin_connection_state(device_id)
                now_str = datetime.now().strftime("%H:%M:%S")
                if not dev.get("online"):
                    dev["lastSeen"] = f"Disconnected at {now_str}"
                    print(f"[WS] {device_id} marked OFFLINE on dashboard.")
                else:
                    dev["lastSeen"] = f"Active via {dev.get('connection_source')} at {now_str}"
                    print(f"[WS] {device_id} direct Wi-Fi socket closed; maintaining ONLINE state via {dev.get('connection_source')} ({dev.get('relayed_by')}).")
                await broadcast_to_clients({"event_type": "device_update", "device": dev})
            except Exception as cleanup_err:
                print(f"[WS-WARN] Cleanup broadcast failed for {device_id}: {cleanup_err}")

if __name__ == "__main__":
    print("=======================================================")
    print(" SECURELINK AI INFERENCE SERVER V7.0 (WHISPER + DENOISE)")
    print("=======================================================")
    _config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=SERVER_PORT,
        log_level="info",
        ws_ping_interval=None,
        ws_ping_timeout=None,
        timeout_graceful_shutdown=2,
        proxy_headers=False,
    )
    uvicorn_server = uvicorn.Server(_config)
    uvicorn_server.run()
