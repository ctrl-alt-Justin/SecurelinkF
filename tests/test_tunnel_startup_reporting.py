import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from securelinkdb.tunnel_manager import CloudflareTunnelManager, TunnelState, classify_cloudflared_error


class TunnelReportingTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_health_failure_never_spawns_cloudflared(self):
        manager = CloudflareTunnelManager()
        manager._local_health_ok = AsyncMock(return_value=False)
        with patch("securelinkdb.tunnel_manager.subprocess.Popen") as popen:
            status = await manager.start()
        popen.assert_not_called()
        self.assertEqual(status["state"], TunnelState.ERROR)
        self.assertIn("not ready", status["error_message"])
        self.assertFalse(status["http_health_verified"])

    async def test_startup_os_error_is_safe(self):
        manager = CloudflareTunnelManager()
        manager._local_health_ok = AsyncMock(return_value=True)
        manager.find_cloudflared_binary = Mock(return_value="cloudflared")
        manager._save_config = Mock()
        with patch("securelinkdb.tunnel_manager.subprocess.Popen",
                   side_effect=OSError(13, "secret=not-for-ui")):
            status = await manager.start()
        self.assertIn("OS error 13", status["error_message"])
        self.assertNotIn("not-for-ui", status["error_message"])

    async def test_manual_url_and_verified_url_are_not_equivalent(self):
        manager = CloudflareTunnelManager()
        manager._save_config = Mock()
        manager._validate_reachability = AsyncMock(return_value=True)
        process = Mock()
        process.poll.return_value = None
        manager.process = process
        manager.state = TunnelState.CONNECTED
        manager.active_url = "https://registered.invalid"
        self.assertFalse(manager.get_status()["http_health_verified"])
        await manager._verify_and_activate_tunnel("https://verified.invalid", process)
        self.assertTrue(manager.get_status()["http_health_verified"])
        manager.active_url = "https://a-new-manual-url.invalid"
        self.assertFalse(manager.get_status()["http_health_verified"])

    async def test_stale_process_cannot_promote_tunnel(self):
        manager = CloudflareTunnelManager()
        manager._validate_reachability = AsyncMock(return_value=True)
        old_process, new_process = Mock(), Mock()
        manager.process = new_process
        await manager._verify_and_activate_tunnel("https://stale.invalid", old_process)
        self.assertIsNone(manager.active_url)

    async def test_http_200_requires_securelink_identity(self):
        manager = CloudflareTunnelManager()
        response = Mock(status=200)
        response.geturl.return_value = "https://test.invalid/health"
        response.read.return_value = b"{}"
        context = Mock()
        context.__enter__ = Mock(return_value=response)
        context.__exit__ = Mock(return_value=False)
        with patch("securelinkdb.tunnel_manager.urllib.request.urlopen",
                   return_value=context), patch(
                       "securelinkdb.tunnel_manager.asyncio.sleep", AsyncMock()):
            self.assertFalse(await manager._validate_reachability("https://test.invalid", 1))
            response.read.return_value = json.dumps(
                {"app": "SecureLink AI Server", "status": "online"}
            ).encode()
            self.assertTrue(await manager._validate_reachability("https://test.invalid", 1))

    def test_error_classification_does_not_return_credentials(self):
        self.assertEqual(
            classify_cloudflared_error("403 permission denied token=secret-value"),
            "cloudflared reported a permissions error.",
        )
        self.assertIsNone(classify_cloudflared_error("token=secret-value"))

