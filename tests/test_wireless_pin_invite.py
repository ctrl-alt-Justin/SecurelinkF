import asyncio
import ast
import re
import time
import unittest
from pathlib import Path
from types import SimpleNamespace


class HttpError(Exception):
    def __init__(self, status_code, detail):
        self.status_code = status_code
        self.detail = detail


class WirelessInviteTests(unittest.TestCase):
    def setUp(self):
        source = Path(__file__).resolve().parents[1] / "securelinkdb" / "server.py"
        tree = ast.parse(source.read_text(encoding="utf-8"))
        names = {"_wireless_invite_state", "select_wireless_enrollment_pin",
                 "wireless_pin_invite_status"}
        funcs = [n for n in tree.body if getattr(n, "name", None) in names]
        for func in funcs:
            func.decorator_list = []
        self.code = "ab" * 16
        self.invite = {"wireless_enrollment": True, "expires_at": 300, "used": False,
                       "device_id": None}
        self.ns = {"active_pairing_codes": {self.code: self.invite},
                   "time": SimpleNamespace(time=lambda: 100), "re": re,
                   "HTTPException": HttpError, "pin_registration_lock": asyncio.Lock(),
                   "pin_active_sockets": {}, "load_device_credentials": lambda: {}}
        exec(compile(ast.Module(body=funcs, type_ignores=[]), str(source), "exec"), self.ns)

    def select(self, device_id):
        return asyncio.run(self.ns["select_wireless_enrollment_pin"](
            {"code": self.code, "device_id": device_id}
        ))

    def state(self):
        return asyncio.run(self.ns["wireless_pin_invite_status"]({"code": self.code}))["state"]

    def test_ready_only_after_one_bound_pin_authenticates(self):
        self.assertEqual(self.state(), "waiting_for_scan")
        self.select("PIN-F360")
        with self.assertRaises(HttpError) as error:
            self.select("PIN-2222")
        self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.state(), "connecting")
        self.invite["used"] = True
        self.ns["pin_active_sockets"]["PIN-2222"] = object()
        self.assertEqual(self.state(), "connecting")
        self.ns["pin_active_sockets"]["PIN-F360"] = object()
        self.assertEqual(self.state(), "ready")

    def test_expired_or_previously_enrolled_pin_is_rejected(self):
        self.invite["expires_at"] = 50
        self.assertEqual(self.state(), "expired")
        with self.assertRaises(HttpError) as error:
            self.select("PIN-F360")
        self.assertEqual(error.exception.status_code, 410)
        self.invite["expires_at"] = 300
        self.ns["load_device_credentials"] = lambda: {"PIN-F360": {"token_hash": "existing"}}
        with self.assertRaises(HttpError) as error:
            self.select("PIN-F360")
        self.assertEqual(error.exception.status_code, 409)
