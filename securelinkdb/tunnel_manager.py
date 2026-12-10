"""
SECURELINK CLOUDFLARE QUICK TUNNEL MANAGER
Manages the free, zero-configuration Cloudflare Quick Tunnel (trycloudflare.com).
Enables secure remote HTTPS/WSS access without requiring a custom domain or Cloudflare account.
"""

import os
import sys
import re
import time
import json
import shutil
import asyncio
import logging
import platform
import subprocess
import urllib.request
import urllib.error
from typing import Optional, Dict, Any, Callable

logger = logging.getLogger("securelink.tunnel")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CLOUDFLARED_LOCAL_WIN = os.path.join(BASE_DIR, "cloudflared.exe")
TUNNEL_CONFIG_FILE = os.path.join(BASE_DIR, "tunnel_config.json")
URL_PATTERN = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

def classify_cloudflared_error(line: str) -> Optional[str]:
    """Turn provider output into safe diagnostics; never expose raw stderr."""
    message = line.casefold()
    if "permission denied" in message or "access is denied" in message:
        return "cloudflared reported a permissions error."
    if "certificate" in message and any(x in message for x in ("invalid", "unknown authority", "expired", "verify", "trust")):
        return "cloudflared reported a certificate verification error."
    if "no such host" in message or "lookup" in message and ("failed" in message or "timeout" in message):
        return "cloudflared could not resolve a required hostname."
    if "rate limit" in message or re.search(r"\b429\b", message):
        return "Cloudflare rate-limited the Quick Tunnel request (HTTP 429)."
    if "connection refused" in message:
        return "cloudflared reported a refused connection."
    if "timeout" in message or "deadline exceeded" in message or "timed out" in message:
        return "cloudflared reported a network timeout."
    if "failed to request quick tunnel" in message or "failed to create" in message:
        return "Cloudflare rejected or failed to create the Quick Tunnel."
    return None


class TunnelState:
    OFFLINE = "Offline"
    STARTING = "Starting"
    CONNECTED = "Connected"
    RECONNECTING = "Reconnecting"
    ERROR = "Error"

class CloudflareTunnelManager:
    def __init__(self, port: int = 8080, on_url_change: Optional[Callable[[Optional[str]], Any]] = None):
        self.port = port
        self.on_url_change = on_url_change
        self.state = TunnelState.OFFLINE
        self.active_url: Optional[str] = None
        self._verified_url: Optional[str] = None
        self.process: Optional[subprocess.Popen] = None
        self.error_message: Optional[str] = None
        self.started_at: Optional[float] = None
        self.consecutive_crashes = 0
        self._monitor_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()
        self._stop_requested = False

    def find_cloudflared_binary(self) -> Optional[str]:
        """Locates cloudflared executable in local directory or system PATH."""
        if sys.platform == "win32" and os.path.exists(CLOUDFLARED_LOCAL_WIN):
            return CLOUDFLARED_LOCAL_WIN
        
        bin_in_path = shutil.which("cloudflared")
        if bin_in_path:
            return bin_in_path
            
        local_bin = os.path.join(BASE_DIR, "cloudflared")
        if os.path.exists(local_bin):
            return local_bin
            
        return None

    def get_install_instructions(self) -> Dict[str, Any]:
        """Returns OS-specific installation instructions for cloudflared."""
        os_name = platform.system().lower()
        if os_name == "windows":
            return {
                "os": "Windows",
                "recommended_command": "winget install --id Cloudflare.cloudflared",
                "manual_url": "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe",
                "instructions": (
                    "1. Run in PowerShell: winget install --id Cloudflare.cloudflared\n"
                    "   OR download cloudflared-windows-amd64.exe from GitHub,\n"
                    "   rename it to 'cloudflared.exe', and place it in the securelinkdb folder."
                )
            }
        elif os_name == "darwin":
            return {
                "os": "macOS",
                "recommended_command": "brew install cloudflare/cloudflare/cloudflared",
                "manual_url": "https://github.com/cloudflare/cloudflared/releases",
                "instructions": "Run in Terminal: brew install cloudflare/cloudflare/cloudflared"
            }
        else:
            return {
                "os": "Linux",
                "recommended_command": "sudo apt-get install cloudflared",
                "manual_url": "https://github.com/cloudflare/cloudflared/releases",
                "instructions": (
                    "Debian/Ubuntu: sudo mkdir -p --mode=0755 /etc/apt/keyrings && "
                    "curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /etc/apt/keyrings/cloudflare-main.gpg >/dev/null && "
                    "echo 'deb [signed-by=/etc/apt/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' | sudo tee /etc/apt/sources.list.d/cloudflared.list && "
                    "sudo apt-get update && sudo apt-get install cloudflared"
                )
            }

    def is_installed(self) -> bool:
        return self.find_cloudflared_binary() is not None

    def get_status(self) -> Dict[str, Any]:
        uptime = int(time.time() - self.started_at) if (self.started_at and self.state == TunnelState.CONNECTED) else 0
        return {
            "status": "success",
            "state": self.state,
            "cloud_tunnel_url": self.active_url,
            "port": self.port,
            "is_installed": self.is_installed(),
            "uptime_seconds": uptime,
            "error_message": self.error_message,
            "http_health_verified": bool(
                self.state == TunnelState.CONNECTED and self.active_url
                and self.active_url == self._verified_url
            ),
            "install_instructions": self.get_install_instructions() if not self.is_installed() else None,
        }

    async def _local_health_ok(self) -> bool:
        """Check this PC directly, without proxies, before starting cloudflared."""
        def probe() -> bool:
            url = f"http://127.0.0.1:{self.port}/health"
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                with opener.open(url, timeout=2.0) as response:
                    if response.status != 200 or response.geturl() != url:
                        return False
                    data = json.loads(response.read(8192))
                    return isinstance(data, dict) and (
                        data.get("app") == "SecureLink AI Server"
                        and data.get("status") == "online"
                    )
            except (OSError, ValueError, UnicodeError):
                return False

        return await asyncio.to_thread(probe)

    async def start(self, *, retry: bool = False) -> Dict[str, Any]:
        """Starts the Quick Tunnel with single-instance enforcement and background monitoring."""
        async with self._lock:
            if retry and self._stop_requested:
                return self.get_status()
            self._stop_requested = False
            if not await self._local_health_ok():
                self.state = TunnelState.ERROR
                self.error_message = f"Local SecureLink backend is not ready on port {self.port}."
                return self.get_status()
            bin_path = self.find_cloudflared_binary()
            if not bin_path:
                self.state = TunnelState.ERROR
                self.error_message = "cloudflared executable not found on host."
                return self.get_status()

            if self.process is not None and self.process.poll() is None:
                if self.state == TunnelState.CONNECTED and self.active_url:
                    return self.get_status()
                # Stop stale instance
                self._kill_process()

            self._cleanup_orphaned_processes()

            self.state = TunnelState.STARTING
            if not retry:
                self.error_message = None
            self.active_url = None
            self._verified_url = None
            self._save_config(None)

            cmd = [bin_path, "tunnel", "--url", f"http://127.0.0.1:{self.port}", "--protocol", "http2", "--no-autoupdate"]
            try:
                # Start process with suppressed stdin
                self.process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
                )
            except OSError as exc:
                self.state = TunnelState.ERROR
                code = getattr(exc, "winerror", None) or exc.errno
                suffix = f" (OS error {code})" if isinstance(code, int) else ""
                self.error_message = f"Windows or the host OS could not launch cloudflared{suffix}."
                return self.get_status()

            # Launch asynchronous output parser & monitor
            if (self._monitor_task and self._monitor_task is not asyncio.current_task()
                    and not self._monitor_task.done()):
                self._monitor_task.cancel()
            self._monitor_task = asyncio.create_task(self._monitor_loop(self.process))

            return self.get_status()

    async def _monitor_loop(self, process: subprocess.Popen):
        """Asynchronously parses cloudflared output for tunnel URL, validates reachability, and monitors liveness."""
        loop = asyncio.get_running_loop()
        tunnel_url = None

        while self.process is process and not self._stop_requested:
            line = await loop.run_in_executor(None, process.stdout.readline)
            if self.process is not process or self._stop_requested:
                return
            if not line:
                if process.poll() is not None:
                    break
                await asyncio.sleep(0.1)
                continue

            clean_line = line.strip()
            diagnostic = classify_cloudflared_error(clean_line)
            if diagnostic and self.state != TunnelState.CONNECTED:
                self.error_message = diagnostic
                logger.warning("[CLOUDFLARED] %s", diagnostic)

            if not tunnel_url:
                match = URL_PATTERN.search(clean_line)
                if match:
                    tunnel_url = match.group(0)
                    asyncio.create_task(self._verify_and_activate_tunnel(tunnel_url, process))

        exit_code = process.poll()
        logger.warning(f"[TUNNEL] cloudflared process ended with exit code {exit_code}")

        if not self._stop_requested:
            # Unexpected termination: transition to Reconnecting and backoff restart
            self.state = TunnelState.RECONNECTING
            self.active_url = None
            self._verified_url = None
            if not self.error_message:
                self.error_message = f"cloudflared exited before or during tunnel operation (exit code {exit_code})."
            self._save_config(None)
            if self.on_url_change:
                try:
                    res = self.on_url_change(None)
                    if asyncio.iscoroutine(res):
                        await res
                except Exception:
                    pass

            self.consecutive_crashes += 1
            # Exponential backoff capped at 30 seconds
            backoff_secs = min(30, 2 ** min(self.consecutive_crashes, 5))
            logger.info(f"[TUNNEL] Reconnecting in {backoff_secs}s (crash #{self.consecutive_crashes})...")
            await asyncio.sleep(backoff_secs)

            if not self._stop_requested:
                await self.start(retry=True)
        else:
            self.state = TunnelState.OFFLINE
            self.active_url = None
            self._save_config(None)

    async def _verify_and_activate_tunnel(self, candidate_url: str, process: subprocess.Popen):
        """Asynchronously validates that the origin server responds HTTP 200 before advertising CONNECTED state."""
        is_reachable = await self._validate_reachability(candidate_url, max_retries=15)
        if self._stop_requested or self.process is not process or process.poll() is not None:
            return
        if is_reachable:
            self.active_url = candidate_url
            self._verified_url = candidate_url
            self.state = TunnelState.CONNECTED
            self.started_at = time.time()
            self.consecutive_crashes = 0
            self.error_message = None
            self._save_config(candidate_url)
            logger.info(f"[TUNNEL] Quick Tunnel verified healthy and reachable! Active URL: {candidate_url}")
            if self.on_url_change:
                try:
                    res = self.on_url_change(candidate_url)
                    if asyncio.iscoroutine(res):
                        await res
                except Exception as ex:
                    logger.error(f"[TUNNEL] Callback error: {ex}")
        else:
            self.state = TunnelState.ERROR
            self.active_url = None
            self.error_message = (
                f"Cloudflare issued a tunnel URL, but the HTTPS health probe did not verify "
                f"the SecureLink backend on port {self.port}."
            )
            self._save_config(None)
            logger.error(f"[TUNNEL] {self.error_message}")
            if self.on_url_change:
                try:
                    res = self.on_url_change(None)
                    if asyncio.iscoroutine(res):
                        await res
                except Exception:
                    pass

    async def _validate_reachability(self, candidate_url: str, max_retries: int = 15) -> bool:
        """Validates that candidate tunnel URL is genuinely online and local origin returns HTTP 200."""
        check_endpoint = f"{candidate_url}/health"

        for attempt in range(max_retries):
            if self._stop_requested:
                return False
            try:
                loop = asyncio.get_running_loop()
                def probe():
                    req = urllib.request.Request(
                        check_endpoint,
                        headers={"User-Agent": "SecureLink-Tunnel-Validator/1.0"}
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=3.0) as resp:
                            status = getattr(resp, "status", None) or (resp.getcode() if hasattr(resp, "getcode") else None)
                            if status != 200 or resp.geturl() != check_endpoint:
                                return False
                            data = json.loads(resp.read(8192))
                            return isinstance(data, dict) and (
                                data.get("app") == "SecureLink AI Server"
                                and data.get("status") == "online"
                            )
                    except urllib.error.HTTPError as he:
                        # 502/503 indicates Cloudflare Edge is up but origin is not answering yet
                        logger.debug(f"[TUNNEL-PROBE] Origin not ready yet (HTTP {he.code})")
                        return False
                ok = await loop.run_in_executor(None, probe)
                if ok:
                    return True
            except Exception as e:
                logger.debug(f"[TUNNEL-PROBE] Attempt {attempt+1}/{max_retries} failed: {e}")
            await asyncio.sleep(1.0)
        return False

    async def stop(self) -> Dict[str, Any]:
        """Cleanly stops the tunnel process and removes config."""
        async with self._lock:
            self._stop_requested = True
            if self._monitor_task and not self._monitor_task.done():
                self._monitor_task.cancel()
            self._kill_process()
            self.state = TunnelState.OFFLINE
            self.active_url = None
            self.started_at = None
            self._verified_url = None
            self.error_message = None
            self._save_config(None)
            
            if self.on_url_change:
                try:
                    res = self.on_url_change(None)
                    if asyncio.iscoroutine(res):
                        await res
                except Exception:
                    pass

            return self.get_status()

    def _kill_process(self):
        if self.process:
            try:
                self.process.terminate()
                try:
                    self.process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    self.process.kill()
            except Exception:
                pass
            self.process = None

    def _cleanup_orphaned_processes(self):
        """Kills previous cloudflared process managed by this instance."""
        if self.process:
            self._kill_process()

    def _save_config(self, url: Optional[str]):
        try:
            if url:
                with open(TUNNEL_CONFIG_FILE, "w", encoding="utf-8") as f:
                    json.dump({
                        "cloud_tunnel_url": url,
                        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "state": self.state
                    }, f, indent=2)
            else:
                if os.path.exists(TUNNEL_CONFIG_FILE):
                    os.remove(TUNNEL_CONFIG_FILE)
        except Exception as e:
            logger.error(f"[TUNNEL] Config file error: {e}")
