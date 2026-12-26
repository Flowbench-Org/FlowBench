"""手机互联页：局域网 / Tailscale 二维码配对、端口配置与已配对安卓设备管理。"""
from __future__ import annotations

import datetime
import threading
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QApplication, QBoxLayout, QFrame, QHBoxLayout,
                               QLabel, QVBoxLayout, QWidget)
from qfluentwidgets import (BodyLabel, CaptionLabel, ComboBox, InfoBar,
                            InfoBarPosition, MessageBox, PrimaryPushButton,
                            PushButton, ScrollArea, SimpleCardWidget, SpinBox,
                            StrongBodyLabel, SubtitleLabel, SwitchButton,
                            isDarkTheme, qconfig, setCustomStyleSheet)

from app.services.mobile_companion import (DEFAULT_MOBILE_PORT,
                                           add_companion_firewall_rule,
                                           list_companion_addresses)
from app.services.qrcode_gen import encode_qr, render_qr_matrix_qimage, render_qr_qimage
from app.services.settings import settings
from app.ui.i18n import L
from app.ui.settings_view import SettingRow


def _kind_label(kind: str) -> str:
    return {
        "tailscale": "Tailscale",
        "vpn": L("VPN / 虚拟局域网", "VPN / Virtual LAN"),
        "lan": L("局域网", "LAN"),
        "virtual": L("虚拟网卡", "Virtual"),
        "custom": L("自定义", "Custom"),
    }.get(kind, L("网络", "Network"))


def _format_last_seen(ts: int, active: bool) -> str:
    if active:
        return L("当前在线", "Online now")
    if not ts:
        return L("尚无活动记录", "No activity yet")
    delta = max(0, int(time.time() - ts))
    if delta < 60:
        return L(f"{delta} 秒前", f"{delta}s ago")
    if delta < 3600:
        return L(f"{delta // 60} 分钟前", f"{delta // 60}m ago")
    dt = datetime.datetime.fromtimestamp(ts)
    return dt.strftime("%Y-%m-%d %H:%M")


class MobileCompanionView(ScrollArea):
    """Desktop companion page for pairing and managing FlowBench Android clients."""

    _op_finished = Signal(str, object, object)  # action, payload, error

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("mobileView")
        self.view = QWidget(self)
        self.setWidget(self.view)
        self.setWidgetResizable(True)
        self.enableTransparentBackground()

        self._addresses = []
        self._last_qr_text = ""
        self._current_pairing = None
        self._signal_connected = False
        self._op_busy = False
        self._op_serial = 0
        self._device_rows = {}
        self._device_row_order = []
        self._op_finished.connect(self._on_op_finished)

        root = QVBoxLayout(self.view)
        root.setContentsMargins(28, 22, 28, 28)
        root.setSpacing(14)

        root.addWidget(SubtitleLabel(L("手机互联", "Mobile Companion"), self.view))
        intro = CaptionLabel(
            L(
                "连接 FlowBench 安卓客户端，在手机上实时查看本机及服务器节点状态，并远程控制任务的启动、暂停与停止。"
                "两台设备需位于同一局域网，或通过 Tailscale 等组网工具互联（本软件不提供内网穿透服务）。",
                "Pair with the FlowBench Android app to monitor this PC and server agents and remotely start, pause, or stop tasks. "
                "Both devices must share the same LAN or a virtual LAN such as Tailscale (no built-in tunneling is provided).",
            ),
            self.view,
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        self._columns_layout = QHBoxLayout()
        self._columns_layout.setSpacing(14)

        self._config_card = self._build_config_card()
        self._qr_card = self._build_qr_card()
        self._config_card.setMinimumWidth(420)
        self._qr_card.setMinimumWidth(360)
        self._columns_layout.addWidget(self._config_card, 6, Qt.AlignmentFlag.AlignTop)
        self._columns_layout.addWidget(self._qr_card, 5, Qt.AlignmentFlag.AlignTop)
        root.addLayout(self._columns_layout)

        self._devices_card = self._build_devices_card()
        root.addWidget(self._devices_card)
        root.addStretch(1)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._on_tick)

        qconfig.themeChanged.connect(self._refresh_theme_styles)
        # 启动时不阻塞扫描网卡；在 showEvent() 真正打开页面时再探测局域网/Tailscale IP
        self._apply_addresses_list([])
        self._refresh_theme_styles()
        self.refresh_all()

    def _build_config_card(self) -> SimpleCardWidget:
        card = SimpleCardWidget(self.view)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(8)
        lay.addWidget(StrongBodyLabel(L("连接服务设置", "Companion Service"), card))

        self.enableSwitch = SwitchButton()
        self.enableSwitch.setChecked(bool(settings.mobile_enabled))
        self.enableSwitch.checkedChanged.connect(self._on_enable_toggled)
        lay.addWidget(SettingRow(
            L("启用手机互联服务", "Enable Mobile Companion"),
            L("在局域网端口监听来自 FlowBench 安卓版的配对与控制请求。",
              "Listen on a LAN port for pairing and control requests from FlowBench Android."),
            self.enableSwitch,
            card,
        ))

        self.portSpin = SpinBox()
        self.portSpin.setRange(1024, 65535)
        self.portSpin.setValue(int(settings.mobile_port or DEFAULT_MOBILE_PORT))
        self.portSpin.setFixedWidth(130)
        self.portSpin.valueChanged.connect(self._on_port_changed)
        lay.addWidget(SettingRow(
            L("监听端口", "Listen port"),
            L("手机与电脑通信使用的 TCP 端口（默认 18765）；修改后若服务运行中会自动重启。",
              "TCP port used between Android and this PC (default 18765); restarts automatically if running."),
            self.portSpin,
            card,
        ))

        ip_wrap = QWidget(card)
        ip_row = QHBoxLayout(ip_wrap)
        ip_row.setContentsMargins(0, 0, 0, 0)
        ip_row.setSpacing(6)
        self.ipCombo = ComboBox(ip_wrap)
        self.ipCombo.setMinimumWidth(210)
        self.ipCombo.currentIndexChanged.connect(self._on_ip_changed)
        self.refreshIpBtn = PushButton(L("刷新", "Refresh"), ip_wrap)
        self.refreshIpBtn.clicked.connect(self._on_refresh_ips)
        ip_row.addWidget(self.ipCombo)
        ip_row.addWidget(self.refreshIpBtn)
        lay.addWidget(SettingRow(
            L("优先网络地址", "Preferred address"),
            L("二维码会自动包含所有可用局域网与 Tailscale 地址，手机将优先尝试此处选中的地址。",
              "The QR code includes all active LAN and Tailscale addresses; Android tries the selected one first."),
            ip_wrap,
            card,
        ))

        self.controlSwitch = SwitchButton()
        self.controlSwitch.setChecked(bool(settings.mobile_allow_control))
        self.controlSwitch.checkedChanged.connect(self._on_control_toggled)
        lay.addWidget(SettingRow(
            L("允许手机远程控制任务", "Allow remote task control"),
            L("开启后手机可启动、暂停、恢复和停止电脑及服务器任务；关闭后手机仅能只读监控。",
              "When enabled, paired phones can start, pause, resume, and stop PC and server jobs; when off, phones are read-only."),
            self.controlSwitch,
            card,
        ))

        self.allowPowerSwitch = SwitchButton()
        self.allowPowerSwitch.setChecked(bool(settings.mobile_allow_power))
        self.allowPowerSwitch.checkedChanged.connect(self._on_power_toggled)
        lay.addWidget(SettingRow(
            L("允许手机远程关闭电脑", "Allow remote PC shutdown"),
            L("开启后已配对手机可在二次确认后远程关闭此电脑（需同时开启远程控制）。",
              "When enabled, paired phones can shut down this PC after confirmation (requires remote control)."),
            self.allowPowerSwitch,
            card,
        ))

        self.serviceStatusLabel = CaptionLabel("", card)
        self.serviceStatusLabel.setWordWrap(True)
        lay.addWidget(self.serviceStatusLabel)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.firewallBtn = PushButton(L("放行 Windows 防火墙", "Allow in Windows Firewall"), card)
        self.firewallBtn.clicked.connect(self._on_allow_firewall)
        self.rotateCodeBtn = PushButton(L("刷新配对码", "New Pairing Code"), card)
        self.rotateCodeBtn.clicked.connect(self._on_rotate_code)
        btn_row.addWidget(self.firewallBtn)
        btn_row.addWidget(self.rotateCodeBtn)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)

        tip = CaptionLabel(
            L(
                "提示：如果手机扫描后无法连接，请确认两台设备已接入同一 Wi-Fi / 局域网或同一 Tailscale 网络，并点击上方“放行 Windows 防火墙”。",
                "Tip: if Android cannot reach this PC after scanning, verify both devices share the same Wi-Fi/LAN or Tailscale network and allow the port in Windows Firewall.",
            ),
            card,
        )
        tip.setWordWrap(True)
        lay.addWidget(tip)
        return card

    def _build_qr_card(self) -> SimpleCardWidget:
        card = SimpleCardWidget(self.view)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(StrongBodyLabel(L("扫码连接手机", "Scan to Pair"), card))

        # Keep QR plate solid white in both themes so every phone camera decodes reliably.
        self.qrFrame = QFrame(card)
        self.qrFrame.setFixedSize(256, 256)
        qr_lay = QVBoxLayout(self.qrFrame)
        qr_lay.setContentsMargins(12, 12, 12, 12)
        qr_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qrLabel = QLabel(self.qrFrame)
        self.qrLabel.setFixedSize(232, 232)
        self.qrLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qrLabel.setWordWrap(True)
        qr_lay.addWidget(self.qrLabel, 0, Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.qrFrame, 0, Qt.AlignmentFlag.AlignHCenter)

        self.quickEnableBtn = PrimaryPushButton(
            L("开启服务并生成二维码", "Enable Service & Show QR"), card
        )
        self.quickEnableBtn.clicked.connect(self._quick_enable)
        lay.addWidget(self.quickEnableBtn, 0, Qt.AlignmentFlag.AlignHCenter)

        code_row = QHBoxLayout()
        code_row.setSpacing(8)
        code_row.addStretch(1)
        self.pairCodeLabel = QLabel("----", card)
        self.pairCodeLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        code_row.addWidget(self.pairCodeLabel)
        self.copyCodeBtn = PushButton(L("复制配对码", "Copy Code"), card)
        self.copyCodeBtn.clicked.connect(self._copy_pair_code)
        code_row.addWidget(self.copyCodeBtn)
        code_row.addStretch(1)
        lay.addLayout(code_row)

        self.pairCountdownLabel = CaptionLabel("", card)
        self.pairCountdownLabel.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.pairCountdownLabel)

        addr_row = QHBoxLayout()
        addr_row.setSpacing(8)
        self.addrPreviewLabel = CaptionLabel("", card)
        self.addrPreviewLabel.setWordWrap(True)
        self.copyAddrBtn = PushButton(L("复制地址", "Copy Address"), card)
        self.copyAddrBtn.clicked.connect(self._copy_address)
        addr_row.addWidget(self.addrPreviewLabel, 1)
        addr_row.addWidget(self.copyAddrBtn)
        lay.addLayout(addr_row)

        steps = CaptionLabel(
            L(
                "1. 在安卓手机上打开 FlowBench 客户端并进入设置向导\n"
                "2. 扫描上方二维码，或手动输入地址与配对码\n"
                "3. 配对成功后即可实时查看占用、进度、服务器节点并远程控制任务",
                "1. Open FlowBench on your Android device and start the setup wizard\n"
                "2. Scan the QR code above, or enter the address and pairing code manually\n"
                "3. Once paired, monitor usage, progress, and server nodes, and control tasks remotely",
            ),
            card,
        )
        steps.setWordWrap(True)
        lay.addWidget(steps)
        return card

    def _build_devices_card(self) -> SimpleCardWidget:
        card = SimpleCardWidget(self.view)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(10)

        head = QHBoxLayout()
        self.devicesTitle = StrongBodyLabel(L("已配对的安卓设备", "Paired Android Devices"), card)
        head.addWidget(self.devicesTitle)
        head.addStretch(1)
        self.revokeAllBtn = PushButton(L("全部移除", "Revoke All"), card)
        self.revokeAllBtn.clicked.connect(self._on_revoke_all)
        head.addWidget(self.revokeAllBtn)
        lay.addLayout(head)

        self.devicesEmptyLabel = CaptionLabel(
            L("尚未配对任何手机设备。开启上方服务并用 FlowBench 安卓版扫描二维码即可连接。",
              "No Android devices paired yet. Enable the service above and scan the QR code from FlowBench Android."),
            card,
        )
        self.devicesEmptyLabel.setWordWrap(True)
        lay.addWidget(self.devicesEmptyLabel)

        self.devicesListLayout = QVBoxLayout()
        self.devicesListLayout.setSpacing(8)
        lay.addLayout(self.devicesListLayout)
        return card

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = self.width() < 960
        direction = (
            QBoxLayout.Direction.TopToBottom if narrow
            else QBoxLayout.Direction.LeftToRight
        )
        if self._columns_layout.direction() != direction:
            self._columns_layout.setDirection(direction)
        self._config_card.setMinimumWidth(0 if narrow else 420)
        self._qr_card.setMinimumWidth(0 if narrow else 360)

    def showEvent(self, event):
        super().showEvent(event)
        self._connect_manager_signal()
        self._reload_addresses()
        self.refresh_all()
        if not self._tick_timer.isActive():
            self._tick_timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        if self._tick_timer.isActive():
            self._tick_timer.stop()

    def _get_manager(self, *, create: bool = False):
        win = self.window()
        if win is self or win is None:
            return None
        if create:
            ensure = getattr(win, "ensure_mobile_companion", None)
            return ensure() if callable(ensure) else None
        return getattr(win, "_mobile_manager", None)

    def _connect_manager_signal(self):
        if self._signal_connected:
            return
        mgr = self._get_manager(create=False)
        if mgr is not None:
            mgr.changed.connect(self._on_service_changed)
            self._signal_connected = True

    def _on_service_changed(self, kind: str, data):
        if self._op_busy and kind == "state":
            return
        if kind == "device_paired" and isinstance(data, dict):
            name = str(data.get("device_name") or data.get("device_id") or "Android")
            InfoBar.success(
                L("手机配对成功", "Android Paired"),
                L(f"已连接设备：{name}", f"Connected device: {name}"),
                parent=self.window(),
                position=InfoBarPosition.TOP,
                duration=4500,
            )
        self.refresh_all()

    def _refresh_theme_styles(self, *_):
        border = "rgba(255,255,255,0.18)" if isDarkTheme() else "rgba(0,0,0,0.12)"
        self.qrFrame.setStyleSheet(
            f"QFrame {{ background-color: #FFFFFF; border: 1px solid {border}; border-radius: 12px; }}"
        )
        code_color = "#8CCBFF" if isDarkTheme() else "#0067C0"
        self.pairCodeLabel.setStyleSheet(
            f"font-size: 22px; font-weight: 700; letter-spacing: 2px; color: {code_color}; background: transparent;"
        )

    def _set_controls_busy(self, busy: bool):
        self._op_busy = bool(busy)
        self.enableSwitch.setEnabled(not busy)
        self.quickEnableBtn.setEnabled(not busy)
        self.portSpin.setEnabled(not busy)
        self.ipCombo.setEnabled(not busy)
        self.refreshIpBtn.setEnabled(not busy)
        self.rotateCodeBtn.setEnabled(not busy and bool(self._get_manager(create=False) and self._get_manager(create=False).running))

    def _show_busy(self, title: str, subtitle: str = ""):
        win = self.window()
        if hasattr(win, "show_busy"):
            win.show_busy(title, subtitle)

    def _hide_busy(self):
        win = self.window()
        if hasattr(win, "hide_busy"):
            win.hide_busy()

    def _run_service_op(self, action: str, busy_title: str, busy_sub: str, worker_fn):
        """Show Fluent BusyOverlay and run start/stop/restart + QR work off the UI thread."""
        self._op_serial += 1
        serial = self._op_serial
        self._set_controls_busy(True)
        self._show_busy(busy_title, busy_sub)

        def _launch():
            if serial != self._op_serial:
                return

            def _bg():
                try:
                    payload = worker_fn()
                    err = None
                except Exception as exc:
                    payload = None
                    err = exc
                try:
                    self._op_finished.emit(f"{action}:{serial}", payload, err)
                except RuntimeError:
                    pass

            threading.Thread(target=_bg, daemon=True, name=f"flowbench-mobile-{action}").start()

        # Give BusyOverlay one paint cycle before kicking off the worker thread,
        # matching StressView's startup overlay behavior.
        QTimer.singleShot(40, _launch)

    def _apply_addresses_list(self, addrs):
        self._addresses = list(addrs or [])
        preferred = str(settings.mobile_preferred_ip or "").strip()
        was_blocked = self.ipCombo.blockSignals(True)
        try:
            self.ipCombo.clear()
            self.ipCombo.addItem(L("自动选择（推荐）", "Auto (recommended)"))
            selected_idx = 0
            for idx, item in enumerate(self._addresses, start=1):
                tag = _kind_label(item["kind"])
                self.ipCombo.addItem(f"{item['ip']}  [{tag} · {item['label']}]")
                if preferred and item["ip"] == preferred:
                    selected_idx = idx
            self.ipCombo.setCurrentIndex(selected_idx)
        finally:
            self.ipCombo.blockSignals(was_blocked)

    def _reload_addresses(self):
        self._apply_addresses_list(list_companion_addresses())

    def _selected_ip(self) -> str:
        idx = self.ipCombo.currentIndex()
        if idx <= 0 or idx > len(self._addresses):
            return ""
        return str(self._addresses[idx - 1]["ip"])

    def _quick_enable(self):
        if self._op_busy:
            return
        was_blocked = self.enableSwitch.blockSignals(True)
        self.enableSwitch.setChecked(True)
        self.enableSwitch.blockSignals(was_blocked)
        self._on_enable_toggled(True)

    def _on_enable_toggled(self, checked: bool):
        if self._op_busy:
            return
        enabled = bool(checked)
        if not settings.set("mobile_enabled", enabled):
            was_blocked = self.enableSwitch.blockSignals(True)
            self.enableSwitch.setChecked(bool(settings.mobile_enabled))
            self.enableSwitch.blockSignals(was_blocked)
            InfoBar.error(
                L("保存失败", "Save Failed"),
                str(settings.last_error),
                parent=self.window(),
                duration=5000,
            )
            return
        mgr = self._get_manager(create=enabled)
        self._connect_manager_signal()
        if mgr is None:
            self.refresh_all()
            return

        if enabled:
            pref_ip = self._selected_ip()

            def _do_start():
                port = mgr.start()
                addrs = list_companion_addresses()
                info = mgr.service.get_pairing_info(preferred_ip=pref_ip)
                matrix = encode_qr(info["qr_text"])
                return {
                    "port": port,
                    "addrs": addrs,
                    "pairing": info,
                    "matrix": matrix,
                }

            self._run_service_op(
                "start",
                L("正在开启手机互联...", "Starting Mobile Companion..."),
                L("正在绑定局域网端口并生成配对二维码", "Binding LAN port and generating pairing QR code"),
                _do_start,
            )
        else:
            self._run_service_op(
                "stop",
                L("正在停止手机互联...", "Stopping Mobile Companion..."),
                L("正在关闭局域网监听端口", "Closing LAN listening port"),
                lambda: (mgr.stop(), {})[1],
            )

    def _on_port_changed(self, value: int):
        port = int(value)
        if not settings.set("mobile_port", port):
            was_blocked = self.portSpin.blockSignals(True)
            self.portSpin.setValue(int(settings.mobile_port or DEFAULT_MOBILE_PORT))
            self.portSpin.blockSignals(was_blocked)
            return
        mgr = self._get_manager(create=False)
        if bool(settings.mobile_enabled) and mgr is not None and not self._op_busy:
            pref_ip = self._selected_ip()

            def _do_restart():
                actual_port = mgr.restart(port=port)
                addrs = list_companion_addresses()
                info = mgr.service.get_pairing_info(preferred_ip=pref_ip)
                matrix = encode_qr(info["qr_text"])
                return {
                    "port": actual_port,
                    "addrs": addrs,
                    "pairing": info,
                    "matrix": matrix,
                }

            self._run_service_op(
                "restart",
                L("正在切换监听端口...", "Switching Listen Port..."),
                L(f"正在重新绑定端口 {port} 并更新二维码", f"Rebinding port {port} and refreshing QR code"),
                _do_restart,
            )
            return
        self.refresh_all()

    def _on_op_finished(self, tag: str, payload, error):
        action, _, raw_serial = tag.partition(":")
        if raw_serial.isdigit() and int(raw_serial) != self._op_serial:
            return
        self._hide_busy()
        self._set_controls_busy(False)

        if error is not None:
            if action == "start":
                settings.set("mobile_enabled", False)
                was_blocked = self.enableSwitch.blockSignals(True)
                self.enableSwitch.setChecked(False)
                self.enableSwitch.blockSignals(was_blocked)
                InfoBar.error(
                    L("服务启动失败", "Failed to Start"),
                    str(error),
                    parent=self.window(),
                    duration=6000,
                )
            elif action == "restart":
                InfoBar.error(
                    L("端口切换失败", "Port Change Failed"),
                    str(error),
                    parent=self.window(),
                    duration=6000,
                )
            else:
                InfoBar.error(
                    L("操作失败", "Operation Failed"),
                    str(error),
                    parent=self.window(),
                    duration=5000,
                )
            self.refresh_all()
            return

        if isinstance(payload, dict):
            if "addrs" in payload:
                self._apply_addresses_list(payload["addrs"])
            if action == "start":
                port = payload.get("port")
                InfoBar.success(
                    L("手机互联服务已启动", "Mobile Companion Started"),
                    L(f"正在监听端口 {port}，可用安卓端扫码配对。",
                      f"Listening on port {port}; ready to pair from Android."),
                    parent=self.window(),
                    duration=4000,
                )
            elif action == "stop":
                InfoBar.info(
                    L("手机互联服务已停止", "Mobile Companion Stopped"),
                    L("已停止接收手机连接请求。", "Stopped accepting mobile companion connections."),
                    parent=self.window(),
                    duration=3000,
                )
            elif action == "rotate":
                InfoBar.success(
                    L("配对码已刷新", "Pairing Code Refreshed"),
                    L("旧的二维码已失效，请扫描新二维码。", "Previous QR code invalidated; scan the new QR code."),
                    parent=self.window(),
                    duration=3000,
                )

            if payload.get("pairing") is not None and payload.get("matrix") is not None:
                dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
                target_px = int(round(232 * dpr))
                qimg = render_qr_matrix_qimage(payload["matrix"], pixel_size=target_px, quiet_zone=4)
                self._apply_rendered_qr(payload["pairing"], qimg, dpr, target_px)
        self.refresh_all()

    def _on_ip_changed(self, _idx: int):
        settings.set("mobile_preferred_ip", self._selected_ip())
        self._last_qr_text = ""
        self.refresh_qr()

    def _on_refresh_ips(self):
        self._reload_addresses()
        self._last_qr_text = ""
        self.refresh_qr()

    def _on_control_toggled(self, checked: bool):
        if not settings.set("mobile_allow_control", bool(checked)):
            was_blocked = self.controlSwitch.blockSignals(True)
            self.controlSwitch.setChecked(bool(settings.mobile_allow_control))
            self.controlSwitch.blockSignals(was_blocked)

    def _on_power_toggled(self, checked: bool):
        if not settings.set("mobile_allow_power", bool(checked)):
            was_blocked = self.allowPowerSwitch.blockSignals(True)
            self.allowPowerSwitch.setChecked(bool(settings.mobile_allow_power))
            self.allowPowerSwitch.blockSignals(was_blocked)

    def _on_allow_firewall(self):
        port = int(settings.mobile_port or DEFAULT_MOBILE_PORT)
        ok, detail = add_companion_firewall_rule(port)
        if ok:
            msg = (
                L(f"已请求放行 TCP 端口 {port}（如弹出管理员授权窗口请点击“是”）。",
                  f"Requested firewall rule for TCP port {port} (confirm the UAC prompt if shown).")
                if detail == "uac_launched"
                else L(f"已添加 Windows 防火墙放行规则（TCP {port}）。",
                       f"Added Windows Firewall inbound rule for TCP port {port}.")
            )
            InfoBar.success(L("防火墙放行", "Firewall Rule"), msg, parent=self.window(), duration=4500)
        else:
            InfoBar.warning(
                L("未能自动放行防火墙", "Firewall Rule Failed"),
                L(f"请手动在 Windows 防火墙中允许入站 TCP 端口 {port}（{detail}）。",
                  f"Please manually allow inbound TCP port {port} in Windows Firewall ({detail})."),
                parent=self.window(),
                duration=6000,
            )

    def _on_rotate_code(self):
        if self._op_busy:
            return
        mgr = self._get_manager(create=False)
        if mgr is None or not mgr.running:
            InfoBar.warning(
                L("服务未运行", "Service Stopped"),
                L("请先启用手机互联服务。", "Enable the Mobile Companion service first."),
                parent=self.window(),
            )
            return
        pref_ip = self._selected_ip()

        def _do_rotate():
            mgr.service.rotate_pairing_code()
            info = mgr.service.get_pairing_info(preferred_ip=pref_ip)
            matrix = encode_qr(info["qr_text"])
            return {"pairing": info, "matrix": matrix}

        self._run_service_op(
            "rotate",
            L("正在刷新配对二维码...", "Refreshing Pairing QR..."),
            L("正在生成新的配对码并重新绘制二维码", "Generating a new pairing code and QR image"),
            _do_rotate,
        )

    def _copy_pair_code(self):
        if not self._current_pairing:
            return
        QApplication.clipboard().setText(str(self._current_pairing["code"]))
        InfoBar.success(
            L("已复制配对码", "Pairing Code Copied"),
            str(self._current_pairing["code"]),
            parent=self.window(),
            duration=2500,
        )

    def _copy_address(self):
        if not self._current_pairing:
            return
        hosts = self._current_pairing.get("hosts") or []
        port = self._current_pairing.get("port") or DEFAULT_MOBILE_PORT
        if not hosts:
            return
        addr = f"{hosts[0]['ip']}:{port}"
        QApplication.clipboard().setText(addr)
        InfoBar.success(
            L("已复制连接地址", "Address Copied"),
            addr,
            parent=self.window(),
            duration=2500,
        )

    def _on_tick(self):
        if self._op_busy:
            return
        self.refresh_qr(countdown_only=True)
        self.refresh_devices()

    def refresh_all(self):
        was_blocked = self.enableSwitch.blockSignals(True)
        self.enableSwitch.setChecked(bool(settings.mobile_enabled))
        self.enableSwitch.blockSignals(was_blocked)
        was_blocked = self.controlSwitch.blockSignals(True)
        self.controlSwitch.setChecked(bool(settings.mobile_allow_control))
        self.controlSwitch.blockSignals(was_blocked)
        was_blocked = self.allowPowerSwitch.blockSignals(True)
        self.allowPowerSwitch.setChecked(bool(settings.mobile_allow_power))
        self.allowPowerSwitch.blockSignals(was_blocked)

        mgr = self._get_manager(create=False)
        running = bool(mgr is not None and mgr.running)
        if running:
            port = mgr.port
            addrs = [a["ip"] for a in self._addresses[:3]]
            addr_hint = ", ".join(f"{ip}:{port}" for ip in addrs) if addrs else f"0.0.0.0:{port}"
            self.serviceStatusLabel.setText(L("运行中：", "Running: ") + addr_hint)
        elif mgr is not None and mgr.last_error:
            self.serviceStatusLabel.setText(L("启动失败：", "Failed to start: ") + mgr.last_error)
        else:
            self.serviceStatusLabel.setText(
                L("未运行。开启后会在局域网 / Tailscale 地址上等待手机扫码配对。",
                  "Stopped. Enable to accept LAN / Tailscale pairing from FlowBench Android.")
            )
        self.rotateCodeBtn.setEnabled(running and not self._op_busy)
        self.refresh_qr()
        self.refresh_devices()

    def _apply_rendered_qr(self, info: dict, img, dpr: float, target_px: int):
        self._current_pairing = info
        self._last_qr_text = info["qr_text"]
        pix = QPixmap.fromImage(img).scaled(
            target_px, target_px,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        pix.setDevicePixelRatio(dpr)
        self.qrLabel.setWordWrap(False)
        self.qrLabel.setStyleSheet("background: transparent;")
        self.qrLabel.setText("")
        self.qrLabel.setPixmap(pix)
        self.qrLabel.update()

    def refresh_qr(self, countdown_only: bool = False):
        mgr = self._get_manager(create=False)
        running = bool(mgr is not None and mgr.running)
        self.quickEnableBtn.setVisible(not running)
        self.copyCodeBtn.setEnabled(running)
        self.copyAddrBtn.setEnabled(running)

        if not running:
            self._current_pairing = None
            self._last_qr_text = ""
            self.qrLabel.setPixmap(QPixmap())
            self.qrLabel.setWordWrap(True)
            self.qrLabel.setStyleSheet("color: #666666; font-size: 13px; background: transparent;")
            self.qrLabel.setText(L("开启手机互联服务后\n将在此显示配对二维码",
                                   "Enable Mobile Companion\nto display the pairing QR code"))
            self.pairCodeLabel.setText("----")
            self.pairCountdownLabel.setText(L("服务未启动", "Service is stopped"))
            self.addrPreviewLabel.setText("")
            return

        if countdown_only and self._current_pairing is not None:
            rem = int(self._current_pairing["expires_at"] - time.time())
            if rem > 0 and not self.qrLabel.pixmap().isNull():
                mm, ss = divmod(rem, 60)
                self.pairCountdownLabel.setText(
                    L(f"配对码有效期剩余 {mm:02d}:{ss:02d}（配对后自动刷新）",
                      f"Pairing code expires in {mm:02d}:{ss:02d} (rotates after pairing)")
                )
                return

        info = mgr.service.get_pairing_info(preferred_ip=self._selected_ip())
        self._current_pairing = info
        rem = int(info["remaining_seconds"])
        mm, ss = divmod(max(0, rem), 60)
        self.pairCodeLabel.setText(info["code"])
        self.pairCountdownLabel.setText(
            L(f"配对码有效期剩余 {mm:02d}:{ss:02d}（配对后自动刷新）",
              f"Pairing code expires in {mm:02d}:{ss:02d} (rotates after pairing)")
        )
        hosts = info.get("hosts") or []
        port = info["port"]
        if hosts:
            preview = "  ·  ".join(f"{h['ip']}:{port} ({_kind_label(h['kind'])})" for h in hosts[:3])
            self.addrPreviewLabel.setText(L("可用地址：", "Addresses: ") + preview)
        else:
            self.addrPreviewLabel.setText(
                L(f"未检测到局域网 IP，请检查网络连接（端口 {port}）",
                  f"No LAN IP detected; check network adapters (port {port})")
            )

        qr_text = info["qr_text"]
        if qr_text != self._last_qr_text or self.qrLabel.pixmap().isNull():
            try:
                dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
                target_px = int(round(232 * dpr))
                img = render_qr_qimage(qr_text, pixel_size=target_px, quiet_zone=4)
                self._apply_rendered_qr(info, img, dpr, target_px)
            except Exception as exc:
                self.qrLabel.setPixmap(QPixmap())
                self.qrLabel.setWordWrap(True)
                # qrFrame stays solid white in both themes; keep error text dark and legible.
                self.qrLabel.setStyleSheet("color: #C42B1C; font-size: 12px; background: transparent;")
                self.qrLabel.setText(str(exc))

    def refresh_devices(self):
        mgr = self._get_manager(create=False)
        if mgr is not None:
            devices = mgr.service.list_devices()
        else:
            devices = [
                {
                    "device_id": str(d.get("device_id") or ""),
                    "device_name": str(d.get("device_name") or d.get("device_id") or "Android"),
                    "device_model": str(d.get("device_model") or ""),
                    "last_seen": int(d.get("last_seen") or 0),
                    "last_ip": str(d.get("last_ip") or ""),
                    "active": False,
                }
                for d in list(settings.mobile_paired_devices or [])
            ]

        self.devicesTitle.setText(
            L(f"已配对的安卓设备（{len(devices)}）", f"Paired Android Devices ({len(devices)})")
        )
        self.devicesEmptyLabel.setVisible(not devices)
        self.revokeAllBtn.setEnabled(bool(devices))

        # Update device rows in place when the device ID list has not changed,
        # so the 1 s refresh tick does not destroy buttons mid-click.
        new_order = [str(dev.get("device_id") or "") for dev in devices]
        if new_order != self._device_row_order:
            while self.devicesListLayout.count():
                item = self.devicesListLayout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            self._device_rows = {}
            self._device_row_order = list(new_order)

            for dev in devices:
                did = str(dev.get("device_id") or "")
                row_card = QWidget(self._devices_card)
                rl = QHBoxLayout(row_card)
                rl.setContentsMargins(10, 6, 10, 6)
                rl.setSpacing(10)

                info_col = QVBoxLayout()
                info_col.setSpacing(2)
                title_lbl = BodyLabel("", row_card)
                detail_lbl = CaptionLabel("", row_card)
                info_col.addWidget(title_lbl)
                info_col.addWidget(detail_lbl)
                rl.addLayout(info_col, 1)

                status_lbl = CaptionLabel("", row_card)
                rl.addWidget(status_lbl)

                rm_btn = PushButton(L("移除", "Remove"), row_card)
                rm_btn.clicked.connect(
                    lambda _=False, device_id=did: self._on_revoke_one(
                        device_id,
                        self._device_rows.get(device_id, {}).get("name") or device_id,
                    )
                )
                rl.addWidget(rm_btn)
                self.devicesListLayout.addWidget(row_card)
                self._device_rows[did] = {
                    "row": row_card,
                    "title": title_lbl,
                    "detail": detail_lbl,
                    "status": status_lbl,
                    "active": None,
                    "name": "",
                }

        for dev in devices:
            did = str(dev.get("device_id") or "")
            entry = self._device_rows.get(did)
            if entry is None:
                continue
            name = dev["device_name"]
            entry["name"] = name
            if dev.get("device_model") and dev["device_model"] not in name:
                title_text = f"{name} ({dev['device_model']})"
            else:
                title_text = name
            entry["title"].setText(title_text)

            active = bool(dev.get("active"))
            parts = [_format_last_seen(dev.get("last_seen", 0), active)]
            if dev.get("last_ip"):
                parts.append(dev["last_ip"])
            parts.append(did)
            entry["detail"].setText(" · ".join(parts))

            status_lbl = entry["status"]
            status_lbl.setText(L("在线", "Online") if active else L("已配对", "Paired"))
            if entry["active"] is not active:
                entry["active"] = active
                if active:
                    setCustomStyleSheet(
                        status_lbl,
                        "FluentLabelBase{color:#0F7B0F;font-weight:600;}",
                        "FluentLabelBase{color:#6CCB5F;font-weight:600;}",
                    )
                else:
                    setCustomStyleSheet(status_lbl, "", "")

    def _on_revoke_one(self, device_id: str, name: str):
        box = MessageBox(
            L("移除已配对设备", "Remove Paired Device"),
            L(f"确定移除设备“{name}”？移除后该手机将立即失去访问权限，需要重新扫码配对。",
              f"Remove device “{name}”? It will immediately lose access and must scan the QR code again to reconnect."),
            self.window(),
        )
        box.yesButton.setText(L("确定", "OK"))
        box.cancelButton.setText(L("取消", "Cancel"))
        if not box.exec():
            return
        mgr = self._get_manager(create=False)
        if mgr is not None:
            mgr.service.revoke_device(device_id)
        else:
            kept = [d for d in (settings.mobile_paired_devices or []) if str(d.get("device_id") or "") != device_id]
            settings.set("mobile_paired_devices", kept)
        self.refresh_devices()

    def _on_revoke_all(self):
        box = MessageBox(
            L("移除全部手机设备", "Revoke All Mobile Devices"),
            L("确定移除所有已配对的安卓设备？所有手机都需要重新扫码配对。",
              "Remove all paired Android devices? Every phone will need to scan the QR code again."),
            self.window(),
        )
        box.yesButton.setText(L("确定", "OK"))
        box.cancelButton.setText(L("取消", "Cancel"))
        if not box.exec():
            return
        mgr = self._get_manager(create=False)
        if mgr is not None:
            mgr.service.revoke_all_devices()
        else:
            settings.set("mobile_paired_devices", [])
        self.refresh_devices()
