"""Headless multi-target stress runner for FlowBench MCP.

Supports HTTP, HTTPS, TCP, UDP, ICMP, and plugin-registered custom protocols
without requiring a Qt event loop. Uses the native Rust engine
(``flowbench-engine``) for HTTP/HTTPS when available and configured, and falls
back to Python token-bucket workers (using ``requests`` if installed, or
standard-library ``http.client`` otherwise).
"""
from __future__ import annotations

import csv
import http.client
import json
import math
import os
import socket
import ssl
import statistics
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from app.services.rate_limiter import TokenBucket

try:
    import requests as _requests
    try:
        import urllib3
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    except Exception:
        pass
except ImportError:
    _requests = None

CONFIG_VERSION = 1
NATIVE_PROTOCOLS = {"HTTP", "HTTPS"}
BUILTIN_PROTOCOLS = ("HTTP", "HTTPS", "TCP", "UDP", "ICMP")
DUR_UNIT_FACTORS = {"sec": 1, "min": 60, "hour": 3600, "day": 86400}

_ERR_CODES = {
    "refused": "refused",
    "reset by peer": "reset",
    "a connection attempt failed": "refused",
    "connection attempt failed": "refused",
    "unreachable": "unreachable",
    "timed out": "timeout",
    "getaddrinfo": "dns",
    "name or service not known": "dns",
    "handshake": "tls",
    "certificate": "cert",
    "closed": "closed",
    "no route to host": "unreachable",
    "network is down": "unreachable",
}

_ERRNO_CODES = {
    54: "reset",
    60: "timeout",
    61: "refused",
    65: "unreachable",
    51: "unreachable",
    113: "unreachable",
    101: "unreachable",
    111: "refused",
    110: "timeout",
    104: "reset",
}

REPORT_CSV_FIELDS = (
    "row_type", "target", "protocol", "duration_seconds", "total",
    "success", "fail", "error_rate_pct", "avg_ms", "p50_ms",
    "p90_ms", "p99_ms", "bytes_tx", "rate_limit_qps", "errors",
)


def _percentile(data: List[float], p: int) -> float:
    if not data:
        return 0.0
    try:
        qs = statistics.quantiles(data, n=100)
        return float(qs[min(99, max(0, p - 1))])
    except Exception:
        ordered = sorted(data)
        return float(ordered[len(ordered) // 2])


def _classify_error(exc: BaseException) -> str:
    eno = getattr(exc, "errno", None)
    if isinstance(eno, int):
        code = _ERRNO_CODES.get(eno)
        if code is None and eno >= 10000:
            code = _ERRNO_CODES.get(eno - 10000)
        if code:
            return code
    text = str(exc).lower()
    for key, code in _ERR_CODES.items():
        if key in text:
            return code
    if eno:
        return f"errno_{eno}"
    return type(exc).__name__


def _http_req_bytes_from_parts(method: str, url: str, headers: Optional[Dict[str, Any]]) -> int:
    n = len(method) + len(url) + 12
    for k, v in (headers or {}).items():
        n += len(str(k)) + len(str(v)) + 4
    return n


def find_native_engine_binary() -> Optional[str]:
    """Locate flowbench-engine binary without requiring third-party packages."""
    try:
        from agent.engine_bridge import find_engine_binary
        return find_engine_binary()
    except Exception:
        pass
    override = str(os.environ.get("FLOWBENCH_ENGINE") or "").strip()
    if override and os.path.isfile(override):
        return os.path.abspath(override)
    names = ("flowbench-engine.exe", "flowbench-engine") if os.name == "nt" else ("flowbench-engine",)
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    dirs = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        dirs.append(exe_dir)
        dirs.append(os.path.join(exe_dir, "_internal"))
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            dirs.append(meipass)
    dirs.extend([os.path.join(repo, "engine", "target", "release"), repo])
    for directory in dirs:
        for name in names:
            cand = os.path.join(directory, name)
            if os.path.isfile(cand):
                return cand
    return None


def report_csv_rows(report: Dict[str, Any]) -> Tuple[Tuple[str, ...], List[Dict[str, Any]]]:
    """Convert a FlowBench stress report to stable CSV rows (same schema as StressView)."""
    def make_row(data: Dict[str, Any], row_type: str) -> Dict[str, Any]:
        total = int(data.get("total", 0) or 0)
        fail = int(data.get("fail", 0) or 0)
        return {
            "row_type": row_type,
            "target": data.get("target", ""),
            "protocol": data.get("protocol", ""),
            "duration_seconds": round(float(data.get("duration", 0) or 0), 3),
            "total": total,
            "success": int(data.get("success", 0) or 0),
            "fail": fail,
            "error_rate_pct": round(fail / total * 100, 4) if total else 0.0,
            "avg_ms": round(float(data.get("avg", 0) or 0), 3),
            "p50_ms": round(float(data.get("p50", 0) or 0), 3),
            "p90_ms": round(float(data.get("p90", 0) or 0), 3),
            "p99_ms": round(float(data.get("p99", 0) or 0), 3),
            "bytes_tx": int(data.get("bytes_tx", 0) or 0),
            "rate_limit_qps": int(float(data.get("rate_limit", 0) or 0)),
            "errors": json.dumps(data.get("errors") or {}, ensure_ascii=False, sort_keys=True),
        }

    targets = report.get("targets") or [report]
    rows = [make_row(t, "target") for t in targets]
    summary = make_row(report, "summary")
    summary["target"] = "ALL"
    rows.append(summary)
    return REPORT_CSV_FIELDS, rows


def export_report_file(report: Dict[str, Any], path: str, fmt: str = "json",
                       plugin_exporter: Optional[Callable[[Dict[str, Any], str], None]] = None) -> str:
    """Export a stress report to JSON, CSV, or a registered plugin exporter."""
    target_path = os.path.abspath(os.path.expanduser(str(path)))
    parent = os.path.dirname(target_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    if plugin_exporter is not None:
        plugin_exporter(report, target_path)
        return target_path
    fmt_clean = str(fmt or "json").strip().lower()
    if fmt_clean == "json":
        with open(target_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        return target_path
    if fmt_clean == "csv":
        fields, rows = report_csv_rows(report)
        with open(target_path, "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        return target_path
    raise ValueError(f"Unsupported export format: {fmt!r}. Use 'json', 'csv', or a plugin exporter.")


def _validate_target_config(config: Dict[str, Any]) -> Dict[str, Any]:
    required = ("target", "protocol", "threads", "rate", "duration", "packet_size", "timeout")
    if not isinstance(config, dict) or any(k not in config for k in required):
        raise ValueError("Invalid target configuration: missing required fields")
    numeric = {}
    for key, kind in (("threads", int), ("rate", float), ("duration", float),
                      ("packet_size", int), ("timeout", float)):
        if isinstance(config[key], bool):
            raise ValueError(f"{key} cannot be a boolean")
        numeric[key] = kind(config[key])
    if (not math.isfinite(numeric["rate"]) or not math.isfinite(numeric["duration"])
            or not math.isfinite(numeric["timeout"])
            or numeric["threads"] < 1 or numeric["rate"] <= 0
            or numeric["duration"] <= 0 or numeric["packet_size"] < 1
            or numeric["timeout"] <= 0):
        raise ValueError("threads, rate, duration, packet_size and timeout must be positive finite values")
    out = dict(config)
    out.update(numeric)
    out["protocol"] = str(out["protocol"]).strip().upper()
    return out


class _SingleTargetPythonJob:
    """Headless worker pool for one target supporting HTTP/HTTPS/TCP/UDP/ICMP/plugins."""

    def __init__(self, config: Dict[str, Any], on_snapshot: Callable[[Dict[str, Any]], None],
                 on_report: Callable[[Dict[str, Any]], None],
                 plugin_lookup: Optional[Callable[[str], Any]] = None):
        self.config = _validate_target_config(config)
        self.on_snapshot = on_snapshot
        self.on_report = on_report
        self._plugin_lookup = plugin_lookup
        self.running = False
        self.engine_used = "python"
        self._stop = threading.Event()
        self._start_event = threading.Event()
        self._lock = threading.Lock()
        self._threads: List[threading.Thread] = []
        self._t0 = 0.0
        self._end = 0.0
        self.total = 0
        self.success = 0
        self.fail = 0
        self.bytes_tx = 0
        self.latencies: List[float] = []
        self._recent: deque = deque(maxlen=400)
        self._buckets: deque = deque()
        self.errors: Dict[str, int] = {}
        self.last_error = ""

    def start(self) -> bool:
        if self.running:
            return False
        self.running = True
        self._stop.clear()
        self._start_event.clear()
        threading.Thread(target=self._launch, daemon=True, name="flowbench-mcp-launch").start()
        return True

    def stop(self) -> None:
        self._stop.set()
        self._start_event.set()

    def _launch(self) -> None:
        bucket = TokenBucket(self.config["rate"])
        self._t0 = time.monotonic()
        self._end = self._t0 + self.config["duration"]
        self._threads = []
        for _ in range(self.config["threads"]):
            t = threading.Thread(target=self._worker, args=(bucket,), daemon=True,
                                 name="flowbench-mcp-worker")
            t.start()
            self._threads.append(t)
        self._start_event.set()
        threading.Thread(target=self._supervise, daemon=True, name="flowbench-mcp-sup").start()

    def _worker(self, bucket: TokenBucket) -> None:
        c = self.config
        proto = c["protocol"]
        plugin_handler = None
        if proto not in BUILTIN_PROTOCOLS:
            plugin_handler = self._plugin_lookup(proto) if self._plugin_lookup else None
            if plugin_handler is None:
                with self._lock:
                    self.fail += 1
                    self.errors["unknown_protocol"] = self.errors.get("unknown_protocol", 0) + 1
                    self.last_error = "unknown_protocol"
                return

        session = None
        if proto in ("HTTP", "HTTPS") and _requests is not None:
            session = _requests.Session()
            session.trust_env = False
        st: Dict[str, Any] = {"sock": None, "http_conn": None}
        payload = b"X" * max(1, c["packet_size"])
        timeout = c["timeout"] / 1000.0

        while not self._start_event.wait(timeout=0.2):
            if self._stop.is_set():
                if session:
                    session.close()
                return
        if self._stop.is_set():
            if session:
                session.close()
            return

        try:
            while not self._stop.is_set() and time.monotonic() < self._end:
                if not bucket.acquire(0.5):
                    continue
                if self._stop.is_set() or time.monotonic() >= self._end:
                    break
                t1 = time.monotonic()
                ok = False
                err = None
                nbytes = 0
                try:
                    if proto in ("HTTP", "HTTPS"):
                        ok, err, nbytes = self._http_once(c, timeout, session, st)
                    elif proto == "TCP":
                        ok, err = self._tcp_once(c, payload, timeout, st)
                        nbytes = len(payload) if ok else 0
                    elif proto == "UDP":
                        ok, err = self._udp_once(c, payload, timeout)
                        nbytes = len(payload) if ok else 0
                    elif proto == "ICMP":
                        ok, err = self._icmp_once(c, timeout)
                        nbytes = 64 if ok else 0
                    else:
                        ok, err, nbytes = plugin_handler(c, timeout, st)
                        ok = bool(ok)
                        nbytes = max(0, int(nbytes or 0))
                except Exception as exc:
                    err = _classify_error(exc)
                dt = (time.monotonic() - t1) * 1000.0
                with self._lock:
                    self.total += 1
                    self.bytes_tx += nbytes
                    if ok:
                        self.success += 1
                    else:
                        self.fail += 1
                        if err:
                            self.errors[err] = self.errors.get(err, 0) + 1
                            self.last_error = err
                    self._recent.append(dt)
                    if len(self.latencies) < 100000 and (self.total <= 1000 or self.total % 5 == 0):
                        self.latencies.append(dt)
                    now = time.monotonic()
                    if self._buckets and now - self._buckets[-1][0] < 0.1:
                        self._buckets[-1][1] += 1
                    else:
                        self._buckets.append([now, 1])
                        cutoff = now - 1.0
                        while self._buckets and self._buckets[0][0] < cutoff:
                            self._buckets.popleft()
        finally:
            if session:
                session.close()
            if st.get("sock"):
                try:
                    st["sock"].close()
                except OSError:
                    pass
            if st.get("http_conn"):
                try:
                    st["http_conn"].close()
                except Exception:
                    pass

    def _http_once(self, c: Dict[str, Any], timeout: float, session: Any, st: Dict[str, Any]):
        proto = c["protocol"]
        url = c["url"]
        headers = c.get("headers") or {}
        if session is not None:
            try:
                with session.get(url, timeout=timeout, headers=headers,
                                 verify=(proto == "HTTP"), allow_redirects=False) as r:
                    ok = r.status_code < 400
                    err = None if ok else f"HTTP {r.status_code}"
                    nbytes = _http_req_bytes_from_parts("GET", url, getattr(r.request, "headers", headers))
                    return ok, err, nbytes
            except _requests.exceptions.Timeout:
                return False, "timeout", 0
            except _requests.exceptions.ConnectionError as exc:
                return False, _classify_error(exc), 0

        # Standard-library http.client fallback (no redirects followed).
        parsed = urlsplit(url)
        host = parsed.hostname or c["target"]
        port = parsed.port or (443 if proto == "HTTPS" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        conn = st.get("http_conn")
        if conn is None:
            if proto == "HTTPS":
                ctx = ssl._create_unverified_context()
                conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
            st["http_conn"] = conn
        try:
            conn.request("GET", path, headers={str(k): str(v) for k, v in headers.items()})
            resp = conn.getresponse()
            resp.read()
            ok = resp.status < 400
            err = None if ok else f"HTTP {resp.status}"
            return ok, err, _http_req_bytes_from_parts("GET", url, headers)
        except (OSError, http.client.HTTPException) as exc:
            try:
                conn.close()
            except Exception:
                pass
            st["http_conn"] = None
            return False, _classify_error(exc), 0

    def _tcp_once(self, c: Dict[str, Any], payload: bytes, timeout: float, st: Dict[str, Any]):
        try:
            if st["sock"] is None:
                st["sock"] = socket.create_connection((c["target"], int(c["port"])), timeout=timeout)
            st["sock"].sendall(payload)
            try:
                st["sock"].recv(1)
            except socket.timeout:
                pass
            return True, None
        except OSError as exc:
            if st["sock"]:
                try:
                    st["sock"].close()
                except OSError:
                    pass
                st["sock"] = None
            return False, _classify_error(exc)

    def _udp_once(self, c: Dict[str, Any], payload: bytes, timeout: float):
        try:
            infos = socket.getaddrinfo(c["target"], int(c["port"]), socket.AF_UNSPEC, socket.SOCK_DGRAM)
        except OSError as exc:
            return False, _classify_error(exc)
        last_err = None
        for family, socktype, proto, _canon, sockaddr in infos:
            try:
                with socket.socket(family, socktype, proto) as s:
                    s.settimeout(timeout)
                    s.sendto(payload, sockaddr)
                return True, None
            except OSError as exc:
                last_err = exc
        return False, _classify_error(last_err) if last_err else "conn"

    def _icmp_once(self, c: Dict[str, Any], timeout: float):
        try:
            from icmplib import ping
            r = ping(c["target"], count=1, timeout=timeout, privileged=False)
            return r.is_alive, None if r.is_alive else "icmp_dead"
        except ImportError:
            pass
        except Exception as exc:
            return False, type(exc).__name__
        # Fallback to system ping utility when icmplib is not installed.
        timeout_ms = max(200, int(timeout * 1000))
        if os.name == "nt":
            cmd = ["ping", "-n", "1", "-w", str(timeout_ms), c["target"]]
            kwargs = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        else:
            cmd = ["ping", "-c", "1", "-W", str(max(1, int(math.ceil(timeout)))), c["target"]]
            kwargs = {}
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout + 2.0, **kwargs)
            return proc.returncode == 0, None if proc.returncode == 0 else "icmp_dead"
        except subprocess.TimeoutExpired:
            return False, "timeout"
        except Exception as exc:
            return False, type(exc).__name__

    def _qps_nolock(self) -> float:
        now = time.monotonic()
        cutoff = now - 1.0
        while self._buckets and self._buckets[0][0] < cutoff:
            self._buckets.popleft()
        return float(sum(b[1] for b in self._buckets))

    def _supervise(self) -> None:
        stop_deadline = None
        stopped_at = None
        while True:
            alive = any(t.is_alive() for t in self._threads)
            left = self._end - time.monotonic()
            should_stop = self._stop.is_set() or left <= 0
            if should_stop and stop_deadline is None:
                stop_deadline = time.monotonic() + 1.5
                stopped_at = min(time.monotonic(), self._end)
            if should_stop:
                if not alive or (stop_deadline and time.monotonic() > stop_deadline):
                    break
                time.sleep(0.05)
                continue
            with self._lock:
                recent = list(self._recent)
                snap = {
                    "running": True,
                    "total": self.total,
                    "success": self.success,
                    "fail": self.fail,
                    "tx": self.bytes_tx,
                    "qps": self._qps_nolock(),
                    "avg": (sum(recent) / len(recent)) if recent else 0.0,
                    "active": sum(1 for t in self._threads if t.is_alive()),
                    "progress": min(1.0, (time.monotonic() - self._t0) / max(0.1, self.config["duration"])),
                    "last_error": self.last_error,
                }
            self.on_snapshot(snap)
            time.sleep(0.2)

        self._stop.set()
        deadline = time.monotonic() + 1.0
        for t in self._threads:
            remain = deadline - time.monotonic()
            if remain <= 0:
                break
            t.join(timeout=min(remain, 0.3))
        self.running = False
        with self._lock:
            lats = list(self.latencies)
            report = {
                "target": self.config["target"],
                "protocol": self.config["protocol"],
                "duration": max(0.0, (stopped_at or time.monotonic()) - self._t0),
                "total": self.total,
                "success": self.success,
                "fail": self.fail,
                "avg": (sum(lats) / len(lats)) if lats else 0.0,
                "p50": _percentile(lats, 50),
                "p90": _percentile(lats, 90),
                "p99": _percentile(lats, 99),
                "traffic_mb": self.bytes_tx / 1024 / 1024,
                "bytes_tx": self.bytes_tx,
                "rate_limit": self.config["rate"],
                "errors": dict(self.errors),
            }
        self.on_report(report)


class HeadlessMultiStressRunner:
    """Multi-target stress orchestrator compatible with FlowBench's report schema."""

    def __init__(self, plugin_lookup: Optional[Callable[[str], Any]] = None,
                 lifecycle_hooks: Optional[Dict[str, Callable]] = None):
        self._plugin_lookup = plugin_lookup
        self._hooks = lifecycle_hooks or {}
        self._lock = threading.RLock()
        self.running = False
        self.current_run_id: Optional[str] = None
        self.active_configs: List[Dict[str, Any]] = []
        self.engines_used: List[str] = []
        self._children: List[Tuple[int, Any, Dict[str, Any]]] = []
        self._snaps: Dict[int, Tuple[Dict[str, Any], Dict[str, Any]]] = {}
        self._reports: Dict[int, Dict[str, Any]] = {}
        self._last_snapshot: Optional[Dict[str, Any]] = None
        self._last_report: Optional[Dict[str, Any]] = None
        self._history: deque = deque(maxlen=50)
        self._done_event = threading.Event()
        self._done_event.set()
        self._last_metrics_dispatch = 0.0
        self._stop_requested = False
        self._expected_reports = 0

    def _start_child(self, run_id: str, idx: int, validated: Dict[str, Any], engine_mode: str):
        proto = validated["protocol"]

        def on_snap(data, rid=run_id, i=idx, cfg=validated):
            self._on_child_snapshot(rid, i, cfg, data)

        def on_rep(data, rid=run_id, i=idx):
            self._on_child_report(rid, i, data)

        if engine_mode == "rust" and proto not in NATIVE_PROTOCOLS:
            raise RuntimeError(
                f"Native Rust engine ('rust') only supports {sorted(NATIVE_PROTOCOLS)}, not {proto!r}."
            )

        if engine_mode != "python" and proto in NATIVE_PROTOCOLS:
            binary = find_native_engine_binary()
            if binary:
                try:
                    from agent.engine_bridge import RustStressJob
                    native_cfg = {
                        "target": str(validated["target"]),
                        "protocol": proto,
                        "url": str(validated.get("url") or ""),
                        "port": int(validated.get("port") or (443 if proto == "HTTPS" else 80)),
                        "rate": float(validated["rate"]),
                        "duration": float(validated["duration"]),
                        "threads": int(validated["threads"]),
                        "packet_size": int(validated["packet_size"]),
                        "timeout": int(validated["timeout"]),
                        "headers": validated.get("headers") if isinstance(validated.get("headers"), dict) else None,
                    }
                    job = RustStressJob(native_cfg, on_snap, on_rep, binary)
                    if job.start():
                        return job, "native"
                except Exception:
                    pass
            if engine_mode == "rust":
                raise RuntimeError(
                    "Native Rust engine ('rust') was requested, but flowbench-engine could not be found or started."
                )

        job = _SingleTargetPythonJob(validated, on_snap, on_rep, plugin_lookup=self._plugin_lookup)
        if not job.start():
            raise RuntimeError(f"Failed to start Python worker for {validated['target']}")
        return job, "python"

    def start(self, configs: List[Dict[str, Any]], engine_mode: str = "auto") -> str:
        if isinstance(configs, dict):
            configs = [configs]
        if not configs:
            raise ValueError("At least one target config is required")
        mode = str(engine_mode or "auto").strip().lower()
        if mode not in ("auto", "rust", "python"):
            mode = "auto"

        validated_configs = [_validate_target_config(c) for c in configs]
        if mode == "rust":
            for cfg in validated_configs:
                if cfg["protocol"] not in NATIVE_PROTOCOLS:
                    raise RuntimeError(
                        f"Native Rust engine ('rust') only supports {sorted(NATIVE_PROTOCOLS)}, "
                        f"not {cfg['protocol']!r}."
                    )

        with self._lock:
            if self.running:
                raise RuntimeError("A stress test is already running; stop it before starting another.")
            run_id = uuid.uuid4().hex[:12]
            self.running = True
            self.current_run_id = run_id
            self.active_configs = [dict(c) for c in validated_configs]
            self.engines_used = []
            self._children = []
            self._snaps = {}
            self._reports = {}
            self._last_snapshot = None
            self._stop_requested = False
            self._expected_reports = len(validated_configs)
            self._done_event.clear()

        on_start = self._hooks.get("on_test_start")
        if callable(on_start):
            try:
                on_start(validated_configs)
            except Exception:
                pass

        started: List[Tuple[int, Any, Dict[str, Any]]] = []
        aborted = False
        try:
            for idx, cfg in enumerate(validated_configs):
                with self._lock:
                    if self._stop_requested or self.current_run_id != run_id:
                        aborted = True
                        break
                child, eng = self._start_child(run_id, idx, cfg, mode)
                with self._lock:
                    started.append((idx, child, dict(cfg)))
                    self._children = list(started)
                    self.engines_used.append(eng)
                    if self._stop_requested or self.current_run_id != run_id:
                        aborted = True
                        break
            if aborted:
                final_report = None
                with self._lock:
                    self._expected_reports = len(started)
                    if self.running and self.current_run_id == run_id:
                        if self._expected_reports == 0:
                            self.running = False
                            self._children = []
                            self._snaps = {}
                            self._done_event.set()
                            aborted_empty = True
                        elif len(self._reports) >= self._expected_reports:
                            final_report = self._finalize_nolock()
                            aborted_empty = False
                        else:
                            aborted_empty = False
                for _idx, child, _cfg in started:
                    try:
                        child.stop()
                    except Exception:
                        pass
                if aborted_empty:
                    on_abort = self._hooks.get("on_test_aborted")
                    if callable(on_abort):
                        try:
                            on_abort()
                        except Exception:
                            pass
                if final_report is not None:
                    on_end = self._hooks.get("on_test_end")
                    if callable(on_end):
                        try:
                            on_end(final_report)
                        except Exception:
                            pass
            return run_id
        except Exception:
            for _idx, child, _cfg in started:
                try:
                    child.stop()
                except Exception:
                    pass
            with self._lock:
                if self.current_run_id == run_id:
                    self.running = False
                    self.current_run_id = None
                    self._children = []
                    self._expected_reports = 0
                    self._done_event.set()
            on_abort = self._hooks.get("on_test_aborted")
            if callable(on_abort):
                try:
                    on_abort()
                except Exception:
                    pass
            raise

    def stop(self, wait_timeout: float = 5.0) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._stop_requested = True
            children = list(self._children)
            was_running = self.running
        if not was_running:
            return self.latest_report()
        for _idx, child, _cfg in children:
            try:
                child.stop()
            except Exception:
                pass
        self._done_event.wait(timeout=max(0.5, float(wait_timeout)))
        return self.latest_report()

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._done_event.wait(timeout=timeout)

    def _on_child_snapshot(self, run_id: str, idx: int, cfg: Dict[str, Any], snap: Dict[str, Any]) -> None:
        agg = None
        should_dispatch = False
        with self._lock:
            if not self.running or self.current_run_id != run_id:
                return
            self._snaps[idx] = (dict(snap), dict(cfg))
            agg = self._build_aggregate_nolock()
            self._last_snapshot = agg
            now = time.monotonic()
            if now - self._last_metrics_dispatch >= 0.45:
                self._last_metrics_dispatch = now
                should_dispatch = True
        if should_dispatch and agg is not None:
            dispatch = self._hooks.get("dispatch_metrics")
            if callable(dispatch):
                try:
                    dispatch(agg)
                except Exception:
                    pass

    def _on_child_report(self, run_id: str, idx: int, report: Dict[str, Any]) -> None:
        final_report = None
        with self._lock:
            if not self.running or self.current_run_id != run_id:
                return
            clean = dict(report) if isinstance(report, dict) else {}
            clean.pop("engine_error", None)
            self._reports[idx] = clean
            expected = self._expected_reports or len(self.active_configs)
            if len(self._reports) >= expected:
                final_report = self._finalize_nolock()
        if final_report is not None:
            on_end = self._hooks.get("on_test_end")
            if callable(on_end):
                try:
                    on_end(final_report)
                except Exception:
                    pass

    def _build_aggregate_nolock(self) -> Dict[str, Any]:
        items = [self._snaps[i] for i in sorted(self._snaps)]
        targets = []
        last_err = ""
        for d, c in items:
            targets.append({
                "host": c.get("target", "?"),
                "total": int(d.get("total", 0)),
                "success": int(d.get("success", 0)),
                "fail": int(d.get("fail", 0)),
                "qps": float(d.get("qps", 0.0)),
                "avg": float(d.get("avg", 0.0)),
                "tx": int(d.get("tx", 0)),
            })
            if d.get("last_error"):
                last_err = str(d["last_error"])
        denom = sum(max(1, t["total"]) for t in targets) or 1
        return {
            "running": self.running,
            "run_id": self.current_run_id,
            "total": sum(t["total"] for t in targets),
            "success": sum(t["success"] for t in targets),
            "fail": sum(t["fail"] for t in targets),
            "tx": sum(t["tx"] for t in targets),
            "qps": sum(t["qps"] for t in targets),
            "avg": sum(t["avg"] * max(1, t["total"]) for t in targets) / denom,
            "active": sum(int(d.get("active", 0)) for d, _ in items),
            "progress": min((float(d.get("progress", 0.0)) for d, _ in items), default=0.0),
            "last_error": last_err,
            "targets": targets,
        }

    def _finalize_nolock(self) -> Dict[str, Any]:
        rs = [self._reports[i] for i in sorted(self._reports)]
        total = sum(int(r.get("total", 0)) for r in rs)
        tw = total or 1

        def wavg(key: str) -> float:
            return sum(float(r.get(key, 0.0)) * int(r.get("total", 0)) for r in rs) / tw

        errors: Dict[str, int] = {}
        for r in rs:
            for k, v in (r.get("errors") or {}).items():
                errors[str(k)] = errors.get(str(k), 0) + int(v)
        single = len(rs) == 1
        protos = {str(r.get("protocol", "")) for r in rs if r.get("protocol")}
        report = {
            "run_id": self.current_run_id,
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "engines": list(self.engines_used),
            "target": rs[0].get("target", "") if single else str(len(rs)),
            "protocol": next(iter(protos)) if len(protos) == 1 else ("MIX" if protos else ""),
            "duration": max((float(r.get("duration", 0.0)) for r in rs), default=0.0),
            "total": total,
            "success": sum(int(r.get("success", 0)) for r in rs),
            "fail": sum(int(r.get("fail", 0)) for r in rs),
            "avg": wavg("avg"),
            "p50": wavg("p50"),
            "p90": wavg("p90"),
            "p99": wavg("p99"),
            "traffic_mb": sum(float(r.get("traffic_mb", 0.0)) for r in rs),
            "bytes_tx": sum(int(r.get("bytes_tx", 0)) for r in rs),
            "rate_limit": sum(float(r.get("rate_limit", 0.0)) for r in rs),
            "errors": errors,
            "targets": [{
                "target": r.get("target", ""),
                "protocol": r.get("protocol", ""),
                "duration": float(r.get("duration", 0.0)),
                "total": int(r.get("total", 0)),
                "success": int(r.get("success", 0)),
                "fail": int(r.get("fail", 0)),
                "avg": float(r.get("avg", 0.0)),
                "p50": float(r.get("p50", 0.0)),
                "p90": float(r.get("p90", 0.0)),
                "p99": float(r.get("p99", 0.0)),
                "bytes_tx": int(r.get("bytes_tx", 0)),
                "rate_limit": float(r.get("rate_limit", 0.0)),
                "errors": dict(r.get("errors") or {}),
            } for r in rs],
        }
        self._last_report = report
        self._history.append(report)
        self.running = False
        self._children = []
        self._snaps = {}
        self._done_event.set()
        return report

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "running": self.running,
                "run_id": self.current_run_id,
                "engines": list(self.engines_used),
                "active_configs": list(self.active_configs) if self.running else [],
                "snapshot": dict(self._last_snapshot) if self._last_snapshot else None,
                "latest_report": dict(self._last_report) if self._last_report else None,
            }

    def latest_report(self, run_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            if run_id:
                for item in reversed(self._history):
                    if item.get("run_id") == run_id:
                        return dict(item)
                return None
            return dict(self._last_report) if self._last_report else None

    def report_history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in reversed(self._history)]
