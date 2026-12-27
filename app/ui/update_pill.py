# -*- coding: utf-8 -*-
"""标题栏更新胶囊按钮：后台下载时显示蓝色圆形进度胶囊，完成后点击重启以更新。"""
import math

import shiboken6
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLayout, QPushButton, QSizePolicy, QWidget
from qfluentwidgets import isDarkTheme, qconfig, setFont

from app.services.updater import (
    UPDATE_STATE_DOWNLOADING,
    UPDATE_STATE_FAILED,
    UPDATE_STATE_IDLE,
    UPDATE_STATE_READY,
    _format_mb,
    format_version_tag,
)
from app.ui.i18n import L


class UpdateTitlePill(QPushButton):
    """Compact blue stadium-pill button embedded in the main window title bar."""

    PILL_HEIGHT = 24
    ICON_SIZE = 12
    PAD_LEFT = 10
    PAD_RIGHT = 11
    ICON_GAP = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("titleBarUpdatePill")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFlat(True)
        self.setFixedHeight(self.PILL_HEIGHT)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

        setFont(self, 12, QFont.DemiBold)

        self._state = UPDATE_STATE_IDLE
        self._tag = ""
        self._percent = None
        self._done_bytes = 0
        self._total_bytes = 0
        self._speed_bps = 0.0
        self._hovered = False
        self._pressed = False
        self._spinner_angle = 0
        self._controller = None
        self._host_widget = None

        self._spin_timer = QTimer(self)
        self._spin_timer.setInterval(40)
        self._spin_timer.timeout.connect(self._advance_spinner)

        qconfig.themeChanged.connect(self._on_theme_changed)
        self.hide()

    def set_host_widget(self, host: QWidget):
        """Optional wrapper widget whose visibility mirrors this pill."""
        self._host_widget = host
        if host is not None:
            host.setVisible(self._state != UPDATE_STATE_IDLE)

    @property
    def state(self) -> str:
        return self._state

    def bind_controller(self, controller):
        """Connect this pill to a ``BackgroundUpdateController``."""
        if self._controller is controller:
            self.sync_from_controller()
            return
        if self._controller is not None:
            try:
                self._controller.stateChanged.disconnect(self.sync_from_controller)
            except (RuntimeError, TypeError):
                pass
            try:
                self._controller.progressChanged.disconnect(self._on_controller_progress)
            except (RuntimeError, TypeError):
                pass
            try:
                self.clicked.disconnect(self._on_clicked)
            except (RuntimeError, TypeError):
                pass
        self._controller = controller
        if controller is None:
            self.set_state(UPDATE_STATE_IDLE)
            return
        controller.stateChanged.connect(self.sync_from_controller)
        controller.progressChanged.connect(self._on_controller_progress)
        self.clicked.connect(self._on_clicked)
        self.sync_from_controller()

    def _on_clicked(self):
        if self._controller is not None:
            self._controller.handle_pill_clicked(self.window())

    def sync_from_controller(self, *_args):
        if not shiboken6.isValid(self):
            return
        ctrl = self._controller
        if ctrl is None:
            self.set_state(UPDATE_STATE_IDLE)
            return
        self.set_state(
            ctrl.state,
            tag=ctrl.tag,
            percent=ctrl.percent,
            done_bytes=ctrl.done_bytes,
            total_bytes=ctrl.total_bytes,
            speed_bps=ctrl.speed_bps,
        )

    def _on_controller_progress(self, done: int, total: int, speed_bps: float):
        if not shiboken6.isValid(self):
            return
        ctrl = self._controller
        if ctrl is None or ctrl.state != UPDATE_STATE_DOWNLOADING:
            return
        pct = max(0, min(100, int(done * 100 / total))) if total > 0 else None
        self.set_state(
            UPDATE_STATE_DOWNLOADING,
            tag=ctrl.tag,
            percent=pct,
            done_bytes=done,
            total_bytes=total,
            speed_bps=speed_bps,
        )

    def set_state(
        self,
        state: str,
        *,
        tag: str = "",
        percent=None,
        done_bytes: int = 0,
        total_bytes: int = 0,
        speed_bps: float = 0.0,
    ):
        self._state = state
        self._tag = str(tag or "").strip()
        self._percent = percent if (isinstance(percent, int) and 0 <= percent <= 100) else None
        self._done_bytes = int(done_bytes or 0)
        self._total_bytes = int(total_bytes or 0)
        self._speed_bps = float(speed_bps or 0.0)

        ver = format_version_tag(self._tag)
        app_ver = f"FlowBench {ver}" if ver else "FlowBench"
        if state == UPDATE_STATE_DOWNLOADING:
            if self._percent is not None:
                text = L(f"正在下载 {self._percent}%", f"Downloading {self._percent}%")
            else:
                text = L("正在下载更新…", "Downloading…")
            speed_txt = f"{_format_mb(int(self._speed_bps))}/s" if self._speed_bps > 0 else ""
            if self._total_bytes > 0:
                prog_line = f"{_format_mb(self._done_bytes)} / {_format_mb(self._total_bytes)}"
                if speed_txt:
                    prog_line += f" · {speed_txt}"
            elif self._done_bytes > 0:
                prog_line = f"{_format_mb(self._done_bytes)}" + (f" · {speed_txt}" if speed_txt else "")
            else:
                prog_line = L("正在连接下载服务器…", "Connecting…")
            tip = L(
                f"正在后台下载 {app_ver}\n{prog_line}\n点击查看下载进度",
                f"Downloading {app_ver} in background\n{prog_line}\nClick to view progress",
            )
            self._set_pill_visible(True)
            self._update_spinner_running()
        elif state == UPDATE_STATE_READY:
            text = L("重启以更新", "Restart to update")
            tip = L(
                f"{app_ver} 已下载完成\n点击重启并安装更新",
                f"{app_ver} is ready\nClick to restart and install update",
            )
            self._spin_timer.stop()
            self._set_pill_visible(True)
        elif state == UPDATE_STATE_FAILED:
            text = L("更新下载失败", "Update failed")
            tip = L(
                f"后台下载 {app_ver} 失败\n点击重试或用浏览器下载",
                f"Background download of {app_ver} failed\nClick to retry or open in browser",
            )
            self._spin_timer.stop()
            self._set_pill_visible(True)
        else:
            text = ""
            tip = ""
            self._spin_timer.stop()
            self._set_pill_visible(False)

        self.setText(text)
        self.setToolTip(tip)
        self.setAccessibleName(text or L("更新状态", "Update status"))
        self.updateGeometry()
        self.adjustSize()
        if self._host_widget is not None and shiboken6.isValid(self._host_widget):
            host_layout = self._host_widget.layout()
            if host_layout is not None:
                host_layout.invalidate()
                host_layout.activate()
            self._host_widget.updateGeometry()
            self._host_widget.adjustSize()
            parent_bar = self._host_widget.parentWidget()
            if parent_bar is not None:
                for attr in ("buttonLayout", "vBoxLayout"):
                    sub = getattr(parent_bar, attr, None)
                    if sub is not None:
                        sub.invalidate()
                if parent_bar.layout() is not None:
                    parent_bar.layout().invalidate()
                    parent_bar.layout().activate()
        self.update()

    def _set_pill_visible(self, visible: bool):
        self.setVisible(visible)
        if self._host_widget is not None and shiboken6.isValid(self._host_widget):
            self._host_widget.setVisible(visible)

    def _update_spinner_running(self):
        if self._state == UPDATE_STATE_DOWNLOADING and self.isVisible():
            if not self._spin_timer.isActive():
                self._spin_timer.start()
        else:
            self._spin_timer.stop()

    def _advance_spinner(self):
        if not shiboken6.isValid(self):
            return
        if self._state != UPDATE_STATE_DOWNLOADING or not self.isVisible():
            self._spin_timer.stop()
            return
        self._spinner_angle = (self._spinner_angle + 12) % 360
        self.update()

    def _on_theme_changed(self, *_args):
        if shiboken6.isValid(self):
            self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._update_spinner_running()

    def hideEvent(self, event):
        self._spin_timer.stop()
        super().hideEvent(event)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def _content_width(self) -> int:
        text = self.text()
        if not text:
            return self.ICON_SIZE
        fm = self.fontMetrics()
        text_w = max(fm.horizontalAdvance(text), fm.boundingRect(text).width()) + 2
        return self.ICON_SIZE + self.ICON_GAP + text_w

    def sizeHint(self) -> QSize:
        width = self.PAD_LEFT + self._content_width() + self.PAD_RIGHT
        return QSize(max(92, width), self.PILL_HEIGHT)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def _colors(self):
        dark = bool(isDarkTheme())
        if self._state == UPDATE_STATE_FAILED:
            if dark:
                bg = QColor("#B91C1C") if self._pressed else (QColor("#EF4444") if self._hovered else QColor("#DC2626"))
            else:
                bg = QColor("#991F14") if self._pressed else (QColor("#B32517") if self._hovered else QColor("#C42B1C"))
            return bg, bg, QColor(255, 255, 255, 65)
        if self._state == UPDATE_STATE_DOWNLOADING:
            if dark:
                base = QColor("#172E6E") if self._pressed else (QColor("#1D4ED8") if self._hovered else QColor("#1E3A8A"))
                fill = QColor("#2563EB") if self._pressed else (QColor("#60A5FA") if self._hovered else QColor("#3B82F6"))
            else:
                base = QColor("#103D78") if self._pressed else (QColor("#1C5CB0") if self._hovered else QColor("#164E96"))
                fill = QColor("#005A9E") if self._pressed else (QColor("#1084E0") if self._hovered else QColor("#0078D4"))
            return base, fill, QColor(255, 255, 255, 65)
        # UPDATE_STATE_READY (crisp vibrant blue capsule)
        if dark:
            bg = QColor("#1D4ED8") if self._pressed else (QColor("#3B82F6") if self._hovered else QColor("#2563EB"))
        else:
            bg = QColor("#005A9E") if self._pressed else (QColor("#106EBE") if self._hovered else QColor("#0078D4"))
        return bg, bg, QColor(255, 255, 255, 80)

    def paintEvent(self, _event):
        if self._state == UPDATE_STATE_IDLE:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        radius = rect.height() / 2.0
        capsule = QPainterPath()
        capsule.addRoundedRect(rect, radius, radius)

        base_color, fill_color, border_color = self._colors()

        # Base rounded capsule
        painter.fillPath(capsule, base_color)

        # Live download progress fill clipped inside the capsule
        if self._state == UPDATE_STATE_DOWNLOADING and self._percent is not None and self._percent > 0:
            painter.save()
            painter.setClipPath(capsule)
            fill_w = rect.width() * (self._percent / 100.0)
            painter.fillRect(QRectF(rect.left(), rect.top(), fill_w, rect.height()), fill_color)
            painter.restore()

        # Subtle highlight outline
        painter.setPen(QPen(border_color, 1.0))
        painter.drawPath(capsule)

        # Left circular status icon (centered horizontally if pill hits min width)
        content_w = self._content_width()
        natural_w = self.PAD_LEFT + content_w + self.PAD_RIGHT
        extra_x = max(0.0, (self.width() - natural_w) / 2.0)
        icon_x = self.PAD_LEFT + extra_x
        icon_y = (self.height() - self.ICON_SIZE) / 2.0
        icon_rect = QRectF(icon_x, icon_y, self.ICON_SIZE, self.ICON_SIZE)
        fg = QColor("#FFFFFF")

        if self._state == UPDATE_STATE_DOWNLOADING:
            # Subtle track ring + rotating white arc
            painter.setPen(QPen(QColor(255, 255, 255, 80), 1.8, Qt.SolidLine, Qt.RoundCap))
            painter.drawEllipse(icon_rect)
            painter.setPen(QPen(fg, 1.8, Qt.SolidLine, Qt.RoundCap))
            start_angle = int((-self._spinner_angle) * 16)
            painter.drawArc(icon_rect, start_angle, 230 * 16)
        elif self._state == UPDATE_STATE_READY:
            # Crisp circular restart arrow (clockwise arrow ending at ~30 deg)
            pen = QPen(fg, 1.7, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(pen)
            painter.drawArc(icon_rect, 30 * 16, 285 * 16)
            cx = icon_rect.center().x()
            cy = icon_rect.center().y()
            r = icon_rect.width() / 2.0
            rad = math.radians(30)
            tip = QPointF(cx + r * math.cos(rad) + 0.4, cy - r * math.sin(rad) + 0.8)
            p1 = QPointF(tip.x() - 3.8, tip.y())
            p2 = QPointF(tip.x(), tip.y() - 3.8)
            painter.setBrush(fg)
            painter.setPen(Qt.NoPen)
            painter.drawPolygon(QPolygonF([tip, p1, p2]))
        elif self._state == UPDATE_STATE_FAILED:
            painter.setPen(QPen(fg, 1.5))
            painter.drawEllipse(icon_rect)
            cx = icon_rect.center().x()
            painter.setPen(QPen(fg, 1.6, Qt.SolidLine, Qt.RoundCap))
            painter.drawLine(QPointF(cx, icon_rect.top() + 3.0), QPointF(cx, icon_rect.top() + 6.6))
            painter.setBrush(fg)
            painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPointF(cx, icon_rect.bottom() - 2.6), 1.0, 1.0)

        # Label text
        text_left = icon_x + self.ICON_SIZE + self.ICON_GAP
        text_rect = QRectF(text_left, 0, self.width() - text_left - self.PAD_RIGHT, self.height())
        painter.setPen(fg)
        painter.setFont(self.font())
        painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, self.text())


def attach_title_bar_update_pill(window) -> UpdateTitlePill:
    """Embed an ``UpdateTitlePill`` into ``window.titleBar`` just left of minBtn."""
    title_bar = getattr(window, "titleBar", None)
    if title_bar is None:
        return UpdateTitlePill(window)

    host = QWidget(title_bar)
    host.setObjectName("titleBarUpdatePillHost")
    host.setAttribute(Qt.WA_TranslucentBackground, True)
    host.setStyleSheet("background: transparent;")
    host.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
    host_layout = QHBoxLayout(host)
    host_layout.setContentsMargins(0, 4, 8, 0)
    host_layout.setSpacing(0)
    host_layout.setSizeConstraint(QLayout.SetFixedSize)

    pill = UpdateTitlePill(host)
    pill.set_host_widget(host)
    host_layout.addWidget(pill, 0, Qt.AlignRight | Qt.AlignVCenter)
    host.hide()

    button_layout = getattr(title_bar, "buttonLayout", None)
    if button_layout is not None:
        button_layout.insertWidget(0, host, 0, Qt.AlignTop)
    else:
        hbox = getattr(title_bar, "hBoxLayout", None)
        if hbox is not None:
            min_btn = getattr(title_bar, "minBtn", None)
            idx = hbox.indexOf(min_btn) if min_btn is not None else -1
            if idx >= 0:
                hbox.insertWidget(idx, host, 0, Qt.AlignVCenter)
            else:
                hbox.addWidget(host, 0, Qt.AlignVCenter)

    # Prevent title bar dragging and accidental double-click maximize on the update pill.
    orig_can_drag = getattr(title_bar, "canDrag", None)
    if callable(orig_can_drag):
        def _can_drag(pos, _orig=orig_can_drag, _host=host):
            if shiboken6.isValid(_host) and _host.isVisible() and _host.geometry().contains(pos):
                return False
            return _orig(pos)
        title_bar.canDrag = _can_drag

    orig_dbl_click = getattr(title_bar, "mouseDoubleClickEvent", None)
    if callable(orig_dbl_click):
        def _dbl_click(event, _orig=orig_dbl_click, _host=host):
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            if shiboken6.isValid(_host) and _host.isVisible() and _host.geometry().contains(pos):
                event.ignore()
                return
            _orig(event)
        title_bar.mouseDoubleClickEvent = _dbl_click

    title_bar.updatePill = pill
    title_bar.updatePillHost = host
    return pill
