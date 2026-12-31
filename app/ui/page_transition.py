# -*- coding: utf-8 -*-
"""Windows 11 Settings-style Fluent page transition (EntranceNavigationTransitionInfo).

Matches Windows 11 Settings' crisp, cohesive entrance choreography with zero
brightness jump, border pop, or mid-transition blank frame:
  1. The incoming page title locks in place immediately at the top.
  2. Outgoing body fades out smoothly over ~120 ms in place.
  3. At ~65 ms (overlapping the tail of the fade-out so the viewport never
     blinks empty), the incoming page body glides smoothly upward by 64 px
     as a single cohesive surface over ~355 ms using WinUI's Fluent decelerate
     curve cubic-bezier(0.1, 0.9, 0.2, 1.0) while fading from 0 -> 1 over
     ~180 ms (420 ms total), clipped cleanly beneath the stationary page title.

Rendered through a single HiDPI QPainter overlay composited onto the exact
elevated ``StackedWidget`` surface color (preserving ClearType subpixel text
and ``StackedWidget``'s 10 px top-left rounded corner with 0-RGB handoff delta
in both Light and Dark modes) and zero per-widget opacity effects or animations.
"""
from __future__ import annotations

import shiboken6
from PySide6.QtCore import (
    QAbstractAnimation,
    QCoreApplication,
    QEasingCurve,
    QEvent,
    QPoint,
    QRect,
    QRectF,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QLayout,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import SubtitleLabel, TitleLabel, isDarkTheme, qconfig
from qfluentwidgets.common.animation import FluentAnimation


OUT_DURATION_MS = 120
IN_START_MS = 65
IN_DURATION_MS = 355
IN_FADE_MS = 180
TOTAL_DURATION_MS = IN_START_MS + IN_DURATION_MS
SLIDE_OFFSET_PX = 64.0
_CORNER_RADIUS_PX = 11.5
_CORNER_PATCH_PX = 12


def _window_bg_color(widget: QWidget) -> QColor:
    """Resolve the outer FluentWindow canvas color."""
    win = widget.window() if widget is not None else None
    getter = getattr(win, "_normalBackgroundColor", None)
    if callable(getter):
        try:
            col = getter()
            if isinstance(col, QColor) and col.isValid() and col.alpha() > 0:
                return QColor(col)
        except Exception:
            pass
    return QColor(32, 32, 32) if isDarkTheme() else QColor(240, 244, 249)


def _surface_bg_color(view: QWidget) -> QColor:
    """Resolve the exact elevated StackedWidget content surface color.

    ``FluentWindow`` applies a translucent QSS fill on ``StackedWidget``
    (``rgba(255,255,255,0.0314)`` in Dark mode -> ``#272727`` over ``#202020``;
    ``rgba(255,255,255,0.5)`` in Light mode -> ``#F7F9FC`` over ``#F0F4F9``).
    Sampling a single interior pixel of ``StackedWidget`` rendered onto the
    outer window canvas gives the exact QSS-composited RGB with zero drift.
    """
    base = _window_bg_color(view)
    parent = view.parentWidget() if view is not None else None
    if (
        parent is not None
        and shiboken6.isValid(parent)
        and parent.width() > 32
        and parent.height() > 32
    ):
        try:
            img = QImage(1, 1, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(base)
            painter = QPainter(img)
            # RenderFlag(0) paints only parent's own styled background once
            # (DrawWindowBackground would double-apply WA_StyledBackground QSS).
            parent.render(
                painter,
                QPoint(0, 0),
                QRect(24, 24, 1, 1),
                QWidget.RenderFlag(0),
            )
            painter.end()
            sampled = img.pixelColor(0, 0)
            if sampled.isValid():
                return QColor(sampled.red(), sampled.green(), sampled.blue())
        except Exception:
            pass
    return base


def _grab_top_left_corner_patch(view: QWidget) -> QPixmap | None:
    """Capture StackedWidget's native 10 px top-left rounded border corner.

    ``StackedWidget`` draws ``border-top-left-radius: 10px`` and a 1 px border
    whose inner antialiased curve overlaps the top-left ~10x10 px of ``view``.
    Re-blitting only the pixels outside that rounded corner keeps the overlay
    100% opaque (fast 60 FPS, no background repaints) without squaring off the
    top-left corner during the transition.
    """
    parent = view.parentWidget() if view is not None else None
    if (
        parent is None
        or not shiboken6.isValid(parent)
        or bool(parent.property("isTransparent"))
        or parent.width() < _CORNER_PATCH_PX + 2
        or parent.height() < _CORNER_PATCH_PX + 2
    ):
        return None
    try:
        origin = view.geometry().topLeft()
        dpr = max(1.0, float(view.devicePixelRatioF() or 1.0))
        size = _CORNER_PATCH_PX
        pix = QPixmap(max(1, int(round(size * dpr))), max(1, int(round(size * dpr))))
        pix.setDevicePixelRatio(dpr)
        pix.fill(_window_bg_color(view))
        painter = QPainter(pix)
        parent.render(
            painter,
            QPoint(0, 0),
            QRect(origin.x(), origin.y(), size, size),
            QWidget.RenderFlag(0),
        )
        painter.end()
        return pix
    except Exception:
        return None


def _find_top_title_widget(layout: QLayout):
    """Return a top-level TitleLabel/SubtitleLabel if it leads the layout, else None."""
    if layout is None or layout.count() == 0:
        return None
    item = layout.itemAt(0)
    if item is None:
        return None
    w = item.widget()
    if isinstance(w, (TitleLabel, SubtitleLabel)):
        return w
    sub = item.layout()
    if sub is not None and sub.count() > 0:
        return _find_top_title_widget(sub)
    return None


def detect_header_cut_y(page: QWidget) -> int:
    """Find the Y coordinate right beneath a standard top page title, or 0.

    Built-in FlowBench pages all place their title (``SubtitleLabel`` or
    ``TitleLabel``) at the top of a vertical layout (y ≈ 22..58 px). Returning
    the bottom of that title lets the transition keep the header pinned while
    fading out and gliding up the body underneath, just like Windows 11 Settings.
    Custom plugin pages without a standard top title return 0 so the entire
    page transitions as one cohesive unit.
    """
    if page is None or not shiboken6.isValid(page):
        return 0
    content = page.widget() if isinstance(page, QAbstractScrollArea) else page
    if content is None or not shiboken6.isValid(content):
        return 0
    lay = content.layout()
    if not isinstance(lay, QVBoxLayout) or lay.count() < 2:
        return 0

    title = _find_top_title_widget(lay)
    if title is None or not title.isVisibleTo(content):
        return 0

    top_in_page = title.mapTo(page, QPoint(0, 0)).y()
    bottom_in_page = title.mapTo(page, QPoint(0, title.height())).y()
    if not (0 <= top_in_page <= 44 and 24 <= bottom_in_page <= 88):
        return 0

    # When the leading item is a single horizontal row (e.g. MonitorView's
    # title + Source combo), align the cut to the bottom of that row so the
    # split lands cleanly in whitespace rather than grazing a sibling control.
    first_item = lay.itemAt(0)
    if first_item is not None and first_item.layout() is not None:
        sub_lay = first_item.layout()
        title_row_bottom = bottom_in_page
        for candidate in (sub_lay, sub_lay.itemAt(0).layout() if sub_lay.count() > 0 else None):
            if candidate is None:
                continue
            has_title = any(
                candidate.itemAt(i) is not None and candidate.itemAt(i).widget() is title
                for i in range(candidate.count())
            )
            if has_title:
                row_geom = candidate.geometry()
                if row_geom.isValid():
                    mapped = content.mapTo(page, QPoint(0, row_geom.bottom() + 1)).y()
                    if bottom_in_page <= mapped <= 88:
                        title_row_bottom = mapped
                break
        bottom_in_page = title_row_bottom

    cut_y = bottom_in_page + 2
    return cut_y if 24 <= cut_y <= 92 else 0


def _grab_hi_dpi_snapshot(widget: QWidget, bg_color: QColor) -> QPixmap:
    """Render ``widget`` onto an opaque surface-matched HiDPI QPixmap.

    Uses ``DrawChildren`` alone (unless ``autoFillBackground`` is explicitly
    enabled without ``WA_StyledBackground``) because Qt's ``DrawWindowBackground``
    forces the default light-gray palette fill on plain ``QWidget`` pages like
    ``MarketView`` and third-party plugins, causing a white flash in Dark mode.
    """
    size = widget.size()
    w, h = max(1, size.width()), max(1, size.height())
    dpr = max(1.0, float(widget.devicePixelRatioF() or 1.0))
    pixmap = QPixmap(max(1, int(round(w * dpr))), max(1, int(round(h * dpr))))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(bg_color)
    painter = QPainter(pixmap)
    flags = QWidget.RenderFlag.DrawChildren
    if widget.autoFillBackground() and not widget.testAttribute(
        Qt.WidgetAttribute.WA_StyledBackground
    ):
        flags |= QWidget.RenderFlag.DrawWindowBackground
    widget.render(painter, QPoint(0, 0), QRect(0, 0, w, h), flags)
    painter.end()
    return pixmap


class _TransitionOverlay(QWidget):
    """Lightweight top-most canvas painting the 60 FPS Win11 transition frames."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

        self._old_pix: QPixmap | None = None
        self._new_pix: QPixmap | None = None
        self._corner_pix: QPixmap | None = None
        self._old_cut_y: int = 0
        self._new_cut_y: int = 0
        self._bg_color: QColor = QColor(247, 249, 252)
        self._elapsed_ms: float = 0.0
        self._out_ms: float = float(OUT_DURATION_MS)
        self._in_start_ms: float = float(IN_START_MS)
        self._in_ms: float = float(IN_DURATION_MS)
        self._fade_ms: float = float(IN_FADE_MS)
        self._slide_px: float = float(SLIDE_OFFSET_PX)

        self._out_curve = QEasingCurve(QEasingCurve.Type.Linear)
        self._in_slide_curve = FluentAnimation.createBezierCurve(0.1, 0.9, 0.2, 1.0)
        self._in_fade_curve = QEasingCurve(QEasingCurve.Type.OutCubic)

        # Clip mask covering ONLY the outer pixels of StackedWidget's 10 px
        # top-left rounded corner (strictly outside the inner arc).
        self._corner_clip = self._build_corner_mask_path(_CORNER_PATCH_PX, _CORNER_RADIUS_PX)
        self.hide()

    @staticmethod
    def _build_corner_mask_path(patch_size: float, radius: float) -> QPainterPath:
        outer = QPainterPath()
        outer.addRect(QRectF(0.0, 0.0, patch_size, patch_size))
        inner = QPainterPath()
        r = min(radius, patch_size)
        inner.moveTo(0.0, r)
        inner.arcTo(0.0, 0.0, 2.0 * r, 2.0 * r, 180.0, -90.0)
        inner.lineTo(patch_size, 0.0)
        inner.lineTo(patch_size, patch_size)
        inner.lineTo(0.0, patch_size)
        inner.closeSubpath()
        return outer.subtracted(inner)

    def configure(
        self,
        *,
        old_pix: QPixmap,
        new_pix: QPixmap,
        corner_pix: QPixmap | None,
        old_cut_y: int,
        new_cut_y: int,
        bg_color: QColor,
        out_ms: float,
        in_start_ms: float,
        in_ms: float,
        fade_ms: float,
        slide_px: float,
    ):
        self._old_pix = old_pix
        self._new_pix = new_pix
        self._corner_pix = corner_pix
        self._old_cut_y = max(0, int(old_cut_y))
        self._new_cut_y = max(0, int(new_cut_y))
        self._bg_color = QColor(bg_color)
        self._out_ms = max(1.0, float(out_ms))
        self._in_start_ms = max(0.0, float(in_start_ms))
        self._in_ms = max(1.0, float(in_ms))
        self._fade_ms = max(1.0, float(fade_ms))
        self._slide_px = float(slide_px)
        self._elapsed_ms = 0.0

    def set_elapsed(self, elapsed_ms: float):
        self._elapsed_ms = max(0.0, float(elapsed_ms))
        self.update()

    def clear(self):
        self._old_pix = None
        self._new_pix = None
        self._corner_pix = None
        self.hide()

    @staticmethod
    def _draw_slice(
        painter: QPainter,
        pixmap: QPixmap,
        src_y: float,
        src_h: float,
        dst_y: float,
        width: float,
    ):
        if src_h <= 0 or width <= 0 or pixmap.isNull():
            return
        dpr = max(1.0, float(pixmap.devicePixelRatio() or 1.0))
        src = QRectF(0.0, src_y * dpr, width * dpr, src_h * dpr)
        dst = QRectF(0.0, dst_y, width, src_h)
        painter.drawPixmap(dst, pixmap, src)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        w = float(self.width())
        h = float(self.height())
        painter.fillRect(self.rect(), self._bg_color)

        old_pix = self._old_pix
        new_pix = self._new_pix
        if new_pix is None or new_pix.isNull():
            painter.end()
            return

        new_cut = min(int(h), self._new_cut_y)
        old_cut = min(int(h), self._old_cut_y)

        # 1. Stationary top page header swaps immediately (matches Win11 Settings).
        if new_cut > 0:
            self._draw_slice(painter, new_pix, 0.0, float(new_cut), 0.0, w)

        t = self._elapsed_ms

        # 2. Outgoing body fades out smoothly (0 -> out_ms).
        if t < self._out_ms and old_pix is not None and not old_pix.isNull():
            p_out = min(1.0, max(0.0, t / self._out_ms))
            alpha_out = max(0.0, 1.0 - self._out_curve.valueForProgress(p_out))
            # If the incoming page has no stationary header, fade out the full
            # outgoing page from y = 0 so the old title doesn't abruptly vanish.
            old_clip_y = float(max(old_cut, new_cut)) if new_cut > 0 else 0.0
            body_h = h - old_clip_y
            if alpha_out > 0.004 and body_h > 0:
                painter.save()
                painter.setOpacity(alpha_out)
                self._draw_slice(painter, old_pix, old_clip_y, body_h, old_clip_y, w)
                painter.restore()

        # 3. Incoming body begins gliding upward at in_start_ms (overlapping
        #    the tail of the fade-out so the screen never blinks empty).
        #    Because both pixmaps share the exact StackedWidget surface color,
        #    alpha-compositing new over old keeps background pixels 100% invariant.
        if t >= self._in_start_ms:
            in_t = t - self._in_start_ms
            p_slide = min(1.0, max(0.0, in_t / self._in_ms))
            p_fade = min(1.0, max(0.0, in_t / self._fade_ms))
            slide_eased = self._in_slide_curve.valueForProgress(p_slide)
            offset_y = self._slide_px * (1.0 - slide_eased)
            alpha_in = self._in_fade_curve.valueForProgress(p_fade)

            new_clip_y = float(new_cut)
            body_h = h - new_clip_y
            if alpha_in > 0.004 and body_h > 0:
                painter.save()
                painter.setClipRect(QRectF(0.0, new_clip_y, w, body_h))
                painter.setOpacity(alpha_in)
                self._draw_slice(painter, new_pix, new_clip_y, body_h, new_clip_y + offset_y, w)
                painter.restore()

        # 4. Preserve StackedWidget's native 10 px top-left rounded border corner.
        if self._corner_pix is not None and not self._corner_pix.isNull():
            painter.save()
            painter.setClipPath(self._corner_clip)
            painter.drawPixmap(0, 0, self._corner_pix)
            painter.restore()

        painter.end()


class Win11StackedWidget(QStackedWidget):
    """Drop-in QStackedWidget with authentic Windows 11 Settings entrance transitions."""

    aniStart = Signal()
    aniFinished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        # Keep the public attribute name expected by qfluentwidgets.StackedWidget.
        self.isAnimationEnabled = True
        self._nextIndex = None

        self._overlay = _TransitionOverlay(self)
        self._ani = QVariantAnimation(self)
        self._ani.setStartValue(0.0)
        self._ani.setEndValue(1.0)
        self._ani.setEasingCurve(QEasingCurve.Type.Linear)
        self._ani.setDuration(TOTAL_DURATION_MS)
        self._ani.valueChanged.connect(self._on_ani_value_changed)
        self._ani.finished.connect(self._on_ani_finished)

        qconfig.themeChanged.connect(self._on_theme_changed)

    def setAnimationEnabled(self, isEnabled: bool):
        self.isAnimationEnabled = bool(isEnabled)
        if not self.isAnimationEnabled:
            self._stopAnimation()

    def removeWidget(self, widget: QWidget):
        if self._ani.state() == QAbstractAnimation.State.Running:
            self._stopAnimation()
        super().removeWidget(widget)

    def setCurrentWidget(
        self,
        widget: QWidget,
        needPopOut: bool = False,
        showNextWidgetDirectly: bool = True,
        duration: int | None = None,
        easingCurve=None,
        **_kwargs,
    ):
        # StackedWidget.setCurrentWidget(..., popOut=True) — used by qrouter.pop()
        # when the top-left Back button is clicked — forwards PopUpAniStackedWidget's
        # positional arguments (widget, True, False, 300, InQuad). Accept them all
        # and keep our configured TOTAL_DURATION_MS instead of the hardcoded 300 ms.
        if needPopOut and duration == 300 and easingCurve is not None:
            duration = None
        self.setCurrentIndex(
            self.indexOf(widget),
            needPopOut=needPopOut,
            showNextWidgetDirectly=showNextWidgetDirectly,
            duration=duration,
            easingCurve=easingCurve,
        )

    def setCurrentIndex(
        self,
        index: int,
        needPopOut: bool = False,
        showNextWidgetDirectly: bool = True,
        duration: int | None = None,
        easingCurve=None,
        **_kwargs,
    ):
        if index < 0 or index >= self.count():
            return
        if index == self.currentIndex():
            return

        current_widget = self.currentWidget()
        next_widget = self.widget(index)
        if next_widget is None:
            return

        # Skip animation when disabled, during initial page mount, when hidden,
        # or when explicitly requested with duration == 0.
        if (
            not self.isAnimationEnabled
            or current_widget is None
            or not self.isVisible()
            or self.width() <= 0
            or self.height() <= 0
            or duration == 0
        ):
            self._stopAnimation()
            super().setCurrentIndex(index)
            return

        bg = _surface_bg_color(self)
        corner_pix = _grab_top_left_corner_patch(self)

        # If interrupting an active transition, capture the currently visible
        # overlay frame so rapid tab switching cross-fades cleanly without flash.
        if self._ani.state() == QAbstractAnimation.State.Running and self._overlay.isVisible():
            old_pix = _grab_hi_dpi_snapshot(self._overlay, bg)
            old_cut_y = self._overlay._new_cut_y
            self._ani.stop()
        else:
            old_pix = _grab_hi_dpi_snapshot(current_widget, bg)
            old_cut_y = detect_header_cut_y(current_widget)

        # Compute timing (allow explicit total duration override if supplied).
        if duration is not None and duration > 0:
            total_ms = max(120, int(duration))
            scale = float(total_ms) / float(TOTAL_DURATION_MS)
            out_ms = max(35.0, round(OUT_DURATION_MS * scale))
            in_start_ms = max(20.0, round(IN_START_MS * scale))
            in_ms = max(60.0, float(total_ms) - in_start_ms)
            fade_ms = min(in_ms, max(40.0, round(IN_FADE_MS * scale)))
        else:
            total_ms = TOTAL_DURATION_MS
            out_ms = float(OUT_DURATION_MS)
            in_start_ms = float(IN_START_MS)
            in_ms = float(IN_DURATION_MS)
            fade_ms = float(IN_FADE_MS)

        # Switch the underlying stack synchronously (no processEvents / Paint
        # dispatch occurs until this method returns, by which time the opaque
        # overlay is already shown and raised on top at t = 0 ms).
        if isinstance(next_widget, QAbstractScrollArea):
            next_widget.verticalScrollBar().setValue(0)
        self._nextIndex = index
        super().setCurrentIndex(index)
        self._ensure_laid_out(next_widget)

        new_pix = _grab_hi_dpi_snapshot(next_widget, bg)
        new_cut_y = detect_header_cut_y(next_widget)

        self._overlay.setGeometry(self.rect())
        self._overlay.configure(
            old_pix=old_pix,
            new_pix=new_pix,
            corner_pix=corner_pix,
            old_cut_y=old_cut_y,
            new_cut_y=new_cut_y,
            bg_color=bg,
            out_ms=out_ms,
            in_start_ms=in_start_ms,
            in_ms=in_ms,
            fade_ms=fade_ms,
            slide_px=SLIDE_OFFSET_PX,
        )
        self._overlay.show()
        self._overlay.raise_()

        self._ani.setDuration(total_ms)
        self._ani.start()
        self.aniStart.emit()

    def _ensure_laid_out(self, widget: QWidget):
        widget.resize(self.size())
        widget.ensurePolished()
        if widget.layout() is not None:
            widget.layout().activate()
        if isinstance(widget, QAbstractScrollArea):
            content = widget.widget()
            if content is not None:
                content.ensurePolished()
                if content.layout() is not None:
                    content.layout().activate()
                sync = getattr(content, "sync_height", None)
                if callable(sync):
                    sync()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)

    def _on_ani_value_changed(self, value):
        if not shiboken6.isValid(self) or not shiboken6.isValid(self._overlay):
            return
        self._overlay.set_elapsed(float(value) * float(self._ani.duration()))

    def _on_ani_finished(self):
        if not shiboken6.isValid(self):
            return
        self._nextIndex = None
        if shiboken6.isValid(self._overlay):
            self._overlay.clear()
        self.aniFinished.emit()

    def _stopAnimation(self):
        if self._ani.state() == QAbstractAnimation.State.Running:
            self._ani.stop()
            self._on_ani_finished()
        elif shiboken6.isValid(self._overlay) and self._overlay.isVisible():
            self._overlay.clear()

    def _on_theme_changed(self, *_args):
        if not shiboken6.isValid(self):
            return
        self._stopAnimation()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._ani.state() == QAbstractAnimation.State.Running:
            self._stopAnimation()
        elif shiboken6.isValid(self._overlay):
            self._overlay.setGeometry(self.rect())

    def hideEvent(self, event):
        self._stopAnimation()
        super().hideEvent(event)
