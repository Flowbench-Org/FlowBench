"""Layout and lifetime checks for the UI polish pass (shortcuts, form alignment, leaks)."""
import copy
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("APPDATA", os.path.join(tempfile.gettempdir(), "FlowBench-ui-polish-tests"))

from PySide6.QtCore import QAbstractAnimation, QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import Theme, setTheme

from app.services.settings import settings
from app.ui.charts import HoverChart
from app.ui.main_window import MainWindow


class UiPolishTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.saved_settings = copy.deepcopy(settings._data)
        settings._data.update({
            "language": "zh-CN", "theme": "light", "theme_adaptive_icons": True,
            "animations_enabled": False, "minimize_to_tray": False,
            "auto_check_updates": False, "stress_form": {}, "authorized": [],
        })
        setTheme(Theme.LIGHT)
        self.market_patch = patch("app.services.market.MarketClient.fetch_index")
        self.market_patch.start()
        self.window = None

    def tearDown(self):
        if self.window is not None:
            self.window.tray_icon.hide()
            self.window.close()
            self.window.deleteLater()
        self.settle()
        self.market_patch.stop()
        settings._data.clear()
        settings._data.update(self.saved_settings)

    def settle(self, cycles=8):
        for _ in range(cycles):
            self.app.processEvents()
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def wait(self, ms):
        from PySide6.QtTest import QTest
        QTest.qWait(ms)
        self.settle()

    def make_window(self, animations=False):
        settings._data["animations_enabled"] = animations
        window = MainWindow()
        window.tray_icon.hide()
        window.setAttribute(Qt.WA_DontShowOnScreen, True)
        window.resize(1360, 860)
        window.show()
        window.market.marketPage._on_index([], False)
        self.settle()
        self.window = window
        return window

    def pages(self, window):
        return [window.dashboard, window.stress, window.collab, window.agentView,
                window.monitor, window.market, window.settingsView]

    def test_page_reveal_animations_are_freed(self):
        from app.ui.page_transition import TOTAL_DURATION_MS, Win11StackedWidget, detect_header_cut_y

        window = self.make_window(animations=True)
        self.assertIsInstance(window.stackedWidget.view, Win11StackedWidget)

        def animations():
            return len(window.findChildren(QAbstractAnimation))

        counts = []
        for _round in range(3):
            for page in self.pages(window):
                window.switchTo(page)
                self.wait(TOTAL_DURATION_MS + 120)
            counts.append(animations())
        # Single reusable QVariantAnimation: zero leaked animations across switches.
        self.assertEqual(counts[2] - counts[0], 0, counts)
        self.assertEqual(window._control_reveals, [])
        self.assertEqual([w for w in window.settingsView.findChildren(QWidget)
                          if w.graphicsEffect() is not None
                          and type(w.graphicsEffect()).__name__ == "QGraphicsOpacityEffect"], [])

        # Built-in pages expose a stationary top header cut below the page title.
        for page in self.pages(window):
            window.stackedWidget.view.setCurrentWidget(page, duration=0)
            self.settle()
            cut_y = detect_header_cut_y(page)
            self.assertGreaterEqual(cut_y, 24, page.objectName())
            self.assertLessEqual(cut_y, 92, page.objectName())

    def test_win11_page_transition_phases_interruption_and_toggle(self):
        from app.ui.page_transition import OUT_DURATION_MS, TOTAL_DURATION_MS

        window = self.make_window(animations=True)
        view = window.stackedWidget.view
        panel = window.navigationInterface.panel
        self.assertTrue(panel.isIndicatorAnimationEnabled())

        # Start transition Dashboard -> Settings: stack switches immediately and
        # overlay renders both fade-out and slide-in phases cleanly in light & dark.
        for theme in (Theme.LIGHT, Theme.DARK):
            setTheme(theme)
            self.settle()
            view.setCurrentWidget(window.dashboard, duration=0)
            self.settle()
            finished = []
            view.aniFinished.connect(lambda: finished.append(True))

            window.switchTo(window.settingsView)
            self.assertIs(window.stackedWidget.currentWidget(), window.settingsView)
            self.assertTrue(view._overlay.isVisible())
            self.assertEqual(view._ani.state(), QAbstractAnimation.State.Running)
            self.assertEqual(view._ani.duration(), TOTAL_DURATION_MS)

            # Sample Phase 1 (fade-out) and Phase 2 (upward slide-in) frames.
            view._ani.pause()
            view._overlay.set_elapsed(OUT_DURATION_MS * 0.5)
            phase1_img = view._overlay.grab().toImage()
            view._overlay.set_elapsed(OUT_DURATION_MS + 40.0)
            phase2_img = view._overlay.grab().toImage()
            self.assertFalse(phase1_img.isNull())
            self.assertFalse(phase2_img.isNull())
            self.assertNotEqual(phase1_img, phase2_img)
            view._ani.resume()

            # Rapid mid-transition switch interrupts cleanly without stale overlay.
            window.switchTo(window.stress)
            self.assertIs(window.stackedWidget.currentWidget(), window.stress)
            self.assertTrue(view._overlay.isVisible())
            self.wait(TOTAL_DURATION_MS + 120)
            self.assertFalse(view._overlay.isVisible())
            self.assertTrue(finished)
            try:
                view.aniFinished.disconnect()
            except (RuntimeError, TypeError):
                pass

        # Disabling page animations immediately stops overlay & sidebar indicator ani.
        window.set_page_animations_enabled(False)
        self.assertFalse(panel.isIndicatorAnimationEnabled())
        window.switchTo(window.monitor)
        self.assertFalse(view._overlay.isVisible())
        self.assertIs(window.stackedWidget.currentWidget(), window.monitor)

    def test_navigation_return_button_navigates_back_through_history(self):
        from app.ui.page_transition import TOTAL_DURATION_MS

        window = self.make_window(animations=True)
        panel = window.navigationInterface.panel
        back_btn = panel.returnButton
        self.assertTrue(back_btn.isVisible())
        self.assertIs(window.stackedWidget.currentWidget(), window.dashboard)

        # Navigate Dashboard -> Stress -> Monitor, then click the Back arrow twice.
        window.switchTo(window.stress)
        self.wait(TOTAL_DURATION_MS + 100)
        self.assertIs(window.stackedWidget.currentWidget(), window.stress)
        self.assertTrue(back_btn.isEnabled())

        window.switchTo(window.monitor)
        self.wait(TOTAL_DURATION_MS + 100)
        self.assertIs(window.stackedWidget.currentWidget(), window.monitor)
        self.assertTrue(back_btn.isEnabled())

        back_btn.click()
        self.assertIs(window.stackedWidget.currentWidget(), window.stress)
        self.assertEqual(window.stackedWidget.view._ani.duration(), TOTAL_DURATION_MS)
        self.wait(TOTAL_DURATION_MS + 100)
        self.assertFalse(window.stackedWidget.view._overlay.isVisible())
        self.assertEqual(panel._currentRouteKey, window.stress.objectName())

        # Also works immediately with page animations turned off.
        window.set_page_animations_enabled(False)
        back_btn.click()
        self.settle()
        self.assertIs(window.stackedWidget.currentWidget(), window.dashboard)
        self.assertEqual(panel._currentRouteKey, window.dashboard.objectName())
        self.assertFalse(window.stackedWidget.view._overlay.isVisible())

    def test_navigation_menu_button_press_release_animation(self):
        from PySide6.QtTest import QTest
        from app.ui.icons import MenuButtonAnimator

        window = self.make_window(animations=True)
        menu = window.navigationInterface.panel.menuButton
        anim = window._menu_btn_animator
        self.assertIsInstance(anim, MenuButtonAnimator)
        self.assertAlmostEqual(anim.bar_scale, 1.0, places=2)

        def ink_span(img: QImage) -> int:
            xs = [
                x for y in range(img.height()) for x in range(img.width())
                if img.pixelColor(x, y).lightness() < 120
            ]
            return (max(xs) - min(xs) + 1) if xs else 0

        rest_img = menu.grab().toImage()
        rest_span = ink_span(rest_img)
        self.assertGreaterEqual(rest_span, 14)

        # Press and hold: the three horizontal bars squeeze smoothly inward.
        center = menu.rect().center()
        QTest.mousePress(menu, Qt.LeftButton, Qt.NoModifier, center)
        self.wait(anim.PRESS_DURATION_MS + 60)
        self.assertAlmostEqual(anim.bar_scale, anim.PRESSED_SCALE, delta=0.03)
        pressed_span = ink_span(menu.grab().toImage())
        self.assertLess(pressed_span, rest_span - 4)

        # Release: the bars expand smoothly back to full width.
        QTest.mouseRelease(menu, Qt.LeftButton, Qt.NoModifier, center)
        self.wait(anim.RELEASE_DURATION_MS + 80)
        self.assertAlmostEqual(anim.bar_scale, 1.0, delta=0.02)
        self.assertEqual(ink_span(menu.grab().toImage()), rest_span)

        # Quick tap: still completes the squeeze and rebounds cleanly to 1.0.
        QTest.mousePress(menu, Qt.LeftButton, Qt.NoModifier, center)
        self.wait(25)
        QTest.mouseRelease(menu, Qt.LeftButton, Qt.NoModifier, center)
        self.wait(anim.PRESS_DURATION_MS + anim.RELEASE_DURATION_MS + 100)
        self.assertAlmostEqual(anim.bar_scale, 1.0, delta=0.02)

        # With page animations disabled, pressing does not animate or shrink the bars.
        window.set_page_animations_enabled(False)
        QTest.mousePress(menu, Qt.LeftButton, Qt.NoModifier, center)
        self.wait(60)
        self.assertAlmostEqual(anim.bar_scale, 1.0, places=3)
        QTest.mouseRelease(menu, Qt.LeftButton, Qt.NoModifier, center)
        self.settle()
        self.assertAlmostEqual(anim.bar_scale, 1.0, places=3)

    def test_win11_transition_matches_surface_color_and_never_blanks(self):
        from app.ui.page_transition import (
            IN_START_MS,
            OUT_DURATION_MS,
            TOTAL_DURATION_MS,
            _surface_bg_color,
        )

        window = self.make_window(animations=True)
        view = window.stackedWidget.view
        self.assertLess(IN_START_MS, OUT_DURATION_MS)

        for theme in (Theme.DARK, Theme.LIGHT):
            setTheme(theme)
            # Allow FluentWindow.backgroundColorAni (150 ms) to finish settling.
            self.wait(220)

            # 1. Surface color must match StackedWidget's elevated QSS canvas,
            #    not the darker/cooler outer FluentWindow background.
            surf = _surface_bg_color(view)
            outer = window._normalBackgroundColor()
            self.assertNotEqual(surf.getRgb()[:3], outer.getRgb()[:3])

            cur = view.currentWidget()
            cur.hide()
            self.settle(2)
            empty_sw = window.grab().toImage()
            cur.show()
            self.settle(2)
            vpos = view.mapTo(window, QPoint(0, 0))
            real_surf = empty_sw.pixelColor(vpos.x() + 50, vpos.y() + 50)
            for c_a, c_b in zip(surf.getRgb()[:3], real_surf.getRgb()[:3]):
                self.assertLessEqual(abs(c_a - c_b), 1, (theme, surf.getRgb(), real_surf.getRgb()))

            # 2. Switching Settings -> Market (plain QWidget page) must never flash
            #    the default light palette background in Dark mode.
            view.setCurrentWidget(window.settingsView, duration=0)
            self.settle()
            window.switchTo(window.market)
            view._ani.pause()
            view._overlay.set_elapsed(float(TOTAL_DURATION_MS))
            market_end = view._overlay.grab().toImage().convertToFormat(QImage.Format_ARGB32)
            for sample_pt in ((market_end.width() - 12, 12), (market_end.width() // 2, market_end.height() - 40)):
                px = market_end.pixelColor(*sample_pt)
                for c_a, c_b in zip(px.getRgb()[:3], surf.getRgb()[:3]):
                    self.assertLessEqual(abs(c_a - c_b), 2, (theme, sample_pt, px.getRgb(), surf.getRgb()))
            view._stopAnimation()
            self.settle()

            # 3. Switching Settings -> Collab must keep the surface background
            #    invariant and never blink to an empty canvas at any timestamp.
            view.setCurrentWidget(window.settingsView, duration=0)
            self.settle()
            window.switchTo(window.collab)
            view._ani.pause()
            for ts in (0, 30, IN_START_MS, (IN_START_MS + OUT_DURATION_MS) // 2, OUT_DURATION_MS, 130, TOTAL_DURATION_MS):
                view._overlay.set_elapsed(float(ts))
                frame = view._overlay.grab().toImage().convertToFormat(QImage.Format_ARGB32)
                bg_sample = frame.pixelColor(frame.width() - 12, 12)
                for c_a, c_b in zip(bg_sample.getRgb()[:3], surf.getRgb()[:3]):
                    self.assertLessEqual(abs(c_a - c_b), 1, (theme, ts, bg_sample.getRgb(), surf.getRgb()))
                non_bg = 0
                for y in range(90, frame.height() - 10, 12):
                    for x in range(24, frame.width() - 24, 12):
                        px = frame.pixelColor(x, y)
                        if max(abs(px.red() - surf.red()),
                               abs(px.green() - surf.green()),
                               abs(px.blue() - surf.blue())) > 4:
                            non_bg += 1
                self.assertGreater(non_bg, 20, f"Blank frame at theme={theme} t={ts}ms")
            view._stopAnimation()
            self.settle()

    def test_page_shortcuts_follow_sidebar_order(self):
        window = self.make_window()
        expected = {
            "Ctrl+1": window.dashboard, "Ctrl+2": window.stress,
            "Ctrl+3": window.collab, "Ctrl+4": window.agentView,
            "Ctrl+5": window.monitor, "Ctrl+6": window.mobileView,
            "Ctrl+7": window.market, "Ctrl+,": window.settingsView,
        }
        shortcuts = {s.key().toString(): s for s in window._page_shortcuts}
        self.assertEqual(set(shortcuts), set(expected))
        for key, page in expected.items():
            with self.subTest(key=key):
                window.switchTo(window.dashboard if page is not window.dashboard else window.stress)
                self.settle()
                shortcuts[key].activated.emit()
                self.settle()
                self.assertIs(window.stackedWidget.currentWidget(), page)

    def test_stress_form_controls_share_one_height(self):
        stress = self.make_window().stress
        self.assertEqual(stress.protoCombo.height(), stress.portSpin.height())
        self.assertEqual(stress.durUnitCombo.height(), stress.durSpin.height())
        # Labels above the port and protocol boxes start on the same line.
        port_top = stress.portSpin.mapTo(stress, QPoint(0, 0)).y()
        proto_top = stress.protoCombo.mapTo(stress, QPoint(0, 0)).y()
        self.assertEqual(port_top, proto_top)

    def test_last_error_is_red_only_when_there_is_an_error(self):
        stress = self.make_window().stress

        def color():
            self.settle()
            stress.errLabel.ensurePolished()
            return stress.errLabel.palette().color(QPalette.WindowText)

        idle = color()
        self.assertLess(abs(idle.red() - idle.green()), 40, idle.name())
        stress._set_last_error("timeout")
        self.assertIn("timeout", stress.errLabel.text())
        failed = color()
        self.assertGreater(failed.red(), 150, failed.name())
        self.assertLess(failed.green(), 100, failed.name())
        stress._set_last_error("")
        self.assertLess(abs(color().red() - color().green()), 40)

    def test_settings_number_boxes_line_up(self):
        view = self.make_window().settingsView
        spins = (view.threadSpin, view.timeoutSpin, view.rateSpin,
                 view.durationSpin, view.packetSizeSpin)
        self.assertEqual(len({spin.width() for spin in spins}), 1)
        rights = {spin.mapTo(view, QPoint(spin.width(), 0)).x() for spin in spins}
        self.assertEqual(len(rights), 1)

        # Also stays aligned when the Default test parameters card is expanded.
        view.defaultsExpandCard.setExpand(True)
        self.settle()
        self.assertTrue(view.defaultsExpandCard.isExpand)
        self.assertGreater(view.defaultsExpandCard.height(), view.defaultsExpandCard.card.height())
        expanded_rights = {spin.mapTo(view, QPoint(spin.width(), 0)).x() for spin in spins}
        self.assertEqual(len(expanded_rights), 1)
        view.defaultsExpandCard.setExpand(False)
        self.settle()
        self.assertEqual(view.defaultsExpandCard.height(), view.defaultsExpandCard.card.height())

    def test_settings_expandable_cards_toggle_cleanly(self):
        view = self.make_window().settingsView
        cards = (
            view.windowExpandCard,
            view.updateExpandCard,
            view.defaultsExpandCard,
            view.mcpExpandCard,
            view.dataExpandCard,
        )
        for card in cards:
            self.assertFalse(card.isExpand)
            collapsed_h = card.card.height()
            card.setExpand(True)
            self.settle()
            self.assertTrue(card.isExpand)
            self.assertGreater(card.height(), collapsed_h)
            card.setExpand(False)
            self.settle()
            self.assertFalse(card.isExpand)
            self.assertEqual(card.height(), collapsed_h)

    def test_settings_expandable_cards_animate_smoothly(self):
        from PySide6.QtCore import QEvent, QObject

        window = self.make_window(animations=True)
        window.switchTo(window.settingsView)
        self.wait(1500)
        sv = window.settingsView
        sv.updateExpandCard.setExpand(True)
        self.wait(420)
        card = sv.defaultsExpandCard
        root_lay = sv.view.layout()
        idx_card = root_lay.indexOf(card)
        engine_card = root_lay.itemAt(idx_card - 1).widget()
        section_lbl = root_lay.itemAt(idx_card - 3).widget()
        base_positions = (section_lbl.y(), engine_card.y(), card.y())

        bad_frames = []

        class _LayoutSpy(QObject):
            def eventFilter(self, _obj, ev):
                if ev.type() in (QEvent.Move, QEvent.Paint):
                    cur = (section_lbl.y(), engine_card.y(), card.y())
                    if cur != base_positions:
                        bad_frames.append((ev.type().name, cur))
                return False

        spy = _LayoutSpy()
        for w in (sv.view, card, section_lbl, engine_card):
            w.installEventFilter(spy)

        collapsed_h = card.card.height()
        expand_heights = []
        card._heightAni.valueChanged.connect(lambda _v: expand_heights.append(card.height()))

        card.setExpand(True)
        self.wait(420)
        expanded_h = card.height()
        self.assertTrue(card.isExpand)
        self.assertGreater(expanded_h, collapsed_h)
        mid_expand = [h for h in expand_heights if collapsed_h < h < expanded_h]
        self.assertTrue(mid_expand, f"Expected intermediate expand frames, got {expand_heights}")
        self.assertIsNone(card.view.graphicsEffect())
        self.assertAlmostEqual(card.card.expandButton.getAngle(), 180.0, delta=1.0)

        collapse_heights = []
        card._heightAni.valueChanged.disconnect()
        card._heightAni.valueChanged.connect(lambda _v: collapse_heights.append(card.height()))
        card.setExpand(False)
        self.wait(420)
        self.assertFalse(card.isExpand)
        self.assertEqual(card.height(), collapsed_h)
        mid_collapse = [h for h in collapse_heights if collapsed_h < h < expanded_h]
        self.assertTrue(mid_collapse, f"Expected intermediate collapse frames, got {collapse_heights}")
        self.assertIsNone(card.view.graphicsEffect())
        self.assertAlmostEqual(card.card.expandButton.getAngle(), 0.0, delta=1.0)
        self.assertEqual(bad_frames, [], f"Above cards twitched during animation: {bad_frames[:10]}")

    def test_theme_changed_after_settings_or_overlay_deletion_does_not_crash(self):
        from app.ui.busy_overlay import BusyOverlay
        from app.ui.settings_view import SettingsView

        sv = SettingsView()
        overlay = BusyOverlay()
        sv.deleteLater()
        overlay.deleteLater()
        self.settle()
        # Triggering global themeChanged after deletion must not raise RuntimeError.
        setTheme(Theme.DARK)
        self.settle()
        setTheme(Theme.LIGHT)
        self.settle()

    def test_title_bar_logo_follows_theme_dpi_and_fallback(self):
        from app.ui import main_window

        window = self.make_window()
        tb = window.titleBar
        icon_label = tb.iconLabel
        title_label = tb.titleLabel

        # Light theme loads app_logo.png cleanly to the left of "FlowBench".
        self.assertTrue(os.path.basename(window._title_logo_path) == "app_logo.png")
        light_pm = icon_label.pixmap()
        self.assertFalse(light_pm.isNull())
        self.assertFalse(window.windowIcon().isNull())
        self.assertTrue(icon_label.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertTrue(tb.canDrag(icon_label.geometry().center()))
        light_icon_geom = icon_label.geometry()
        light_title_geom = title_label.geometry()
        self.assertLess(light_icon_geom.right(), light_title_geom.left())

        # Switching to Dark theme swaps to app_logo_dark.png without shifting layout.
        setTheme(Theme.DARK)
        self.settle()
        self.assertTrue(os.path.basename(window._title_logo_path) == "app_logo_dark.png")
        dark_pm = icon_label.pixmap()
        self.assertFalse(dark_pm.isNull())
        self.assertNotEqual(light_pm.toImage(), dark_pm.toImage())
        self.assertEqual(icon_label.geometry(), light_icon_geom)
        self.assertEqual(title_label.geometry().left(), light_title_geom.left())

        # Switching back to Light restores app_logo.png.
        setTheme(Theme.LIGHT)
        self.settle()
        self.assertTrue(os.path.basename(window._title_logo_path) == "app_logo.png")

        # HiDPI rendering scales physical pixels while preserving logical size.
        pm_1x, size_1x, _ = main_window._load_title_bar_logo_pixmap(dark=True, dpr=1.0)
        pm_2x, size_2x, _ = main_window._load_title_bar_logo_pixmap(dark=True, dpr=2.0)
        self.assertEqual(size_1x, size_2x)
        self.assertAlmostEqual(pm_2x.devicePixelRatio(), 2.0, places=2)
        self.assertGreater(pm_2x.height(), pm_1x.height())

        # Missing PNGs fall back gracefully to app.ico.
        real_isfile = os.path.isfile
        with patch("app.ui.main_window.os.path.isfile",
                   side_effect=lambda p: False if str(p).endswith(".png") else real_isfile(p)):
            fallback_pm, _, fallback_path = main_window._load_title_bar_logo_pixmap(dark=True, dpr=1.0)
            self.assertTrue(fallback_path.endswith("app.ico"))
            self.assertFalse(fallback_pm.isNull())

        # Deleting MainWindow and switching theme afterwards must not crash.
        window.tray_icon.hide()
        window.close()
        window.deleteLater()
        self.window = None
        self.settle()
        setTheme(Theme.DARK)
        self.settle()
        setTheme(Theme.LIGHT)
        self.settle()

    def test_taskbar_and_tray_icons_follow_theme_and_fallback(self):
        from PySide6.QtGui import QColor, QIcon
        from app.ui import main_window

        window = self.make_window()

        # Light theme keeps the original app.ico for taskbar, app, and tray icons.
        self.assertEqual(os.path.basename(window._app_icon_path), "app.ico")
        light_win_32 = window.windowIcon().pixmap(32, 32).toImage()
        light_app_32 = self.app.windowIcon().pixmap(32, 32).toImage()
        light_tray_16 = window.tray_icon.icon().pixmap(16, 16).toImage()
        self.assertFalse(light_win_32.isNull())
        self.assertEqual(light_win_32, light_app_32)
        self.assertFalse(light_tray_16.isNull())
        self.assertEqual(light_win_32, QIcon(main_window._get_icon_path()).pixmap(32, 32).toImage())
        title_geom_before = window.titleBar.iconLabel.geometry()

        # Switching to Dark theme updates taskbar, app, and tray icons to app_logo_dark.png.
        setTheme(Theme.DARK)
        self.settle()
        self.assertEqual(os.path.basename(window._app_icon_path), "app_logo_dark.png")
        dark_win_icon = window.windowIcon()
        dark_tray_icon = window.tray_icon.icon()
        dark_sizes = {(s.width(), s.height()) for s in dark_win_icon.availableSizes()}
        for expected in (16, 20, 24, 32, 48, 64, 128, 256):
            self.assertIn((expected, expected), dark_sizes)
        dark_win_32 = dark_win_icon.pixmap(32, 32).toImage()
        dark_app_32 = self.app.windowIcon().pixmap(32, 32).toImage()
        dark_tray_16 = dark_tray_icon.pixmap(16, 16).toImage()
        self.assertEqual(dark_win_32, dark_app_32)
        self.assertNotEqual(dark_win_32, light_win_32)
        self.assertNotEqual(dark_tray_16, light_tray_16)
        self.assertEqual(window.titleBar.iconLabel.geometry(), title_geom_before)

        # Switching back to Light restores the original app.ico everywhere.
        setTheme(Theme.LIGHT)
        self.settle()
        self.assertEqual(os.path.basename(window._app_icon_path), "app.ico")
        self.assertEqual(window.windowIcon().pixmap(32, 32).toImage(), light_win_32)
        self.assertEqual(self.app.windowIcon().pixmap(32, 32).toImage(), light_win_32)
        self.assertEqual(window.tray_icon.icon().pixmap(16, 16).toImage(), light_tray_16)

        # Launching directly in Dark theme sets dark taskbar and tray icons immediately.
        window.tray_icon.hide()
        window.close()
        window.deleteLater()
        self.window = None
        self.settle()

        setTheme(Theme.DARK)
        self.settle()
        dark_window = self.make_window()
        self.assertEqual(os.path.basename(dark_window._app_icon_path), "app_logo_dark.png")
        self.assertEqual(dark_window.windowIcon().pixmap(32, 32).toImage(), dark_win_32)
        self.assertEqual(dark_window.tray_icon.icon().pixmap(16, 16).toImage(), dark_tray_16)

        # Missing assets fall back cleanly without returning a null icon.
        real_isfile = os.path.isfile
        with patch("app.ui.main_window.os.path.isfile",
                   side_effect=lambda p: False if os.path.basename(str(p)) == "app_logo_dark.png" else real_isfile(p)):
            fb_dark_icon, fb_dark_path = main_window._load_app_icon(dark=True)
            self.assertEqual(os.path.basename(fb_dark_path), "app.ico")
            self.assertFalse(fb_dark_icon.isNull())

        with patch("app.ui.main_window.os.path.isfile",
                   side_effect=lambda p: False if os.path.basename(str(p)) == "app.ico" else real_isfile(p)):
            fb_light_icon, fb_light_path = main_window._load_app_icon(dark=False)
            self.assertEqual(os.path.basename(fb_light_path), "app_logo.png")
            self.assertFalse(fb_light_icon.isNull())

        # Non-square PNGs are centered into strictly square icon frames.
        with tempfile.TemporaryDirectory() as tmpdir:
            wide_path = os.path.join(tmpdir, "wide_logo.png")
            wide_img = QImage(120, 60, QImage.Format_ARGB32)
            wide_img.fill(QColor(0, 120, 212, 255))
            self.assertTrue(wide_img.save(wide_path))
            frames = main_window._render_app_icon_images(wide_path, sizes=(16, 32))
            self.assertEqual([(f.width(), f.height()) for f in frames], [(16, 16), (32, 32)])
            self.assertEqual(frames[1].pixelColor(16, 0).alpha(), 0)
            self.assertGreater(frames[1].pixelColor(16, 16).alpha(), 200)

        # Deleting MainWindow and switching theme afterwards must not crash.
        dark_window.tray_icon.hide()
        dark_window.close()
        dark_window.deleteLater()
        self.window = None
        self.settle()
        setTheme(Theme.LIGHT)
        self.settle()
        setTheme(Theme.DARK)
        self.settle()
        setTheme(Theme.LIGHT)
        self.settle()

    def test_windows_taskbar_ico_cache_and_shell_sync_hooks(self):
        import struct
        from PySide6.QtGui import QIcon
        from app.ui import main_window, taskbar_icon

        dark_png = main_window._resource_path("app_logo_dark.png")
        frames = main_window._render_app_icon_images(dark_png)
        self.assertTrue(frames)

        with tempfile.TemporaryDirectory() as cache_dir:
            # Pre-seed a stale cached file with an older digest to verify cleanup.
            stale = os.path.join(cache_dir, "app_logo_dark_0000000000.ico")
            with open(stale, "wb") as f:
                f.write(b"stale")

            ico_path = taskbar_icon.ensure_cached_ico(dark_png, frames, cache_dir=cache_dir)
            self.assertTrue(os.path.isfile(ico_path))
            self.assertTrue(ico_path.endswith(".ico"))
            self.assertFalse(os.path.exists(stale))

            # Verify valid ICO container header and Qt readability across sizes.
            with open(ico_path, "rb") as f:
                raw = f.read()
            reserved, itype, count = struct.unpack_from("<HHH", raw, 0)
            self.assertEqual((reserved, itype), (0, 1))
            self.assertEqual(count, len(frames))

            loaded = QIcon(ico_path)
            self.assertFalse(loaded.isNull())
            avail = {(s.width(), s.height()) for s in loaded.availableSizes()}
            for sz in (16, 20, 24, 32, 48, 64, 128, 256):
                self.assertIn((sz, sz), avail)

            # Second call reuses the exact cached file without rewriting.
            mtime_before = os.path.getmtime(ico_path)
            ico_path_2 = taskbar_icon.ensure_cached_ico(dark_png, frames, cache_dir=cache_dir)
            self.assertEqual(ico_path_2, ico_path)
            self.assertEqual(os.path.getmtime(ico_path_2), mtime_before)

        # Verify MainWindow calls PropertyStore sync before WM_SETICON and
        # refreshes the live taskbar tab when visible theme toggles occur.
        applied = []
        refreshed = []
        cleared = []

        def fake_apply(hwnd, *, dark, ico_path="", relaunch_command="", display_name="FlowBench"):
            applied.append((hwnd, dark, os.path.basename(ico_path), display_name, bool(relaunch_command)))
            return True

        with (
            patch("app.ui.main_window.apply_window_taskbar_properties", side_effect=fake_apply),
            patch("app.ui.main_window.refresh_window_taskbar_button",
                  side_effect=lambda hwnd, *, active=False: refreshed.append((hwnd, active)) or True),
            patch("app.ui.main_window.clear_window_taskbar_properties",
                  side_effect=lambda hwnd: cleared.append(hwnd) or True),
            patch.object(MainWindow, "_can_sync_windows_taskbar", return_value=True),
            patch.object(MainWindow, "_native_hwnd", return_value=0x12345),
        ):
            window = self.make_window()
            self.assertTrue(applied)
            self.assertEqual(applied[-1][:3], (0x12345, False, "app.ico"))
            self.assertEqual(refreshed, [])

            setTheme(Theme.DARK)
            self.settle()
            self.assertEqual(applied[-1][0], 0x12345)
            self.assertEqual(applied[-1][1], True)
            self.assertTrue(applied[-1][2].startswith("app_logo_dark_"))
            self.assertTrue(applied[-1][2].endswith(".ico"))
            self.assertEqual(len(refreshed), 1)
            self.assertEqual(refreshed[-1][0], 0x12345)

            setTheme(Theme.LIGHT)
            self.settle()
            self.assertEqual(applied[-1][:3], (0x12345, False, "app.ico"))
            self.assertEqual(len(refreshed), 2)

            window.tray_icon.hide()
            window.close()
            self.assertEqual(cleared, [0x12345])
            window.deleteLater()
            self.window = None
            self.settle()

    def test_theme_adaptive_icons_setting_controls_taskbar_and_tray_icons(self):
        from app.services.settings import AppSettings

        self.assertIn("theme_adaptive_icons", AppSettings.SAFE_BACKUP_KEYS)
        self.assertTrue(AppSettings.DEFAULTS["theme_adaptive_icons"])
        self.assertEqual(
            AppSettings._sanitize_loaded_data({"theme_adaptive_icons": "invalid"})["theme_adaptive_icons"],
            True,
        )

        applied = []
        refreshed = []

        def fake_apply(hwnd, *, dark, ico_path="", relaunch_command="", display_name="FlowBench"):
            applied.append((hwnd, dark, os.path.basename(ico_path)))
            return True

        settings._data["theme_adaptive_icons"] = True
        with (
            patch("app.ui.main_window.apply_window_taskbar_properties", side_effect=fake_apply),
            patch("app.ui.main_window.refresh_window_taskbar_button",
                  side_effect=lambda hwnd, *, active=False: refreshed.append(hwnd) or True),
            patch("app.ui.main_window.clear_window_taskbar_properties", return_value=True),
            patch.object(MainWindow, "_can_sync_windows_taskbar", return_value=True),
            patch.object(MainWindow, "_native_hwnd", return_value=0x23456),
            patch.object(settings, "save", return_value=True),
        ):
            window = self.make_window()
            sv = window.settingsView
            self.assertTrue(sv.adaptiveIconSwitch.isChecked())
            light_32 = window.windowIcon().pixmap(32, 32).toImage()
            light_tray = window.tray_icon.icon().pixmap(16, 16).toImage()

            # Dark mode with adaptive icons ON: taskbar & tray switch to dark logo.
            setTheme(Theme.DARK)
            self.settle()
            self.assertEqual(os.path.basename(window._app_icon_path), "app_logo_dark.png")
            self.assertEqual(os.path.basename(window._title_logo_path), "app_logo_dark.png")
            dark_32 = window.windowIcon().pixmap(32, 32).toImage()
            dark_tray = window.tray_icon.icon().pixmap(16, 16).toImage()
            self.assertNotEqual(dark_32, light_32)
            self.assertNotEqual(dark_tray, light_tray)
            self.assertEqual(applied[-1][:2], (0x23456, True))
            self.assertEqual(len(refreshed), 1)

            # Turning the setting OFF while in dark mode immediately restores light taskbar & tray icons,
            # while keeping the in-window title bar logo matched to dark mode.
            sv.adaptiveIconSwitch.setChecked(False)
            self.settle()
            self.assertFalse(settings.theme_adaptive_icons)
            self.assertEqual(os.path.basename(window._app_icon_path), "app.ico")
            self.assertEqual(os.path.basename(window._title_logo_path), "app_logo_dark.png")
            self.assertEqual(window.windowIcon().pixmap(32, 32).toImage(), light_32)
            self.assertEqual(self.app.windowIcon().pixmap(32, 32).toImage(), light_32)
            self.assertEqual(window.tray_icon.icon().pixmap(16, 16).toImage(), light_tray)
            self.assertEqual(applied[-1], (0x23456, False, "app.ico"))
            self.assertEqual(len(refreshed), 2)

            # Switching light <-> dark with adaptive icons OFF keeps app.ico and avoids taskbar churn.
            setTheme(Theme.LIGHT)
            self.settle()
            setTheme(Theme.DARK)
            self.settle()
            self.assertEqual(os.path.basename(window._app_icon_path), "app.ico")
            self.assertEqual(window.windowIcon().pixmap(32, 32).toImage(), light_32)
            self.assertEqual(window.tray_icon.icon().pixmap(16, 16).toImage(), light_tray)
            self.assertEqual(len(refreshed), 2)

            # Turning it back ON in dark mode immediately restores dark taskbar & tray icons.
            sv.adaptiveIconSwitch.setChecked(True)
            self.settle()
            self.assertTrue(settings.theme_adaptive_icons)
            self.assertEqual(os.path.basename(window._app_icon_path), "app_logo_dark.png")
            self.assertEqual(window.windowIcon().pixmap(32, 32).toImage(), dark_32)
            self.assertEqual(window.tray_icon.icon().pixmap(16, 16).toImage(), dark_tray)
            self.assertEqual(applied[-1][:2], (0x23456, True))
            self.assertEqual(len(refreshed), 3)

            # Save failure reverts the switch cleanly without changing icons.
            with patch.object(settings, "set", return_value=False), \
                    patch("app.ui.settings_view.InfoBar.error") as err_bar:
                sv.adaptiveIconSwitch.setChecked(False)
                self.settle()
            self.assertTrue(sv.adaptiveIconSwitch.isChecked())
            self.assertEqual(os.path.basename(window._app_icon_path), "app_logo_dark.png")
            err_bar.assert_called_once()

            # Launching directly in dark mode with adaptive icons OFF keeps app.ico.
            window.tray_icon.hide()
            window.close()
            window.deleteLater()
            self.window = None
            self.settle()

            settings._data["theme_adaptive_icons"] = False
            dark_fixed = self.make_window()
            self.assertFalse(dark_fixed.settingsView.adaptiveIconSwitch.isChecked())
            self.assertEqual(os.path.basename(dark_fixed._app_icon_path), "app.ico")
            self.assertEqual(os.path.basename(dark_fixed._title_logo_path), "app_logo_dark.png")
            self.assertEqual(dark_fixed.windowIcon().pixmap(32, 32).toImage(), light_32)
            self.assertEqual(dark_fixed.tray_icon.icon().pixmap(16, 16).toImage(), light_tray)
            self.assertIn("图标跟随深浅色：否", dark_fixed.settingsView._diagnostic_summary())

    def test_fluent_modal_dialogs_allow_title_bar_window_dragging(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtTest import QTest
        from qfluentwidgets import MessageBox
        from app.ui import dialog_drag
        from app.ui.agent_view import GenerateNodeDialog

        window = self.make_window()
        window.move(320, 220)
        self.settle()
        win_handle = window.windowHandle()
        self.assertIsNotNone(win_handle)

        # 1. During a real modal GenerateNodeDialog.exec(), dragging the title bar
        #    works repeatedly even when the window is away from (0, 0) and moves
        #    between drags (including when Windows swallows MouseButtonRelease),
        #    while backdrop and title-bar buttons do not, and dblclick maximizes.
        dlg = GenerateNodeDialog(window)
        moves = []
        maxes = []

        def run_modal_gestures():
            tb_pt = window.titleBar.mapTo(window, QPoint(240, 20))
            # First drag (simulate Windows eating MouseButtonRelease after move)
            QTest.mousePress(win_handle, Qt.LeftButton, Qt.NoModifier, tb_pt)
            QTest.mouseMove(win_handle, tb_pt + QPoint(20, 4))
            window.move(540, 380)
            self.app.processEvents()
            # Second drag at the new window position must still work
            QTest.mousePress(win_handle, Qt.LeftButton, Qt.NoModifier, tb_pt)
            QTest.mouseMove(win_handle, tb_pt + QPoint(18, 6))
            QTest.mouseRelease(win_handle, Qt.LeftButton, Qt.NoModifier, tb_pt + QPoint(18, 6))

            # Dimmed backdrop below title bar should not drag the window.
            backdrop_pt = QPoint(80, 200)
            QTest.mousePress(win_handle, Qt.LeftButton, Qt.NoModifier, backdrop_pt)
            QTest.mouseMove(win_handle, backdrop_pt + QPoint(25, 10))
            QTest.mouseRelease(win_handle, Qt.LeftButton, Qt.NoModifier, backdrop_pt + QPoint(25, 10))

            # Title-bar buttons (close/min/max) should not start a window drag.
            close_pt = window.titleBar.closeBtn.mapTo(window, window.titleBar.closeBtn.rect().center())
            QTest.mousePress(win_handle, Qt.LeftButton, Qt.NoModifier, close_pt)
            QTest.mouseMove(win_handle, close_pt + QPoint(-12, 4))
            QTest.mouseRelease(win_handle, Qt.LeftButton, Qt.NoModifier, close_pt + QPoint(-12, 4))

            # Double-clicking the draggable title-bar region toggles maximize.
            QTest.mouseDClick(win_handle, Qt.LeftButton, Qt.NoModifier, tb_pt)
            dlg.reject()

        with (
            patch.object(dialog_drag, "startSystemMove", side_effect=lambda win, pos: moves.append((win, pos))),
            patch.object(dialog_drag, "toggleMaxState", side_effect=lambda win: maxes.append(win)),
        ):
            QTimer.singleShot(30, run_modal_gestures)
            dlg.exec()
        dlg.deleteLater()
        self.settle()

        self.assertEqual(len(moves), 2)
        self.assertIs(moves[0][0], window)
        self.assertIs(moves[1][0], window)
        self.assertEqual(maxes, [window])

        # 2. MessageBox (which overrides eventFilter) also supports title-bar dragging
        #    and preserves isClosableOnMaskClicked() for plain clicks without dragging.
        box = MessageBox("Title", "Body", window)
        box.setClosableOnMaskClicked(True)
        box.show()
        self.settle()
        moves.clear()
        with patch.object(dialog_drag, "startSystemMove", side_effect=lambda win, pos: moves.append(win)):
            tb_pt = box.windowMask.mapFrom(window, window.titleBar.mapTo(window, QPoint(240, 20)))
            QTest.mousePress(box.windowMask, Qt.LeftButton, Qt.NoModifier, tb_pt)
            QTest.mouseMove(box.windowMask, tb_pt + QPoint(18, 3))
            QTest.mouseRelease(box.windowMask, Qt.LeftButton, Qt.NoModifier, tb_pt + QPoint(18, 3))
            self.assertEqual(moves, [window])
            self.assertTrue(box.isVisible())

            # A plain click on the backdrop still dismisses the dialog (after its 100 ms fade-out).
            rejected = []
            box.rejected.connect(lambda: rejected.append(True))
            backdrop_pt = QPoint(40, 200)
            QTest.mousePress(box.windowMask, Qt.LeftButton, Qt.NoModifier, backdrop_pt)
            QTest.mouseRelease(box.windowMask, Qt.LeftButton, Qt.NoModifier, backdrop_pt)
            self.wait(180)
            self.assertEqual(rejected, [True])
        box.close()
        box.deleteLater()
        self.settle()

    def test_agent_connection_fields_share_a_column(self):
        window = self.make_window()
        window.resize(1080, 700)
        window.switchTo(window.agentView)
        self.settle()
        agent = window.agentView
        left = {w.mapTo(agent, QPoint(0, 0)).x() for w in (agent.hubEdit, agent.tokenEdit, agent.agentCombo)}
        self.assertEqual(len(left), 1)
        self.assertEqual(agent.hubEdit.width(), agent.tokenEdit.width())
        # The URL box used to share its row with the token box (~140 px).
        self.assertGreater(agent.hubEdit.width(), 300)

    def test_search_drop_down_uses_a_flippable_chevron(self):
        from app.ui import market_view
        page = self.make_window().market.marketPage
        self.assertIs(page.searchDropDownBtn._icon, market_view._CHEVRON_DOWN)

        def draw(icon):
            image = QImage(16, 16, QImage.Format_ARGB32)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            icon.render(painter, image.rect(), fill="#000000")
            painter.end()
            return image

        def spread(image, rows):
            """Horizontal extent of the ink within the given rows."""
            xs = [x for y in rows for x in range(image.width())
                  if image.pixelColor(x, y).alpha() > 60]
            return (max(xs) - min(xs)) if xs else 0

        down, up = draw(market_view._CHEVRON_DOWN), draw(market_view._CHEVRON_UP)
        top, bottom = range(0, 8), range(8, 16)
        # A "v" is wide at the top and narrow at the bottom; "^" the reverse.
        self.assertGreater(spread(down, top), spread(down, bottom))
        self.assertGreater(spread(up, bottom), spread(up, top))

    def test_finished_report_replaces_the_live_numbers(self):
        stress = self.make_window().stress
        stress._on_snapshot({"total": 306, "success": 50, "fail": 256, "tx": 1000,
                             "qps": 90.0, "avg": 120.0, "active": 12, "progress": 0.9,
                             "last_error": "refused",
                             "targets": [{"host": "127.0.0.1", "success": 50, "fail": 0, "qps": 17.0}]})
        report = {"target": "2", "protocol": "MIX", "duration": 4.0, "total": 322,
                  "success": 57, "fail": 265, "avg": 154.6, "p50": 98.5, "p90": 488.5,
                  "p99": 832.5, "traffic_mb": 0.0, "bytes_tx": 18084, "rate_limit": 150.0,
                  "errors": {"refused": 197, "HTTP 500": 68},
                  "targets": [
                      {"target": "127.0.0.1", "protocol": "HTTP", "duration": 4.0, "total": 57,
                       "success": 57, "fail": 0, "avg": 311.8, "p50": 1, "p90": 1, "p99": 1,
                       "bytes_tx": 8151, "rate_limit": 50.0, "errors": {}},
                      {"target": "127.0.0.3", "protocol": "HTTP", "duration": 4.0, "total": 265,
                       "success": 0, "fail": 265, "avg": 46.5, "p50": 1, "p90": 1, "p99": 1,
                       "bytes_tx": 9933, "rate_limit": 50.0, "errors": {"refused": 265}}]}
        stress._on_report(report)
        self.assertEqual((stress.mTotal.text(), stress.mSuccess.text(), stress.mFail.text()),
                         ("322", "57", "265"))
        self.assertEqual(stress.mActive.text(), "0")
        self.assertEqual(stress.mQps.text(), "0.0")
        self.assertIn("127.0.0.1: ✓57 ✗0", stress.targetsLabel.text())
        text = stress.reportLabel.text()
        self.assertIn("http://127.0.0.1", text)
        self.assertNotIn("HTTP://", text)
        self.assertIn("速率上限 150 QPS", text)

    def test_stale_update_check_does_not_unlock_a_running_one(self):
        view = self.make_window().settingsView
        callbacks = []
        with patch("app.services.updater.check_for_updates",
                   lambda parent=None, manual=False, on_finished=None: callbacks.append(on_finished)):
            view._check_update()
            callbacks[0]()
            self.assertTrue(view.updateBtn.isEnabled())
            view._check_update()
            self.assertFalse(view.updateBtn.isEnabled())
            callbacks[0]()          # e.g. the first check's 10 s fallback
            self.assertFalse(view.updateBtn.isEnabled())
            callbacks[1]()
            self.assertTrue(view.updateBtn.isEnabled())

    def test_chart_plot_area_uses_the_card_height(self):
        chart = HoverChart(window_points=60, y_min=0.0)
        chart.add_series("CPU %", "#0078D4")
        chart.resize(800, 200)
        chart.show()
        self.settle()
        plot = chart.chart().plotArea()
        self.assertGreater(plot.height(), 115, plot)
        chart.deleteLater()


class ChartZoomTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import math
        self.chart = HoverChart(window_points=60, y_min=0.0)
        self.chart.add_series("CPU %", "#0078D4", " %")
        self.chart.resize(900, 260)
        self.chart.show()
        self.data = [30 + 20 * math.sin(i / 5) for i in range(60)]
        self.chart.set_data({"CPU %": self.data})
        self.wait(50)

    def tearDown(self):
        self.chart.close()
        self.chart.deleteLater()
        self.wait(10)

    def wait(self, ms):
        from PySide6.QtTest import QTest
        QTest.qWait(ms)

    def wheel(self, x_frac, notches):
        from PySide6.QtGui import QWheelEvent
        plot = self.chart.chart().plotArea()
        pos = QPointF(plot.left() + plot.width() * x_frac, plot.center().y())
        event = QWheelEvent(pos, self.chart.mapToGlobal(pos), QPoint(), QPoint(0, int(120 * notches)),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(self.chart.viewport(), event)
        return event.isAccepted()

    def drag(self, x_from, x_to):
        from PySide6.QtTest import QTest
        viewport = self.chart.viewport()
        y = int(self.chart.chart().plotArea().center().y())
        QTest.mousePress(viewport, Qt.LeftButton, Qt.NoModifier, QPoint(x_from, y))
        QTest.mouseMove(viewport, QPoint(x_to, y))
        QTest.mouseRelease(viewport, Qt.LeftButton, Qt.NoModifier, QPoint(x_to, y))

    def test_box_zoom_is_gone(self):
        from PySide6.QtCharts import QChartView
        self.assertEqual(self.chart.rubberBand(), QChartView.RubberBand.NoRubberBand)
        self.drag(200, 600)      # not zoomed: a drag changes nothing
        self.assertEqual(self.chart.visible_range(), (0.0, 60.0))
        self.assertFalse(self.chart.is_zoomed())

    def test_wheel_zooms_one_step_around_the_cursor_with_animation(self):
        from app.ui.charts import ZOOM_MS
        self.assertTrue(self.wheel(0.75, 1))
        # Animated, not a jump. Checked without a fixed sleep, which a busy
        # machine can overrun before the first frame is drawn.
        ani = self.chart._zoom_ani
        self.assertEqual(ani.state(), QAbstractAnimation.State.Running)
        self.assertEqual(ani.duration(), ZOOM_MS)
        x0, x1 = self.chart.visible_range()
        self.assertGreater(x1 - x0, 48.5, (x0, x1))           # not at the target yet
        for _ in range(250):                                  # up to 5 s
            if ani.state() == QAbstractAnimation.State.Stopped:
                break
            self.wait(20)
        self.assertEqual(ani.state(), QAbstractAnimation.State.Stopped)
        x0, x1 = self.chart.visible_range()
        self.assertAlmostEqual(x1 - x0, 48.0, places=3)      # one notch = 80 %
        self.assertAlmostEqual(x0, 9.0, delta=0.05)          # 45 stays under the cursor
        self.assertTrue(self.chart.is_zoomed())

    def test_zoomed_chart_pans_back_and_keeps_its_range_on_new_data(self):
        self.wheel(0.5, 3)
        self.wait(400)
        x0, x1 = self.chart.visible_range()
        span = x1 - x0
        self.drag(300, 600)                                  # drag right = go back in time
        self.assertLess(self.chart.visible_range()[0], x0)
        self.drag(300, 3000)                                 # far past the start
        self.assertAlmostEqual(self.chart.visible_range()[0], 0.0, places=6)
        self.assertAlmostEqual(self.chart.visible_range()[1] - 0.0, span, places=6)
        self.drag(600, 300)
        moved = self.chart.visible_range()
        self.assertGreater(moved[0], 0.0)
        self.chart.set_data({"CPU %": self.data[1:] + [90.0]})
        self.assertEqual(self.chart.visible_range(), moved)

    def test_double_click_and_zooming_out_resume_live_view(self):
        from PySide6.QtTest import QTest
        self.wheel(0.5, 2)
        self.wait(400)
        QTest.mouseDClick(self.chart.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(400, 120))
        self.wait(400)
        self.assertEqual(self.chart.visible_range(), (0.0, 60.0))
        self.assertFalse(self.chart.is_zoomed())
        self.wheel(0.5, 1)
        self.wait(400)
        self.wheel(0.5, -6)                                  # zooming out past the full view
        self.wait(400)
        self.assertEqual(self.chart.visible_range(), (0.0, 60.0))
        self.assertFalse(self.chart.is_zoomed())
        # Already showing everything: the wheel scrolls the page instead.
        self.assertFalse(self.wheel(0.5, -1))

    def test_hover_shows_marker_dots_and_callout_and_clears_on_leave(self):
        from PySide6.QtGui import QMouseEvent

        self.chart.add_series("内存 %", "#8764B8", " %")
        mem = [50.0 + (i % 10) for i in range(60)]
        self.chart.set_data({"CPU %": self.data, "内存 %": mem})
        self.wait(30)

        before = self.chart.grab().toImage()
        self.assertIsNone(self.chart.hover_state())

        plot = self.chart.chart().plotArea()
        target_pt = self.chart._chart_to_view(
            QPointF(plot.left() + plot.width() * 0.5, plot.center().y())
        )
        move_ev = QMouseEvent(
            QMouseEvent.Type.MouseMove, target_pt,
            self.chart.viewport().mapToGlobal(target_pt.toPoint()).toPointF(),
            Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(self.chart.viewport(), move_ev)
        self.wait(30)

        state = self.chart.hover_state()
        self.assertIsNotNone(state)
        self.assertEqual(len(state["items"]), 2)
        idx = state["items"][0]["index"]
        self.assertEqual(state["items"][0]["label"], "CPU")
        self.assertEqual(state["items"][0]["value_text"], f"{self.data[idx]:.1f}%")
        self.assertEqual(state["items"][1]["label"], "内存")
        self.assertEqual(state["items"][1]["value_text"], f"{mem[idx]:.1f}%")
        self.assertNotEqual(self.chart.grab().toImage(), before)

        # Updating data while hovered refreshes the displayed hover values live.
        updated_cpu = [77.5] * 60
        self.chart.set_data({"CPU %": updated_cpu, "内存 %": mem})
        self.wait(20)
        self.assertEqual(self.chart.hover_state()["items"][0]["value_text"], "77.5%")

        # Leaving the chart clears the hover dots and floating value card.
        QApplication.sendEvent(self.chart, QEvent(QEvent.Type.Leave))
        self.wait(20)
        self.assertIsNone(self.chart.hover_state())


class ReportDurationTests(unittest.TestCase):
    def test_duration_excludes_waiting_for_in_flight_requests(self):
        """A request still blocked at the planned end must not stretch the test."""
        from app.services.stress import StressEngine
        from tests.loopback import LoopbackServer, silent

        server = LoopbackServer(silent)
        engine = StressEngine()
        reports = []
        engine.report_ready.connect(reports.append, Qt.DirectConnection)
        try:
            self.assertTrue(engine.start({
                "target": "127.0.0.1", "port": server.port, "protocol": "TCP",
                "threads": 1, "rate": 100, "duration": 1, "packet_size": 8,
                "timeout": 5000}))   # the server never answers: recv() blocks 5 s
            import time
            deadline = time.monotonic() + 10
            while not reports and time.monotonic() < deadline:
                time.sleep(0.05)
        finally:
            engine.stop()
            server.close()
        self.assertTrue(reports)
        self.assertGreaterEqual(reports[0]["duration"], 0.9)
        self.assertLess(reports[0]["duration"], 1.4, reports[0])


if __name__ == "__main__":
    unittest.main()
