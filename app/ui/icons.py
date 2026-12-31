"""自定义主题适配 Fluent SVG 图标（协同测试多屏图标、服务器机架图标、监控面板脉搏图标、Win11 手机图标）。"""
import hashlib
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QEvent, QObject, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QIcon, QPainter
from PySide6.QtWidgets import QApplication
import shiboken6
from qfluentwidgets import FluentIcon, FluentIconBase, Theme
from qfluentwidgets.common.icon import SvgIconEngine, drawSvgIcon, getIconColor

_SVG_CACHE_DIR = Path(tempfile.gettempdir()) / "flowbench_svg_icons"


class SvgFluentIcon(FluentIconBase):
    """基于内联 SVG 模板的 Fluent 图标，自动随深浅主题切换颜色。"""

    def __init__(self, svg_template: str):
        super().__init__()
        self._svg_template = svg_template
        self._cache_key = hashlib.sha256(svg_template.encode("utf-8")).hexdigest()[:16]

    def path(self, theme=Theme.AUTO) -> str:
        """返回缓存的真实 .svg 路径，使 RoundMenu / Action / Icon 等判定图标非空。"""
        color = self._resolve_color(theme)
        tag = "white" if color == "#ffffff" else "black"
        file_path = _SVG_CACHE_DIR / f"{self._cache_key}_{tag}.svg"
        if not file_path.is_file():
            try:
                _SVG_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                tmp_path = _SVG_CACHE_DIR / f".{self._cache_key}_{tag}.{os.getpid()}.tmp"
                tmp_path.write_text(self.svg(theme, color), encoding="utf-8")
                os.replace(tmp_path, file_path)
            except OSError:
                if not file_path.is_file():
                    return ""
        return str(file_path)

    @staticmethod
    def _resolve_color(theme=Theme.AUTO, color=None) -> str:
        if color is not None:
            return QColor(color).name()
        return "#ffffff" if getIconColor(theme) == "white" else "#000000"

    def svg(self, theme=Theme.AUTO, color=None) -> str:
        return self._svg_template.format(color=self._resolve_color(theme, color))

    def icon(self, theme=Theme.AUTO, color: QColor = None) -> QIcon:
        return QIcon(SvgIconEngine(self.svg(theme, color)))

    def render(self, painter, rect, theme=Theme.AUTO, indexes=None, *args, **attributes):
        color = attributes.get("stroke") or attributes.get("fill")
        if color is None and args and isinstance(args[0], dict):
            color = args[0].get("stroke") or args[0].get("fill")
        drawSvgIcon(self.svg(theme, color).encode("utf-8"), painter, rect)


# 协同测试：双显示器叠放图标（前景带底座显示器 + 右上角背景屏幕轮廓）
COLLAB_ICON = SvgFluentIcon(
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16"'
    ' fill="none" stroke="{color}" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M 4.5 2.9 V 2.4 A 0.9 0.9 0 0 1 5.4 1.5 H 14.4 A 0.9 0.9 0 0 1 15.3 2.4 V 8.1 A 0.9 0.9 0 0 1 14.4 9.0 H 13.7"/>'
    '<rect x="0.7" y="4.5" width="10.8" height="7.5" rx="0.9" ry="0.9"/>'
    '<line x1="4.9" y1="12.0" x2="4.9" y2="14.5"/>'
    '<line x1="7.3" y1="12.0" x2="7.3" y2="14.5"/>'
    '<line x1="3.6" y1="14.5" x2="8.6" y2="14.5"/>'
    '</svg>'
)

# 服务器节点：双层横向机架单元图标（每层左侧带指示灯短条）
SERVER_ICON = SvgFluentIcon(
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16"'
    ' fill="none" stroke="{color}" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="1.5" y="2.5" width="13.0" height="4.0" rx="1.1" ry="1.1"/>'
    '<line x1="3.5" y1="4.5" x2="4.6" y2="4.5" stroke-width="1.25"/>'
    '<rect x="1.5" y="9.5" width="13.0" height="4.0" rx="1.1" ry="1.1"/>'
    '<line x1="3.5" y1="11.5" x2="4.6" y2="11.5" stroke-width="1.25"/>'
    '</svg>'
)

# 监控面板：带心电/监控波形的显示器与三角支架图标
MONITOR_ICON = SvgFluentIcon(
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16"'
    ' fill="none" stroke="{color}" stroke-width="1.15" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="0.7" y="1.0" width="14.6" height="10.8" rx="2.0" ry="2.0"/>'
    '<path d="M 3.9 6.3 H 5.5 L 6.7 4.0 L 8.2 8.7 L 9.6 6.2 H 12.1"/>'
    '<path d="M 4.9 14.9 L 8.0 11.8 L 11.1 14.9"/>'
    '<line x1="3.0" y1="14.9" x2="13.0" y2="14.9"/>'
    '</svg>'
)

# 安卓伴侣应用：Windows 11 风格智能手机图标（来自 phone-win11.svg，适配 20px 卡片图标）
PHONE_WIN11_ICON = SvgFluentIcon(
    '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="1.75 1.75 16.5 16.5"'
    ' fill="none" stroke="{color}" stroke-width="1.15">'
    '<rect x="5.5" y="2.5" width="9" height="15" rx="2"/>'
    '<circle cx="10" cy="4.5" r=".75" fill="{color}" stroke="none"/>'
    '<path d="M8.5 15.5h3" stroke-linecap="round"/>'
    '</svg>'
)


class AnimatedMenuButtonIcon(FluentIconBase):
    """Windows 11 风格三横导航菜单图标：三条水平线可按 ``bar_scale`` 居中收缩与回弹。"""

    def __init__(self, bar_scale: float = 1.0):
        super().__init__()
        self.bar_scale = float(bar_scale)

    def path(self, theme=Theme.AUTO) -> str:
        return FluentIcon.MENU.path(theme)

    def render(self, painter, rect, theme=Theme.AUTO, indexes=None, *args, **attributes):
        color = attributes.get("stroke") or attributes.get("fill")
        if color is None and args and isinstance(args[0], dict):
            color = args[0].get("stroke") or args[0].get("fill")
        fill = QColor(color) if color is not None else QColor(
            "#ffffff" if getIconColor(theme) == "white" else "#000000"
        )
        r = QRectF(rect)
        w, h = r.width(), r.height()
        if w <= 0 or h <= 0:
            return
        scale = max(0.2, min(1.2, float(self.bar_scale)))
        bar_w = w * scale
        bar_h = max(1.0, h / 16.0)
        radius = bar_h / 2.0
        x = r.center().x() - bar_w / 2.0

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        for frac in (3.0 / 16.0, 8.0 / 16.0, 13.0 / 16.0):
            y = r.top() + h * frac - bar_h / 2.0
            painter.drawRoundedRect(QRectF(x, y, bar_w, bar_h), radius, radius)
        painter.restore()


class MenuButtonAnimator(QObject):
    """为侧边栏三横菜单按钮提供 Win11 风格的按下横向收缩、松手平滑回弹动效。"""

    REST_SCALE = 1.0
    PRESSED_SCALE = 0.56
    PRESS_DURATION_MS = 115
    RELEASE_DURATION_MS = 155

    def __init__(self, button, enabled: bool = True):
        super().__init__(button)
        self._button = button
        self._icon = AnimatedMenuButtonIcon(self.REST_SCALE)
        self._enabled = bool(enabled)
        self._is_pressed = False
        self._rebound_pending = False

        self._ani = QVariantAnimation(self)
        self._ani.valueChanged.connect(self._on_value_changed)
        self._ani.finished.connect(self._on_finished)

        button.setIcon(self._icon)
        button.installEventFilter(self)

    @property
    def icon(self) -> AnimatedMenuButtonIcon:
        return self._icon

    @property
    def bar_scale(self) -> float:
        return self._icon.bar_scale

    def set_enabled(self, enabled: bool):
        self._enabled = bool(enabled)
        if not self._enabled:
            self._is_pressed = False
            self._rebound_pending = False
            self._ani.stop()
            self._set_scale(self.REST_SCALE)

    def _set_scale(self, value: float):
        self._icon.bar_scale = float(value)
        if shiboken6.isValid(self._button):
            self._button.update()

    def _animate_to(self, target: float, duration_ms: int):
        cur = self._icon.bar_scale
        self._ani.stop()
        if abs(cur - target) < 0.005:
            self._set_scale(target)
            return
        self._ani.setStartValue(cur)
        self._ani.setEndValue(float(target))
        self._ani.setDuration(max(1, int(duration_ms)))
        self._ani.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._ani.start()

    def _on_value_changed(self, value):
        self._set_scale(float(value))

    def _on_finished(self):
        if self._rebound_pending:
            self._rebound_pending = False
            if self._enabled and not self._is_pressed:
                self._animate_to(self.REST_SCALE, self.RELEASE_DURATION_MS)

    def _release(self):
        if not self._is_pressed:
            return
        self._is_pressed = False
        if not self._enabled:
            self._rebound_pending = False
            self._ani.stop()
            self._set_scale(self.REST_SCALE)
            return
        # On a quick tap, finish squeezing briefly to PRESSED_SCALE before
        # rebounding so the tactile press-and-release pulse always reads clearly.
        if (
            self._ani.state() == QAbstractAnimation.State.Running
            and self._icon.bar_scale > self.PRESSED_SCALE + 0.08
        ):
            self._rebound_pending = True
        else:
            self._rebound_pending = False
            self._animate_to(self.REST_SCALE, self.RELEASE_DURATION_MS)

    def eventFilter(self, obj, event):
        if obj is not self._button or not shiboken6.isValid(self._button):
            return super().eventFilter(obj, event)

        etype = event.type()
        if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            if self._button.isEnabled():
                self._is_pressed = True
                self._rebound_pending = False
                if self._enabled:
                    self._animate_to(self.PRESSED_SCALE, self.PRESS_DURATION_MS)
        elif etype == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            self._release()
        elif etype == QEvent.Type.Leave:
            if self._is_pressed and not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
                self._release()
        elif etype in (QEvent.Type.Hide, QEvent.Type.WindowDeactivate):
            if self._is_pressed:
                self._is_pressed = False
                self._rebound_pending = False
                self._ani.stop()
                self._set_scale(self.REST_SCALE)
        elif etype == QEvent.Type.EnabledChange and not self._button.isEnabled():
            self._is_pressed = False
            self._rebound_pending = False
            self._ani.stop()
            self._set_scale(self.REST_SCALE)

        return super().eventFilter(obj, event)
