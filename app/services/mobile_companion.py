"""LAN / Tailscale Mobile Companion HTTP server for FlowBench Android.

Design principles:
- Direct LAN / virtual-LAN (Tailscale, ZeroTier, WireGuard) only; no built-in
  tunneling or NAT traversal.
- Short-lived pairing code embedded in a QR code; exchanges for a per-device
  Bearer token whose SHA-256 hash is stored in ``settings.mobile_paired_devices``.
- Enforces FlowBench's compliance model: Android can monitor and control tests
  configured & authorized on the desktop PC, never bypass target authorization.
- Thread-safe Qt bridge so all GUI reads/writes run on the Qt main thread, while
  also supporting headless/mock bridges for automated testing.
"""
from __future__ import annotations

import ctypes
import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import platform
import secrets
import socket
import socketserver
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlsplit

import psutil

from app.services import agent_limits
from app.services.auth import build_http_url, is_authorized, normalize_host
from app.services.logger import log
from app.services.network import get_lan_ip, is_admin
from app.services.remote_monitor import remote_monitor
from app.services.settings import settings
from app.services.updater import APP_VERSION

DEFAULT_MOBILE_PORT = 18765
PAIR_TTL_SECONDS = 300
MAX_BODY_BYTES = 256 * 1024
HIGH_RATE = 500
_PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
_VIRTUAL_HINTS = (
    "vethernet", "wsl", "docker", "hyper-v", "vmware", "virtualbox",
    "vbox", "loopback", "default switch", "host-only",
)
_VPN_HINTS = ("zerotier", "wireguard", "wg", "openvpn", "hamachi", "tun", "tap", "vpn", "clash", "mihomo")


class CompanionAPIError(Exception):
    """Structured API error returned as JSON to the Android companion app."""

    def __init__(self, status: int, code: str, message: str, extra: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.status = int(status)
        self.code = str(code)
        self.message = str(message)
        self.extra = dict(extra or {})


def _hash_token(token: str) -> str:
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def _normalize_pair_code(raw: str) -> str:
    return "".join(ch for ch in str(raw or "").upper() if ch.isalnum())


def _generate_pair_code() -> str:
    chars = "".join(secrets.choice(_PAIR_ALPHABET) for _ in range(8))
    return f"{chars[:4]}-{chars[4:]}"


def _classify_interface(iface: str, ip_obj: ipaddress.IPv4Address) -> Tuple[str, int]:
    """Return ``(kind, priority)`` where smaller priority sorts first."""
    low = str(iface or "").lower()
    if "tailscale" in low or ip_obj in _TAILSCALE_NET:
        return "tailscale", 10
    if any(h in low for h in _VIRTUAL_HINTS):
        return "virtual", 90
    if any(h in low for h in _VPN_HINTS):
        return "vpn", 25
    if ip_obj.is_private:
        if "wi-fi" in low or "wlan" in low or "wireless" in low or "ethernet" in low or "以太网" in low:
            return "lan", 5
        return "lan", 15
    return "other", 50


def list_companion_addresses() -> List[Dict[str, Any]]:
    """Enumerate active IPv4 addresses suitable for LAN / Tailscale pairing."""
    results: List[Tuple[int, Dict[str, Any]]] = []
    seen = set()
    try:
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()
    except Exception:
        addrs, stats = {}, {}

    for iface, addr_list in addrs.items():
        st = stats.get(iface)
        if st is not None and not st.isup:
            continue
        for item in addr_list:
            if getattr(item, "family", None) != socket.AF_INET:
                continue
            raw_ip = str(getattr(item, "address", "") or "").strip()
            if not raw_ip or raw_ip in seen:
                continue
            try:
                ip_obj = ipaddress.ip_address(raw_ip)
            except ValueError:
                continue
            if not isinstance(ip_obj, ipaddress.IPv4Address):
                continue
            if ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_unspecified or ip_obj.is_multicast:
                continue
            seen.add(raw_ip)
            kind, prio = _classify_interface(iface, ip_obj)
            results.append((prio, {
                "ip": raw_ip,
                "iface": iface,
                "kind": kind,
                "label": iface[:24],
            }))

    results.sort(key=lambda pair: (pair[0], pair[1]["ip"]))
    ordered = [item for _, item in results]
    if not ordered:
        fallback = get_lan_ip()
        if fallback and fallback != "127.0.0.1":
            ordered.append({"ip": fallback, "iface": "LAN", "kind": "lan", "label": "LAN"})
    return ordered


def add_companion_firewall_rule(port: int = DEFAULT_MOBILE_PORT) -> Tuple[bool, str]:
    """Allow inbound TCP traffic on ``port`` in Windows Defender Firewall."""
    if sys.platform != "win32":
        return True, "non-windows"
    port = int(port)
    rule_name = "FlowBench Mobile Companion"
    flags = 0x08000000  # CREATE_NO_WINDOW
    try:
        if is_admin():
            subprocess.run(
                ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={rule_name}"],
                capture_output=True, creationflags=flags,
            )
            r = subprocess.run(
                [
                    "netsh", "advfirewall", "firewall", "add", "rule",
                    f"name={rule_name}", "dir=in", "action=allow",
                    "protocol=TCP", f"localport={port}",
                ],
                capture_output=True, text=True, creationflags=flags,
            )
            return r.returncode == 0, (r.stdout or r.stderr or "").strip()
        # Trigger a single UAC prompt via ShellExecuteW so normal users can open the port.
        cmd = (
            f'/c netsh advfirewall firewall delete rule name="{rule_name}" >nul 2>&1 & '
            f'netsh advfirewall firewall add rule name="{rule_name}" dir=in action=allow '
            f'protocol=TCP localport={port}'
        )
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", cmd, None, 0)
        return rc > 32, "uac_launched" if rc > 32 else f"ShellExecuteW={rc}"
    except Exception as exc:
        return False, str(exc)


def _schedule_os_shutdown(delay_seconds: int = 10) -> None:
    """Schedule an OS power-off asynchronously so the HTTP response finishes first."""
    delay = max(0, min(60, int(delay_seconds)))
    if sys.platform == "win32":
        flags = 0x08000000  # CREATE_NO_WINDOW
        subprocess.Popen(
            ["shutdown", "/s", "/t", str(delay), "/c", "FlowBench Mobile Companion"],
            creationflags=flags,
        )
    else:
        when = "now" if delay == 0 else "+1"
        subprocess.Popen(["shutdown", "-h", when])


def _cancel_os_shutdown() -> None:
    """Abort a pending OS shutdown if supported by the platform."""
    if sys.platform == "win32":
        flags = 0x08000000  # CREATE_NO_WINDOW
        subprocess.Popen(["shutdown", "/a"], creationflags=flags)
    else:
        subprocess.Popen(["shutdown", "-c"])


class DesktopCompanionBridge:
    """Reads desktop state and dispatches control actions safely on the Qt GUI thread."""

    def __init__(self, main_window: Any):
        from PySide6.QtCore import QObject, Qt, Signal

        class _Invoker(QObject):
            invoke = Signal(object)

            def __init__(self, parent=None):
                super().__init__(parent)
                self.invoke.connect(self._run, Qt.ConnectionType.QueuedConnection)

            def _run(self, task):
                fn, done, box = task
                try:
                    box["value"] = fn()
                except Exception as exc:
                    box["error"] = exc
                finally:
                    done.set()

        self._win = main_window
        self._invoker = _Invoker(main_window)
        self._main_thread = threading.current_thread()

    def _is_gui_alive(self) -> bool:
        try:
            import shiboken6
            return bool(shiboken6.isValid(self._win) and shiboken6.isValid(self._invoker))
        except Exception:
            return self._win is not None and self._invoker is not None

    def call_gui(self, fn: Callable[[], Any], timeout: float = 8.0) -> Any:
        if not self._is_gui_alive():
            raise CompanionAPIError(503, "gui_unavailable", "Desktop window is not available")
        if threading.current_thread() is self._main_thread:
            return fn()
        done = threading.Event()
        box: Dict[str, Any] = {}
        try:
            self._invoker.invoke.emit((fn, done, box))
        except RuntimeError as exc:
            raise CompanionAPIError(503, "gui_unavailable", "Desktop window is not available") from exc
        if not done.wait(timeout=timeout):
            raise CompanionAPIError(504, "gui_timeout", "Desktop GUI thread timed out")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    @staticmethod
    def _fallback_system_sample() -> Dict[str, Any]:
        vm = psutil.virtual_memory()
        try:
            proc_count = len(psutil.pids())
        except Exception:
            proc_count = -1
        return {
            "timestamp": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "cpu_percent": float(psutil.cpu_percent(None)),
            "memory_percent": float(vm.percent),
            "memory_used_gb": round(vm.used / 1024 ** 3, 2),
            "memory_total_gb": round(vm.total / 1024 ** 3, 2),
            "download_kbs": 0.0,
            "upload_kbs": 0.0,
            "tcp_connections": -1,
            "process_count": proc_count,
        }

    def _mcp_stress_runner(self):
        mgr = getattr(self._win, "_mcp_manager", None)
        ctrl = getattr(mgr, "_controller", None) if mgr is not None else None
        return getattr(ctrl, "_stress", None) if ctrl is not None else None

    def get_status(self, paired_count: int = 0) -> Dict[str, Any]:
        remote_monitor.touch_companion(20.0)

        def _read() -> Dict[str, Any]:
            from app.services.collab import collab_client, collab_server
            from app.services.stress import engine as gui_engine
            from app.ui.agent_view import agent_os

            win = self._win
            current = win.stackedWidget.currentWidget() if hasattr(win, "stackedWidget") else None
            active_page = current.objectName() if current is not None else ""

            # Local system sample (reuses MonitorView's continuous ring buffer)
            mon_samples = list(getattr(win.monitor, "_samples", []))
            sys_sample = dict(mon_samples[-1]) if mon_samples else self._fallback_system_sample()

            # Stress plan preview (from desktop StressView form)
            sv = win.stress
            raw_lines = [ln.strip() for ln in sv.targetEdit.toPlainText().splitlines() if ln.strip()]
            plan_targets: List[str] = []
            seen_t = set()
            for ln in raw_lines:
                h = normalize_host(ln)
                if h and h not in seen_t:
                    seen_t.add(h)
                    plan_targets.append(h)
            auth_count = sum(1 for h in plan_targets if is_authorized(h))
            plan = {
                "targets": plan_targets,
                "protocol": sv.protoCombo.currentText(),
                "port": int(sv.portSpin.value()),
                "threads": int(sv.threadSpin.value()),
                "rate": int(sv.rateSpin.value()),
                "duration_seconds": int(sv.get_duration_seconds()),
                "authorized_count": auth_count,
                "total_count": len(plan_targets),
                "all_authorized": bool(plan_targets) and auth_count == len(plan_targets),
            }

            # Local stress live state (including embedded MCP stress tests)
            mcp_stress = self._mcp_stress_runner()
            mcp_running = bool(mcp_stress is not None and getattr(mcp_stress, "running", False))
            any_running = bool(gui_engine.running or mcp_running)
            snap = getattr(sv, "_last_snapshot", None)
            if snap is None and mcp_running and hasattr(mcp_stress, "latest_snapshot"):
                snap = mcp_stress.latest_snapshot()
            last_report = getattr(sv, "_last_report", None)
            pending_start = getattr(sv, "_startup_configs", None) is not None
            if pending_start:
                stress_state = "starting"
            elif any_running:
                if gui_engine.running and gui_engine.paused:
                    stress_state = "paused"
                elif not sv.stopBtn.isEnabled():
                    stress_state = "stopping"
                else:
                    stress_state = "running"
            elif last_report is not None:
                stress_state = "completed"
            else:
                stress_state = "idle"

            if snap and any_running:
                targets_live = [
                    {
                        "host": str(t.get("host", "")),
                        "total": int(t.get("total", 0)),
                        "success": int(t.get("success", 0)),
                        "fail": int(t.get("fail", 0)),
                        "qps": round(float(t.get("qps", 0.0)), 2),
                        "avg_ms": round(float(t.get("avg", 0.0)), 2),
                        "bytes_tx": int(t.get("tx", 0)),
                    }
                    for t in (snap.get("targets") or [])
                ]
                stress_info = {
                    "state": stress_state,
                    "running": True,
                    "paused": bool((gui_engine.running and gui_engine.paused) or snap.get("paused")),
                    "progress": max(0.0, min(1.0, float(snap.get("progress", 0.0)))),
                    "elapsed_seconds": round(float(snap.get("elapsed", 0.0)), 1),
                    "duration_seconds": round(float(snap.get("duration", plan["duration_seconds"])), 1),
                    "total": int(snap.get("total", 0)),
                    "success": int(snap.get("success", 0)),
                    "fail": int(snap.get("fail", 0)),
                    "qps": round(float(snap.get("qps", 0.0)), 2),
                    "avg_ms": round(float(snap.get("avg", 0.0)), 2),
                    "active_threads": int(snap.get("active", 0)),
                    "bytes_tx": int(snap.get("tx", 0)),
                    "last_error": str(snap.get("last_error") or ""),
                    "targets": targets_live,
                    "plan": plan,
                    "last_report": last_report,
                }
            elif last_report is not None and not any_running:
                stress_info = {
                    "state": stress_state,
                    "running": False,
                    "paused": False,
                    "progress": 1.0 if stress_state == "completed" else 0.0,
                    "elapsed_seconds": round(float(last_report.get("duration", 0.0)), 1),
                    "duration_seconds": round(float(last_report.get("duration", 0.0)), 1),
                    "total": int(last_report.get("total", 0)),
                    "success": int(last_report.get("success", 0)),
                    "fail": int(last_report.get("fail", 0)),
                    "qps": 0.0,
                    "avg_ms": round(float(last_report.get("avg", 0.0)), 2),
                    "active_threads": 0,
                    "bytes_tx": int(last_report.get("bytes_tx", 0)),
                    "last_error": "",
                    "targets": [
                        {
                            "host": str(t.get("target", "")),
                            "total": int(t.get("total", 0)),
                            "success": int(t.get("success", 0)),
                            "fail": int(t.get("fail", 0)),
                            "qps": 0.0,
                            "avg_ms": round(float(t.get("avg", 0.0)), 2),
                            "bytes_tx": int(t.get("bytes_tx", 0)),
                        }
                        for t in (last_report.get("targets") or [])
                    ],
                    "plan": plan,
                    "last_report": last_report,
                }
            else:
                stress_info = {
                    "state": stress_state,
                    "running": bool(gui_engine.running),
                    "paused": bool(gui_engine.paused),
                    "progress": 0.0,
                    "elapsed_seconds": 0.0,
                    "duration_seconds": float(plan["duration_seconds"]),
                    "total": 0,
                    "success": 0,
                    "fail": 0,
                    "qps": 0.0,
                    "avg_ms": 0.0,
                    "active_threads": 0,
                    "bytes_tx": 0,
                    "last_error": "",
                    "targets": [],
                    "plan": plan,
                    "last_report": last_report,
                }

            # Server Agents
            av = win.agentView
            configured = bool(av.hubEdit.text().strip() and av.tokenEdit.text().strip())
            agent_items = []
            online_count = 0
            running_count = 0
            paused_count = 0
            total_qps = 0.0
            total_req = 0
            total_ok = 0
            total_fail = 0
            total_tx = 0
            total_active = 0
            weighted_avg_sum = 0.0
            weighted_avg_req = 0
            positive_avgs: List[float] = []
            active_progresses: List[float] = []
            finished_progresses: List[float] = []
            total_upload_kbs = 0.0
            total_download_kbs = 0.0
            for agent in list(getattr(av, "_agents", []) or []):
                aid = str(agent.get("agent_id") or "")
                if not aid:
                    continue
                online = bool(agent.get("online"))
                if online:
                    online_count += 1
                meta = agent.get("metadata") if isinstance(agent.get("metadata"), dict) else {}
                ev = agent.get("last_event") if isinstance(agent.get("last_event"), dict) else {}
                limits = agent_limits.reported_limits(agent)
                job_state = str(ev.get("state") or ("idle" if online else "offline"))
                if job_state in ("running", "starting", "paused"):
                    running_count += 1
                if job_state == "paused":
                    paused_count += 1
                tx = int(ev.get("tx", ev.get("bytes_tx", 0)) or 0)
                qps = float(ev.get("qps", 0.0) or 0.0)
                req = int(ev.get("total", 0) or 0)
                ok_c = int(ev.get("success", 0) or 0)
                fail_c = int(ev.get("fail", 0) or 0)
                avg_val = float(ev.get("avg", 0.0) or 0.0)
                active_val = int(ev.get("active", 0) or 0)
                prog_val = max(0.0, min(1.0, float(ev.get("progress", 1.0 if job_state == "completed" else 0.0) or 0.0)))

                total_qps += qps
                total_req += req
                total_ok += ok_c
                total_fail += fail_c
                total_tx += tx
                total_active += active_val
                if req > 0 and avg_val > 0.0:
                    weighted_avg_sum += avg_val * req
                    weighted_avg_req += req
                elif avg_val > 0.0:
                    positive_avgs.append(avg_val)
                if job_state in ("running", "starting", "paused"):
                    active_progresses.append(prog_val)
                elif job_state == "completed" or req > 0:
                    finished_progresses.append(prog_val)

                rm_info = remote_monitor.agent(aid) or {}
                rm_samples = remote_monitor.samples(aid)
                latest_metrics = dict(rm_samples[-1]) if rm_samples else None
                if online and latest_metrics:
                    total_upload_kbs += max(0.0, float(latest_metrics.get("upload_kbs", 0.0) or 0.0))
                    total_download_kbs += max(0.0, float(latest_metrics.get("download_kbs", 0.0) or 0.0))

                agent_items.append({
                    "agent_id": aid,
                    "name": str(agent.get("name") or aid),
                    "os": agent_os(agent),
                    "hostname": str(meta.get("hostname") or ""),
                    "platform": str(meta.get("platform") or ""),
                    "online": online,
                    "clock_skew": agent.get("clock_skew"),
                    "limits": limits,
                    "job": {
                        "state": job_state,
                        "job_id": str(ev.get("job_id") or ""),
                        "target": str(ev.get("target") or ""),
                        "protocol": str(ev.get("protocol") or ""),
                        "progress": prog_val,
                        "elapsed_seconds": round(float(ev.get("elapsed", ev.get("duration", 0.0)) or 0.0), 1),
                        "duration_seconds": round(float(ev.get("duration", 0.0) or 0.0), 1),
                        "total": req,
                        "success": ok_c,
                        "fail": fail_c,
                        "qps": round(qps, 2),
                        "avg_ms": round(avg_val, 2),
                        "active": active_val,
                        "bytes_tx": tx,
                        "error": str(ev.get("error") or ev.get("last_error") or ""),
                    },
                    "metrics_status": str(rm_info.get("status") or "waiting"),
                    "metrics": latest_metrics,
                })

            if weighted_avg_req > 0:
                agg_avg_ms = weighted_avg_sum / weighted_avg_req
            elif positive_avgs:
                agg_avg_ms = sum(positive_avgs) / len(positive_avgs)
            else:
                agg_avg_ms = 0.0

            if active_progresses:
                agg_progress = sum(active_progresses) / len(active_progresses)
            elif finished_progresses:
                agg_progress = sum(finished_progresses) / len(finished_progresses)
            else:
                agg_progress = 0.0

            agents_info = {
                "configured": configured,
                "connection": "unconfigured" if not configured else str(remote_monitor.connection or "unknown"),
                "connection_error": str(remote_monitor.connection_error or ""),
                "online_count": online_count,
                "running_count": running_count,
                "paused_count": paused_count,
                "total_qps": round(total_qps, 2),
                "total_requests": total_req,
                "total_success": total_ok,
                "total_fail": total_fail,
                "total_tx": total_tx,
                "total_active": total_active,
                "avg_ms": round(agg_avg_ms, 2),
                "progress": round(max(0.0, min(1.0, agg_progress)), 4),
                "total_upload_kbs": round(total_upload_kbs, 2),
                "total_download_kbs": round(total_download_kbs, 2),
                "items": agent_items,
            }

            # Collab status
            cv = win.collab
            host_code = str(getattr(collab_server, "_code", "") or "")
            host_active = bool(getattr(collab_server, "active", False) or host_code)
            node_active = bool(getattr(collab_client, "connected", False))
            role = "host" if host_active else ("node" if node_active else "idle")
            if host_active:
                collab_mode = "relay" if bool(getattr(collab_server, "relay_mode", False)) else "direct"
            elif node_active:
                collab_mode = "relay" if bool(getattr(collab_client, "_relay_mode", False)) else "direct"
            else:
                collab_mode = "relay" if cv._is_relay_mode() else "direct"

            invite_code = host_code if host_active else (
                str(getattr(collab_client, "_relay_code", "") or "") if node_active else ""
            )
            invite_remaining = int(collab_server.invite_remaining_seconds()) if host_active else -1
            max_nodes = int(getattr(collab_server, "_max_nodes", 0) or (
                cv.maxNodesSpin.value() if hasattr(cv, "maxNodesSpin") else 0
            ))
            relay_connected = (
                bool(getattr(collab_server, "_relay_connected", False)) if host_active
                else (bool(getattr(collab_client, "_relay_connected", False)) if node_active else False)
            )
            lan_address = str(getattr(cv, "_lan_addr", "") or "") if (host_active and collab_mode == "direct") else ""
            relay_addr = str(collab_server.relay_addr_display() or "") if collab_mode == "relay" else ""
            local_node_name = ""
            if node_active:
                local_node_name = str(
                    getattr(collab_client, "_relay_name", "")
                    or (cv.nameEdit.text().strip() if hasattr(cv, "nameEdit") else "")
                    or socket.gethostname()
                )

            collab_nodes: List[Dict[str, Any]] = []
            c_total = 0
            c_success = 0
            c_fail = 0
            c_qps = 0.0
            c_tx = 0
            if host_active:
                for n_name, n_stats in (collab_server.get_nodes() or []):
                    if isinstance(n_stats, dict) and n_stats:
                        n_total = int(n_stats.get("total", 0) or 0)
                        n_ok = int(n_stats.get("success", 0) or 0)
                        n_fail = int(n_stats.get("fail", 0) or 0)
                        n_qps = float(n_stats.get("qps", 0.0) or 0.0)
                        n_tx = int(n_stats.get("tx", n_stats.get("bytes_tx", 0)) or 0)
                        n_state = str(n_stats.get("state") or "running")
                        c_total += n_total
                        c_success += n_ok
                        c_fail += n_fail
                        c_qps += n_qps
                        c_tx += n_tx
                        collab_nodes.append({
                            "name": str(n_name),
                            "state": n_state,
                            "total": n_total,
                            "success": n_ok,
                            "fail": n_fail,
                            "qps": round(n_qps, 2),
                            "bytes_tx": n_tx,
                        })
                    else:
                        collab_nodes.append({
                            "name": str(n_name),
                            "state": "waiting",
                            "total": 0,
                            "success": 0,
                            "fail": 0,
                            "qps": 0.0,
                            "bytes_tx": 0,
                        })
            elif node_active:
                ls = dict(getattr(cv, "_local_stats", {}) or {})
                c_total = int(ls.get("total", 0) or 0)
                c_success = int(ls.get("success", 0) or 0)
                c_fail = int(ls.get("fail", 0) or 0)
                c_qps = float(ls.get("qps", 0.0) or 0.0)
                c_tx = int(ls.get("tx", ls.get("bytes_tx", 0)) or 0)
                collab_nodes.append({
                    "name": local_node_name or socket.gethostname(),
                    "state": str(ls.get("state") or "idle"),
                    "total": c_total,
                    "success": c_success,
                    "fail": c_fail,
                    "qps": round(c_qps, 2),
                    "bytes_tx": c_tx,
                })

            collab_logs = [str(line) for line in list(getattr(cv, "_log_lines", []) or [])[-30:]]
            collab_info = {
                "role": role,
                "active": host_active or node_active,
                "mode": collab_mode,
                "invite_code": invite_code,
                "invite_remaining_seconds": invite_remaining,
                "max_nodes": max_nodes,
                "relay_connected": relay_connected,
                "relay_addr": relay_addr,
                "lan_address": lan_address,
                "node_name": local_node_name,
                "node_count": len(collab_nodes),
                "total": c_total,
                "success": c_success,
                "fail": c_fail,
                "qps": round(c_qps, 2),
                "bytes_tx": c_tx,
                "nodes": collab_nodes,
                "logs": collab_logs,
            }

            return {
                "ok": True,
                "server_time": round(time.time(), 3),
                "pc": {
                    "hostname": socket.gethostname(),
                    "platform": platform.platform(),
                    "app_version": str(APP_VERSION),
                    "active_page": active_page,
                    "allow_control": bool(settings.mobile_allow_control),
                    "allow_power": bool(settings.mobile_allow_power),
                    "engine_mode": str(settings.engine or "auto"),
                    "paired_devices_count": int(paired_count),
                },
                "system": sys_sample,
                "stress": stress_info,
                "agents": agents_info,
                "collab": collab_info,
            }

        return self.call_gui(_read)

    def get_monitor(self, source: str = "", window: int = 60) -> Dict[str, Any]:
        remote_monitor.touch_companion(20.0)
        win_pts = max(10, min(900, int(window or 60)))
        src = str(source or "").strip()

        def _read() -> Dict[str, Any]:
            win = self._win
            hostname = socket.gethostname()
            sources = [{"id": "", "name": hostname, "kind": "pc", "online": True}]
            for item in remote_monitor.agents():
                sources.append({
                    "id": item["agent_id"],
                    "name": item["name"],
                    "kind": "agent",
                    "online": bool(item["online"]),
                })

            if not src:
                samples = list(getattr(win.monitor, "_samples", []))[-win_pts:]
                if not samples:
                    samples = [self._fallback_system_sample()]
                return {
                    "ok": True,
                    "source": "",
                    "source_name": hostname,
                    "status": "ok",
                    "error": "",
                    "window": win_pts,
                    "sources": sources,
                    "latest": samples[-1] if samples else None,
                    "samples": samples,
                }

            info = remote_monitor.agent(src)
            if info is None:
                raise CompanionAPIError(404, "unknown_source", f"Unknown monitor source: {src}")
            samples = remote_monitor.samples(src)[-win_pts:]
            return {
                "ok": True,
                "source": src,
                "source_name": str(info.get("name") or src),
                "status": str(info.get("status") or "waiting"),
                "error": str(info.get("error") or ""),
                "window": win_pts,
                "sources": sources,
                "latest": samples[-1] if samples else None,
                "samples": samples,
            }

        return self.call_gui(_read)

    def start_stress(self, confirm_high_rate: bool = False) -> Dict[str, Any]:
        def _start() -> Dict[str, Any]:
            from app.services.stress import engine as gui_engine
            from app.ui.i18n import L

            sv = self._win.stress
            mcp_stress = self._mcp_stress_runner()
            mcp_running = bool(mcp_stress is not None and getattr(mcp_stress, "running", False))
            if gui_engine.running or mcp_running or getattr(sv, "_startup_configs", None) is not None:
                raise CompanionAPIError(409, "already_running", "A local stress test is already running")

            raw_lines = [ln.strip() for ln in sv.targetEdit.toPlainText().splitlines() if ln.strip()]
            if not raw_lines:
                raise CompanionAPIError(400, "no_targets", "Configure at least one target on the desktop Stress Test page first")

            targets: List[Tuple[str, str]] = []
            seen = set()
            for ln in raw_lines:
                host = normalize_host(ln)
                if not host:
                    raise CompanionAPIError(400, "invalid_target", f"Invalid target on desktop form: {ln}")
                if host not in seen:
                    seen.add(host)
                    targets.append((ln, host))

            unauthorized = [h for _, h in targets if not is_authorized(h)]
            if unauthorized:
                raise CompanionAPIError(
                    403,
                    "target_not_authorized",
                    f"Authorize target(s) on desktop first: {', '.join(unauthorized)}",
                    extra={"unauthorized_targets": unauthorized},
                )

            proto = sv.protoCombo.currentText()
            port = int(sv.portSpin.value())
            threads = int(sv.threadSpin.value())
            rate = int(sv.rateSpin.value())
            dur = int(sv.get_duration_seconds())

            if rate > HIGH_RATE and not confirm_high_rate:
                raise CompanionAPIError(
                    409,
                    "high_rate_confirmation_required",
                    f"Rate {rate} QPS exceeds {HIGH_RATE} QPS; confirm before starting",
                    extra={"rate": rate, "targets": [h for _, h in targets]},
                )

            headers_raw = sv.headersEdit.toPlainText().strip()
            headers: Dict[str, Any] = {}
            if headers_raw and proto in ("HTTP", "HTTPS"):
                try:
                    parsed = json.loads(headers_raw)
                    if not isinstance(parsed, dict):
                        raise ValueError("headers must be a JSON object")
                    headers = parsed
                except Exception as exc:
                    raise CompanionAPIError(400, "invalid_headers", f"Invalid desktop headers JSON: {exc}") from exc

            n = len(targets)
            configs = []
            for raw, host in targets:
                cfg = {
                    "target": host,
                    "port": port,
                    "protocol": proto,
                    "url": build_http_url(raw, host, port, proto) if proto in ("HTTP", "HTTPS") else "",
                    "threads": threads,
                    "duration": dur,
                    "rate": rate,
                    "packet_size": int(settings.default_packet_size),
                    "timeout": int(settings.default_timeout_ms),
                    "headers": headers,
                }
                configs.append(cfg)

            sv._save_form()
            sv._num_targets = n
            sv._previous_report = sv._last_report
            sv._previous_report_text = sv.reportLabel.text()
            sv._last_report = None
            sv.copyReportBtn.setEnabled(False)
            sv.exportReportBtn.setEnabled(False)
            sv.reportLabel.setText(L("测试进行中...", "Test in progress..."))
            sv.startBtn.setEnabled(False)
            sv.pauseBtn.setEnabled(False)
            sv.pauseBtn.setText(L("暂停", "Pause"))
            sv.stopBtn.setEnabled(True)
            sv.statusLabel.setText(L("启动中...", "Starting..."))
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

            if not gui_engine.start(configs):
                sv.startBtn.setEnabled(True)
                sv.pauseBtn.setEnabled(False)
                sv.pauseBtn.setText(L("暂停", "Pause"))
                sv.stopBtn.setEnabled(False)
                sv.statusLabel.setText(L("就绪", "Ready"))
                sv._restore_report_after_cancelled_start()
                raise CompanionAPIError(500, "start_failed", "Failed to start local stress engine")

            sv._previous_report = None
            sv._previous_report_text = ""
            log.info(f"[Mobile] Started local stress test: targets={[h for _, h in targets]} proto={proto} rate={rate}")
            return {"ok": True, "state": "starting", "targets": [h for _, h in targets]}

        return self.call_gui(_start)

    def pause_stress(self) -> Dict[str, Any]:
        def _pause() -> Dict[str, Any]:
            from app.services.stress import engine as gui_engine

            if not gui_engine.running:
                raise CompanionAPIError(409, "not_running", "No local stress test is currently running")
            if gui_engine.paused:
                return {"ok": True, "state": "paused", "paused": True}
            if not gui_engine.pause():
                raise CompanionAPIError(500, "pause_failed", "Could not pause the current stress test")
            log.info("[Mobile] Paused local stress test")
            return {"ok": True, "state": "paused", "paused": True}

        return self.call_gui(_pause)

    def resume_stress(self) -> Dict[str, Any]:
        def _resume() -> Dict[str, Any]:
            from app.services.stress import engine as gui_engine

            if not gui_engine.running:
                raise CompanionAPIError(409, "not_running", "No local stress test is currently running")
            if not gui_engine.paused:
                return {"ok": True, "state": "running", "paused": False}
            if not gui_engine.resume():
                raise CompanionAPIError(500, "resume_failed", "Could not resume the current stress test")
            log.info("[Mobile] Resumed local stress test")
            return {"ok": True, "state": "running", "paused": False}

        return self.call_gui(_resume)

    def stop_stress(self) -> Dict[str, Any]:
        def _stop() -> Dict[str, Any]:
            from app.services.stress import engine as gui_engine

            sv = self._win.stress
            pending = getattr(sv, "_startup_configs", None) is not None
            mcp_stress = self._mcp_stress_runner()
            mcp_running = bool(mcp_stress is not None and getattr(mcp_stress, "running", False))
            if not gui_engine.running and not pending and not mcp_running:
                return {"ok": True, "state": "idle", "stopped": False}
            sv._stop()
            log.info("[Mobile] Stopped local stress test")
            return {"ok": True, "state": "stopping", "stopped": True}

        return self.call_gui(_stop)

    def _get_agent_client_and_list(self) -> Tuple[Any, List[Dict[str, Any]]]:
        def _read():
            av = self._win.agentView
            try:
                client = av._client()
            except Exception as exc:
                raise CompanionAPIError(400, "agents_unconfigured", str(exc)) from exc
            return client, list(getattr(av, "_agents", []) or [])

        return self.call_gui(_read)

    def refresh_agents(self) -> Dict[str, Any]:
        remote_monitor.touch_companion(20.0)
        client, _ = self._get_agent_client_and_list()
        try:
            agents = client.list_agents()
        except Exception as exc:
            self.call_gui(lambda: remote_monitor.set_connection("error", str(exc)))
            raise CompanionAPIError(502, "agent_channel_error", str(exc)) from exc

        def _apply():
            remote_monitor.set_connection("ok")
            self._win.agentView._apply_agents(agents)
            return len(self._win.agentView._agents)

        count = self.call_gui(_apply)
        return {"ok": True, "count": count}

    def start_agents(self, agent_ids: List[str], confirm_high_rate: bool = False,
                     fit_to_limits: bool = True) -> Dict[str, Any]:
        ids = [str(x).strip() for x in (agent_ids or []) if str(x).strip()]
        if not ids:
            raise CompanionAPIError(400, "no_agents_selected", "Select at least one server agent")

        def _prepare():
            av = self._win.agentView
            sv = self._win.stress
            try:
                client = av._client()
            except Exception as exc:
                raise CompanionAPIError(400, "agents_unconfigured", str(exc)) from exc

            raw_lines = [ln.strip() for ln in sv.targetEdit.toPlainText().splitlines() if ln.strip()]
            if not raw_lines:
                raise CompanionAPIError(400, "no_targets", "Configure a target on the desktop Stress Test page first")
            first_raw = raw_lines[0]
            host = normalize_host(first_raw)
            if not host:
                raise CompanionAPIError(400, "invalid_target", f"Invalid target on desktop form: {first_raw}")
            if not is_authorized(host):
                raise CompanionAPIError(
                    403,
                    "target_not_authorized",
                    f"Target {host} is not authorized on desktop; authorize it on PC first",
                    extra={"unauthorized_targets": [host]},
                )

            proto = sv.protoCombo.currentText().upper()
            port = int(sv.portSpin.value())
            rate = int(sv.rateSpin.value())
            headers_raw = sv.headersEdit.toPlainText().strip()
            headers = {}
            if headers_raw and proto in ("HTTP", "HTTPS"):
                try:
                    parsed = json.loads(headers_raw)
                    if not isinstance(parsed, dict):
                        raise ValueError("headers must be a JSON object")
                    headers = parsed
                except Exception as exc:
                    raise CompanionAPIError(400, "invalid_headers", str(exc)) from exc

            job = {
                "target": host,
                "port": port,
                "protocol": proto,
                "url": build_http_url(first_raw, host, port, proto) if proto in ("HTTP", "HTTPS") else "",
                "threads": int(sv.threadSpin.value()),
                "duration": int(sv.get_duration_seconds()),
                "rate": rate,
                "packet_size": int(settings.default_packet_size),
                "timeout": int(settings.default_timeout_ms),
                "headers": headers,
            }

            known = {str(a.get("agent_id") or ""): a for a in (getattr(av, "_agents", []) or [])}
            jobs: Dict[str, Dict[str, Any]] = {}
            skipped: List[Dict[str, Any]] = []
            for aid in ids:
                agent = known.get(aid) or {}
                limits = agent_limits.reported_limits(agent)
                found = agent_limits.problems(job, limits)
                if not found:
                    jobs[aid] = dict(job)
                elif fit_to_limits:
                    fitted = agent_limits.fit(job, limits)
                    if fitted is None:
                        skipped.append({"agent_id": aid, "reason": f"protocol {proto} not supported"})
                    else:
                        jobs[aid] = fitted
                else:
                    skipped.append({"agent_id": aid, "reason": "exceeds agent limits"})

            if not jobs:
                raise CompanionAPIError(
                    400,
                    "incompatible_agents",
                    "None of the selected server agents can run this job configuration",
                    extra={"skipped": skipped},
                )

            top_rate = max(float(item["rate"]) for item in jobs.values())
            if top_rate > HIGH_RATE and not confirm_high_rate:
                raise CompanionAPIError(
                    409,
                    "high_rate_confirmation_required",
                    f"Server rate {top_rate:g} QPS exceeds {HIGH_RATE} QPS; confirm before starting",
                    extra={"rate": top_rate, "targets": [host]},
                )
            return client, jobs, skipped

        client, jobs, skipped = self.call_gui(_prepare)
        job_id = uuid.uuid4().hex
        results = []
        for aid, agent_job in jobs.items():
            try:
                client.send(aid, {"type": "sync_targets", "targets": [agent_job["target"]]})
                client.send(aid, {"type": "start", "job_id": job_id, "config": agent_job})
                results.append({"agent_id": aid, "ok": True})
            except Exception as exc:
                results.append({"agent_id": aid, "ok": False, "error": str(exc)})
        log.info(f"[Mobile] Sent start to server agents: {ids}")
        return {"ok": True, "job_id": job_id, "results": results, "skipped": skipped}

    def command_agents(self, agent_ids: List[str], cmd_type: str) -> Dict[str, Any]:
        ids = [str(x).strip() for x in (agent_ids or []) if str(x).strip()]
        if not ids:
            raise CompanionAPIError(400, "no_agents_selected", "Select at least one server agent")
        client, _ = self._get_agent_client_and_list()
        results = []
        for aid in ids:
            try:
                client.send(aid, {"type": cmd_type})
                results.append({"agent_id": aid, "ok": True})
            except Exception as exc:
                results.append({"agent_id": aid, "ok": False, "error": str(exc)})
        log.info(f"[Mobile] Sent {cmd_type} to server agents: {ids}")
        return {"ok": True, "command": cmd_type, "results": results}

    def host_collab(self, mode: str = "relay", max_nodes: int = 8) -> Dict[str, Any]:
        use_relay = str(mode or "relay").strip().lower() != "direct"
        limit = max(1, min(64, int(max_nodes or 8)))

        def _host():
            from app.services.collab import PORT, collab_server
            from app.ui.i18n import L

            cv = self._win.collab
            cv.maxNodesSpin.setValue(limit)
            target_idx = 0 if use_relay else 1
            if cv.connCombo.currentIndex() != target_idx:
                prev_code = getattr(cv, "_last_code", "")
                cv._last_code = ""
                cv.connCombo.setCurrentIndex(target_idx)
                cv._last_code = prev_code

            code = collab_server.generate_invite(limit, use_relay=use_relay)
            if not code:
                cv._last_code = ""
                cv.inviteBtn.hide()
                cv.inviteValidHint.hide()
                cv.pushStartBtn.setEnabled(False)
                cv.pushStopBtn.setEnabled(False)
                raise CompanionAPIError(
                    500,
                    "collab_host_failed",
                    "Could not open collaboration host port; check whether it is already in use",
                )

            cv._last_code = code
            cv._node_states = {}
            cv.inviteBtn.setText(code)
            cv.inviteBtn.show()
            cv.inviteValidHint.show()
            cv.pushStartBtn.setEnabled(True)
            cv.pushStopBtn.setEnabled(True)

            lan_addr = ""
            if use_relay:
                cv._lan_addr = ""
                cv.addrLabel.hide()
                relay_addr = collab_server.relay_addr_display()
                cv._server_log(L(
                    f"已生成邀请码 {code}（中继模式，通过 {relay_addr} 中转）",
                    f"Invite generated: {code} (relay via {relay_addr})",
                ))
                cv.copyLanBtn.hide()
            else:
                lan = cv._get_lan_ip_simple()
                lan_addr = f"{lan}:{PORT}"
                cv._lan_addr = lan_addr
                cv._pub_addr = ""
                cv.addrLabel.setText(L(
                    f"局域网地址：{lan_addr}  ← 内网节点连这个",
                    f"LAN address: {lan_addr}  ← for LAN nodes",
                ))
                cv.addrLabel.show()
                cv.copyLanBtn.show()
                cv._server_log(L("已生成邀请码（局域网直连模式）", "Invite generated (LAN direct mode)"))

            log.info(f"[Mobile] Started collaborative host: mode={'relay' if use_relay else 'direct'} max_nodes={limit}")
            return {
                "ok": True,
                "invite_code": code,
                "mode": "relay" if use_relay else "direct",
                "max_nodes": limit,
                "lan_address": lan_addr,
            }

        return self.call_gui(_host)

    def start_collab(self, confirm_high_rate: bool = False) -> Dict[str, Any]:
        def _start():
            from app.services.collab import collab_server
            from app.ui.i18n import L

            cv = self._win.collab
            sv = self._win.stress
            host_active = bool(getattr(collab_server, "active", False) or getattr(collab_server, "_code", None))
            if not host_active:
                raise CompanionAPIError(409, "collab_not_hosting", "This PC is not currently hosting a collaborative session")

            nodes = collab_server.get_nodes() or []
            if not nodes:
                raise CompanionAPIError(
                    400,
                    "collab_no_nodes",
                    "Wait for at least one node to join before broadcasting start",
                )

            raw_lines = [ln.strip() for ln in sv.targetEdit.toPlainText().splitlines() if ln.strip()]
            if not raw_lines:
                raise CompanionAPIError(400, "no_targets", "Configure at least one target on the desktop Stress Test page first")
            first_raw = raw_lines[0]
            host = normalize_host(first_raw)
            if not host:
                raise CompanionAPIError(400, "invalid_target", f"Invalid target on desktop form: {first_raw}")
            if not is_authorized(host):
                raise CompanionAPIError(
                    403,
                    "target_not_authorized",
                    f"Authorize target on desktop first: {host}",
                    extra={"unauthorized_targets": [host]},
                )

            proto = sv.protoCombo.currentText()
            port = int(sv.portSpin.value())
            threads = int(sv.threadSpin.value())
            rate = int(sv.rateSpin.value())
            dur = int(sv.get_duration_seconds())

            if rate > HIGH_RATE and not confirm_high_rate:
                raise CompanionAPIError(
                    409,
                    "high_rate_confirmation_required",
                    f"Collab rate {rate} QPS per node ({rate * len(nodes)} QPS combined across {len(nodes)} node(s)) exceeds {HIGH_RATE} QPS; confirm before starting",
                    extra={
                        "rate": rate,
                        "node_count": len(nodes),
                        "combined_rate": rate * len(nodes),
                        "targets": [host],
                    },
                )

            headers_raw = sv.headersEdit.toPlainText().strip()
            headers: Dict[str, Any] = {}
            if headers_raw and proto in ("HTTP", "HTTPS"):
                try:
                    parsed = json.loads(headers_raw)
                    if not isinstance(parsed, dict):
                        raise ValueError("headers must be a JSON object")
                    headers = parsed
                except Exception as exc:
                    raise CompanionAPIError(400, "invalid_headers", f"Invalid desktop headers JSON: {exc}") from exc

            config = {
                "target": host,
                "port": port,
                "protocol": proto,
                "url": build_http_url(first_raw, host, port, proto) if proto in ("HTTP", "HTTPS") else "",
                "threads": threads,
                "duration": dur,
                "rate": rate,
                "packet_size": int(settings.default_packet_size),
                "timeout": int(settings.default_timeout_ms),
                "headers": headers,
            }

            cv._local_stats = {
                "state": "running", "total": 0, "success": 0, "fail": 0,
                "qps": 0.0, "tx": 0,
            }
            cv._node_states = {}
            collab_server.broadcast({"type": "start", "config": config})
            cv._server_log(L(
                f"手机端已广播开始: {proto}://{host}:{port}",
                f"Start broadcast from mobile: {proto}://{host}:{port}",
            ))
            log.info(f"[Mobile] Broadcasted collaborative start: {proto}://{host}:{port} nodes={len(nodes)} rate={rate}")
            return {"ok": True, "count": len(nodes), "state": "running"}

        return self.call_gui(_start)

    def stop_collab(self) -> Dict[str, Any]:
        def _stop():
            from app.services.collab import collab_server
            from app.ui.i18n import L
            host_active = bool(getattr(collab_server, "active", False) or getattr(collab_server, "_code", None))
            if not host_active:
                raise CompanionAPIError(409, "collab_not_hosting", "This PC is not currently hosting a collaborative session")
            collab_server.broadcast({"type": "stop"})
            cv = getattr(self._win, "collab", None)
            if cv is not None and hasattr(cv, "_server_log"):
                cv._server_log(L("手机端已广播停止", "Stop broadcast from mobile"))
            log.info("[Mobile] Broadcasted collaborative stop")
            return {"ok": True}

        return self.call_gui(_stop)

    def close_collab(self) -> Dict[str, Any]:
        def _close():
            from app.services.collab import collab_server
            from app.ui.i18n import L
            host_active = bool(getattr(collab_server, "active", False) or getattr(collab_server, "_code", None))
            if not host_active:
                return {"ok": True, "state": "idle"}
            collab_server.shutdown()
            cv = getattr(self._win, "collab", None)
            if cv is not None:
                cv._last_code = ""
                cv._lan_addr = ""
                cv._node_states = {}
                cv.inviteBtn.hide()
                cv.inviteValidHint.hide()
                cv.pushStartBtn.setEnabled(False)
                cv.pushStopBtn.setEnabled(False)
                cv.copyLanBtn.hide()
                cv.addrLabel.hide()
                if hasattr(cv, "_server_log"):
                    cv._server_log(L("手机端已关闭协同房间", "Collab room closed from mobile"))
            log.info("[Mobile] Closed collaborative session")
            return {"ok": True, "state": "idle"}

        return self.call_gui(_close)

    def read_logs(self, limit: int = 50) -> Dict[str, Any]:
        limit = max(1, min(300, int(limit or 50)))
        path = getattr(log, "file_path", "")
        lines: List[str] = []
        if path and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    lines = [ln.rstrip("\r\n") for ln in fh.readlines()[-limit:]]
            except OSError:
                lines = []
        return {"ok": True, "count": len(lines), "lines": lines}

    def show_window(self) -> Dict[str, Any]:
        def _show():
            self._win._show_from_tray()
            return {"ok": True}

        return self.call_gui(_show)

    def navigate(self, page: str) -> Dict[str, Any]:
        key = str(page or "").strip().lower()

        def _nav():
            win = self._win
            mapping = {
                "dashboard": win.dashboard,
                "home": win.dashboard,
                "stress": win.stress,
                "collab": win.collab,
                "agents": win.agentView,
                "monitor": win.monitor,
                "mobile": getattr(win, "mobileView", None),
                "plugins": win.market,
                "settings": win.settingsView,
            }
            target = mapping.get(key)
            if target is None:
                raise CompanionAPIError(400, "unknown_page", f"Unknown page: {page}")
            win._go_to(target)
            return {"ok": True, "active_page": target.objectName()}

        return self.call_gui(_nav)

    def shutdown_pc(self, delay_seconds: int = 10) -> Dict[str, Any]:
        if not bool(settings.mobile_allow_power):
            raise CompanionAPIError(
                403,
                "power_disabled",
                "Remote PC shutdown is disabled on this PC",
            )
        delay = max(0, min(60, int(delay_seconds if delay_seconds is not None else 10)))
        try:
            _schedule_os_shutdown(delay)
        except Exception as exc:
            log.error(f"[Mobile] Remote PC shutdown failed: {exc}")
            raise CompanionAPIError(500, "shutdown_failed", f"Failed to schedule PC shutdown: {exc}") from exc
        log.info(f"[Mobile] Scheduled remote PC shutdown in {delay}s")
        return {"ok": True, "action": "shutdown", "delay_seconds": delay}

    def cancel_shutdown(self) -> Dict[str, Any]:
        if not bool(settings.mobile_allow_power):
            raise CompanionAPIError(
                403,
                "power_disabled",
                "Remote PC shutdown is disabled on this PC",
            )
        try:
            _cancel_os_shutdown()
        except Exception as exc:
            log.error(f"[Mobile] Cancel remote PC shutdown failed: {exc}")
            raise CompanionAPIError(500, "shutdown_failed", f"Failed to cancel PC shutdown: {exc}") from exc
        log.info("[Mobile] Cancelled remote PC shutdown")
        return {"ok": True, "action": "cancel_shutdown"}


class _CompanionHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True

    def __init__(self, server_address, handler_class, service: "MobileCompanionService"):
        self.service = service
        super().__init__(server_address, handler_class)

    def server_bind(self) -> None:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        # Skip HTTPServer.server_bind()'s socket.getfqdn("0.0.0.0") reverse-DNS
        # lookup, which blocks for ~5 seconds on Windows before timing out.
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


class _CompanionHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 20

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _client_ip(self) -> str:
        try:
            return str(self.client_address[0])
        except Exception:
            return ""

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> Dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0").strip()
        if not raw_len:
            return {}
        if not raw_len.isdigit():
            raise CompanionAPIError(400, "invalid_content_length", "Invalid Content-Length header")
        length = int(raw_len)
        if length == 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise CompanionAPIError(413, "payload_too_large", "Request body too large")
        data = self.rfile.read(length)
        if not data:
            return {}
        try:
            obj = json.loads(data.decode("utf-8"))
        except Exception as exc:
            raise CompanionAPIError(400, "invalid_json", f"Invalid JSON body: {exc}") from exc
        if not isinstance(obj, dict):
            raise CompanionAPIError(400, "invalid_json", "JSON body must be an object")
        return obj

    def _authenticate(self) -> Dict[str, Any]:
        auth = self.headers.get("Authorization", "").strip()
        parts = auth.split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise CompanionAPIError(401, "unauthorized", "Missing Bearer token")
        device = self.server.service.authenticate_token(parts[1].strip(), self._client_ip())
        if device is None:
            raise CompanionAPIError(401, "device_revoked", "Device token is invalid or has been revoked on PC")
        return device

    def _require_control(self) -> None:
        if not bool(settings.mobile_allow_control):
            raise CompanionAPIError(
                403,
                "control_disabled",
                "Remote task control is currently disabled on the PC (view-only mode)",
            )

    def _dispatch(self, method: str) -> None:
        parsed = urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = parse_qs(parsed.query)
        svc: MobileCompanionService = self.server.service
        bridge = svc.bridge

        try:
            if method == "GET" and path == "/api/v1/ping":
                self._send_json(200, svc.ping_info())
                return

            if method == "POST" and path == "/api/v1/pair":
                body = self._read_json_body()
                res = svc.pair_device(body, self._client_ip())
                self._send_json(200, res)
                return

            # Every endpoint below requires a valid paired-device Bearer token.
            device = self._authenticate()

            if method == "POST" and path == "/api/v1/unpair":
                svc.revoke_device(device["device_id"])
                self._send_json(200, {"ok": True})
                return

            if method == "GET" and path == "/api/v1/status":
                self._send_json(200, bridge.get_status(paired_count=len(svc.list_devices())))
                return

            if method == "GET" and path == "/api/v1/monitor":
                source = (query.get("source") or [""])[0]
                raw_win = (query.get("window") or ["60"])[0]
                try:
                    win_val = int(raw_win)
                except ValueError:
                    win_val = 60
                self._send_json(200, bridge.get_monitor(source=source, window=win_val))
                return

            if method == "GET" and path == "/api/v1/logs":
                raw_limit = (query.get("limit") or ["50"])[0]
                try:
                    limit = int(raw_limit)
                except ValueError:
                    limit = 50
                self._send_json(200, bridge.read_logs(limit=limit))
                return

            if method == "POST" and path == "/api/v1/agents/refresh":
                self._send_json(200, bridge.refresh_agents())
                return

            # Control endpoints below respect mobile_allow_control
            if method == "POST" and path == "/api/v1/stress/start":
                self._require_control()
                body = self._read_json_body()
                self._send_json(200, bridge.start_stress(confirm_high_rate=bool(body.get("confirm_high_rate"))))
                return

            if method == "POST" and path == "/api/v1/stress/pause":
                self._require_control()
                self._send_json(200, bridge.pause_stress())
                return

            if method == "POST" and path == "/api/v1/stress/resume":
                self._require_control()
                self._send_json(200, bridge.resume_stress())
                return

            if method == "POST" and path == "/api/v1/stress/stop":
                self._require_control()
                self._send_json(200, bridge.stop_stress())
                return

            if method == "POST" and path == "/api/v1/agents/start":
                self._require_control()
                body = self._read_json_body()
                self._send_json(200, bridge.start_agents(
                    agent_ids=body.get("agent_ids") or [],
                    confirm_high_rate=bool(body.get("confirm_high_rate")),
                    fit_to_limits=bool(body.get("fit_to_limits", True)),
                ))
                return

            if method == "POST" and path in ("/api/v1/agents/pause", "/api/v1/agents/resume", "/api/v1/agents/stop"):
                self._require_control()
                body = self._read_json_body()
                cmd = path.rsplit("/", 1)[-1]
                self._send_json(200, bridge.command_agents(body.get("agent_ids") or [], cmd))
                return

            if method == "POST" and path == "/api/v1/collab/host":
                self._require_control()
                body = self._read_json_body()
                raw_max = body.get("max_nodes", 8)
                try:
                    max_nodes = int(raw_max)
                except (TypeError, ValueError):
                    max_nodes = 8
                self._send_json(200, bridge.host_collab(
                    mode=str(body.get("mode") or "relay"),
                    max_nodes=max_nodes,
                ))
                return

            if method == "POST" and path == "/api/v1/collab/start":
                self._require_control()
                body = self._read_json_body()
                self._send_json(200, bridge.start_collab(
                    confirm_high_rate=bool(body.get("confirm_high_rate")),
                ))
                return

            if method == "POST" and path == "/api/v1/collab/stop":
                self._require_control()
                self._send_json(200, bridge.stop_collab())
                return

            if method == "POST" and path == "/api/v1/collab/close":
                self._require_control()
                self._send_json(200, bridge.close_collab())
                return

            if method == "POST" and path == "/api/v1/gui/show":
                self._require_control()
                self._send_json(200, bridge.show_window())
                return

            if method == "POST" and path == "/api/v1/gui/navigate":
                self._require_control()
                body = self._read_json_body()
                self._send_json(200, bridge.navigate(str(body.get("page") or "")))
                return

            if method == "POST" and path == "/api/v1/system/shutdown":
                self._require_control()
                body = self._read_json_body()
                raw_delay = body.get("delay_seconds", 10)
                try:
                    delay_val = int(raw_delay)
                except (TypeError, ValueError):
                    delay_val = 10
                self._send_json(200, bridge.shutdown_pc(delay_seconds=delay_val))
                return

            if method == "POST" and path == "/api/v1/system/cancel-shutdown":
                self._require_control()
                self._send_json(200, bridge.cancel_shutdown())
                return

            self._send_json(404, {"ok": False, "code": "not_found", "error": f"Unknown endpoint: {method} {path}"})
        except CompanionAPIError as err:
            payload = {"ok": False, "code": err.code, "error": err.message}
            payload.update(err.extra)
            self._send_json(err.status, payload)
        except Exception as exc:
            self._send_json(500, {"ok": False, "code": "internal_error", "error": str(exc)})

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")


class MobileCompanionService:
    """Lifecycle, pairing state, and HTTP server manager for Mobile Companion."""

    def __init__(self, bridge: Any, on_change: Optional[Callable[[str, Any], None]] = None):
        self.bridge = bridge
        self._on_change = on_change
        self._lock = threading.RLock()
        self._server: Optional[_CompanionHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._port: int = int(settings.mobile_port or DEFAULT_MOBILE_PORT)
        self._last_error: str = ""
        self._pair_code: str = ""
        self._pair_expires: float = 0.0
        self._pair_failures: Dict[str, List[float]] = {}
        self._last_seen_mem: Dict[str, Tuple[float, str]] = {}
        self._last_disk_flush: float = 0.0

    @property
    def running(self) -> bool:
        with self._lock:
            return self._server is not None

    @property
    def port(self) -> int:
        with self._lock:
            return self._port

    @property
    def last_error(self) -> str:
        with self._lock:
            return self._last_error

    def _emit_change(self, kind: str, data: Any = None) -> None:
        cb = self._on_change
        if callable(cb):
            try:
                cb(kind, data)
            except Exception:
                pass

    def start(self, port: Optional[int] = None) -> int:
        with self._lock:
            if self._server is not None:
                return self._port
            bind_port = int(port if port is not None else settings.mobile_port or DEFAULT_MOBILE_PORT)
            try:
                srv = _CompanionHTTPServer(("0.0.0.0", bind_port), _CompanionHandler, self)
                actual_port = int(srv.server_address[1])
                th = threading.Thread(
                    target=srv.serve_forever,
                    kwargs={"poll_interval": 0.25},
                    daemon=True,
                    name="flowbench-mobile-companion",
                )
                th.start()
                self._server = srv
                self._thread = th
                self._port = actual_port
                self._last_error = ""
                if not self._pair_code or time.time() >= self._pair_expires:
                    self._rotate_pairing_locked()
                log.info(f"Mobile companion server started on 0.0.0.0:{actual_port}")
            except Exception as exc:
                self._last_error = str(exc)
                log.error(f"Mobile companion server failed to start on port {bind_port}: {exc}")
                raise
        self._emit_change("state", {"running": True, "port": self._port})
        return self._port

    def stop(self) -> None:
        with self._lock:
            srv = self._server
            th = self._thread
            self._server = None
            self._thread = None
            self._last_error = ""
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
        if th is not None and th.is_alive():
            th.join(timeout=2.0)
        if srv is not None:
            log.info("Mobile companion server stopped.")
            self._emit_change("state", {"running": False, "port": self._port})

    def restart(self, port: Optional[int] = None) -> int:
        self.stop()
        return self.start(port=port)

    # ---- Pairing ----

    def _rotate_pairing_locked(self) -> Tuple[str, float]:
        self._pair_code = _generate_pair_code()
        self._pair_expires = time.time() + PAIR_TTL_SECONDS
        return self._pair_code, self._pair_expires

    def rotate_pairing_code(self) -> Dict[str, Any]:
        with self._lock:
            self._rotate_pairing_locked()
        info = self.get_pairing_info()
        self._emit_change("pairing", info)
        return info

    def get_pairing_info(self, preferred_ip: str = "") -> Dict[str, Any]:
        with self._lock:
            now = time.time()
            if not self._pair_code or now >= self._pair_expires:
                self._rotate_pairing_locked()
            code = self._pair_code
            exp = int(self._pair_expires)
            port = self._port if self._server is not None else int(settings.mobile_port or DEFAULT_MOBILE_PORT)

        addrs = list_companion_addresses()
        pref = str(preferred_ip or settings.mobile_preferred_ip or "").strip()
        hosts: List[Dict[str, str]] = []
        if pref:
            matched = next((a for a in addrs if a["ip"] == pref), None)
            if matched:
                hosts.append({"ip": matched["ip"], "kind": matched["kind"], "label": matched["label"]})
            else:
                hosts.append({"ip": pref, "kind": "custom", "label": "Preferred"})
        for a in addrs:
            if len(hosts) >= 6:
                break
            if any(h["ip"] == a["ip"] for h in hosts):
                continue
            # Keep non-virtual addresses first; include virtual only if nothing else exists
            if a["kind"] == "virtual" and len(hosts) >= 1:
                continue
            hosts.append({"ip": a["ip"], "kind": a["kind"], "label": a["label"]})

        qr_obj = {
            "app": "flowbench",
            "v": 1,
            "name": socket.gethostname(),
            "port": port,
            "hosts": hosts,
            "code": code,
            "exp": exp,
        }
        return {
            "code": code,
            "expires_at": exp,
            "remaining_seconds": max(0, int(exp - time.time())),
            "port": port,
            "hosts": hosts,
            "qr_text": json.dumps(qr_obj, ensure_ascii=False, separators=(",", ":")),
        }

    def ping_info(self) -> Dict[str, Any]:
        with self._lock:
            pairing_active = bool(self._pair_code and time.time() < self._pair_expires)
        return {
            "ok": True,
            "app": "flowbench",
            "protocol_version": 1,
            "pc_name": socket.gethostname(),
            "platform": platform.platform(),
            "app_version": str(APP_VERSION),
            "pairing_active": pairing_active,
            "allow_control": bool(settings.mobile_allow_control),
            "allow_power": bool(settings.mobile_allow_power),
        }

    def _check_rate_limit_locked(self, client_ip: str) -> None:
        now = time.time()
        window_start = now - PAIR_TTL_SECONDS
        hist = [t for t in self._pair_failures.get(client_ip, []) if t >= window_start]
        self._pair_failures[client_ip] = hist
        if len(hist) >= 8:
            raise CompanionAPIError(429, "too_many_attempts", "Too many invalid pairing attempts; try again later")

    def pair_device(self, body: Dict[str, Any], client_ip: str) -> Dict[str, Any]:
        raw_code = str(body.get("code") or "").strip()
        if not raw_code:
            raise CompanionAPIError(400, "pairing_code_required", "Pairing code is required")

        with self._lock:
            self._check_rate_limit_locked(client_ip)
            now = time.time()
            if not self._pair_code or now >= self._pair_expires:
                raise CompanionAPIError(403, "pairing_code_expired", "Pairing code has expired; refresh QR code on PC")
            expected = _normalize_pair_code(self._pair_code)
            provided = _normalize_pair_code(raw_code)
            if not hmac.compare_digest(provided, expected):
                self._pair_failures.setdefault(client_ip, []).append(now)
                raise CompanionAPIError(403, "invalid_pairing_code", "Invalid pairing code")

            device_id = str(body.get("device_id") or "").strip()[:64] or f"android-{uuid.uuid4().hex[:12]}"
            device_name = str(body.get("device_name") or body.get("device_model") or "Android Device").strip()[:64]
            device_model = str(body.get("device_model") or "").strip()[:64]
            token = secrets.token_urlsafe(32)
            token_hash = _hash_token(token)

            devices = [
                dict(d) for d in (settings.mobile_paired_devices or [])
                if str(d.get("device_id") or "") != device_id
            ]
            record = {
                "device_id": device_id,
                "device_name": device_name,
                "device_model": device_model,
                "token_hash": token_hash,
                "paired_at": int(now),
                "last_seen": int(now),
                "last_ip": client_ip,
            }
            devices.append(record)
            if not settings.set("mobile_paired_devices", devices):
                raise CompanionAPIError(500, "save_failed", f"Failed to save paired device: {settings.last_error}")
            self._last_seen_mem[device_id] = (now, client_ip)
            # Rotate pairing code after successful pairing so captured QR cannot be reused.
            self._rotate_pairing_locked()

        log.info(f"[Mobile] Paired Android device: {device_name} ({device_id}) from {client_ip}")
        self._emit_change("device_paired", record)
        return {
            "ok": True,
            "token": token,
            "device_id": device_id,
            "pc_name": socket.gethostname(),
            "app_version": str(APP_VERSION),
            "allow_control": bool(settings.mobile_allow_control),
        }

    def authenticate_token(self, token: str, client_ip: str = "") -> Optional[Dict[str, Any]]:
        digest = _hash_token(token)
        with self._lock:
            devices = list(settings.mobile_paired_devices or [])
            matched = None
            for d in devices:
                stored = str(d.get("token_hash") or "")
                if stored and hmac.compare_digest(stored, digest):
                    matched = dict(d)
                    break
            if matched is None:
                return None
            now = time.time()
            did = str(matched["device_id"])
            self._last_seen_mem[did] = (now, client_ip)
            if now - self._last_disk_flush >= 60.0:
                self._last_disk_flush = now
                updated = []
                for d in devices:
                    item = dict(d)
                    mem = self._last_seen_mem.get(str(item.get("device_id") or ""))
                    if mem:
                        item["last_seen"] = int(mem[0])
                        if mem[1]:
                            item["last_ip"] = mem[1]
                    updated.append(item)
                settings.set("mobile_paired_devices", updated)
            return matched

    def list_devices(self) -> List[Dict[str, Any]]:
        with self._lock:
            now = time.time()
            out = []
            for d in list(settings.mobile_paired_devices or []):
                did = str(d.get("device_id") or "")
                mem = self._last_seen_mem.get(did)
                last_seen = mem[0] if mem else float(d.get("last_seen") or 0)
                last_ip = (mem[1] if mem and mem[1] else str(d.get("last_ip") or ""))
                out.append({
                    "device_id": did,
                    "device_name": str(d.get("device_name") or did),
                    "device_model": str(d.get("device_model") or ""),
                    "paired_at": int(d.get("paired_at") or 0),
                    "last_seen": int(last_seen),
                    "last_ip": last_ip,
                    "active": bool(last_seen and (now - last_seen) < 15.0),
                })
            out.sort(key=lambda item: (-item["last_seen"], item["device_name"]))
            return out

    def revoke_device(self, device_id: str) -> bool:
        did = str(device_id or "").strip()
        if not did:
            return False
        with self._lock:
            devices = list(settings.mobile_paired_devices or [])
            kept = [dict(d) for d in devices if str(d.get("device_id") or "") != did]
            if len(kept) == len(devices):
                return False
            if not settings.set("mobile_paired_devices", kept):
                return False
            self._last_seen_mem.pop(did, None)
        log.info(f"[Mobile] Revoked paired device: {did}")
        self._emit_change("devices_changed", None)
        return True

    def revoke_all_devices(self) -> int:
        with self._lock:
            count = len(settings.mobile_paired_devices or [])
            if not settings.set("mobile_paired_devices", []):
                return 0
            self._last_seen_mem.clear()
        if count:
            log.info(f"[Mobile] Revoked all {count} paired mobile device(s)")
            self._emit_change("devices_changed", None)
        return count


class EmbeddedMobileCompanionManager:
    """Manages MobileCompanionService inside MainWindow with Qt signal callbacks."""

    def __init__(self, main_window: Any):
        from PySide6.QtCore import QObject, Signal

        class _Notifier(QObject):
            changed = Signal(str, object)

        self._win = main_window
        self._notifier = _Notifier(main_window)
        self.changed = self._notifier.changed
        self._bridge = DesktopCompanionBridge(main_window)
        self.service = MobileCompanionService(
            self._bridge,
            on_change=lambda kind, data: self._emit_safe(kind, data),
        )

    def _emit_safe(self, kind: str, data: Any) -> None:
        try:
            self._notifier.changed.emit(kind, data)
        except RuntimeError:
            pass

    @property
    def running(self) -> bool:
        return self.service.running

    @property
    def port(self) -> int:
        return self.service.port

    @property
    def last_error(self) -> str:
        return self.service.last_error

    def start(self, port: Optional[int] = None) -> int:
        return self.service.start(port=port)

    def stop(self) -> None:
        self.service.stop()

    def restart(self, port: Optional[int] = None) -> int:
        return self.service.restart(port=port)
