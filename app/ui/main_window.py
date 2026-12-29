"""主窗口：FluentWindow 侧边导航 + Mica 效果。"""
import os
import sys
import threading

import shiboken6
from PySide6.QtCore import QAbstractAnimation, QEvent, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QStackedWidget, QSystemTrayIcon
from qfluentwidgets import FluentIcon as FIF
from qfluentwidgets import Action, FluentWindow, NavigationItemPosition, RoundMenu, isDarkTheme, qconfig

from app.services.settings import settings
from app.ui.agent_view import AgentView
from app.ui.busy_overlay import BusyOverlay
from app.ui.collab_view import CollabView
from app.ui.dashboard import DashboardView
from app.ui.i18n import L
from app.ui.icons import COLLAB_ICON, MONITOR_ICON, SERVER_ICON
from app.ui.market_view import MarketView
from app.ui.mobile_view import MobileCompanionView
from app.ui.monitor_view import MonitorView
from app.ui.page_transition import TOTAL_DURATION_MS, Win11StackedWidget
from app.ui.settings_view import SettingsView
from app.ui.stress_view import StressView
from app.ui.taskbar_icon import (
    apply_window_taskbar_properties,
    clear_window_taskbar_properties,
    default_relaunch_command,
    ensure_cached_ico,
    refresh_window_taskbar_button,
)
from app.ui import info_bar_fit

# Every InfoBar wraps by pixel width, so long messages stay inside the window.
info_bar_fit.install()

MON_ICON = MONITOR_ICON
PLUGIN_ICON = getattr(FIF, "APPLICATION", FIF.DEVELOPER_TOOLS)
MOBILE_ICON = FIF.CONNECT
PAGE_TRANSITION_MS = TOTAL_DURATION_MS

TITLE_BAR_LOGO_HEIGHT = 18
TITLE_BAR_LOGO_LEFT_SPACING = 6
TITLE_BAR_LOGO_TITLE_SPACING = 5
APP_ICON_SIZES = (16, 20, 24, 28, 32, 40, 48, 56, 64, 72, 96, 128, 256)
_TITLE_LOGO_IMAGE_CACHE = {}
_APP_ICON_IMAGE_CACHE = {}


def _resource_path(rel: str) -> str:
    """获取源码运行或 PyInstaller 打包后的根目录资源路径。"""
    if getattr(sys, "_MEIPASS", None):
        return os.path.join(sys._MEIPASS, rel)
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        rel,
    )


def _get_icon_path():
    """获取应用图标路径。"""
    return _resource_path("app.ico")


def _get_logo_path(dark: bool) -> str:
    """返回当前主题对应的品牌 Logo 路径，缺失时自动回退。"""
    primary = "app_logo_dark.png" if dark else "app_logo.png"
    fallback = "app_logo.png" if dark else "app_logo_dark.png"
    for name in (primary, fallback):
        path = _resource_path(name)
        if os.path.isfile(path):
            return path
    return _get_icon_path()


def _get_app_icon_candidates(dark: bool) -> tuple[str, ...]:
    """返回当前主题对应的任务栏与托盘图标候选资源（按优先级排序）。"""
    if dark:
        return ("app_logo_dark.png", "app.ico", "app_logo.png")
    return ("app.ico", "app_logo.png", "app_logo_dark.png")


def _render_app_icon_images(path: str, sizes=APP_ICON_SIZES) -> tuple[QImage, ...]:
    """将品牌 PNG 逐级降采样为多分辨率方形 QImage，按 mtime 缓存（不缓存 QPixmap）。"""
    size_key = tuple(sorted({int(sz) for sz in sizes if int(sz) > 0}))
    if not size_key:
        return ()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return ()
    cache_key = (path, size_key)
    cached = _APP_ICON_IMAGE_CACHE.get(cache_key)
    if cached is not None and cached[0] == mtime:
        return cached[1]

    source = QImage(path)
    if source.isNull() or source.width() <= 0 or source.height() <= 0:
        return ()

    # Build a progressive halving pyramid once so small tray/taskbar sizes
    # (16..48 px) retain smooth anti-aliased edges without one-shot aliasing.
    pyramid = [source]
    while max(pyramid[-1].width(), pyramid[-1].height()) >= 32:
        prev = pyramid[-1]
        half_w = max(1, prev.width() // 2)
        half_h = max(1, prev.height() // 2)
        aspect = Qt.IgnoreAspectRatio if prev.width() == prev.height() else Qt.KeepAspectRatio
        step = prev.scaled(half_w, half_h, aspect, Qt.SmoothTransformation)
        if step.isNull() or step.size() == prev.size():
            break
        pyramid.append(step)

    images = []
    for sz in size_key:
        base = pyramid[0]
        for level in pyramid:
            if max(level.width(), level.height()) >= sz:
                base = level
            else:
                break
        if base.width() == sz and base.height() == sz:
            scaled = base
        else:
            scaled = base.scaled(sz, sz, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if scaled.isNull():
            continue
        if scaled.width() != sz or scaled.height() != sz:
            canvas = QImage(sz, sz, QImage.Format_ARGB32_Premultiplied)
            canvas.fill(Qt.transparent)
            painter = QPainter(canvas)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawImage(
                (sz - scaled.width()) // 2,
                (sz - scaled.height()) // 2,
                scaled,
            )
            painter.end()
            scaled = canvas
        images.append(scaled)

    result = tuple(images)
    if result:
        _APP_ICON_IMAGE_CACHE[cache_key] = (mtime, result)
    return result


def _load_app_icon_bundle(dark: bool):
    """按当前深浅主题加载任务栏与系统托盘图标，返回 ``(QIcon, source_path, ico_path)``。

    浅色主题沿用原始 ``app.ico``；深色主题使用 ``app_logo_dark.png`` 构建的
    多分辨率图标并生成本地缓存 ``.ico``（供 Windows Shell 任务栏属性使用）；
    资源缺失或损坏时自动按优先级回退。
    """
    for name in _get_app_icon_candidates(dark):
        path = _resource_path(name)
        if not path or not os.path.isfile(path):
            continue
        if path.lower().endswith(".ico"):
            icon = QIcon(path)
            if not icon.isNull():
                return icon, path, os.path.abspath(path)
            continue
        images = _render_app_icon_images(path)
        if not images:
            continue
        icon = QIcon()
        for img in images:
            icon.addPixmap(QPixmap.fromImage(img))
        if not icon.isNull():
            ico_path = ensure_cached_ico(path, images)
            return icon, path, ico_path
    return QIcon(), "", ""


def _load_app_icon(dark: bool):
    """按当前深浅主题加载任务栏与系统托盘图标，返回 ``(QIcon, path)``。"""
    icon, path, _ = _load_app_icon_bundle(dark)
    return icon, path


def _alpha_crop_image(image: QImage) -> QImage:
    """裁掉品牌 PNG 四周的透明留白，保留完整抗锯齿边缘。"""
    if image.isNull() or not image.hasAlphaChannel():
        return image
    alpha = image.convertToFormat(QImage.Format_Alpha8)
    data = bytes(alpha.constBits())
    stride, width = alpha.bytesPerLine(), alpha.width()
    table = bytes(1 if value > 16 else 0 for value in range(256))
    top = bottom = None
    left, right = width, -1
    for y in range(alpha.height()):
        row = data[y * stride:y * stride + width].translate(table)
        first = row.find(1)
        if first < 0:
            continue
        top = y if top is None else top
        bottom = y
        left = min(left, first)
        right = max(right, row.rfind(1))
    if top is None:
        return image
    return image.copy(QRect(left, top, right - left + 1, bottom - top + 1))


def _load_cropped_logo_image(path: str) -> QImage:
    """按文件修改时间缓存裁边后的品牌 Logo QImage（避免模块级持有 QPixmap）。"""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return QImage()
    cached = _TITLE_LOGO_IMAGE_CACHE.get(path)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    image = QImage(path)
    if image.isNull():
        return image
    cropped = _alpha_crop_image(image)
    _TITLE_LOGO_IMAGE_CACHE[path] = (mtime, cropped)
    return cropped


def _load_title_bar_logo_pixmap(
    dark: bool,
    height: int = TITLE_BAR_LOGO_HEIGHT,
    dpr: float = 1.0,
):
    """按主题与屏幕 DPI 渲染高清标题栏 Logo，返回 ``(QPixmap, logical_QSize, path)``。"""
    path = _get_logo_path(dark)
    dpr_key = max(1.0, round(float(dpr or 1.0), 2))
    if not path or not os.path.isfile(path):
        return QPixmap(), QSize(height, height), ""

    if path.lower().endswith(".ico"):
        icon = QIcon(path)
        if icon.isNull():
            return QPixmap(), QSize(height, height), path
        try:
            pm = icon.pixmap(QSize(height, height), dpr_key)
        except TypeError:
            phys = max(1, round(height * dpr_key))
            pm = icon.pixmap(phys, phys)
            if not pm.isNull():
                pm.setDevicePixelRatio(dpr_key)
        return pm, QSize(height, height), path

    cropped = _load_cropped_logo_image(path)
    if cropped.isNull() or cropped.height() <= 0:
        return QPixmap(), QSize(height, height), path

    logical_w = max(1, round(height * cropped.width() / cropped.height()))
    phys_w = max(1, round(logical_w * dpr_key))
    phys_h = max(1, round(height * dpr_key))
    scaled = cropped.scaled(
        phys_w, phys_h, Qt.KeepAspectRatio, Qt.SmoothTransformation
    )
    pm = QPixmap.fromImage(scaled)
    pm.setDevicePixelRatio(dpr_key)
    return pm, QSize(logical_w, height), path


class MainWindow(FluentWindow):
    def __init__(self, on_progress=None):
        super().__init__()
        self.setWindowTitle("FlowBench")
        # Give the dense monitoring and test pages enough horizontal room by
        # default, while keeping a reasonable minimum for smaller laptops.
        self._default_size = QSize(1360, 860)
        self._minimum_size = QSize(1080, 700)
        self.resize(self._default_size)
        self.setMinimumSize(self._minimum_size)
        self._first_show = True
        self._control_reveals = []
        self._page_animations_enabled = bool(settings.animations_enabled)
        self._install_page_transition()

        def _report(percent, zh, en):
            if callable(on_progress):
                on_progress(percent, zh, en)

        _report(48, "初始化主页与压测模块...", "Initializing dashboard & stress test...")
        self.dashboard = DashboardView(self)
        self.stress = StressView(self)
        _report(58, "初始化协同与节点模块...", "Initializing collab & server agents...")
        self.collab = CollabView(self)
        self.agentView = AgentView(self)
        _report(68, "初始化监控与互联模块...", "Initializing monitor & companion...")
        self.monitor = MonitorView(self)
        self.mobileView = MobileCompanionView(self)
        _report(76, "初始化插件与设置页...", "Initializing plugins & settings...")
        self.market = MarketView(self)
        self.settingsView = SettingsView(self)

        _report(84, "配置导航与托盘...", "Configuring navigation & tray...")
        self.init_navigation()
        self.set_page_animations_enabled(self._page_animations_enabled)
        self.init_window()
        self._init_update_pill()
        self._init_tray()
        self._init_shortcuts()
        _report(90, "加载本地插件...", "Loading local plugins...")
        self._init_plugins()
        self._mcp_manager = None
        self._mobile_manager = None

        # BusyOverlay 创建为子控件，但初始隐藏
        # 使用 QTimer.singleShot 确保在窗口完全构建后再创建
        self._busy_overlay = None

    def _install_page_transition(self):
        """Replace qfluentwidgets' PopUpAniStackedWidget with Win11StackedWidget."""
        old_view = self.stackedWidget.view
        new_view = Win11StackedWidget(self.stackedWidget)
        self.stackedWidget.hBoxLayout.removeWidget(old_view)
        try:
            old_view.currentChanged.disconnect(self.stackedWidget.currentChanged)
        except (RuntimeError, TypeError):
            pass
        old_view.hide()
        old_view.deleteLater()
        self.stackedWidget.view = new_view
        self.stackedWidget.hBoxLayout.addWidget(new_view)
        new_view.currentChanged.connect(self.stackedWidget.currentChanged)

    def addSubInterface(self, interface, icon, text,
                        position=NavigationItemPosition.TOP, *args, **kwargs):
        item = super().addSubInterface(interface, icon, text, position, *args, **kwargs)
        bubbles = getattr(self, "_nav_bubbles", None)
        if bubbles is not None:
            bubbles.attach(item)
        return item

    def init_navigation(self):
        panel = getattr(self.navigationInterface, "panel", None)
        # 保留侧边栏展开/收起按钮（默认已连接 menuButton.clicked -> panel.toggle）。
        # 之前的文字遮挡/错位来自动画中触发的重排，由 expandAni.finished 与
        # resizeEvent 中的防抖逻辑处理，无需再禁用折叠。
        if panel is not None:
            panel.setCollapsible(True)
            panel.setMenuButtonVisible(True)
        # 侧边栏收起成图标时，鼠标移到选项上立刻弹出带尖角的名字气泡。
        # 每个页面在 addSubInterface 里挂上，插件后来加的页面也一样。
        self._nav_bubbles = None
        if panel is not None and hasattr(panel, "displayModeChanged"):
            from app.ui.nav_bubble import NavBubbles
            self._nav_bubbles = NavBubbles(panel)
            menu = getattr(panel, "menuButton", None)
            if menu is not None:
                self._nav_bubbles.attach(menu, menu.toolTip)
        # 展开/收起动画结束后重排一次，保证文字绘制宽度与面板最终宽度一致
        ani = getattr(panel, "expandAni", None) if panel is not None else None
        if ani is not None:
            ani.finished.connect(self._on_nav_expand_animation_finished)
        self.addSubInterface(self.dashboard, FIF.HOME, L("主页", "Home"))
        self.addSubInterface(self.stress, FIF.SPEED_HIGH, L("压力测试", "Stress Test"))
        self.addSubInterface(self.collab, COLLAB_ICON, L("协同测试", "Collaborative"))
        self.addSubInterface(self.agentView, SERVER_ICON, L("服务器节点", "Server Agents"))
        self.addSubInterface(self.monitor, MON_ICON, L("监控面板", "Monitor"))
        self.addSubInterface(self.mobileView, MOBILE_ICON, L("手机互联", "Mobile Companion"))
        self.addSubInterface(self.market, PLUGIN_ICON, L("插件", "Plugins"))
        self.addSubInterface(self.settingsView, FIF.SETTING, L("设置", "Settings"),
                             NavigationItemPosition.BOTTOM)

    def init_window(self):
        # Mica is implemented by qframelesswindow through native Windows
        # window events. It can access the HWND while the splash/main window
        # is still being created and has caused process-level access violations
        # on some Windows/PySide6 combinations. Use the stable Fluent fallback
        # background instead; this does not affect the page layout or theme.
        try:
            self.setMicaEffectEnabled(False)
        except Exception:
            pass
        self._init_title_bar_logo()

    def _init_title_bar_logo(self):
        """在标题栏应用名称左侧显示随深浅主题切换的品牌 Logo，并同步任务栏与托盘图标。"""
        title_bar = getattr(self, "titleBar", None)
        icon_label = getattr(title_bar, "iconLabel", None) if title_bar is not None else None

        # Detach stock FluentTitleBar.setIcon before assigning the taskbar/app
        # icon so the title bar always keeps our alpha-cropped, theme-aware,
        # HiDPI brand logo.
        if title_bar is not None and hasattr(title_bar, "setIcon"):
            try:
                self.windowIconChanged.disconnect(title_bar.setIcon)
            except (RuntimeError, TypeError):
                pass

        self._app_icon_dark = None
        self._app_icon_path = ""
        self._app_icon_ico_path = ""
        self._taskbar_applied_hwnd = 0
        self._taskbar_applied_dark = None
        self._update_app_icon(force=True)

        if not getattr(self, "_title_logo_theme_connected", False):
            qconfig.themeChanged.connect(self._on_title_logo_theme_changed)
            self._title_logo_theme_connected = True

        if title_bar is None or icon_label is None:
            return

        icon_label.setAlignment(Qt.AlignCenter)
        icon_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        if not getattr(self, "_title_logo_layout_ready", False):
            hbox = getattr(title_bar, "hBoxLayout", None)
            if hbox is not None:
                idx = hbox.indexOf(icon_label)
                if idx >= 0:
                    hbox.insertSpacing(idx, TITLE_BAR_LOGO_LEFT_SPACING)
                    hbox.insertSpacing(idx + 2, TITLE_BAR_LOGO_TITLE_SPACING)
            self._title_logo_layout_ready = True

        self._title_logo_dark = None
        self._title_logo_dpr = None
        self._title_logo_path = ""
        self._update_title_bar_logo(force=True)

    def _on_title_logo_theme_changed(self, *_args):
        self._update_title_bar_logo()
        self._update_app_icon()

    def _can_sync_windows_taskbar(self) -> bool:
        """仅在真实 Windows 桌面平台且窗口允许上屏时同步 Shell 任务栏属性。"""
        if sys.platform != "win32":
            return False
        if QGuiApplication.platformName().lower() != "windows":
            return False
        if self.testAttribute(Qt.WA_DontShowOnScreen):
            return False
        return True

    def _native_hwnd(self) -> int:
        try:
            return int(self.internalWinId() or 0)
        except Exception:
            return 0

    def _sync_windows_taskbar_icon(self, *, dark: bool, ico_path: str) -> bool:
        if not self._can_sync_windows_taskbar():
            return False
        hwnd = self._native_hwnd()
        if hwnd <= 0:
            return False
        relaunch_cmd = default_relaunch_command(_resource_path("main.py"))
        ok = apply_window_taskbar_properties(
            hwnd,
            dark=dark,
            ico_path=ico_path,
            relaunch_command=relaunch_cmd,
            display_name="FlowBench",
        )
        if ok:
            self._taskbar_applied_hwnd = hwnd
            self._taskbar_applied_dark = dark
        return ok

    def _clear_windows_taskbar_icon(self):
        hwnd = getattr(self, "_taskbar_applied_hwnd", 0) or self._native_hwnd()
        if hwnd > 0 and self._can_sync_windows_taskbar():
            clear_window_taskbar_properties(hwnd)
        self._taskbar_applied_hwnd = 0
        self._taskbar_applied_dark = None

    def _update_app_icon(self, *, force: bool = False):
        """按当前深浅主题刷新窗口任务栏图标、应用图标与系统托盘图标。"""
        if not shiboken6.isValid(self):
            return
        dark = bool(isDarkTheme())
        hwnd = self._native_hwnd()
        hwnd_stale = (
            self._can_sync_windows_taskbar()
            and hwnd > 0
            and (
                hwnd != getattr(self, "_taskbar_applied_hwnd", 0)
                or dark != getattr(self, "_taskbar_applied_dark", None)
            )
        )
        if not force and dark == getattr(self, "_app_icon_dark", None) and not hwnd_stale:
            return

        icon, path, ico_path = _load_app_icon_bundle(dark)
        if icon.isNull():
            return

        prev_dark = getattr(self, "_app_icon_dark", None)
        self._app_icon_dark = dark
        self._app_icon_path = path
        self._app_icon_ico_path = ico_path

        # Write per-window AppUserModel properties before WM_SETICON so Windows
        # Explorer sees the dark AUMID and RelaunchIconResource instead of the
        # static Start Menu FlowBench.lnk icon.
        self._sync_windows_taskbar_icon(dark=dark, ico_path=ico_path)
        self.setWindowIcon(icon)
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.setWindowIcon(icon)
        tray_icon = getattr(self, "tray_icon", None)
        if tray_icon is not None and shiboken6.isValid(tray_icon):
            tray_icon.setIcon(icon)

        if (
            self.isVisible()
            and self._can_sync_windows_taskbar()
            and ((prev_dark is not None and prev_dark != dark) or hwnd_stale)
        ):
            cur_hwnd = self._native_hwnd()
            if cur_hwnd > 0:
                refresh_window_taskbar_button(cur_hwnd, active=self.isActiveWindow())

    def _update_title_bar_logo(self, *, force: bool = False):
        """按当前深浅主题与屏幕 DPI 刷新标题栏品牌 Logo。"""
        if not shiboken6.isValid(self):
            return
        title_bar = getattr(self, "titleBar", None)
        icon_label = getattr(title_bar, "iconLabel", None) if title_bar is not None else None
        if title_bar is None or icon_label is None or not shiboken6.isValid(icon_label):
            return

        dark = bool(isDarkTheme())
        dpr = max(
            1.0,
            round(float(icon_label.devicePixelRatioF() or self.devicePixelRatioF() or 1.0), 2),
        )
        if (
            not force
            and dark == getattr(self, "_title_logo_dark", None)
            and dpr == getattr(self, "_title_logo_dpr", None)
        ):
            return

        pixmap, logical_size, path = _load_title_bar_logo_pixmap(
            dark=dark, height=TITLE_BAR_LOGO_HEIGHT, dpr=dpr
        )
        if pixmap.isNull():
            return

        self._title_logo_dark = dark
        self._title_logo_dpr = dpr
        self._title_logo_path = path
        icon_label.setFixedSize(logical_size)
        icon_label.setPixmap(pixmap)

    def _init_update_pill(self):
        """在标题栏右侧（最小化按钮左侧）挂载后台更新状态胶囊。"""
        from app.services.updater import BackgroundUpdateController
        from app.ui.update_pill import attach_title_bar_update_pill

        self._update_controller = BackgroundUpdateController(self)
        self.updateTitlePill = attach_title_bar_update_pill(self)
        self.updateTitlePill.bind_controller(self._update_controller)

    def _attach_update_controller(self, controller):
        self._update_controller = controller
        pill = getattr(self, "updateTitlePill", None)
        if pill is not None:
            pill.bind_controller(controller)

    def _cancel_update_download(self):
        ctrl = getattr(self, "_update_controller", None)
        if ctrl is not None:
            try:
                ctrl.cancel()
            except Exception:
                pass

    def _ensure_overlay(self):
        """确保 overlay 已创建（首次调用时在窗口显示后创建）。"""
        if self._busy_overlay is None:
            self._busy_overlay = BusyOverlay(self)
            self._busy_overlay.setGeometry(0, 0, self.width(), self.height())
            self._busy_overlay.hide()
        return self._busy_overlay

    def _init_plugins(self):
        """加载插件并监听后续启停（设置页可动态启停/导入）。"""
        from app.services.plugins import plugin_manager
        self._plugin_pages = {}  # pid -> 页面控件
        plugin_manager.loaded.connect(self._on_plugin_loaded)
        plugin_manager.unloaded.connect(self._on_plugin_unloaded)
        plugin_manager.load_all()

    def _on_plugin_loaded(self, plugin):
        """插件加载成功：创建其页面并加入导航。"""
        try:
            widget = plugin.create_widget(self)
        except Exception as e:
            from app.services.logger import log
            log.error(L(f"插件页面创建失败：{plugin.id} — {e}",
                        f"Plugin page creation failed: {plugin.id} — {e}"))
            return
        if widget is None:
            return
        pid = plugin.id
        widget.setObjectName(f"plugin_{pid}")
        self._plugin_pages[pid] = widget
        # 解析插件图标：市场图标 > 插件自定义 > 默认
        from app.services.plugins import plugin_manager, resolve_plugin_icon
        rec = plugin_manager.record(pid)
        rec_path = rec.path if rec else ""
        icon = resolve_plugin_icon(plugin, pid, rec_path) or PLUGIN_ICON
        try:
            self.addSubInterface(widget, icon, plugin.page_title(),
                                 NavigationItemPosition.SCROLL)
        except Exception as e:
            from app.services.logger import log
            log.error(L(f"插件页面注册失败：{pid} — {e}",
                        f"Plugin page registration failed: {pid} — {e}"))
            self._plugin_pages.pop(pid, None)

    def _on_plugin_unloaded(self, pid: str):
        """插件卸载：从导航与堆栈窗口移除其页面。"""
        widget = self._plugin_pages.pop(pid, None)
        if widget is None:
            return
        route_key = widget.objectName()
        try:
            self.navigationInterface.removeWidget(route_key)
        except Exception:
            pass
        try:
            self.stackedWidget.removeWidget(widget)
        except Exception:
            pass
        widget.deleteLater()

    def _init_tray(self):
        """初始化系统托盘。"""
        self.tray_icon = QSystemTrayIcon(self)
        icon = self.windowIcon()
        if icon.isNull():
            dark = bool(isDarkTheme())
            icon, path = _load_app_icon(dark)
            if not icon.isNull():
                self._app_icon_dark = dark
                self._app_icon_path = path
        if not icon.isNull():
            self.tray_icon.setIcon(icon)
        self.tray_icon.setToolTip("FlowBench")

        # 使用 RoundMenu 自动适配深色/浅色主题。
        # 不走 setContextMenu：Qt 原生定位在托盘靠近任务栏/屏幕边缘时会把
        # 菜单底部挤出屏幕，只露出最下面的几项；改为右键时手动向上弹出。
        self._tray_menu = RoundMenu(parent=self)
        tray_menu = self._tray_menu

        show_action = Action(FIF.VIEW, L("显示主窗口", "Show Window"), self)
        show_action.triggered.connect(self._show_from_tray)
        tray_menu.addAction(show_action)

        tray_menu.addSeparator()

        stress_action = Action(FIF.SPEED_HIGH, L("压力测试", "Stress Test"), self)
        stress_action.triggered.connect(self.go_stress)
        tray_menu.addAction(stress_action)

        monitor_action = Action(MON_ICON, L("监控面板", "Monitor"), self)
        monitor_action.triggered.connect(self.go_monitor)
        tray_menu.addAction(monitor_action)

        mobile_action = Action(MOBILE_ICON, L("手机互联", "Mobile Companion"), self)
        mobile_action.triggered.connect(self.go_mobile)
        tray_menu.addAction(mobile_action)

        market_action = Action(PLUGIN_ICON, L("插件", "Plugins"), self)
        market_action.triggered.connect(self.go_market)
        tray_menu.addAction(market_action)

        settings_action = Action(FIF.SETTING, L("设置", "Settings"), self)
        settings_action.triggered.connect(self.go_settings)
        tray_menu.addAction(settings_action)

        tray_menu.addSeparator()

        quit_action = Action(FIF.CLOSE, L("退出", "Quit"), self)
        quit_action.triggered.connect(self._quit_app)
        tray_menu.addAction(quit_action)

        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _init_shortcuts(self):
        """注册全局页面快捷键，并保存引用避免被 Qt 回收。"""
        # Ctrl+1..7 follow the order of the sidebar.
        bindings = (
            ("Ctrl+1", self.go_dashboard),
            ("Ctrl+2", self.go_stress),
            ("Ctrl+3", self.go_collab),
            ("Ctrl+4", self.go_agents),
            ("Ctrl+5", self.go_monitor),
            ("Ctrl+6", self.go_mobile),
            ("Ctrl+7", self.go_market),
            ("Ctrl+,", self.go_settings),
        )
        self._page_shortcuts = []
        for sequence, callback in bindings:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.setContext(Qt.ApplicationShortcut)
            shortcut.activated.connect(callback)
            self._page_shortcuts.append(shortcut)

    def _on_tray_activated(self, reason):
        """托盘图标双击显示窗口，右键弹出完整菜单。"""
        if reason == QSystemTrayIcon.DoubleClick:
            self._show_from_tray()
        elif reason == QSystemTrayIcon.Context:
            self._popup_tray_menu()

    def _popup_tray_menu(self):
        """在托盘图标上方弹出完整菜单，并钳位到屏幕可用区域。

        默认整体在光标上方展开（尽量靠上，不被任务栏遮挡）；只有上方
        放不下时才向下弹。水平/垂直都做钳位，保证菜单完整可见。
        """
        menu = self._tray_menu
        # RoundMenu 的 sizeHint() 在未显示前是过期值，先 adjustSize()
        # 迫使内部布局重算，再用 size() 拿到真实尺寸
        menu.adjustSize()
        pos = QCursor.pos()
        screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        size = menu.size()
        x = pos.x() - size.width() // 2
        y = pos.y() - size.height()
        if y < avail.top():
            y = pos.y()
        x = max(avail.left(), min(x, avail.right() - size.width() + 1))
        y = max(avail.top(), min(y, avail.bottom() - size.height() + 1))
        menu.popup(QPoint(x, y))

    def _show_from_tray(self):
        """从托盘或最小化恢复窗口并放到最前面：页面不变，最大化的仍是最大化。"""
        # Clearing only the minimized flag keeps a maximized window maximized;
        # showNormal() used to shrink it back to its normal size.
        state = (self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive
        if not self.isVisible():
            self.show()
        self.setWindowState(state)
        self.raise_()
        self.activateWindow()

    def _stop_agent_relay(self):
        """Close any active Server Agents relay client cleanly on app exit."""
        view = getattr(self, "agentView", None)
        client = getattr(view, "_relay_client", None) if view is not None else None
        if client is not None:
            try:
                client.close()
            except Exception:
                pass

    def _stop_collab(self):
        """Close any active collaborative host or node session cleanly on app exit."""
        try:
            from app.services.collab import collab_client, collab_server
            if (collab_client.connected
                    or getattr(collab_client, "_sock", None) is not None
                    or getattr(collab_client, "_mqtt_client", None) is not None):
                collab_client.leave(wait=True)
            if (collab_server.active
                    or getattr(collab_server, "_code", None)
                    or getattr(collab_server, "_listen_sock", None) is not None
                    or getattr(collab_server, "_mqtt_client", None) is not None):
                collab_server.shutdown(wait=True)
        except Exception:
            pass

    def _quit_app(self):
        """从托盘退出应用。"""
        self._cancel_update_download()
        self._stop_collab()
        self.stop_embedded_mcp()
        self.stop_mobile_companion()
        self._stop_agent_relay()
        self._clear_windows_taskbar_icon()
        self.tray_icon.hide()
        from PySide6.QtWidgets import QApplication
        QApplication.quit()

    def ensure_mobile_companion(self):
        """Lazily create the LAN/Tailscale mobile companion manager attached to this window."""
        if self._mobile_manager is None:
            from app.services.mobile_companion import EmbeddedMobileCompanionManager
            self._mobile_manager = EmbeddedMobileCompanionManager(self)
        return self._mobile_manager

    def start_mobile_companion_if_enabled(self):
        """Start the built-in LAN Mobile Companion server off the GUI thread if enabled."""
        if not bool(settings.mobile_enabled):
            return
        mgr = self.ensure_mobile_companion()
        if hasattr(self, "mobileView"):
            self.mobileView._connect_manager_signal()

        def _bg():
            try:
                mgr.start()
            except Exception:
                pass

        threading.Thread(target=_bg, daemon=True, name="flowbench-mobile-autostart").start()

    def stop_mobile_companion(self):
        """Stop the built-in LAN Mobile Companion server if it is running."""
        mgr = getattr(self, "_mobile_manager", None)
        if mgr is not None:
            try:
                mgr.stop()
            except Exception:
                pass

    def ensure_mcp_manager(self):
        """Lazily create the embedded MCP server manager attached to this window."""
        if self._mcp_manager is None:
            from app.mcp.gui_bridge import EmbeddedMCPManager
            self._mcp_manager = EmbeddedMCPManager(self)
        return self._mcp_manager

    def start_embedded_mcp_if_enabled(self):
        """Start the built-in HTTP MCP server if enabled in settings."""
        if not bool(settings.mcp_enabled):
            return
        try:
            self.ensure_mcp_manager().start()
        except Exception:
            pass
        if hasattr(self, "settingsView") and hasattr(self.settingsView, "_refresh_mcp_status"):
            self.settingsView._refresh_mcp_status()

    def stop_embedded_mcp(self):
        """Stop the built-in HTTP MCP server if it is running."""
        mgr = getattr(self, "_mcp_manager", None)
        if mgr is not None:
            try:
                mgr.stop()
            except Exception:
                pass

    def closeEvent(self, event):
        """重写关闭事件，根据配置决定最小化到托盘还是退出。"""
        if settings.minimize_to_tray and QSystemTrayIcon.isSystemTrayAvailable():
            event.ignore()
            self.hide()
            QTimer.singleShot(0, self._minimize_to_tray)
        else:
            self._cancel_update_download()
            self._stop_collab()
            self.stop_embedded_mcp()
            self.stop_mobile_companion()
            self._stop_agent_relay()
            self._clear_windows_taskbar_icon()
            self.tray_icon.hide()
            event.accept()

    def _minimize_to_tray(self):
        """确保托盘图标可用，并在首次最小化时给出提示。"""
        first_icon = not self.tray_icon.isVisible()
        if first_icon:
            self.tray_icon.show()
        if settings.tray_notified or getattr(self, "_tray_hint_scheduled", False):
            return
        self._tray_hint_scheduled = True
        # 等托盘图标真正注册到通知区域：系统溢出提示先弹，我们自己的气泡作兜底。
        QTimer.singleShot(800 if first_icon else 200, self._show_first_tray_hint)

    def _show_first_tray_hint(self):
        """托盘图标注册完成后，永久只弹一次气泡提示。"""
        if settings.tray_notified:
            return
        settings.set("tray_notified", True)
        if not self.tray_icon.isVisible() or not QSystemTrayIcon.supportsMessages():
            return
        self.tray_icon.showMessage(
            "FlowBench",
            L("程序已最小化到托盘，右键托盘图标可退出",
              "Minimized to tray, right-click tray icon to quit"),
            QSystemTrayIcon.Information,
            5000
        )

    def _go_to(self, widget):
        """从普通窗口或托盘状态直达指定页面。"""
        # 页面内按钮/快捷键在窗口已显示时只切页，避免重复切换窗口状态；
        # 真正处于托盘隐藏或最小化状态时才执行恢复流程。
        if not self.isVisible() or self.isMinimized():
            self._show_from_tray()
        self.switchTo(widget)

    def switchTo(self, interface):
        """Switch pages with a Windows 11 Settings-style fade-out + upward entrance."""
        if interface is None or self.stackedWidget.currentWidget() is interface:
            return

        if isinstance(interface, QAbstractScrollArea):
            interface.verticalScrollBar().setValue(0)

        if self._page_animations_enabled and self.stackedWidget.isAnimationEnabled():
            self.stackedWidget.view.setCurrentWidget(
                interface, duration=PAGE_TRANSITION_MS)
        else:
            self.stackedWidget.view.setCurrentWidget(interface, duration=0)

    def set_page_animations_enabled(self, enabled: bool):
        """Immediately enable or disable all main page transition effects."""
        enabled = bool(enabled)
        if not enabled:
            self._stop_page_transition()
        self._page_animations_enabled = enabled
        self.stackedWidget.setAnimationEnabled(enabled)
        panel = getattr(self.navigationInterface, "panel", None)
        if panel is not None and hasattr(panel, "setIndicatorAnimationEnabled"):
            panel.setIndicatorAnimationEnabled(enabled)

    def _stop_page_transition(self):
        """Stop the transition across supported Fluent Widgets versions."""
        view = self.stackedWidget.view
        stop_animation = getattr(view, "_stopAnimation", None)
        if callable(stop_animation):
            stop_animation()
            return

        animation = getattr(view, "_ani", None)
        if (animation is None
                or animation.state() != QAbstractAnimation.State.Running):
            return
        next_index = getattr(view, "_nextIndex", None)
        animation.stop()
        try:
            animation.finished.disconnect()
        except (RuntimeError, TypeError):
            pass
        if isinstance(next_index, int) and 0 <= next_index < view.count():
            QStackedWidget.setCurrentIndex(view, next_index)
        view.aniFinished.emit()

    def go_dashboard(self):
        self._go_to(self.dashboard)

    def go_stress(self):
        self._go_to(self.stress)

    def go_collab(self):
        self._go_to(self.collab)

    def go_agents(self):
        self._go_to(self.agentView)

    def go_monitor(self):
        self._go_to(self.monitor)

    def go_mobile(self):
        self._go_to(self.mobileView)

    def go_market(self):
        self._go_to(self.market)

    def go_settings(self):
        self._go_to(self.settingsView)

    def resizeEvent(self, event):
        """窗口大小变化时同步更新 overlay 大小。"""
        super().resizeEvent(event)
        overlay = getattr(self, "_busy_overlay", None)
        if overlay and overlay.isVisible():
            overlay.setGeometry(0, 0, self.width(), self.height())
        # Recalculate navigation item text geometry after the rail animation or
        # a window resize. This prevents clipped/overlapping labels.
        nav = getattr(self, "navigationInterface", None)
        if nav is not None:
            panel = getattr(nav, "panel", None)
            ani = getattr(panel, "expandAni", None) if panel is not None else None
            ani_running = (ani is not None
                           and ani.state() == QAbstractAnimation.State.Running)
            # 展开/收起动画进行中不要触发 panel 重排：布局会覆盖动画中的
            # geometry，使面板停在中间宽度而文字已按展开宽度绘制，形成遮挡。
            if panel is not None and not ani_running:
                panel.updateGeometry()
            nav.update()

    def _on_nav_expand_animation_finished(self):
        """导航动画完成后重排一次，保证文字绘制宽度与面板最终宽度一致。"""
        nav = getattr(self, "navigationInterface", None)
        panel = getattr(nav, "panel", None) if nav is not None else None
        if panel is not None:
            panel.updateGeometry()
            panel.update()

    def changeEvent(self, event):
        """屏幕 DPI 变化时刷新标题栏高清品牌 Logo。"""
        super().changeEvent(event)
        if event is not None and event.type() == QEvent.Type.DevicePixelRatioChange:
            self._update_title_bar_logo()

    def showEvent(self, event):
        """窗口首次显示时播放当前页面动画并确保尺寸正确。"""
        super().showEvent(event)
        self._update_title_bar_logo()
        self._update_app_icon()
        if getattr(self, "_silent_autostart", False):
            self._silent_autostart = False
            from PySide6.QtWidgets import QApplication
            app_inst = QApplication.instance()
            if app_inst is not None:
                app_inst.setQuitOnLastWindowClosed(True)
        if self._first_show:
            self._first_show = False
            # One delayed correction is enough. Repeated resizes during the
            # first native paint can trigger qframelesswindow access violations.
            QTimer.singleShot(220, self._ensure_correct_size)

            # The splash screen already provides the startup transition.
            self._stop_page_transition()
        self._ensure_overlay()
    
    def _ensure_correct_size(self):
        """确保窗口尺寸正确（仅在窗口比默认尺寸小时调整，不覆盖用户手动调整，且不超过屏幕可用区）。"""
        if self.isVisible() and not self.isMaximized() and not self.isMinimized():
            current = self.size()
            target = QSize(self._default_size)
            screen = self.screen() or QGuiApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                if avail.width() > 0 and avail.height() > 0:
                    target.setWidth(min(target.width(), avail.width()))
                    target.setHeight(min(target.height(), avail.height()))
            # 如果当前尺寸比目标小，才调整（避免覆盖用户手动放大）
            if current.width() < target.width() or current.height() < target.height():
                self.resize(target)

    def show_busy(self, text: str = "", sub_text: str = ""):
        """显示全局加载遮罩。"""
        overlay = self._ensure_overlay()
        overlay.show(text, sub_text)

    def hide_busy(self):
        """隐藏全局加载遮罩。"""
        overlay = getattr(self, "_busy_overlay", None)
        if overlay:
            overlay.hide()
