import ast
import asyncio
import secrets
import unittest
from pathlib import Path
from types import SimpleNamespace

# Exercise the actual command coordinator without starting audio models or opening ports.
SOURCE = Path(__file__).resolve().parents[1] / "securelinkdb" / "server.py"


class ConfirmedMuteTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        wanted = {"_resolve_mute_command", "set_pin_mute_state"}
        parsed = ast.parse(SOURCE.read_text(encoding="utf-8"))
        nodes = [node for node in parsed.body if getattr(node, "name", None) in wanted]
        self.ctx = {
            "asyncio": asyncio, "secrets": secrets, "pending_mute_commands": {},
            "pin_active_sockets": {}, "usb_mgr": SimpleNamespace(is_authenticated=False),
        }
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"), self.ctx)

    async def test_correct_badge_and_request_only(self):
        ctx = self.ctx

        class Pin:
            async def send_text(self, message):
                request_id = message.split(":")[-1]
                resolve = ctx["_resolve_mute_command"]
                resolve("OTHER", request_id, self, True)
                resolve("PIN01", request_id, object(), True)
                resolve("PIN01", "wrong-request", self, True)
                self_future = ctx["pending_mute_commands"]["PIN01"][2]
                assert not self_future.done()
                resolve("PIN01", request_id, self, True)

        ctx["pin_active_sockets"]["PIN01"] = Pin()
        response = await ctx["set_pin_mute_state"]("pin01", True)
        self.assertEqual(response["status"], "confirmed")
        self.assertTrue(response["muted"])
        self.assertFalse(ctx["pending_mute_commands"])

    async def test_switch_keeps_mute_on_remote_unmute(self):
        ctx = self.ctx

        class Pin:
            async def send_text(self, message):
                ctx["_resolve_mute_command"]("PIN01", message.split(":")[-1], self, True)

        ctx["pin_active_sockets"]["PIN01"] = Pin()
        response = await ctx["set_pin_mute_state"]("PIN01", False)
        self.assertEqual(response["status"], "device_override")
        self.assertTrue(response["muted"])

    async def test_usb_ack_and_offline(self):
        ctx = self.ctx
        usb = SimpleNamespace(is_authenticated=True, device_id="PIN01")

        def send(muted, device_id, request_id):
            ctx["_resolve_mute_command"](device_id, request_id, usb, muted)
            return True

        usb.send_mute_command = send
        ctx["usb_mgr"] = usb
        self.assertEqual((await ctx["set_pin_mute_state"]("PIN01", True))["status"], "confirmed")
        self.assertEqual((await ctx["set_pin_mute_state"]("PIN02", True))["status"], "pin_unreachable")
        self.assertEqual((await ctx["set_pin_mute_state"]("ALL", True))["status"], "select_pin")

    async def test_timeout_never_confirms_and_clears_pending(self):
        ctx = self.ctx
        real_wait = asyncio.wait_for

        class SilentPin:
            async def send_text(self, message):
                pass

        async def accelerated_wait(job, timeout):
            return await real_wait(job, timeout=0.02)

        ctx["asyncio"] = SimpleNamespace(
            get_running_loop=asyncio.get_running_loop, wait_for=accelerated_wait
        )
        ctx["pin_active_sockets"]["PIN01"] = SilentPin()
        response = await ctx["set_pin_mute_state"]("PIN01", True)
        self.assertEqual(response["status"], "not_confirmed")
        self.assertIsNone(response["muted"])
        self.assertFalse(ctx["pending_mute_commands"])
