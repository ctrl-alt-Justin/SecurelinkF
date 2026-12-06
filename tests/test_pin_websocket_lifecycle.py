import asyncio
import contextlib
import io
import json
import os
import re
import secrets
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from websockets.server import ServerProtocol

WORKSPACE_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SECURELINK_DIR = os.path.join(WORKSPACE_ROOT, "securelinkdb")
if SECURELINK_DIR not in sys.path:
    sys.path.insert(0, SECURELINK_DIR)

import server


class _FakePinWebSocket:
    def __init__(self, query_params=None, headers=None, incoming=None, host="192.168.7.116"):
        self.query_params = query_params or {}
        self.headers = headers or {}
        self.client = SimpleNamespace(host=host)
        self._incoming = list(incoming or [])
        self.accepted = False
        self.sent_texts = []
        self.closed = False
        self.close_code = None
        self.close_reason = None

    async def accept(self):
        self.accepted = True

    async def send_text(self, data: str):
        self.sent_texts.append(data)

    async def close(self, code: int = 1000, reason: str = ""):
        self.closed = True
        self.close_code = code
        self.close_reason = reason

    async def receive(self):
        if self._incoming:
            nxt = self._incoming.pop(0)
            if isinstance(nxt, BaseException):
                raise nxt
            return nxt
        raise server.WebSocketDisconnect(code=1000, reason="client eof")


class TestPinWebSocketLifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_creds_file = os.path.join(self.temp_dir.name, "device_credentials.json")
        self.temp_codes_file = os.path.join(self.temp_dir.name, "active_pairing_codes.json")

        self.creds_patch = patch("server.DEVICE_CREDENTIALS_FILE", self.temp_creds_file)
        self.codes_patch = patch("server.ACTIVE_PAIRING_CODES_FILE", self.temp_codes_file)
        self.creds_patch.start()
        self.codes_patch.start()

        server.active_pairing_codes.clear()
        server.pending_registrations.clear()
        server.registered_devices.clear()
        server.active_pins.clear()
        server.pin_active_sockets.clear()

    async def asyncTearDown(self):
        server.active_pairing_codes.clear()
        server.pending_registrations.clear()
        server.registered_devices.clear()
        server.active_pins.clear()
        server.pin_active_sockets.clear()
        self.codes_patch.stop()
        self.creds_patch.stop()
        self.temp_dir.cleanup()

    def _register_pin(self, device_id: str, token: str):
        creds = server.load_device_credentials()
        creds[device_id] = {
            "token_hash": server.hash_device_token(token),
            "registered_at": "2026-12-04 12:00:00",
            "fw_version": "2.1",
            "mac": "E8:F6:0A:8C:F3:60",
        }
        server.save_device_credentials(creds)

    async def test_01_valid_pin_authenticates_pings_and_logs_disconnect_code(self):
        device_id = "PIN-F360"
        token = secrets.token_hex(32)
        self._register_pin(device_id, token)

        ws = _FakePinWebSocket(
            query_params={"device_id": device_id, "token": token},
            incoming=[
                {"type": "websocket.receive", "text": "PING:-54:88:4020"},
                {"type": "websocket.disconnect", "code": 1001, "reason": "going away"},
            ],
        )

        buf = io.StringIO()
        with patch.object(server, "broadcast_to_ui", new=AsyncMock()), \
             patch.object(server, "broadcast_to_clients", new=AsyncMock()), \
             contextlib.redirect_stdout(buf):
            await server.pin_websocket_endpoint(ws)

        logs = buf.getvalue()
        self.assertTrue(ws.accepted)
        self.assertIn("[WS-PIN] Accepted socket for 'PIN-F360'", logs)
        self.assertIn("[WS-AUTH] Smart Pin 'PIN-F360' authenticated successfully.", logs)
        self.assertIn("[WS-PIN] PIN-F360 connected and authenticated", logs)
        self.assertIn("code=1001", logs)
        self.assertIn("going away", logs)

        sent = [json.loads(ws.sent_texts[0]), ws.sent_texts[1]]
        self.assertEqual(sent[0]["type"], "auth_ok")
        self.assertEqual(sent[1], "PONG")
        self.assertNotIn(device_id, server.pin_active_sockets)

    async def test_02_disconnect_during_auth_challenge_logs_reason_and_code_never_silent(self):
        device_id = "PIN-F360"
        token = secrets.token_hex(32)
        self._register_pin(device_id, token)

        ws = _FakePinWebSocket(
            query_params={"device_id": device_id, "token": "wrong-token"},
            incoming=[
                {"type": "websocket.disconnect", "code": 1002, "reason": "protocol error"},
            ],
        )

        buf = io.StringIO()
        with patch.object(server, "broadcast_to_ui", new=AsyncMock()), \
             patch.object(server, "broadcast_to_clients", new=AsyncMock()), \
             contextlib.redirect_stdout(buf):
            await server.pin_websocket_endpoint(ws)

        logs = buf.getvalue()
        self.assertIn("[WS-PIN] Accepted socket for 'PIN-F360'", logs)
        self.assertIn("reason=TOKEN_MISMATCH", logs)
        self.assertIn("code=1002", logs)
        self.assertIn("protocol error", logs)
        self.assertNotIn(device_id, server.registered_devices)
        self.assertNotIn(device_id, server.pin_active_sockets)

    async def test_03_unregistered_missing_token_closes_with_4401_and_diagnostic_reason(self):
        ws = _FakePinWebSocket(
            query_params={"device_id": "PIN-9999"},
            incoming=[
                server.WebSocketDisconnect(code=1000, reason="bye"),
            ],
        )

        buf = io.StringIO()
        with patch.object(server, "broadcast_to_ui", new=AsyncMock()), \
             patch.object(server, "broadcast_to_clients", new=AsyncMock()), \
             contextlib.redirect_stdout(buf):
            await server.pin_websocket_endpoint(ws)

        logs = buf.getvalue()
        self.assertIn("reason=MISSING_TOKEN", logs)
        self.assertIn("WebSocketDisconnect during auth", logs)
        self.assertIn("code=1000", logs)

        # Also verify explicit auth failure closes with 4401 when auth loop finishes without valid creds
        ws_fail = _FakePinWebSocket(
            query_params={"device_id": "PIN-9999"},
            incoming=[
                {"type": "websocket.receive", "text": json.dumps({"type": "auth", "device_id": "PIN-9999", "token": "bad"})},
                asyncio.TimeoutError(),
            ],
        )
        buf_fail = io.StringIO()
        with patch.object(server, "broadcast_to_ui", new=AsyncMock()), \
             patch.object(server, "broadcast_to_clients", new=AsyncMock()), \
             contextlib.redirect_stdout(buf_fail):
            await server.pin_websocket_endpoint(ws_fail)

        fail_logs = buf_fail.getvalue()
        self.assertIn("reason=UNREGISTERED_DEVICE", fail_logs)
        self.assertIn("closing with code=4401", fail_logs)
        self.assertTrue(ws_fail.closed)
        self.assertEqual(ws_fail.close_code, 4401)
        self.assertEqual(json.loads(ws_fail.sent_texts[-1])["reason"], "UNREGISTERED_DEVICE")

    def test_04_esp32_extra_headers_fix_prevents_websockets_invalid_opcode(self):
        # Old firmware appended trailing "\r\n", which caused sendHeader() to emit "\r\n\r\n" before User-Agent
        old_extra = "X-Device-Id: PIN-F360\r\nX-Device-Token: abc\r\n"
        old_raw = (
            "GET /?device_id=PIN-F360&token=abc HTTP/1.1\r\n"
            "Host: 192.168.7.1:8080\r\n"
            "Connection: Upgrade\r\n"
            "Upgrade: websocket\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
            f"{old_extra}\r\n"
            "User-Agent: arduino-WebSocket-Client\r\n\r\n"
        ).encode("ascii")
        old_proto = ServerProtocol()
        old_proto.receive_data(old_raw)
        old_req = old_proto.events_received()[0]
        old_proto.send_response(old_proto.accept(old_req))
        old_proto.receive_data(b"")
        self.assertIsNotNone(old_proto.parser_exc)

        # Fixed firmware omits trailing "\r\n" so sendHeader()'s "\r\n" cleanly joins User-Agent into headers
        fixed_extra = "X-Device-Id: PIN-F360\r\nX-Device-Token: abc"
        fixed_raw = (
            "GET /?device_id=PIN-F360&token=abc HTTP/1.1\r\n"
            "Host: 192.168.7.1:8080\r\n"
            "Connection: Upgrade\r\n"
            "Upgrade: websocket\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
            f"{fixed_extra}\r\n"
            "User-Agent: arduino-WebSocket-Client\r\n\r\n"
        ).encode("ascii")
        fixed_proto = ServerProtocol()
        fixed_proto.receive_data(fixed_raw)
        fixed_req = fixed_proto.events_received()[0]
        fixed_proto.send_response(fixed_proto.accept(fixed_req))
        fixed_proto.receive_data(b"")
        self.assertIsNone(fixed_proto.parser_exc)
        self.assertEqual(fixed_req.headers.get("User-Agent"), "arduino-WebSocket-Client")
        self.assertEqual(fixed_req.headers.get("X-Device-Token"), "abc")

    def test_05_firmware_protocol_ble_deinit_and_keepalive_settings(self):
        esp32_path = os.path.join(WORKSPACE_ROOT, "esp32code.txt")
        with open(esp32_path, "r", encoding="utf-8") as f:
            code = f.read()

        self.assertNotIn('"\\r\\nX-Device-Token: " + pin_device_token + "\\r\\n"', code)
        self.assertNotIn('"X-Device-Id: " + pin_device_id + "\\r\\n";', code)
        self.assertIn("ws.enableHeartbeat(15000, 10000, 3);", code)
        self.assertIn("const unsigned long WS_CONNECT_TIMEOUT_MS = 10000;", code)
        self.assertIn("const unsigned long WS_PONG_TIMEOUT_MS = 30000;", code)
        self.assertIn("closeCode=%u, reason='%s'", code)
        self.assertIn("case WStype_ERROR:", code)
        self.assertIn("case WStype_PONG:", code)
        self.assertNotIn("bleProvisioningActive && !bootWifiWatchActive", code)

        # Ensure BLE deinit happens inside stopBleProvisioning before triggerWsConnect = true
        stop_match = re.search(r"void stopBleProvisioning\(\)\s*\{(?P<body>.*?)\n\}", code, re.S)
        self.assertIsNotNone(stop_match)
        stop_body = stop_match.group("body")
        self.assertLess(stop_body.index("BLEDevice::deinit(false);"), stop_body.index("triggerWsConnect = true;"))


if __name__ == "__main__":
    unittest.main()
