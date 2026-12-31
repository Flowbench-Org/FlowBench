"""The setup and uninstall windows' look: the logo drawing and its animations,
the language and theme buttons, and the steps of the new wizard."""
import gc
import os
import re
import tempfile
import unittest
import warnings
import weakref
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("APPDATA", os.path.join(tempfile.gettempdir(), "FlowBench-installer-tests"))

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QImage, QPainter, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import Theme, isDarkTheme, qconfig, setTheme

from flowbench_installer import core, gui, visuals, winplat
from flowbench_installer.gui import SetupWindow
from flowbench_installer.session import SetupSession
from flowbench_installer.uninstall_gui import UninstallWindow
from tests.test_installer import FakePlatform, build_payload, wait_for

ROOT = Path(__file__).resolve().parent.parent
CJK = re.compile(r"[　-〿一-鿿＀-￯]")


def app():
    return QApplication.instance() or QApplication([])


def render(widget) -> QImage:
    """The widget alone, on a transparent background."""
    image = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    widget.render(painter, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    painter.end()
    return image


def alpha(image: QImage, x: float, y: float) -> int:
    return (image.pixel(int(x), int(y)) >> 24) & 0xFF


def interior_point(path, from_right=False) -> QPointF:
    """A point well inside a ribbon (in logo units); ``from_right`` picks
    one near its tip, the last part an intro sweep reaches."""
    box = path.boundingRect()
    xs = [box.left() + 10 + 10 * i for i in range(int(box.width() / 10) - 1)]
    for x in (reversed(xs) if from_right else xs):
        y = box.top() + 10
        while y < box.bottom():
            if all(path.contains(QPointF(x + dx, y + dy))
                   for dx, dy in ((0, 0), (30, 0), (-30, 0), (0, 30), (0, -30))):
                return QPointF(x, y)
            y += 10
    raise AssertionError("no interior point")


def to_widget(logo, point: QPointF) -> QPointF:
    rect = logo.logo_rect()
    scale = rect.height() / 1000.0
    return QPointF(rect.left() + point.x() * scale, rect.top() + point.y() * scale)


def window_texts(win):
    """Every text a user can read in the window, hidden pages included."""
    texts = [win.windowTitle()]
    for widget in win.findChildren(QWidget):
        if widget is win.titleBar.languageButton:
            continue                  # "语言 · Language" on purpose
        for getter in ("text", "toolTip", "accessibleName", "placeholderText"):
            value = getattr(widget, getter, None)
            if callable(value):
                try:
                    value = value()
                except TypeError:
                    continue
                if isinstance(value, str) and value:
                    texts.append(value)
    return texts


class Clock:
    """Stands in for visuals.now so a test can render a given moment."""

    def __init__(self, start=1000.0):
        self.t = start

    def __call__(self):
        return self.t


class LogoDrawingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app()

    def test_ribbons_are_closed_shapes_inside_the_logo(self):
        art = visuals.LogoArt()
        for name in visuals.RIBBONS:
            with self.subTest(ribbon=name):
                points = visuals._RIBBON_POINTS[name]
                self.assertEqual(len(points) % 2, 0)
                self.assertGreater(len(points), 40)
                box = art.paths[name].boundingRect()
                self.assertGreaterEqual(box.left(), -1)
                self.assertGreaterEqual(box.top(), -1)
                self.assertLessEqual(box.right(), visuals.LOGO_WIDTH + 1)
                self.assertLessEqual(box.bottom(), 1001)
                start, end = art.sweeps[name]
                self.assertLess(start.x(), end.x())      # stem (left) to tip (right)
                self.assertGreater(start.y(), end.y())   # bottom to top
        # The F: the top band is on top, the leaf at the bottom left.
        self.assertLess(art.paths["top"].boundingRect().top(), 5)
        self.assertGreater(art.paths["leaf"].boundingRect().bottom(), 990)
        self.assertLess(art.paths["leaf"].boundingRect().right(), 400)

    def test_png_crop_finds_the_logo(self):
        image = QImage(str(ROOT / "app_logo.png"))
        box = visuals._alpha_bounds(image)
        for got, expected in zip((box.left(), box.top(), box.width(), box.height()),
                                 (249, 168, 883, 998)):
            self.assertAlmostEqual(got, expected, delta=2)
        empty = QImage(8, 8, QImage.Format_ARGB32)
        empty.fill(Qt.transparent)
        self.assertIsNone(visuals._alpha_bounds(empty))

    def test_vector_logo_matches_the_png(self):
        """The traced shapes are the logo: >95 % overlap with the PNG at 200 px."""
        for dark, png in ((False, "app_logo.png"), (True, "app_logo_dark.png")):
            with self.subTest(png=png):
                from_png = visuals.LogoArt(ROOT / "app_logo.png", ROOT / "app_logo_dark.png")
                vector = visuals.LogoArt()
                a = from_png.image(200, 1.0, dark)
                b = vector.image(200, 1.0, dark)
                self.assertEqual(a.size(), b.size())
                both = either = 0
                for y in range(0, a.height(), 2):
                    for x in range(0, a.width(), 2):
                        in_a, in_b = alpha(a, x, y) > 127, alpha(b, x, y) > 127
                        both += in_a and in_b
                        either += in_a or in_b
                self.assertGreater(both / either, 0.95)

    def test_missing_png_falls_back_to_the_vector_logo(self):
        art = visuals.LogoArt(ROOT / "no-such-logo.png", None)
        self.assertFalse(art.uses_png)
        image = art.image(100)
        point = interior_point(art.paths["band"])
        self.assertGreater(alpha(image, point.x() / 10, point.y() / 10), 200)


class AnimatedLogoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app()

    def setUp(self):
        self.clock = Clock()
        patcher = mock.patch.object(visuals, "now", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.art = visuals.LogoArt(ROOT / "app_logo.png", ROOT / "app_logo_dark.png")
        self.centres = {name: interior_point(path) for name, path in self.art.paths.items()}

    def logo(self, motion=True, canvas=(360, 150)):
        from PySide6.QtCore import QSize
        widget = visuals.AnimatedLogo(self.art, 100, QSize(*canvas), motion)
        self.addCleanup(widget.deleteLater)
        return widget

    def coverage(self, logo):
        image = render(logo)
        return {name: alpha(image, *_xy(to_widget(logo, point)))
                for name, point in self.centres.items()}

    def test_intro_forms_the_logo_from_the_bottom_up(self):
        logo = self.logo()
        logo.play_intro(0.0)
        start = self.clock.t
        self.clock.t = start + 0.05
        first = self.coverage(logo)
        self.assertTrue(all(value < 40 for value in first.values()), first)
        self.clock.t = start + 0.85             # the leaf is in, the top band's tip is not yet
        middle = self.coverage(logo)
        tip = interior_point(self.art.paths["top"], from_right=True)
        image = render(logo)
        self.assertGreater(middle["leaf"], 200, middle)
        self.assertLess(alpha(image, *_xy(to_widget(logo, tip))), 60)
        self.clock.t = start + visuals.INTRO_END + 0.1
        done = self.coverage(logo)
        self.assertTrue(logo.intro_done())
        self.assertTrue(all(value > 240 for value in done.values()), done)

    def test_without_motion_the_logo_is_whole_at_once(self):
        logo = self.logo(motion=False)
        logo.play_intro(0.0)
        self.assertTrue(logo.intro_done())
        self.assertFalse(logo.is_animating())
        self.assertTrue(all(value > 240 for value in self.coverage(logo).values()))

    def test_logo_stays_still_once_formed(self):
        """No bobbing: it showed as a jerky up-and-down on Windows."""
        logo = self.logo()
        logo.play_intro(0.0)
        start = self.clock.t
        frames = []
        for moment in (2.2, 3.1, 4.4, 5.9):       # after the intro, between glints
            self.clock.t = start + moment
            frames.append((logo.logo_rect(), render(logo)))
            self.assertFalse(logo.is_animating(), moment)
        for rect, image in frames[1:]:
            self.assertEqual(rect, frames[0][0])
            self.assertEqual(image, frames[0][1])
        self.assertEqual(frames[0][0].top(), round(frames[0][0].top()))   # whole pixels
        self.clock.t = start + 7.3               # the glint passes now and then
        self.assertTrue(logo.is_animating())

    def test_liquid_fill_follows_progress(self):
        logo = self.logo()
        logo.set_liquid("fill", 0.5, immediate=True)
        half = self.coverage(logo)
        self.assertGreater(half["leaf"], 200, half)     # below the surface
        self.assertLess(half["top"], 110, half)         # only the faint outline
        logo.set_liquid("fill", 1.0, immediate=True)
        self.assertTrue(all(value > 240 for value in self.coverage(logo).values()))
        logo.set_liquid("drain", 0.9, immediate=True)    # uninstall: 90 % gone
        self.assertAlmostEqual(logo.level(), 0.1)
        drained = self.coverage(logo)
        self.assertLess(drained["top"], 110, drained)
        self.assertLess(drained["band"], 110, drained)

    def test_liquid_rises_smoothly_to_a_new_value(self):
        logo = self.logo()
        logo.set_liquid("fill", 0.0, immediate=True)
        logo.set_liquid("fill", 0.8)
        render(logo)
        self.clock.t += 0.1
        render(logo)
        self.assertGreater(logo.level(), 0.0)
        self.assertLess(logo.level(), 0.8)
        for _ in range(30):
            self.clock.t += 0.1
            render(logo)
        self.assertAlmostEqual(logo.level(), 0.8, places=2)

    def test_nothing_is_drawn_outside_the_logo_while_filling(self):
        """Regression: the liquid mask once left a white edge right of and
        below the logo."""
        logo = self.logo()
        for dark in (False, True):
            with self.subTest(dark=dark), mock.patch.object(visuals, "isDarkTheme", lambda: dark):
                logo.set_liquid("fill", 0.5, immediate=True)
                image = render(logo)
                rect = logo.logo_rect()
                for y in range(int(rect.center().y()), int(rect.bottom()) + 3):
                    self.assertLess(alpha(image, rect.right() + 2, y), 90, y)
                for x in range(int(rect.center().x()), int(rect.right()) + 3):
                    self.assertLess(alpha(image, x, rect.bottom() + 2), 90, x)

    def test_glow_fades_out_inside_the_widget(self):
        logo = self.logo(canvas=(150, 150))
        image = render(logo)
        edges = [alpha(image, x, 0) for x in range(150)] + \
                [alpha(image, x, 149) for x in range(150)] + \
                [alpha(image, 0, y) for y in range(150)] + [alpha(image, 149, y) for y in range(150)]
        self.assertEqual(max(edges), 0)

    def test_done_badge(self):
        logo = self.logo()
        logo.show_badge()
        self.assertTrue(logo.has_badge())
        self.clock.t += 2
        image = render(logo)
        rect = logo.logo_rect()
        badge = QPointF(rect.left() + rect.width() * 0.80, rect.top() + rect.height() * 0.84)
        colour = image.pixelColor(int(badge.x() + rect.height() * 0.1), int(badge.y()))
        self.assertGreater(colour.green(), colour.blue())   # the green success badge
        logo.show_badge(ghost=True)            # uninstalled: a faint logo with the badge
        faint = self.coverage(logo)
        self.assertLess(faint["top"], 90, faint)


def _xy(point):
    return point.x(), point.y()


class WordmarkAndBackgroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app()

    def test_wordmark_writes_itself_in(self):
        clock = Clock()
        with mock.patch.object(visuals, "now", clock):
            mark = visuals.Wordmark(40)
            mark.play(0.0)
            self.assertTrue(mark.is_animating())
            clock.t += 0.01
            early = render(mark)
            clock.t += 2.0
            done = render(mark)
            self.assertFalse(mark.is_animating())
        def ink(image):
            return sum(alpha(image, x, y) > 128 for y in range(0, image.height(), 2)
                       for x in range(0, image.width(), 2))
        self.assertLess(ink(early), ink(done) * 0.1)
        self.assertGreater(ink(done), 100)
        self.assertEqual(mark.text(), "FlowBench")

    def test_background_only_moves_in_the_wave_band(self):
        background = visuals.FlowBackground()
        from PySide6.QtCore import QRectF
        rect = QRectF(0, 0, 720, 480)
        band = background.moving_rect(rect)
        self.assertGreater(band.top(), 240)
        self.assertEqual(band.bottom(), 480)

        def frame(t):
            image = QImage(720, 480, QImage.Format_ARGB32_Premultiplied)
            with mock.patch.object(visuals, "now", lambda: background.epoch + t):
                painter = QPainter(image)
                background.paint(painter, rect, False)
                painter.end()
            return image
        a, b = frame(1.0), frame(2.5)
        top = QRect(0, 0, 720, int(band.top()))
        self.assertEqual(a.copy(top), b.copy(top))              # still above the band
        self.assertNotEqual(a.copy(band.toRect()), b.copy(band.toRect()))
        for dark in (False, True):
            image = QImage(720, 480, QImage.Format_ARGB32_Premultiplied)
            painter = QPainter(image)
            background.paint(painter, rect, dark)
            painter.end()
            lightness = image.pixelColor(360, 120).lightness()
            self.assertTrue(lightness < 70 if dark else lightness > 200, lightness)

    def test_packet_tail_follows_the_wave_curve(self):
        """Regression: packet tails used to be pre-drawn horizontal streaks,
        so they poked straight off sloped waves."""
        from PySide6.QtCore import QRectF
        w, h = 720.0, 480.0
        rect = QRectF(0, 0, w, h)

        def rgb_diff(a: QImage, b: QImage, x: float, y: float) -> int:
            ca = a.pixelColor(int(round(x)), int(round(y)))
            cb = b.pixelColor(int(round(x)), int(round(y)))
            return (abs(ca.red() - cb.red())
                    + abs(ca.green() - cb.green())
                    + abs(ca.blue() - cb.blue()))

        for speed in (24.0, -24.0):
            class SingleWave(visuals.FlowBackground):
                WAVES = ((0.75, 22.0, (2, 4), speed, 0.0),)

            bg = SingleWave()
            forward = speed > 0
            direction = 1.0 if forward else -1.0
            span = w + 80
            # Find a moment where packet 0 sits on a steeply sloped section
            # well inside the window (so the horizontal tail position is >= 6 px
            # away from the actual wave curve 16 px behind the head).
            chosen = None
            for step in range(400):
                t = step * 0.05
                offset = (speed * t) % w
                left = round(-offset)
                strip_offset = -left
                x = (abs(speed) * 2.6 * t) % span - 40
                if not forward:
                    x = w - x
                probe_x = x - direction * 16.0
                if not (60 <= x <= w - 60 and 60 <= probe_x <= w - 60):
                    continue
                dy = abs(bg._curve(0, probe_x + strip_offset, w)
                         - bg._curve(0, x + strip_offset, w))
                if dy >= 6.0:
                    chosen = (t, x, probe_x, strip_offset)
                    break
            self.assertIsNotNone(chosen)
            t, x, probe_x, strip_offset = chosen
            strip_h = bg._strip_height(0)
            import math
            breath = 3.0 * math.sin(2 * math.pi * t / 11.0)
            top = round(0.75 * h - strip_h / 2 + breath)
            baseline_y = top + strip_h / 2
            head_y = baseline_y + bg._curve(0, x + strip_offset, w)
            curve_y = baseline_y + bg._curve(0, probe_x + strip_offset, w)

            for dark in (False, True):
                with self.subTest(speed=speed, dark=dark):
                    base = QImage(int(w), int(h), QImage.Format_ARGB32_Premultiplied)
                    p = QPainter(base)
                    p.drawImage(rect.topLeft(), bg._static(w, h, dark, 1.0))
                    strip = bg._strip(0, w, dark, 1.0)
                    left = -strip_offset
                    p.drawImage(QPointF(left, top), strip)
                    p.drawImage(QPointF(left + w, top), strip)
                    p.end()

                    full = QImage(int(w), int(h), QImage.Format_ARGB32_Premultiplied)
                    with mock.patch.object(visuals, "now", lambda: bg.epoch + t):
                        p = QPainter(full)
                        bg.paint(p, rect, dark, 1.0)
                        p.end()

                    # The tail lights up the curve itself, not a horizontal line off it.
                    on_curve = max(rgb_diff(base, full, probe_x, curve_y + dy)
                                   for dy in (-1, 0, 1))
                    off_curve = rgb_diff(base, full, probe_x, head_y)
                    self.assertGreater(on_curve, 15, (on_curve, off_curve))
                    self.assertEqual(off_curve, 0, (on_curve, off_curve))


class WizardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.payload, self.info = build_payload(self.root)
        self.platform = FakePlatform(self.root)
        self.target = self.root / "Programs" / "FlowBench"
        theme = qconfig.themeMode.value
        self.addCleanup(lambda: setTheme(theme))

    def wizard(self, **kwargs):
        kwargs.setdefault("chinese", False)
        win = SetupWindow(self.payload, self.info, target=self.target, platform=self.platform,
                          resources=ROOT, **kwargs)
        win.show()
        self.addCleanup(win.close)
        return win

    def test_title_bar(self):
        win = self.wizard()
        bar = win.titleBar
        self.assertFalse(bar.maxBtn.isVisible())
        self.assertIsInstance(bar.closeBtn, gui.PlainTitleButton)
        self.assertIsInstance(bar.minBtn, gui.PlainTitleButton)
        self.assertEqual(bar.titleLabel.text(), "FlowBench Setup")
        self.assertTrue(bar.languageButton.isVisible())
        self.assertTrue(bar.themeButton.isVisible())
        bar.closeBtn.click()
        self.assertFalse(win.isVisible())

    def test_modal_dialog_allows_title_bar_dragging_without_maximize(self):
        from qfluentwidgets import MessageBox
        from app.ui import dialog_drag

        win = self.wizard()
        win.move(360, 240)
        box = MessageBox("FlowBench", "Modal prompt", win)
        box.show()
        QApplication.processEvents()
        moves = []
        maxes = []
        with (
            mock.patch.object(dialog_drag, "startSystemMove", side_effect=lambda w, pos: moves.append(w)),
            mock.patch.object(dialog_drag, "toggleMaxState", side_effect=lambda w: maxes.append(w)),
        ):
            tb_pt = box.windowMask.mapFrom(win, win.titleBar.mapTo(win, QPoint(200, 20)))
            QTest.mousePress(box.windowMask, Qt.LeftButton, Qt.NoModifier, tb_pt)
            QTest.mouseMove(box.windowMask, tb_pt + QPoint(16, 4))
            QTest.mouseRelease(box.windowMask, Qt.LeftButton, Qt.NoModifier, tb_pt + QPoint(16, 4))
            win.move(520, 380)
            QApplication.processEvents()
            QTest.mousePress(box.windowMask, Qt.LeftButton, Qt.NoModifier, tb_pt)
            QTest.mouseMove(box.windowMask, tb_pt + QPoint(14, 4))
            QTest.mouseRelease(box.windowMask, Qt.LeftButton, Qt.NoModifier, tb_pt + QPoint(14, 4))
            self.assertEqual(moves, [win, win])

            # Installer language/theme buttons in title bar must not start a drag.
            moves.clear()
            lang_pt = box.windowMask.mapFrom(
                win,
                win.titleBar.languageButton.mapTo(win, win.titleBar.languageButton.rect().center()),
            )
            QTest.mousePress(box.windowMask, Qt.LeftButton, Qt.NoModifier, lang_pt)
            QTest.mouseMove(box.windowMask, lang_pt + QPoint(-10, 4))
            QTest.mouseRelease(box.windowMask, Qt.LeftButton, Qt.NoModifier, lang_pt + QPoint(-10, 4))
            self.assertEqual(moves, [])

            # Installer is fixed-size (doubleClickEnabled=False): dblclick must not maximize.
            QTest.mouseDClick(box.windowMask, Qt.LeftButton, Qt.NoModifier, tb_pt)
            self.assertEqual(maxes, [])
        box.close()
        box.deleteLater()

    def test_english_and_chinese_everywhere(self):
        win = self.wizard()
        leaked = [text for text in window_texts(win) if CJK.search(text)]
        self.assertEqual(leaked, [])
        win.set_language(True)
        self.assertEqual(win.startButton.text(), "开始安装")
        self.assertEqual(win.installButton.text(), "安装")
        self.assertEqual(win.titleBar.titleLabel.text(), "FlowBench 安装程序")
        self.assertIn("安装", win.windowTitle())
        self.assertEqual(win.backButton.text(), "上一步")
        self.assertEqual(win.openButton.text(), "打开 FlowBench")
        self.assertTrue(CJK.search(win.spaceLabel.text()))
        win.set_language(False)
        self.assertEqual([text for text in window_texts(win) if CJK.search(text)], [])

    def test_language_menu_switches_language(self):
        win = self.wizard(chinese=True)
        win.show_language_menu()
        menu = win._language_menu
        actions = menu.menuActions()
        self.assertEqual([a.text() for a in actions], ["简体中文", "English"])
        self.assertEqual([a.isChecked() for a in actions], [True, False])
        changed = []
        win.languageChanged.connect(changed.append)
        actions[1].trigger()
        menu.close()
        self.assertFalse(win.chinese)
        self.assertEqual(changed, [False])
        self.assertEqual(win.startButton.text(), "Get started")

    def test_language_menu_hover_during_animation(self):
        win = self.wizard(motion=True)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", DeprecationWarning)
            win.show_language_menu()
            menu = win._language_menu
            animation = menu.aniManager.ani
            animation.setCurrentTime(animation.duration() // 2)
            animation.setCurrentTime(animation.duration())
            menu.close()
        self.assertEqual([str(w.message) for w in caught], [])

    def test_language_switch_mid_install_keeps_the_state(self):
        win = self.wizard()
        win.startButton.click()
        win.phase = "installing"
        win.pages.setCurrentWidget(win.progressPage)
        win.busy = True
        win._on_progress(40, "_internal/base_library.zip")
        win.busy = False
        win.session = SetupSession(self.payload, self.info, self.target, platform=self.platform)
        win._show_error(core.InstallError("No permission to write to X.", "没有权限写入 X。"),
                        staged=False)
        self.assertEqual(win.progressTitle.text(), "Setup did not finish")
        self.assertEqual(win.progressError.text(), "No permission to write to X.")
        win.set_language(True)
        self.assertEqual(win.progressTitle.text(), "安装没有完成")
        self.assertEqual(win.progressError.text(), "没有权限写入 X。")
        self.assertEqual(win.stopButton.text(), "关闭")
        self.assertTrue(win.retryButton.isVisible())
        self.assertTrue(win.progressBar.isError())

    def test_theme_button_switches_light_and_dark(self):
        setTheme(Theme.LIGHT)
        win = self.wizard()
        self.assertEqual(win.titleBar.themeButton.toolTip(), "Switch to dark mode")
        win.toggle_theme()
        self.assertTrue(isDarkTheme())
        self.assertEqual(win.titleBar.themeButton.toolTip(), "Switch to light mode")
        self.assertEqual(win.titleBar.closeBtn.normalColor.name(), "#ffffff")
        win.toggle_theme()
        self.assertFalse(isDarkTheme())
        self.assertEqual(win.titleBar.closeBtn.normalColor.name(), "#000000")

    def test_taskbar_icon_follows_theme_and_windows_shell_hooks(self):
        setTheme(Theme.LIGHT)
        applied = []
        refreshed = []
        cleared = []

        def fake_apply(hwnd, *, dark, ico_path="", relaunch_command="", display_name="", app_id=None):
            applied.append((hwnd, dark, os.path.basename(ico_path), app_id, relaunch_command))
            return True

        with (
            mock.patch.object(gui, "apply_window_taskbar_properties", side_effect=fake_apply),
            mock.patch.object(gui, "refresh_window_taskbar_button",
                              side_effect=lambda hwnd, *, active=False: refreshed.append((hwnd, active)) or True),
            mock.patch.object(gui, "clear_window_taskbar_properties",
                              side_effect=lambda hwnd: cleared.append(hwnd) or True),
            mock.patch.object(gui.InstallerWindow, "_can_sync_windows_taskbar", return_value=True),
            mock.patch.object(gui.InstallerWindow, "_native_hwnd", return_value=0x54321),
        ):
            win = self.wizard()
            self.assertEqual(os.path.basename(win._window_icon_path), "app.ico")
            light_32 = win.windowIcon().pixmap(32, 32).toImage()
            self.assertFalse(light_32.isNull())
            self.assertEqual(app().windowIcon().pixmap(32, 32).toImage(), light_32)
            self.assertEqual(applied[-1], (0x54321, False, "app.ico", "FlowBench.Setup", ""))
            self.assertEqual(refreshed, [])

            # Toggle to dark mode: switches window/app icon and live Windows taskbar icon.
            win.toggle_theme()
            self.assertEqual(os.path.basename(win._window_icon_path), "app_logo_dark.png")
            dark_icon = win.windowIcon()
            dark_sizes = {(s.width(), s.height()) for s in dark_icon.availableSizes()}
            for sz in (16, 20, 24, 32, 48, 64, 128, 256):
                self.assertIn((sz, sz), dark_sizes)
            dark_32 = dark_icon.pixmap(32, 32).toImage()
            self.assertNotEqual(dark_32, light_32)
            self.assertEqual(app().windowIcon().pixmap(32, 32).toImage(), dark_32)
            self.assertEqual(applied[-1][:2], (0x54321, True))
            self.assertTrue(applied[-1][2].startswith("app_logo_dark_"))
            self.assertTrue(applied[-1][2].endswith(".ico"))
            self.assertEqual(applied[-1][3], "FlowBench.Setup.Dark")
            self.assertEqual(len(refreshed), 1)
            self.assertEqual(refreshed[-1][0], 0x54321)

            # Toggle back to light mode: restores app.ico and refreshes taskbar button again.
            win.toggle_theme()
            self.assertEqual(os.path.basename(win._window_icon_path), "app.ico")
            self.assertEqual(win.windowIcon().pixmap(32, 32).toImage(), light_32)
            self.assertEqual(applied[-1], (0x54321, False, "app.ico", "FlowBench.Setup", ""))
            self.assertEqual(len(refreshed), 2)

            win.close()
            self.assertEqual(cleared, [0x54321])

            # Launching directly in dark mode (including update mode) applies dark icon at once.
            setTheme(Theme.DARK)
            with mock.patch.object(SetupWindow, "start_update", lambda self: None):
                upd = SetupWindow(self.payload, self.info, update=True, target=self.target,
                                  wait_pid=7, chinese=False, platform=self.platform, resources=ROOT)
                upd.show()
                self.assertEqual(os.path.basename(upd._window_icon_path), "app_logo_dark.png")
                self.assertEqual(upd.windowIcon().pixmap(32, 32).toImage(), dark_32)
                self.assertEqual(applied[-1][3], "FlowBench.Update.Dark")
                upd.close()
                self.assertEqual(cleared, [0x54321, 0x54321])

    def test_switching_fades_the_old_look_out(self):
        win = self.wizard()
        win.toggle_theme()
        self.assertTrue(win._overlay.active())
        self.assertEqual(win.dirty_region().boundingRect(), win.rect())
        self.assertTrue(wait_for(lambda: not win._overlay.isVisible(), 3000))

    def test_location_page(self):
        win = self.wizard()
        win.startButton.click()
        self.assertIs(win.pages.currentWidget(), win.locationPage)
        self.assertFalse(win.defaultButton.isVisible())          # already the default
        win.pathEdit.setText(str(self.root / "Elsewhere" / "FlowBench"))
        self.assertTrue(win.defaultButton.isVisible())
        win.defaultButton.click()
        self.assertEqual(win.chosen_target(), self.platform.default_install_dir())
        with mock.patch.object(core, "free_space", return_value=10 * 1024 ** 3):
            win._refresh_location()
        self.assertIn("10.0 GB free", win.spaceLabel.text())
        self.assertIn("Needs about", win.spaceLabel.text())
        self.assertFalse(win.space_low)
        with mock.patch.object(core, "free_space", return_value=1024 ** 2):
            win._refresh_location()
        self.assertIn("Not enough space", win.spaceLabel.text())
        self.assertTrue(win.space_low)
        win.backButton.click()
        self.assertIs(win.pages.currentWidget(), win.welcomePage)

    def test_typing_a_path_checks_the_folder_once_typing_pauses(self):
        win = self.wizard()
        win.startButton.click()
        checked = []
        real = core.free_space
        with mock.patch.object(core, "free_space", side_effect=lambda t: checked.append(t) or real(t)):
            for end in range(1, 12):
                win.pathEdit.setText(str(self.root / "Elsewhere" / "FlowBench"[:end]))
            self.assertEqual(checked, [])                 # nothing yet while typing
            self.assertTrue(win.defaultButton.isVisible())
            self.assertTrue(wait_for(lambda: checked, 3000))
            QTest.qWait(500)
        self.assertEqual(checked, [self.root / "Elsewhere" / "FlowBench"])
        win.defaultButton.click()                         # an explicit choice is checked at once
        self.assertFalse(win.defaultButton.isVisible())

    def test_progress_fills_the_logo(self):
        win = self.wizard()
        win.startButton.click()
        win.phase = "installing"
        win.pages.setCurrentWidget(win.progressPage)
        win.busy = True
        win._on_progress(60, "FlowBench.exe")
        win.busy = False
        self.assertEqual(win.percentLabel.text(), "60%")
        self.assertAlmostEqual(win.progressLogo._target, 0.6)
        self.assertIn("Extracting: FlowBench.exe", win.progressDetail.text())

    def test_done_page_shows_the_badge(self):
        win = self.wizard()
        win.startButton.click()
        win.installButton.click()
        self.assertTrue(wait_for(lambda: win.pages.currentWidget() is win.donePage, 10000))
        self.assertTrue(win.doneLogo.has_badge())
        self.assertEqual(win.doneTitle.text(), "FlowBench is installed")
        self.assertIn(str(self.target), win.doneDetail.text())

    def test_welcome_intro_plays_once(self):
        win = self.wizard()
        self.assertFalse(win.heroLogo.intro_done())
        self.assertTrue(win.wordmark.is_animating())
        self.assertTrue(win.clock.running())
        win.startButton.click()                  # leaving finishes the intro at once
        self.assertTrue(win.heroLogo.intro_done())
        self.assertFalse(win.wordmark.is_animating())
        self.assertIsNone(win.startButton.graphicsEffect())
        region = win.dirty_region()
        band = win.background.moving_rect(win.rect()).toAlignedRect()
        self.assertTrue(region.contains(band))
        self.assertFalse(region.intersects(QRect(0, 0, win.width(), win.titleBar.height())))

    def test_animations_off(self):
        win = self.wizard(motion=False)
        self.assertFalse(win.clock.running())
        self.assertTrue(win.heroLogo.intro_done())
        self.assertFalse(win.wordmark.is_animating())
        self.assertIsNone(win.startButton.graphicsEffect())
        win.startButton.click()
        self.assertIsNone(win.locationPage.graphicsEffect())    # no slide-in

    def test_motion_follows_windows_setting(self):
        class Off(FakePlatform):
            def animations_enabled(self):
                return False

        class Broken(FakePlatform):
            def animations_enabled(self):
                raise OSError("no")
        self.assertFalse(gui.motion_enabled(Off(self.root)))
        self.assertTrue(gui.motion_enabled(Broken(self.root)))
        self.assertTrue(gui.motion_enabled(FakePlatform(self.root)))
        self.assertTrue(winplat.animations_enabled())           # not Windows: on

    def test_progress_line_keeps_its_words_and_elides_only_the_file_name(self):
        # Eliding the whole line cut the fixed words too ("Waiting for …nch to
        # exit…") where the font is wider than the label, as on Windows.
        with mock.patch.object(SetupWindow, "start_update", lambda self: None):
            win = SetupWindow(self.payload, self.info, update=True, target=self.target,
                              wait_pid=7, chinese=False, platform=self.platform, resources=ROOT)
        win.show()
        self.addCleanup(win.close)
        win.busy = True
        win.updateDetail.setFixedWidth(120)
        win._on_progress(0, "")
        self.assertEqual(win.updateDetail.text(), "Waiting for FlowBench to exit…")
        name = "plugins/" + "a_rather_long_folder_name/" * 10 + "FlowBench.exe"
        win._on_progress(10, name)
        text = win.updateDetail.text()
        self.assertTrue(text.startswith("Extracting: "), text)
        self.assertIn("…", text)
        self.assertEqual(win.updateDetail.toolTip(), "Extracting: " + name)

    def test_update_window_texts(self):
        with mock.patch.object(SetupWindow, "start_update", lambda self: None):
            win = SetupWindow(self.payload, self.info, update=True, target=self.target,
                              wait_pid=7, chinese=False, platform=self.platform, resources=ROOT)
        win.show()
        self.addCleanup(win.close)
        win.busy = True
        self.assertEqual(win._progress_text(), "Waiting for FlowBench to exit…")
        win._on_progress(0, "")
        self.assertEqual(win.updateDetail.text(), "Waiting for FlowBench to exit…")
        win._on_progress(50, "FlowBench.exe")
        self.assertAlmostEqual(win.updateLogo._target, 0.5)
        win.busy = False
        self.assertEqual(win.titleBar.titleLabel.text(), "FlowBench Update")
        self.assertEqual([text for text in window_texts(win) if CJK.search(text)], [])
        win.set_language(True)
        self.assertIn("正在更新到", win.updateTitle.text())


class UninstallLookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        payload, info = build_payload(self.root)
        self.platform = FakePlatform(self.root)
        self.target = self.root / "Programs" / "FlowBench"
        s = SetupSession(payload, info, self.target, platform=self.platform)
        s.stage()
        s.activate()
        s.finalize()
        self.data = self.root / "AppData" / "FlowBench"
        self.data.mkdir(parents=True)

    def window(self, chinese=False):
        win = UninstallWindow(self.target, data_dir=self.data, chinese=chinese,
                              platform=self.platform, resources=ROOT)
        win.show()
        self.addCleanup(win.close)
        return win

    def test_progress_line_keeps_its_words(self):
        win = self.window()
        win.progressDetail.setFixedWidth(120)
        win._on_progress(90, "")   # past the files: a fixed message only
        self.assertEqual(win.progressDetail.text(), "Removing shortcuts and the Apps entry…")
        win._on_progress(10, "C:/Program Files/FlowBench/" + "deep_folder/" * 12 + "a.dll")
        self.assertTrue(win.progressDetail.text().startswith("Removing: "))
        self.assertIn("…", win.progressDetail.text())

    def test_both_languages(self):
        win = self.window()
        self.assertEqual(win.titleBar.titleLabel.text(), "FlowBench Uninstaller")
        self.assertEqual([text for text in window_texts(win) if CJK.search(text)], [])
        win.removeDataCheck.setChecked(True)
        win.set_language(True)
        self.assertEqual(win.uninstallButton.text(), "卸载")
        self.assertIn("无法恢复", win.dataNote.text())
        self.assertEqual(win.titleBar.titleLabel.text(), "FlowBench 卸载程序")
        win.set_language(False)
        self.assertIn("cannot be undone", win.dataNote.text())

    def test_logo_drains_and_ends_faint_with_the_badge(self):
        win = self.window()
        win.uninstallButton.click()
        self.assertTrue(wait_for(lambda: win.pages.currentWidget() is win.donePage, 10000))
        self.assertTrue(win.doneLogo.has_badge())
        self.assertTrue(win.doneLogo._ghost)
        self.assertEqual(win.progressLogo._liquid, "drain")
        self.assertEqual(win.progressLogo._target, 0.0)      # 100 % removed: empty

    def test_progress_text_and_percent(self):
        win = self.window()
        win.phase = "running"
        win.pages.setCurrentWidget(win.progressPage)
        win._on_progress(40, "FlowBench.exe")
        self.assertEqual(win.percentLabel.text(), "40%")
        self.assertIn("Removing: FlowBench.exe", win.progressDetail.text())
        self.assertAlmostEqual(win.progressLogo._target, 0.6)

    def test_taskbar_icon_follows_theme_and_uses_temp_cache(self):
        saved_theme = qconfig.themeMode.value
        self.addCleanup(lambda: setTheme(saved_theme))
        setTheme(Theme.LIGHT)
        applied = []
        cleared = []

        def fake_apply(hwnd, *, dark, ico_path="", relaunch_command="", display_name="", app_id=None):
            applied.append((hwnd, dark, ico_path, app_id))
            return True

        with (
            mock.patch.object(gui, "apply_window_taskbar_properties", side_effect=fake_apply),
            mock.patch.object(gui, "refresh_window_taskbar_button", return_value=True),
            mock.patch.object(gui, "clear_window_taskbar_properties",
                              side_effect=lambda hwnd: cleared.append(hwnd) or True),
            mock.patch.object(gui.InstallerWindow, "_can_sync_windows_taskbar", return_value=True),
            mock.patch.object(gui.InstallerWindow, "_native_hwnd", return_value=0x67890),
        ):
            win = self.window()
            self.assertEqual(applied[-1][3], "FlowBench.Uninstall")
            light_32 = win.windowIcon().pixmap(32, 32).toImage()
            win.toggle_theme()
            self.assertEqual(os.path.basename(win._window_icon_path), "app_logo_dark.png")
            self.assertNotEqual(win.windowIcon().pixmap(32, 32).toImage(), light_32)
            self.assertEqual(applied[-1][3], "FlowBench.Uninstall.Dark")
            self.assertTrue(
                os.path.normcase(os.path.abspath(applied[-1][2])).startswith(
                    os.path.normcase(os.path.abspath(tempfile.gettempdir()))
                ),
                applied[-1][2],
            )
            win.close()
            self.assertEqual(cleared, [0x67890])


class WindowLifetimeTests(unittest.TestCase):
    """A closed window must be freed as soon as nothing refers to it, not
    left to the cyclic garbage collector: that can run on any thread (the
    install worker, a download), and a widget destroyed off the GUI thread
    crashes the process."""

    @classmethod
    def setUpClass(cls):
        app()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.payload, self.info = build_payload(self.root)
        self.platform = FakePlatform(self.root)
        self.target = self.root / "Programs" / "FlowBench"
        theme = qconfig.themeMode.value
        self.addCleanup(lambda: setTheme(theme))

    def assert_freed(self, make, use):
        gc.collect()
        gc.disable()
        try:
            win = make()
            win.show()
            use(win)
            win.close()
            ref = weakref.ref(win)
            del win
            self.assertIsNone(ref(), "the window is only reachable through a reference cycle")
        finally:
            gc.enable()

    def wizard(self, **kwargs):
        return SetupWindow(self.payload, self.info, target=self.target, chinese=False,
                           platform=self.platform, resources=ROOT, **kwargs)

    def test_setup_window_after_using_every_button(self):
        def use(win):
            win.show_language_menu()
            win._language_menu.menuActions()[0].trigger()
            win._language_menu.close()
            win.toggle_theme()
            win.toggle_theme()
            win.startButton.click()
            win.backButton.click()
            win.startButton.click()
            win.installButton.click()
            self.assertTrue(wait_for(lambda: win.pages.currentWidget() is win.donePage, 10000))
        self.assert_freed(self.wizard, use)

    def test_update_window_after_updating(self):
        self.assert_freed(lambda: self.wizard(update=True, wait_pid=1),
                          lambda win: self.assertTrue(wait_for(lambda: not win.isVisible(), 10000)))

    def test_uninstall_window(self):
        session = SetupSession(self.payload, self.info, self.target, platform=self.platform)
        session.stage()
        session.activate()
        session.finalize()

        def use(win):
            win.removeDataCheck.setChecked(True)
            win.set_language(True)
            win.removeDataCheck.setChecked(False)
        self.assert_freed(lambda: UninstallWindow(self.target, data_dir=self.root / "AppData" / "FlowBench",
                                                  chinese=False, platform=self.platform, resources=ROOT),
                          use)


class FreeSpaceTests(unittest.TestCase):
    def test_free_space_walks_up_to_an_existing_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = core.free_space(Path(tmp))
            self.assertIsInstance(base, int)
            deep = core.free_space(Path(tmp) / "not" / "there" / "FlowBench")
            self.assertIsInstance(deep, int)
            self.assertAlmostEqual(deep, base, delta=64 * 1024 ** 2)
        self.assertIsNone(core.free_space(Path("relative/FlowBench")))

    def test_size_text(self):
        self.assertEqual(gui.size_text(412 * 1024 ** 2), "412 MB")
        self.assertEqual(gui.size_text(5 * 1024 ** 3 // 2), "2.5 GB")
        self.assertEqual(gui.size_text(10), "1 MB")


if __name__ == "__main__":
    unittest.main()
