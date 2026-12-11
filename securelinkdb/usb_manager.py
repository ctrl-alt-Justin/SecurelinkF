"""
SecureLink USB Serial Device Manager
Direct USB connection between XIAO ESP32-S3 Sense and SecureLink Central System.
Handles port discovery, handshake, authentication, heartbeats, and binary-framed audio streaming.
"""

import os
import sys
import time
import json
import logging
import threading
import queue
from typing import Optional, Callable, Dict, Any, List
import serial
import serial.tools.list_ports
import numpy as np

logger = logging.getLogger("securelink.usb")
if not logger.handlers:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("[USB-SERIAL] %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

# Protocol Constants
SL_PREFIX = b"SL:"
SL_MAGIC = "SL:"
HEARTBEAT_TIMEOUT_SEC = 6.0
HANDSHAKE_TIMEOUT_SEC = 5.0
HANDSHAKE_RETRY_SEC = 1.0
DEFAULT_BAUD = 115200
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024  # 2 MB upper bound for USB JPEG snapshots
PCM16_BYTES_PER_SEC = 32000  # 16 kHz * 16-bit mono
VALID_MAX_STREAM_DURATIONS = (0, 5, 6, 7, 8, 9, 10, 11, 12)

# ESP32-S3 USB CDC identifiers
ESP32S3_VID_PID = ("303A", "1001")

# Calibrated non-linear discharge curve for standard 3.7V LiPo cell
# Matches ESP32 firmware LIPO_CALIBRATION_CURVE
LIPO_DISCHARGE_TABLE = [
    (4200, 100),
    (4150, 95),
    (4110, 90),
    (4080, 85),
    (4020, 80),
    (3980, 75),
    (3950, 70),
    (3910, 65),
    (3870, 60),
    (3850, 55),
    (3840, 50),
    (3820, 45),
    (3800, 40),
    (3790, 35),
    (3770, 30),
    (3750, 25),
    (3730, 20),
    (3710, 15),
    (3690, 10),
    (3610, 5),
    (3400, 1),
    (3270, 0),
]


def calculate_lipo_percentage(voltage_mv: int) -> int:
    """Calculates non-linear 1S LiPo percentage from millivolts (3270mV = 0%, 4200mV = 100%).
    Returns -1 if voltage is outside the valid LiPo operating window (2800mV - 4400mV).
    """
    if voltage_mv < 2800 or voltage_mv > 4400:
        return -1
    if voltage_mv >= 4200:
        return 100
    if voltage_mv <= 3270:
        return 0
    for i in range(len(LIPO_DISCHARGE_TABLE) - 1):
        v_high, p_high = LIPO_DISCHARGE_TABLE[i]
        v_low, p_low = LIPO_DISCHARGE_TABLE[i + 1]
        if v_low <= voltage_mv <= v_high:
            pct = p_low + int(((voltage_mv - v_low) * (p_high - p_low)) / (v_high - v_low))
            return max(0, min(100, pct))
    return 0


class USBDeviceManager:
    def __init__(
        self,
        on_device_update: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_audio_complete: Optional[Callable[[str, bytes], None]] = None,
        verify_credential_fn: Optional[Callable[[str], bool]] = None,
        on_snapshot_received: Optional[Callable[[str, bytes], None]] = None,
        enroll_credential_fn: Optional[Callable[[str, str, str], tuple]] = None,
    ):
        self.on_mute_ack = None
        self.on_device_update = on_device_update
        self.on_audio_complete = on_audio_complete
        self.verify_credential_fn = verify_credential_fn
        self.enroll_credential_fn = enroll_credential_fn
        self._pending_enroll = False
        self._enroll_deadline = 0.0
        self.on_snapshot_received = on_snapshot_received

        self.serial_port: Optional[serial.Serial] = None
        self.current_port_name: Optional[str] = None
        self._receive_buffer = bytearray()
        self._attempted_ports: set[str] = set()
        self._expected_pin: Optional[tuple[str, str]] = None
        self._manual_port = False
        self._paused = False
        self.running = False
        self.thread: Optional[threading.Thread] = None
        self.lock = threading.Lock()

        # Connected Pin State
        self.device_id: Optional[str] = None
        self.mac_address: Optional[str] = None
        self.fw_version: Optional[str] = None
        self.is_authenticated = False
        self.auth_error_reason: Optional[str] = None
        self.last_heartbeat_ts: float = 0.0
        self.heartbeat_received_count: int = 0
        self.battery: int = -1
        self.battery_mv: int = -1
        self.vad_state: str = "OFFLINE"
        self.audio_streaming: bool = False
        self.audio_analyzing: bool = False
        self.audio_accumulator = bytearray()
        self.seen_chunk_seqs: set = set()
        self.current_stream_seq: int = 0
        self.max_stream_duration_sec: int = 0
        self._flushed_stream_seq: Optional[int] = None

        # Authoritative Audio & VAD Pipeline Telemetry (Requirements 2, 3, 5)
        self.mic_initialized: bool = False
        self.vad_initialized: bool = False
        self.vad_explicitly_disarmed: bool = False
        self.vad_disarm_reason: Optional[str] = None
        self.audio_frames_captured: int = 0
        self.firmware_peak: int = 0
        self.audio_frames_received: int = 0
        self.audio_chunks_received: int = 0
        self.current_chunk_seq: int = 0
        self.missing_chunks: int = 0
        self.duplicate_chunks: int = 0
        self.last_chunk_time: float = 0.0
        self.time_between_chunks_ms: float = 0.0
        self.last_audio_peak: float = 0.0
        self.last_audio_rms: float = 0.0
        self.sample_rate: int = 16000
        self.bit_depth: int = 16
        self.channels: int = 1
        self.buffer_size_bytes: int = 3200

        # Connection Lifecycle & Error States
        # States: "OFFLINE", "REQUESTED", "OPENING PORT", "PORT OPEN", "HANDSHAKE WAITING", "AUTHENTICATED", "ONLINE", "ERROR"
        self.connection_state: str = "OFFLINE"
        self.last_open_error: Optional[str] = None
        self.last_error: Optional[str] = None
        self.handshake_start_ts: float = 0.0
        self._last_handshake_request_ts: float = 0.0
        self.last_disconnect_reason: Optional[str] = None
        self.pending_port_request: Optional[str] = None
        self.pending_disconnect_request: bool = False
        self.port_event = threading.Event()
        self.disconnect_event = threading.Event()

        # Auto-reconnect configuration
        self.auto_reconnect = True
        self.auto_discovery = True

    @property
    def serial_port_open(self) -> bool:
        port = self.serial_port
        return port is not None and port.is_open

    @property
    def battery_valid(self) -> bool:
        """Returns True if a valid physical battery sensor reading is present (2800-4400mV)."""
        return self.battery >= 0 and (2800 <= self.battery_mv <= 4400)

    @property
    def battery_status(self) -> str:
        """Returns human-readable battery telemetry status code."""
        if self.battery_valid:
            return "VALID"
        return "UNAVAILABLE"

    @property
    def is_vad_armed(self) -> bool:
        """Authoritative VAD armed state (Requirement 2).
        Returns True ONLY if device is online, microphone initialized, VAD initialized,
        not explicitly disarmed, and VAD engine is actively monitoring or detecting speech."""
        now = time.time()
        heartbeat_fresh = (now - self.last_heartbeat_ts <= HEARTBEAT_TIMEOUT_SEC) if self.last_heartbeat_ts > 0 else False
        port_open = self.serial_port_open
        is_online = port_open and self.is_authenticated and heartbeat_fresh
        if not is_online:
            return False
        # Do not mark VAD as operational simply because device is connected
        if not self.mic_initialized or not self.vad_initialized:
            return False
        if self.vad_explicitly_disarmed or self.vad_state == "VAD DISARMED":
            return False
        return (self.vad_state in ("VAD ARMED", "SPEECH DETECTED") or self.audio_streaming)

    @property
    def speech_detected(self) -> bool:
        """Returns True if speech is actively detected or audio is streaming."""
        return self.is_vad_armed and (self.vad_state == "SPEECH DETECTED" or self.audio_streaming)

    @property
    def vad_status_reason(self) -> str:
        """Provides an authoritative explanatory diagnostic reason for the VAD and audio pipeline."""
        now = time.time()
        port_open = self.serial_port_open
        if not port_open:
            return "Serial port closed"
        if not self.is_authenticated:
            return "Awaiting device identity & cryptographic authorization"
        heartbeat_fresh = (now - self.last_heartbeat_ts <= HEARTBEAT_TIMEOUT_SEC) if self.last_heartbeat_ts > 0 else False
        if not heartbeat_fresh:
            return "Heartbeat timed out (> 6.0s)"
        if self.heartbeat_received_count == 0 and not self.mic_initialized and not self.vad_initialized:
            return "Awaiting initial hardware telemetry heartbeat (SL:PING)"
        if not self.mic_initialized:
            return "Microphone hardware initialization failed (I2S PDM error)"
        if not self.vad_initialized:
            return "Speex VAD initialization failed on Core 1"
        if self.vad_explicitly_disarmed or self.vad_state == "VAD DISARMED":
            return f"VAD explicitly disarmed: {self.vad_disarm_reason or 'User request'}"
        if self.audio_analyzing:
            return "Audio analysis running on server (NSNet2 + Whisper + TagalogBERT)"
        if self.audio_streaming:
            return f"Binary speech streaming active ({len(self.audio_accumulator)} bytes captured)"
        if self.speech_detected:
            return "Speech activity detected by Core 1 VAD"
        if self.is_vad_armed:
            return "VAD armed and actively monitoring Core 1 PDM frames"
        return f"VAD state: {self.vad_state}"

    def scan_ports(self) -> List[Dict[str, str]]:
        """Scans all available COM ports and flags likely XIAO ESP32-S3 Sense devices."""
        results = []
        for p in serial.tools.list_ports.comports():
            is_esp32 = False
            hwid_upper = (p.hwid or "").upper()
            if "303A:1001" in hwid_upper:
                is_esp32 = True
            elif "ESP32" in (p.description or "").upper():
                is_esp32 = True
            elif "USB SERIAL" in (p.description or "").upper() and p.vid == 0x303A:
                is_esp32 = True

            results.append({
                "port": p.device,
                "description": p.description or "Serial Port",
                "hwid": p.hwid or "",
                "is_esp32": is_esp32,
            })
        return results

    def find_pin_port(self) -> Optional[str]:
        """Finds an ESP32 candidate that has not been tried in this scan cycle."""
        ports = self.scan_ports()
        for p in ports:
            if p["is_esp32"] and p["port"] not in self._attempted_ports:
                return p["port"]
        usb_serial_ports = [p["port"] for p in ports if "USB SERIAL" in p["description"].upper()]
        if len(usb_serial_ports) == 1 and usb_serial_ports[0] not in self._attempted_ports:
            return usb_serial_ports[0]
        return None

    def start(self, port: Optional[str] = None):
        """Starts the USB reader thread."""
        with self.lock:
            if self.running:
                return
            self.running = True
            self.current_port_name = port
            self._attempted_ports.clear()
            self._expected_pin = None
            self._manual_port = port is not None
            self._paused = False
            self.thread = threading.Thread(target=self._run_loop, daemon=True, name="USBSerialReader")
            self.thread.start()
            logger.info("USB Device Manager worker thread started.")

    def stop(self):
        """Stops the USB reader thread and closes any open port."""
        self.running = False
        self.port_event.set()
        self.disconnect_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=1.5)
        with self.lock:
            self._close_serial(reason="Stopped")
            self.connection_state = "OFFLINE"
        logger.info("USB Device Manager stopped.")

    def _close_serial(self, reason: str = "Disconnected"):
        self._enroll_deadline = 0.0
        if self.serial_port:
            try:
                self.serial_port.close()
            except Exception:
                pass
            self.serial_port = None
        self._receive_buffer.clear()
        if self.is_authenticated:
            self._mark_disconnected(reason=reason)
        elif self.connection_state != "ERROR":
            self.connection_state = "OFFLINE"

    def _mark_disconnected(self, reason: str = "Disconnected"):
        old_id = self.device_id
        self.last_disconnect_reason = reason
        self.is_authenticated = False
        self.heartbeat_received_count = 0
        self.mic_initialized = False
        self.vad_initialized = False
        self.vad_state = "OFFLINE"
        self.vad_disarm_reason = reason
        self.audio_streaming = False
        self.audio_analyzing = False
        self.audio_accumulator.clear()
        self.seen_chunk_seqs.clear()
        if self.connection_state != "ERROR":
            self.connection_state = "OFFLINE"
        dev_info = {
            "id": old_id or "PIN-USB",
            "online": False,
            "direct_online": False,
            "relay_online": False,
            "connection_source": "USB",
            "state": "OFFLINE",
            "lastSeen": f"{reason} at {time.strftime('%H:%M:%S')}",
            "battery": -1,
            "batteryMv": -1,
            "paired": True,
            "port": self.current_port_name or "None",
        }
        if self.on_device_update:
            try:
                self.on_device_update(dev_info)
            except Exception as e:
                logger.error(f"Error invoking on_device_update: {e}")
        logger.info(f"USB Device '{old_id}' marked OFFLINE ({reason}).")

    def connect(self, port: str, timeout: float = 3.0, *, enroll: bool = False) -> tuple:
        """
        Manually requests connection to a specific port.
        Safely restarts the worker thread if stopped, delegates port opening
        to the worker thread, and waits up to timeout for the port to actually open.
        Returns (success: bool, message: str).
        """
        port = port.strip()
        with self.lock:
            self.last_open_error = None
            self.last_error = None
            self.port_event.clear()
            self.pending_disconnect_request = False
            self._pending_enroll = enroll
            self.pending_port_request = port

            # 1. If worker thread is not running or thread dead, start/restart it
            if not self.running or self.thread is None or not self.thread.is_alive():
                self.running = True
                self.current_port_name = port
                self.thread = threading.Thread(target=self._run_loop, daemon=True, name="USBSerialReader")
                self.thread.start()
                logger.info(f"Started USB worker thread for port {port}")

        # 2. Wait for worker thread to attempt opening the port
        self.port_event.wait(timeout=timeout)

        with self.lock:
            if self.current_port_name == port and self.serial_port_open:
                return True, f"Port {self.current_port_name} opened successfully"
            else:
                err = self.last_open_error or self.last_error or f"Failed to open port {port} within {timeout}s"
                return False, err

    def disconnect(self, timeout: float = 2.0) -> tuple:
        """
        Requests disconnection from the current serial port safely without
        modifying the handle concurrently from the calling thread.
        Returns (success: bool, message: str).
        """
        with self.lock:
            if not self.running or self.thread is None or not self.thread.is_alive():
                self._close_serial(reason="User disconnected")
                self.connection_state = "OFFLINE"
                return True, "Disconnected (worker was stopped)"

            self.disconnect_event.clear()
            self.pending_port_request = None
            self._pending_enroll = False
            self.pending_disconnect_request = True

        if not self.disconnect_event.wait(timeout=timeout):
            return False, "Timed out waiting for the USB worker to disconnect"
        return True, "Disconnected"

    def disarm_vad(self, reason: str = "User requested disarm") -> bool:
        """Sends explicit VAD disarm command to connected hardware pin."""
        self.vad_explicitly_disarmed = True
        self.vad_disarm_reason = reason
        self.vad_state = "VAD DISARMED"
        logger.info(f"[VAD-STATE] Disarming VAD: {reason}")
        self._send_text(f"SL:VAD:DISARM:{reason}\n")
        self._emit_device_update(state="VAD DISARMED")
        return True

    def arm_vad(self) -> bool:
        """Sends explicit VAD arm command to connected hardware pin."""
        if not self.mic_initialized or not self.vad_initialized:
            logger.warning("[VAD-STATE] Cannot arm VAD: Hardware or Speex engine uninitialized.")
            return False
        self.vad_explicitly_disarmed = False
        self.vad_disarm_reason = None
        self.vad_state = "VAD ARMED"
        logger.info("[VAD-STATE] Arming VAD on device.")
        self._send_text("SL:VAD:ARM\n")
        self._emit_device_update(state="VAD ARMED")
        return True

    def recover_audio_vad(self) -> bool:
        """Attempts to recover audio hardware and VAD engine on device."""
        logger.info("[VAD-STATE] Triggering audio hardware and VAD recovery...")
        self._send_text("SL:VAD:RECOVER\n")
        return True

    def set_max_stream_duration(self, seconds: int) -> int:
        """Configures max audio stream duration (0 = Default/No Limit, or 5..12s) and syncs to pin."""
        sec = int(seconds)
        if sec not in VALID_MAX_STREAM_DURATIONS:
            raise ValueError(
                f"Invalid max_stream_duration_sec={seconds!r}; must be one of {VALID_MAX_STREAM_DURATIONS}"
            )
        self.max_stream_duration_sec = sec
        if self.is_authenticated:
            self._send_text(f"SL:CONFIG:MAX_STREAM:{sec}\n")
        logger.info(
            "[USB-CFG] Max stream duration set to %s",
            "Default (No Limit)" if sec == 0 else f"{sec}s",
        )
        return sec

    def _open_port(self, port_name: str) -> bool:
        self.current_port_name = port_name
        self._attempted_ports.add(port_name)
        self.device_id = self.mac_address = self.fw_version = None
        self.auth_error_reason = None
        self.audio_streaming = False
        self.audio_analyzing = False
        ser = None
        try:
            self.connection_state = "OPENING PORT"
            ser = serial.Serial(
                port=port_name,
                baudrate=DEFAULT_BAUD,
                timeout=0.05,
                write_timeout=0.5,
            )
            # Toggle DTR/RTS properly for ESP32 CDC
            ser.dtr = True
            ser.rts = False
            self.serial_port = ser
            self.last_open_error = None
            self.last_error = None
            self.heartbeat_received_count = 0
            self.handshake_start_ts = time.monotonic()
            self.connection_state = "PORT OPEN"
            logger.info(f"Opened USB serial port {port_name} at {DEFAULT_BAUD} baud.")
            # Transition to HANDSHAKE WAITING and send request
            self.connection_state = "HANDSHAKE WAITING"
            self._request_handshake()
            return True
        except Exception as e:
            if ser is not None:
                try:
                    ser.close()
                except (serial.SerialException, OSError):
                    pass
            err_msg = f"{type(e).__name__}: {e}"
            logger.error(f"Failed to open USB serial port {port_name}: {err_msg}")
            self.last_open_error = err_msg
            self.last_error = err_msg
            self.connection_state = "ERROR"
            self.serial_port = None
            return False

    def _send_text(self, text: str):
        port = self.serial_port
        if port is not None and port.is_open:
            try:
                port.write(text.encode("utf-8"))
            except Exception as e:
                logger.error(f"Error sending text over USB: {e}")

    def send_line(self, line: str) -> bool:
        """Send a single newline-terminated command line to the active USB serial port."""
        payload = line if line.endswith("\n") else f"{line}\n"
        with self.lock:
            port = self.serial_port
            if port is None or not getattr(port, "is_open", False):
                logger.warning("Cannot send USB command '%s': serial port is not open.", payload.strip())
                return False
            try:
                port.write(payload.encode("utf-8"))
                if hasattr(port, "flush"):
                    port.flush()
                logger.info("[USB-TX] %s", "provisioning payload (redacted)" if payload.lstrip().startswith("{") else payload.strip())
                return True
            except Exception as e:
                logger.error(f"[USB-ERR] Failed to write USB command '{payload.strip()}': {e}")
                return False

    def send_danger_trigger(self, device_id: Optional[str] = None) -> bool:
        """
        Deliver SL:TRIGGER:DANGER to the connected, authenticated USB Smart Pin.
        Never raises on serial errors so evidence capture and UI alerts always continue.
        """
        if not self.serial_port_open or not self.is_authenticated:
            logger.warning(
                "Skipping USB danger trigger for %s: port_open=%s, authenticated=%s",
                device_id or self.device_id,
                self.serial_port_open,
                self.is_authenticated,
            )
            return False
        if device_id and self.device_id and str(device_id).upper() != str(self.device_id).upper():
            logger.warning(
                "Skipping USB danger trigger: target device %s does not match active USB pin %s",
                device_id,
                self.device_id,
            )
            return False
        try:
            return self.send_line("SL:TRIGGER:DANGER")
        except Exception as e:
            logger.error(f"[USB-ERR] Unexpected danger trigger exception: {e}")
            return False

    def send_mute_command(self, muted: bool, device_id: Optional[str] = None, request_id: Optional[str] = None) -> bool:
        """
        Deliver SL:MUTE or SL:UNMUTE to the connected, authenticated USB Smart Pin.
        Never raises on serial errors.
        """
        if not self.serial_port_open or not self.is_authenticated:
            logger.warning(
                "Skipping USB mute command for %s: port_open=%s, authenticated=%s",
                device_id or self.device_id,
                self.serial_port_open,
                self.is_authenticated,
            )
            return False
        if device_id and self.device_id and str(device_id).upper() != str(self.device_id).upper():
            logger.warning(
                "Skipping USB mute command: target device %s does not match active USB pin %s",
                device_id,
                self.device_id,
            )
            return False
        cmd = f"SL:SET_MUTE:{int(muted)}:{request_id}" if request_id else ("SL:MUTE" if muted else "SL:UNMUTE")
        try:
            return self.send_line(cmd)
        except Exception as e:
            logger.error(f"[USB-ERR] Unexpected mute command exception: {e}")
            return False

    def _request_handshake(self):
        self._last_handshake_request_ts = time.monotonic()
        self._send_text("SL:HANDSHAKE:REQ\n")

    def _run_loop(self):
        """Background thread loop handling serial reads, framing, and watchdog."""
        buffer = self._receive_buffer

        while self.running:
            with self.lock:
                disconnect_requested = self.pending_disconnect_request
                self.pending_disconnect_request = False
                target = self.pending_port_request
                enroll = self._pending_enroll
                self._pending_enroll = False
                self.pending_port_request = None

            # 1. Handle pending disconnect request from caller safely in worker thread
            if disconnect_requested:
                self._close_serial(reason="User requested disconnect")
                self.connection_state = "OFFLINE"
                self.current_port_name = None
                self._paused = True
                self.disconnect_event.set()
                self.port_event.set()
                time.sleep(0.1)
                continue

            # 2. Handle pending port switch / connect request
            if target is not None:
                self._close_serial(reason="Switching port")
                self._attempted_ports.clear()
                self._expected_pin = None
                self._paused = False
                self._manual_port = True
                opened = self._open_port(target)
                self._enroll_deadline = time.monotonic() + HANDSHAKE_TIMEOUT_SEC if enroll and opened else 0.0
                self.port_event.set()
                if not self.serial_port:
                    time.sleep(0.5)
                    continue

            # 3. If port is not open, attempt auto-discovery or target port
            if not self.serial_port_open:
                if self.serial_port is not None:
                    self._close_serial(reason="Serial port closed")
                if self._paused or not self.auto_reconnect:
                    time.sleep(0.1)
                    continue
                target_port = self.current_port_name
                if target_port in self._attempted_ports:
                    target_port = None
                if not target_port and self.auto_discovery and (not self._manual_port or self._expected_pin):
                    target_port = self.find_pin_port()
                if target_port:
                    self._open_port(target_port)
                    self.port_event.set()
                    if not self.serial_port:
                        time.sleep(1.0)
                        continue
                else:
                    self._attempted_ports.clear()
                    self.port_event.set()
                    time.sleep(0.5)
                    continue

            # 4. Check handshake timeout (5.0s limit waiting for identification)
            if self.connection_state == "HANDSHAKE WAITING" and not self.is_authenticated:
                now = time.monotonic()
                if now - self.handshake_start_ts > HANDSHAKE_TIMEOUT_SEC:
                    timeout_msg = f"Handshake timeout: Pin on {self.current_port_name} did not respond within {HANDSHAKE_TIMEOUT_SEC}s"
                    logger.error(timeout_msg)
                    self.last_error = timeout_msg
                    self.connection_state = "ERROR"
                    self._close_serial(reason=timeout_msg)
                    time.sleep(2.0)
                    continue
                if now - self._last_handshake_request_ts >= HANDSHAKE_RETRY_SEC:
                    self._request_handshake()

            # 5. Check heartbeat watchdog if authenticated
            if self.is_authenticated:
                if (time.time() - self.last_heartbeat_ts) > HEARTBEAT_TIMEOUT_SEC:
                    hb_msg = f"Heartbeat timed out for {self.device_id} (> {HEARTBEAT_TIMEOUT_SEC}s)"
                    logger.warning(f"{hb_msg}. Marking OFFLINE.")
                    self.last_error = hb_msg
                    self.connection_state = "ERROR"
                    self._close_serial(reason=hb_msg)
                    continue

            # 6. Read incoming bytes
            port = self.serial_port
            if port is None:
                continue
            try:
                waiting = port.in_waiting
                chunk = port.read(waiting if waiting > 0 else 64)
                if chunk:
                    buffer.extend(chunk)
            except (serial.SerialException, OSError) as e:
                err_str = f"Serial port {self.current_port_name} error: {type(e).__name__}: {e}"
                logger.error(err_str)
                self.last_error = err_str
                self.connection_state = "ERROR"
                self._close_serial(reason=err_str)
                time.sleep(1.0)
                continue

            # 7. Parse framed protocol messages from buffer
            while len(buffer) > 0:
                # Find start prefix "SL:"
                idx = buffer.find(SL_PREFIX)
                if idx < 0:
                    # Keep at most last 2 bytes in case "SL:" was partially read
                    del buffer[:-2]
                    break
                if idx > 0:
                    # Discard garbage before "SL:"
                    del buffer[:idx]

                # Look for line ending marking end of command header
                newline_idx = buffer.find(b"\n")
                if newline_idx < 0:
                    # Incomplete header, wait for more data (unless buffer exceeds 2KB)
                    if len(buffer) > 2048:
                        buffer.clear()
                    break

                header_bytes = bytes(buffer[:newline_idx]).strip()
                header_str = header_bytes.decode("utf-8", errors="replace")

                # Check if this is a binary audio frame header: SL:AUDIO:<len>:<seq>
                if header_str.startswith("SL:AUDIO:"):
                    parts = header_str.split(":")
                    if len(parts) >= 3:
                        try:
                            payload_len = int(parts[2])
                            seq_num = int(parts[3]) if len(parts) >= 4 else 0
                        except ValueError:
                            payload_len = -1

                        if 0 < payload_len <= self.buffer_size_bytes and payload_len % 2 == 0:
                            total_needed = newline_idx + 1 + payload_len
                            if len(buffer) < total_needed:
                                # Incomplete binary chunk; wait for remaining bytes
                                break

                            # Extract binary PCM data
                            raw_audio = bytes(buffer[newline_idx + 1 : total_needed])
                            del buffer[:total_needed]
                            if self.is_authenticated and self.audio_streaming:
                                self._handle_audio_chunk(seq_num, raw_audio)
                                self._send_text(f"SL:AUDIO:ACK:{seq_num}\n")
                            continue

                # Check if this is a binary JPEG snapshot frame header: SL:SNAP:<len>
                if header_str.startswith("SL:SNAP:"):
                    parts = header_str.split(":")
                    if len(parts) >= 3:
                        try:
                            snap_len = int(parts[2])
                        except ValueError:
                            snap_len = -1

                        if 0 < snap_len <= MAX_SNAPSHOT_BYTES:
                            total_needed = newline_idx + 1 + snap_len
                            if len(buffer) < total_needed:
                                # Keep heartbeat alive while multi-chunk snapshot bytes arrive
                                if self.is_authenticated:
                                    self.last_heartbeat_ts = time.time()
                                break

                            raw_jpeg = bytes(buffer[newline_idx + 1 : total_needed])
                            del buffer[:total_needed]
                            if self.is_authenticated:
                                self.last_heartbeat_ts = time.time()
                                self._handle_snapshot(raw_jpeg)
                            continue

                # Normal line-delimited message: consume header line
                del buffer[: newline_idx + 1]
                self._handle_command(header_str)
                if self.auth_error_reason and not self.is_authenticated:
                    self._close_serial(reason=self.last_error or "Authentication rejected")
                    time.sleep(0.5)
                    break

            time.sleep(0.005)

        # Worker thread exiting: safely close serial port
        self._close_serial(reason="Worker thread stopped")
        self.connection_state = "OFFLINE"

    def _handle_command(self, cmd_str: str):
        """Processes line-delimited command messages from ESP32."""
        parts = cmd_str.split(":")
        if len(parts) < 2 or parts[0] != "SL":
            return

        cmd = parts[1].strip()

        # 1. Identification / Handshake: SL:IDENT:<dev_id>:<mac>:<fw_ver>
        if cmd == "IDENT":
            dev_id = parts[2].strip().upper() if len(parts) >= 3 else "PIN-001"
            if len(parts) > 4:
                # MAC address contains colons (e.g. E8:F6:0A:8C:F3:60)
                fw = parts[-1].strip()
                mac = ":".join(parts[3:-1]).strip()
            elif len(parts) == 4:
                mac = parts[3].strip()
                fw = "2.1"
            else:
                mac = ""
                fw = "2.1"

            logger.info(f"Received identification from pin '{dev_id}' (MAC: {mac}, FW: {fw}).")
            identity = (dev_id, mac.replace(":", "").replace("-", "").upper())

            # Verify authorization against credentials
            is_valid = True
            err_reason = None
            if self.verify_credential_fn:
                try:
                    import inspect
                    sig = inspect.signature(self.verify_credential_fn)
                    if len(sig.parameters) >= 2:
                        res = self.verify_credential_fn(dev_id, mac)
                    else:
                        res = self.verify_credential_fn(dev_id)
                    if isinstance(res, tuple):
                        is_valid, err_reason = res
                    else:
                        is_valid = bool(res)
                        err_reason = None if is_valid else "UNAUTHORIZED"
                except Exception as e:
                    logger.error(f"Credential check failed: {e}")
                    is_valid = False
                    err_reason = "AUTH_EXCEPTION"
            approved_enrollment = self._enroll_deadline > time.monotonic()
            self._enroll_deadline = 0.0
            if (not is_valid and err_reason in ("UNREGISTERED_DEVICE", "REVOKED")
                    and approved_enrollment and self.enroll_credential_fn):
                try:
                    is_valid, err_reason = self.enroll_credential_fn(dev_id, mac, fw)
                except (OSError, RuntimeError, ValueError):
                    logger.exception("Unable to save USB enrollment")
                    is_valid, err_reason = False, "REGISTRY_WRITE_FAILED"
            if is_valid and self._expected_pin and identity != self._expected_pin:
                is_valid, err_reason = False, "UNEXPECTED_PIN"

            if is_valid:
                self.device_id = dev_id
                self.mac_address = mac
                self.fw_version = fw
                self._expected_pin = identity
                self._attempted_ports.clear()
                self.is_authenticated = True
                self.connection_state = "AUTHENTICATED"
                self.last_error = None
                self.auth_error_reason = None
                self.last_heartbeat_ts = time.time()
                self._send_text("SL:AUTH:OK\n")
                self._send_text(f"SL:CONFIG:MAX_STREAM:{self.max_stream_duration_sec}\n")
                logger.info(f"Pin '{dev_id}' successfully authenticated over USB.")
                self._emit_device_update(state="VAD ARMED")
            else:
                if self.is_authenticated:
                    self._mark_disconnected(reason="Authentication rejected")
                self.connection_state = "ERROR"
                self.auth_error_reason = err_reason or "UNAUTHORIZED"
                self.last_error = f"Authentication rejected: {self.auth_error_reason}"
                self._send_text(f"SL:AUTH:ERR:{self.auth_error_reason}\n")
                logger.warning(f"Pin '{dev_id}' unauthorized ({self.auth_error_reason}). Authentication rejected.")

        # 2. Heartbeat Ping: SL:PING:<batt_pct>:<batt_mv>:<vad_state>
        elif cmd == "PING":
            logger.info(f"[PING-RAW] Received: '{cmd_str}'")
            if not self.is_authenticated:
                if time.monotonic() - self._last_handshake_request_ts >= HANDSHAKE_RETRY_SEC:
                    self._request_handshake()
                return

            self.last_heartbeat_ts = time.time()
            self.heartbeat_received_count += 1
            self.connection_state = "ONLINE"
            raw_b = -1
            raw_mv = -1
            if len(parts) >= 3:
                try:
                    raw_b = int(parts[2])
                except ValueError:
                    raw_b = -1
            if len(parts) >= 4:
                try:
                    raw_mv = int(parts[3])
                except ValueError:
                    raw_mv = -1

            # Validate physical battery voltage:
            # Standard 1S LiPo operating/charging range is 2800mV to 4400mV.
            # Voltage below 2800mV indicates floating ADC / missing voltage divider.
            if 2800 <= raw_mv <= 4400:
                self.battery_mv = raw_mv
                if 0 <= raw_b <= 100:
                    self.battery = raw_b
                else:
                    self.battery = calculate_lipo_percentage(raw_mv)
            else:
                self.battery_mv = -1
                self.battery = -1

            if len(parts) >= 5:
                self.vad_state = parts[4].strip()
                if self.vad_state == "MIC MUTED":
                    self.audio_streaming = False
                    self.audio_accumulator.clear()
                    self.seen_chunk_seqs.clear()

            # Parse extended hardware and VAD diagnostics from firmware (SL:PING:<batt>:<mv>:<vad>:<mic_ok>:<vad_ok>:<frames>:<peak>)
            if len(parts) >= 6:
                try:
                    self.mic_initialized = bool(int(parts[5]))
                except ValueError:
                    pass
            elif self.is_authenticated and self.vad_state in ("VAD ARMED", "SPEECH DETECTED"):
                self.mic_initialized = True

            if len(parts) >= 7:
                try:
                    self.vad_initialized = bool(int(parts[6]))
                except ValueError:
                    pass
            elif self.is_authenticated and self.vad_state in ("VAD ARMED", "SPEECH DETECTED"):
                self.vad_initialized = True

            if len(parts) >= 8:
                try:
                    self.audio_frames_captured = int(parts[7])
                except ValueError:
                    pass

            if len(parts) >= 9:
                try:
                    self.firmware_peak = int(parts[8])
                except ValueError:
                    pass

            if len(parts) >= 10:
                reason = parts[9].strip()
                if self.vad_state == "VAD DISARMED":
                    self.vad_explicitly_disarmed = True
                    self.vad_disarm_reason = reason
                elif self.vad_state in ("VAD ARMED", "SPEECH DETECTED"):
                    self.vad_explicitly_disarmed = False
                    self.vad_disarm_reason = None

            self._send_text("SL:PONG\n")
            if not self.audio_streaming:
                self._emit_device_update(state=self.vad_state or "VAD ARMED")

        elif not self.is_authenticated:
            return

        elif cmd == "MIC" and self.is_authenticated and len(parts) >= 3:
            if parts[2] == "MUTED":
                self.vad_state = "MIC MUTED"
                self.audio_streaming = False
                self.audio_accumulator.clear()
                self.seen_chunk_seqs.clear()
            elif parts[2] == "UNMUTED":
                self.vad_state = "VAD DISARMED" if self.vad_explicitly_disarmed else "VAD ARMED"
            else:
                return
            self._emit_device_update(state=self.vad_state)

        # 3. Audio Stream Start: SL:STREAM_START:<seq>
        elif cmd in ("STREAM_START", "AUDIO_START"):
            if self.vad_state == "MIC MUTED":
                return
            try:
                seq = int(parts[2]) if len(parts) >= 3 else 0
            except ValueError:
                return
            self.current_stream_seq = seq
            self._flushed_stream_seq = None
            self.audio_streaming = True
            self.audio_analyzing = False
            self.vad_state = "STREAMING AUDIO (USB)"
            self.audio_accumulator.clear()
            self.seen_chunk_seqs.clear()
            self.current_chunk_seq = 0
            logger.info(f"[USB-AUDIO] Audio stream #{seq} started from '{self.device_id}'. (Sample rate: {self.sample_rate}Hz, 16-bit Mono, Buffer: {self.buffer_size_bytes}B)")
            self._emit_device_update(state="STREAMING AUDIO (USB)")

        # 4. Audio Stream End: SL:STREAM_END:<seq>:<total_bytes>
        elif cmd in ("STREAM_END", "AUDIO_END"):
            try:
                seq = int(parts[2]) if len(parts) >= 3 else 0
            except ValueError:
                return
            if not self.audio_streaming or seq != self.current_stream_seq:
                return
            logger.info(f"[USB-AUDIO] Audio stream #{seq} finished over USB. Accumulated {len(self.audio_accumulator)} bytes ({self.audio_chunks_received} chunks).")
            self.audio_streaming = False
            self.seen_chunk_seqs.clear()
            pcm_data = bytes(self.audio_accumulator)
            self.audio_accumulator.clear()

            self.vad_state = "ANALYZING SPEECH"
            self.audio_analyzing = True
            self._emit_device_update(state="ANALYZING SPEECH")

            if self.on_audio_complete and self.device_id and len(pcm_data) >= 3200:
                try:
                    self.on_audio_complete(self.device_id, pcm_data)
                except Exception as e:
                    logger.error(f"[USB-AUDIO] Error invoking on_audio_complete: {e}")

            # Safely return authoritative state to VAD ARMED
            self.vad_state = "VAD ARMED"
            self.audio_analyzing = False
            self._emit_device_update(state="VAD ARMED")

        # 5. Diagnostic Log: SL:LOG:<message>
        elif cmd == "LOG":
            msg = ":".join(parts[2:])
            logger.debug(f"[PIN-FW] {msg}")

        # 6. Explicit VAD Protocol Handlers: SL:VAD:<action>
        elif cmd == "VAD":
            sub_action = parts[2].strip().upper() if len(parts) >= 3 else ""
            if sub_action == "DISARMED":
                self.vad_explicitly_disarmed = True
                self.vad_state = "VAD DISARMED"
                self.vad_disarm_reason = parts[3].strip() if len(parts) >= 4 else "Hardware request"
                logger.warning(f"[VAD-STATE] Device reports VAD DISARMED: {self.vad_disarm_reason}")
                self._emit_device_update(state="VAD DISARMED")
            elif sub_action == "ARMED":
                self.vad_explicitly_disarmed = False
                self.vad_state = "VAD ARMED"
                self.vad_disarm_reason = None
                logger.info("[VAD-STATE] Device reports VAD ARMED.")
                self._emit_device_update(state="VAD ARMED")

        elif cmd in ("MIC", "MUTE_ACK") and self.is_authenticated:
            if cmd == "MIC":
                if len(parts) != 3 or parts[2] not in ("MUTED", "UNMUTED"):
                    return
                muted = parts[2] == "MUTED"
            else:
                if len(parts) != 4 or parts[3] not in ("0", "1"):
                    return
                muted = parts[3] == "1"
            if muted:
                self.audio_streaming = False
                self.audio_accumulator.clear()
                self.seen_chunk_seqs.clear()
            self.vad_state = "MIC MUTED" if muted else ("VAD DISARMED" if self.vad_explicitly_disarmed else "VAD ARMED")
            self._emit_device_update(state=self.vad_state)
            if cmd == "MUTE_ACK" and self.on_mute_ack:
                self.on_mute_ack(self.device_id, parts[2], muted)

        elif cmd == "CONFIG":
            logger.info(f"[USB-CFG] Pin acknowledged config: {cmd_str}")

    def _handle_audio_chunk(self, seq: int, raw_bytes: bytes):
        """Appends verified binary PCM chunk to stream accumulator with sequence & metric tracking."""
        now = time.time()
        self.last_heartbeat_ts = now
        if self.last_chunk_time > 0:
            self.time_between_chunks_ms = (now - self.last_chunk_time) * 1000.0
        self.last_chunk_time = now

        if self.vad_state == "MIC MUTED":
            return
        if self._flushed_stream_seq is not None and self.current_stream_seq == self._flushed_stream_seq:
            return
        if seq in self.seen_chunk_seqs:
            self.duplicate_chunks += 1
            logger.info(f"[USB-AUDIO] Duplicate audio chunk #{seq} ignored; re-acknowledging.")
            return

        # Sequence gap detection
        if self.current_chunk_seq > 0 and seq > self.current_chunk_seq + 1:
            gap = seq - (self.current_chunk_seq + 1)
            self.missing_chunks += gap
            logger.warning(f"[USB-AUDIO] Chunk sequence gap! Expected #{self.current_chunk_seq + 1}, received #{seq} (Gap: {gap}, Total missing: {self.missing_chunks})")
        self.current_chunk_seq = seq
        self.seen_chunk_seqs.add(seq)

        self.audio_chunks_received += 1
        self.audio_frames_received += max(1, len(raw_bytes) // 640)

        # Audio RMS and Peak Calculation
        if len(raw_bytes) >= 2:
            try:
                audio_np = np.frombuffer(raw_bytes, dtype=np.int16)
                peak_val = float(np.max(np.abs(audio_np))) / 32768.0
                rms_val = float(np.sqrt(np.mean(audio_np.astype(np.float32) ** 2))) / 32768.0
                self.last_audio_peak = round(peak_val, 4)
                self.last_audio_rms = round(rms_val, 4)
            except Exception:
                pass

        self.audio_accumulator.extend(raw_bytes)
        if not self.audio_streaming:
            self.audio_streaming = True
            self.vad_state = "STREAMING AUDIO (USB)"
            self._emit_device_update(state="STREAMING AUDIO (USB)")

        if self.max_stream_duration_sec > 0:
            limit_bytes = self.max_stream_duration_sec * PCM16_BYTES_PER_SEC
            if len(self.audio_accumulator) >= limit_bytes:
                pcm_data = bytes(self.audio_accumulator[:limit_bytes])
                self.audio_accumulator.clear()
                self.seen_chunk_seqs.clear()
                self.audio_streaming = False
                self._flushed_stream_seq = self.current_stream_seq
                logger.info(
                    f"[USB-AUDIO] Stream #{self.current_stream_seq} reached {self.max_stream_duration_sec}s limit "
                    f"({len(pcm_data)} bytes); flushing immediately for analysis."
                )
                self.vad_state = "ANALYZING SPEECH"
                self.audio_analyzing = True
                self._emit_device_update(state="ANALYZING SPEECH")
                if self.on_audio_complete and self.device_id and len(pcm_data) >= 3200:
                    try:
                        self.on_audio_complete(self.device_id, pcm_data)
                    except Exception as e:
                        logger.error(f"[USB-AUDIO] Error invoking on_audio_complete: {e}")
                self.vad_state = "VAD ARMED"
                self.audio_analyzing = False
                self._emit_device_update(state="VAD ARMED")

    def _handle_snapshot(self, jpeg_bytes: bytes):
        """Dispatches a completed binary JPEG snapshot received over USB."""
        if not jpeg_bytes:
            return
        logger.info(
            f"[USB-SNAP] Received camera snapshot from '{self.device_id}' ({len(jpeg_bytes)} bytes)."
        )
        if self.on_snapshot_received and self.device_id:
            try:
                self.on_snapshot_received(self.device_id, jpeg_bytes)
            except Exception as e:
                logger.error(f"[USB-SNAP] Error invoking on_snapshot_received: {e}")

    def _emit_device_update(self, state: str = "VAD ARMED"):
        """Emits unified device status dict to callback for dashboard and backend."""
        now_str = time.strftime("%H:%M:%S")
        runtime_str = "--"
        if self.battery >= 0:
            runtime_str = "Unknown"

        dev_dict = {
            "id": self.device_id or "PIN-001",
            "online": self.is_authenticated,
            "direct_online": self.is_authenticated,
            "relay_online": False,
            "connection_source": "USB",
            "state": state,
            "network": f"USB CDC ({self.current_port_name or 'COM'})",
            "lastSeen": f"Active via USB at {now_str}",
            "cpuMhz": 160,
            "rssi": -30,  # Direct USB cable is perfect link quality
            "estRuntime": runtime_str,
            "battery": self.battery,
            "batteryMv": self.battery_mv,
            "battery_valid": self.battery_valid,
            "battery_status": self.battery_status,
            "vad_armed": self.is_vad_armed,
            "speech_detected": self.speech_detected,
            "mic_initialized": self.mic_initialized,
            "vad_initialized": self.vad_initialized,
            "audio_frames_received": self.audio_frames_received,
            "audio_chunks_received": self.audio_chunks_received,
            "paired": True,
            "port": self.current_port_name,
            "fwVersion": self.fw_version or "2.1",
            "mac": self.mac_address or "",
        }

        if self.on_device_update:
            try:
                self.on_device_update(dev_dict)
            except Exception as e:
                logger.error(f"Error in on_device_update callback: {e}")

    def get_status(self) -> Dict[str, Any]:
        """Returns live diagnostic summary of USB subsystem including 9-stage pipeline state."""
        now = time.time()
        port_open = self.serial_port_open
        worker_running = bool(self.running and self.thread and self.thread.is_alive())
        heartbeat_fresh = (now - self.last_heartbeat_ts <= HEARTBEAT_TIMEOUT_SEC) if self.last_heartbeat_ts > 0 else False
        is_online = port_open and self.is_authenticated and heartbeat_fresh
        sec_since_heartbeat = round(now - self.last_heartbeat_ts, 1) if self.last_heartbeat_ts > 0 else -1.0

        available_ports = self.scan_ports()
        pin_candidate = any(p["is_esp32"] for p in available_ports) or (self.current_port_name is not None)

        effective_error = self.last_open_error or self.last_error or self.auth_error_reason

        return {
            "status": "connected" if is_online else ("connecting" if (self.connection_state in ("REQUESTED", "OPENING PORT", "PORT OPEN", "HANDSHAKE WAITING")) else "disconnected"),
            "connection_state": self.connection_state,
            "serial_port_open": port_open,
            "last_open_error": self.last_open_error,
            "last_error": effective_error,
            "last_disconnect_reason": self.last_disconnect_reason,
            "worker_running": worker_running,
            "port": self.current_port_name,
            "device_id": self.device_id,
            "mac": self.mac_address,
            "fw_version": self.fw_version,
            "is_authenticated": self.is_authenticated,
            "auth_error": self.auth_error_reason,
            "is_online": is_online,
            "vad_state": self.vad_state,
            "audio_streaming": self.audio_streaming,
            "accumulated_bytes": len(self.audio_accumulator),
            "battery": self.battery,
            "battery_mv": self.battery_mv,
            "battery_valid": self.battery_valid,
            "battery_status": self.battery_status,
            "heartbeat_fresh": heartbeat_fresh,
            "last_heartbeat_sec_ago": sec_since_heartbeat,
            # Audio & VAD Pipeline Diagnostics (Requirements 2, 3, 5)
            "mic_initialized": self.mic_initialized,
            "vad_initialized": self.vad_initialized,
            "vad_armed": self.is_vad_armed,
            "speech_detected": self.speech_detected,
            "audio_analyzing": self.audio_analyzing,
            "audio_frames_captured": self.audio_frames_captured,
            "audio_frames_received": self.audio_frames_received,
            "audio_chunks_received": self.audio_chunks_received,
            "audio_peak": self.last_audio_peak,
            "audio_rms": self.last_audio_rms,
            "firmware_peak": self.firmware_peak,
            "sequence_gaps": self.missing_chunks,
            "duplicate_chunks": self.duplicate_chunks,
            "time_between_chunks_ms": round(self.time_between_chunks_ms, 1),
            "sample_rate": self.sample_rate,
            "bit_depth": self.bit_depth,
            "channels": self.channels,
            "buffer_size_bytes": self.buffer_size_bytes,
            "max_stream_duration_sec": self.max_stream_duration_sec,
            "vad_explicitly_disarmed": self.vad_explicitly_disarmed,
            "vad_disarm_reason": self.vad_disarm_reason,
            "vad_status_reason": self.vad_status_reason,
            # 9-stage pipeline diagnostics
            "stages": {
                "1_port_detected": pin_candidate,
                "2_port_open": port_open,
                "3_identity_received": bool(self.device_id),
                "4_auth_accepted": self.is_authenticated,
                "5_heartbeat_received": self.heartbeat_received_count > 0,
                "6_pin_online": is_online,
                "7_vad_armed": self.is_vad_armed,
                "8_audio_streaming": self.audio_streaming,
                "9_audio_processing": self.audio_analyzing,
                # Explicit separate pipeline states (Requirement 5)
                "device_connected": is_online,
                "mic_initialized": self.mic_initialized,
                "audio_frames_received": (self.audio_chunks_received > 0 or self.audio_frames_captured > 0),
                "vad_initialized": self.vad_initialized,
                "vad_armed": self.is_vad_armed,
                "speech_detected": self.speech_detected,
                "audio_analyzing": self.audio_analyzing,
            },
            "available_ports": available_ports,
        }
