import ast
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "securelinkdb"
spec = importlib.util.spec_from_file_location("phase_one_device_registry", ROOT / "device_registry.py")
registry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(registry)
sys.path.insert(0, str(ROOT))
from usb_manager import USBDeviceManager


class PinEnrollmentTests(unittest.TestCase):
    def test_usb_permission_is_explicit_expiring_and_used_once(self):
        calls = []
        manager = USBDeviceManager(
            verify_credential_fn=lambda pin_id, mac: (False, "UNREGISTERED_DEVICE"),
            enroll_credential_fn=lambda *args: (calls.append(args) is None, None),
        )
        identity = "SL:IDENT:PIN-F360:12:34:56:78:9A:BC:2.1"
        manager._handle_command(identity)
        self.assertFalse(manager.is_authenticated)
        self.assertEqual(calls, [])
        manager._enroll_deadline = time.monotonic() - 1
        manager._handle_command(identity)
        self.assertEqual(calls, [])
        manager._enroll_deadline = time.monotonic() + 2
        manager._handle_command(identity)
        self.assertTrue(manager.is_authenticated)
        self.assertEqual(len(calls), 1)
        manager._handle_command(identity)
        self.assertEqual(len(calls), 1)

    def test_clean_profile_persists_across_installed_builds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.dict(os.environ, {"SECURELINK_DATA_DIR": str(root / "data")}):
                target = registry.registry_path("device_credentials.json", str(root / "app-v1"))
                self.assertFalse(Path(target).exists())
                registry.write_registry(target, {"PIN-F360": {"mac": "12:34:56:78:9A:BC"}})
                later = registry.registry_path("device_credentials.json", str(root / "app-v2"))
                self.assertEqual(target, later)
                self.assertIn("PIN-F360", json.loads(Path(later).read_text()))

    def test_migration_preserves_existing_registry_and_legacy_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "device_credentials.json"
            legacy.write_text('{"PIN-OLD": {}}')
            with patch.dict(os.environ, {"SECURELINK_DATA_DIR": str(root / "data")}):
                target = registry.registry_path(legacy.name, str(root))
                self.assertIn("PIN-OLD", json.loads(Path(target).read_text()))
                registry.write_registry(target, {"PIN-NEW": {}})
                registry.registry_path(legacy.name, str(root))
                self.assertEqual(json.loads(Path(target).read_text()), {"PIN-NEW": {}})
                self.assertEqual(json.loads(legacy.read_text()), {"PIN-OLD": {}})

    def test_usb_registration_is_required_and_bound_to_mac(self):
        # Exercise the real functions without starting the audio models, network
        # endpoints, serial worker or accessing any live credentials.
        import logging
        import re
        from datetime import datetime
        from typing import Optional
        tree = ast.parse((ROOT / "server.py").read_text(encoding="utf-8"))
        names = {"_verify_usb_credential", "_enroll_usb_credential"}
        funcs = ast.Module(body=[n for n in tree.body if getattr(n, "name", None) in names], type_ignores=[])
        creds = {}
        def save(value):
            updated = dict(value)
            creds.clear()
            creds.update(updated)
        clock = {"credential_lock": threading.RLock(), "logger": logging.getLogger("test"),
                 "load_device_credentials": lambda: dict(creds),
                 "save_device_credentials": save, "datetime": datetime, "re": re, "Optional": Optional}
        exec(compile(funcs, "server.py", "exec"), clock)
        verify, enroll = (clock[name] for name in ("_verify_usb_credential", "_enroll_usb_credential"))
        mac = "12:34:56:78:9A:BC"
        self.assertEqual(verify("PIN-F360", mac), (False, "UNREGISTERED_DEVICE"))
        self.assertEqual(enroll("PIN-F360", "not-a-mac", "2.1"), (False, "INVALID_PIN_IDENTITY"))
        self.assertEqual(enroll("PIN-F360", mac, "2.1"), (True, None))
        self.assertEqual(verify("PIN-F360", ""), (False, "MISSING_MAC"))
        self.assertEqual(verify("PIN-F360", mac), (True, None))
        self.assertEqual(verify("PIN-F360", "00:11:22:33:44:55"), (False, "MAC_MISMATCH"))
        creds["PIN-F360"]["revoked"] = True
        self.assertEqual(verify("PIN-F360", mac), (False, "REVOKED"))
        self.assertEqual(enroll("PIN-F360", "00:11:22:33:44:55", "2.1"), (False, "MAC_MISMATCH"))
        self.assertEqual(enroll("PIN-F360", mac, "2.1"), (True, None))
