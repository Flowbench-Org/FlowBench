import copy
import os
import re
import tempfile
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("APPDATA", os.path.join(tempfile.gettempdir(), "FlowBench-ui-modes-tests"))

from PySide6.QtCore import QEvent, QLocale, Qt
from PySide6.QtGui import QAction, QPalette
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QLabel,
                               QLineEdit, QPlainTextEdit, QTextEdit, QWidget)
from qfluentwidgets import FluentTranslator, Theme, isDarkTheme, qconfig, setTheme, setThemeColor

from app.services.settings import settings
from app.ui.agent_view import GenerateNodeDialog
from app.ui.busy_overlay import BusyOverlay
from app.ui.disclaimer import AuthDialog, DisclaimerDialog
from app.ui.i18n import L, current_lang
from app.ui.main_window import MainWindow
from app.ui.market_view import PublishDialog


HAN_RE = re.compile(r"[\u3400-\u9fff]")


def ui_texts(root):
    texts = []
    for widget in [root] + root.findChildren(QWidget):
        if isinstance(widget, (QLabel, QAbstractButton)):
            texts.append(widget.text())
        if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
            texts.append(widget.placeholderText())
        if isinstance(widget, QComboBox):
            texts.extend(widget.itemText(index) for index in range(widget.count()))
        texts.extend((widget.toolTip(), widget.windowTitle()))
    for action in root.findChildren(QAction):
        texts.extend((action.text(), action.toolTip()))
    return [text for text in texts if text]


class UiModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.saved_settings = copy.deepcopy(settings._data)
        self.saved_dark = isDarkTheme()
        self.saved_color = qconfig.themeColor.value
        self.market_patch = patch("app.services.market.MarketClient.fetch_index")
        self.market_patch.start()

    def tearDown(self):
        self.market_patch.stop()
        settings._data.clear()
        settings._data.update(self.saved_settings)
        setTheme(Theme.DARK if self.saved_dark else Theme.LIGHT)
        setThemeColor(self.saved_color)
        self.settle()

    def settle(self):
        for cycle in range(8):
            self.app.processEvents()
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    @contextmanager
    def window_for(self, language, theme):
        settings._data.update({
            "language": language,
            "theme": "dark" if theme == Theme.DARK else "light",
            "theme_color": "#5B5FC7",
            "animations_enabled": False,
            "minimize_to_tray": False,
            "china_mirror": False,
            "stress_form": {},
            "authorized": [],
            "github_token": "",
            "github_login": "",
            "agent_hub_url": "",
            "agent_hub_token": "",
        })
        setTheme(theme)
        setThemeColor("#5B5FC7")
        translator = FluentTranslator(QLocale("zh_CN" if language == "zh-CN" else "en_US"), self.app)
        self.app.installTranslator(translator)
        window = MainWindow()
        window.tray_icon.hide()
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        window.resize(1360, 860)
        window.show()
        window.market.marketPage._on_index([], False)
        self.settle()
        try:
            yield window
        finally:
            window.tray_icon.hide()
            window.close()
            window.deleteLater()
            self.settle()
            self.app.removeTranslator(translator)

    def assert_language(self, root, language):
        texts = ui_texts(root)
        if language == "en-US":
            leaked = [text for text in texts if HAN_RE.search(text)]
            self.assertEqual(leaked, [], f"Chinese text in English UI: {leaked[:10]}")
        else:
            self.assertTrue(any(HAN_RE.search(text) for text in texts))

    def test_all_pages_in_both_languages_and_themes(self):
        titles = (
            ("dashboard", "FlowBench", "FlowBench"),
            ("stress", "压力测试", "Stress Test"),
            ("collab", "协同测试", "Collaborative Testing"),
            ("agentView", "服务器节点", "Server Agents"),
            ("monitor", "监控面板", "Monitor"),
            ("mobileView", "手机互联", "Mobile Companion"),
            ("market", "插件", "Plugins"),
            ("settingsView", "设置", "Settings"),
        )
        for language in ("zh-CN", "en-US"):
            for theme in (Theme.LIGHT, Theme.DARK):
                with self.window_for(language, theme) as window:
                    self.assertEqual(isDarkTheme(), theme == Theme.DARK)
                    self.assertEqual(qconfig.themeColor.value.name().upper(), "#5B5FC7")
                    for name, chinese, english in titles:
                        with self.subTest(language=language, theme=theme, page=name):
                            page = getattr(window, name)
                            window.switchTo(page)
                            self.settle()
                            self.assert_language(page, language)
                            self.assertIn(chinese if language == "zh-CN" else english, ui_texts(page))
                            self.assertFalse(page.grab().isNull())
                    self.assert_language(window, language)
                    for label in (window.stress.planTargetsValue, window.stress.planDurationValue,
                                  window.stress.planThreadsValue, window.stress.planRateValue):
                        color = label.palette().color(QPalette.WindowText)
                        if theme == Theme.DARK:
                            self.assertGreater(color.lightness(), 180)
                        else:
                            self.assertLess(color.lightness(), 100)

    def test_dialogs_and_busy_overlay_follow_language_and_theme(self):
        for language in ("zh-CN", "en-US"):
            for theme in (Theme.LIGHT, Theme.DARK):
                with self.window_for(language, theme) as window:
                    factories = (
                        lambda: DisclaimerDialog(window),
                        lambda: AuthDialog("127.0.0.1", window),
                        lambda: GenerateNodeDialog(window),
                        lambda: PublishDialog(window),
                    )
                    for factory in factories:
                        dialog = factory()
                        with self.subTest(language=language, theme=theme, dialog=type(dialog).__name__):
                            self.assert_language(dialog, language)
                            if isinstance(dialog, (DisclaimerDialog, AuthDialog)):
                                self.assertFalse(dialog.yesButton.isEnabled())
                            self.assertFalse(dialog.widget.grab().isNull())
                        dialog.close()
                        dialog.deleteLater()
                    overlay = BusyOverlay(window)
                    overlay.show(L("正在检查...", "Checking..."), L("不会发送测试流量", "No test traffic is sent"))
                    self.settle()
                    self.assert_language(overlay, language)
                    expected_color = "rgb(245, 245, 245)" if theme == Theme.DARK else "rgb(30, 30, 30)"
                    self.assertIn(expected_color, overlay._label.styleSheet())
                    overlay.hide()
                    overlay.deleteLater()

    def test_publish_dialog_localizes_bilingual_plugin_names(self):
        for language in ("zh-CN", "en-US"):
            for theme in (Theme.LIGHT, Theme.DARK):
                with self.window_for(language, theme) as window:
                    for loaded in (False, True):
                        for name in (("演示插件", "Demo plugin"), ["演示插件", "Demo plugin"]):
                            with self.subTest(language=language, theme=theme, loaded=loaded, name=name):
                                metadata = {"name": name, "version": "1.0", "category": "tool"}
                                plugin = SimpleNamespace(**metadata) if loaded else None
                                record = SimpleNamespace(
                                    pid="demo", path="", plugin=plugin, display_name=name,
                                    display_version="1.0", state="loaded" if loaded else "disabled")
                                with (patch("app.ui.market_view.plugin_manager.records", return_value=[record]),
                                      patch("app.ui.market_view.plugin_manager.record", return_value=record),
                                      patch("app.ui.market_view._scan_plugin_meta", return_value=metadata)):
                                    dialog = PublishDialog(window)
                                    try:
                                        self.settle()
                                        self.assert_language(dialog, language)
                                        expected = "演示插件" if language == "zh-CN" else "Demo plugin"
                                        self.assertIn(expected, dialog.combo.itemText(0))
                                        self.assertEqual(dialog._generate()["name"], list(name))
                                    finally:
                                        dialog.close()
                                        dialog.deleteLater()
                                        self.settle()

    def test_auto_language_resolves_chinese_and_english_locales(self):
        settings._data["language"] = "auto"
        for locale, expected in (("zh_CN", "zh-CN"), ("zh_TW", "zh-CN"), ("en_US", "en-US")):
            with self.subTest(locale=locale), patch("app.ui.i18n.QLocale.system", return_value=QLocale(locale)):
                self.assertEqual(current_lang(), expected)

    def test_display_language_precedes_region_unless_overridden(self):
        settings._data["language"] = "auto"
        with patch("app.ui.i18n.QLocale.system") as system:
            locale = system.return_value
            locale.name.return_value = "zh_CN"
            locale.uiLanguages.return_value = ["en-US", "zh-CN"]
            self.assertEqual(current_lang(), "en-US")
            locale.uiLanguages.return_value = []
            self.assertEqual(current_lang(), "zh-CN")
            locale.name.return_value = "en_US"
            locale.uiLanguages.return_value = ["zh-Hant-TW", "en-US"]
            self.assertEqual(current_lang(), "zh-CN")
            system.side_effect = AssertionError("explicit language must not query Qt")
            for language in ("zh-CN", "en-US"):
                settings._data["language"] = language
                self.assertEqual(current_lang(), language)

    def test_sidebar_icons_and_mcp_codex_text(self):
        from PySide6.QtGui import QImage, QPainter
        from qfluentwidgets import FluentIcon as FIF
        from app.ui.icons import COLLAB_ICON, MONITOR_ICON, PHONE_WIN11_ICON, SERVER_ICON

        for icon in (COLLAB_ICON, SERVER_ICON, MONITOR_ICON, PHONE_WIN11_ICON):
            for theme, expect_light in ((Theme.LIGHT, False), (Theme.DARK, True)):
                with self.subTest(icon=icon, theme=theme):
                    self.assertFalse(icon.icon(theme).isNull())
                    image = QImage(16, 16, QImage.Format_ARGB32)
                    image.fill(Qt.transparent)
                    painter = QPainter(image)
                    icon.render(painter, image.rect(), theme=theme)
                    painter.end()
                    inks = [image.pixelColor(x, y) for y in range(16) for x in range(16)
                            if image.pixelColor(x, y).alpha() > 120]
                    self.assertTrue(inks)
                    avg_luma = sum(c.lightness() for c in inks) / len(inks)
                    if expect_light:
                        self.assertGreater(avg_luma, 200)
                    else:
                        self.assertLess(avg_luma, 55)

        for language in ("zh-CN", "en-US"):
            with self.subTest(language=language), self.window_for(language, Theme.DARK) as window:
                panel = window.navigationInterface.panel
                self.assertIs(panel.widget(window.collab.objectName())._icon, COLLAB_ICON)
                self.assertIs(panel.widget(window.agentView.objectName())._icon, SERVER_ICON)
                self.assertIs(panel.widget(window.monitor.objectName())._icon, MONITOR_ICON)
                self.assertIs(panel.widget(window.mobileView.objectName())._icon, FIF.CONNECT)
                texts = ui_texts(window.settingsView)
                self.assertTrue(any("Codex" in text and "Antigravity" in text for text in texts))
                self.assertFalse(any("Cursor" in text and "Antigravity" in text for text in texts))

    def test_tray_menu_monitor_icon_renders_in_light_and_dark_themes(self):
        from PySide6.QtCore import QSize
        from app.ui.icons import MONITOR_ICON

        for theme, expect_light in ((Theme.LIGHT, False), (Theme.DARK, True)):
            with self.subTest(theme=theme), self.window_for("zh-CN", theme) as window:
                self.assertTrue(MONITOR_ICON.path(theme).endswith(".svg"))
                menu = window._tray_menu
                monitor_item = next(
                    menu.view.item(i) for i in range(menu.view.count())
                    if menu.view.item(i).text().strip() == "监控面板"
                )
                icon = monitor_item.icon()
                self.assertFalse(icon.isNull())
                img = icon.pixmap(QSize(16, 16)).toImage()
                inks = [img.pixelColor(x, y) for y in range(16) for x in range(16)
                        if img.pixelColor(x, y).alpha() > 120]
                self.assertTrue(inks, "Tray menu monitor icon rendered transparent")
                avg_luma = sum(c.lightness() for c in inks) / len(inks)
                if expect_light:
                    self.assertGreater(avg_luma, 200)
                else:
                    self.assertLess(avg_luma, 55)

    def test_theme_and_color_switches_show_busy_overlay_and_finish_cleanly(self):
        from PySide6.QtTest import QTest
        from qfluentwidgets.common.style_sheet import styleSheetManager

        with self.window_for("zh-CN", Theme.LIGHT) as window:
            window.switchTo(window.settingsView)
            self.settle()
            self.assertEqual(os.path.basename(window._app_icon_path), "app.ico")
            light_tray_img = window.tray_icon.icon().pixmap(16, 16).toImage()

            # Dark mode toggle shows BusyOverlay immediately, then applies theme and hides.
            window.settingsView.darkSwitch.setChecked(True)
            self.assertIsNotNone(window._busy_overlay)
            self.assertTrue(window._busy_overlay.isVisible())
            self.assertIn("正在切换主题", window._busy_overlay._label.text())

            for _ in range(120):
                QTest.qWait(50)
                self.app.processEvents()
                if not window._busy_overlay.isVisible():
                    break
            self.assertFalse(window._busy_overlay.isVisible())
            self.assertTrue(isDarkTheme())
            self.assertEqual(os.path.basename(window._app_icon_path), "app_logo_dark.png")
            self.assertNotEqual(window.tray_icon.icon().pixmap(16, 16).toImage(), light_tray_img)
            self.assertFalse(any(w.property("dirty-qss") for w, _ in list(styleSheetManager.items())))

            # Theme color switch shows BusyOverlay immediately, then applies color and hides.
            window.settingsView.colorPicker._apply("#E3008C")
            self.assertTrue(window._busy_overlay.isVisible())
            self.assertIn("正在应用主题颜色", window._busy_overlay._label.text())

            for _ in range(120):
                QTest.qWait(50)
                self.app.processEvents()
                if not window._busy_overlay.isVisible():
                    break
            self.assertFalse(window._busy_overlay.isVisible())
            self.assertEqual(qconfig.themeColor.value.name().upper(), "#E3008C")
            self.assertFalse(any(w.property("dirty-qss") for w, _ in list(styleSheetManager.items())))

    def test_settings_android_companion_card_above_author(self):
        from PySide6.QtCore import QUrl
        from app.ui.settings_view import ANDROID_APP_URL, AUTHOR_URL, DOCS_URL, WEBSITE_URL

        for language, expected_website, expected_docs, expected_title in (
            ("zh-CN", "官网", "文档", "安卓伴侣应用下载"),
            ("en-US", "Website", "Documentation", "Android Companion App Download"),
        ):
            with self.subTest(language=language), self.window_for(language, Theme.LIGHT) as window:
                window.switchTo(window.settingsView)
                self.settle()
                view = window.settingsView
                root_layout = view.view.layout()
                website_idx = root_layout.indexOf(view.websiteCard)
                docs_idx = root_layout.indexOf(view.docsCard)
                android_idx = root_layout.indexOf(view.androidAppCard)
                author_idx = root_layout.indexOf(view.authorCard)
                self.assertGreaterEqual(website_idx, 0)
                self.assertEqual(docs_idx, website_idx + 1)
                self.assertEqual(android_idx, docs_idx + 1)
                self.assertEqual(author_idx, android_idx + 1)

                website_texts = ui_texts(view.websiteCard)
                self.assertIn(expected_website, website_texts)
                self.assertTrue(any(WEBSITE_URL in text for text in website_texts))
                docs_texts = ui_texts(view.docsCard)
                self.assertIn(expected_docs, docs_texts)
                self.assertTrue(any(DOCS_URL in text for text in docs_texts))
                texts = ui_texts(view.androidAppCard)
                self.assertIn(expected_title, texts)
                self.assertTrue(any(ANDROID_APP_URL in text for text in texts))
                self.assertEqual((view.androidLeadIcon.width(), view.androidLeadIcon.height()), (20, 20))
                # Enlarged phone icon stays vertically centered on the same axis and keeps text column aligned.
                author_icon = view.authorCard.layout().itemAt(0).widget()
                self.assertAlmostEqual(
                    view.websiteLeadIcon.geometry().center().x(),
                    author_icon.geometry().center().x(),
                    delta=1,
                )
                self.assertEqual(
                    view.websiteUrlLabel.geometry().left(),
                    view.authorCard.layout().itemAt(1).geometry().left(),
                )
                self.assertAlmostEqual(
                    view.docsLeadIcon.geometry().center().x(),
                    author_icon.geometry().center().x(),
                    delta=1,
                )
                self.assertEqual(
                    view.docsUrlLabel.geometry().left(),
                    view.authorCard.layout().itemAt(1).geometry().left(),
                )
                self.assertAlmostEqual(
                    view.androidLeadIcon.geometry().center().x(),
                    author_icon.geometry().center().x(),
                    delta=1,
                )
                self.assertEqual(
                    view.androidRepoLabel.geometry().left(),
                    view.authorCard.layout().itemAt(1).geometry().left(),
                )

                with patch("app.ui.settings_view.QDesktopServices.openUrl") as open_url:
                    view.websiteCard.clicked.emit()
                    open_url.assert_called_once_with(QUrl(WEBSITE_URL))
                    open_url.reset_mock()
                    view.docsCard.clicked.emit()
                    open_url.assert_called_once_with(QUrl(DOCS_URL))
                    open_url.reset_mock()
                    view.androidAppCard.clicked.emit()
                    open_url.assert_called_once_with(QUrl(ANDROID_APP_URL))
                    open_url.reset_mock()
                    view.authorCard.clicked.emit()
                    open_url.assert_called_once_with(QUrl(AUTHOR_URL))

    def test_session_language_lock_prevents_mid_session_mixing(self):
        from app.ui.i18n import lock_session_language, unlock_session_language

        settings._data["language"] = "zh-CN"
        lock_session_language()
        try:
            self.assertEqual(current_lang(), "zh-CN")
            self.assertEqual(L("设置", "Settings"), "设置")
            settings._data["language"] = "en-US"
            self.assertEqual(current_lang(), "zh-CN")
            self.assertEqual(L("设置", "Settings"), "设置")
        finally:
            unlock_session_language()
        self.assertEqual(current_lang(), "en-US")
        self.assertEqual(L("设置", "Settings"), "Settings")

    def test_mobile_qr_error_keeps_dark_legible_text_in_dark_mode(self):
        with self.window_for("zh-CN", Theme.DARK) as window:
            mv = window.mobileView
            fake_mgr = SimpleNamespace(
                running=True,
                port=18765,
                last_error="",
                service=SimpleNamespace(
                    get_pairing_info=lambda preferred_ip="": {
                        "code": "ABCD-2345",
                        "expires_at": 9999999999,
                        "remaining_seconds": 300,
                        "hosts": [],
                        "port": 18765,
                        "qr_text": "bad-qr",
                    }
                ),
            )
            window._mobile_manager = fake_mgr
            with patch("app.ui.mobile_view.render_qr_qimage", side_effect=RuntimeError("boom")):
                mv.refresh_qr()
            self.assertEqual(mv.qrLabel.text(), "boom")
            self.assertIn("#C42B1C", mv.qrLabel.styleSheet())

    def test_settings_diagnostic_summary_and_open_dir_error_handling(self):
        with self.window_for("zh-CN", Theme.LIGHT) as window:
            view = window.settingsView
            summary = view._diagnostic_summary()
            self.assertIn("压测引擎：", summary)
            self.assertIn("中国大陆镜像：", summary)
            self.assertEqual(view._setting_display_name("launch_at_startup"), "开机自启动")
            with patch("os.startfile", side_effect=OSError("no shell"), create=True), \
                    patch("app.ui.settings_view.InfoBar.error") as err_bar:
                view._open_dir()
            err_bar.assert_called_once()
