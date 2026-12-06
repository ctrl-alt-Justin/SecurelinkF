import asyncio
import json
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import WebSocketDisconnect

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import server
from usb_manager import USBDeviceManager


class _MockSerial:
    def __init__(self):
        self.is_open = True
        self.written = bytearray()

    def write(self, data: bytes) -> int:
        self.written.extend(data)
        return len(data)

    def flush(self):
        pass


class _FakeMobileWebSocket:
    def __init__(self, incoming_messages, query_params=None, headers=None):
        self.incoming = list(incoming_messages)
        self.query_params = query_params or {"device_id": "MOB-MUTE-TEST", "token": "tok"}
        self.headers = headers or {"host": "127.0.0.1:8080"}
        self.client = SimpleNamespace(host="127.0.0.1")
        self.sent_texts = []
        self.accepted = False
        self.closed = False

    async def accept(self):
        self.accepted = True

    async def receive(self):
        if self.incoming:
            return self.incoming.pop(0)
        raise WebSocketDisconnect(code=1000)

    async def send_text(self, text: str):
        self.sent_texts.append(text)

    async def close(self, code: int = 1000, reason: str = ""):
        self.closed = True


class TestPinMuteControl(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self._prev_reg = dict(server.registered_devices)
        self._prev_active_pins = dict(server.active_pins)
        self._prev_pin_sockets = dict(server.pin_active_sockets)
        self._prev_muted = dict(server.pin_muted_states)
        self._prev_ui = set(server.ui_clients)
        self._prev_mobile = dict(server.active_mobile_clients)
        self._prev_usb_mgr = server.usb_mgr
        server.pin_muted_states.clear()

    def tearDown(self):
        server.registered_devices.clear()
        server.registered_devices.update(self._prev_reg)
        server.active_pins.clear()
        server.active_pins.update(self._prev_active_pins)
        server.pin_active_sockets.clear()
        server.pin_active_sockets.update(self._prev_pin_sockets)
        server.pin_muted_states.clear()
        server.pin_muted_states.update(self._prev_muted)
        server.ui_clients.clear()
        server.ui_clients.update(self._prev_ui)
        server.active_mobile_clients.clear()
        server.active_mobile_clients.update(self._prev_mobile)
        server.usb_mgr = self._prev_usb_mgr

    async def test_01_set_pin_mute_state_updates_state_relays_and_broadcasts(self):
        pin_id = "PIN-MUTE-01"
        pin_ws = MagicMock()
        pin_ws.send_text = AsyncMock()
        ui_ws = MagicMock()
        ui_ws.send_text = AsyncMock()
        mobile_ws = MagicMock()
        mobile_ws.send_text = AsyncMock()

        server.registered_devices[pin_id] = {
            "id": pin_id,
            "online": True,
            "direct_online": True,
            "relay_online": False,
            "state": "VAD ARMED",
            "network": "Campus Wi-Fi",
            "lastSeen": "Just now",
            "battery": 90,
            "rssi": -55,
            "paired": True,
        }
        server.active_pins[pin_ws] = pin_id
        server.pin_active_sockets[pin_id] = pin_ws
        server.ui_clients.add(ui_ws)
        server.active_mobile_clients[mobile_ws] = {"device_id": "MOB-01"}

        mock_usb = MagicMock()
        mock_usb.is_authenticated = True
        mock_usb.serial_port_open = True
        mock_usb.device_id = pin_id
        mock_usb.last_heartbeat_ts = 10_000_000_000.0
        mock_usb.battery = 90
        mock_usb.battery_mv = 4050
        mock_usb.battery_valid = True
        mock_usb.battery_status = "OK"
        mock_usb.is_vad_armed = True
        mock_usb.speech_detected = False
        mock_usb.mic_initialized = True
        mock_usb.vad_initialized = True
        mock_usb.audio_frames_received = 10
        mock_usb.audio_chunks_received = 0
        mock_usb.vad_status_reason = "OPERATIONAL"
        mock_usb.audio_streaming = False
        mock_usb.vad_state = "VAD ARMED"
        mock_usb.current_port_name = "COM4"
        mock_usb.send_mute_command = MagicMock(return_value=True)
        server.usb_mgr = mock_usb

        res_mute = await server.set_pin_mute_state(pin_id, True)
        self.assertTrue(res_mute["muted"])
        self.assertTrue(server.is_pin_muted(pin_id))
        self.assertTrue(server.registered_devices[pin_id]["muted"])
        self.assertEqual(server.registered_devices[pin_id]["state"], "MIC MUTED")
        pin_ws.send_text.assert_awaited_with("CMD:MUTE")
        mock_usb.send_mute_command.assert_called_with(True, device_id=pin_id)

        sent_events = [json.loads(c.args[0]) for c in mobile_ws.send_text.await_args_list]
        mute_events = [e for e in sent_events if e.get("event_type") == "pin_mute_update"]
        self.assertEqual(len(mute_events), 1)
        self.assertTrue(mute_events[0]["muted"])
        self.assertEqual(mute_events[0]["device"]["state"], "MIC MUTED")

        res_unmute = await server.set_pin_mute_state(pin_id, False)
        self.assertFalse(res_unmute["muted"])
        self.assertFalse(server.is_pin_muted(pin_id))
        self.assertFalse(server.registered_devices[pin_id]["muted"])
        self.assertEqual(server.registered_devices[pin_id]["state"], "VAD ARMED")
        pin_ws.send_text.assert_awaited_with("CMD:UNMUTE")
        mock_usb.send_mute_command.assert_called_with(False, device_id=pin_id)

    async def test_02_muted_pin_suppresses_audio_processing_and_resumes_on_unmute(self):
        pin_id = "PIN-MUTE-02"
        server.registered_devices[pin_id] = {
            "id": pin_id,
            "online": True,
            "state": "VAD ARMED",
            "battery": 85,
            "rssi": -58,
            "paired": True,
        }
        pcm_payload = b"\x01\x00" * 8000  # 16,000 bytes (>= 4800 minimum)

        with patch.object(
            server,
            "process_audio_buffer",
            return_value=(
                server.TranscriptionResult(
                    status=server.TranscriptionStatus.NO_SPEECH,
                    reason="test",
                ),
                pcm_payload,
            ),
        ) as mock_process:
            await server.set_pin_mute_state(pin_id, True)
            await server.handle_completed_audio(pin_id, pcm_payload, source="ESP32_DIRECT")
            server._on_usb_audio_complete(pin_id, pcm_payload)
            mock_process.assert_not_called()

            await server.set_pin_mute_state(pin_id, False)
            await server.handle_completed_audio(pin_id, pcm_payload, source="ESP32_DIRECT")
            mock_process.assert_called_once()

    async def test_03_mobile_websocket_set_pin_mute_and_sync_init_and_usb_serial(self):
        pin_id = "PIN-MUTE-03"
        pin_ws = MagicMock()
        pin_ws.send_text = AsyncMock()
        server.registered_devices[pin_id] = {
            "id": pin_id,
            "online": True,
            "direct_online": True,
            "relay_online": False,
            "state": "VAD ARMED",
            "network": "Campus Wi-Fi",
            "lastSeen": "Just now",
            "battery": 88,
            "rssi": -60,
            "paired": True,
        }
        server.active_pins[pin_ws] = pin_id
        server.pin_active_sockets[pin_id] = pin_ws

        usb_mgr = USBDeviceManager()
        mock_ser = _MockSerial()
        usb_mgr.serial_port = mock_ser
        usb_mgr.is_authenticated = True
        usb_mgr.device_id = pin_id
        usb_mgr.last_heartbeat_ts = 10_000_000_000.0
        server.usb_mgr = usb_mgr

        fake_mobile_info = {
            "device_id": "MOB-MUTE-TEST",
            "user_name": "Tester",
            "role": "Teacher",
        }
        incoming = [
            {"text": json.dumps({"type": "set_pin_mute", "pin_id": pin_id, "muted": True})},
        ]
        fake_ws = _FakeMobileWebSocket(incoming)

        with patch.object(server.mobile_pairing_mgr, "verify_mobile_token", return_value=(True, fake_mobile_info)), \
             patch.object(server.mobile_pairing_mgr, "update_device_presence"), \
             patch.object(server.incident_store, "list_incidents", return_value=[]):
            await server.mobile_websocket_endpoint(fake_ws)

        sent_pkts = [json.loads(t) for t in fake_ws.sent_texts]
        self.assertEqual(sent_pkts[0]["event_type"], "mobile_sync_init")
        self.assertIn("pin_muted_states", sent_pkts[0])
        self.assertIn("pin_mute_update", [p.get("event_type") for p in sent_pkts])

        self.assertTrue(server.is_pin_muted(pin_id))
        self.assertIn(b"SL:MUTE\n", bytes(mock_ser.written))
        pin_ws.send_text.assert_awaited_with("CMD:MUTE")

        # Verify reconnect hydration returns muted state in mobile_sync_init & REST status
        reconnect_ws = _FakeMobileWebSocket([])
        with patch.object(server.mobile_pairing_mgr, "verify_mobile_token", return_value=(True, fake_mobile_info)), \
             patch.object(server.mobile_pairing_mgr, "update_device_presence"), \
             patch.object(server.incident_store, "list_incidents", return_value=[]):
            await server.mobile_websocket_endpoint(reconnect_ws)

        reconnect_pkts = [json.loads(t) for t in reconnect_ws.sent_texts]
        sync_msg = reconnect_pkts[0]
        self.assertTrue(sync_msg["pin_muted_states"].get(pin_id))
        synced_devs = {d["id"]: d for d in sync_msg["devices"]}
        self.assertTrue(synced_devs[pin_id]["muted"])
        self.assertEqual(synced_devs[pin_id]["state"], "MIC MUTED")

        status_res = await server.get_pin_status(pin_id)
        self.assertTrue(status_res["muted"])
        self.assertEqual(status_res["state"], "MIC MUTED")

    async def test_04_usb_reconnect_reapplies_mute_state(self):
        pin_id = "PIN-MUTE-04"
        server.pin_muted_states[pin_id] = True
        server.registered_devices[pin_id] = {
            "id": pin_id,
            "online": False,
            "state": "OFFLINE",
        }
        mock_usb = MagicMock()
        mock_usb.send_mute_command = MagicMock(return_value=True)
        server.usb_mgr = mock_usb

        server._on_usb_device_update({
            "id": pin_id,
            "online": True,
            "direct_online": True,
            "relay_online": False,
            "state": "VAD ARMED",
        })
        self.assertEqual(server.registered_devices[pin_id]["state"], "MIC MUTED")
        self.assertTrue(server.registered_devices[pin_id]["muted"])
        mock_usb.send_mute_command.assert_called_once_with(True, device_id=pin_id)


if __name__ == "__main__":
    unittest.main()
