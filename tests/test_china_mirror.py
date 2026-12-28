"""Unit tests for the Mainland China mirror (Gitee) toggle and routing."""
import base64
import copy
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_ORIG_APPDATA = os.environ.get("APPDATA")
_ORIG_LOCALAPPDATA = os.environ.get("LOCALAPPDATA")
_TEST_PROFILE = tempfile.mkdtemp(prefix="flowbench-mirror-tests-")
os.environ["APPDATA"] = os.path.join(_TEST_PROFILE, "APPDATA")
os.environ["LOCALAPPDATA"] = os.path.join(_TEST_PROFILE, "LOCALAPPDATA")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.makedirs(os.environ["LOCALAPPDATA"], exist_ok=True)

from app.qt_lifetime import register_qt_cleanup

register_qt_cleanup()

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication

from app.mcp import plugins_runtime
from app.services import market, mirror, updater
from app.services.settings import AppSettings, settings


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


class _FakeHttp:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs.get("headers") or {}))
        for prefix, value in self.responses:
            if url.startswith(prefix):
                if isinstance(value, Exception):
                    raise value
                resp = Mock()
                resp.status_code = 200
                resp.raise_for_status.return_value = None
                resp.json.return_value = value
                resp.text = json.dumps(value) if not isinstance(value, str) else value
                return resp
        raise AssertionError(f"Unexpected URL: {url}")


class ChinaMirrorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._saved_settings = copy.deepcopy(settings._data)

    def tearDown(self):
        settings._data.clear()
        settings._data.update(self._saved_settings)

    def test_settings_persists_sanitizes_and_backs_up_china_mirror(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"APPDATA": tmp}):
                cfg_dir = Path(tmp) / "FlowBench"
                cfg_dir.mkdir(parents=True)
                (cfg_dir / "settings.json").write_text(
                    json.dumps({"china_mirror": "invalid", "_lang_migrated": True}),
                    encoding="utf-8",
                )
                s = AppSettings()
                self.assertFalse(s.china_mirror)
                self.assertIn("china_mirror", AppSettings.SAFE_BACKUP_KEYS)
                self.assertTrue(s.set("china_mirror", True))
                self.assertTrue(s.safe_snapshot()["china_mirror"])

                backup_file = Path(tmp) / "backup.json"
                s.export_backup(str(backup_file), "1.2.21")
                s.reset_preferences()
                self.assertFalse(s.china_mirror)
                s.import_backup(str(backup_file))
                self.assertTrue(s.china_mirror)

    def test_market_sources_and_download_urls_switch_to_gitee_when_enabled(self):
        settings._data["china_mirror"] = False
        self.assertEqual(market.active_index_sources(), list(market.INDEX_SOURCES))
        self.assertEqual(
            market.plugin_download_urls("japanese.py"),
            [market.CDN_PLUGIN_BASE + "japanese.py", market.RAW_PLUGIN_BASE + "japanese.py"],
        )
        self.assertEqual(
            plugins_runtime.plugin_download_urls("japanese.py"),
            [plugins_runtime.CDN_PLUGIN_BASE + "japanese.py", plugins_runtime.RAW_PLUGIN_BASE + "japanese.py"],
        )

        settings._data["china_mirror"] = True
        sources = market.active_index_sources()
        self.assertEqual(sources[0], (mirror.GITEE_INDEX_RAW, "raw"))
        self.assertEqual(sources[1], (mirror.GITEE_INDEX_API, "gitee_api"))
        self.assertEqual(sources[2:], list(market.INDEX_SOURCES))

        urls = market.plugin_download_urls("japanese.py")
        self.assertEqual(urls[0], mirror.GITEE_RAW_PLUGIN_BASE + "japanese.py")
        self.assertEqual(urls[1], market.CDN_PLUGIN_BASE + "japanese.py")
        self.assertEqual(urls[2], market.RAW_PLUGIN_BASE + "japanese.py")
        # External publisher URLs stay untouched.
        self.assertEqual(market.plugin_download_urls("https://example.com/a.py"), ["https://example.com/a.py"])

        mcp_urls = plugins_runtime.plugin_download_urls("japanese.py")
        self.assertEqual(mcp_urls[0], mirror.GITEE_RAW_PLUGIN_BASE + "japanese.py")

    def test_gitee_api_index_fetch_never_sends_github_token(self):
        settings._data["github_token"] = "ghp_secret_should_not_leak"
        encoded = base64.b64encode(json.dumps({"plugins": []}).encode("utf-8")).decode("ascii")
        captured_headers = {}

        def fake_get(url, timeout=10, headers=None):
            captured_headers.update(headers or {})
            resp = Mock()
            resp.status_code = 200
            resp.raise_for_status.return_value = None
            resp.json.return_value = {"content": encoded}
            return resp

        with patch("app.services.market.requests.get", side_effect=fake_get):
            data = market._fetch_index_raw(mirror.GITEE_INDEX_API, "gitee_api")
        self.assertEqual(data, {"plugins": []})
        self.assertNotIn("Authorization", captured_headers)

    def test_updater_pick_setup_asset_validates_gitee_repo_and_scheme(self):
        good_gitee = {
            "tag_name": "v1.2.22",
            "assets": [{
                "name": "FlowBench-Setup-1.2.22.exe",
                "browser_download_url": "https://gitee.com/flowbench-org/flowbench/releases/download/v1.2.22/FlowBench-Setup-1.2.22.exe",
            }],
        }
        self.assertIsNone(updater.pick_setup_asset(good_gitee, allow_gitee=False))
        picked = updater.pick_setup_asset(good_gitee, allow_gitee=True)
        self.assertIsNotNone(picked)
        self.assertEqual(picked["name"], "FlowBench-Setup-1.2.22.exe")

        for bad_url in (
            "https://gitee.com/other-org/flowbench/releases/download/v1.2.22/FlowBench-Setup-1.2.22.exe",
            "http://gitee.com/flowbench-org/flowbench/releases/download/v1.2.22/FlowBench-Setup-1.2.22.exe",
            "https://evil.example/flowbench-org/flowbench/releases/download/v1.2.22/FlowBench-Setup-1.2.22.exe",
        ):
            with self.subTest(bad_url=bad_url):
                rel = {
                    "tag_name": "v1.2.22",
                    "assets": [{"name": "FlowBench-Setup-1.2.22.exe", "browser_download_url": bad_url}],
                }
                self.assertIsNone(updater.pick_setup_asset(rel, allow_gitee=True))

    def test_updater_fetches_gitee_release_and_requires_published_release(self):
        import requests

        settings._data["china_mirror"] = True
        self.assertEqual(updater.active_releases_url(), mirror.GITEE_RELEASES_URL)

        # 1) Direct Gitee release with setup installer asset
        http_rel = _FakeHttp([
            (mirror.GITEE_LATEST_RELEASE_API, {
                "tag_name": "v99.2.0",
                "body": "## Changelog\n- Mirror test",
                "assets": [{
                    "name": "FlowBench-Setup-99.2.0.exe",
                    "browser_download_url": "https://gitee.com/flowbench-org/flowbench/releases/download/v99.2.0/FlowBench-Setup-99.2.0.exe",
                }],
            }),
        ])
        res = updater.fetch_latest_release(http_rel)
        self.assertTrue(res["ok"])
        self.assertTrue(res["mirror"])
        self.assertTrue(res["newer"])
        self.assertEqual(res["tag"], "v99.2.0")
        self.assertEqual(res["url"], f"{mirror.GITEE_RELEASES_URL}/tag/v99.2.0")
        self.assertEqual(res["asset"]["name"], "FlowBench-Setup-99.2.0.exe")
        self.assertIn("Mirror test", res["notes"])

        # 2) Gitee repo without any published release (404) must NOT fall back to Git tags.
        not_found = requests.Response()
        not_found.status_code = 404
        http_404 = _FakeHttp([
            (mirror.GITEE_LATEST_RELEASE_API, requests.HTTPError("404", response=not_found)),
        ])
        with self.assertRaises(updater.NoPublishedReleaseError) as ctx:
            updater.fetch_latest_release(http_404)
        self.assertEqual(updater.check_error_kind(ctx.exception), "no_release")
        self.assertEqual(len(http_404.calls), 1)
        self.assertEqual(http_404.calls[0][0], mirror.GITEE_LATEST_RELEASE_API)

    def test_china_mirror_disables_jsdelivr_install_counts(self):
        from app.ui.market_view import PluginMarketPage

        settings._data["china_mirror"] = True
        # MarketClient emits {} without reading cache or calling jsDelivr.
        seen = []
        client = market.MarketClient()
        client.install_counts_ready.connect(seen.append)
        with patch.object(market, "load_install_counts", side_effect=AssertionError("must not load cache")), \
             patch.object(market, "fetch_install_counts", side_effect=AssertionError("must not call jsDelivr")):
            client.fetch_install_counts()
        self.assertEqual(seen, [{}])

        # MCP headless helper also returns {} without touching jsDelivr.
        with patch.object(plugins_runtime, "_http_get_bytes", side_effect=AssertionError("must not call jsDelivr")):
            self.assertEqual(plugins_runtime.fetch_marketplace_install_counts(refresh=True), {})

        # PluginMarketPage hides counts and updates hotNote immediately when mirror mode is toggled.
        settings._data["china_mirror"] = False
        with patch.object(market.MarketClient, "fetch_index"), \
             patch.object(market.MarketClient, "fetch_install_counts"):
            page = PluginMarketPage()
        try:
            page._update_hot_searches([
                {"id": "a", "name": "Alpha", "file": "a.py", "date": "2026-01-01"},
                {"id": "b", "name": "Beta", "file": "b.py", "date": "2026-02-01"},
            ])
            page._on_install_counts({"a.py": 5})
            self.assertEqual(page._hot_searches[0], ("Alpha", 5))

            settings._data["china_mirror"] = True
            page.sync_mirror_mode()
            self.assertEqual(page._install_counts, {})
            self.assertEqual(page._hot_searches, [("Beta", 0), ("Alpha", 0)])
            self.assertFalse(page.hotNote.isHidden())
            self.assertTrue("镜像" in page.hotNote.text() or "mirror" in page.hotNote.text().lower())
            self.assertIn("Gitee", page.hotNote.toolTip())

            # Late jsDelivr callback arriving after enabling mirror is ignored.
            page._on_install_counts({"a.py": 99})
            self.assertEqual(page._install_counts, {})
            self.assertTrue("镜像" in page.hotNote.text() or "mirror" in page.hotNote.text().lower())

            # Disabling mirror immediately clears the Gitee mirror notice before async stats finish.
            settings._data["china_mirror"] = False
            with patch.object(page.client, "fetch_install_counts"):
                page.sync_mirror_mode()
            self.assertFalse(page.hotNote.isHidden())
            self.assertNotIn("镜像", page.hotNote.text())
            self.assertNotIn("Gitee", page.hotNote.toolTip())
        finally:
            page.deleteLater()
            self.app.processEvents()

    def test_settings_view_china_mirror_switch_updates_setting_and_android_card(self):
        from app.ui.settings_view import ANDROID_APP_URL, SettingsView

        settings._data["china_mirror"] = False
        view = SettingsView()
        try:
            self.assertFalse(view.chinaMirrorSwitch.isChecked())
            self.assertIn(ANDROID_APP_URL, view.androidRepoLabel.text())

            view._china_mirror_changed(True)
            self.assertTrue(settings.china_mirror)
            self.assertIn(mirror.GITEE_ANDROID_URL, view.androidRepoLabel.text())
            with patch("app.ui.settings_view.QDesktopServices.openUrl") as open_url:
                view.androidAppCard.clicked.emit()
                open_url.assert_called_once_with(QUrl(mirror.GITEE_ANDROID_URL))

            view._china_mirror_changed(False)
            self.assertFalse(settings.china_mirror)
            self.assertIn(ANDROID_APP_URL, view.androidRepoLabel.text())
            with patch("app.ui.settings_view.QDesktopServices.openUrl") as open_url:
                view.androidAppCard.clicked.emit()
                open_url.assert_called_once_with(QUrl(ANDROID_APP_URL))

            # Save error rolls back switch state
            with patch("app.ui.settings_view.settings.set", return_value=False):
                view.chinaMirrorSwitch.setChecked(True)
            self.assertFalse(view.chinaMirrorSwitch.isChecked())
            self.assertFalse(settings.china_mirror)
        finally:
            view.deleteLater()
            self.app.processEvents()

    def test_market_view_recognizes_gitee_official_homepage(self):
        from app.ui.market_view import PluginMarketPage

        entry = PluginMarketPage._normalize_market_entry({
            "id": "demo",
            "author": "FlowBench",
            "homepage": "https://gitee.com/flowbench-org/flowbench",
        })
        self.assertEqual(entry["publisher"], "Carlown")

    def test_updater_gitee_web_fallback_on_api_403_and_rate_limit_classification(self):
        import requests

        settings._data["china_mirror"] = True
        rate_resp = requests.Response()
        rate_resp.status_code = 403
        rate_resp._content = b"403 Forbidden (Rate Limit Exceeded)"
        rate_err = requests.HTTPError("403 Client Error: Forbidden for url: ...", response=rate_resp)
        # Even without X-RateLimit-Remaining header, Gitee's 403 body must classify as rate_limit.
        self.assertEqual(updater.check_error_kind(rate_err), "rate_limit")

        # When /api/v5 returns 403, fall back to Gitee's web /releases/latest JSON + SHA256SUMS.
        digest = "a" * 64
        web_payload = {
            "release": {
                "tag": {"name": "v99.3.0"},
                "release": {
                    "title": "FlowBench 99.3.0",
                    "path": "/flowbench-org/flowbench/releases/tag/v99.3.0",
                    "description": "## 更新内容\n- Gitee web fallback",
                    "attach_files": [
                        {
                            "name": "SHA256SUMS-99.3.0.txt",
                            "cli_download_url": "https://gitee.com/flowbench-org/flowbench/releases/download/v99.3.0/SHA256SUMS-99.3.0.txt",
                        },
                        {
                            "name": "FlowBench-Setup-99.3.0.exe",
                            "cli_download_url": "https://gitee.com/flowbench-org/flowbench/releases/download/v99.3.0/FlowBench-Setup-99.3.0.exe",
                        },
                    ],
                },
            }
        }
        http = _FakeHttp([
            (mirror.GITEE_LATEST_RELEASE_API, rate_err),
            (mirror.GITEE_LATEST_RELEASE_URL, web_payload),
            (
                "https://gitee.com/flowbench-org/flowbench/releases/download/v99.3.0/SHA256SUMS-99.3.0.txt",
                f"{digest}  FlowBench-Setup-99.3.0.exe\n",
            ),
        ])
        res = updater.fetch_latest_release(http)
        self.assertTrue(res["ok"])
        self.assertTrue(res["mirror"])
        self.assertTrue(res["newer"])
        self.assertEqual(res["tag"], "v99.3.0")
        self.assertEqual(res["url"], "https://gitee.com/flowbench-org/flowbench/releases/tag/v99.3.0")
        self.assertEqual(res["asset"]["name"], "FlowBench-Setup-99.3.0.exe")
        self.assertEqual(res["asset"]["sha256"], digest)
        self.assertIn("Gitee web fallback", res["notes"])


if __name__ == "__main__":
    unittest.main()
