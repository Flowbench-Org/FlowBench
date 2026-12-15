"""Thread-safe Qt GUI bridge and embedded HTTP MCP server lifecycle manager.

Allows the running FlowBench desktop window (``MainWindow``) to host an
embedded Streamable HTTP MCP server so AI agents can both invoke all FlowBench
services AND inspect/navigate the live desktop interface safely on the Qt main
thread.
"""
from __future__ import annotations

import os
import sys
import threading
from typing import Any, Callable, Dict, Optional

from app.mcp.controller import FlowBenchController
from app.mcp.http_transport import MCPHTTPServer
from app.mcp.protocol import ToolExecutionError
from app.mcp.tools import build_mcp_server
from app.services.logger import log
from app.services.settings import settings


def build_client_config_snippets(host: str = "127.0.0.1", port: int = 8765,
                                 token: str = "") -> Dict[str, Any]:
    """Generate ready-to-paste MCP client configuration snippets (stdio + HTTP)."""
    if getattr(sys, "frozen", False):
        exe = os.path.abspath(sys.executable)
        exe_dir = os.path.dirname(exe)
        meipass = getattr(sys, "_MEIPASS", None)
        mcp_candidates = [
            os.path.join(exe_dir, "FlowBench-MCP.exe"),
            os.path.join(exe_dir, "_internal", "FlowBench-MCP.exe"),
        ]
        if meipass:
            mcp_candidates.append(os.path.join(meipass, "FlowBench-MCP.exe"))
        mcp_exe = next((p for p in mcp_candidates if os.path.isfile(p)), "")
        if mcp_exe:
            stdio_entry = {"command": mcp_exe, "args": []}
        else:
            stdio_entry = {"command": exe, "args": ["--mcp"]}
    else:
        script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "mcp_server.py"))
        stdio_entry = {"command": sys.executable, "args": [script]}

    bracket = f"[{host}]" if ":" in host and not host.startswith("[") else host
    http_entry: Dict[str, Any] = {"url": f"http://{bracket}:{int(port)}/mcp"}
    if token:
        http_entry["headers"] = {"Authorization": f"Bearer {token}"}

    return {
        "stdio": {"mcpServers": {"flowbench": stdio_entry}},
        "http": {"mcpServers": {"flowbench": http_entry}},
    }


class GuiBridge:
    """Dispatches MCP GUI calls onto the Qt main thread and waits for results."""

    def __init__(self, main_window: Any):
        from PySide6.QtCore import QObject, Qt, Signal

        class _Invoker(QObject):
            invoke = Signal(object)
            post = Signal(object)

            def __init__(self, parent=None):
                super().__init__(parent)
                self.invoke.connect(self._run, Qt.ConnectionType.QueuedConnection)
                self.post.connect(self._run_post, Qt.ConnectionType.QueuedConnection)

            def _run(self, task):
                fn, done, box = task
                try:
                    box["value"] = fn()
                except Exception as exc:
                    box["error"] = exc
                finally:
                    done.set()

            def _run_post(self, fn):
                try:
                    fn()
                except Exception:
                    pass

        self._win = main_window
        self._invoker = _Invoker(main_window)
        self._main_thread = threading.current_thread()

    def _is_gui_alive(self) -> bool:
        try:
            import shiboken6
            return bool(shiboken6.isValid(self._win) and shiboken6.isValid(self._invoker))
        except Exception:
            return self._win is not None and self._invoker is not None

    def _call_on_gui(self, fn: Callable[[], Any], timeout: float = 5.0) -> Any:
        if not self._is_gui_alive():
            raise ToolExecutionError("Desktop GUI window is no longer available", code="gui_unavailable")
        if threading.current_thread() is self._main_thread:
            return fn()
        done = threading.Event()
        box: Dict[str, Any] = {}
        try:
            self._invoker.invoke.emit((fn, done, box))
        except RuntimeError as exc:
            raise ToolExecutionError("Desktop GUI window is no longer available", code="gui_unavailable") from exc
        if not done.wait(timeout=timeout):
            raise ToolExecutionError("Timed out waiting for desktop GUI thread", code="gui_timeout")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def run_on_gui(self, fn: Callable[[], Any], timeout: float = 15.0) -> Any:
        """Execute a callable synchronously on the Qt main thread and return its result."""
        return self._call_on_gui(fn, timeout=timeout)

    def post_to_gui(self, fn: Callable[[], Any]) -> None:
        """Fire-and-forget dispatch onto the Qt main thread."""
        if not self._is_gui_alive():
            return
        if threading.current_thread() is self._main_thread:
            try:
                fn()
            except Exception:
                pass
            return
        try:
            self._invoker.post.emit(fn)
        except RuntimeError:
            pass

    def get_state(self) -> Dict[str, Any]:
        def _read():
            win = self._win
            current = win.stackedWidget.currentWidget() if hasattr(win, "stackedWidget") else None
            plugin_pages = list(getattr(win, "_plugin_pages", {}).keys())
            return {
                "visible": bool(win.isVisible()),
                "minimized": bool(win.isMinimized()),
                "maximized": bool(win.isMaximized()),
                "width": int(win.width()),
                "height": int(win.height()),
                "active_page": current.objectName() if current is not None else "",
                "theme": str(settings.theme or "light"),
                "available_pages": [
                    "dashboard", "stress", "collab", "agents", "monitor", "mobile", "plugins", "settings",
                ] + [f"plugin:{pid}" for pid in plugin_pages],
            }
        return self._call_on_gui(_read)

    def navigate(self, page: str, bring_to_front: bool = False) -> Dict[str, Any]:
        raw = str(page or "").strip()
        key = raw.lower()

        def _nav():
            win = self._win
            mapping = {
                "dashboard": win.dashboard,
                "home": win.dashboard,
                "stress": win.stress,
                "collab": win.collab,
                "agents": win.agentView,
                "agent": win.agentView,
                "server": win.agentView,
                "monitor": win.monitor,
                "mobile": win.mobileView,
                "plugins": win.market,
                "market": win.market,
                "settings": win.settingsView,
            }
            target = mapping.get(key)
            if target is None and key.startswith("plugin:"):
                raw_pid = raw.split(":", 1)[1]
                plugin_pages = getattr(win, "_plugin_pages", {})
                target = plugin_pages.get(raw_pid)
                if target is None:
                    lower_pid = raw_pid.lower()
                    for pid_key, widget in plugin_pages.items():
                        if str(pid_key).lower() == lower_pid:
                            target = widget
                            break
            if target is None:
                raise ToolExecutionError(f"Unknown GUI page: {page!r}", code="unknown_page")
            if bring_to_front:
                win._go_to(target)
            else:
                win.switchTo(target)
            return {"ok": True, "active_page": target.objectName()}
        return self._call_on_gui(_nav)

    def set_monitor_source(self, source: Optional[str] = None, window_seconds: Optional[int] = None,
                           paused: Optional[bool] = None) -> Dict[str, Any]:
        def _apply():
            mon = self._win.monitor
            if source is not None:
                raw_items = getattr(mon, "_source_items", [])
                ids = [
                    item[0] if isinstance(item, (tuple, list)) and item else str(item)
                    for item in raw_items
                ]
                src = str(source).strip()
                if src in ids:
                    mon.sourceCombo.setCurrentIndex(ids.index(src))
                elif src == "" and ids:
                    mon.sourceCombo.setCurrentIndex(0)
                elif src:
                    raise ToolExecutionError(
                        f"Unknown monitor source: {src!r}. Available: {ids}",
                        code="unknown_source",
                    )
            if window_seconds is not None:
                opts = (60, 300, 900)
                if window_seconds not in opts:
                    raise ToolExecutionError(
                        f"window_seconds must be one of {opts}",
                        code="invalid_argument",
                    )
                mon.windowCombo.setCurrentIndex(opts.index(window_seconds))
            if paused is not None and bool(paused) != bool(getattr(mon, "_plot_paused", False)):
                mon._toggle_plot_pause()
            return {
                "ok": True,
                "source": getattr(mon, "_source", ""),
                "window_seconds": getattr(mon, "_window_points", 60),
                "paused": bool(getattr(mon, "_plot_paused", False)),
            }
        return self._call_on_gui(_apply)

    def refresh_auth_list(self) -> None:
        self._call_on_gui(lambda: self._win.stress.refresh_auth_list())

    def reload_stress_form(self) -> None:
        self._call_on_gui(lambda: self._win.stress._restore_form())

    def reload_agent_connection(self) -> None:
        def _sync():
            view = self._win.agentView
            view.hubEdit.setText(str(settings.agent_hub_url or ""))
            view.tokenEdit.setText(str(settings.agent_hub_token or ""))
            view._ca_file = str(settings.agent_hub_ca or "")
        self._call_on_gui(_sync)

    def sync_settings(self, theme_changed: bool = True) -> None:
        def _sync():
            sv = self._win.settingsView
            if hasattr(sv, "_sync_preference_controls"):
                sv._sync_preference_controls()
            if theme_changed and hasattr(sv, "_apply_preference_theme"):
                sv._apply_preference_theme()
        self._call_on_gui(_sync)

    def schedule_mcp_reconfigure(self) -> None:
        """Defer embedded MCP server start/stop/restart so an in-flight HTTP reply can finish."""
        def _schedule():
            from PySide6.QtCore import QTimer

            def _apply():
                win = self._win
                if not self._is_gui_alive():
                    return
                enabled = bool(settings.mcp_enabled)
                mgr = getattr(win, "_mcp_manager", None)
                try:
                    if not enabled:
                        if mgr is not None and mgr.running:
                            mgr.stop()
                    else:
                        if mgr is None and hasattr(win, "ensure_mcp_manager"):
                            mgr = win.ensure_mcp_manager()
                        if mgr is not None:
                            if mgr.running:
                                mgr.restart()
                            else:
                                mgr.start()
                except Exception as exc:
                    log.error(f"Embedded MCP reconfigure failed: {exc}")
                sv = getattr(win, "settingsView", None)
                if sv is not None and hasattr(sv, "_refresh_mcp_status"):
                    sv._refresh_mcp_status()

            QTimer.singleShot(150, self._win, _apply)

        self.post_to_gui(_schedule)

    def is_gui_stress_running(self) -> bool:
        def _check():
            from app.services.stress import engine as gui_engine
            pending = getattr(self._win.stress, "_startup_configs", None)
            return bool(gui_engine.running or pending)

        return bool(self._call_on_gui(_check))

    def stop_gui_stress(self) -> None:
        def _stop():
            self._win.stress._stop()

        self._call_on_gui(_stop)

    def on_mcp_stress_start(self, configs) -> None:
        def _apply():
            from app.services.stress import engine as gui_engine
            from app.ui.i18n import L
            if gui_engine.running:
                return
            sv = self._win.stress
            sv._num_targets = max(1, len(configs))
            sv._previous_report = sv._last_report
            sv._previous_report_text = sv.reportLabel.text()
            sv._last_report = None
            sv.copyReportBtn.setEnabled(False)
            sv.exportReportBtn.setEnabled(False)
            sv.reportLabel.setText(L("测试进行中...", "Test in progress..."))
            sv.startBtn.setEnabled(False)
            sv.stopBtn.setEnabled(True)
            sv.progressBar.setValue(0)
            sv.mTotal.setText("0")
            sv.mSuccess.setText("0")
            sv.mFail.setText("0")
            sv.mQps.setText("0.0")
            sv.mAvg.setText("0.0")
            sv.mActive.setText("0")
            sv.mTx.setText("0 B")
            sv._set_last_error("")
            sv.targetsLabel.setText("")
            sv._on_engine_started()
            # MCP HeadlessMultiStressRunner does not support GUI pause; keep Pause disabled.
            sv.pauseBtn.setEnabled(False)
            sv.pauseBtn.setText(L("暂停", "Pause"))

        self.post_to_gui(_apply)

    def on_mcp_stress_aborted(self) -> None:
        def _apply():
            from app.services.stress import engine as gui_engine
            from app.ui.i18n import L
            if gui_engine.running:
                return
            sv = self._win.stress
            sv._hide_startup_busy()
            win = sv.window()
            if hasattr(win, "hide_busy"):
                win.hide_busy()
            sv.startBtn.setEnabled(True)
            sv.pauseBtn.setEnabled(False)
            sv.pauseBtn.setText(L("暂停", "Pause"))
            sv.stopBtn.setEnabled(False)
            sv._last_snapshot = None
            sv.statusLabel.setText(L("就绪", "Ready"))
            sv._restore_report_after_cancelled_start()

        self.post_to_gui(_apply)

    def on_mcp_stress_snapshot(self, snapshot: Dict[str, Any]) -> None:
        def _apply():
            from app.services.stress import engine as gui_engine
            if gui_engine.running:
                return
            self._win.stress._on_snapshot(snapshot)

        self.post_to_gui(_apply)

    def on_mcp_stress_end(self, report: Dict[str, Any]) -> None:
        def _apply():
            from app.services.stress import engine as gui_engine
            if gui_engine.running:
                return
            self._win.stress._on_report(report)

        self.post_to_gui(_apply)


class EmbeddedMCPManager:
    """Manages the optional Streamable HTTP MCP server hosted inside MainWindow."""

    def __init__(self, main_window: Any):
        self._win = main_window
        self._bridge = GuiBridge(main_window)
        self._controller: Optional[FlowBenchController] = None
        self._http_server: Optional[MCPHTTPServer] = None
        self._last_error: str = ""
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        with self._lock:
            return self._http_server is not None and self._http_server.running

    @property
    def url(self) -> str:
        with self._lock:
            if self._http_server is not None and self._http_server.running:
                return self._http_server.url
            return ""

    @property
    def last_error(self) -> str:
        with self._lock:
            return self._last_error

    def start(self, host: Optional[str] = None, port: Optional[int] = None,
              token: Optional[str] = None) -> str:
        with self._lock:
            if self._http_server is not None and self._http_server.running:
                return self._http_server.url
            bind_host = str(host if host is not None else settings.mcp_host or "127.0.0.1").strip()
            bind_port = int(port if port is not None else settings.mcp_port or 8765)
            bind_token = str(token if token is not None else settings.mcp_token or "").strip()
            try:
                mcp_srv, ctrl = build_mcp_server(gui_bridge=self._bridge)
                http_srv = MCPHTTPServer(
                    mcp_srv,
                    host=bind_host,
                    port=bind_port,
                    token=bind_token,
                    info_provider=lambda: {"gui_attached": True},
                )
                url = http_srv.start()
                self._controller = ctrl
                self._http_server = http_srv
                self._last_error = ""
                log.info(f"Embedded MCP HTTP server started at {url}")
                return url
            except Exception as exc:
                self._last_error = str(exc)
                log.error(f"Embedded MCP HTTP server failed to start: {exc}")
                raise

    def stop(self) -> None:
        with self._lock:
            http_srv = self._http_server
            ctrl = self._controller
            self._http_server = None
            self._controller = None
            self._last_error = ""
        if http_srv is not None:
            try:
                http_srv.stop()
            except Exception:
                pass
        if ctrl is not None:
            try:
                ctrl.close()
            except Exception:
                pass
        if http_srv is not None:
            log.info("Embedded MCP HTTP server stopped.")

    def restart(self) -> str:
        self.stop()
        return self.start()
