import ast
import base64
import copy
import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("APPDATA", os.path.join(tempfile.gettempdir(), "FlowBench-korean-tests"))

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QFont, QFontDatabase, QImage, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QPlainTextEdit, QTextEdit, QWidget
from qfluentwidgets import ComboBox, SwitchButton, Theme, isDarkTheme, setTheme

import app.services.plugins as plugins_module
import app.ui.disclaimer as disclaimer_module
import app.ui.i18n as i18n
import app.ui.main_window as main_window_module
from app.services.settings import settings
from app.ui.agent_view import GenerateNodeDialog
from app.ui.disclaimer import AuthDialog, DisclaimerDialog
from app.ui.main_window import MainWindow
from app.ui.market_view import PublishDialog


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_PATH = ROOT / "marketplace" / "korean.py"
INDEX_PATH = ROOT / "marketplace" / "plugins-index.json"


def load_module():
    name = "flowbench_plugin_korean_test"
    spec = importlib.util.spec_from_file_location(name, PLUGIN_PATH)
    module = importlib.util.module_from_spec(spec)
    module.FlowBenchPlugin = plugins_module.FlowBenchPlugin
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def substitute(template, values):
    return re.sub(r"\{#(\d+)\}", lambda match: values[int(match.group(1))], template)


def settle(application):
    for _ in range(8):
        application.processEvents()
        application.sendPostedEvents(None, QEvent.DeferredDelete)


def f_string_shape(node):
    """An f-string as a pattern over the pack's templates."""
    parts = []
    for part in node.values:
        if isinstance(part, ast.Constant):
            parts.append(re.escape(part.value))
        else:
            parts.append(r"(?:\{#\d+\}|\W)+?")
    return re.compile("".join(parts))


class KoreanPluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.application = QApplication.instance() or QApplication([])
        if not QFontDatabase.families():
            font_directory = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
            for filename in ("segoeui.ttf", "segoeuib.ttf", "malgun.ttf", "malgunbd.ttf", "msyh.ttc"):
                if (font_directory / filename).is_file():
                    QFontDatabase.addApplicationFont(str(font_directory / filename))
            cls.application.setFont(QFont("Segoe UI", 9))

    def setUp(self):
        self.saved_settings = copy.deepcopy(settings._data)
        self.saved_dark = isDarkTheme()
        self.module = load_module()

    def tearDown(self):
        self.module.uninstall()
        settings._data.clear()
        settings._data.update(self.saved_settings)
        setTheme(Theme.DARK if self.saved_dark else Theme.LIGHT)
        settle(self.application)
        sys.modules.pop(self.module.__name__, None)

    def test_marketplace_index_entry_and_icon_are_valid(self):
        data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        entry = next((p for p in data["plugins"] if p.get("id") == "korean"), None)
        self.assertIsNotNone(entry)
        self.assertEqual(entry["file"], "korean.py")
        self.assertEqual(entry["category"], "ui")
        self.assertEqual(entry["name"], ["韩语语言包", "Korean Language Pack"])
        icon = entry.get("icon", "")
        self.assertTrue(icon.startswith("data:image/png;base64,"))
        raw = base64.b64decode(icon.split(",", 1)[1], validate=True)
        self.assertLessEqual(len(raw), 65536)
        img = QImage.fromData(raw)
        self.assertFalse(img.isNull())
        self.assertEqual((img.width(), img.height()), (240, 240))

    def test_every_resource_translates_and_preserves_dynamic_values(self):
        values = [f"VALUE{index}-https://example.com/Home?key=Settings" for index in range(10)]
        for language in ("zh-CN", "en-US"):
            settings._data["language"] = language
            self.module.install()
            for index, (korean, chinese, english) in enumerate(self.module._RESOURCES):
                with self.subTest(language=language, resource=index):
                    expected = substitute(korean, values)
                    if self.module._SLOT.search(chinese) and not re.search(r"\w", self.module._SLOT.sub("", chinese + english)):
                        expected = substitute(chinese if language == "zh-CN" else english, values)
                    self.assertEqual(i18n.L(substitute(chinese, values), substitute(english, values)), expected)
            self.module.uninstall()

    def test_all_host_translation_calls_have_resources(self):
        known = {source for korean, chinese, english in self.module._RESOURCES for source in (chinese, english)}
        templates = [source for source in known if self.module._SLOT.search(source)]
        missing = []
        for path in sorted((ROOT / "app").rglob("*.py")) + [ROOT / "main.py"]:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or getattr(node.func, "id", "") != "L" or len(node.args) != 2:
                    continue
                for argument in node.args:
                    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                        if argument.value not in known:
                            missing.append(f"{path.name}:{node.lineno}: {argument.value}")
                    elif isinstance(argument, ast.JoinedStr):
                        words = "".join(part.value for part in argument.values if isinstance(part, ast.Constant))
                        if all(isinstance(part, ast.Constant) for part in argument.values):
                            covered = words in known
                        elif not re.search(r"\w", words):
                            continue
                        else:
                            shape = f_string_shape(argument)
                            covered = any(shape.fullmatch(source) for source in templates)
                        if not covered:
                            missing.append(f"{path.name}:{node.lineno}: f-string {words!r}")
        self.assertEqual(missing, [])

    def test_unknown_strings_urls_and_non_strings_are_unchanged(self):
        for value in (None, 123, "", "https://Home.example/Settings?name=Plugins", r"C:\Home\Settings\Plugins.py", "사용자 메모"):
            with self.subTest(value=value):
                self.assertEqual(self.module.translate(value), value)
        self.assertEqual(self.module.translate("30 sec"), "30 초")
        self.assertEqual(self.module.translate("Settings\nStress Test\n"), "설정\n부하 테스트\n")

    def test_existing_widgets_translate_without_changing_inputs_or_emitting_signals(self):
        root = QWidget()
        original = "Settings https://example.com/Home"
        edits = [QLineEdit(root), QTextEdit(root), QPlainTextEdit(root)]
        for edit in edits:
            if isinstance(edit, QLineEdit):
                edit.setText(original)
            else:
                edit.setPlainText(original)
            edit.setPlaceholderText("Target address is missing")
        combo = ComboBox(root)
        combo.addItems(["sec", "min", "hour", "day"])
        combo.setCurrentIndex(1)
        signals = []
        combo.currentTextChanged.connect(signals.append)
        label = QLabel("Settings", root)
        switch = SwitchButton(root)
        self.module.install()
        self.assertEqual(label.text(), "설정")
        self.assertEqual(combo.currentIndex(), 1)
        self.assertEqual([combo.itemText(index) for index in range(4)], ["초", "분", "시간", "일"])
        self.assertEqual(signals, [])
        for edit in edits:
            value = edit.text() if isinstance(edit, QLineEdit) else edit.toPlainText()
            self.assertEqual(value, original)
            self.assertEqual(edit.placeholderText(), "대상 주소가 누락되었습니다")
        self.assertEqual(switch.getOffText(), "꺼짐")
        switch.setChecked(True)
        self.assertEqual(switch.getText(), "켜짐")
        switch.setChecked(False)
        self.assertEqual(switch.getText(), "꺼짐")
        self.module.uninstall()
        self.assertEqual(label.text(), "Settings")
        self.assertEqual(combo.itemText(1), "min")
        root.deleteLater()
        settle(self.application)

    def test_install_uninstall_is_repeatable_and_restores_imported_references(self):
        original_l = i18n.L
        original_text = plugins_module._i18n_text
        original_disclaimer = disclaimer_module._disclaimer_text
        for _ in range(3):
            self.module.install()
            self.module.install()
            self.assertEqual(main_window_module.L("设置", "Settings"), "설정")
            self.assertEqual(plugins_module.PluginContext.tr("压力测试", "Stress Test"), "부하 테스트")
            self.assertEqual(plugins_module._i18n_text(["韩语语言包", "Korean Language Pack"]), "한국어 언어 팩")
            self.assertEqual(disclaimer_module._disclaimer_text(), self.module._DISCLAIMER)
            self.module.uninstall()
            self.module.uninstall()
            self.assertIs(i18n.L, original_l)
            self.assertIs(main_window_module.L, original_l)
            self.assertIs(plugins_module._i18n_text, original_text)
            self.assertIs(disclaimer_module._disclaimer_text, original_disclaimer)

    def test_new_raw_widgets_are_translated_when_shown(self):
        self.module.install()
        widget = QLabel("Settings")
        widget.setAttribute(Qt.WA_DontShowOnScreen, True)
        widget.show()
        settle(self.application)
        self.assertEqual(widget.text(), "설정")
        widget.close()
        widget.deleteLater()
        settle(self.application)

    def test_other_language_packs_must_be_disabled_first(self):
        from types import SimpleNamespace

        for other in ("japanese", "russian", "zh_tw"):
            with self.subTest(other=other):
                record = SimpleNamespace(pid=other, plugin=object())
                with patch.object(plugins_module.plugin_manager, "records", return_value=[record]):
                    with self.assertRaisesRegex(RuntimeError, "Disable other language packs"):
                        self.module.Plugin().on_load(SimpleNamespace())
                self.assertFalse(self.module._patched)

    @contextmanager
    def window_for(self, language, theme):
        settings._data.update({"language": language, "theme": "dark" if theme == Theme.DARK else "light",
                               "animations_enabled": False, "minimize_to_tray": False, "stress_form": {},
                               "authorized": [], "plugins_disabled": [], "github_token": "", "github_login": "",
                               "agent_hub_url": "", "agent_hub_token": "", "auto_check_updates": False})
        setTheme(theme)
        with tempfile.TemporaryDirectory() as directory, patch("app.services.plugins.plugins_dir", return_value=directory), \
                patch("app.services.market.MarketClient.fetch_index"):
            manager = plugins_module.PluginManager()
            manager_patch = patch("app.services.plugins.plugin_manager", manager)
            market_patch = patch("app.ui.market_view.plugin_manager", manager)
            manager_patch.start()
            market_patch.start()
            window = MainWindow()
            window.tray_icon.hide()
            window.setAttribute(Qt.WA_DontShowOnScreen, True)
            window.show()
            window.market.marketPage._on_index([], False)
            try:
                ok, message = manager.import_from(str(PLUGIN_PATH))
                self.assertTrue(ok, message)
                record = manager.record("korean")
                self.assertIsNotNone(record.plugin, record.error)
                self.module = sys.modules["flowbench_plugin_korean"]
                settle(self.application)
                yield window, manager
            finally:
                manager.unload("korean")
                settle(self.application)
                window.tray_icon.hide()
                window.close()
                window.deleteLater()
                manager.deleteLater()
                settle(self.application)
                market_patch.stop()
                manager_patch.stop()

    def test_real_plugin_import_all_pages_dialogs_and_both_themes(self):
        for language in ("zh-CN", "en-US"):
            for theme in (Theme.LIGHT, Theme.DARK):
                with self.subTest(language=language, theme=theme), self.window_for(language, theme) as (window, manager):
                    expected = {"stress": "부하 테스트", "collab": "협업 테스트", "agentView": "서버 노드",
                                "monitor": "모니터", "market": "플러그인", "settingsView": "설정"}
                    for name, title in expected.items():
                        page = getattr(window, name)
                        window.switchTo(page)
                        settle(self.application)
                        self.assertIn(title, [label.text() for label in page.findChildren(QLabel)])
                        self.assertFalse(page.grab().isNull())
                        for label in page.findChildren(QLabel):
                            self.assertEqual(self.module.translate(label.text()), label.text())
                    self.assertIn("korean", window._plugin_pages)
                    self.assertEqual(window.stress.protoCombo.currentText(), "HTTP")
                    before_duration = window.stress.get_duration_seconds()
                    window.stress._refresh_plan()
                    self.assertEqual(window.stress.get_duration_seconds(), before_duration)
                    self.assertIn("초", window.stress.planDurationValue.text())
                    self.assertEqual(isDarkTheme(), theme == Theme.DARK)
                    color = window.stress.planTargetsValue.palette().color(QPalette.WindowText)
                    self.assertGreater(color.lightness(), 180) if theme == Theme.DARK else self.assertLess(color.lightness(), 100)
                    for factory, expected_title in (
                        (lambda: DisclaimerDialog(window), self.module.translate("免责声明与使用条款")),
                        (lambda: AuthDialog("127.0.0.1", window), self.module.translate("目标授权确认")),
                        (lambda: GenerateNodeDialog(window), self.module.translate("生成服务器节点")),
                        (lambda: PublishDialog(window), "플러그인 마켓에 게시"),
                    ):
                        dialog = factory()
                        self.assertIn(expected_title, [label.text() for label in dialog.findChildren(QLabel)])
                        if isinstance(dialog, (DisclaimerDialog, AuthDialog)):
                            self.assertFalse(dialog.yesButton.isEnabled())
                        if isinstance(dialog, DisclaimerDialog):
                            self.assertEqual(dialog.contentLabel.text(), self.module._DISCLAIMER)
                        dialog.close()
                        dialog.deleteLater()
                    self.assertTrue(manager.reload("korean"))
                    self.module = sys.modules["flowbench_plugin_korean"]
                    settle(self.application)
                    self.assertEqual(i18n.L("设置", "Settings"), "설정")


if __name__ == "__main__":
    unittest.main()
