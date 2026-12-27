# -*- coding: utf-8 -*-
"""Tests for GitHub web-fallback update discovery, background downloads, and title bar pill."""
import copy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ORIG_APPDATA = os.environ.get("APPDATA")
_ORIG_LOCALAPPDATA = os.environ.get("LOCALAPPDATA")
_TEST_PROFILE = tempfile.mkdtemp(prefix="flowbench-bg-updater-tests-")
os.environ["APPDATA"] = os.path.join(_TEST_PROFILE, "APPDATA")
os.environ["LOCALAPPDATA"] = os.path.join(_TEST_PROFILE, "LOCALAPPDATA")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.makedirs(os.environ["LOCALAPPDATA"], exist_ok=True)

from app.qt_lifetime import register_qt_cleanup

register_qt_cleanup()

import requests
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import Theme, setTheme

from app.services import updater
from app.services.settings import settings
from app.ui.i18n import L
from app.ui.main_window import MainWindow


def tearDownModule():
    if _ORIG_APPDATA is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = _ORIG_APPDATA
    if _ORIG_LOCALAPPDATA is None:
        os.environ.pop("LOCALAPPDATA", None)
    else:
        os.environ["LOCALAPPDATA"] = _ORIG_LOCALAPPDATA
    shutil.rmtree(_TEST_PROFILE, ignore_errors=True)


def _ensure_app():
    return QApplication.instance() or QApplication([])


def _wait_for(predicate, timeout_ms: int = 8000) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        QTest.qWait(15)
    QApplication.processEvents()
    return bool(predicate())


class _ReleaseWebFallbackTests(unittest.TestCase):
    def setUp(self):
        self._saved_mirror = settings._data.get("china_mirror")
        settings._data["china_mirror"] = False

    def tearDown(self):
        if self._saved_mirror is None:
            settings._data.pop("china_mirror", None)
        else:
            settings._data["china_mirror"] = self._saved_mirror

    def test_parse_expanded_assets_extracts_installer_sha_and_display_size(self):
        digest = "a" * 64
        html_doc = f"""
        <div class="Box"><ul>
          <li class="Box-row">
            <a href="/Flowbench-Org/FlowBench/releases/download/v99.1.0/FlowBench-Setup-99.1.0.exe">
              <span>FlowBench-Setup-99.1.0.exe</span>
            </a>
            <span class="Truncate-text">sha256:{digest.upper()}</span>
            <span>151 MB</span>
          </li>
          <li class="Box-row">
            <a href="/Flowbench-Org/FlowBench/releases/download/v99.1.0/SHA256SUMS-99.1.0.txt">
              <span>SHA256SUMS-99.1.0.txt</span>
            </a>
          </li>
          <li class="Box-row">
            <a href="https://evil.example/Flowbench-Org/FlowBench/releases/download/v99.1.0/FlowBench-Setup-99.1.0.exe">
              <span>evil</span>
            </a>
          </li>
        </ul></div>
        """
        asset, sums_url = updater.parse_expanded_assets_html(html_doc, "v99.1.0")
        self.assertIsNotNone(asset)
        self.assertEqual(asset["name"], "FlowBench-Setup-99.1.0.exe")
        self.assertEqual(
            asset["url"],
            "https://github.com/Flowbench-Org/FlowBench/releases/download/v99.1.0/FlowBench-Setup-99.1.0.exe",
        )
        self.assertEqual(asset["size"], 0)
        self.assertEqual(asset["size_text"], "151 MB")
        self.assertEqual(asset["sha256"], digest)
        self.assertEqual(
            sums_url,
            "https://github.com/Flowbench-Org/FlowBench/releases/download/v99.1.0/SHA256SUMS-99.1.0.txt",
        )

    def test_parse_expanded_assets_rejects_foreign_repo_and_traversal(self):
        bad_html = """
        <ul>
          <li><a href="/Other-Org/FlowBench/releases/download/v99.1.0/FlowBench-Setup-99.1.0.exe">x</a></li>
          <li><a href="/Flowbench-Org/FlowBench/releases/download/v99.1.0/FlowBench-Setup-../x.exe">x</a></li>
          <li><a href="http://github.com/Flowbench-Org/FlowBench/releases/download/v99.1.0/FlowBench-Setup-99.1.0.exe">x</a></li>
        </ul>
        """
        asset, sums_url = updater.parse_expanded_assets_html(bad_html, "v99.1.0")
        self.assertIsNone(asset)
        self.assertEqual(sums_url, "")

    def test_extract_release_notes_from_html_converts_markdown_body(self):
        page = """
        <html><body>
          <div class="markdown-body tmp-my-3">
            <h2>更新内容</h2>
            <ul>
              <li>新增<strong>后台下载</strong>与<code>重启以更新</code></li>
              <li><a href="https://github.com/Flowbench-Org/FlowBench">项目主页</a></li>
              <li><a href="javascript:alert(1)">unsafe</a></li>
            </ul>
            <script>alert('xss')</script>
          </div>
          <div class="other">should not appear</div>
        </body></html>
        """
        md = updater.extract_release_notes_from_html(page)
        self.assertIn("## 更新内容", md)
        self.assertIn("- 新增**后台下载**与`重启以更新`", md)
        self.assertIn("[项目主页](https://github.com/Flowbench-Org/FlowBench)", md)
        self.assertNotIn("javascript:", md)
        self.assertNotIn("alert('xss')", md)
        self.assertNotIn("should not appear", md)

    def test_extract_release_notes_handles_loose_lists_tables_links_tasks_and_single_quotes(self):
        page = """
        <div class="markdown-body">
          <ul>
            <li><p>First loose item</p></li>
            <li><p>Second loose item</p></li>
            <li class="task-list-item"><input type="checkbox" checked disabled> Done task</li>
            <li class="task-list-item"><input type="checkbox" disabled> Open task</li>
          </ul>
          <p><a href="https://example.com"><code>foo</code> <strong>bar</strong></a> and <del>old</del></p>
          <table>
            <thead><tr><th>Mode</th><th>Support</th></tr></thead>
            <tbody><tr><td>Light</td><td>OK</td></tr></tbody>
          </table>
        </div>
        """
        md = updater.extract_release_notes_from_html(page)
        self.assertIn("- First loose item\n- Second loose item", md)
        self.assertIn("- [x] Done task\n- [ ] Open task", md)
        self.assertIn("[`foo` **bar**](https://example.com)", md)
        self.assertIn("~~old~~", md)
        self.assertIn("| Mode | Support |\n| --- | --- |\n| Light | OK |", md)

        single_quoted = (
            "<ul><li class='Box-row'>"
            "<a href='/Flowbench-Org/FlowBench/releases/download/v99.3.0/FlowBench-Setup-99.3.0.exe'>Setup</a>"
            "</li></ul>"
        )
        asset, _ = updater.parse_expanded_assets_html(single_quoted, "v99.3.0")
        self.assertIsNotNone(asset)
        self.assertEqual(asset["name"], "FlowBench-Setup-99.3.0.exe")

    def test_rate_limited_api_falls_back_to_web_assets_sha256sums_and_notes(self):
        digest = "b" * 64
        expanded_html = """
        <ul>
          <li class="Box-row">
            <a href="/Flowbench-Org/FlowBench/releases/download/v99.2.0/FlowBench-Setup-99.2.0.exe">Setup</a>
            <span>148 MB</span>
          </li>
          <li class="Box-row">
            <a href="/Flowbench-Org/FlowBench/releases/download/v99.2.0/SHA256SUMS-99.2.0.txt">Sums</a>
          </li>
        </ul>
        """
        sums_text = f"{digest}  FlowBench-Setup-99.2.0.exe\n"
        tag_html = '<div class="markdown-body"><h2>What&#39;s new</h2><ul><li>Fast updates</li></ul></div>'

        class _WebHttp:
            def head(self, url, **kwargs):
                resp = mock.Mock()
                resp.raise_for_status.return_value = None
                resp.url = "https://github.com/Flowbench-Org/FlowBench/releases/tag/v99.2.0"
                return resp

            def get(self, url, **kwargs):
                if "api.github.com" in url:
                    limited = requests.Response()
                    limited.status_code = 403
                    limited.headers["X-RateLimit-Remaining"] = "0"
                    raise requests.HTTPError("403 rate limit", response=limited)
                resp = mock.Mock()
                resp.raise_for_status.return_value = None
                if "expanded_assets/v99.2.0" in url:
                    resp.text = expanded_html
                elif "SHA256SUMS-99.2.0.txt" in url:
                    resp.text = sums_text
                elif "/releases/tag/v99.2.0" in url:
                    resp.text = tag_html
                else:
                    raise AssertionError(f"Unexpected URL: {url}")
                return resp

        result = updater.fetch_latest_release(_WebHttp(), mirror=False)
        self.assertTrue(result["ok"])
        self.assertEqual(result["tag"], "v99.2.0")
        self.assertTrue(result["newer"])
        self.assertIsNotNone(result["asset"])
        self.assertEqual(result["asset"]["name"], "FlowBench-Setup-99.2.0.exe")
        self.assertEqual(result["asset"]["sha256"], digest)
        self.assertEqual(result["asset"]["size_text"], "148 MB")
        self.assertIn("Fast updates", result["notes"])
        with mock.patch.object(updater.sys, "platform", "win32"), \
                mock.patch.object(updater.sys, "frozen", True, create=True):
            self.assertTrue(updater.can_self_update(result))


class _GatedHandler(BaseHTTPRequestHandler):
    body = b""
    gate: threading.Event = None

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        half = len(self.body) // 2
        try:
            self.wfile.write(self.body[:half])
            self.wfile.flush()
            if self.gate is not None:
                self.gate.wait(timeout=5.0)
            self.wfile.write(self.body[half:])
            self.wfile.flush()
        except OSError:
            pass

    def log_message(self, *_args):
        pass


class BackgroundDownloadAndPillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_app()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._saved_settings = copy.deepcopy(settings._data)
        settings._data["china_mirror"] = False

    def tearDown(self):
        setTheme(Theme.LIGHT)
        settings._data.clear()
        settings._data.update(self._saved_settings)
        self.tmp.cleanup()

    def _serve(self, body: bytes, gate: threading.Event = None) -> str:
        handler = type("GatedH", (_GatedHandler,), {"body": body, "gate": gate})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}/FlowBench-Setup-99.9.0.exe"

    def test_update_dialog_offers_background_download_button_for_self_update(self):
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        info = {
            "tag": "v99.9.0",
            "url": "https://github.com/Flowbench-Org/FlowBench/releases/tag/v99.9.0",
            "newer": True,
            "notes": "- Faster background updates",
            "asset": {
                "name": "FlowBench-Setup-99.9.0.exe",
                "url": "https://github.com/Flowbench-Org/FlowBench/releases/download/v99.9.0/FlowBench-Setup-99.9.0.exe",
                "size": 0,
                "size_text": "151 MB",
                "sha256": "",
            },
        }
        with mock.patch.object(updater.sys, "platform", "win32"), \
                mock.patch.object(updater.sys, "frozen", True, create=True):
            box = updater._make_update_dialog(parent, "v99.9.0", info["url"], L, info)
            self.addCleanup(box.close)
            self.assertIsNotNone(box.backgroundButton)
            self.assertEqual(box.backgroundButton.text(), L("后台下载", "Download in background"))
            box.backgroundButton.click()
            self.assertTrue(box.download_in_background)

    def test_background_download_drives_title_bar_pill_and_clicks_to_restart(self):
        win = MainWindow()
        win.resize(1120, 720)
        win.show()
        self.addCleanup(win.close)
        self.addCleanup(win._cancel_update_download)
        QApplication.processEvents()

        pill = win.updateTitlePill
        host = win.titleBar.updatePillHost
        self.assertFalse(pill.isVisible())

        body = os.urandom(600_000)
        digest = hashlib.sha256(body).hexdigest()
        gate = threading.Event()
        url = self._serve(body, gate=gate)
        asset = {
            "name": "FlowBench-Setup-99.9.0.exe",
            "url": url,
            "size": 0,
            "size_text": "0.6 MB",
            "sha256": digest,
        }

        with mock.patch.object(updater, "downloads_dir", return_value=self.root), \
                mock.patch("qfluentwidgets.InfoBar.success") as ok_bar:
            ctrl = updater.start_background_update(win, "v99.9.0", asset, "https://github.com/Flowbench-Org/FlowBench/releases/tag/v99.9.0")
            self.assertTrue(_wait_for(lambda: pill.isVisible() and ctrl.done_bytes > 0))
            self.assertEqual(ctrl.state, updater.UPDATE_STATE_DOWNLOADING)
            self.assertIn(L("正在下载", "Downloading"), pill.text())
            # Pill sits right to the left of minBtn and blocks title-bar dragging.
            self.assertLess(host.geometry().right(), win.titleBar.minBtn.geometry().left())
            self.assertFalse(win.titleBar.canDrag(host.geometry().center()))

            # Let the second half finish in background.
            gate.set()
            self.assertTrue(_wait_for(lambda: ctrl.state == updater.UPDATE_STATE_READY))
            self.assertTrue(pill.isVisible())
            self.assertEqual(pill.text(), L("重启以更新", "Restart to update"))
            self.assertEqual(ok_bar.call_count, 1)

            # Clicking the blue pill launches the installer and quits FlowBench.
            launched, quits = [], []
            with mock.patch("flowbench_installer.winplat.launch_detached",
                            side_effect=lambda exe, args, cwd: launched.append((str(exe), list(args)))), \
                    mock.patch.object(updater, "_quit_for_update",
                                      side_effect=lambda p: quits.append(p)):
                pill.click()
            self.assertEqual(launched, [(str(self.root / "FlowBench-Setup-99.9.0.exe"), [])])
            self.assertEqual(quits, [win])

    def test_download_dialog_can_move_active_download_to_background(self):
        win = MainWindow()
        win.resize(1120, 720)
        win.show()
        self.addCleanup(win.close)
        self.addCleanup(win._cancel_update_download)
        QApplication.processEvents()

        body = os.urandom(600_000)
        gate = threading.Event()
        url = self._serve(body, gate=gate)
        asset = {"name": "FlowBench-Setup-99.9.0.exe", "url": url, "size": len(body), "sha256": ""}

        with mock.patch.object(updater, "downloads_dir", return_value=self.root), \
                mock.patch("qfluentwidgets.InfoBar.success"):
            ctrl = updater.get_update_controller(win)
            box = updater._make_download_dialog(win, "v99.9.0", asset, L, updater.LATEST_URL, controller=ctrl)
            box.show()
            self.assertTrue(_wait_for(lambda: ctrl.done_bytes > 0))
            self.assertEqual(box.yesButton.text(), L("后台下载", "Download in background"))

            # Clicking "后台下载" closes the modal dialog without cancelling the download.
            box.yesButton.click()
            self.assertTrue(box.moved_to_background)
            self.assertTrue(ctrl.in_background)
            self.assertEqual(ctrl.state, updater.UPDATE_STATE_DOWNLOADING)
            self.assertTrue(win.updateTitlePill.isVisible())

            gate.set()
            self.assertTrue(_wait_for(lambda: ctrl.state == updater.UPDATE_STATE_READY))
            self.assertEqual(win.updateTitlePill.text(), L("重启以更新", "Restart to update"))
            self.assertEqual((self.root / "FlowBench-Setup-99.9.0.exe").read_bytes(), body)

    def test_background_download_failure_updates_pill_and_close_clears_it(self):
        import socket
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        dead_port = sock.getsockname()[1]
        sock.close()

        win = MainWindow()
        win.resize(1120, 720)
        win.show()
        self.addCleanup(win.close)
        self.addCleanup(win._cancel_update_download)
        QApplication.processEvents()

        asset = {
            "name": "FlowBench-Setup-99.9.0.exe",
            "url": f"http://127.0.0.1:{dead_port}/setup.exe",
            "size": 0,
            "sha256": "",
        }
        with mock.patch.object(updater, "downloads_dir", return_value=self.root), \
                mock.patch("qfluentwidgets.InfoBar.error") as err_bar:
            ctrl = updater.start_background_update(win, "v99.9.0", asset, updater.LATEST_URL)
            self.assertTrue(_wait_for(lambda: ctrl.state == updater.UPDATE_STATE_FAILED))
            self.assertTrue(win.updateTitlePill.isVisible())
            self.assertEqual(win.updateTitlePill.text(), L("更新下载失败", "Update failed"))
            self.assertEqual(err_bar.call_count, 1)

            # Clicking the failed pill opens the dialog in failed state; closing hides the pill.
            def fake_exec(box):
                box.show()
                QApplication.processEvents()
                self.assertEqual(box.yesButton.text(), L("重试", "Retry"))
                self.assertTrue(box.browserButton.isVisible())
                box.reject()
                return 0

            with mock.patch("qfluentwidgets.MessageBoxBase.exec", fake_exec):
                win.updateTitlePill.click()

            self.assertEqual(ctrl.state, updater.UPDATE_STATE_IDLE)
            self.assertFalse(win.updateTitlePill.isVisible())

    def test_pill_remains_ready_if_user_defers_restart_during_running_test(self):
        win = MainWindow()
        win.resize(1120, 720)
        win.show()
        self.addCleanup(win.close)
        self.addCleanup(win._cancel_update_download)
        setTheme(Theme.DARK)
        QApplication.processEvents()

        body = os.urandom(200_000)
        url = self._serve(body)
        asset = {"name": "FlowBench-Setup-99.9.0.exe", "url": url, "size": len(body), "sha256": ""}

        with mock.patch.object(updater, "downloads_dir", return_value=self.root), \
                mock.patch("qfluentwidgets.InfoBar.success"):
            ctrl = updater.start_background_update(win, "v99.9.0", asset, updater.LATEST_URL)
            self.assertTrue(_wait_for(lambda: ctrl.state == updater.UPDATE_STATE_READY))
            self.assertTrue(win.updateTitlePill.isVisible())

            fake_engine = mock.Mock(running=True)
            with mock.patch("app.services.stress.engine", fake_engine), \
                    mock.patch("qfluentwidgets.MessageBox.exec", return_value=0), \
                    mock.patch("flowbench_installer.winplat.launch_detached") as launch_mock:
                win.updateTitlePill.click()
            launch_mock.assert_not_called()
            self.assertEqual(ctrl.state, updater.UPDATE_STATE_READY)
            self.assertTrue(win.updateTitlePill.isVisible())

    def test_download_dialog_ready_before_exec_and_fadeout_cancel_and_double_click_guards(self):
        from PySide6.QtCore import QTimer

        win = MainWindow()
        win.resize(1120, 720)
        win.show()
        self.addCleanup(win.close)
        self.addCleanup(win._cancel_update_download)
        QApplication.processEvents()

        # 1. Dialog attached to an already-READY controller accepts cleanly without hanging.
        ctrl = updater.get_update_controller(win)
        ready_exe = self.root / "FlowBench-Setup-99.9.0.exe"
        ready_exe.write_bytes(b"MZ" + b"0" * 1024)
        asset = {
            "name": "FlowBench-Setup-99.9.0.exe",
            "url": "https://github.com/Flowbench-Org/FlowBench/releases/download/v99.9.0/FlowBench-Setup-99.9.0.exe",
            "size": 1026,
            "sha256": "",
        }
        ctrl.state = updater.UPDATE_STATE_READY
        ctrl.tag = "v99.9.0"
        ctrl.setup_path = str(ready_exe)
        ctrl.asset = asset
        ctrl.page_url = updater.LATEST_URL
        ctrl.stateChanged.emit(ctrl.state)

        box = updater._make_download_dialog(win, "v99.9.0", asset, L, updater.LATEST_URL, controller=ctrl)
        self.addCleanup(box.deleteLater)
        timed_out = [False]
        QTimer.singleShot(800, lambda: (timed_out.__setitem__(0, True), box.reject()) if box.isVisible() else None)
        res = box.exec()
        self.assertFalse(timed_out[0])
        self.assertEqual(res, 1)
        self.assertEqual(box.setup_path, str(ready_exe))

        # 2. Rapid double-click on the READY title bar pill launches the installer only once.
        launched = []
        with mock.patch("flowbench_installer.winplat.launch_detached",
                        side_effect=lambda *a, **kw: launched.append(a)), \
                mock.patch.object(updater, "_quit_for_update"):
            win.updateTitlePill.click()
            win.updateTitlePill.click()
        self.assertEqual(len(launched), 1)
        ctrl.cancel()

        # 3. Clicking Cancel during the 100 ms fade-out after moving to background keeps the download.
        body = os.urandom(600_000)
        gate = threading.Event()
        url = self._serve(body, gate=gate)
        dl_asset = {"name": "FlowBench-Setup-99.9.0.exe", "url": url, "size": len(body), "sha256": ""}
        with mock.patch.object(updater, "downloads_dir", return_value=self.root), \
                mock.patch("qfluentwidgets.InfoBar.success"):
            dl_box = updater._make_download_dialog(win, "v99.9.0", dl_asset, L, updater.LATEST_URL, controller=ctrl)
            self.addCleanup(dl_box.deleteLater)
            dl_box.show()
            self.assertTrue(_wait_for(lambda: ctrl.done_bytes > 0))
            dl_box.yesButton.click()
            dl_box.cancelButton.click()
            QTest.qWait(140)
            self.assertEqual(ctrl.state, updater.UPDATE_STATE_DOWNLOADING)
            self.assertTrue(ctrl.in_background)
            gate.set()
            self.assertTrue(_wait_for(lambda: ctrl.state == updater.UPDATE_STATE_READY))

    def test_start_self_update_retries_after_previous_background_failure(self):
        win = MainWindow()
        win.resize(1120, 720)
        win.show()
        self.addCleanup(win.close)
        self.addCleanup(win._cancel_update_download)
        QApplication.processEvents()

        body = os.urandom(200_000)
        url = self._serve(body)
        asset = {"name": "FlowBench-Setup-99.9.0.exe", "url": url, "size": len(body), "sha256": ""}
        ctrl = updater.get_update_controller(win)
        ctrl.tag = "v99.9.0"
        ctrl.asset = asset
        ctrl.state = updater.UPDATE_STATE_FAILED
        ctrl.error_kind = "network"
        ctrl.error = "previous error"

        def fake_exec(box):
            box.show()
            self.assertTrue(_wait_for(lambda: bool(box.setup_path)))
            return 1

        launched = []
        with mock.patch.object(updater, "downloads_dir", return_value=self.root), \
                mock.patch("qfluentwidgets.MessageBoxBase.exec", fake_exec), \
                mock.patch("flowbench_installer.winplat.launch_detached",
                           side_effect=lambda *a, **kw: launched.append(a)), \
                mock.patch.object(updater, "_quit_for_update"):
            ok = updater.start_self_update(win, "v99.9.0", asset, updater.LATEST_URL)
        self.assertTrue(ok)
        self.assertEqual(len(launched), 1)

    def test_update_pill_and_dialog_support_themes_languages_and_external_listeners(self):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from app.ui.i18n import unlock_session_language

        unlock_session_language()
        win = MainWindow()
        win.resize(1120, 720)
        win.show()
        self.addCleanup(win.close)
        self.addCleanup(win._cancel_update_download)

        pill = win.updateTitlePill
        extra_clicks = []
        pill.clicked.connect(lambda: extra_clicks.append(True))
        pill.bind_controller(updater.BackgroundUpdateController(win))

        # Both zh-CN and en-US render properly in both Light and Dark themes.
        for theme in (Theme.LIGHT, Theme.DARK):
            setTheme(theme)
            for lang, expect_ready, expect_idle_acc in (
                ("zh-CN", "重启以更新", "更新状态"),
                ("en-US", "Restart to update", "Update status"),
            ):
                settings._data["language"] = lang
                pill.set_state(updater.UPDATE_STATE_IDLE)
                self.assertEqual(pill.accessibleName(), expect_idle_acc)
                pill.set_state(
                    updater.UPDATE_STATE_DOWNLOADING,
                    tag="v99.9.0",
                    percent=45,
                    done_bytes=45_000_000,
                    total_bytes=100_000_000,
                    speed_bps=2_000_000,
                )
                base, fill, _ = pill._colors()
                self.assertNotEqual(base.name(), fill.name())
                pill._pressed = True
                _, fill_pressed, _ = pill._colors()
                pill._pressed = False
                self.assertNotEqual(fill.name(), fill_pressed.name())
                pill.set_state(updater.UPDATE_STATE_READY, tag="v99.9.0")
                self.assertEqual(pill.text(), expect_ready)
                self.assertFalse(pill.grab().isNull())

        # Re-binding controller preserves external clicked listeners.
        pill.click()
        self.assertTrue(extra_clicks)

        # Double-clicking inside the pill host does not maximize the window.
        host_center = QPointF(win.titleBar.updatePillHost.geometry().center())
        ev = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            host_center,
            win.titleBar.mapToGlobal(host_center.toPoint()).toPointF(),
            Qt.LeftButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        win.titleBar.mouseDoubleClickEvent(ev)
        self.assertFalse(win.isMaximized())

        # Update dialog reacts live to theme switches and expands for 3-button English layout.
        settings._data["language"] = "en-US"
        setTheme(Theme.LIGHT)
        info = {
            "tag": "v99.9.0",
            "url": updater.LATEST_URL,
            "newer": True,
            "notes": "- **Hello** world",
            "asset": {"name": "FlowBench-Setup-99.9.0.exe", "url": "https://github.com/Flowbench-Org/FlowBench/releases/download/v99.9.0/FlowBench-Setup-99.9.0.exe", "size": 0, "size_text": "150 MB", "sha256": ""},
        }
        with mock.patch.object(updater.sys, "platform", "win32"), \
                mock.patch.object(updater.sys, "frozen", True, create=True):
            dlg = updater._make_update_dialog(win, "v99.9.0", info["url"], L, info)
            self.addCleanup(dlg.close)
            self.assertGreaterEqual(dlg.widget.width(), 560)
            self.assertIn("#0B57D0", dlg.versionBadge.styleSheet())
            self.assertIn("min-height:", dlg.versionBadge.styleSheet())
            setTheme(Theme.DARK)
            QApplication.processEvents()
            self.assertIn("#8AB4F8", dlg.versionBadge.styleSheet())
            self.assertIn("#8ab4f8", dlg.notesBrowser.toHtml().lower())


if __name__ == "__main__":
    unittest.main()
