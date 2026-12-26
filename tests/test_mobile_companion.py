"""Tests for Mobile Companion server, pure-Python QR encoder, pause/resume, and Mobile UI."""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APPDATA"] = os.path.join(tempfile.gettempdir(), "FlowBench-mobile-tests")

import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from agent.engine_bridge import RustStressJob, find_engine_binary
from app.services.auth import add_authorized
from app.services.mobile_companion import DesktopCompanionBridge, MobileCompanionService
from app.services.qrcode_gen import encode_qr, render_qr_qimage
from app.services.settings import settings
from app.services.stress import StressEngine
from server_agent import AgentRuntime


class _LocalTargetHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


def _http_json(url: str, method: str = "GET", body=None, token: str = ""):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class QRCodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _decode_matrix(self, matrix):
        n = len(matrix)
        q = 4
        scale = 6
        img = np.full(((n + 2 * q) * scale, (n + 2 * q) * scale), 255, dtype=np.uint8)
        for r, row in enumerate(matrix):
            for c, dark in enumerate(row):
                if dark:
                    y0 = (r + q) * scale
                    x0 = (c + q) * scale
                    img[y0:y0 + scale, x0:x0 + scale] = 0
        detector = cv2.QRCodeDetector()
        text, _pts, _ = detector.detectAndDecode(img)
        return text

    def test_qr_encodes_and_decodes_across_versions(self):
        payloads = [
            "hello",
            json.dumps({
                "app": "flowbench", "v": 1, "name": "DESKTOP-TEST", "port": 18765,
                "hosts": [{"ip": "192.168.1.100", "kind": "lan", "label": "WLAN"},
                          {"ip": "100.88.12.34", "kind": "tailscale", "label": "Tailscale"}],
                "code": "ABCD-2345", "exp": 1765692000,
            }, separators=(",", ":")),
            "flowbench-long-payload-" + ("x" * 240),
        ]
        for text in payloads:
            with self.subTest(length=len(text)):
                mat = encode_qr(text)
                self.assertEqual(len(mat), len(mat[0]))
                decoded = self._decode_matrix(mat)
                self.assertEqual(decoded, text)

    def test_render_qr_qimage(self):
        img = render_qr_qimage('{"app":"flowbench","v":1,"code":"TEST-1234"}', pixel_size=240)
        self.assertFalse(img.isNull())
        self.assertGreaterEqual(img.width(), 120)
        self.assertEqual(img.width(), img.height())

    def test_mobile_view_renders_scannable_qr_and_quick_enable_starts_service(self):
        import socket
        from app.ui.main_window import MainWindow

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe_sock:
            probe_sock.bind(("0.0.0.0", 0))
            free_port = probe_sock.getsockname()[1]

        saved = copy.deepcopy(settings._data)
        settings.set("mobile_enabled", False)
        settings.set("mobile_port", free_port)
        settings.set("mobile_preferred_ip", "")
        settings.set("animations_enabled", False)
        settings.set("minimize_to_tray", False)
        win = MainWindow()
        win.tray_icon.hide()
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
        win.resize(1360, 860)
        win.show()
        win.switchTo(win.mobileView)
        for _ in range(6):
            self.app.processEvents()
        try:
            mv = win.mobileView
            mv.quickEnableBtn.click()
            # BusyOverlay should immediately appear while background startup runs
            self.assertIsNotNone(win._busy_overlay)
            self.assertTrue(win._busy_overlay.isVisible())
            deadline = time.monotonic() + 5.0
            while mv._op_busy and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.02)
            self.app.processEvents()
            self.assertFalse(win._busy_overlay.isVisible())
            self.assertIsNotNone(win._mobile_manager)
            self.assertTrue(win._mobile_manager.running)
            self.assertEqual(mv.qrLabel.width(), 232)
            self.assertEqual(mv.qrLabel.height(), 232)

            grab = mv.qrFrame.grab().toImage()
            w, h = grab.width(), grab.height()
            arr = np.frombuffer(grab.constBits(), np.uint8).reshape((h, w, 4))
            gray = cv2.cvtColor(arr, cv2.COLOR_BGRA2GRAY)
            decoded, _pts, _ = cv2.QRCodeDetector().detectAndDecode(gray)
            if not decoded and hasattr(cv2, "QRCodeDetectorAruco"):
                decoded, _pts, _ = cv2.QRCodeDetectorAruco().detectAndDecode(gray)
            self.assertEqual(decoded, mv._current_pairing["qr_text"])
        finally:
            win.stop_mobile_companion()
            win.close()
            win.deleteLater()
            self.app.processEvents()
            settings._data.clear()
            settings._data.update(saved)
            settings.save()


class PauseResumeEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _LocalTargetHandler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _cfg(self, duration=3.0):
        return {
            "target": "127.0.0.1",
            "port": self.port,
            "protocol": "HTTP",
            "url": f"http://127.0.0.1:{self.port}/",
            "threads": 2,
            "rate": 20,
            "duration": duration,
            "packet_size": 64,
            "timeout": 2000,
            "headers": {},
        }

    def test_python_stress_engine_pause_resume(self):
        eng = StressEngine()
        snaps = []
        reports = []
        eng.snapshot.connect(snaps.append)
        eng.report_ready.connect(reports.append)
        self.assertTrue(eng.start(self._cfg(duration=2.5)))
        deadline = time.monotonic() + 3.0
        while not snaps and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertTrue(eng.pause())
        self.assertTrue(eng.paused)
        time.sleep(0.35)
        self.app.processEvents()
        count_while_paused_1 = eng.total
        time.sleep(0.35)
        self.app.processEvents()
        count_while_paused_2 = eng.total
        self.assertEqual(count_while_paused_1, count_while_paused_2)
        self.assertTrue(eng.resume())
        self.assertFalse(eng.paused)
        time.sleep(0.35)
        self.assertGreater(eng.total, count_while_paused_2)
        eng.stop()
        deadline = time.monotonic() + 4.0
        while not reports and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertTrue(reports)
        self.assertFalse(eng.running)

    def test_agent_headless_job_and_runtime_pause_resume(self):
        runtime = AgentRuntime({
            "allowed_targets": ["127.0.0.1"],
            "allowed_protocols": ["HTTP", "HTTPS", "TCP"],
            "max_rate": 100.0,
            "max_duration": 30,
            "max_threads": 8,
            "max_packet_size": 4096,
            "engine": "python",
        })
        runtime.handle({"type": "start", "job_id": "j1", "config": self._cfg(duration=3)})
        time.sleep(0.35)
        runtime.handle({"type": "pause"})
        self.assertEqual(runtime.current_event().get("state"), "paused")
        self.assertTrue(runtime.job.paused)
        time.sleep(0.25)
        runtime.handle({"type": "resume"})
        self.assertEqual(runtime.current_event().get("state"), "running")
        self.assertFalse(runtime.job.paused)
        runtime.handle({"type": "stop"})
        deadline = time.monotonic() + 4.0
        while runtime.job is not None and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(runtime.current_event().get("state"), "completed")

    def test_rust_native_engine_pause_resume(self):
        binary = find_engine_binary()
        if not binary:
            self.skipTest("native engine binary not built")
        snaps = []
        reports = []
        job = RustStressJob(self._cfg(duration=3.0), snaps.append, reports.append, binary)
        self.assertTrue(job.start())
        time.sleep(0.65)
        self.assertTrue(job.pause())
        self.assertTrue(job.paused)
        time.sleep(0.7)
        paused_snaps = [s for s in snaps if s.get("paused")]
        self.assertTrue(paused_snaps, f"expected paused snapshot, got {snaps}")
        self.assertTrue(job.resume())
        self.assertFalse(job.paused)
        time.sleep(0.6)
        job.stop()
        deadline = time.monotonic() + 5.0
        while not reports and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(reports)
        self.assertGreater(reports[0]["total"], 0)


class _MockBridge:
    def __init__(self):
        self.stress_state = "idle"
        self.paused = False
        self.agent_commands = []
        self.collab_calls = []
        self.shutdown_calls = []

    def get_status(self, paired_count=0):
        return {
            "ok": True,
            "server_time": time.time(),
            "pc": {"hostname": "TEST-PC", "platform": "Windows", "app_version": "1.2.20",
                   "active_page": "dashboardView", "allow_control": bool(settings.mobile_allow_control),
                   "allow_power": bool(settings.mobile_allow_power),
                   "engine_mode": "auto", "paired_devices_count": paired_count},
            "system": {"timestamp": "2026-12-14T14:00:00+08:00", "cpu_percent": 15.5,
                       "memory_percent": 42.0, "memory_used_gb": 13.4, "memory_total_gb": 32.0,
                       "download_kbs": 100.0, "upload_kbs": 50.0, "tcp_connections": 20, "process_count": 100},
            "stress": {"state": self.stress_state, "running": self.stress_state in ("running", "paused"),
                       "paused": self.paused, "progress": 0.5, "elapsed_seconds": 15.0, "duration_seconds": 30.0,
                       "total": 100, "success": 99, "fail": 1, "qps": 0.0 if self.paused else 10.0,
                       "avg_ms": 12.0, "active_threads": 0 if self.paused else 4, "bytes_tx": 10240,
                       "last_error": "", "targets": [], "plan": {"targets": ["127.0.0.1"], "protocol": "HTTP",
                       "port": 80, "threads": 4, "rate": 10, "duration_seconds": 30,
                       "authorized_count": 1, "total_count": 1, "all_authorized": True}, "last_report": None},
            "agents": {"configured": True, "connection": "ok", "connection_error": "",
                       "online_count": 1, "running_count": 0, "total_qps": 0.0,
                       "total_requests": 0, "total_success": 0, "total_tx": 0, "items": []},
            "collab": {"role": "idle", "active": False, "mode": "relay", "invite_code": "",
                       "node_count": 0, "total": 0, "success": 0, "qps": 0.0, "bytes_tx": 0},
        }

    def get_monitor(self, source="", window=60):
        return {"ok": True, "source": source, "source_name": "TEST-PC", "status": "ok",
                "error": "", "window": window, "sources": [{"id": "", "name": "TEST-PC", "kind": "pc", "online": True}],
                "latest": {"cpu_percent": 15.5}, "samples": [{"cpu_percent": 15.5}]}

    def start_stress(self, confirm_high_rate=False):
        self.stress_state = "running"
        self.paused = False
        return {"ok": True, "state": "starting"}

    def pause_stress(self):
        self.stress_state = "paused"
        self.paused = True
        return {"ok": True, "state": "paused", "paused": True}

    def resume_stress(self):
        self.stress_state = "running"
        self.paused = False
        return {"ok": True, "state": "running", "paused": False}

    def stop_stress(self):
        self.stress_state = "idle"
        self.paused = False
        return {"ok": True, "state": "stopping", "stopped": True}

    def refresh_agents(self):
        return {"ok": True, "count": 1}

    def start_agents(self, agent_ids, confirm_high_rate=False, fit_to_limits=True):
        self.agent_commands.append(("start", list(agent_ids)))
        return {"ok": True, "job_id": "job-1", "results": [{"agent_id": a, "ok": True} for a in agent_ids], "skipped": []}

    def command_agents(self, agent_ids, cmd_type):
        self.agent_commands.append((cmd_type, list(agent_ids)))
        return {"ok": True, "command": cmd_type, "results": [{"agent_id": a, "ok": True} for a in agent_ids]}

    def host_collab(self, mode="relay", max_nodes=8):
        self.collab_calls.append(("host", mode, int(max_nodes)))
        return {"ok": True, "invite_code": "HOST5678", "mode": mode, "max_nodes": int(max_nodes), "lan_address": ""}

    def start_collab(self, confirm_high_rate=False):
        self.collab_calls.append(("start", bool(confirm_high_rate)))
        return {"ok": True, "count": 2, "state": "running"}

    def stop_collab(self):
        self.collab_calls.append(("stop",))
        return {"ok": True}

    def close_collab(self):
        self.collab_calls.append(("close",))
        return {"ok": True, "state": "idle"}

    def read_logs(self, limit=50):
        return {"ok": True, "count": 1, "lines": ["2026-12-14 14:00:00 [INFO] ready"]}

    def show_window(self):
        return {"ok": True}

    def navigate(self, page):
        return {"ok": True, "active_page": page}

    def shutdown_pc(self, delay_seconds=10):
        if not bool(settings.mobile_allow_power):
            from app.services.mobile_companion import CompanionAPIError
            raise CompanionAPIError(403, "power_disabled", "Remote PC shutdown is disabled")
        self.shutdown_calls.append(("shutdown", int(delay_seconds)))
        return {"ok": True, "action": "shutdown", "delay_seconds": int(delay_seconds)}

    def cancel_shutdown(self):
        if not bool(settings.mobile_allow_power):
            from app.services.mobile_companion import CompanionAPIError
            raise CompanionAPIError(403, "power_disabled", "Remote PC shutdown is disabled")
        self.shutdown_calls.append(("cancel", 0))
        return {"ok": True, "action": "cancel_shutdown"}


class MobileCompanionHTTPTests(unittest.TestCase):
    def setUp(self):
        self.saved = copy.deepcopy(settings._data)
        settings.set("mobile_paired_devices", [])
        settings.set("mobile_allow_control", True)
        settings.set("mobile_allow_power", True)
        self.bridge = _MockBridge()
        self.service = MobileCompanionService(self.bridge)
        self.port = self.service.start(port=0)
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self):
        self.service.stop()
        settings._data.clear()
        settings._data.update(self.saved)
        settings.save()

    def test_pairing_auth_control_and_revocation_flow(self):
        # 1. Ping works unauthenticated
        code, ping = _http_json(f"{self.base}/api/v1/ping")
        self.assertEqual(code, 200)
        self.assertEqual(ping["app"], "flowbench")
        self.assertTrue(ping["pairing_active"])

        # 2. Protected endpoint rejects unauthenticated calls
        code, err = _http_json(f"{self.base}/api/v1/status")
        self.assertEqual(code, 401)
        self.assertEqual(err["code"], "unauthorized")

        # 3. Wrong pairing code fails
        code, err = _http_json(f"{self.base}/api/v1/pair", "POST", {"code": "WRONG-9999"})
        self.assertEqual(code, 403)
        self.assertEqual(err["code"], "invalid_pairing_code")

        # 4. Valid pairing code succeeds & rotates code
        pair_info = self.service.get_pairing_info()
        old_code = pair_info["code"]
        code, paired = _http_json(
            f"{self.base}/api/v1/pair", "POST",
            {"code": old_code, "device_id": "pixel-1", "device_name": "Pixel 9", "device_model": "Pixel 9"},
        )
        self.assertEqual(code, 200)
        token = paired["token"]
        self.assertTrue(token)
        # Reusing old code is rejected because it rotated
        code_reuse, _ = _http_json(f"{self.base}/api/v1/pair", "POST", {"code": old_code})
        self.assertEqual(code_reuse, 403)

        # 5. Authenticated status + monitor + control
        code, st = _http_json(f"{self.base}/api/v1/status", token=token)
        self.assertEqual(code, 200)
        self.assertEqual(st["pc"]["hostname"], "TEST-PC")

        code, mon = _http_json(f"{self.base}/api/v1/monitor?window=300", token=token)
        self.assertEqual(code, 200)
        self.assertEqual(mon["window"], 300)

        code, _ = _http_json(f"{self.base}/api/v1/stress/start", "POST", {}, token=token)
        self.assertEqual(code, 200)
        code, _ = _http_json(f"{self.base}/api/v1/stress/pause", "POST", {}, token=token)
        self.assertEqual(code, 200)
        self.assertTrue(self.bridge.paused)
        code, _ = _http_json(f"{self.base}/api/v1/stress/resume", "POST", {}, token=token)
        self.assertEqual(code, 200)
        self.assertFalse(self.bridge.paused)
        code, _ = _http_json(f"{self.base}/api/v1/stress/stop", "POST", {}, token=token)
        self.assertEqual(code, 200)

        # 6. Server agent pause/resume/stop
        code, _ = _http_json(f"{self.base}/api/v1/agents/pause", "POST", {"agent_ids": ["s1"]}, token=token)
        self.assertEqual(code, 200)
        code, _ = _http_json(f"{self.base}/api/v1/agents/resume", "POST", {"agent_ids": ["s1"]}, token=token)
        self.assertEqual(code, 200)
        self.assertEqual(self.bridge.agent_commands[-2:], [("pause", ["s1"]), ("resume", ["s1"])])

        # 6a. Collaborative testing host / start / stop / close routes
        code, res = _http_json(
            f"{self.base}/api/v1/collab/host", "POST",
            {"mode": "relay", "max_nodes": 6}, token=token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(res["invite_code"], "HOST5678")
        code, res = _http_json(
            f"{self.base}/api/v1/collab/start", "POST",
            {"confirm_high_rate": True}, token=token,
        )
        self.assertEqual(code, 200)
        self.assertEqual(res["count"], 2)
        code, _ = _http_json(f"{self.base}/api/v1/collab/stop", "POST", {}, token=token)
        self.assertEqual(code, 200)
        code, res = _http_json(f"{self.base}/api/v1/collab/close", "POST", {}, token=token)
        self.assertEqual(code, 200)
        self.assertEqual(res["state"], "idle")
        self.assertEqual(
            self.bridge.collab_calls,
            [("host", "relay", 6), ("start", True), ("stop",), ("close",)],
        )

        # 6b. Remote PC shutdown & cancel + power permission gate
        code, res = _http_json(f"{self.base}/api/v1/system/shutdown", "POST", {"delay_seconds": 10}, token=token)
        self.assertEqual(code, 200)
        self.assertEqual(res["action"], "shutdown")
        self.assertEqual(res["delay_seconds"], 10)
        code, res = _http_json(f"{self.base}/api/v1/system/cancel-shutdown", "POST", {}, token=token)
        self.assertEqual(code, 200)
        self.assertEqual(res["action"], "cancel_shutdown")
        self.assertEqual(self.bridge.shutdown_calls, [("shutdown", 10), ("cancel", 0)])

        settings.set("mobile_allow_power", False)
        code, err = _http_json(f"{self.base}/api/v1/system/shutdown", "POST", {"delay_seconds": 10}, token=token)
        self.assertEqual(code, 403)
        self.assertEqual(err["code"], "power_disabled")
        settings.set("mobile_allow_power", True)

        # 7. Read-only mode blocks control but keeps status readable
        settings.set("mobile_allow_control", False)
        code, err = _http_json(f"{self.base}/api/v1/stress/pause", "POST", {}, token=token)
        self.assertEqual(code, 403)
        self.assertEqual(err["code"], "control_disabled")
        code, _ = _http_json(f"{self.base}/api/v1/status", token=token)
        self.assertEqual(code, 200)

        # 8. Revoking device immediately invalidates token
        self.assertTrue(self.service.revoke_device("pixel-1"))
        code, err = _http_json(f"{self.base}/api/v1/status", token=token)
        self.assertEqual(code, 401)
        self.assertEqual(err["code"], "device_revoked")

    def test_desktop_bridge_shutdown_mocked_and_aggregate_agent_stats(self):
        from app.services import mobile_companion as mc
        from app.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        settings.set("animations_enabled", False)
        settings.set("minimize_to_tray", False)
        settings.set("mobile_allow_power", True)
        win = MainWindow()
        win.tray_icon.hide()
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
        bridge = DesktopCompanionBridge(win)
        try:
            # Populate two synthetic server agents and verify aggregate calculation
            win.agentView.hubEdit.setText("mqtt://broker.hivemq.com:8000")
            win.agentView.tokenEdit.setText("test-token")
            win.agentView._agents = [
                {
                    "agent_id": "srv-a",
                    "name": "Server-A",
                    "online": True,
                    "metadata": {"hostname": "host-a", "platform": "Linux"},
                    "last_event": {
                        "state": "running",
                        "progress": 0.4,
                        "total": 1000,
                        "success": 990,
                        "fail": 10,
                        "qps": 120.5,
                        "avg": 10.0,
                        "active": 8,
                        "tx": 102400,
                    },
                },
                {
                    "agent_id": "srv-b",
                    "name": "Server-B",
                    "online": True,
                    "metadata": {"hostname": "host-b", "platform": "Windows"},
                    "last_event": {
                        "state": "paused",
                        "progress": 0.6,
                        "total": 3000,
                        "success": 2970,
                        "fail": 30,
                        "qps": 80.0,
                        "avg": 20.0,
                        "active": 4,
                        "tx": 307200,
                    },
                },
            ]
            st = bridge.get_status(paired_count=1)
            ag = st["agents"]
            self.assertEqual(ag["online_count"], 2)
            self.assertEqual(ag["running_count"], 2)
            self.assertEqual(ag["paused_count"], 1)
            self.assertEqual(ag["total_requests"], 4000)
            self.assertEqual(ag["total_success"], 3960)
            self.assertEqual(ag["total_fail"], 40)
            self.assertEqual(ag["total_tx"], 409600)
            self.assertEqual(ag["total_active"], 12)
            self.assertAlmostEqual(ag["total_qps"], 200.5, places=1)
            # Request-weighted avg: (10*1000 + 20*3000) / 4000 = 17.5 ms
            self.assertAlmostEqual(ag["avg_ms"], 17.5, places=2)
            self.assertAlmostEqual(ag["progress"], 0.5, places=2)
            self.assertTrue(st["pc"]["allow_power"])

            # Verify collaborative session snapshot (host mode with live nodes & logs) and stop_collab
            from app.services.collab import collab_server
            saved_collab_active = collab_server.active
            saved_collab_code = collab_server._code
            saved_collab_expiry = collab_server._expiry
            saved_collab_max = collab_server._max_nodes
            saved_collab_relay_mode = collab_server._relay_mode
            saved_collab_relay_conn = collab_server._relay_connected
            saved_collab_nodes = dict(collab_server._relay_nodes)
            saved_logs = list(win.collab._log_lines)
            try:
                collab_server.active = True
                collab_server._code = "ABCD2345"
                collab_server._expiry = time.time() + 180
                collab_server._max_nodes = 8
                collab_server._relay_mode = True
                collab_server._relay_connected = True
                collab_server._relay_nodes = {
                    "n1": {
                        "name": "Node-Alpha",
                        "stats": {"state": "running", "total": 500, "success": 495, "fail": 5, "qps": 62.5, "tx": 65536},
                    },
                    "n2": {
                        "name": "Node-Beta",
                        "stats": None,
                    },
                }
                win.collab._log_lines = ["[17:00:00] Invite generated: ABCD2345"]
                st_collab = bridge.get_status(paired_count=1)["collab"]
                self.assertTrue(st_collab["active"])
                self.assertEqual(st_collab["role"], "host")
                self.assertEqual(st_collab["mode"], "relay")
                self.assertEqual(st_collab["invite_code"], "ABCD2345")
                self.assertGreater(st_collab["invite_remaining_seconds"], 0)
                self.assertEqual(st_collab["max_nodes"], 8)
                self.assertTrue(st_collab["relay_connected"])
                self.assertEqual(st_collab["node_count"], 2)
                self.assertEqual(st_collab["total"], 500)
                self.assertEqual(st_collab["success"], 495)
                self.assertEqual(st_collab["fail"], 5)
                self.assertAlmostEqual(st_collab["qps"], 62.5, places=1)
                self.assertEqual(st_collab["bytes_tx"], 65536)
                self.assertEqual(len(st_collab["nodes"]), 2)
                self.assertEqual(st_collab["nodes"][0]["name"], "Node-Alpha")
                self.assertEqual(st_collab["nodes"][1]["state"], "waiting")
                self.assertEqual(st_collab["logs"], ["[17:00:00] Invite generated: ABCD2345"])

                with mock.patch.object(collab_server, "broadcast") as mock_bc:
                    stop_res = bridge.stop_collab()
                    self.assertTrue(stop_res["ok"])
                    mock_bc.assert_called_once_with({"type": "stop"})

                # Test host_collab (relay mode), start_collab validation & high-rate confirmation, and close_collab
                with mock.patch.object(collab_server, "generate_invite", return_value="NEWCODE9") as mock_gen:
                    host_res = bridge.host_collab(mode="relay", max_nodes=6)
                    self.assertTrue(host_res["ok"])
                    self.assertEqual(host_res["invite_code"], "NEWCODE9")
                    self.assertEqual(host_res["mode"], "relay")
                    mock_gen.assert_called_once_with(6, use_relay=True)

                # Unauthorized target must be rejected
                win.stress.targetEdit.setPlainText("unauth-collab.example.invalid")
                win.stress.rateSpin.setValue(800)
                with self.assertRaises(mc.CompanionAPIError) as ctx_unauth:
                    bridge.start_collab(confirm_high_rate=False)
                self.assertEqual(ctx_unauth.exception.code, "target_not_authorized")

                # Authorized target with >500 QPS must require double confirmation with node_count & combined_rate
                add_authorized("127.0.0.1", "unit-test")
                win.stress.targetEdit.setPlainText("127.0.0.1")
                win.stress.rateSpin.setValue(800)
                with self.assertRaises(mc.CompanionAPIError) as ctx_hr:
                    bridge.start_collab(confirm_high_rate=False)
                self.assertEqual(ctx_hr.exception.code, "high_rate_confirmation_required")
                self.assertEqual(ctx_hr.exception.extra["node_count"], 2)
                self.assertEqual(ctx_hr.exception.extra["combined_rate"], 1600)

                # Confirmed start_collab broadcasts start config to nodes
                with mock.patch.object(collab_server, "broadcast") as mock_bc_start:
                    start_res = bridge.start_collab(confirm_high_rate=True)
                    self.assertTrue(start_res["ok"])
                    self.assertEqual(start_res["count"], 2)
                    mock_bc_start.assert_called_once()
                    sent_payload = mock_bc_start.call_args[0][0]
                    self.assertEqual(sent_payload["type"], "start")
                    self.assertEqual(sent_payload["config"]["target"], "127.0.0.1")
                    self.assertEqual(sent_payload["config"]["rate"], 800)

                # Empty nodes list blocks start_collab
                collab_server._relay_nodes = {}
                with self.assertRaises(mc.CompanionAPIError) as ctx_no_nodes:
                    bridge.start_collab(confirm_high_rate=True)
                self.assertEqual(ctx_no_nodes.exception.code, "collab_no_nodes")

                # close_collab shuts down the room
                with mock.patch.object(collab_server, "shutdown") as mock_sd_collab:
                    close_res = bridge.close_collab()
                    self.assertTrue(close_res["ok"])
                    self.assertEqual(close_res["state"], "idle")
                    mock_sd_collab.assert_called_once()
            finally:
                collab_server.active = saved_collab_active
                collab_server._code = saved_collab_code
                collab_server._expiry = saved_collab_expiry
                collab_server._max_nodes = saved_collab_max
                collab_server._relay_mode = saved_collab_relay_mode
                collab_server._relay_connected = saved_collab_relay_conn
                collab_server._relay_nodes = saved_collab_nodes
                win.collab._log_lines = saved_logs

            # Verify DesktopCompanionBridge.shutdown_pc & cancel_shutdown invoke OS helpers safely
            with mock.patch.object(mc, "_schedule_os_shutdown") as mock_sd, \
                 mock.patch.object(mc, "_cancel_os_shutdown") as mock_cancel:
                res = bridge.shutdown_pc(delay_seconds=15)
                self.assertTrue(res["ok"])
                self.assertEqual(res["delay_seconds"], 15)
                mock_sd.assert_called_once_with(15)

                res2 = bridge.cancel_shutdown()
                self.assertTrue(res2["ok"])
                mock_cancel.assert_called_once_with()

                settings.set("mobile_allow_power", False)
                with self.assertRaises(mc.CompanionAPIError) as ctx:
                    bridge.shutdown_pc(delay_seconds=10)
                self.assertEqual(ctx.exception.code, "power_disabled")
                mock_sd.assert_called_once()
        finally:
            win.close()
            win.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
