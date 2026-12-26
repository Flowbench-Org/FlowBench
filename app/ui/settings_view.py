"""设置页：主题/语言/默认参数/日志管理/检查更新/安卓伴侣应用/作者。"""
from PySide6.QtCore import Qt, QUrl, QTimer
from PySide6.QtGui import QColor, QDesktopServices, QCursor, QFont
import shiboken6
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout,
                               QVBoxLayout, QWidget, QPushButton)
from qfluentwidgets import (BodyLabel, CaptionLabel, ColorDialog, ComboBox, InfoBar,
                            MessageBox, PasswordLineEdit, PushButton, ScrollArea,
                            SimpleCardWidget, SpinBox, StrongBodyLabel, SubtitleLabel,
                            SwitchButton, setTheme, setThemeColor, Theme, IconWidget,
                            FluentIcon, isDarkTheme, qconfig)

from app.services import autostart
from app.services.logger import log
from app.services.mirror import GITEE_ANDROID_URL
from app.services.settings import settings
from app.services.updater import APP_VERSION, format_version_tag, version_badge_stylesheet
from app.ui.disclaimer import DisclaimerDialog
from app.ui.i18n import L

ANDROID_APP_NAME = "FlowBench Android"
ANDROID_APP_URL = "https://github.com/Flowbench-Org/flowbench-android"
AUTHOR_NAME = "Carlown"
AUTHOR_URL = "https://github.com/Carlown"


# Order of the engine combo box; the values are settings.engine's.
ENGINE_MODES = ("auto", "rust", "python")


def _engine_index(mode):
    return ENGINE_MODES.index(mode) if mode in ENGINE_MODES else 0


_STYLE_FLUSH_BATCH = 20


def _call_with_lazy(fn, *args):
    """支持 qfluentwidgets 的 lazy=True 参数，并兼容不接受该参数的测试替身。"""
    try:
        return fn(*args, lazy=True)
    except TypeError:
        return fn(*args)


def _run_appearance_with_busy(widget, title: str, sub_text: str, steps):
    """在主窗口可见时先展示 BusyOverlay 转圈，再分步应用主题/配色并分批刷新隐藏页样式表。

    参数 steps 可以是单个可调用对象或按顺序执行的可调用对象序列。
    主窗口不可见或独立控件场景下（例如单元测试）保持同步执行。
    """
    step_list = [steps] if callable(steps) else list(steps)
    win = widget.window() if widget is not None else None
    has_busy = (
        win is not None
        and win is not widget
        and win.isVisible()
        and hasattr(win, "show_busy")
        and hasattr(win, "hide_busy")
    )
    if not has_busy:
        for step in step_list:
            step(False)
        return

    from qfluentwidgets.common.style_sheet import setStyleSheet, styleSheetManager

    serial = getattr(win, "_appearance_busy_serial", 0) + 1
    win._appearance_busy_serial = serial
    win.show_busy(title, sub_text)

    def _still_active() -> bool:
        try:
            if getattr(win, "_appearance_busy_serial", 0) != serial:
                return False
            if not win.isVisible():
                # 窗口在外观切换过程中被隐藏/最小化到托盘时，不能留下常驻的 BusyOverlay
                win.hide_busy()
                return False
            return True
        except RuntimeError:
            return False

    def _finish():
        try:
            if getattr(win, "_appearance_busy_serial", 0) == serial:
                win.hide_busy()
        except RuntimeError:
            pass

    def _flush_dirty(queue):
        if not _still_active():
            return
        if not queue:
            QTimer.singleShot(30, _finish)
            return
        batch = queue[:_STYLE_FLUSH_BATCH]
        rest = queue[_STYLE_FLUSH_BATCH:]
        removes = []
        for target, source in batch:
            try:
                if target.property("dirty-qss"):
                    target.setProperty("dirty-qss", False)
                    setStyleSheet(target, source, qconfig.theme)
            except RuntimeError:
                removes.append(target)
        for target in removes:
            styleSheetManager.deregister(target)
        QTimer.singleShot(16, lambda: _flush_dirty(rest))

    def _run_step(index: int):
        if not _still_active():
            return
        try:
            step_list[index](True)
        except Exception:
            _finish()
            raise
        if index + 1 < len(step_list):
            QTimer.singleShot(16, lambda: _run_step(index + 1))
            return
        dirty = []
        for target, source in list(styleSheetManager.items()):
            try:
                if target.property("dirty-qss"):
                    dirty.append((target, source))
            except RuntimeError:
                styleSheetManager.deregister(target)
        if dirty:
            QTimer.singleShot(16, lambda: _flush_dirty(dirty))
        else:
            QTimer.singleShot(30, _finish)

    # 给 BusyOverlay 留出一个绘制周期，让转圈动画先上屏再开始重建全局样式表。
    QTimer.singleShot(40, lambda: _run_step(0))


class SettingRow(QWidget):
    def __init__(self, title, desc, control, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        col = QVBoxLayout()
        t = BodyLabel(title, self)
        d = CaptionLabel(desc, self)
        d.setWordWrap(True)
        col.addWidget(t)
        col.addWidget(d)
        lay.addLayout(col, 1)
        lay.addWidget(control)


class ClickableCard(SimpleCardWidget):
    """可点击的卡片，整个区域可点击，带悬停效果和右侧图标。"""

    def __init__(self, parent=None):
        self._hover = False  # 必须在 super().__init__ 之前初始化，因为父类会调用 _normalBackgroundColor()
        super().__init__(parent)
        self.setCursor(QCursor(Qt.PointingHandCursor))

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def _normalBackgroundColor(self):
        from qfluentwidgets import isDarkTheme
        if isDarkTheme():
            return QColor(255, 255, 255, 13) if not self._hover else QColor(255, 255, 255, 20)
        else:
            return QColor(255, 255, 255, 170) if not self._hover else QColor(245, 245, 250, 220)


class ThemeColorPicker(QWidget):
    """主题颜色选择器：预设色块 + 自定义颜色对话框。选择即生效并持久化到 settings。"""

    PRESETS = ["#0078D4", "#5B5FC7", "#7B61FF", "#E3008C",
               "#E81123", "#D83B01", "#107C10", "#00B7C3"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._swatches = []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        for c in self.PRESETS:
            btn = QPushButton(self)
            btn.setFixedSize(22, 22)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setProperty("swatch_color", c)
            btn.setToolTip(c)
            # 用默认参数绑定当前色值，避免闭包陷阱
            btn.clicked.connect(lambda _checked=False, col=c: self._apply(col))
            self._swatches.append(btn)
            lay.addWidget(btn)
        self.customBtn = PushButton(L("自定义…", "Custom…"), self)
        self.customBtn.clicked.connect(self._pick_custom)
        lay.addWidget(self.customBtn)
        self._refresh()
        # 主题切换时刷新色块描边颜色（高亮色随主题变化）
        qconfig.themeChanged.connect(self._refresh)

    def _apply(self, color_str):
        cur_saved = str(settings.theme_color).upper()
        cur_applied = qconfig.themeColor.value.name().upper()
        if color_str.upper() == cur_saved and color_str.upper() == cur_applied:
            self._refresh()
            return
        if not settings.set("theme_color", color_str):
            InfoBar.error(
                L("保存失败", "Save Failed"),
                L(f"无法保存主题颜色：{settings.last_error}",
                  f"Could not save the theme color: {settings.last_error}"),
                parent=self.window(), duration=5000)
            return

        def _work(use_lazy: bool):
            if use_lazy:
                _call_with_lazy(setThemeColor, QColor(color_str))
            else:
                setThemeColor(QColor(color_str))
            self._refresh()

        _run_appearance_with_busy(
            self,
            L("正在应用主题颜色...", "Applying theme color..."),
            L("正在更新界面配色", "Updating interface accent color"),
            _work,
        )

    def _refresh(self, *_):
        """刷新色块选中态：当前色加高亮描边。"""
        cur = str(settings.theme_color).upper()
        border_hi = "#FFFFFF" if isDarkTheme() else "#1A1A1A"
        idle_border = "#555555" if isDarkTheme() else "rgba(128,128,128,0.45)"
        idle_hover = "#757575" if isDarkTheme() else "rgba(128,128,128,0.85)"
        for btn in self._swatches:
            c = btn.property("swatch_color")
            if c.upper() == cur:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {c}; border-radius: 11px;"
                    f" border: 2px solid {border_hi}; }}")
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background-color: {c}; border-radius: 11px;"
                    f" border: 1px solid {idle_border}; }}"
                    f"QPushButton:hover {{ border: 2px solid {idle_hover}; }}")

    def _pick_custom(self):
        old = QColor(str(settings.theme_color))
        dlg = ColorDialog(old, L("选择主题颜色", "Choose Theme Color"), self.window())
        # 简化界面：隐藏"原色"对比卡（下半截），新色卡拉伸为整块实时预览
        dlg.oldColorCard.hide()
        dlg.newColorCard.setFixedHeight(256)
        # 显式设置关键按钮和标签，确保对话框始终跟随 FlowBench 选择的语言。
        dlg.yesButton.setText(L("确定", "OK"))
        dlg.cancelButton.setText(L("取消", "Cancel"))
        dlg.editLabel.setText(L("编辑颜色", "Edit Color"))
        dlg.redLabel.setText(L("红", "Red"))
        dlg.greenLabel.setText(L("绿", "Green"))
        dlg.blueLabel.setText(L("蓝", "Blue"))
        # 不做全局实时预览（setThemeColor 会全局重建样式表，拖动时太卡）：
        # 对话框内的大色卡已能实时显示所选颜色，点"确定"才真正应用主题色
        if dlg.exec():
            self._apply(dlg.color.name())


class SettingsView(ScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("settingsView")
        self.view = QWidget(self)
        self.setWidget(self.view)
        self.setWidgetResizable(True)
        self.enableTransparentBackground()

        root = QVBoxLayout(self.view)
        root.setContentsMargins(28, 22, 28, 28)
        root.setSpacing(14)
        root.addWidget(SubtitleLabel(L("设置", "Settings"), self.view))

        # 外观
        appear = SimpleCardWidget(self.view)
        al = QVBoxLayout(appear)
        al.setContentsMargins(20, 16, 20, 16)
        al.setSpacing(4)
        al.addWidget(StrongBodyLabel(L("外观", "Appearance"), appear))
        self.darkSwitch = SwitchButton()
        self.darkSwitch.setChecked(settings.theme == "dark")
        self.darkSwitch.checkedChanged.connect(self._theme_changed)
        al.addWidget(SettingRow(L("深色模式", "Dark mode"),
                                L("Fluent 深色主题", "Fluent dark theme"), self.darkSwitch, appear))
        self.colorPicker = ThemeColorPicker(appear)
        al.addWidget(SettingRow(L("主题颜色", "Theme color"),
                                L("按钮、进度环等强调色，选择后立即生效",
                                  "Accent color for buttons and highlights; applies instantly"),
                                self.colorPicker, appear))
        self.animationSwitch = SwitchButton()
        self.animationSwitch.setChecked(bool(settings.animations_enabled))
        self.animationSwitch.checkedChanged.connect(self._animation_changed)
        al.addWidget(SettingRow(
            L("页面动画", "Page animations"),
            L("启用页面切换和控件依次浮现效果",
              "Enable page transitions and staggered control reveals"),
            self.animationSwitch, appear))
        self.traySwitch = SwitchButton()
        self.traySwitch.setChecked(settings.minimize_to_tray)
        self.traySwitch.checkedChanged.connect(
            lambda v: self._save_bool_setting(
                self.traySwitch, "minimize_to_tray", v))
        al.addWidget(SettingRow(L("关闭时最小化到托盘", "Minimize to tray on close"),
                                L("关闭窗口时程序将驻留系统托盘", "Keep app running in system tray when closing window"), self.traySwitch, appear))
        self.autoStartSwitch = SwitchButton()
        self.autoStartSwitch.setEnabled(autostart.is_supported())
        self.autoStartSwitch.setChecked(self._read_autostart_state())
        self.autoStartSwitch.checkedChanged.connect(self._autostart_changed)
        al.addWidget(SettingRow(
            L("开机自启动", "Launch at startup"),
            L("登录系统时自动启动 FlowBench（开启托盘驻留时将静默启动到托盘）",
              "Automatically launch FlowBench on system sign-in (starts silently in tray when minimize-to-tray is enabled)"),
            self.autoStartSwitch, appear))
        self.autoUpdateSwitch = SwitchButton()
        self.autoUpdateSwitch.setChecked(settings.auto_check_updates)
        self.autoUpdateSwitch.checkedChanged.connect(
            lambda v: self._save_bool_setting(
                self.autoUpdateSwitch, "auto_check_updates", v))
        al.addWidget(SettingRow(L("启动时自动检查更新", "Auto-check for updates on launch"),
                                L("发现新版本时弹窗提示", "Show notification when new version is available"), self.autoUpdateSwitch, appear))
        self.chinaMirrorSwitch = SwitchButton()
        self.chinaMirrorSwitch.setChecked(bool(settings.china_mirror))
        self.chinaMirrorSwitch.checkedChanged.connect(self._china_mirror_changed)
        al.addWidget(SettingRow(
            L("中国大陆镜像", "Mainland China mirror"),
            L("优先使用 Gitee 镜像（https://gitee.com/flowbench-org/flowbench）检查更新与下载插件",
              "Prefer the Gitee mirror (https://gitee.com/flowbench-org/flowbench) for update checks and marketplace plugins"),
            self.chinaMirrorSwitch, appear))
        self.langCombo = ComboBox()
        self.langCombo.addItems([
            L("跟随系统", "Auto (system)"),
            L("简体中文", "Simplified Chinese"),
            "English",
        ])
        self.langCombo.setCurrentIndex(
            {"auto": 0, "zh-CN": 1, "en-US": 2}.get(settings.language, 0))
        self.langCombo.currentIndexChanged.connect(self._lang_changed)
        al.addWidget(SettingRow(L("界面语言", "Language"),
                                L("跟随系统语言自动选择（默认）", "Auto-follow system language (default)"), self.langCombo, appear))
        root.addWidget(appear)

        # 默认参数
        defaults = SimpleCardWidget(self.view)
        dl = QVBoxLayout(defaults)
        dl.setContentsMargins(20, 16, 20, 16)
        dl.setSpacing(4)
        dl.addWidget(StrongBodyLabel(L("默认参数", "Defaults"), defaults))
        self.threadSpin = SpinBox()
        self.threadSpin.setRange(1, 1024)
        self.threadSpin.setValue(settings.default_threads)
        self.threadSpin.valueChanged.connect(
            lambda v: self._save_int_setting(self.threadSpin, "default_threads", v))
        dl.addWidget(SettingRow(L("默认并发线程", "Default concurrency"),
                                L("新会话的初始线程数", "Initial thread count"), self.threadSpin, defaults))
        self.timeoutSpin = SpinBox()
        self.timeoutSpin.setRange(500, 60000)
        self.timeoutSpin.setValue(settings.default_timeout_ms)
        self.timeoutSpin.setSingleStep(500)
        self.timeoutSpin.valueChanged.connect(
            lambda v: self._save_int_setting(
                self.timeoutSpin, "default_timeout_ms", v))
        dl.addWidget(SettingRow(L("超时(ms)", "Timeout (ms)"),
                                L("单请求超时时间", "Per-request timeout"), self.timeoutSpin, defaults))
        self.rateSpin = SpinBox()
        self.rateSpin.setRange(1, 100000)
        self.rateSpin.setValue(settings.default_rate)
        self.rateSpin.valueChanged.connect(
            lambda v: self._save_int_setting(self.rateSpin, "default_rate", v))
        dl.addWidget(SettingRow(L("默认速率上限(QPS)", "Default rate cap"),
                                L("令牌桶填充速率", "Token bucket fill rate"), self.rateSpin, defaults))
        self.durationSpin = SpinBox()
        self.durationSpin.setRange(1, 3600)
        self.durationSpin.setValue(settings.default_duration)
        self.durationSpin.valueChanged.connect(
            lambda v: self._save_int_setting(
                self.durationSpin, "default_duration", v))
        dl.addWidget(SettingRow(L("默认持续时间(秒)", "Default duration (s)"),
                                L("新会话的初始测试时长", "Initial test duration for new sessions"),
                                self.durationSpin, defaults))
        self.packetSizeSpin = SpinBox()
        self.packetSizeSpin.setRange(1, 1024 * 1024)
        self.packetSizeSpin.setSingleStep(64)
        self.packetSizeSpin.setValue(settings.default_packet_size)
        self.packetSizeSpin.valueChanged.connect(
            lambda v: self._save_int_setting(
                self.packetSizeSpin, "default_packet_size", v))
        dl.addWidget(SettingRow(L("默认报文大小(字节)", "Default packet size (bytes)"),
                                L("TCP、UDP 与插件协议的发送载荷大小",
                                  "Payload size for TCP, UDP and plugin protocols"),
                                self.packetSizeSpin, defaults))
        # Same width for every number box so the right-hand column lines up
        # (each SpinBox otherwise sizes itself to its own range).
        default_spins = (self.threadSpin, self.timeoutSpin, self.rateSpin,
                         self.durationSpin, self.packetSizeSpin)
        spin_width = max(spin.sizeHint().width() for spin in default_spins)
        for spin in default_spins:
            spin.setFixedWidth(spin_width)
        root.addWidget(defaults)

        # 压测引擎：只影响 HTTP/HTTPS，TCP、UDP、ICMP 和插件协议始终用 Python 引擎
        engineCard = SimpleCardWidget(self.view)
        el = QVBoxLayout(engineCard)
        el.setContentsMargins(20, 16, 20, 16)
        el.setSpacing(4)
        el.addWidget(StrongBodyLabel(L("压测引擎", "Load engine"), engineCard))
        self.engineCombo = ComboBox()
        self.engineCombo.addItems([
            L("自动（推荐）", "Auto (recommended)"),
            L("原生引擎（Rust）", "Native engine (Rust)"),
            L("Python 引擎", "Python engine"),
        ])
        self.engineCombo.setCurrentIndex(_engine_index(settings.engine))
        self.engineCombo.currentIndexChanged.connect(self._engine_changed)
        el.addWidget(SettingRow(
            L("引擎选择", "Engine"),
            L("自动：找到原生引擎就用它，否则用 Python 引擎。只影响 HTTP/HTTPS；"
              "TCP、UDP、ICMP 和插件协议始终使用 Python 引擎。",
              "Auto uses the native engine when it is found, else the Python engine. "
              "Only HTTP/HTTPS; TCP, UDP, ICMP and plugin protocols always use the Python engine."),
            self.engineCombo, engineCard))
        self.engineStatus = CaptionLabel("", engineCard)
        self.engineStatus.setWordWrap(True)
        el.addWidget(self.engineStatus)
        root.addWidget(engineCard)
        self._refresh_engine_status()

        # MCP 服务器（AI Agent 接入）
        mcpCard = SimpleCardWidget(self.view)
        ml = QVBoxLayout(mcpCard)
        ml.setContentsMargins(20, 16, 20, 16)
        ml.setSpacing(6)
        ml.addWidget(StrongBodyLabel(L("MCP 服务器（AI Agent）", "MCP Server (AI Agent)"), mcpCard))
        self.mcpSwitch = SwitchButton()
        self.mcpSwitch.setChecked(bool(settings.mcp_enabled))
        self.mcpSwitch.checkedChanged.connect(self._mcp_toggled)
        ml.addWidget(SettingRow(
            L("启用内置 HTTP MCP 服务器", "Enable built-in HTTP MCP server"),
            L("允许 AI Agent（Claude、Codex、Antigravity 等）通过本地 Streamable HTTP 接口调用 FlowBench 的全部功能。",
              "Allow AI agents (Claude, Codex, Antigravity, etc.) to call all FlowBench features over local Streamable HTTP."),
            self.mcpSwitch, mcpCard))
        self.mcpPortSpin = SpinBox()
        self.mcpPortSpin.setRange(1024, 65535)
        self.mcpPortSpin.setValue(int(settings.mcp_port or 8765))
        self.mcpPortSpin.valueChanged.connect(self._mcp_port_changed)
        ml.addWidget(SettingRow(
            L("监听端口", "Listen port"),
            L("仅监听本机回环 127.0.0.1；修改后若服务运行中将自动重启。",
              "Listens on loopback 127.0.0.1 only; restarts automatically if currently running."),
            self.mcpPortSpin, mcpCard))
        token_wrap = QWidget(mcpCard)
        token_row = QHBoxLayout(token_wrap)
        token_row.setContentsMargins(0, 0, 0, 0)
        token_row.setSpacing(6)
        self.mcpTokenEdit = PasswordLineEdit(token_wrap)
        self.mcpTokenEdit.setMinimumWidth(220)
        self.mcpTokenEdit.setPlaceholderText(L("可选 Bearer 访问令牌", "Optional Bearer token"))
        self.mcpTokenEdit.setText(str(settings.mcp_token or ""))
        self.mcpTokenEdit.editingFinished.connect(self._mcp_token_changed)
        self.mcpGenTokenBtn = PushButton(L("随机生成", "Generate"), token_wrap)
        self.mcpGenTokenBtn.clicked.connect(self._mcp_generate_token)
        token_row.addWidget(self.mcpTokenEdit)
        token_row.addWidget(self.mcpGenTokenBtn)
        ml.addWidget(SettingRow(
            L("访问令牌（可选）", "Access token (optional)"),
            L("配置后，HTTP MCP 客户端需在请求头携带 Authorization: Bearer <令牌>。",
              "When set, HTTP MCP clients must send Authorization: Bearer <token>."),
            token_wrap, mcpCard))
        self.mcpStatusLabel = CaptionLabel("", mcpCard)
        self.mcpStatusLabel.setWordWrap(True)
        ml.addWidget(self.mcpStatusLabel)
        mcpBtns = QHBoxLayout()
        self.copyMcpStdioBtn = PushButton(L("复制 stdio 配置", "Copy stdio config"), mcpCard)
        self.copyMcpStdioBtn.clicked.connect(lambda: self._copy_mcp_config("stdio"))
        self.copyMcpHttpBtn = PushButton(L("复制 HTTP 配置", "Copy HTTP config"), mcpCard)
        self.copyMcpHttpBtn.clicked.connect(lambda: self._copy_mcp_config("http"))
        mcpBtns.addWidget(self.copyMcpStdioBtn)
        mcpBtns.addWidget(self.copyMcpHttpBtn)
        mcpBtns.addStretch(1)
        ml.addLayout(mcpBtns)
        root.addWidget(mcpCard)
        self._refresh_mcp_status()

        # 设置备份与恢复（仅处理安全偏好，不导出授权目标、Token 或插件私有数据）
        dataCard = SimpleCardWidget(self.view)
        dataLay = QVBoxLayout(dataCard)
        dataLay.setContentsMargins(20, 16, 20, 16)
        dataLay.setSpacing(6)
        dataLay.addWidget(StrongBodyLabel(L("备份与诊断", "Backup & Diagnostics"), dataCard))
        safeHint = CaptionLabel(L(
            "备份仅包含外观、语言、默认测试参数、托盘和更新偏好；"
            "不会包含授权目标、上次测试、访问令牌、插件私有数据或搜索历史。",
            "Backups contain only appearance, language, test defaults, tray and update preferences; "
            "authorized targets, previous tests, access tokens, private plugin data and search history are excluded."),
            dataCard)
        safeHint.setWordWrap(True)
        dataLay.addWidget(safeHint)
        dataButtons = QHBoxLayout()
        self.backupSettingsBtn = PushButton(L("导出设置备份…", "Export Settings…"), dataCard)
        self.backupSettingsBtn.clicked.connect(self._export_settings_backup)
        self.restoreSettingsBtn = PushButton(L("恢复设置备份…", "Restore Settings…"), dataCard)
        self.restoreSettingsBtn.clicked.connect(self._import_settings_backup)
        self.resetPreferencesBtn = PushButton(L("恢复偏好默认", "Reset Preferences"), dataCard)
        self.resetPreferencesBtn.clicked.connect(self._reset_preferences)
        self.copyDiagnosticsBtn = PushButton(L("复制诊断摘要", "Copy Diagnostics"), dataCard)
        self.copyDiagnosticsBtn.clicked.connect(self._copy_diagnostic_summary)
        dataButtons.addWidget(self.backupSettingsBtn)
        dataButtons.addWidget(self.restoreSettingsBtn)
        dataButtons.addWidget(self.resetPreferencesBtn)
        dataButtons.addWidget(self.copyDiagnosticsBtn)
        dataButtons.addStretch(1)
        dataLay.addLayout(dataButtons)
        root.addWidget(dataCard)

        # 日志
        logcard = SimpleCardWidget(self.view)
        ll = QVBoxLayout(logcard)
        ll.setContentsMargins(20, 16, 20, 16)
        ll.setSpacing(4)
        ll.addWidget(StrongBodyLabel(L("审计日志", "Audit Log"), logcard))
        self.logPathLabel = CaptionLabel(log.file_path, logcard)
        self.logPathLabel.setWordWrap(True)
        ll.addWidget(self.logPathLabel)
        brow = QHBoxLayout()
        self.exportBtn = PushButton(L("导出日志", "Export Log"), logcard)
        self.exportBtn.clicked.connect(self._export)
        self.openBtn = PushButton(L("打开日志目录", "Open Log Folder"), logcard)
        self.openBtn.clicked.connect(self._open_dir)
        brow.addWidget(self.exportBtn)
        brow.addWidget(self.openBtn)
        brow.addStretch(1)
        ll.addLayout(brow)
        root.addWidget(logcard)

        # 关于
        about = SimpleCardWidget(self.view)
        bl = QVBoxLayout(about)
        bl.setContentsMargins(20, 16, 20, 16)
        bl.addWidget(StrongBodyLabel(L("关于", "About"), about))
        ver_row = QHBoxLayout()
        ver_row.setContentsMargins(0, 0, 0, 0)
        ver_row.setSpacing(8)
        ver_row.addWidget(BodyLabel(f"FlowBench v{APP_VERSION}", about))
        self._available_update = None
        self.newVersionBadge = QPushButton(about)
        self.newVersionBadge.setObjectName("settingsNewVersionBadge")
        self.newVersionBadge.setCursor(QCursor(Qt.PointingHandCursor))
        self.newVersionBadge.setStyleSheet(version_badge_stylesheet(isDarkTheme(), clickable=True))
        self.newVersionBadge.clicked.connect(self._open_available_update)
        self.newVersionBadge.hide()
        ver_row.addWidget(self.newVersionBadge)
        ver_row.addStretch(1)
        bl.addLayout(ver_row)
        qconfig.themeChanged.connect(self._refresh_update_badge_style)
        bl.addWidget(CaptionLabel(L("仅用于合法授权的性能测试。", "For legally authorized testing only."), about))
        brow = QHBoxLayout()
        self.disclaimerBtn = PushButton(L("查看免责声明", "View Disclaimer"), about)
        self.disclaimerBtn.clicked.connect(lambda: DisclaimerDialog(self.window()).exec())
        self.updateBtn = PushButton(L("检查更新", "Check for Updates"), about)
        self.updateBtn.clicked.connect(self._check_update)
        brow.addWidget(self.disclaimerBtn)
        brow.addWidget(self.updateBtn)
        brow.addStretch(1)
        bl.addLayout(brow)
        root.addWidget(about)

        # 安卓伴侣应用下载（可点击卡片，整个区域跳转）
        self.androidAppCard = ClickableCard(self.view)
        self.androidAppCard.clicked.connect(self._open_android_app_url)
        anl = QHBoxLayout(self.androidAppCard)
        anl.setContentsMargins(20, 16, 20, 16)
        anl.setSpacing(12)
        # 左侧：安卓伴侣应用信息
        android_col = QVBoxLayout()
        android_col.setSpacing(2)
        android_col.addWidget(StrongBodyLabel(
            L("安卓伴侣应用下载", "Android Companion App Download"),
            self.androidAppCard))
        android_name = BodyLabel(ANDROID_APP_NAME, self.androidAppCard)
        android_name_font = QFont()
        android_name_font.setPointSize(12)
        android_name.setFont(android_name_font)
        android_col.addWidget(android_name)
        self.androidRepoLabel = CaptionLabel("", self.androidAppCard)
        self.androidRepoLabel.setWordWrap(True)
        android_col.addWidget(self.androidRepoLabel)
        self._refresh_android_repo_label()
        anl.addLayout(android_col, 1)
        # 右侧：链接图标（自动适配主题色）
        self.androidLinkIcon = IconWidget(FluentIcon.LINK, self.androidAppCard)
        self.androidLinkIcon.setFixedSize(24, 24)
        anl.addWidget(self.androidLinkIcon, 0, Qt.AlignVCenter)
        root.addWidget(self.androidAppCard)

        # 作者（可点击卡片，整个区域跳转）
        self.authorCard = ClickableCard(self.view)
        self.authorCard.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(AUTHOR_URL)))
        aul = QHBoxLayout(self.authorCard)
        aul.setContentsMargins(20, 16, 20, 16)
        aul.setSpacing(12)
        # 左侧：作者信息
        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        info_col.addWidget(StrongBodyLabel(L("作者", "Author"), self.authorCard))
        author_name = BodyLabel(AUTHOR_NAME, self.authorCard)
        author_name_font = QFont()
        author_name_font.setPointSize(12)
        author_name.setFont(author_name_font)
        info_col.addWidget(author_name)
        gh_label = CaptionLabel(L(f"GitHub 主页：{AUTHOR_URL}", f"GitHub: {AUTHOR_URL}"), self.authorCard)
        gh_label.setWordWrap(True)
        info_col.addWidget(gh_label)
        aul.addLayout(info_col, 1)
        # 右侧：链接图标（自动适配主题色）
        self.linkIcon = IconWidget(FluentIcon.LINK, self.authorCard)
        self.linkIcon.setFixedSize(24, 24)
        aul.addWidget(self.linkIcon, 0, Qt.AlignVCenter)
        root.addWidget(self.authorCard)

        root.addStretch(1)

    def _refresh_update_badge_style(self, *_args):
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.newVersionBadge):
            return
        self.newVersionBadge.setStyleSheet(
            version_badge_stylesheet(isDarkTheme(), clickable=True)
        )

    def set_available_update(self, info: dict):
        if not shiboken6.isValid(self) or not shiboken6.isValid(self.newVersionBadge):
            return
        tag = format_version_tag(str((info or {}).get("tag") or ""))
        if not tag or not (info or {}).get("newer"):
            self._available_update = None
            self.newVersionBadge.hide()
            return
        self._available_update = dict(info)
        self.newVersionBadge.setText(L(f"新版本 {tag}", f"New {tag}"))
        self._refresh_update_badge_style()
        self.newVersionBadge.show()

    def _open_available_update(self):
        info = self._available_update
        if not info:
            self._check_update()
            return
        from app.services.updater import _show_update_dialog
        _show_update_dialog(self.window(), info.get("tag", ""), info.get("url", ""), L, info)

    def _check_update(self):
        self.updateBtn.setEnabled(False)
        self.updateBtn.setText(L("检查中…", "Checking…"))
        from app.services.updater import check_for_updates as run_check
        # The 10 s fallback of an earlier check must not re-enable the button
        # while a later check is still running.
        self._update_check_serial = getattr(self, "_update_check_serial", 0) + 1
        serial = self._update_check_serial

        def _done():
            if not shiboken6.isValid(self) or not shiboken6.isValid(self.updateBtn):
                return
            if serial != self._update_check_serial:
                return
            try:
                self.updateBtn.setEnabled(True)
                self.updateBtn.setText(L("检查更新", "Check for Updates"))
            except RuntimeError:
                pass

        # 使用回调在检查完成后恢复按钮状态，同时设置10秒安全超时
        run_check(parent=self.window(), manual=True, on_finished=_done)
        QTimer.singleShot(10000, self, _done)

    @staticmethod
    def _setting_display_name(setting_name: str) -> str:
        return {
            "minimize_to_tray": L("关闭时最小化到托盘", "Minimize to tray on close"),
            "launch_at_startup": L("开机自启动", "Launch at startup"),
            "auto_check_updates": L("启动时自动检查更新", "Auto-check for updates on launch"),
            "china_mirror": L("中国大陆镜像", "Mainland China mirror"),
            "engine": L("引擎选择", "Engine"),
            "default_threads": L("默认并发线程", "Default concurrency"),
            "default_timeout_ms": L("超时(ms)", "Timeout (ms)"),
            "default_rate": L("默认速率上限(QPS)", "Default rate cap"),
            "default_duration": L("默认持续时间(秒)", "Default duration (s)"),
            "default_packet_size": L("默认报文大小(字节)", "Default packet size (bytes)"),
            "mcp_enabled": L("启用内置 HTTP MCP 服务器", "Enable built-in HTTP MCP server"),
            "mcp_port": L("监听端口", "Listen port"),
            "mcp_token": L("访问令牌（可选）", "Access token (optional)"),
        }.get(setting_name, setting_name)

    def _show_preference_save_error(self, setting_name):
        label = self._setting_display_name(setting_name)
        InfoBar.error(
            L("保存失败", "Save Failed"),
            L(f"无法保存设置：{label}：{settings.last_error}",
              f"Could not save setting {label}: {settings.last_error}"),
            parent=self.window(), duration=5000)

    def _save_bool_setting(self, control, name, value):
        if settings.set(name, bool(value)):
            return
        old_value = bool(getattr(settings, name))
        was_blocked = control.blockSignals(True)
        control.setChecked(old_value)
        control.blockSignals(was_blocked)
        self._show_preference_save_error(name)

    def _save_int_setting(self, control, name, value):
        if settings.set(name, int(value)):
            return
        old_value = int(getattr(settings, name))
        was_blocked = control.blockSignals(True)
        control.setValue(old_value)
        control.blockSignals(was_blocked)
        self._show_preference_save_error(name)

    def _engine_changed(self, idx):
        mode = ENGINE_MODES[idx] if 0 <= idx < len(ENGINE_MODES) else "auto"
        if not settings.set("engine", mode):
            was_blocked = self.engineCombo.blockSignals(True)
            self.engineCombo.setCurrentIndex(_engine_index(settings.engine))
            self.engineCombo.blockSignals(was_blocked)
            self._show_preference_save_error("engine")
        self._refresh_engine_status()

    def _refresh_engine_status(self):
        """Say whether the native engine binary is there, so "Native engine"
        failing to start (or Auto quietly using Python) is not a mystery."""
        try:
            from agent.engine_bridge import find_engine_binary
            binary = find_engine_binary()
        except Exception:
            binary = None
        if binary:
            text = L("已找到原生引擎：", "Native engine found: ") + str(binary)
        elif settings.engine == "rust":
            text = L("未找到原生引擎：选择“原生引擎（Rust）”时 HTTP/HTTPS 压测无法启动，请改用“自动（推荐）”。",
                     "Native engine not found: while “Native engine (Rust)” is selected, "
                     "HTTP/HTTPS tests cannot start. Choose “Auto (recommended)” instead.")
        else:
            text = L("未找到原生引擎，HTTP/HTTPS 压测将使用 Python 引擎。",
                     "Native engine not found; HTTP/HTTPS tests use the Python engine.")
        self.engineStatus.setText(text)

    def _read_autostart_state(self) -> bool:
        """读取系统实际的开机自启状态，不支持时回退到配置值。"""
        if autostart.is_supported():
            return bool(autostart.is_enabled())
        return bool(settings.launch_at_startup)

    def _refresh_autostart_switch(self):
        """同步开关显示与系统实际状态，不触发写回信号。"""
        supported = autostart.is_supported()
        self.autoStartSwitch.setEnabled(supported)
        state = self._read_autostart_state()
        was_blocked = self.autoStartSwitch.blockSignals(True)
        self.autoStartSwitch.setChecked(state)
        self.autoStartSwitch.blockSignals(was_blocked)

    def _autostart_changed(self, checked):
        enabled = bool(checked)
        ok, err = autostart.set_enabled(enabled)
        if not ok:
            self._refresh_autostart_switch()
            InfoBar.error(
                L("保存失败", "Save Failed"),
                L(f"无法更新开机自启动设置：{err}",
                  f"Could not update startup setting: {err}"),
                parent=self.window(), duration=5000)
            return
        if not settings.set("launch_at_startup", enabled):
            autostart.set_enabled(not enabled)
            self._refresh_autostart_switch()
            self._show_preference_save_error("launch_at_startup")
            return
        if enabled:
            log.info(L("已开启开机自启动", "Launch at startup enabled"))
            InfoBar.success(
                L("已保存", "Saved"),
                L("已开启开机自启动", "Launch at startup enabled"),
                parent=self.window(), duration=3000)
        else:
            log.info(L("已关闭开机自启动", "Launch at startup disabled"))
            InfoBar.info(
                L("已保存", "Saved"),
                L("已关闭开机自启动", "Launch at startup disabled"),
                parent=self.window(), duration=3000)

    def _active_android_app_url(self) -> str:
        return GITEE_ANDROID_URL if bool(settings.china_mirror) else ANDROID_APP_URL

    def _refresh_android_repo_label(self):
        if bool(settings.china_mirror):
            self.androidRepoLabel.setText(
                L(f"Gitee 镜像：{GITEE_ANDROID_URL}",
                  f"Gitee Mirror: {GITEE_ANDROID_URL}")
            )
        else:
            self.androidRepoLabel.setText(
                L(f"GitHub 仓库：{ANDROID_APP_URL}",
                  f"GitHub Repository: {ANDROID_APP_URL}")
            )

    def _open_android_app_url(self):
        QDesktopServices.openUrl(QUrl(self._active_android_app_url()))

    def _sync_market_mirror_mode(self):
        win = self.window()
        market_view = getattr(win, "market", None) if win is not None and win is not self else None
        market_page = getattr(market_view, "marketPage", None) if market_view is not None else None
        sync = getattr(market_page, "sync_mirror_mode", None)
        if callable(sync):
            sync()

    def _china_mirror_changed(self, checked):
        enabled = bool(checked)
        if not settings.set("china_mirror", enabled):
            was_blocked = self.chinaMirrorSwitch.blockSignals(True)
            self.chinaMirrorSwitch.setChecked(bool(settings.china_mirror))
            self.chinaMirrorSwitch.blockSignals(was_blocked)
            self._show_preference_save_error("china_mirror")
            return
        self._refresh_android_repo_label()
        self._sync_market_mirror_mode()
        if enabled:
            log.info(L("已开启中国大陆镜像（Gitee）", "Mainland China mirror (Gitee) enabled"))
            InfoBar.success(
                L("已保存", "Saved"),
                L("已开启中国大陆镜像（Gitee）", "Mainland China mirror (Gitee) enabled"),
                parent=self.window(), duration=3000)
        else:
            log.info(L("已关闭中国大陆镜像，已切回 GitHub", "Mainland China mirror disabled; switched back to GitHub"))
            InfoBar.info(
                L("已保存", "Saved"),
                L("已关闭中国大陆镜像，已切回 GitHub", "Mainland China mirror disabled; switched back to GitHub"),
                parent=self.window(), duration=3000)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_autostart_switch()
        self._refresh_engine_status()   # the engine may have been built meanwhile
        self._refresh_mcp_status()

    def _get_mcp_manager(self, *, create: bool = False):
        win = self.window()
        if win is self or win is None:
            return None
        if create:
            ensure = getattr(win, "ensure_mcp_manager", None)
            return ensure() if callable(ensure) else None
        return getattr(win, "_mcp_manager", None)

    def _refresh_mcp_status(self):
        mgr = self._get_mcp_manager(create=False)
        if mgr is not None and mgr.running:
            text = L("运行中：", "Running: ") + mgr.url
        elif mgr is not None and mgr.last_error:
            text = L("启动失败：", "Failed to start: ") + mgr.last_error
        elif settings.mcp_enabled:
            host = str(settings.mcp_host or "127.0.0.1")
            bracket = f"[{host}]" if ":" in host and not host.startswith("[") else host
            port = int(settings.mcp_port or 8765)
            text = L("已启用（待启动）：", "Enabled (pending start): ") + f"http://{bracket}:{port}/mcp"
        else:
            text = L("未运行。也可以直接通过命令行运行 python mcp_server.py 以 stdio 模式接入 AI Agent。",
                     "Stopped. You can also connect AI agents over stdio using: python mcp_server.py")
        self.mcpStatusLabel.setText(text)

    def _mcp_toggled(self, checked):
        enabled = bool(checked)
        if not settings.set("mcp_enabled", enabled):
            was_blocked = self.mcpSwitch.blockSignals(True)
            self.mcpSwitch.setChecked(bool(settings.mcp_enabled))
            self.mcpSwitch.blockSignals(was_blocked)
            self._show_preference_save_error("mcp_enabled")
            return
        mgr = self._get_mcp_manager(create=enabled)
        if mgr is not None:
            if enabled:
                try:
                    url = mgr.start()
                    InfoBar.success(L("MCP 服务器已启动", "MCP Server Started"), url,
                                    parent=self.window(), duration=4000)
                except Exception as exc:
                    settings.set("mcp_enabled", False)
                    was_blocked = self.mcpSwitch.blockSignals(True)
                    self.mcpSwitch.setChecked(False)
                    self.mcpSwitch.blockSignals(was_blocked)
                    InfoBar.error(L("MCP 启动失败", "MCP Start Failed"), str(exc),
                                  parent=self.window(), duration=6000)
            else:
                mgr.stop()
                InfoBar.info(L("MCP 服务器已停止", "MCP Server Stopped"),
                             L("内置 HTTP MCP 服务已关闭。", "Built-in HTTP MCP server stopped."),
                             parent=self.window(), duration=3000)
        self._refresh_mcp_status()

    def _mcp_port_changed(self, value):
        port = int(value)
        if not settings.set("mcp_port", port):
            was_blocked = self.mcpPortSpin.blockSignals(True)
            self.mcpPortSpin.setValue(int(settings.mcp_port or 8765))
            self.mcpPortSpin.blockSignals(was_blocked)
            self._show_preference_save_error("mcp_port")
            return
        if bool(settings.mcp_enabled):
            mgr = self._get_mcp_manager(create=True)
            if mgr is not None:
                try:
                    if mgr.running:
                        mgr.restart()
                    else:
                        mgr.start()
                except Exception as exc:
                    InfoBar.error(L("MCP 重启失败", "MCP Restart Failed"), str(exc),
                                  parent=self.window(), duration=6000)
        self._refresh_mcp_status()

    def _mcp_token_changed(self) -> bool:
        token = self.mcpTokenEdit.text().strip()
        if token == str(settings.mcp_token or ""):
            return True
        if not settings.set("mcp_token", token):
            was_blocked = self.mcpTokenEdit.blockSignals(True)
            self.mcpTokenEdit.setText(str(settings.mcp_token or ""))
            self.mcpTokenEdit.blockSignals(was_blocked)
            self._show_preference_save_error("mcp_token")
            return False
        ok = True
        if bool(settings.mcp_enabled):
            mgr = self._get_mcp_manager(create=True)
            if mgr is not None:
                try:
                    if mgr.running:
                        mgr.restart()
                    else:
                        mgr.start()
                except Exception as exc:
                    ok = False
                    InfoBar.error(L("MCP 重启失败", "MCP Restart Failed"), str(exc),
                                  parent=self.window(), duration=6000)
        self._refresh_mcp_status()
        return ok

    def _mcp_generate_token(self):
        import secrets
        token = secrets.token_urlsafe(24)
        self.mcpTokenEdit.setText(token)
        if self._mcp_token_changed():
            InfoBar.success(L("已生成访问令牌", "Token Generated"),
                            L("已保存新的 MCP Bearer 访问令牌。", "Saved new MCP Bearer access token."),
                            parent=self.window(), duration=3000)

    def _copy_mcp_config(self, kind: str):
        import json
        from app.mcp.gui_bridge import build_client_config_snippets
        snippets = build_client_config_snippets(
            host=str(settings.mcp_host or "127.0.0.1"),
            port=int(settings.mcp_port or 8765),
            token=str(settings.mcp_token or ""),
        )
        mgr = self._get_mcp_manager(create=False)
        if kind == "http" and mgr is not None and mgr.running and mgr.url:
            snippets["http"]["mcpServers"]["flowbench"]["url"] = mgr.url
        text = json.dumps(snippets[kind], ensure_ascii=False, indent=2)
        QApplication.clipboard().setText(text)
        InfoBar.success(
            L("已复制 MCP 配置", "MCP Config Copied"),
            L(f"已将 {kind} 客户端配置 JSON 复制到剪贴板。",
              f"Copied {kind} client configuration JSON to the clipboard."),
            parent=self.window(), duration=3000)

    def _theme_changed(self, checked):
        theme = "dark" if checked else "light"
        if not settings.set("theme", theme):
            was_blocked = self.darkSwitch.blockSignals(True)
            self.darkSwitch.setChecked(settings.theme == "dark")
            self.darkSwitch.blockSignals(was_blocked)
            InfoBar.error(
                L("保存失败", "Save Failed"),
                L(f"无法保存主题设置：{settings.last_error}",
                  f"Could not save the theme setting: {settings.last_error}"),
                parent=self.window(), duration=5000)
            return

        target_theme = Theme.DARK if checked else Theme.LIGHT

        def _apply_theme(use_lazy: bool):
            if use_lazy:
                _call_with_lazy(setTheme, target_theme)
            else:
                setTheme(target_theme)

        def _apply_accent(use_lazy: bool):
            # setTheme() rebuilds the global Fluent stylesheet and some versions
            # reset the accent color while doing so. Reapply the persisted accent
            # after every light/dark switch so appearance settings stay intact.
            accent = QColor(str(settings.theme_color))
            if use_lazy:
                _call_with_lazy(setThemeColor, accent)
            else:
                setThemeColor(accent)

        _run_appearance_with_busy(
            self,
            L("正在切换主题...", "Switching theme..."),
            L("正在应用深色模式", "Applying dark mode")
            if checked else L("正在应用浅色模式", "Applying light mode"),
            (_apply_theme, _apply_accent),
        )

    def _animation_changed(self, checked):
        """保存动画偏好并立即应用到主窗口。"""
        if not settings.set("animations_enabled", bool(checked)):
            was_blocked = self.animationSwitch.blockSignals(True)
            self.animationSwitch.setChecked(not checked)
            self.animationSwitch.blockSignals(was_blocked)
            InfoBar.error(
                L("保存失败", "Save Failed"),
                L(f"无法保存动画设置：{settings.last_error}",
                  f"Could not save the animation setting: {settings.last_error}"),
                parent=self.window(), duration=5000)
            return
        apply_setting = getattr(
            self.window(), "set_page_animations_enabled", None)
        if callable(apply_setting):
            apply_setting(bool(checked))

    def _lang_changed(self, idx):
        language = {0: "auto", 1: "zh-CN", 2: "en-US"}.get(idx, "auto")
        if not settings.set("language", language):
            was_blocked = self.langCombo.blockSignals(True)
            self.langCombo.setCurrentIndex(
                {"auto": 0, "zh-CN": 1, "en-US": 2}.get(settings.language, 0))
            self.langCombo.blockSignals(was_blocked)
            InfoBar.error(
                L("保存失败", "Save Failed"),
                L(f"无法保存语言设置：{settings.last_error}",
                  f"Could not save the language setting: {settings.last_error}"),
                parent=self.window(), duration=5000)
            return
        InfoBar.success(L("已保存", "Saved"),
                        L("界面语言将在重启后完全生效", "Language fully applies after restart"),
                        parent=self.window())

    def _sync_preference_controls(self):
        """从 settings 同步本页控件，不触发写回信号。"""
        controls = (
            (self.darkSwitch, "setChecked", settings.theme == "dark"),
            (self.animationSwitch, "setChecked",
             bool(settings.animations_enabled)),
            (self.traySwitch, "setChecked", bool(settings.minimize_to_tray)),
            (self.autoUpdateSwitch, "setChecked", bool(settings.auto_check_updates)),
            (self.chinaMirrorSwitch, "setChecked", bool(settings.china_mirror)),
            (self.langCombo, "setCurrentIndex",
             {"auto": 0, "zh-CN": 1, "en-US": 2}.get(settings.language, 0)),
            (self.threadSpin, "setValue", int(settings.default_threads)),
            (self.timeoutSpin, "setValue", int(settings.default_timeout_ms)),
            (self.rateSpin, "setValue", int(settings.default_rate)),
            (self.durationSpin, "setValue", int(settings.default_duration)),
            (self.packetSizeSpin, "setValue", int(settings.default_packet_size)),
            (self.engineCombo, "setCurrentIndex", _engine_index(settings.engine)),
            (self.mcpSwitch, "setChecked", bool(settings.mcp_enabled)),
            (self.mcpPortSpin, "setValue", int(settings.mcp_port or 8765)),
            (self.mcpTokenEdit, "setText", str(settings.mcp_token or "")),
        )
        for control, setter, value in controls:
            was_blocked = control.blockSignals(True)
            getattr(control, setter)(value)
            control.blockSignals(was_blocked)
        self.colorPicker._refresh()
        self._refresh_autostart_switch()
        self._refresh_android_repo_label()
        self._sync_market_mirror_mode()
        self._refresh_engine_status()
        self._refresh_mcp_status()

    def _apply_preference_theme(self):
        """恢复/重置后立即应用外观偏好。"""
        setTheme(Theme.DARK if settings.theme == "dark" else Theme.LIGHT)
        setThemeColor(QColor(str(settings.theme_color)))
        self.colorPicker._refresh()
        apply_setting = getattr(
            self.window(), "set_page_animations_enabled", None)
        if callable(apply_setting):
            apply_setting(bool(settings.animations_enabled))

    def _show_language_restart_notice(self):
        InfoBar.info(
            L("需要重启", "Restart Required"),
            L("已恢复语言偏好，界面语言将在重启后完全生效。",
              "The language preference was restored and will fully apply after restart."),
            parent=self.window(), duration=5000)

    def _export_settings_backup(self):
        import os
        import time

        default_name = f"flowbench-settings-{time.strftime('%Y%m%d')}.json"
        path, _ = QFileDialog.getSaveFileName(
            self, L("导出设置备份", "Export settings backup"), default_name,
            L("JSON 设置备份 (*.json)", "JSON settings backup (*.json)"))
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".json"
        try:
            count = settings.export_backup(path, APP_VERSION)
        except Exception as e:
            InfoBar.error(
                L("导出失败", "Export Failed"),
                L(f"无法写入设置备份：{e}", f"Could not write the settings backup: {e}"),
                parent=self.window(), duration=6000)
            return
        InfoBar.success(
            L("备份已导出", "Backup Exported"),
            L(f"已写入 {count} 项安全偏好，敏感数据未包含。",
              f"Saved {count} safe preferences; sensitive data was excluded."),
            parent=self.window(), duration=4000)

    def _import_settings_backup(self):
        import os

        path, _ = QFileDialog.getOpenFileName(
            self, L("恢复设置备份", "Restore settings backup"), "",
            L("JSON 设置备份 (*.json);;所有文件 (*.*)",
              "JSON settings backup (*.json);;All files (*.*)"))
        if not path:
            return
        box = MessageBox(
            L("恢复设置备份", "Restore Settings Backup"),
            L("将使用备份中的安全偏好覆盖当前偏好。恢复前会自动创建 settings.json.bak；"
              "授权目标、访问令牌、插件私有数据和测试历史不会改变。是否继续？",
              "Safe preferences in the backup will replace the current preferences. "
              "A settings.json.bak file will be created first; authorized targets, access tokens, "
              "private plugin data and test history will not change. Continue?"),
            self.window())
        box.yesButton.setText(L("确定", "OK"))
        box.cancelButton.setText(L("取消", "Cancel"))
        if not box.exec():
            return

        old_language = settings.language
        try:
            result = settings.import_backup(path)
        except Exception as e:
            InfoBar.error(
                L("恢复失败", "Restore Failed"),
                L(f"备份无效、版本不兼容或无法写入：{e}",
                  f"The backup is invalid, incompatible, or could not be written: {e}"),
                parent=self.window(), duration=7000)
            return

        self._sync_preference_controls()
        self._apply_preference_theme()
        applied = len(result["applied"])
        ignored = len(result["ignored"])
        backup_name = os.path.basename(result["backup_path"])
        detail = L(
            f"已恢复 {applied} 项偏好；原设置已保存为 {backup_name}。",
            f"Restored {applied} preferences; previous settings were saved as {backup_name}.")
        if ignored:
            detail += L(f" 已安全忽略 {ignored} 个非白名单字段。",
                        f" Safely ignored {ignored} non-allowlisted fields.")
        InfoBar.success(L("设置已恢复", "Settings Restored"), detail,
                        parent=self.window(), duration=5000)
        if old_language != settings.language:
            self._show_language_restart_notice()

    def _reset_preferences(self):
        box = MessageBox(
            L("恢复偏好默认", "Reset Preferences"),
            L("将重置外观、语言、默认测试参数、托盘和更新偏好。"
              "授权状态、授权目标、访问令牌、插件及其私有数据不会被清除。是否继续？",
              "This resets appearance, language, test defaults, tray and update preferences. "
              "Consent, authorized targets, access tokens, plugins and private plugin data will not be cleared. Continue?"),
            self.window())
        box.yesButton.setText(L("确定", "OK"))
        box.cancelButton.setText(L("取消", "Cancel"))
        if not box.exec():
            return

        old_language = settings.language
        try:
            changed = settings.reset_preferences()
        except Exception as e:
            InfoBar.error(
                L("重置失败", "Reset Failed"),
                L(f"无法保存默认偏好：{e}", f"Could not save default preferences: {e}"),
                parent=self.window(), duration=6000)
            return

        self._sync_preference_controls()
        self._apply_preference_theme()
        InfoBar.success(
            L("偏好已重置", "Preferences Reset"),
            L(f"已恢复 {len(changed)} 项默认偏好，敏感状态保持不变。",
              f"Restored {len(changed)} default preferences; sensitive state was preserved."),
            parent=self.window(), duration=4000)
        if old_language != settings.language:
            self._show_language_restart_notice()

    def _diagnostic_summary(self):
        """生成适合粘贴给维护者的脱敏纯文本摘要。"""
        import os
        import platform
        import sys
        from collections import Counter
        from datetime import datetime

        from PySide6 import __version__ as pyside_version
        from PySide6.QtCore import qVersion

        try:
            from importlib.metadata import version
            fluent_version = version("PySide6-Fluent-Widgets")
        except Exception:
            fluent_version = L("未知", "Unknown")

        try:
            from app.services.plugins import plugin_manager
            records = plugin_manager.records()
            plugin_states = Counter(rec.state for rec in records)
            plugin_total = len(records)
        except Exception:
            plugin_states = Counter()
            plugin_total = 0

        safe = settings.safe_snapshot()
        log_exists = os.path.isfile(log.file_path)
        log_size = os.path.getsize(log.file_path) if log_exists else 0
        crash_path = os.path.join(os.path.dirname(log.file_path), "crash.log")
        crash_exists = os.path.isfile(crash_path)
        crash_size = os.path.getsize(crash_path) if crash_exists else 0
        settings_dir = os.path.dirname(settings.path)
        settings_writable = os.access(settings_dir, os.W_OK)

        yes_no = lambda value: L("是", "Yes") if value else L("否", "No")
        theme_name = L("深色", "Dark") if safe["theme"] == "dark" else L("浅色", "Light")
        language_name = {
            "auto": L("跟随系统", "System"),
            "zh-CN": L("简体中文", "Simplified Chinese"),
            "en-US": "English",
        }.get(safe["language"], safe["language"])
        mode_name = L("打包版本", "Packaged") if getattr(sys, "frozen", False) else L("源码运行", "Source")

        lines = [
            "FlowBench — " + L("脱敏诊断摘要", "Redacted Diagnostic Summary"),
            L("生成时间：", "Generated: ") + datetime.now().astimezone().isoformat(timespec="seconds"),
            L("应用版本：", "App version: ") + f"{APP_VERSION} ({mode_name})",
            L("操作系统：", "OS: ") + " ".join(filter(None, (
                platform.system(), platform.release(), platform.machine()))),
            L("Python：", "Python: ") + platform.python_version(),
            L("PySide6 / Qt：", "PySide6 / Qt: ") + f"{pyside_version} / {qVersion()}",
            L("Fluent Widgets：", "Fluent Widgets: ") + fluent_version,
            L("主题 / 强调色：", "Theme / accent: ") + f"{theme_name} / {safe['theme_color']}",
            L("语言：", "Language: ") + language_name,
            L("页面动画：", "Page animations: ")
            + yes_no(safe["animations_enabled"]),
            L("默认线程 / 超时 / QPS：", "Defaults threads / timeout / QPS: ")
            + f"{safe['default_threads']} / {safe['default_timeout_ms']} ms / {safe['default_rate']}",
            L("默认时长 / 数据包：", "Default duration / packet: ")
            + f"{safe['default_duration']} s / {safe['default_packet_size']} B",
            L("最小化到托盘 / 自动更新：", "Tray minimize / auto update: ")
            + f"{yes_no(safe['minimize_to_tray'])} / {yes_no(safe['auto_check_updates'])}",
            L("压测引擎：", "Load engine: ") + safe["engine"],
            L("中国大陆镜像：", "Mainland China mirror: ") + yes_no(safe["china_mirror"]),
            L("设置目录可写：", "Settings directory writable: ") + yes_no(settings_writable),
            L("审计日志：", "Audit log: ")
            + (L(f"可用（{log_size} 字节）", f"Available ({log_size} bytes)")
               if log_exists else L("不存在", "Not found")),
            L("崩溃日志：", "Crash log: ")
            + (L(f"可用（{crash_size} 字节）", f"Available ({crash_size} bytes)")
               if crash_exists else L("不存在", "Not found")),
            L("插件（总数/运行/禁用/错误/未加载）：",
              "Plugins (total/running/disabled/error/unloaded): ")
            + f"{plugin_total}/{plugin_states['loaded']}/{plugin_states['disabled']}/"
              f"{plugin_states['error']}/{plugin_states['unloaded']}",
            L("隐私：已排除令牌、授权目标、测试目标、插件私有数据、搜索历史和本机绝对路径。",
              "Privacy: tokens, authorized/test targets, private plugin data, search history and absolute local paths are excluded."),
        ]
        return "\n".join(lines)

    def _copy_diagnostic_summary(self):
        try:
            summary = self._diagnostic_summary()
            QApplication.clipboard().setText(summary)
        except Exception as e:
            InfoBar.error(
                L("复制失败", "Copy Failed"),
                L(f"无法生成诊断摘要：{e}", f"Could not create the diagnostic summary: {e}"),
                parent=self.window(), duration=6000)
            return
        InfoBar.success(
            L("已复制", "Copied"),
            L("脱敏诊断摘要已复制到剪贴板。", "The redacted diagnostic summary was copied to the clipboard."),
            parent=self.window(), duration=3000)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, L("导出日志", "Export log"),
                                              "flowbench-audit.log",
                                              L("日志文件 (*.log *.txt)",
                                                "Log files (*.log *.txt)"))
        if not path:
            return
        import os
        if not os.path.splitext(path)[1]:
            path += ".log"
        try:
            n = log.export_text(path)
        except Exception as e:
            InfoBar.error(L("导出失败", "Export Failed"), str(e),
                          parent=self.window(), duration=6000)
            return
        InfoBar.success(L("导出成功", "Exported"),
                        L(f"{n} 条记录", f"{n} entries"), parent=self.window())

    def _open_dir(self):
        import os
        folder = os.path.dirname(log.file_path)
        try:
            os.makedirs(folder, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(folder)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        except Exception as e:
            InfoBar.error(L("打开失败", "Open Failed"), str(e),
                          parent=self.window(), duration=5000)
