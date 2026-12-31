"""Allow dragging frameless windows by their title bar while Fluent dialogs are open.

``qfluentwidgets`` dialogs (``MessageBox``, ``MessageBoxBase``, ``ColorDialog``)
inherit ``MaskDialogBase``, which embeds itself as a full-window child overlay
(``isWindow() == False``) whose ``windowMask`` covers the entire window,
including the custom title bar. Because frameless windows rely on mouse events
reaching ``titleBar`` to call ``startSystemMove()``, opening any modal Fluent
dialog blocks window dragging.

``windowMask`` still receives mouse events during ``QDialog.exec()`` because it
is part of the active modal dialog subtree. Patching ``MaskDialogBase`` once
forwards title-bar drag gestures (and optional maximize double-clicks) on
``windowMask`` to the host window while keeping buttons, the dialog card, and
``isClosableOnMaskClicked()`` clicks intact.
"""
from __future__ import annotations

import shiboken6
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtWidgets import QAbstractButton
from qfluentwidgets.components.dialog_box.mask_dialog_base import MaskDialogBase
from qframelesswindow.utils import startSystemMove, toggleMaxState

_DRAG_THRESHOLD_PX = 2
_original_event_filter = MaskDialogBase.eventFilter
_installed = False


def _event_pos(event) -> QPoint:
    pos_fn = getattr(event, "position", None)
    if callable(pos_fn):
        return pos_fn().toPoint()
    return event.pos()


def _event_global_pos(event) -> QPoint:
    global_fn = getattr(event, "globalPosition", None)
    if callable(global_fn):
        return global_fn().toPoint()
    return event.globalPos()


def _is_in_title_bar_drag_region(dialog: MaskDialogBase, mask_pos: QPoint) -> bool:
    """Return True when ``mask_pos`` (in ``dialog.windowMask`` coords) lies in
    the host window's draggable title-bar area, outside buttons and the dialog card."""
    if not shiboken6.isValid(dialog):
        return False
    host = dialog.window()
    if host is None or host is dialog or not shiboken6.isValid(host):
        return False
    window_mask = getattr(dialog, "windowMask", None)
    center_widget = getattr(dialog, "widget", None)
    if window_mask is None or not shiboken6.isValid(window_mask):
        return False
    if center_widget is not None and shiboken6.isValid(center_widget):
        dialog_pos = window_mask.mapTo(dialog, mask_pos)
        if center_widget.geometry().contains(dialog_pos):
            return False

    title_bar = getattr(host, "titleBar", None)
    if title_bar is None or not shiboken6.isValid(title_bar) or not title_bar.isVisible():
        return False

    # Map through the shared top-level ancestor ``host``: QWidget.mapTo() only
    # works when its target is an ancestor, and ``title_bar`` is a sibling of
    # ``dialog``, so calling window_mask.mapTo(title_bar, ...) would wrongly add
    # ``host.pos()`` and fail as soon as the window is moved away from (0, 0).
    host_pos = window_mask.mapTo(host, mask_pos)
    tb_pos = title_bar.mapFrom(host, host_pos)
    if not title_bar.rect().contains(tb_pos):
        return False

    can_drag = getattr(title_bar, "canDrag", None)
    if callable(can_drag) and not can_drag(tb_pos):
        return False

    # Exclude any interactive button inside the title bar (e.g. min/max/close,
    # UpdateTitlePill, installer language/theme buttons).
    child = title_bar.childAt(tb_pos)
    while child is not None and child is not title_bar:
        if isinstance(child, QAbstractButton):
            return False
        child = child.parentWidget()
    return True


def _patched_event_filter(self: MaskDialogBase, obj, e: QEvent):
    window_mask = getattr(self, "windowMask", None)
    if window_mask is not None and obj is window_mask:
        etype = e.type()
        if etype == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
            pos = _event_pos(e)
            if _is_in_title_bar_drag_region(self, pos):
                self._mask_drag_press_pos = pos
                self._mask_drag_started = False
                return True
            self._mask_drag_press_pos = None
            self._mask_drag_started = False
        elif etype == QEvent.Type.MouseMove:
            press_pos = getattr(self, "_mask_drag_press_pos", None)
            if press_pos is not None:
                if not (e.buttons() & Qt.MouseButton.LeftButton):
                    self._mask_drag_press_pos = None
                else:
                    pos = _event_pos(e)
                    if (pos - press_pos).manhattanLength() >= _DRAG_THRESHOLD_PX:
                        self._mask_drag_press_pos = None
                        self._mask_drag_started = True
                        host = self.window()
                        if host is not None and host is not self and shiboken6.isValid(host):
                            startSystemMove(host, _event_global_pos(e))
                        return True
        elif etype == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton:
            self._mask_drag_press_pos = None
            if getattr(self, "_mask_drag_started", False):
                self._mask_drag_started = False
                return True
        elif etype == QEvent.Type.MouseButtonDblClick and e.button() == Qt.MouseButton.LeftButton:
            self._mask_drag_press_pos = None
            self._mask_drag_started = False
            pos = _event_pos(e)
            if _is_in_title_bar_drag_region(self, pos):
                host = self.window()
                title_bar = getattr(host, "titleBar", None) if host is not None else None
                if (
                    host is not None
                    and host is not self
                    and title_bar is not None
                    and bool(getattr(title_bar, "_isDoubleClickEnabled", False))
                ):
                    toggleMaxState(host)
                    return True

    return _original_event_filter(self, obj, e)


def install():
    """Patch MaskDialogBase once so every Fluent modal dialog allows title-bar dragging."""
    global _installed
    if _installed:
        return
    MaskDialogBase.eventFilter = _patched_event_filter
    _installed = True
