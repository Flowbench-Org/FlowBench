"""Unified FlowBench controller exposing every FlowBench capability for MCP.

Works both headlessly (standalone CLI / stdio / HTTP without Qt) and embedded
inside the running PySide6 desktop application (with an optional ``gui_bridge``).
Enforces FlowBench's legal-compliance rules:
- Every stress target must be explicitly authorized beforehand.
- Rates above 500 QPS require explicit ``confirm_high_rate=True``.
- All key operations are written to FlowBench's audit log.
"""
from __future__ import annotations

import csv
import ctypes
import datetime
import ipaddress
import json
import math
import os
import platform
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
import zipfile
from collections import Counter, deque
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from agent.hub import HubHandler, HubState
from agent.sysmetrics import SystemSampler, default_reader
from app.mcp.collab_runtime import HeadlessCollabHost, HeadlessCollabNode, PORT as COLLAB_PORT
from app.mcp.plugins_runtime import (
    download_and_install_market_plugin,
    fetch_marketplace_index,
    fetch_marketplace_install_counts,
    get_plugin_manager,
    installed_plugin_state,
    plugins_dir,
)
from app.mcp.protocol import ToolExecutionError
from app.mcp.stress_runner import (
    BUILTIN_PROTOCOLS,
    CONFIG_VERSION,
    DUR_UNIT_FACTORS,
    NATIVE_PROTOCOLS,
    HeadlessMultiStressRunner,
    export_report_file,
    find_native_engine_binary,
)
from app.services import agent_limits
from app.services.agent_control import AgentControlError, ControllerClient, RelayControllerClient
from app.services.agent_registry import AgentRegistry
from app.services.auth import (
    add_authorized,
    build_http_url,
    is_authorized,
    is_private_target,
    normalize_host,
    remove_authorized,
)
from app.services.logger import log
from app.services.settings import AppSettings, settings

HIGH_RATE = 500
DUR_MAX_BY_UNIT = (3600, 24 * 60, 72, 30)
_AUDIT_LINE_LEVEL_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(?:,\d+)? \[([A-Z]+)\]")
DEFAULT_AGENT_RELAY = "mqtt://broker.hivemq.com:8000"
MONITOR_CSV_FIELDS = (
    "timestamp", "cpu_percent", "memory_percent", "memory_used_gb",
    "memory_total_gb", "download_kbs", "upload_kbs", "tcp_connections",
    "process_count",
)
LINUX_AGENT_FILES = (
    "server_agent.py",
    "agent/__init__.py",
    "agent/worker.py",
    "agent/engine_bridge.py",
    "agent/transport.py",
    "agent/relay.py",
    "agent/sysmetrics.py",
)
_REPO = "Flowbench-Org/FlowBench"
_LATEST_URL = f"https://github.com/{_REPO}/releases/latest"
_RELEASES_API = f"https://api.github.com/repos/{_REPO}/releases/latest"


def read_app_version() -> str:
    try:
        from app.services.version import APP_VERSION
        return str(APP_VERSION)
    except Exception:
        pass
    try:
        from app.services.updater import APP_VERSION
        return str(APP_VERSION)
    except Exception:
        pass
    services_dir = Path(__file__).resolve().parents[1] / "services"
    candidates = [services_dir / "version.py", services_dir / "updater.py"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates = [
            Path(meipass) / "app" / "services" / "version.py",
            Path(meipass) / "app" / "services" / "updater.py",
        ] + candidates
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8")
            m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.M)
            if m:
                return m.group(1)
        except Exception:
            continue
    return "1.2.26"


APP_VERSION = read_app_version()


def _ver_tuple(v: str) -> Tuple[int, int, int]:
    nums = []
    for part in str(v or "0").strip().lstrip("vV").split("."):
        digits = ""
        for ch in part:
            if ch.isdigit():
                digits += ch
            else:
                break
        nums.append(int(digits) if digits else 0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])  # type: ignore[return-value]


def _windows_tcp_count() -> int:
    if sys.platform != "win32":
        return -1
    try:
        from ctypes import wintypes

        class MIB_TCPSTATS(ctypes.Structure):
            _fields_ = [(name, wintypes.DWORD) for name in (
                "dwRtoAlgorithm", "dwRtoMin", "dwRtoMax", "dwMaxConn", "dwActiveOpens",
                "dwPassiveOpens", "dwAttemptFails", "dwEstabResets", "dwCurrEstab",
                "dwInSegs", "dwOutSegs", "dwRetransSegs", "dwInErrs", "dwOutRsts", "dwNumConns")]

        api = ctypes.windll.iphlpapi
        total = 0
        for family in (2, 23):
            stats = MIB_TCPSTATS()
            if api.GetTcpStatisticsEx(ctypes.byref(stats), family) != 0:
                if family == 2:
                    return -1
                continue
            total += int(stats.dwNumConns)
        return total
    except Exception:
        return -1


class _WindowsStdlibReader:
    """Fallback system metrics reader on Windows when psutil is not installed."""

    source = "winapi"

    def cpu_percent(self) -> float:
        return 0.0

    def memory(self) -> Tuple[int, int]:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            total = int(stat.ullTotalPhys)
            avail = int(stat.ullAvailPhys)
            return max(0, total - avail), total
        return 0, 0

    def net_bytes(self) -> Tuple[int, int]:
        return 0, 0

    def tcp_connections(self) -> int:
        return _windows_tcp_count()

    def process_count(self) -> int:
        return -1


class _LocalMonitorStore:
    """Continuous local system metrics sampler (up to 900 1-second samples)."""

    def __init__(self, max_points: int = 900):
        reader = None
        try:
            reader = default_reader()
        except Exception:
            reader = None
        if reader is None and sys.platform == "win32":
            reader = _WindowsStdlibReader()
        elif reader is not None and sys.platform == "win32" and getattr(reader, "source", "") == "psutil":
            # Avoid psutil.net_connections(kind="tcp") GIL stalls during heavy stress tests on Windows.
            orig_tcp = reader.tcp_connections

            def _fast_tcp() -> int:
                count = _windows_tcp_count()
                return count if count >= 0 else orig_tcp()

            reader.tcp_connections = _fast_tcp
        self._sampler = SystemSampler(reader=reader, interval=1.0, history=max_points)
        self._started = False
        self._lock = threading.Lock()

    def ensure_started(self) -> None:
        with self._lock:
            if not self._started and self._sampler.reader is not None:
                self._sampler.sample_once()  # baseline
                self._sampler.start()
                self._started = True

    def take_sample_now(self) -> Optional[Dict[str, Any]]:
        self.ensure_started()
        snap = self._sampler.snapshot()
        samples = snap.get("samples") or []
        if not samples:
            time.sleep(0.15)
            self._sampler.sample_once()
            snap = self._sampler.snapshot()
            samples = snap.get("samples") or []
        return self._format(samples[-1]) if samples else None

    @staticmethod
    def _format(raw: Dict[str, Any]) -> Dict[str, Any]:
        ts = float(raw.get("ts") or time.time())
        return {
            "timestamp": datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds"),
            "cpu_percent": float(raw.get("cpu", 0.0)),
            "memory_percent": float(raw.get("mem_percent", 0.0)),
            "memory_used_gb": float(raw.get("mem_used_gb", 0.0)),
            "memory_total_gb": float(raw.get("mem_total_gb", 0.0)),
            "download_kbs": float(raw.get("down_kbs", 0.0)),
            "upload_kbs": float(raw.get("up_kbs", 0.0)),
            "tcp_connections": int(raw.get("tcp_conns", -1)),
            "process_count": int(raw.get("proc_count", -1)),
        }

    def history(self, limit: int = 60) -> Dict[str, Any]:
        self.ensure_started()
        snap = self._sampler.snapshot()
        raw_samples = snap.get("samples") or []
        if not raw_samples:
            self.take_sample_now()
            snap = self._sampler.snapshot()
            raw_samples = snap.get("samples") or []
        formatted = [self._format(s) for s in raw_samples[-max(1, min(900, int(limit))):]]
        return {
            "available": bool(snap.get("available")),
            "source": snap.get("source", "unavailable"),
            "error": snap.get("error", ""),
            "latest": formatted[-1] if formatted else None,
            "count": len(formatted),
            "samples": formatted,
        }

    def clear(self) -> None:
        with self._sampler._lock:
            self._sampler._samples.clear()

    def stop(self) -> None:
        self._sampler.stop()


class _RemoteMonitorStore:
    """Headless per-server metrics store matching ``app/services/remote_monitor.py``."""

    MAX_POINTS = 900

    def __init__(self):
        self._lock = threading.Lock()
        self._agents: Dict[str, Dict[str, Any]] = {}

    def ingest(self, agents: List[Dict[str, Any]], prune: bool = False) -> None:
        with self._lock:
            seen_ids = set()
            for agent in agents or []:
                if not isinstance(agent, dict):
                    continue
                aid = str(agent.get("agent_id") or "").strip()
                if not aid:
                    continue
                seen_ids.add(aid)
                entry = self._agents.setdefault(aid, {
                    "samples": deque(maxlen=self.MAX_POINTS),
                    "last_ts": 0.0,
                    "name": aid,
                    "online": False,
                    "hostname": "",
                    "status": "waiting",
                    "error": "",
                })
                meta = agent.get("metadata") if isinstance(agent.get("metadata"), dict) else {}
                entry["name"] = str(agent.get("name") or aid)
                entry["online"] = bool(agent.get("online"))
                entry["hostname"] = str(meta.get("hostname") or "")
                event = agent.get("last_event") if isinstance(agent.get("last_event"), dict) else {}
                system = event.get("system")
                if not isinstance(system, dict):
                    entry["status"] = "unsupported" if event else "waiting"
                    continue
                if system.get("available") is False:
                    entry["status"] = "unavailable"
                    entry["error"] = str(system.get("error") or "")[:300]
                    continue
                entry["status"] = "ok"
                entry["error"] = str(system.get("error") or "")[:300]
                fresh = []
                for item in (system.get("samples") or [])[-120:]:
                    if not isinstance(item, dict):
                        continue
                    try:
                        def _fin(raw_val: Any) -> float:
                            if isinstance(raw_val, bool):
                                raise ValueError("bool not numeric")
                            num = float(raw_val)
                            if not math.isfinite(num):
                                raise ValueError("non-finite")
                            return num

                        ts = _fin(item["ts"])
                        cpu = _fin(item["cpu"])
                        mem_pct = _fin(item["mem_percent"])
                        mem_used = _fin(item["mem_used_gb"])
                        mem_tot = _fin(item["mem_total_gb"])
                        down_kbs = _fin(item["down_kbs"])
                        up_kbs = _fin(item["up_kbs"])
                        tcp_raw = item.get("tcp_conns", -1)
                        proc_raw = item.get("proc_count", -1)
                        if isinstance(tcp_raw, bool) or isinstance(proc_raw, bool):
                            raise ValueError("bool not int")
                        sample = {
                            "timestamp": datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds"),
                            "cpu_percent": max(0.0, min(100.0, cpu)),
                            "memory_percent": max(0.0, min(100.0, mem_pct)),
                            "memory_used_gb": max(0.0, mem_used),
                            "memory_total_gb": max(0.0, mem_tot),
                            "download_kbs": max(0.0, down_kbs),
                            "upload_kbs": max(0.0, up_kbs),
                            "tcp_connections": int(tcp_raw),
                            "process_count": int(proc_raw),
                        }
                        fresh.append((ts, sample))
                    except Exception:
                        continue
                fresh.sort(key=lambda pair: pair[0])
                if fresh and fresh[-1][0] < entry["last_ts"] - 60.0:
                    entry["last_ts"] = 0.0
                for ts, sample in fresh:
                    if ts > entry["last_ts"]:
                        entry["samples"].append(sample)
                        entry["last_ts"] = ts
            if prune:
                for aid in list(self._agents.keys()):
                    if aid not in seen_ids:
                        del self._agents[aid]

    def remove(self, agent_ids: List[str]) -> None:
        with self._lock:
            for aid in agent_ids or []:
                self._agents.pop(str(aid).strip(), None)

    def get(self, agent_id: Optional[str] = None, limit: int = 60) -> Dict[str, Any]:
        lim = max(1, min(self.MAX_POINTS, int(limit)))
        with self._lock:
            if agent_id:
                entry = self._agents.get(agent_id)
                if entry is None:
                    raise ToolExecutionError(f"Unknown server agent: {agent_id}", code="unknown_agent")
                samples = list(entry["samples"])[-lim:]
                return {
                    "agent_id": agent_id,
                    "name": entry["name"],
                    "online": entry["online"],
                    "hostname": entry["hostname"],
                    "status": entry["status"],
                    "error": entry["error"],
                    "latest": samples[-1] if samples else None,
                    "count": len(samples),
                    "samples": samples,
                }
            items = []
            for aid, entry in self._agents.items():
                samples = list(entry["samples"])
                items.append({
                    "agent_id": aid,
                    "name": entry["name"],
                    "online": entry["online"],
                    "hostname": entry["hostname"],
                    "status": entry["status"],
                    "error": entry["error"],
                    "sample_count": len(samples),
                    "latest": samples[-1] if samples else None,
                })
            return {"count": len(items), "agents": items}

    def clear(self, agent_id: Optional[str] = None) -> None:
        with self._lock:
            if agent_id:
                if agent_id in self._agents:
                    self._agents[agent_id]["samples"].clear()
            else:
                for entry in self._agents.values():
                    entry["samples"].clear()


class _LocalHubManager:
    """In-process FlowBench Hub server so AI agents can orchestrate local/LAN agents."""

    def __init__(self):
        self._lock = threading.Lock()
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._state: Optional[HubState] = None
        self._host = ""
        self._port = 0
        self._url = ""
        self._token = ""

    def start(self, host: str = "127.0.0.1", port: int = 8787,
              controller_token: str = "", agents: Optional[List[Dict[str, Any]]] = None,
              config_path: Optional[str] = None, save_connection: bool = False) -> Dict[str, Any]:
        with self._lock:
            if self._httpd is not None:
                raise ToolExecutionError("Local Hub is already running; stop it first.", code="already_running")
            token = str(controller_token or "").strip() or secrets.token_urlsafe(32)
            if len(token) < 16:
                raise ToolExecutionError("controller_token must be at least 16 characters", code="invalid_token")
            if isinstance(port, bool) or not (0 <= int(port) <= 65535):
                raise ToolExecutionError("port must be an integer between 0 and 65535", code="invalid_port")
            raw_host = str(host or "127.0.0.1").strip()
            if not raw_host:
                raw_host = "127.0.0.1"
            bind_host = raw_host[1:-1] if (raw_host.startswith("[") and raw_host.endswith("]")) else raw_host
            is_ipv6 = ":" in bind_host
            cfg = {"controller_token": token, "agents": list(agents or [])}
            state = HubState(cfg, config_path=config_path)

            class _SilentHubHandler(HubHandler):
                def log_message(self, fmt, *args):
                    return

            server_cls = ThreadingHTTPServer
            if is_ipv6:
                class _IPv6HubServer(ThreadingHTTPServer):
                    address_family = socket.AF_INET6
                server_cls = _IPv6HubServer

            httpd = server_cls((bind_host, int(port)), _SilentHubHandler)
            httpd.state = state
            httpd.daemon_threads = True
            bound_port = int(httpd.server_address[1])
            thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.2},
                                      name="flowbench-local-hub", daemon=True)
            thread.start()
            self._httpd = httpd
            self._thread = thread
            self._state = state
            self._host = bind_host
            self._port = bound_port
            bracket = f"[{bind_host}]" if is_ipv6 else bind_host
            self._url = f"http://{bracket}:{bound_port}"
            self._token = token
        if save_connection:
            settings.set("agent_hub_url", self._url)
            settings.set("agent_hub_token", token)
            settings.set("agent_hub_ca", "")
        log.info(f"MCP: local Hub started at {self._url}")
        return self.status(include_token=True)

    def stop(self) -> Dict[str, Any]:
        with self._lock:
            httpd = self._httpd
            thread = self._thread
            self._httpd = None
            self._thread = None
            self._state = None
            url = self._url
            self._url = ""
            self._token = ""
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        if url:
            log.info(f"MCP: local Hub stopped ({url})")
        return {"ok": True, "running": False, "stopped_url": url}

    def status(self, include_token: bool = False) -> Dict[str, Any]:
        with self._lock:
            running = self._httpd is not None and self._state is not None
            agents = self._state.list_agents() if running and self._state else []
            data: Dict[str, Any] = {
                "running": running,
                "hub_url": self._url if running else "",
                "host": self._host if running else "",
                "port": self._port if running else 0,
                "agent_count": len(agents),
                "agents": agents,
            }
            if include_token and running:
                data["controller_token"] = self._token
            return data


class FlowBenchController:
    """Single facade over every FlowBench module for MCP tools and resources."""

    def __init__(self, gui_bridge: Any = None):
        self.gui_bridge = gui_bridge
        self._plugin_manager = get_plugin_manager(APP_VERSION, auto_load=(gui_bridge is None))
        self._stress = HeadlessMultiStressRunner(
            plugin_lookup=self._plugin_manager.protocol_handler,
            lifecycle_hooks={
                "on_test_start": self._on_stress_test_start,
                "dispatch_metrics": self._on_stress_metrics,
                "on_test_end": self._on_stress_test_end,
                "on_test_aborted": self._on_stress_test_aborted,
            },
        )
        self._local_monitor = _LocalMonitorStore()
        self._remote_monitor = _RemoteMonitorStore()
        self._collab_host = HeadlessCollabHost()
        self._collab_node = HeadlessCollabNode(
            on_start=self._on_collab_remote_start,
            on_stop=self._on_collab_remote_stop,
        )
        self._agent_registry = AgentRegistry(settings)
        self._relay_client: Optional[RelayControllerClient] = None
        self._relay_client_key: Optional[Tuple[str, str]] = None
        self._local_hub = _LocalHubManager()
        self._lock = threading.RLock()

    def _run_plugin_op(self, fn):
        if self.gui_bridge is not None and hasattr(self.gui_bridge, "run_on_gui"):
            return self.gui_bridge.run_on_gui(fn, timeout=15.0)
        return fn()

    def _post_gui_op(self, fn) -> None:
        if self.gui_bridge is not None and hasattr(self.gui_bridge, "post_to_gui"):
            self.gui_bridge.post_to_gui(fn)
        else:
            try:
                fn()
            except Exception:
                pass

    def _on_stress_test_start(self, configs: List[Dict[str, Any]]) -> None:
        self._post_gui_op(lambda: self._plugin_manager.notify_test_start(configs))
        if self.gui_bridge is not None and hasattr(self.gui_bridge, "on_mcp_stress_start"):
            self.gui_bridge.on_mcp_stress_start(configs)

    def _on_stress_metrics(self, snapshot: Dict[str, Any]) -> None:
        self._post_gui_op(lambda: self._plugin_manager.dispatch_metrics(snapshot))
        if self._collab_node.connected:
            try:
                self._collab_node.send_stats(snapshot)
            except Exception:
                pass
        if self.gui_bridge is not None and hasattr(self.gui_bridge, "on_mcp_stress_snapshot"):
            self.gui_bridge.on_mcp_stress_snapshot(snapshot)

    def _on_stress_test_end(self, report: Dict[str, Any]) -> None:
        self._post_gui_op(lambda: self._plugin_manager.notify_test_end(report))
        if self._collab_node.connected:
            try:
                self._collab_node.send_stats(report)
            except Exception:
                pass
        if self.gui_bridge is not None and hasattr(self.gui_bridge, "on_mcp_stress_end"):
            self.gui_bridge.on_mcp_stress_end(report)

    def _on_stress_test_aborted(self) -> None:
        if self.gui_bridge is not None and hasattr(self.gui_bridge, "on_mcp_stress_aborted"):
            self.gui_bridge.on_mcp_stress_aborted()

    def close(self) -> None:
        """Gracefully stop background workers and sockets."""
        try:
            self._stress.stop(wait_timeout=2.0)
        except Exception:
            pass
        try:
            self._local_monitor.stop()
        except Exception:
            pass
        try:
            self._collab_host.shutdown()
        except Exception:
            pass
        try:
            self._collab_node.leave()
        except Exception:
            pass
        try:
            self._local_hub.stop()
        except Exception:
            pass
        with self._lock:
            relay_client = self._relay_client
            self._relay_client = None
            self._relay_client_key = None
        if relay_client is not None:
            try:
                relay_client.close()
            except Exception:
                pass

    # =========================================================================
    # 1. Compliance & Target Authorization
    # =========================================================================

    def get_compliance_status(self) -> Dict[str, Any]:
        return {
            "app_version": APP_VERSION,
            "mode": "gui_embedded" if self.gui_bridge is not None else "headless",
            "disclaimer_accepted": bool(settings.disclaimer_accepted),
            "authorized_target_count": len(settings.authorized or []),
            "high_rate_confirmation_threshold_qps": HIGH_RATE,
            "engine_mode": str(settings.engine or "auto"),
            "native_engine_available": bool(find_native_engine_binary()),
            "audit_log_path": log.file_path,
        }

    def _require_disclaimer_accepted(self) -> None:
        if not bool(settings.disclaimer_accepted):
            raise ToolExecutionError(
                "FlowBench's legal disclaimer must be accepted before running stress tests. "
                "Confirm with the user that only owned or written-authorized targets will be tested, "
                "then call accept_disclaimer(confirmed=true).",
                code="disclaimer_required",
            )

    def accept_disclaimer(self, confirmed: bool) -> Dict[str, Any]:
        if confirmed is not True:
            raise ToolExecutionError(
                "You must explicitly pass confirmed=true to acknowledge FlowBench's legal disclaimer "
                "(only test targets you own or have written authorization to test).",
                code="confirmation_required",
            )
        if not settings.set("disclaimer_accepted", True):
            raise ToolExecutionError(f"Failed to save disclaimer acceptance: {settings.last_error}")
        log.info("MCP: legal disclaimer accepted.")
        return {"ok": True, "disclaimer_accepted": True}

    def list_authorized_targets(self) -> Dict[str, Any]:
        items = []
        for entry in settings.authorized or []:
            host = str(entry.get("host") or "")
            items.append({
                "id": entry.get("id", ""),
                "host": host,
                "note": entry.get("note", ""),
                "ts": entry.get("ts", 0),
                "is_private": is_private_target(host) if host else False,
            })
        return {"count": len(items), "targets": items}

    def check_target_authorization(self, target: str, protocol: str = "HTTP", port: Optional[int] = None) -> Dict[str, Any]:
        host = normalize_host(target)
        if not host:
            return {
                "raw": target,
                "valid": False,
                "host": "",
                "authorized": False,
                "is_private": False,
                "resolved_url": "",
            }
        proto = str(protocol or "HTTP").strip().upper()
        eff_port = int(port) if port is not None else (443 if proto == "HTTPS" else 80)
        url = build_http_url(target, host, eff_port, proto) if proto in ("HTTP", "HTTPS") else ""
        return {
            "raw": target,
            "valid": True,
            "host": host,
            "authorized": is_authorized(host),
            "is_private": is_private_target(host),
            "resolved_url": url,
        }

    def authorize_target(self, target: str, note: str = "") -> Dict[str, Any]:
        host = normalize_host(target)
        if not host:
            raise ToolExecutionError(f"Invalid target address: {target!r}", code="invalid_target")
        already = is_authorized(host)
        if not add_authorized(host, str(note or "")):
            raise ToolExecutionError(f"Failed to save authorization for {host}: {settings.last_error}")
        self._notify_gui("refresh_auth_list")
        return {
            "ok": True,
            "host": host,
            "already_authorized": already,
            "is_private": is_private_target(host),
            "note": str(note or ""),
        }

    def revoke_authorized_target(self, target: str) -> Dict[str, Any]:
        host = normalize_host(target) or str(target or "").strip().lower()
        if not host:
            raise ToolExecutionError("target is required", code="invalid_target")
        existed = is_authorized(host)
        if not remove_authorized(host):
            raise ToolExecutionError(f"Failed to remove authorization for {host}: {settings.last_error}")
        self._notify_gui("refresh_auth_list")
        return {"ok": True, "host": host, "was_authorized": existed}

    def clear_authorized_targets(self, confirm: bool = False) -> Dict[str, Any]:
        if confirm is not True:
            raise ToolExecutionError("Pass confirm=true to clear all authorized targets.", code="confirmation_required")
        count = len(settings.authorized or [])
        if not settings.set("authorized", []):
            raise ToolExecutionError(f"Failed to clear authorizations: {settings.last_error}")
        log.info("MCP: cleared all target authorizations.")
        self._notify_gui("refresh_auth_list")
        return {"ok": True, "cleared_count": count}

    def _require_targets_authorized(self, raw_targets: List[str]) -> List[Tuple[str, str]]:
        if not isinstance(raw_targets, list) or not raw_targets:
            raise ToolExecutionError("At least one target is required", code="invalid_target")
        parsed: List[Tuple[str, str]] = []
        seen_targets = set()
        unauthorized: List[str] = []
        seen_unauth = set()
        for raw in raw_targets:
            if not isinstance(raw, str):
                raise ToolExecutionError(f"Invalid target address: {raw!r}", code="invalid_target")
            text = raw.strip()
            if not text:
                continue
            host = normalize_host(text)
            if not host:
                raise ToolExecutionError(f"Invalid target address: {text!r}", code="invalid_target")
            dedup_key = (text, host)
            if dedup_key in seen_targets:
                continue
            seen_targets.add(dedup_key)
            if not is_authorized(host) and host not in seen_unauth:
                seen_unauth.add(host)
                unauthorized.append(host)
            parsed.append((text, host))
        if not parsed:
            raise ToolExecutionError("At least one valid target is required", code="invalid_target")
        if unauthorized:
            raise ToolExecutionError(
                f"Unauthorized target(s): {', '.join(unauthorized)}. "
                f"Call authorize_target first after confirming written authorization.",
                code="target_not_authorized",
                details={"unauthorized_hosts": unauthorized},
            )
        return parsed

    def _check_high_rate(
        self,
        rate: float,
        target_count: int,
        confirm_high_rate: bool,
        combined_rate: Optional[float] = None,
    ) -> None:
        total_qps = float(combined_rate) if combined_rate is not None else float(rate) * max(1, int(target_count))
        if (float(rate) > HIGH_RATE or total_qps > HIGH_RATE) and confirm_high_rate is not True:
            raise ToolExecutionError(
                f"Rate {rate} QPS across {target_count} target(s)/node(s) "
                f"(~{total_qps:.1f} QPS combined) exceeds the {HIGH_RATE} QPS safety threshold. "
                f"Re-call with confirm_high_rate=true after verifying the target can handle this load.",
                code="high_rate_confirmation_required",
                details={
                    "rate": float(rate),
                    "combined_rate": total_qps,
                    "threshold": HIGH_RATE,
                    "target_count": int(target_count),
                },
            )

    # =========================================================================
    # 2. Local Stress Testing & Configurations
    # =========================================================================

    def get_engine_info(self) -> Dict[str, Any]:
        binary = find_native_engine_binary()
        plugin_protos = self._plugin_manager.protocol_names()
        return {
            "configured_mode": str(settings.engine or "auto"),
            "native_binary_found": bool(binary),
            "native_binary_path": binary or "",
            "native_protocols_local": sorted(NATIVE_PROTOCOLS),
            "builtin_protocols": list(BUILTIN_PROTOCOLS),
            "plugin_protocols": plugin_protos,
            "all_protocols": list(BUILTIN_PROTOCOLS) + [p for p in plugin_protos if p not in BUILTIN_PROTOCOLS],
        }

    def _build_target_configs(
        self,
        targets: List[str],
        protocol: str = "HTTP",
        port: Optional[int] = None,
        threads: Optional[int] = None,
        rate: Optional[float] = None,
        duration: Optional[float] = None,
        packet_size: Optional[int] = None,
        timeout: Optional[int] = None,
        headers: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        parsed = self._require_targets_authorized(targets)
        proto = str(protocol or "HTTP").strip().upper()
        allowed_protos = set(BUILTIN_PROTOCOLS) | set(self._plugin_manager.protocol_names())
        if proto not in allowed_protos:
            raise ToolExecutionError(
                f"Unsupported protocol: {proto!r}. Available: {sorted(allowed_protos)}",
                code="invalid_protocol",
            )
        for name, val in (("port", port), ("threads", threads), ("rate", rate),
                          ("duration", duration), ("packet_size", packet_size), ("timeout", timeout)):
            if isinstance(val, bool):
                raise ToolExecutionError(f"{name} cannot be a boolean", code=f"invalid_{name}")
        eff_port = int(port) if port is not None else (443 if proto == "HTTPS" else 80)
        if proto != "ICMP" and not (1 <= eff_port <= 65535):
            raise ToolExecutionError("port must be between 1 and 65535", code="invalid_port")
        eff_threads = int(threads if threads is not None else settings.default_threads)
        eff_rate = float(rate if rate is not None else settings.default_rate)
        eff_duration = float(duration if duration is not None else settings.default_duration)
        eff_packet = int(packet_size if packet_size is not None else settings.default_packet_size)
        eff_timeout = int(timeout if timeout is not None else settings.default_timeout_ms)
        if not (1 <= eff_threads <= 1024):
            raise ToolExecutionError("threads must be between 1 and 1024", code="invalid_threads")
        if not math.isfinite(eff_rate) or not (0 < eff_rate <= 100000):
            raise ToolExecutionError("rate must be > 0 and <= 100000 QPS", code="invalid_rate")
        if not math.isfinite(eff_duration) or not (0 < eff_duration <= 30 * 86400):
            raise ToolExecutionError("duration must be > 0 and <= 2592000 seconds", code="invalid_duration")
        if not (1 <= eff_packet <= 1024 * 1024):
            raise ToolExecutionError("packet_size must be between 1 and 1048576 bytes", code="invalid_packet_size")
        if not (50 <= eff_timeout <= 60000):
            raise ToolExecutionError("timeout must be between 50 and 60000 ms", code="invalid_timeout")
        if headers is not None and not isinstance(headers, dict):
            raise ToolExecutionError("headers must be a JSON object", code="invalid_headers")
        clean_headers = {str(k): str(v) for k, v in (headers or {}).items()}

        configs = []
        for raw, host in parsed:
            url = build_http_url(raw, host, eff_port, proto) if proto in ("HTTP", "HTTPS") else ""
            configs.append({
                "target": host,
                "port": eff_port,
                "protocol": proto,
                "url": url,
                "threads": eff_threads,
                "duration": eff_duration,
                "rate": eff_rate,
                "packet_size": eff_packet,
                "timeout": eff_timeout,
                "headers": clean_headers,
            })
        return configs

    def start_stress_test(
        self,
        targets: List[str],
        protocol: str = "HTTP",
        port: Optional[int] = None,
        threads: Optional[int] = None,
        rate: Optional[float] = None,
        duration: Optional[float] = None,
        packet_size: Optional[int] = None,
        timeout: Optional[int] = None,
        headers: Optional[Dict[str, Any]] = None,
        engine: Optional[str] = None,
        confirm_high_rate: bool = False,
        wait: bool = False,
        wait_timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        self._require_disclaimer_accepted()
        if wait_timeout is not None and (isinstance(wait_timeout, bool) or not math.isfinite(float(wait_timeout)) or float(wait_timeout) <= 0):
            raise ToolExecutionError("wait_timeout must be a positive finite number", code="invalid_argument")
        if (self.gui_bridge is not None and hasattr(self.gui_bridge, "is_gui_stress_running")
                and self.gui_bridge.is_gui_stress_running()):
            raise ToolExecutionError(
                "A desktop GUI stress test is already running; stop it before starting another.",
                code="already_running",
            )
        configs = self._build_target_configs(
            targets=targets, protocol=protocol, port=port, threads=threads,
            rate=rate, duration=duration, packet_size=packet_size,
            timeout=timeout, headers=headers,
        )
        self._check_high_rate(configs[0]["rate"], len(configs), confirm_high_rate)
        mode = str(engine or settings.engine or "auto").strip().lower()
        if mode not in ("auto", "rust", "python"):
            raise ToolExecutionError(f"Invalid engine mode: {mode!r} (expected auto, rust, python)")

        hosts = ", ".join(c["target"] for c in configs)
        log.info(
            f"MCP: starting stress test ({len(configs)} target(s)): {hosts} "
            f"proto={configs[0]['protocol']} threads={configs[0]['threads']} "
            f"rate={configs[0]['rate']} duration={configs[0]['duration']}s engine={mode}"
        )
        run_id = self._stress.start(configs, engine_mode=mode)
        if wait:
            max_wait = float(wait_timeout) if wait_timeout is not None else (configs[0]["duration"] + 15.0)
            finished = self._stress.wait(timeout=max(1.0, max_wait))
            if finished:
                rep = self._stress.latest_report(run_id)
                log.info(
                    f"MCP: stress test finished ({run_id}): total={rep.get('total', 0)} "
                    f"success={rep.get('success', 0)} fail={rep.get('fail', 0)}"
                ) if rep else None
                return {"ok": True, "completed": True, "run_id": run_id, "report": rep}
            return {
                "ok": True,
                "completed": False,
                "run_id": run_id,
                "message": "Wait timeout reached; stress test is still running.",
                "status": self._stress.status(),
            }
        return {
            "ok": True,
            "completed": False,
            "run_id": run_id,
            "engines": list(self._stress.engines_used),
            "configs": configs,
        }

    def get_stress_status(self) -> Dict[str, Any]:
        status = self._stress.status()
        if self.gui_bridge is not None and hasattr(self.gui_bridge, "is_gui_stress_running"):
            gui_running = bool(self.gui_bridge.is_gui_stress_running())
            status["gui_engine_running"] = gui_running
            if gui_running and not status["running"]:
                status["running"] = True
                status["source"] = "gui"
        return status

    def stop_stress_test(self, wait_timeout: float = 5.0) -> Dict[str, Any]:
        if isinstance(wait_timeout, bool) or not math.isfinite(float(wait_timeout)) or float(wait_timeout) <= 0:
            raise ToolExecutionError("wait_timeout must be a positive finite number", code="invalid_argument")
        was_running = self._stress.running
        report = self._stress.stop(wait_timeout=wait_timeout)
        gui_stopped = False
        if (not was_running and self.gui_bridge is not None
                and hasattr(self.gui_bridge, "is_gui_stress_running")
                and self.gui_bridge.is_gui_stress_running()):
            self.gui_bridge.stop_gui_stress()
            gui_stopped = True
            was_running = True
        if was_running:
            log.info("MCP: local stress test stopped.")
        out: Dict[str, Any] = {"ok": True, "was_running": was_running, "report": report}
        if gui_stopped:
            out["stopped_gui_engine"] = True
        return out

    def get_stress_report(self, run_id: Optional[str] = None, include_history: bool = False) -> Dict[str, Any]:
        report = self._stress.latest_report(run_id)
        out: Dict[str, Any] = {"report": report}
        if include_history:
            out["history"] = self._stress.report_history()
        return out

    def export_stress_report(
        self,
        path: str,
        format: str = "json",
        run_id: Optional[str] = None,
        plugin_exporter_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        report = self._stress.latest_report(run_id)
        if not report:
            raise ToolExecutionError("No stress test report available to export.", code="no_report")
        if plugin_exporter_name:
            def _run_plugin_export():
                exporter_fn = None
                exporters = self._plugin_manager.exporters()
                for label, fn in exporters:
                    if label.lower() == str(plugin_exporter_name).strip().lower():
                        exporter_fn = fn
                        break
                if exporter_fn is None:
                    avail = [label for label, _ in exporters]
                    raise ToolExecutionError(
                        f"Plugin exporter {plugin_exporter_name!r} not found. Available: {avail}",
                        code="exporter_not_found",
                    )
                return export_report_file(report, path, fmt=format, plugin_exporter=exporter_fn)

            saved = self._run_plugin_op(_run_plugin_export)
        else:
            saved = export_report_file(report, path, fmt=format, plugin_exporter=None)
        log.info(f"MCP: stress report exported ({plugin_exporter_name or format}): {saved}")
        return {"ok": True, "path": saved, "format": plugin_exporter_name or format}

    def get_stress_config(self) -> Dict[str, Any]:
        raw_form = settings.stress_form
        form = dict(raw_form) if isinstance(raw_form, dict) else {}

        def _safe_int(val: Any, default: int, lo: int, hi: int) -> int:
            if isinstance(val, bool) or val is None:
                return default
            try:
                v = int(val)
                return max(lo, min(hi, v))
            except (TypeError, ValueError):
                return default

        raw_targets = [ln.strip() for ln in str(form.get("target") or "").splitlines() if ln.strip()]
        plan_targets = []
        for raw in raw_targets:
            host = normalize_host(raw)
            plan_targets.append({
                "raw": raw,
                "host": host,
                "valid": bool(host),
                "authorized": is_authorized(host) if host else False,
            })
        dur_units = ("sec", "min", "hour", "day")
        dur_idx = _safe_int(form.get("dur_unit", 0), 0, 0, len(dur_units) - 1)
        dur_unit = dur_units[dur_idx]
        dur_val = _safe_int(form.get("dur"), int(settings.default_duration), 1, DUR_MAX_BY_UNIT[dur_idx])
        threads = _safe_int(form.get("threads"), int(settings.default_threads), 1, 1024)
        rate = _safe_int(form.get("rate"), int(settings.default_rate), 1, 100000)
        port = _safe_int(form.get("port"), 80, 1, 65535)
        valid_count = len({t["host"] for t in plan_targets if t["valid"]})
        auth_count = len({t["host"] for t in plan_targets if t["authorized"]})
        return {
            "saved_form": {
                "targets": raw_targets,
                "port": port,
                "protocol": str(form.get("protocol", "HTTP") or "HTTP"),
                "threads": threads,
                "rate": rate,
                "duration_value": dur_val,
                "duration_unit": dur_unit,
                "duration_seconds": dur_val * DUR_UNIT_FACTORS[dur_unit],
                "headers": str(form.get("headers") or ""),
            },
            "plan": {
                "target_count": valid_count,
                "authorized_count": auth_count,
                "total_concurrency": valid_count * threads,
                "total_rate_cap_qps": valid_count * rate,
                "targets": plan_targets,
            },
        }

    def _validate_stress_config_fields(
        self,
        targets: Any,
        protocol: Any = "HTTP",
        port: Any = 80,
        threads: Any = None,
        rate: Any = None,
        duration_value: Any = None,
        duration_unit: Any = "sec",
        headers: Any = None,
    ) -> Dict[str, Any]:
        if not isinstance(targets, list):
            raise ToolExecutionError("targets must be a non-empty list of strings", code="invalid_config")
        clean_targets = []
        for t in targets:
            if not isinstance(t, str):
                raise ToolExecutionError("every entry in targets must be a string", code="invalid_config")
            stripped = t.strip()
            if stripped:
                clean_targets.append(stripped)
        if not clean_targets:
            raise ToolExecutionError("targets must contain at least one non-empty target", code="invalid_config")
        dur_units = ("sec", "min", "hour", "day")
        if duration_unit not in dur_units:
            raise ToolExecutionError(f"duration_unit must be one of {dur_units}", code="invalid_config")
        if headers is not None and not isinstance(headers, dict):
            raise ToolExecutionError("headers must be a JSON object", code="invalid_config")
        for fname, val in (("port", port), ("threads", threads), ("rate", rate), ("duration_value", duration_value)):
            if isinstance(val, bool):
                raise ToolExecutionError(f"{fname} cannot be a boolean", code="invalid_config")
        dur_idx = dur_units.index(duration_unit)
        try:
            eff_port = int(port)
            eff_threads = int(threads if threads is not None else settings.default_threads)
            eff_rate = int(rate if rate is not None else settings.default_rate)
            eff_dur = int(duration_value if duration_value is not None else settings.default_duration)
        except (TypeError, ValueError) as exc:
            raise ToolExecutionError(f"Invalid numeric stress config field: {exc}", code="invalid_config") from exc
        if not (1 <= eff_port <= 65535):
            raise ToolExecutionError("port must be between 1 and 65535", code="invalid_config")
        if not (1 <= eff_threads <= 1024):
            raise ToolExecutionError("threads must be between 1 and 1024", code="invalid_config")
        if not (1 <= eff_rate <= 100000):
            raise ToolExecutionError("rate must be between 1 and 100000", code="invalid_config")
        if eff_dur < 1:
            raise ToolExecutionError("duration_value must be >= 1", code="invalid_config")
        eff_dur = min(eff_dur, DUR_MAX_BY_UNIT[dur_idx])
        proto = str(protocol or "HTTP").strip().upper()
        if not proto:
            raise ToolExecutionError("protocol is required", code="invalid_config")
        clean_headers = {str(k): str(v) for k, v in (headers or {}).items()}
        return {
            "targets": clean_targets,
            "port": eff_port,
            "protocol": proto,
            "threads": eff_threads,
            "rate": eff_rate,
            "duration_value": eff_dur,
            "duration_unit": duration_unit,
            "dur_unit_index": dur_idx,
            "headers": clean_headers,
        }

    def save_stress_config(
        self,
        targets: List[str],
        protocol: str = "HTTP",
        port: int = 80,
        threads: Optional[int] = None,
        rate: Optional[int] = None,
        duration_value: Optional[int] = None,
        duration_unit: str = "sec",
        headers: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        v = self._validate_stress_config_fields(
            targets=targets, protocol=protocol, port=port, threads=threads,
            rate=rate, duration_value=duration_value, duration_unit=duration_unit, headers=headers,
        )
        form = {
            "target": "\n".join(v["targets"]),
            "port": v["port"],
            "protocol": v["protocol"],
            "threads": v["threads"],
            "rate": v["rate"],
            "dur": v["duration_value"],
            "dur_unit": v["dur_unit_index"],
            "headers": json.dumps(v["headers"], ensure_ascii=False, indent=2) if v["headers"] else "",
        }
        if not settings.set("stress_form", form):
            raise ToolExecutionError(f"Failed to save stress config: {settings.last_error}")
        self._notify_gui("reload_stress_form")
        return {"ok": True, **self.get_stress_config()}

    def export_stress_config(self, path: str, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if config is None:
            saved = self.get_stress_config()["saved_form"]
            if not saved["targets"]:
                raise ToolExecutionError("No saved stress targets to export; pass targets or save a config first.")
            try:
                hdrs = json.loads(saved["headers"]) if saved["headers"] else {}
            except Exception:
                hdrs = {}
            payload = {
                "version": CONFIG_VERSION,
                "targets": saved["targets"],
                "port": saved["port"],
                "protocol": saved["protocol"],
                "threads": saved["threads"],
                "rate": saved["rate"],
                "duration_value": saved["duration_value"],
                "duration_unit": saved["duration_unit"],
                "headers": hdrs if isinstance(hdrs, dict) else {},
            }
        else:
            if not isinstance(config, dict):
                raise ToolExecutionError("config must be a JSON object", code="invalid_config")
            v = self._validate_stress_config_fields(
                targets=config.get("targets"),
                protocol=config.get("protocol", "HTTP"),
                port=config.get("port", 80),
                threads=config.get("threads", settings.default_threads),
                rate=config.get("rate", settings.default_rate),
                duration_value=config.get("duration_value", settings.default_duration),
                duration_unit=config.get("duration_unit", "sec"),
                headers=config.get("headers"),
            )
            payload = {
                "version": CONFIG_VERSION,
                "targets": v["targets"],
                "port": v["port"],
                "protocol": v["protocol"],
                "threads": v["threads"],
                "rate": v["rate"],
                "duration_value": v["duration_value"],
                "duration_unit": v["duration_unit"],
                "headers": v["headers"],
            }
        target_path = os.path.abspath(os.path.expanduser(str(path)))
        parent = os.path.dirname(target_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        log.info(f"MCP: stress config exported: {target_path}")
        return {"ok": True, "path": target_path, "config": payload}

    def import_stress_config(self, path: str, apply_to_saved_form: bool = True) -> Dict[str, Any]:
        src = os.path.abspath(os.path.expanduser(str(path)))
        if not os.path.isfile(src):
            raise ToolExecutionError(f"Config file not found: {src}", code="file_not_found")
        with open(src, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        if not isinstance(cfg, dict) or not isinstance(cfg.get("targets"), list) or not cfg["targets"]:
            raise ToolExecutionError("Invalid stress config: missing non-empty 'targets' list", code="invalid_config")
        raw_ver = cfg.get("version", 0)
        if isinstance(raw_ver, bool):
            raise ToolExecutionError("Invalid config version field", code="invalid_config")
        try:
            ver = int(raw_ver)
        except (TypeError, ValueError) as exc:
            raise ToolExecutionError("Invalid config version field", code="invalid_config") from exc
        validated = self._validate_stress_config_fields(
            targets=cfg.get("targets"),
            protocol=cfg.get("protocol", "HTTP"),
            port=cfg.get("port", 80),
            threads=cfg.get("threads", settings.default_threads),
            rate=cfg.get("rate", settings.default_rate),
            duration_value=cfg.get("duration_value", settings.default_duration),
            duration_unit=cfg.get("duration_unit", "sec"),
            headers=cfg.get("headers"),
        )
        warning = (f"Config is from newer schema v{ver} (current v{CONFIG_VERSION})."
                   if ver > CONFIG_VERSION else "")
        if apply_to_saved_form:
            self.save_stress_config(
                targets=validated["targets"],
                protocol=validated["protocol"],
                port=validated["port"],
                threads=validated["threads"],
                rate=validated["rate"],
                duration_value=validated["duration_value"],
                duration_unit=validated["duration_unit"],
                headers=validated["headers"],
            )
        log.info(f"MCP: stress config imported: {src}")
        return {"ok": True, "path": src, "version": ver, "warning": warning, "config": cfg}

    # =========================================================================
    # 3. System Monitoring (Local & Remote Server Agents)
    # =========================================================================

    def get_system_metrics(self, window_points: int = 60, include_history: bool = True) -> Dict[str, Any]:
        data = self._local_monitor.history(limit=window_points)
        if not include_history:
            data.pop("samples", None)
        return data

    def get_remote_metrics(
        self,
        agent_id: Optional[str] = None,
        window_points: int = 60,
        refresh: bool = True,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        if refresh:
            try:
                client = self._get_agent_client(hub_url=hub_url, controller_token=controller_token, ca_file=ca_file)
                agents = client.list_agents()
                url = str(hub_url if hub_url is not None else settings.agent_hub_url or "").strip()
                tok = str(controller_token if controller_token is not None else settings.agent_hub_token or "").strip()
                visible = self._agent_registry.filter(url, tok, agents)
                self._remote_monitor.ingest(visible, prune=True)
            except Exception as exc:
                raise ToolExecutionError(f"Failed to refresh remote agent metrics: {exc}", code="agent_error") from exc
        return self._remote_monitor.get(agent_id=agent_id, limit=window_points)

    def clear_monitor_history(self, agent_id: Optional[str] = None) -> Dict[str, Any]:
        if agent_id:
            self._remote_monitor.clear(agent_id)
            return {"ok": True, "cleared": f"agent:{agent_id}"}
        self._local_monitor.clear()
        return {"ok": True, "cleared": "local"}

    def export_monitor_csv(self, path: str, agent_id: Optional[str] = None, window_points: int = 900) -> Dict[str, Any]:
        if agent_id:
            samples = self._remote_monitor.get(agent_id=agent_id, limit=window_points).get("samples") or []
        else:
            samples = self._local_monitor.history(limit=window_points).get("samples") or []
        if not samples:
            raise ToolExecutionError("No monitor samples available to export.", code="no_samples")
        out_path = os.path.abspath(os.path.expanduser(str(path)))
        parent = os.path.dirname(out_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(out_path, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=MONITOR_CSV_FIELDS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(samples)
        log.info(f"MCP: monitor history exported ({len(samples)} rows): {out_path}")
        return {"ok": True, "path": out_path, "rows": len(samples), "source": agent_id or "local"}

    # =========================================================================
    # 4. Collaborative Testing (Host & Node)
    # =========================================================================

    def _on_collab_remote_start(self, cfg: Dict[str, Any]) -> None:
        try:
            if not isinstance(cfg, dict):
                log.warning("MCP collab node refused non-object start config")
                return
            if not bool(settings.disclaimer_accepted):
                log.warning("MCP collab node refused remote start because legal disclaimer is not accepted")
                return
            target = str(cfg.get("target") or "").strip()
            raw_url = str(cfg.get("url") or "").strip()
            host = normalize_host(target)
            if not host or not is_authorized(host):
                log.warning(f"MCP collab node refused unauthorized remote target: {target!r}")
                return
            if raw_url:
                url_host = normalize_host(raw_url)
                if not url_host or url_host != host:
                    log.warning(
                        f"MCP collab node refused mismatched remote url {raw_url!r} for target {target!r}"
                    )
                    return
            headers_val = cfg.get("headers") if isinstance(cfg.get("headers"), dict) else None
            validated = self._build_target_configs(
                targets=[raw_url or target],
                protocol=str(cfg.get("protocol", "HTTP")),
                port=cfg.get("port"),
                threads=cfg.get("threads"),
                rate=cfg.get("rate"),
                duration=cfg.get("duration"),
                packet_size=cfg.get("packet_size"),
                timeout=cfg.get("timeout"),
                headers=headers_val,
            )
            self._stress.start(validated, engine_mode=str(settings.engine or "auto"))
        except Exception as exc:
            log.error(f"MCP collab node failed to execute remote start: {exc}")

    def _on_collab_remote_stop(self) -> None:
        try:
            self._stress.stop(wait_timeout=2.0)
        except Exception:
            pass

    def collab_host_start(self, max_nodes: int = 8, use_relay: bool = False, port: int = COLLAB_PORT) -> Dict[str, Any]:
        status = self._collab_host.start(max_nodes=max_nodes, use_relay=use_relay, port=port)
        if not use_relay:
            status["lan_address"] = f"{self._get_lan_ip()}:{status['listen_port']}"
        log.info(f"MCP: collab host started (mode={status['mode']}, code={status['code']})")
        return {"ok": True, **status}

    def collab_host_status(self) -> Dict[str, Any]:
        status = self._collab_host.status()
        if status["active"] and status["mode"] == "direct":
            status["lan_address"] = f"{self._get_lan_ip()}:{status['listen_port']}"
        return status

    def collab_host_broadcast_start(
        self,
        target: str,
        protocol: str = "HTTP",
        port: Optional[int] = None,
        threads: Optional[int] = None,
        rate: Optional[float] = None,
        duration: Optional[float] = None,
        packet_size: Optional[int] = None,
        timeout: Optional[int] = None,
        headers: Optional[Dict[str, Any]] = None,
        confirm_high_rate: bool = False,
    ) -> Dict[str, Any]:
        self._require_disclaimer_accepted()
        configs = self._build_target_configs(
            targets=[target], protocol=protocol, port=port, threads=threads,
            rate=rate, duration=duration, packet_size=packet_size,
            timeout=timeout, headers=headers,
        )
        cfg = configs[0]
        self._check_high_rate(cfg["rate"], max(1, self._collab_host.status()["node_count"]), confirm_high_rate)
        sent = self._collab_host.broadcast({"type": "start", "config": cfg})
        log.info(f"MCP: collab broadcast start to {sent} node(s): {cfg['target']} ({cfg['protocol']})")
        return {"ok": True, "notified_nodes": sent, "config": cfg}

    def collab_host_broadcast_stop(self) -> Dict[str, Any]:
        sent = self._collab_host.broadcast({"type": "stop"})
        log.info(f"MCP: collab broadcast stop to {sent} node(s)")
        return {"ok": True, "notified_nodes": sent}

    def collab_host_stop(self) -> Dict[str, Any]:
        self._collab_host.shutdown()
        log.info("MCP: collab host stopped")
        return {"ok": True, "active": False}

    def collab_node_join(self, code: str, name: str = "", use_relay: bool = False,
                         host: str = "", auto_execute: bool = True) -> Dict[str, Any]:
        status = self._collab_node.join(code=code, name=name, use_relay=use_relay,
                                        host=host, auto_execute=auto_execute)
        log.info(f"MCP: collab node joined (mode={status['mode']}, code={status['code']})")
        return {"ok": True, **status}

    def collab_node_status(self) -> Dict[str, Any]:
        return self._collab_node.status()

    def collab_node_leave(self) -> Dict[str, Any]:
        self._collab_node.leave()
        log.info("MCP: collab node left session")
        return {"ok": True, "connected": False}

    # =========================================================================
    # 5. Server Agents, Hub Control & Node Bundle Generation
    # =========================================================================

    def get_agent_connection(self, include_token: bool = False) -> Dict[str, Any]:
        url = str(settings.agent_hub_url or "").strip()
        token = str(settings.agent_hub_token or "").strip()
        ca = str(settings.agent_hub_ca or "").strip()
        transport = "mqtt_relay" if RelayControllerClient.supports(url) else ("hub" if url else "unconfigured")
        data: Dict[str, Any] = {
            "configured": bool(url and token),
            "transport": transport,
            "hub_url": url,
            "token_configured": bool(token),
            "ca_file": ca,
        }
        if include_token:
            data["controller_token"] = token
        return data

    def configure_agent_connection(self, hub_url: str, controller_token: str, ca_file: str = "") -> Dict[str, Any]:
        url = str(hub_url or "").strip()
        token = str(controller_token or "").strip()
        ca = str(ca_file or "").strip()
        if url and len(token) < 16:
            raise ToolExecutionError("controller_token must be at least 16 characters", code="invalid_token")
        settings.set("agent_hub_url", url)
        settings.set("agent_hub_token", token)
        settings.set("agent_hub_ca", ca)
        with self._lock:
            old_relay = self._relay_client
            self._relay_client = None
            self._relay_client_key = None
        if old_relay is not None:
            try:
                old_relay.close()
            except Exception:
                pass
        log.info(f"MCP: updated server-agent connection (url={url or '(cleared)'})")
        self._notify_gui("reload_agent_connection")
        return {"ok": True, **self.get_agent_connection()}

    def _resolve_agent_conn(
        self,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ) -> Tuple[str, str, str]:
        url = str(hub_url if hub_url is not None else settings.agent_hub_url or "").strip()
        tok = str(controller_token if controller_token is not None else settings.agent_hub_token or "").strip()
        ca = str(ca_file if ca_file is not None else settings.agent_hub_ca or "").strip()
        if not url or not tok:
            raise ToolExecutionError(
                "Server agent control URL and controller token are not configured. "
                "Call configure_agent_connection or pass hub_url and controller_token.",
                code="agent_unconfigured",
            )
        return url, tok, ca

    def _get_agent_client(
        self,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ):
        url, tok, ca = self._resolve_agent_conn(hub_url, controller_token, ca_file)
        if RelayControllerClient.supports(url):
            key = (url, tok)
            old_client = None
            with self._lock:
                if self._relay_client is None or self._relay_client_key != key:
                    old_client = self._relay_client
                    self._relay_client = RelayControllerClient(url, tok)
                    self._relay_client_key = key
                client = self._relay_client
            if old_client is not None:
                try:
                    old_client.close()
                except Exception:
                    pass
            return client
        return ControllerClient(url, tok, ca_file=ca)

    @staticmethod
    def _agent_matches(agent: Dict[str, Any], query: str) -> bool:
        terms = str(query or "").casefold().split()
        if not terms:
            return True
        meta = agent.get("metadata") if isinstance(agent.get("metadata"), dict) else {}
        event = agent.get("last_event") if isinstance(agent.get("last_event"), dict) else {}
        hay = " ".join(str(x) for x in (
            agent.get("name"), agent.get("agent_id"),
            "online 在线" if agent.get("online") else "offline 离线",
            meta.get("hostname"), meta.get("platform"), event.get("state"),
        ) if x).casefold()
        return all(term in hay for term in terms)

    @staticmethod
    def _decorate_agent(agent: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(agent)
        limits = agent_limits.reported_limits(agent)
        out["reported_limits"] = limits
        event = agent.get("last_event") if isinstance(agent.get("last_event"), dict) else {}
        if event.get("state") == "error" and event.get("error"):
            parsed = agent_limits.refusal(str(event["error"]))
            if parsed:
                out["parsed_refusal"] = {"kind": parsed[0], "asked": parsed[1], "limit": parsed[2]}
        return out

    def list_server_agents(
        self,
        query: str = "",
        include_removed: bool = False,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        url, tok, ca = self._resolve_agent_conn(hub_url, controller_token, ca_file)
        client = self._get_agent_client(url, tok, ca)
        try:
            raw_agents = client.list_agents()
        except AgentControlError as exc:
            raise ToolExecutionError(str(exc), code="agent_control_error") from exc
        agents = raw_agents if include_removed else self._agent_registry.filter(url, tok, raw_agents)
        self._remote_monitor.ingest(agents, prune=(not include_removed))
        filtered = [self._decorate_agent(a) for a in agents if self._agent_matches(a, query)]
        return {
            "hub_url": url,
            "total": len(filtered),
            "online_count": sum(1 for a in filtered if a.get("online")),
            "agents": filtered,
        }

    def check_agent_job_limits(
        self,
        agent_ids: List[str],
        target: str,
        protocol: str = "HTTP",
        port: Optional[int] = None,
        threads: Optional[int] = None,
        rate: Optional[float] = None,
        duration: Optional[float] = None,
        packet_size: Optional[int] = None,
        timeout: Optional[int] = None,
        headers: Optional[Dict[str, Any]] = None,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not agent_ids:
            raise ToolExecutionError("agent_ids must be a non-empty list", code="invalid_argument")
        self._require_disclaimer_accepted()
        job = self._build_target_configs(
            targets=[target], protocol=protocol, port=port, threads=threads,
            rate=rate, duration=duration, packet_size=packet_size,
            timeout=timeout, headers=headers,
        )[0]
        listed = self.list_server_agents(include_removed=True, hub_url=hub_url,
                                         controller_token=controller_token, ca_file=ca_file)
        by_id = {str(a.get("agent_id")): a for a in listed["agents"]}
        evaluations = []
        for aid in agent_ids:
            agent = by_id.get(str(aid))
            if agent is None:
                evaluations.append({
                    "agent_id": aid,
                    "found": False,
                    "online": False,
                    "reported_limits": None,
                    "problems": [{"field": "agent", "asked": str(aid), "allowed": "registered_agent"}],
                    "can_run_as_is": False,
                    "can_run_fitted": False,
                    "fitted_job": None,
                })
                continue
            limits = agent_limits.reported_limits(agent)
            probs = agent_limits.problems(job, limits)
            fitted = agent_limits.fit(job, limits) if probs else dict(job)
            evaluations.append({
                "agent_id": aid,
                "found": True,
                "online": bool(agent.get("online")),
                "reported_limits": limits,
                "problems": [{"field": f, "asked": a, "allowed": al} for f, a, al in probs],
                "can_run_as_is": not probs,
                "can_run_fitted": fitted is not None,
                "fitted_job": fitted,
            })
        return {"job": job, "evaluations": evaluations}

    def start_server_agent_job(
        self,
        agent_ids: List[str],
        target: str,
        protocol: str = "HTTP",
        port: Optional[int] = None,
        threads: Optional[int] = None,
        rate: Optional[float] = None,
        duration: Optional[float] = None,
        packet_size: Optional[int] = None,
        timeout: Optional[int] = None,
        headers: Optional[Dict[str, Any]] = None,
        fit_to_limits: bool = True,
        sync_targets: bool = True,
        confirm_high_rate: bool = False,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not agent_ids:
            raise ToolExecutionError("agent_ids must be a non-empty list", code="invalid_argument")
        self._require_disclaimer_accepted()
        job = self._build_target_configs(
            targets=[target], protocol=protocol, port=port, threads=threads,
            rate=rate, duration=duration, packet_size=packet_size,
            timeout=timeout, headers=headers,
        )[0]
        url, tok, ca = self._resolve_agent_conn(hub_url, controller_token, ca_file)
        client = self._get_agent_client(url, tok, ca)

        known_by_id: Dict[str, Dict[str, Any]] = {}
        try:
            for item in client.list_agents():
                if isinstance(item, dict) and item.get("agent_id"):
                    known_by_id[str(item["agent_id"])] = item
        except Exception:
            pass

        plan: Dict[str, Dict[str, Any]] = {}
        skipped: List[Dict[str, Any]] = []
        for aid in agent_ids:
            aid_s = str(aid).strip()
            agent = known_by_id.get(aid_s)
            limits = agent_limits.reported_limits(agent) if agent else None
            probs = agent_limits.problems(job, limits)
            if probs:
                if not fit_to_limits:
                    raise ToolExecutionError(
                        f"Job exceeds limits of agent {aid_s}: {probs}. Set fit_to_limits=true to auto-clamp.",
                        code="over_agent_limits",
                        details={"agent_id": aid_s, "problems": probs, "limits": limits},
                    )
                fitted = agent_limits.fit(job, limits)
                if fitted is None:
                    skipped.append({"agent_id": aid_s, "reason": "unsupported_protocol", "problems": probs})
                    continue
                plan[aid_s] = fitted
            else:
                plan[aid_s] = dict(job)

        if not plan:
            raise ToolExecutionError("No selected agents can run this job.", code="no_eligible_agents",
                                     details={"skipped": skipped})

        total_rate = sum(float(cfg["rate"]) for cfg in plan.values())
        top_rate = max(float(cfg["rate"]) for cfg in plan.values())
        self._check_high_rate(top_rate, len(plan), confirm_high_rate, combined_rate=total_rate)

        job_id = uuid.uuid4().hex
        results = []
        for aid_s, agent_job in plan.items():
            try:
                if sync_targets:
                    client.send(aid_s, {"type": "sync_targets", "targets": [agent_job["target"]]})
                resp = client.send(aid_s, {"type": "start", "job_id": job_id, "config": agent_job})
                results.append({"agent_id": aid_s, "ok": True, "job": agent_job, "response": resp})
            except Exception as exc:
                results.append({"agent_id": aid_s, "ok": False, "error": str(exc)})
        log.info(f"MCP: dispatched server job {job_id} to {len(plan)} agent(s) -> {job['target']}")
        return {"ok": any(r["ok"] for r in results), "job_id": job_id, "results": results, "skipped": skipped}

    def stop_server_agent_job(
        self,
        agent_ids: List[str],
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not agent_ids:
            raise ToolExecutionError("agent_ids must be a non-empty list", code="invalid_argument")
        client = self._get_agent_client(hub_url, controller_token, ca_file)
        results = []
        for aid in agent_ids:
            aid_s = str(aid).strip()
            try:
                resp = client.send(aid_s, {"type": "stop"})
                results.append({"agent_id": aid_s, "ok": True, "response": resp})
            except Exception as exc:
                results.append({"agent_id": aid_s, "ok": False, "error": str(exc)})
        log.info(f"MCP: sent stop command to {len(agent_ids)} server agent(s)")
        return {"ok": any(r["ok"] for r in results), "results": results}

    def sync_server_agent_targets(
        self,
        agent_ids: List[str],
        targets: Optional[List[str]] = None,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not agent_ids:
            raise ToolExecutionError("agent_ids must be a non-empty list", code="invalid_argument")
        if targets is None:
            sync_list = sorted({str(a.get("host")) for a in (settings.authorized or []) if a.get("host")})
        else:
            parsed = self._require_targets_authorized(targets)
            sync_list = [host for _, host in parsed]
        client = self._get_agent_client(hub_url, controller_token, ca_file)
        results = []
        for aid in agent_ids:
            aid_s = str(aid).strip()
            try:
                resp = client.send(aid_s, {"type": "sync_targets", "targets": sync_list})
                results.append({"agent_id": aid_s, "ok": True, "response": resp})
            except Exception as exc:
                results.append({"agent_id": aid_s, "ok": False, "error": str(exc)})
        log.info(f"MCP: synced {len(sync_list)} target(s) to {len(agent_ids)} server agent(s)")
        return {"ok": any(r["ok"] for r in results), "targets": sync_list, "results": results}

    def remove_server_agents_from_list(
        self,
        agent_ids: List[str],
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        url, tok, _ = self._resolve_agent_conn(hub_url, controller_token, "")
        entries = [{"agent_id": str(aid).strip(), "name": str(aid).strip()} for aid in agent_ids if str(aid).strip()]
        if not entries:
            raise ToolExecutionError("agent_ids must be non-empty", code="invalid_argument")
        self._agent_registry.remove(url, tok, entries)
        self._remote_monitor.remove([e["agent_id"] for e in entries])
        log.info(f"MCP: removed {len(entries)} server agent(s) from local list")
        return {"ok": True, "removed": self._agent_registry.removed(url, tok)}

    def list_removed_server_agents(
        self,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        url, tok, _ = self._resolve_agent_conn(hub_url, controller_token, "")
        items = self._agent_registry.removed(url, tok)
        return {"count": len(items), "removed": items}

    def restore_server_agents(
        self,
        agent_ids: Optional[List[str]] = None,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
    ) -> Dict[str, Any]:
        url, tok, _ = self._resolve_agent_conn(hub_url, controller_token, "")
        self._agent_registry.restore(url, tok, agent_ids)
        log.info("MCP: restored server agent(s) in local list")
        return {"ok": True, "remaining_removed": self._agent_registry.removed(url, tok)}

    def provision_server_agent(
        self,
        name: str,
        agent_id: str = "",
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        url, tok, ca = self._resolve_agent_conn(hub_url, controller_token, ca_file)
        if RelayControllerClient.supports(url):
            raise ToolExecutionError("Provisioning via API is only supported for direct HTTP/HTTPS Hubs.",
                                     code="unsupported_transport")
        client = ControllerClient(url, tok, ca_file=ca)
        try:
            record = client.provision_agent(name, agent_id=agent_id)
        except AgentControlError as exc:
            raise ToolExecutionError(str(exc), code="provision_failed") from exc
        log.info(f"MCP: provisioned server agent {record.get('agent_id')} ({name})")
        return {"ok": True, **record}

    @staticmethod
    def _project_root() -> Path:
        if getattr(sys, "frozen", False):
            return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        return Path(__file__).resolve().parents[2]

    def _locate_node_assets(self) -> Tuple[Optional[Path], Optional[Path], Path, Optional[Path]]:
        root = self._project_root()
        repo = Path(__file__).resolve().parents[2]
        search_roots: List[Path] = [root]
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            for cand_root in (exe_dir, exe_dir / "_internal", exe_dir.parent):
                if cand_root not in search_roots:
                    search_roots.append(cand_root)
        if repo not in search_roots:
            search_roots.append(repo)

        agent_candidates = [r / "agent_template" / "windows" / "FlowBench-Agent.exe" for r in search_roots]
        agent_candidates.extend([repo / "dist" / "FlowBench-Agent.exe", repo / "FlowBench-Agent.exe"])
        agent_exe = next((p for p in agent_candidates if p.is_file()), None)

        hub_candidates = [r / "agent_template" / "hub" / "FlowBench-Hub.exe" for r in search_roots]
        hub_candidates.extend([repo / "dist" / "FlowBench-Hub.exe", repo / "FlowBench-Hub.exe"])
        hub_exe = next((p for p in hub_candidates if p.is_file()), None)

        linux_candidates = [r / "agent_template" / "linux" for r in search_roots] + [repo]
        linux_root = next((p for p in linux_candidates if (p / "server_agent.py").is_file()), repo)

        linux_engine = next((Path(c) for c in (
            os.environ.get("FLOWBENCH_LINUX_ENGINE") or "",
            str(linux_root / "flowbench-engine"),
            str(repo / "engine" / "target" / "release" / "flowbench-engine"),
            str(repo / "engine" / "prebuilt" / "linux-x86_64" / "flowbench-engine"),
        ) if c and Path(c).is_file()), None)
        return agent_exe, hub_exe, linux_root, linux_engine

    @staticmethod
    def _generate_self_signed_cert(host: str) -> Tuple[bytes, bytes]:
        try:
            from cryptography import x509
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import rsa
            from cryptography.x509.oid import NameOID
        except ImportError as exc:
            raise ToolExecutionError(
                "The 'cryptography' package is required to generate an all-in-one self-signed HTTPS bundle.",
                code="missing_dependency",
            ) from exc

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
        names: List[Any] = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
        seen_dns = {"localhost"}
        seen_ips = {ipaddress.ip_address("127.0.0.1")}
        try:
            ip_obj = ipaddress.ip_address(host)
            if ip_obj not in seen_ips:
                names.append(x509.IPAddress(ip_obj))
                seen_ips.add(ip_obj)
        except ValueError:
            if host.lower() not in seen_dns:
                names.append(x509.DNSName(host))
                seen_dns.add(host.lower())
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=825))
            .add_extension(x509.SubjectAlternativeName(names), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .sign(key, hashes.SHA256())
        )
        return (
            cert.public_bytes(serialization.Encoding.PEM),
            key.private_bytes(serialization.Encoding.PEM,
                              serialization.PrivateFormat.TraditionalOpenSSL,
                              serialization.NoEncryption()),
        )

    @staticmethod
    def _zip_add_exec(bundle: zipfile.ZipFile, arcname: str, data: bytes) -> None:
        info = zipfile.ZipInfo(arcname)
        info.create_system = 3
        info.external_attr = 0o755 << 16
        bundle.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)

    def generate_server_node_bundle(
        self,
        name: str,
        output_path: str,
        mode: str = "relay",
        server_address: str = "",
        max_rate: float = 100,
        max_duration: int = 300,
        max_threads: int = 32,
        max_packet_size: int = 65536,
        save_connection: bool = True,
        hub_url: Optional[str] = None,
        controller_token: Optional[str] = None,
        ca_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate a deployable server-node ZIP bundle (relay, existing_hub, or all_in_one)."""
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ToolExecutionError("name is required", code="invalid_argument")
        mode_clean = str(mode or "relay").strip().lower()
        if mode_clean not in ("relay", "existing_hub", "all_in_one"):
            raise ToolExecutionError("mode must be 'relay', 'existing_hub', or 'all_in_one'")

        out = Path(output_path).expanduser().resolve()
        if out.suffix.lower() != ".zip":
            out = out.with_suffix(".zip")
        out.parent.mkdir(parents=True, exist_ok=True)

        for fname, fval in (("max_rate", max_rate), ("max_duration", max_duration),
                            ("max_threads", max_threads), ("max_packet_size", max_packet_size)):
            if isinstance(fval, bool):
                raise ToolExecutionError(f"{fname} cannot be a boolean", code="invalid_argument")
        try:
            f_rate = float(max_rate)
            i_dur = int(max_duration)
            i_threads = int(max_threads)
            i_pkt = int(max_packet_size)
        except (TypeError, ValueError) as exc:
            raise ToolExecutionError(f"Invalid node limit parameter: {exc}", code="invalid_argument") from exc
        if (not math.isfinite(f_rate) or f_rate <= 0 or i_dur < 1 or i_threads < 1 or i_pkt < 1):
            raise ToolExecutionError(
                "max_rate, max_duration, max_threads, and max_packet_size must be positive finite values",
                code="invalid_argument",
            )
        limits = {
            "max_rate": f_rate,
            "max_duration": i_dur,
            "max_threads": i_threads,
            "max_packet_size": i_pkt,
        }
        allowed_targets = sorted({str(a.get("host")) for a in (settings.authorized or []) if a.get("host")})
        agent_exe, hub_exe, linux_root, linux_engine = self._locate_node_assets()
        agent_sources = [(linux_root / rel, rel) for rel in LINUX_AGENT_FILES]
        missing_src = [str(p) for p, _ in agent_sources if not p.is_file()]
        if missing_src:
            raise ToolExecutionError(f"Missing server-agent source files: {missing_src}")

        start_sh = '#!/usr/bin/env bash\nset -e\ncd "$(dirname "$0")"\nexec python3 server_agent.py --config agent.json\n'

        if mode_clean == "relay":
            if controller_token is not None and str(controller_token).strip() and len(str(controller_token).strip()) < 16:
                raise ToolExecutionError("controller_token must be at least 16 characters", code="invalid_token")
            cur_url = str(hub_url if hub_url is not None else settings.agent_hub_url or "").strip()
            cur_tok = str(controller_token if controller_token is not None else settings.agent_hub_token or "").strip()
            use_existing = bool(cur_url and len(cur_tok) >= 16 and RelayControllerClient.supports(cur_url))
            relay_url = cur_url if use_existing else f"{DEFAULT_AGENT_RELAY}/{secrets.token_urlsafe(24)}"
            token = cur_tok if use_existing else secrets.token_urlsafe(32)
            agent_id = "server-" + secrets.token_hex(6)
            agent_cfg = {
                "transport": "mqtt_relay",
                "relay_url": relay_url,
                "controller_token": token,
                "agent_id": agent_id,
                "name": clean_name,
                "allowed_targets": allowed_targets,
                "allowed_protocols": ["HTTP", "HTTPS", "TCP"],
                **limits,
                "heartbeat_interval": 10,
                "job_heartbeat_interval": 2,
            }
            cfg_json = json.dumps(agent_cfg, ensure_ascii=False, indent=2, allow_nan=False)
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
                if agent_exe is not None:
                    bundle.write(agent_exe, "windows/FlowBench-Agent.exe")
                    bundle.writestr("windows/agent.json", cfg_json)
                    bundle.writestr("windows/start-agent.cmd", '@echo off\r\ncd /d "%~dp0"\r\nFlowBench-Agent.exe --config agent.json\r\n')
                for src, rel in agent_sources:
                    bundle.write(src, f"linux/{rel}")
                if linux_engine:
                    self._zip_add_exec(bundle, "linux/flowbench-engine", linux_engine.read_bytes())
                bundle.writestr("linux/agent.json", cfg_json)
                bundle.writestr("linux/requirements.txt", "requests>=2.31\npaho-mqtt>=2.0\n")
                self._zip_add_exec(bundle, "linux/start-agent.sh", start_sh.encode("utf-8"))
                bundle.writestr("README.txt", f"FlowBench relay server node ({clean_name})\nRelay: {relay_url}\n")
            if save_connection:
                settings.set("agent_hub_url", relay_url)
                settings.set("agent_hub_token", token)
                settings.set("agent_hub_ca", "")
                self._notify_gui("reload_agent_connection")
            log.info(f"MCP: generated relay node bundle: {out}")
            return {
                "ok": True, "mode": "relay", "path": str(out), "agent_id": agent_id,
                "name": clean_name, "hub_url": relay_url, "controller_token": token,
                "windows_exe_included": agent_exe is not None,
                "linux_engine_included": linux_engine is not None,
            }

        if mode_clean == "existing_hub":
            url, tok, ca = self._resolve_agent_conn(hub_url, controller_token, ca_file)
            if RelayControllerClient.supports(url):
                raise ToolExecutionError("existing_hub mode requires an HTTP/HTTPS Hub URL, not mqtt://.")
            client = ControllerClient(url, tok, ca_file=ca)
            try:
                record = client.provision_agent(clean_name)
            except AgentControlError as exc:
                raise ToolExecutionError(str(exc), code="provision_failed") from exc
            agent_cfg = {
                "hub_url": url.rstrip("/"),
                "agent_id": record["agent_id"],
                "token": record["token"],
                "allowed_targets": allowed_targets,
                "allowed_protocols": ["HTTP", "HTTPS", "TCP"],
                **limits,
                "poll_interval": 2,
                "heartbeat_interval": 10,
                "job_heartbeat_interval": 2,
            }
            cfg_json = json.dumps(agent_cfg, ensure_ascii=False, indent=2, allow_nan=False)
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
                if agent_exe is not None:
                    bundle.write(agent_exe, "windows/FlowBench-Agent.exe")
                    bundle.writestr("windows/agent.json", cfg_json)
                    bundle.writestr("windows/start-agent.cmd", '@echo off\r\ncd /d "%~dp0"\r\nFlowBench-Agent.exe --config agent.json\r\n')
                for src, rel in agent_sources:
                    bundle.write(src, f"linux/{rel}")
                if linux_engine:
                    self._zip_add_exec(bundle, "linux/flowbench-engine", linux_engine.read_bytes())
                bundle.writestr("linux/agent.json", cfg_json)
                bundle.writestr("linux/requirements.txt", "requests>=2.31\npaho-mqtt>=2.0\n")
                self._zip_add_exec(bundle, "linux/start-agent.sh", start_sh.encode("utf-8"))
                bundle.writestr("README.txt", f"FlowBench server node ({clean_name})\nHub: {url}\n")
            if save_connection:
                settings.set("agent_hub_url", url)
                settings.set("agent_hub_token", tok)
                settings.set("agent_hub_ca", ca)
                self._notify_gui("reload_agent_connection")
            log.info(f"MCP: generated Hub node bundle: {out}")
            return {
                "ok": True, "mode": "existing_hub", "path": str(out),
                "agent_id": record["agent_id"], "name": clean_name, "hub_url": url,
                "windows_exe_included": agent_exe is not None,
                "linux_engine_included": linux_engine is not None,
            }

        # all_in_one self-hosted HTTPS Hub + Agent
        raw_addr = str(server_address or "").strip()
        if not raw_addr:
            raise ToolExecutionError("server_address (public IP or domain) is required for all_in_one mode")
        if "://" not in raw_addr:
            try:
                ip_obj = ipaddress.ip_address(raw_addr)
                raw_addr = f"https://[{ip_obj}]" if ip_obj.version == 6 else f"https://{ip_obj}"
            except ValueError:
                raw_addr = f"https://{raw_addr}"
        try:
            parsed = urlsplit(raw_addr)
            pub_port = parsed.port or 8787
        except ValueError as exc:
            raise ToolExecutionError(f"Invalid server_address: {exc}") from exc
        if not parsed.hostname:
            raise ToolExecutionError("Invalid server_address")
        pub_host = parsed.hostname.rstrip(".")
        bracket = f"[{pub_host}]" if ":" in pub_host else pub_host
        public_url = f"https://{bracket}:{pub_port}"
        agent_id = "server-" + secrets.token_hex(6)
        agent_token = secrets.token_urlsafe(32)
        ctrl_token = secrets.token_urlsafe(32)
        cert_pem, key_pem = self._generate_self_signed_cert(pub_host)
        agent_cfg = {
            "hub_url": f"https://127.0.0.1:{pub_port}",
            "agent_id": agent_id,
            "token": agent_token,
            "ca_file": "ca.pem",
            "insecure_control_tls": True,
            "allowed_targets": allowed_targets,
            "allowed_protocols": ["HTTP", "HTTPS", "TCP"],
            **limits,
            "poll_interval": 2,
            "heartbeat_interval": 10,
            "job_heartbeat_interval": 2,
        }
        hub_cfg = {
            "controller_token": ctrl_token,
            "agents": [{"agent_id": agent_id, "name": clean_name, "token": agent_token}],
        }
        cfg_json = json.dumps(agent_cfg, ensure_ascii=False, indent=2, allow_nan=False)
        hub_json = json.dumps(hub_cfg, ensure_ascii=False, indent=2, allow_nan=False)
        hub_src = linux_root / "agent" / "hub.py"
        transport_src = linux_root / "agent" / "transport.py"
        if not hub_src.is_file() or not transport_src.is_file():
            raise ToolExecutionError(f"Missing hub source files: {hub_src}, {transport_src}")

        win_hub_cmd = (
            '@echo off\r\n'
            'cd /d "%~dp0"\r\n'
            f'FlowBench-Hub.exe --config hub.json --host 0.0.0.0 --port {pub_port} --certfile cert.pem --keyfile key.pem\r\n'
        )
        win_agent_cmd = '@echo off\r\ncd /d "%~dp0"\r\nFlowBench-Agent.exe --config agent.json\r\n'
        win_all_cmd = (
            '@echo off\r\n'
            'cd /d "%~dp0"\r\n'
            f'start "FlowBench Hub" /D "%~dp0hub" "%~dp0hub\\FlowBench-Hub.exe" --config hub.json --host 0.0.0.0 --port {pub_port} --certfile cert.pem --keyfile key.pem\r\n'
            'timeout /t 2 /nobreak >nul\r\n'
            'cd /d "%~dp0agent"\r\n'
            'FlowBench-Agent.exe --config agent.json\r\n'
        )
        linux_all_sh = (
            '#!/usr/bin/env bash\n'
            'set -e\n'
            'cd "$(dirname "$0")"\n'
            f'python3 hub/hub.py --config hub/hub.json --host 0.0.0.0 --port {pub_port} --certfile hub/cert.pem --keyfile hub/key.pem &\n'
            'HUB_PID=$!\n'
            'trap "kill $HUB_PID 2>/dev/null || true" EXIT INT TERM\n'
            'sleep 1\n'
            'exec python3 agent/server_agent.py --config agent/agent.json\n'
        )

        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bundle:
            if hub_exe is not None and agent_exe is not None:
                bundle.write(hub_exe, "windows/hub/FlowBench-Hub.exe")
                bundle.writestr("windows/hub/hub.json", hub_json)
                bundle.writestr("windows/hub/cert.pem", cert_pem)
                bundle.writestr("windows/hub/key.pem", key_pem)
                bundle.writestr("windows/hub/start-hub.cmd", win_hub_cmd)
                bundle.write(agent_exe, "windows/agent/FlowBench-Agent.exe")
                bundle.writestr("windows/agent/agent.json", cfg_json)
                bundle.writestr("windows/agent/ca.pem", cert_pem)
                bundle.writestr("windows/agent/start-agent.cmd", win_agent_cmd)
                bundle.writestr("windows/start-all.cmd", win_all_cmd)
            bundle.write(hub_src, "linux/hub/hub.py")
            bundle.write(transport_src, "linux/hub/transport.py")
            bundle.writestr("linux/hub/hub.json", hub_json)
            bundle.writestr("linux/hub/cert.pem", cert_pem)
            bundle.writestr("linux/hub/key.pem", key_pem)
            for src, rel in agent_sources:
                bundle.write(src, f"linux/agent/{rel}")
            if linux_engine:
                self._zip_add_exec(bundle, "linux/agent/flowbench-engine", linux_engine.read_bytes())
            bundle.writestr("linux/agent/agent.json", cfg_json)
            bundle.writestr("linux/agent/ca.pem", cert_pem)
            bundle.writestr("linux/agent/requirements.txt", "requests>=2.31\npaho-mqtt>=2.0\n")
            linux_hub_sh = f'#!/usr/bin/env bash\nset -e\ncd "$(dirname "$0")"\nexec python3 hub.py --config hub.json --host 0.0.0.0 --port {pub_port} --certfile cert.pem --keyfile key.pem\n'
            self._zip_add_exec(bundle, "linux/hub/start-hub.sh", linux_hub_sh.encode("utf-8"))
            self._zip_add_exec(bundle, "linux/agent/start-agent.sh", start_sh.encode("utf-8"))
            self._zip_add_exec(bundle, "linux/start-all.sh", linux_all_sh.encode("utf-8"))
            bundle.writestr("README.txt", f"FlowBench all-in-one server node ({clean_name})\nControl URL: {public_url}\n")

        ca_path = out.with_suffix(".ca.pem")
        ca_path.write_bytes(cert_pem)
        if save_connection:
            settings.set("agent_hub_url", public_url)
            settings.set("agent_hub_token", ctrl_token)
            settings.set("agent_hub_ca", str(ca_path))
            self._notify_gui("reload_agent_connection")
        log.info(f"MCP: generated all-in-one node bundle: {out}")
        return {
            "ok": True, "mode": "all_in_one", "path": str(out), "ca_file": str(ca_path),
            "agent_id": agent_id, "name": clean_name, "hub_url": public_url,
            "controller_token": ctrl_token,
            "windows_exe_included": bool(agent_exe and hub_exe),
            "linux_engine_included": linux_engine is not None,
        }

    def start_local_hub(self, host: str = "127.0.0.1", port: int = 8787,
                        controller_token: str = "", agents: Optional[List[Dict[str, Any]]] = None,
                        config_path: Optional[str] = None, save_connection: bool = False) -> Dict[str, Any]:
        result = self._local_hub.start(
            host=host, port=port, controller_token=controller_token,
            agents=agents, config_path=config_path, save_connection=save_connection,
        )
        if save_connection:
            self._notify_gui("reload_agent_connection")
        return result

    def stop_local_hub(self) -> Dict[str, Any]:
        return self._local_hub.stop()

    def get_local_hub_status(self) -> Dict[str, Any]:
        return self._local_hub.status(include_token=False)

    # =========================================================================
    # 6. Plugin System & Plugin Marketplace
    # =========================================================================

    def _serialize_plugin(self, rec: Any) -> Dict[str, Any]:
        def txt(v: Any) -> str:
            if isinstance(v, (tuple, list)) and len(v) == 2:
                return f"{v[0]} / {v[1]}"
            return str(v or "")

        return {
            "id": rec.pid,
            "name": txt(rec.display_name),
            "version": str(rec.display_version or ""),
            "author": str(rec.display_author or ""),
            "description": txt(rec.display_description),
            "state": rec.state,
            "disabled": bool(rec.disabled),
            "path": rec.path,
            "error": rec.error or "",
        }

    def list_plugins(self, rescan: bool = True) -> Dict[str, Any]:
        def _op():
            if rescan:
                self._plugin_manager.discover()
            return [self._serialize_plugin(r) for r in self._plugin_manager.records()]

        items = self._run_plugin_op(_op)
        return {
            "plugins_dir": plugins_dir(),
            "count": len(items),
            "plugins": items,
            "extensions": self.list_plugin_extensions(),
        }

    def set_plugin_enabled(self, plugin_id: str, enabled: bool) -> Dict[str, Any]:
        def _op():
            self._plugin_manager.discover()
            rec = self._plugin_manager.record(plugin_id)
            if rec is None:
                raise ToolExecutionError(f"Plugin not found: {plugin_id}", code="plugin_not_found")
            ok = self._plugin_manager.set_enabled(plugin_id, bool(enabled))
            return {"ok": bool(ok), "plugin": self._serialize_plugin(rec)}

        return self._run_plugin_op(_op)

    def reload_plugin(self, plugin_id: str) -> Dict[str, Any]:
        def _op():
            self._plugin_manager.discover()
            if self._plugin_manager.record(plugin_id) is None:
                raise ToolExecutionError(f"Plugin not found: {plugin_id}", code="plugin_not_found")
            ok = self._plugin_manager.reload(plugin_id)
            rec = self._plugin_manager.record(plugin_id)
            return {"ok": bool(ok), "plugin": self._serialize_plugin(rec) if rec else None}

        return self._run_plugin_op(_op)

    def import_plugin(self, path: str) -> Dict[str, Any]:
        def _op():
            ok, message = self._plugin_manager.import_from(path)
            if not ok:
                raise ToolExecutionError(message, code="plugin_import_failed")
            items = [self._serialize_plugin(r) for r in self._plugin_manager.records()]
            return {"ok": True, "message": message, "plugins": items}

        return self._run_plugin_op(_op)

    def remove_plugin(self, plugin_id: str, confirm: bool = False) -> Dict[str, Any]:
        if confirm is not True:
            raise ToolExecutionError("Pass confirm=true to uninstall and delete this plugin.", code="confirmation_required")

        def _op():
            self._plugin_manager.discover()
            if self._plugin_manager.record(plugin_id) is None:
                raise ToolExecutionError(f"Plugin not found: {plugin_id}", code="plugin_not_found")
            ok = self._plugin_manager.remove(plugin_id)
            return {"ok": bool(ok), "plugin_id": plugin_id}

        return self._run_plugin_op(_op)

    def get_plugin_data(self, plugin_id: str, key: Optional[str] = None) -> Dict[str, Any]:
        raw_all = settings.plugin_data
        all_data = raw_all if isinstance(raw_all, dict) else {}
        raw_slot = all_data.get(plugin_id)
        slot = dict(raw_slot) if isinstance(raw_slot, dict) else {}
        if key is not None:
            return {"plugin_id": plugin_id, "key": key, "value": slot.get(key)}
        return {"plugin_id": plugin_id, "data": slot}

    def set_plugin_data(self, plugin_id: str, key: str, value: Any) -> Dict[str, Any]:
        with settings._lock:
            raw_all = settings.plugin_data
            data = dict(raw_all) if isinstance(raw_all, dict) else {}
            raw_slot = data.get(plugin_id)
            slot = dict(raw_slot) if isinstance(raw_slot, dict) else {}
            slot[str(key)] = value
            data[str(plugin_id)] = slot
            if not settings.set("plugin_data", data):
                raise ToolExecutionError(f"Failed to save plugin data: {settings.last_error}")
        return {"ok": True, "plugin_id": plugin_id, "key": key, "value": value}

    def list_plugin_extensions(self) -> Dict[str, Any]:
        return {
            "protocols": self._plugin_manager.protocol_names(),
            "exporters": [label for label, _ in self._plugin_manager.exporters()],
            "target_providers": [label for label, _ in self._plugin_manager.target_providers()],
        }

    def fetch_plugin_targets(self, provider_name: Optional[str] = None) -> Dict[str, Any]:
        def _op():
            providers = self._plugin_manager.target_providers()
            if not providers:
                return {"providers": [], "targets": []}
            selected = providers
            if provider_name:
                selected = [(lb, fn) for lb, fn in providers if lb.lower() == str(provider_name).strip().lower()]
                if not selected:
                    raise ToolExecutionError(
                        f"Target provider {provider_name!r} not found. Available: {[lb for lb, _ in providers]}",
                        code="provider_not_found",
                    )
            collected: List[Dict[str, Any]] = []
            merged: List[str] = []
            seen = set()
            for label, fn in selected:
                try:
                    raw = fn()
                    if raw is None:
                        raw_list = []
                    elif isinstance(raw, str):
                        raw_list = [raw]
                    else:
                        raw_list = list(raw)
                    clean = [str(t).strip() for t in raw_list if str(t).strip()]
                    collected.append({"provider": label, "targets": clean})
                    for item in clean:
                        if item not in seen:
                            seen.add(item)
                            merged.append(item)
                except Exception as exc:
                    collected.append({"provider": label, "targets": [], "error": str(exc)})
            return {"providers": collected, "targets": merged}

        return self._run_plugin_op(_op)

    def search_marketplace_plugins(
        self,
        query: str = "",
        category: str = "",
        favorites_only: bool = False,
        include_install_counts: bool = False,
        cache_only: bool = False,
    ) -> Dict[str, Any]:
        entries, from_cache = fetch_marketplace_index(use_cache_only=cache_only)
        counts = fetch_marketplace_install_counts() if include_install_counts else {}
        favorites = set(settings.plugin_market_favorites or [])
        terms = str(query or "").casefold().split()
        cat_filter = str(category or "").strip().lower()
        results = []
        for entry in entries:
            pid = str(entry.get("id") or "")
            if favorites_only and pid not in favorites:
                continue
            entry_cat = str(entry.get("category") or "other").strip().lower()
            if cat_filter and entry_cat != cat_filter:
                continue
            if terms:
                hay = " ".join(str(x) for x in (
                    pid, entry.get("name"), entry.get("name_zh"), entry.get("name_en"),
                    entry.get("description"), entry.get("description_zh"), entry.get("description_en"),
                    entry.get("author"), entry_cat,
                ) if x).casefold()
                if not all(t in hay for t in terms):
                    continue
            item = dict(entry)
            item["installed_state"] = installed_plugin_state(entry, self._plugin_manager)
            item["favorite"] = pid in favorites
            if include_install_counts:
                item["installs_30d"] = counts.get(str(entry.get("file") or ""), 0)
            results.append(item)
        if include_install_counts:
            results.sort(key=lambda e: (-int(e.get("installs_30d", 0)), str(e.get("id", ""))))
        return {"from_cache": from_cache, "count": len(results), "plugins": results}

    def install_marketplace_plugin(self, plugin_id: str) -> Dict[str, Any]:
        entries, _ = fetch_marketplace_index(use_cache_only=False)
        entry = next((e for e in entries if str(e.get("id")) == str(plugin_id).strip()), None)
        if entry is None:
            raise ToolExecutionError(f"Marketplace plugin not found: {plugin_id}", code="plugin_not_found")
        res = download_and_install_market_plugin(
            entry,
            self._plugin_manager,
            importer=lambda p: self._run_plugin_op(lambda: self._plugin_manager.import_from(p)),
        )
        log.info(f"MCP: installed marketplace plugin {plugin_id} v{res.get('version')}")
        return res

    def manage_marketplace_favorites(self, action: str = "list", plugin_id: str = "") -> Dict[str, Any]:
        act = str(action or "list").strip().lower()
        if act == "list":
            return {"favorites": list(settings.plugin_market_favorites or [])}
        pid = str(plugin_id or "").strip()
        if not pid:
            raise ToolExecutionError("plugin_id is required", code="invalid_argument")
        with settings._lock:
            favs = list(settings.plugin_market_favorites or [])
            if act == "add":
                if pid not in favs:
                    favs.append(pid)
                    if not settings.set("plugin_market_favorites", favs):
                        raise ToolExecutionError(f"Failed to save favorites: {settings.last_error}")
                return {"ok": True, "favorites": favs}
            if act == "remove":
                favs = [x for x in favs if x != pid]
                if not settings.set("plugin_market_favorites", favs):
                    raise ToolExecutionError(f"Failed to save favorites: {settings.last_error}")
                return {"ok": True, "favorites": favs}
        raise ToolExecutionError("action must be 'list', 'add', or 'remove'")

    def get_marketplace_popular(self, refresh: bool = False) -> Dict[str, Any]:
        counts = fetch_marketplace_install_counts(refresh=refresh)
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        return {"counts": counts, "ranked": [{"file": k, "installs_30d": v} for k, v in ranked]}

    # =========================================================================
    # 7. Settings, Backup/Restore, Diagnostics & Audit Log
    # =========================================================================

    def get_settings(self) -> Dict[str, Any]:
        safe = settings.safe_snapshot()
        return {
            "preferences": safe,
            "runtime": {
                "disclaimer_accepted": bool(settings.disclaimer_accepted),
                "launch_at_startup": bool(settings.launch_at_startup),
                "authorized_count": len(settings.authorized or []),
                "plugins_disabled": list(settings.plugins_disabled or []),
                "agent_connection_configured": bool(settings.agent_hub_url and settings.agent_hub_token),
                "mcp_enabled": bool(settings.mcp_enabled),
                "mcp_host": str(settings.mcp_host or "127.0.0.1"),
                "mcp_port": int(settings.mcp_port or 8765),
                "mcp_token_configured": bool(settings.mcp_token),
            },
        }

    def update_settings(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(updates, dict) or not updates:
            raise ToolExecutionError("updates must be a non-empty object", code="invalid_argument")
        allowed_safe = set(AppSettings.SAFE_BACKUP_KEYS)
        allowed_mcp = {"mcp_enabled", "mcp_host", "mcp_port"}
        validated: Dict[str, Any] = {}
        for key, value in updates.items():
            if key in allowed_safe:
                validated[key] = AppSettings._validate_safe_value(key, value)
            elif key in allowed_mcp:
                if key == "mcp_enabled":
                    if type(value) is not bool:
                        raise ToolExecutionError("mcp_enabled must be a boolean")
                    validated[key] = value
                elif key == "mcp_host":
                    if type(value) is not str or not value.strip():
                        raise ToolExecutionError("mcp_host must be a non-empty string")
                    raw_h = value.strip()
                    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw_h):
                        raise ToolExecutionError("mcp_host must not contain whitespace or control characters")
                    clean_h = raw_h[1:-1] if (raw_h.startswith("[") and raw_h.endswith("]")) else raw_h
                    is_loopback = clean_h.lower() == "localhost"
                    if not is_loopback:
                        try:
                            ip_obj = ipaddress.ip_address(clean_h)
                            is_loopback = bool(ip_obj.is_loopback)
                        except ValueError as exc:
                            raise ToolExecutionError(
                                f"mcp_host must be 'localhost' or a valid IPv4/IPv6 address, got {raw_h!r}",
                                code="invalid_argument",
                            ) from exc
                    if not is_loopback and not str(settings.mcp_token or "").strip():
                        raise ToolExecutionError(
                            "Non-loopback mcp_host requires an MCP access token (mcp_token) to be configured first.",
                            code="token_required",
                        )
                    validated[key] = clean_h
                elif key == "mcp_port":
                    if type(value) is not int or not (1024 <= value <= 65535):
                        raise ToolExecutionError("mcp_port must be an integer in [1024, 65535]")
                    validated[key] = value
            else:
                raise ToolExecutionError(
                    f"Setting {key!r} cannot be modified via update_settings. "
                    f"Allowed keys: {sorted(allowed_safe | allowed_mcp)}",
                    code="disallowed_setting",
                )
        prev_mcp = (
            bool(settings.mcp_enabled),
            str(settings.mcp_host or "127.0.0.1"),
            int(settings.mcp_port or 8765),
        )
        for key, value in validated.items():
            if not settings.set(key, value):
                raise ToolExecutionError(f"Failed to save setting {key}: {settings.last_error}")
        new_mcp = (
            bool(settings.mcp_enabled),
            str(settings.mcp_host or "127.0.0.1"),
            int(settings.mcp_port or 8765),
        )
        log.info(f"MCP: updated settings keys={sorted(validated)}")
        theme_keys = {"theme", "theme_color", "theme_adaptive_icons", "animations_enabled"}
        self._notify_gui("sync_settings", bool(theme_keys.intersection(validated)))
        if new_mcp != prev_mcp:
            self._notify_gui("schedule_mcp_reconfigure")
        return {"ok": True, "updated": validated, "settings": self.get_settings()}

    def export_settings_backup(self, path: str) -> Dict[str, Any]:
        out = os.path.abspath(os.path.expanduser(str(path)))
        count = settings.export_backup(out, APP_VERSION)
        log.info(f"MCP: exported settings backup ({count} keys) to {out}")
        return {"ok": True, "path": out, "exported_keys": count}

    def import_settings_backup(self, path: str) -> Dict[str, Any]:
        src = os.path.abspath(os.path.expanduser(str(path)))
        result = settings.import_backup(src)
        log.info(f"MCP: imported settings backup from {src}")
        self._notify_gui("sync_settings")
        return {"ok": True, **result}

    def reset_preferences(self, confirm: bool = False) -> Dict[str, Any]:
        if confirm is not True:
            raise ToolExecutionError("Pass confirm=true to reset preferences to defaults.", code="confirmation_required")
        changed = settings.reset_preferences()
        log.info(f"MCP: reset preferences ({len(changed)} changed)")
        self._notify_gui("sync_settings")
        return {"ok": True, "changed": changed, "preferences": settings.safe_snapshot()}

    def get_diagnostics(self) -> Dict[str, Any]:
        safe = settings.safe_snapshot()
        records = self._plugin_manager.records()
        plugin_states = Counter(r.state for r in records)
        log_exists = os.path.isfile(log.file_path)
        crash_path = os.path.join(os.path.dirname(log.file_path), "crash.log")
        crash_exists = os.path.isfile(crash_path)
        pyside_ver = None
        try:
            import PySide6
            pyside_ver = getattr(PySide6, "__version__", None)
        except Exception:
            pass
        return {
            "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "app_version": APP_VERSION,
            "packaged": bool(getattr(sys, "frozen", False)),
            "mode": "gui_embedded" if self.gui_bridge is not None else "headless",
            "os": " ".join(filter(None, (platform.system(), platform.release(), platform.machine()))),
            "python_version": platform.python_version(),
            "pyside6_version": pyside_ver,
            "native_engine_found": bool(find_native_engine_binary()),
            "preferences": safe,
            "settings_writable": os.access(os.path.dirname(settings.path), os.W_OK),
            "audit_log_bytes": os.path.getsize(log.file_path) if log_exists else 0,
            "crash_log_bytes": os.path.getsize(crash_path) if crash_exists else 0,
            "plugins": {
                "total": len(records),
                "loaded": plugin_states["loaded"],
                "disabled": plugin_states["disabled"],
                "error": plugin_states["error"],
                "unloaded": plugin_states["unloaded"],
            },
            "privacy_note": "Tokens, authorized/test targets, private plugin data and search history are excluded.",
        }

    def read_audit_log(self, limit: int = 100, level: str = "", search: str = "") -> Dict[str, Any]:
        limit = max(1, min(2000, int(limit)))
        lvl = str(level or "").strip().upper()
        if lvl == "WARN":
            lvl = "WARNING"
        needle = str(search or "").strip().casefold()
        lines: List[str] = []
        try:
            for handler in log._logger.handlers:
                try:
                    handler.flush()
                except Exception:
                    pass
            if os.path.isfile(log.file_path):
                with open(log.file_path, "r", encoding="utf-8", errors="replace") as fh:
                    lines = [ln.rstrip("\r\n") for ln in fh]
        except OSError:
            with log._lock:
                snapshot_entries = list(log.entries)
            lines = [f"{t} [{lv}] {m}" for t, lv, m in snapshot_entries]

        filtered = []
        for line in lines:
            if lvl:
                m = _AUDIT_LINE_LEVEL_RE.match(line)
                if not m or m.group(1) != lvl:
                    continue
            if needle and needle not in line.casefold():
                continue
            filtered.append(line)
        tail = filtered[-limit:]
        return {
            "log_file": log.file_path,
            "total_matched": len(filtered),
            "returned": len(tail),
            "entries": tail,
        }

    def export_audit_log(self, path: str) -> Dict[str, Any]:
        out = os.path.abspath(os.path.expanduser(str(path)))
        parent = os.path.dirname(out)
        if parent:
            os.makedirs(parent, exist_ok=True)
        count = log.export_text(out)
        return {"ok": True, "path": out, "lines": count}

    # =========================================================================
    # 8. Network Utilities & Updates
    # =========================================================================

    @staticmethod
    def _get_lan_ip() -> str:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"
        finally:
            s.close()

    @staticmethod
    def _get_public_ip(timeout: float = 5.0) -> Optional[str]:
        for url in ("https://api.ipify.org", "https://ifconfig.me/ip", "https://ip.3322.net"):
            try:
                req = Request(url, headers={"User-Agent": "curl/8.0"})
                with urlopen(req, timeout=timeout) as resp:
                    ip = resp.read().decode("utf-8", errors="replace").strip()
                    if 0 < len(ip) < 46:
                        return str(ipaddress.ip_address(ip))
            except Exception:
                continue
        return None

    @staticmethod
    def _is_admin() -> bool:
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return os.geteuid() == 0 if hasattr(os, "geteuid") else False

    def get_network_info(self, check_public_ip: bool = False) -> Dict[str, Any]:
        info: Dict[str, Any] = {
            "hostname": socket.gethostname(),
            "lan_ip": self._get_lan_ip(),
            "collab_default_port": COLLAB_PORT,
            "is_admin": self._is_admin(),
        }
        if check_public_ip:
            info["public_ip"] = self._get_public_ip()
        return info

    def setup_upnp_port_mapping(self, port: int = COLLAB_PORT) -> Dict[str, Any]:
        try:
            import miniupnpc
            u = miniupnpc.UPnP()
            u.discoverdelay = 2000
            if u.discover() < 1:
                return {"ok": False, "error": "No UPnP gateway found"}
            u.selectigd()
            external = u.externalipaddress()
            try:
                u.deleteportmapping(int(port), "TCP")
            except Exception:
                pass
            u.addportmapping(int(port), "TCP", u.lanaddr, int(port), "FlowBench Collab", "")
            log.info(f"MCP: UPnP port mapping added TCP {port} -> {external}")
            return {"ok": True, "port": int(port), "external_ip": external, "lan_ip": u.lanaddr}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def add_windows_firewall_rule(self, port: int = COLLAB_PORT) -> Dict[str, Any]:
        if sys.platform != "win32":
            return {"ok": False, "error": "Windows Firewall rules are only supported on Windows"}
        if not self._is_admin():
            return {"ok": False, "error": "Administrator privileges are required to modify Windows Firewall"}
        port = int(port)
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["netsh", "advfirewall", "firewall", "delete", "rule", "name=FlowBench Collab"],
            capture_output=True, creationflags=flags,
        )
        res = subprocess.run(
            ["netsh", "advfirewall", "firewall", "add", "rule", "name=FlowBench Collab",
             "dir=in", "action=allow", "protocol=TCP", f"localport={port}"],
            capture_output=True, text=True, creationflags=flags,
        )
        ok = res.returncode == 0
        if ok:
            log.info(f"MCP: added Windows Firewall rule for TCP port {port}")
        return {"ok": ok, "port": port, "stdout": res.stdout.strip(), "stderr": res.stderr.strip()}

    def check_for_updates(self) -> Dict[str, Any]:
        try:
            from app.services.updater import fetch_latest_release
        except ImportError:
            fetch_latest_release = None
        if fetch_latest_release is not None:
            try:
                result = fetch_latest_release()
                result["current_version"] = APP_VERSION
                return result
            except Exception as exc:
                raise ToolExecutionError(f"Update check failed: {exc}", code="update_check_failed") from exc
        # Stdlib fallback when requests/PySide6 is absent.
        req = Request(_RELEASES_API, headers={"Accept": "application/vnd.github+json", "User-Agent": "FlowBench"})
        try:
            with urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            tag = str(data.get("tag_name") or "")
            return {
                "ok": True,
                "current_version": APP_VERSION,
                "tag": tag,
                "url": data.get("html_url") or _LATEST_URL,
                "newer": _ver_tuple(tag) > _ver_tuple(APP_VERSION),
            }
        except Exception as exc:
            raise ToolExecutionError(f"Update check failed: {exc}", code="update_check_failed") from exc

    # =========================================================================
    # 9. Optional Live Desktop GUI Control (when embedded in MainWindow)
    # =========================================================================

    def _notify_gui(self, action: str, *args: Any) -> None:
        if self.gui_bridge is None:
            return
        fn = getattr(self.gui_bridge, action, None)
        if callable(fn):
            try:
                fn(*args)
            except Exception:
                pass

    def gui_get_state(self) -> Dict[str, Any]:
        if self.gui_bridge is None:
            return {"gui_available": False, "mode": "headless"}
        return {"gui_available": True, **self.gui_bridge.get_state()}

    def gui_navigate(self, page: str, bring_to_front: bool = False) -> Dict[str, Any]:
        if self.gui_bridge is None:
            raise ToolExecutionError("Desktop GUI is not attached (running in headless MCP mode).", code="gui_unavailable")
        return self.gui_bridge.navigate(page, bring_to_front=bring_to_front)

    def gui_set_monitor_source(self, source: Optional[str] = None, window_seconds: Optional[int] = None,
                               paused: Optional[bool] = None) -> Dict[str, Any]:
        if self.gui_bridge is None:
            raise ToolExecutionError("Desktop GUI is not attached (running in headless MCP mode).", code="gui_unavailable")
        return self.gui_bridge.set_monitor_source(source=source, window_seconds=window_seconds, paused=paused)

    # =========================================================================
    # Summary Snapshot (for flowbench://status resource)
    # =========================================================================

    def overall_status(self) -> Dict[str, Any]:
        return {
            "compliance": self.get_compliance_status(),
            "engine": self.get_engine_info(),
            "stress": {
                "running": self._stress.running,
                "run_id": self._stress.current_run_id,
                "has_latest_report": self._stress.latest_report() is not None,
            },
            "collab_host": {
                "active": self._collab_host.active,
                "mode": self._collab_host.status()["mode"],
                "node_count": self._collab_host.status()["node_count"],
            },
            "collab_node": {
                "connected": self._collab_node.connected,
                "mode": self._collab_node.status()["mode"],
            },
            "server_agents_connection": self.get_agent_connection(),
            "local_hub": self._local_hub.status(include_token=False),
            "plugins_count": len(self._plugin_manager.records()),
            "gui_available": self.gui_bridge is not None,
        }
