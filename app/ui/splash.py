"""启动画面（Splash Screen）：带进度条的圆角启动加载页，支持深色/浅色主题。"""
import json
import os
import sys

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF, QPropertyAnimation, QEasingCurve, Property, QEventLoop
from PySide6.QtGui import (QPainter, QPixmap, QFont, QColor, QBrush,
                            QLinearGradient, QRadialGradient, QPainterPath)
from PySide6.QtWidgets import QApplication, QWidget

from app.services.version import APP_VERSION
from app.ui.i18n import L

SPLASH_W = 520
SPLASH_H = 380
RADIUS = 18
_LOGO_CACHE = {}


def _read_saved_theme() -> bool:
    """快速读取保存的主题设置。返回True=深色。"""
    import tempfile
    candidates = [
        os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "FlowBench", "settings.json"),
        os.path.join(tempfile.gettempdir(), "FlowBench", "settings.json"),
    ]
    for path in candidates:
        try:
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                # Treat only the explicit dark value as dark.  A corrupted or
                # future theme value should fall back to the same light default as
                # AppSettings, rather than unexpectedly flashing a dark splash.
                return data.get("theme") == "dark"
        except Exception:
            continue
    return False  # 默认浅色


def _resource_path(rel: str) -> str:
    """兼容 PyInstaller 打包的资源路径。"""
    if getattr(sys, "_MEIPASS", None):
        return os.path.join(sys._MEIPASS, rel)
    base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, rel)


def _render_content(progress=0.0, status_text="", shimmer_pos=-0.3, dark=True) -> QPixmap:
    """渲染启动画面内容（不含圆角，由窗口蒙版负责圆角裁剪）。"""
    pm = QPixmap(SPLASH_W, SPLASH_H)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)

    w, h = SPLASH_W, SPLASH_H

    # 创建圆角路径裁剪整个内容区
    content_path = QPainterPath()
    content_path.addRoundedRect(0, 0, w, h, RADIUS, RADIUS)
    p.setClipPath(content_path)

    if dark:
        # === 深色主题 ===
        bg_top = QColor(32, 36, 54)
        bg_bottom = QColor(18, 20, 32)
        glow_color1 = QColor(0, 130, 230, 70)
        glow_color2 = QColor(0, 120, 212, 35)
        line_color = QColor(255, 255, 255, 40)
        name_color = QColor(255, 255, 255)
        sub_color = QColor(130, 140, 165)
        track_color = QColor(255, 255, 255, 22)
        pct_color = QColor(150, 160, 185)
        status_color = QColor(180, 190, 210)
        ver_color = QColor(150, 160, 185)
        icon_color = QColor(0, 120, 212)
        fill_start = QColor(0, 150, 255)
        fill_end = QColor(0, 110, 215)
        hl_color = QColor(255, 255, 255, 90)
        shimmer_color = QColor(255, 255, 255, 100)
    else:
        # === 浅色主题 ===
        bg_top = QColor(250, 251, 255)
        bg_bottom = QColor(238, 242, 250)
        glow_color1 = QColor(0, 120, 212, 30)
        glow_color2 = QColor(0, 100, 200, 18)
        line_color = QColor(0, 0, 0, 20)
        name_color = QColor(30, 35, 50)
        sub_color = QColor(100, 110, 130)
        track_color = QColor(0, 0, 0, 15)
        pct_color = QColor(95, 105, 125)
        status_color = QColor(70, 80, 100)
        ver_color = QColor(105, 115, 135)
        icon_color = QColor(0, 120, 212)
        fill_start = QColor(0, 140, 255)
        fill_end = QColor(0, 100, 200)
        hl_color = QColor(255, 255, 255, 120)
        shimmer_color = QColor(255, 255, 255, 140)

    # 渐变背景
    grad = QLinearGradient(0, 0, 0, h)
    grad.setColorAt(0, bg_top)
    grad.setColorAt(1, bg_bottom)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(grad))
    p.drawRoundedRect(0, 0, w, h, RADIUS, RADIUS)

    # 右上角光晕
    glow = QRadialGradient(QPointF(w - 50, 40), 220)
    glow.setColorAt(0, glow_color1)
    glow.setColorAt(1, QColor(glow_color1.red(), glow_color1.green(), glow_color1.blue(), 0))
    p.setBrush(QBrush(glow))
    p.drawRoundedRect(0, 0, w, h, RADIUS, RADIUS)

    # 左下角光晕
    glow2 = QRadialGradient(QPointF(50, h - 80), 160)
    glow2.setColorAt(0, glow_color2)
    glow2.setColorAt(1, QColor(glow_color2.red(), glow_color2.green(), glow_color2.blue(), 0))
    p.setBrush(QBrush(glow2))
    p.drawRoundedRect(0, 0, w, h, RADIUS, RADIUS)

    # 顶部高光细线
    line_grad = QLinearGradient(0, 0, w, 0)
    line_grad.setColorAt(0, QColor(line_color.red(), line_color.green(), line_color.blue(), 0))
    line_grad.setColorAt(0.3, line_color)
    line_grad.setColorAt(0.7, line_color)
    line_grad.setColorAt(1, QColor(line_color.red(), line_color.green(), line_color.blue(), 0))
    p.setBrush(QBrush(line_grad))
    p.drawRect(12, 2, w - 24, 1)

    # Logo（按路径缓存缩放结果，避免每帧从磁盘重复解码 1024x1024 PNG）
    logo_path = _resource_path("app_logo_dark.png" if dark else "app_logo.png")
    logo_drawn = False
    logo_size = 110
    scaled = _LOGO_CACHE.get(logo_path)
    if scaled is None and os.path.exists(logo_path):
        try:
            logo = QPixmap(logo_path)
            if not logo.isNull():
                scaled = logo.scaled(logo_size, logo_size,
                                     Qt.KeepAspectRatio, Qt.SmoothTransformation)
                _LOGO_CACHE[logo_path] = scaled
        except Exception:
            scaled = None
    if scaled is not None and not scaled.isNull():
        logo_y = 50
        p.drawPixmap(int((w - scaled.width()) / 2), logo_y, scaled)
        logo_drawn = True

    if not logo_drawn:
        icon_font = QFont("Segoe UI", 58, QFont.Bold)
        p.setFont(icon_font)
        p.setPen(icon_color)
        p.drawText(0, 45, w, 130, Qt.AlignCenter, "F")
        name_y = 190
    else:
        name_y = 180

    # 应用名称
    name_font = QFont("Segoe UI", 26, QFont.DemiBold)
    p.setFont(name_font)
    p.setPen(name_color)
    p.drawText(0, name_y, w, 44, Qt.AlignCenter, "FlowBench")

    # 副标题
    sub_font = QFont("Segoe UI", 9)
    p.setFont(sub_font)
    p.setPen(sub_color)
    p.drawText(0, name_y + 48, w, 20, Qt.AlignCenter,
               L("网络压力测试与性能监控", "Network Stress Testing & Performance Monitoring"))

    # 进度条
    bar_margin_x = 70
    bar_width = w - bar_margin_x * 2
    bar_height = 5
    bar_y = h - 80

    # 进度条轨道（背景）
    track_rect = QRectF(bar_margin_x, bar_y, bar_width, bar_height)
    p.setPen(Qt.NoPen)
    p.setBrush(track_color)
    p.drawRoundedRect(track_rect, bar_height / 2, bar_height / 2)

    # 进度条填充
    fill_width = bar_width * (progress / 100.0)
    if fill_width > 0.5:
        fill_rect = QRectF(bar_margin_x, bar_y, fill_width, bar_height)
        fill_grad = QLinearGradient(bar_margin_x, bar_y, bar_margin_x + fill_width, bar_y)
        fill_grad.setColorAt(0, fill_start)
        fill_grad.setColorAt(1, fill_end)
        p.setBrush(QBrush(fill_grad))
        p.drawRoundedRect(fill_rect, bar_height / 2, bar_height / 2)

        # 顶部高光
        hl_rect = QRectF(bar_margin_x + 3, bar_y + 1, max(0, fill_width - 6), 1)
        hl_grad = QLinearGradient(hl_rect.left(), 0, hl_rect.right(), 0)
        hl_grad.setColorAt(0, QColor(hl_color.red(), hl_color.green(), hl_color.blue(), 0))
        hl_grad.setColorAt(0.5, hl_color)
        hl_grad.setColorAt(1, QColor(hl_color.red(), hl_color.green(), hl_color.blue(), 0))
        p.setBrush(QBrush(hl_grad))
        p.drawRect(hl_rect)

        # 流光扫光
        if progress < 100:
            shimmer_rel = shimmer_pos
            shimmer_x = bar_margin_x + fill_width * shimmer_rel
            sw = 80.0
            sx = max(bar_margin_x, shimmer_x - sw / 2)
            sw_clamped = min(sw, bar_margin_x + fill_width - sx)
            if sw_clamped > 0:
                sh_rect = QRectF(sx, bar_y, sw_clamped, bar_height)
                sh_grad = QLinearGradient(sh_rect.left(), bar_y, sh_rect.right(), bar_y)
                sh_grad.setColorAt(0, QColor(shimmer_color.red(), shimmer_color.green(), shimmer_color.blue(), 0))
                sh_grad.setColorAt(0.5, shimmer_color)
                sh_grad.setColorAt(1, QColor(shimmer_color.red(), shimmer_color.green(), shimmer_color.blue(), 0))
                p.setBrush(QBrush(sh_grad))
                clip = QPainterPath()
                clip.addRoundedRect(fill_rect, bar_height / 2, bar_height / 2)
                p.setClipPath(clip)
                p.drawRoundedRect(sh_rect, bar_height / 2, bar_height / 2)
                p.setClipping(False)
                # 重置裁剪
                p.setClipPath(content_path)

    # 进度百分比
    pct_font = QFont("Segoe UI", 9)
    p.setFont(pct_font)
    p.setPen(pct_color)
    p.drawText(bar_margin_x, bar_y - 24, bar_width, 20,
               Qt.AlignRight | Qt.AlignVCenter, f"{int(progress)}%")

    # 状态文字（右侧预留百分比宽度，避免长文本重叠）
    if status_text:
        status_font = QFont("Segoe UI", 9)
        p.setFont(status_font)
        p.setPen(status_color)
        p.drawText(bar_margin_x, bar_y - 24, max(0, bar_width - 46), 20,
                   Qt.AlignLeft | Qt.AlignVCenter, status_text)

    # 版本号
    ver_font = QFont("Segoe UI", 8)
    p.setFont(ver_font)
    p.setPen(ver_color)
    p.drawText(0, h - 24, w - 18, 18, Qt.AlignRight | Qt.AlignVCenter, f"v{APP_VERSION}")

    p.end()
    return pm


class SplashScreen(QWidget):
    """带品牌 Logo、进度条和加载状态文字的圆角启动画面，支持深色/浅色主题。

    继承 QWidget（而非 QSplashScreen）+ WA_TranslucentBackground：
    一方面避免 Qt6 Windows 下 QSplashScreen.show() 额外的 ~1s 阻塞，
    另一方面借助 Alpha 通道获得更平滑的抗锯齿圆角边缘。
    """

    def __init__(self, dark=True):
        super().__init__(None)
        self._dark = dark
        self._progress = 0.0
        self._target_progress = 0
        self._status_text = ""
        self._shimmer_pos = -0.3
        self._main_win = None
        self._pixmap = _render_content(self._progress, self._status_text, self._shimmer_pos, self._dark)

        self.setFixedSize(SPLASH_W, SPLASH_H)
        # 设置窗口标志：无边框 + 始终在最前 + SplashScreen（不占任务栏）
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.SplashScreen)
        # 启用透明背景，直接由 QPainter 抗锯齿绘制圆角
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, False)

        # 居中到屏幕
        screen = QApplication.primaryScreen()
        if screen:
            sg = screen.availableGeometry()
            self.move(
                (sg.width() - SPLASH_W) // 2 + sg.x(),
                (sg.height() - SPLASH_H) // 2 + sg.y()
            )

        # 流光动画定时器（30fps；在 show() 之后再启动，避免首次显示前陷入重绘队列）
        self._shimmer_timer = QTimer(self)
        self._shimmer_timer.timeout.connect(self._on_tick)
        self._updating_pixmap = False
        self._closed = False

    def setPixmap(self, pm: QPixmap):
        self._pixmap = pm
        self.update()

    def pixmap(self) -> QPixmap:
        return self._pixmap

    def paintEvent(self, event):
        if not self._pixmap.isNull():
            p = QPainter(self)
            p.drawPixmap(0, 0, self._pixmap)
            p.end()

    def start_animation(self):
        """启动流光扫光动画（仅在窗口可见后调用）。"""
        if not self._closed and not self._shimmer_timer.isActive():
            self._shimmer_timer.start(33)

    def set_dark(self, dark: bool):
        """切换主题（深色/浅色），立即重绘。"""
        if self._dark != dark:
            self._dark = dark
            self._update_pixmap()

    def _on_tick(self):
        """每一帧更新流光位置并重绘。"""
        if self._closed or not self.isVisible():
            return
        self._shimmer_pos += 0.024
        if self._shimmer_pos > 1.3:
            self._shimmer_pos = -0.3
        self._update_pixmap()

    def _update_pixmap(self):
        """更新显示的 pixmap。禁止在此调用 processEvents，否则会触发定时器重入风暴。"""
        if self._closed or self._updating_pixmap:
            return
        self._updating_pixmap = True
        try:
            pm = _render_content(self._progress, self._status_text, self._shimmer_pos, self._dark)
            self.setPixmap(pm)
        finally:
            self._updating_pixmap = False

    def set_progress(self, percent: int, text: str = "", *, flush: bool = True):
        """设置进度条百分比和状态文字，并立即刷新启动画面。"""
        if self._closed:
            return
        self._target_progress = max(0, min(100, percent))
        if text:
            self._status_text = text

        if not hasattr(self, '_prog_anim') or self._prog_anim is None:
            self._prog_anim = QPropertyAnimation(self, b"_progress_val", self)
            self._prog_anim.setEasingCurve(QEasingCurve.OutCubic)
            self._prog_anim.setDuration(220)
            self._prog_anim.valueChanged.connect(lambda _: self._update_pixmap())
        # 先推进部分进度并立即绘制当前文字，避免在同步耗时操作前界面停留在 0%
        if self._progress < self._target_progress:
            self._progress = max(self._progress, self._target_progress - 4.0)
        else:
            self._progress = float(self._target_progress)
        self._update_pixmap()
        self.repaint()
        if flush:
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
        self._prog_anim.stop()
        self._prog_anim.setStartValue(self._progress)
        self._prog_anim.setEndValue(float(self._target_progress))
        self._prog_anim.start()

    def _get_progress_val(self):
        return self._progress

    def _set_progress_val(self, val):
        self._progress = val

    _progress_val = Property(float, _get_progress_val, _set_progress_val)

    def show_message(self, text: str):
        """兼容旧接口：仅更新文字。"""
        self._status_text = text
        self._update_pixmap()
        self.repaint()

    def finish_with_window(self, main_window):
        """记录主窗口引用，准备关闭。"""
        self._main_win = main_window

    def finish_splash(self):
        """完成启动：关闭启动画面（主窗口由调用方负责显示）。"""
        self._closed = True
        self._shimmer_timer.stop()
        if hasattr(self, '_prog_anim') and self._prog_anim and self._prog_anim.state() == QPropertyAnimation.Running:
            self._prog_anim.stop()
        self.close()


def create_splash(dark=None) -> SplashScreen:
    """创建并显示启动画面。dark=None时自动读取保存的主题设置。"""
    if dark is None:
        dark = _read_saved_theme()
    splash = SplashScreen(dark=dark)
    splash.show()
    splash.repaint()
    QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
    splash.start_animation()
    return splash
