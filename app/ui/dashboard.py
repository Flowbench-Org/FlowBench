"""主页：欢迎区 + 快速开始 + 系统资源卡片（带进度条）+ 实时曲线。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel,
                               QVBoxLayout, QWidget, QProgressBar)
from qfluentwidgets import (BodyLabel, CaptionLabel, PrimaryPushButton,
                            PushButton, ScrollArea, SimpleCardWidget,
                            StrongBodyLabel, TitleLabel, isDarkTheme, qconfig)

from app.services.monitor import monitor
from app.services.stress import engine
from app.ui.charts import ACCENT, GREEN, PURPLE, HoverChart, adaptive_color_hex
from app.ui.i18n import L


def _usage_color(pct: float) -> str:
    """根据使用率与深浅主题返回符合 WCAG AA 对比度的状态颜色（绿→黄→红）。"""
    if isDarkTheme():
        if pct < 60:
            return "#6CCB5F"
        elif pct < 85:
            return "#FCE100"
        else:
            return "#FF99A4"
    if pct < 60:
        return "#0F7B0F"
    elif pct < 85:
        return "#9D5D00"
    else:
        return "#C42B1C"


def _bar_bg_color() -> str:
    """进度条轨道背景色，根据主题返回。"""
    if isDarkTheme():
        return "rgba(255,255,255,0.08)"
    else:
        return "rgba(0,0,0,0.06)"


def _subtle_text_color() -> str:
    """次要文字颜色，根据主题返回（满足 WCAG AA 对比度）。"""
    if isDarkTheme():
        return "#A8A8A8"
    else:
        return "#5E5E5E"


class StatCard(SimpleCardWidget):
    """普通统计卡片（用于网络速率等无百分比的指标）。"""

    def __init__(self, title, unit="", color=ACCENT, parent=None):
        super().__init__(parent)
        self._base_color = color
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(6)
        # 标题 - 使用 qfluentwidgets 的 CaptionLabel 自动适配主题
        self.titleLabel = CaptionLabel(title, self)
        lay.addWidget(self.titleLabel)
        # 大数值 - 随深浅色主题自动适配对比度
        self.value = QLabel("--", self)
        lay.addWidget(self.value)
        # 单位
        self.unit = QLabel(unit, self)
        lay.addWidget(self.unit)
        lay.addStretch(1)
        self.setMinimumHeight(120)
        self._refresh_theme_colors()
        # 主题切换时刷新数值与次要文字颜色
        qconfig.themeChanged.connect(self._refresh_theme_colors)

    def _refresh_theme_colors(self, *_):
        val_color = adaptive_color_hex(self._base_color)
        self.value.setStyleSheet(
            f"font-size:32px; font-weight:700; color:{val_color}; background:transparent;")
        self.unit.setStyleSheet(
            f"font-size:12px; color:{_subtle_text_color()}; background:transparent;")

    def set_value(self, text):
        self.value.setText(text)


class PercentCard(SimpleCardWidget):
    """带进度条的百分比卡片（CPU / 内存专用）。"""

    def __init__(self, title, color=ACCENT, parent=None):
        super().__init__(parent)
        self._base_color = color
        self._last_pct = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(8)

        # 标题
        self.titleLabel = CaptionLabel(title, self)
        lay.addWidget(self.titleLabel)

        # 大百分比数字
        self.valueLabel = QLabel("-- %", self)
        lay.addWidget(self.valueLabel)

        # 进度条
        self.bar = QProgressBar(self)
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        lay.addWidget(self.bar)

        # 详细信息
        self.detailLabel = QLabel("", self)
        lay.addWidget(self.detailLabel)

        lay.addStretch(1)
        self.setMinimumHeight(150)
        self._refresh_theme_colors()
        # 主题切换时刷新数值、进度条与次要文字颜色
        qconfig.themeChanged.connect(self._refresh_theme_colors)

    def _current_color(self) -> str:
        if self._last_pct is None:
            return adaptive_color_hex(self._base_color)
        return _usage_color(self._last_pct)

    def _refresh_theme_colors(self, *_):
        c = self._current_color()
        self.valueLabel.setStyleSheet(
            f"font-size:36px; font-weight:700; color:{c}; background:transparent;")
        self.detailLabel.setStyleSheet(
            f"font-size:12px; color:{_subtle_text_color()}; background:transparent;")
        self._apply_bar_style(c)

    def _apply_bar_style(self, color: str):
        bg = _bar_bg_color()
        self.bar.setStyleSheet(f"""
            QProgressBar {{
                background-color: {bg};
                border: none;
                border-radius: 3px;
            }}
            QProgressBar::chunk {{
                border-radius: 3px;
                background-color: {color};
            }}
        """)

    def set_percent(self, pct: float, detail: str = ""):
        """设置百分比（0-100）和详情文字。"""
        pct = max(0.0, min(100.0, pct))
        self._last_pct = pct
        c = _usage_color(pct)
        self.valueLabel.setText(f"{pct:.1f} %")
        self.valueLabel.setStyleSheet(
            f"font-size:36px; font-weight:700; color:{c}; background:transparent;")
        self.bar.setValue(int(round(pct)))
        self._apply_bar_style(c)
        if detail:
            self.detailLabel.setText(detail)
            self.detailLabel.setVisible(True)
        else:
            self.detailLabel.setVisible(False)


class DashboardView(ScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("dashboardView")
        self.view = QWidget(self)
        self.setWidget(self.view)
        self.setWidgetResizable(True)
        self.enableTransparentBackground()
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

        root = QVBoxLayout(self.view)
        root.setContentsMargins(28, 22, 28, 28)
        root.setSpacing(14)

        # 标题区
        title_row = QHBoxLayout()
        tcol = QVBoxLayout()
        self.titleLabel = TitleLabel("FlowBench", self.view)
        self.subLabel = CaptionLabel(
            L("合法授权网络压力测试与性能监控工具", "Authorized Network Stress Testing & Performance Monitoring"), self.view)
        tcol.addWidget(self.titleLabel)
        tcol.addWidget(self.subLabel)
        title_row.addLayout(tcol)
        title_row.addStretch(1)
        root.addLayout(title_row)

        # 快速开始卡片
        quick = SimpleCardWidget(self.view)
        ql = QHBoxLayout(quick)
        ql.setContentsMargins(20, 16, 20, 16)
        qcol = QVBoxLayout()
        qt = StrongBodyLabel(L("快速开始", "Quick Start"), quick)
        qs = BodyLabel(L("配置目标 → 确认授权 → 开始测试", "Configure target → Confirm authorization → Start"), quick)
        qcol.addWidget(qt)
        qcol.addWidget(qs)
        ql.addLayout(qcol)
        ql.addStretch(1)
        self.quickBtn = PrimaryPushButton(L("开始压力测试", "Start Stress Test"), quick)
        self.quickBtn.clicked.connect(lambda: self.window().go_stress())
        ql.addWidget(self.quickBtn)
        root.addWidget(quick)

        # 当前压测 / 最近一次结果：只展示引擎状态并跳转，不在主页重复启停逻辑。
        self.testStatusCard = SimpleCardWidget(self.view)
        tsl = QHBoxLayout(self.testStatusCard)
        tsl.setContentsMargins(20, 12, 20, 12)
        tsl.setSpacing(12)
        test_col = QVBoxLayout()
        test_col.setSpacing(3)
        self.testStateTitle = StrongBodyLabel(L("最近测试", "Recent Test"), self.testStatusCard)
        self.testStateDetail = BodyLabel(
            L("尚无测试记录", "No test has been run yet"), self.testStatusCard
        )
        self.testStateDetail.setWordWrap(True)
        test_col.addWidget(self.testStateTitle)
        test_col.addWidget(self.testStateDetail)
        tsl.addLayout(test_col, 1)
        self.testDetailBtn = PushButton(L("查看压力测试", "View Stress Test"), self.testStatusCard)
        self.testDetailBtn.clicked.connect(lambda: self.window().go_stress())
        tsl.addWidget(self.testDetailBtn)
        root.addWidget(self.testStatusCard)

        # 资源统计卡片（CPU、内存用 PercentCard，网络用普通 StatCard）
        grid = QGridLayout()
        self._metrics_grid = grid
        grid.setSpacing(14)
        for column in range(2):
            grid.setColumnStretch(column, 1)
        self.cardCpu = PercentCard(L("CPU 使用率", "CPU Usage"), ACCENT)
        self.cardMem = PercentCard(L("内存使用率", "Memory Usage"), PURPLE)
        self.cardDown = StatCard(L("下行速率", "Download"), "KB/s", GREEN)
        self.cardUp = StatCard(L("上行速率", "Upload"), "KB/s", ACCENT)
        self._metric_cards = (self.cardCpu, self.cardMem, self.cardDown, self.cardUp)
        self._metrics_single_column = False
        for card in (self.cardCpu, self.cardMem, self.cardDown, self.cardUp):
            card.setMinimumWidth(250)
        grid.addWidget(self.cardCpu, 0, 0)
        grid.addWidget(self.cardMem, 0, 1)
        grid.addWidget(self.cardDown, 1, 0)
        grid.addWidget(self.cardUp, 1, 1)
        root.addLayout(grid)

        # 实时曲线卡片
        chart_card = SimpleCardWidget(self.view)
        cl = QVBoxLayout(chart_card)
        cl.setContentsMargins(20, 16, 20, 12)
        ct = StrongBodyLabel(L("系统资源趋势", "System Resource Trend"), chart_card)
        cl.addWidget(ct)
        self.plot = HoverChart(window_points=60, y_min=0.0)
        self.plot.addLegend(offset=(8, 8))
        self._cpu_name = L("CPU %", "CPU %")
        self._mem_name = L("内存 %", "Memory %")
        self.plot.add_series(self._cpu_name, ACCENT, " %")
        self.plot.add_series(self._mem_name, PURPLE, " %")
        cl.addWidget(self.plot, 1)
        root.addWidget(chart_card, 1)

        self._cpu_hist, self._mem_hist = [], []
        monitor.updated.connect(self._on_update)
        engine.started.connect(self._on_test_started)
        engine.stopping.connect(self._on_test_stopping)
        engine.snapshot.connect(self._on_test_snapshot)
        engine.report_ready.connect(self._on_test_report)
        if engine.running:
            self._on_test_started()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        single = self.width() < 980
        if single == self._metrics_single_column:
            return
        self._metrics_single_column = single
        grid = self._metrics_grid
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 0 if single else 1)
        for card in self._metric_cards:
            grid.removeWidget(card)
        for index, card in enumerate(self._metric_cards):
            row, column = (index, 0) if single else divmod(index, 2)
            grid.addWidget(card, row, column)

    @staticmethod
    def _number(value, default=0.0):
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    def _on_test_started(self):
        self.testStateTitle.setText(L("当前测试", "Current Test"))
        self.testStateDetail.setText(L("正在启动，等待实时数据...", "Starting, waiting for live data..."))

    def _on_test_stopping(self):
        self.testStateTitle.setText(L("当前测试", "Current Test"))
        self.testStateDetail.setText(L("正在停止，等待汇总结果...", "Stopping, waiting for summary..."))

    def _on_test_snapshot(self, d):
        progress = max(0.0, min(100.0, self._number(d.get("progress")) * 100.0))
        qps = self._number(d.get("qps"))
        success = int(self._number(d.get("success")))
        fail = int(self._number(d.get("fail")))
        target_count = len(d.get("targets") or [])
        is_paused = bool(d.get("paused"))
        self.testStateTitle.setText(L("当前测试（已暂停）", "Current Test (Paused)") if is_paused else L("当前测试", "Current Test"))
        prefix_zh = "已暂停 · " if is_paused else ""
        prefix_en = "Paused · " if is_paused else ""
        if target_count:
            self.testStateDetail.setText(L(
                f"{prefix_zh}{target_count} 个目标 · 进度 {progress:.0f}% · QPS {qps:.1f} · 成功 {success} / 失败 {fail}",
                f"{prefix_en}{target_count} target(s) · {progress:.0f}% · {qps:.1f} QPS · {success} ok / {fail} failed",
            ))
        else:
            self.testStateDetail.setText(L(
                f"{prefix_zh}进度 {progress:.0f}% · QPS {qps:.1f} · 成功 {success} / 失败 {fail}",
                f"{prefix_en}{progress:.0f}% · {qps:.1f} QPS · {success} ok / {fail} failed",
            ))

    def _on_test_report(self, report):
        total = max(0, int(self._number(report.get("total"))))
        fail = max(0, int(self._number(report.get("fail"))))
        error_rate = fail / total * 100.0 if total else 0.0
        avg = self._number(report.get("avg"))
        p99 = self._number(report.get("p99"))
        self.testStateTitle.setText(L("最近结果", "Latest Result"))
        self.testStateDetail.setText(L(
            f"已完成 · 错误率 {error_rate:.2f}% · 平均 {avg:.1f} ms · P99 {p99:.1f} ms",
            f"Completed · {error_rate:.2f}% errors · {avg:.1f} ms avg · P99 {p99:.1f} ms",
        ))

    def _on_update(self, d):
        cpu = float(d["cpu"])
        mem_pct = float(d["mem_percent"])
        mem_used = float(d["mem_used_gb"])
        mem_total = float(d["mem_total_gb"])
        mem_free = mem_total - mem_used

        # CPU 卡片
        self.cardCpu.set_percent(cpu, L(
            f"剩余 {100 - cpu:.1f}% 可用",
            f"{100 - cpu:.1f}% available"
        ))

        # 内存卡片
        self.cardMem.set_percent(mem_pct, L(
            f"{mem_used:.1f} / {mem_total:.1f} GB  剩余 {mem_free:.1f} GB",
            f"{mem_used:.1f} / {mem_total:.1f} GB  {mem_free:.1f} GB free"
        ))

        # 网络速率
        self.cardDown.set_value(f"{d['down_kbs']:.1f}")
        self.cardUp.set_value(f"{d['up_kbs']:.1f}")

        self._cpu_hist.append(cpu)
        self._mem_hist.append(mem_pct)
        self._cpu_hist = self._cpu_hist[-60:]
        self._mem_hist = self._mem_hist[-60:]
        self.plot.set_data({
            self._cpu_name: self._cpu_hist,
            self._mem_name: self._mem_hist,
        })
