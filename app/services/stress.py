"""压力测试引擎：多线程 worker + 令牌桶限速，支持 HTTP/HTTPS/TCP/UDP/ICMP，多目标并行。"""
import socket
import statistics
import threading
import time
import math
from collections import deque

import requests
from PySide6.QtCore import QObject, QTimer, Signal

from app.services.rate_limiter import TokenBucket

try:  # 抑制 HTTPS verify=False 产生的大量警告
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except Exception:
    pass


def _percentile(data, p):
    if not data:
        return 0.0
    try:
        qs = statistics.quantiles(data, n=100)
        return qs[min(99, max(0, p - 1))]
    except Exception:
        return data[len(data) // 2]


# 错误码 -> 异常特征映射（引擎只存错误码，界面层负责按语言翻译）
_ERR_CODES = {
    "refused": "refused",
    "reset by peer": "reset",
    # Connection-refused errors on Windows carry the socket timeout phrase
    # ("A connection attempt failed ... timed out"); classify them before the
    # generic "timed out" key so they are reported as refused, not timeout.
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


def _classify_conn_error(e) -> str:
    """把 requests 连接异常归类为稳定错误码。"""
    s = str(e).lower()
    for k, code in _ERR_CODES.items():
        if k in s:
            return code
    return "conn"


# Stable errno -> UI error code. Windows WSABASEERR values (10054/10060/10061/...)
# and POSIX ECONNRESET/ETIMEDOUT/ECONNREFUSED/EHOSTUNREACH/ENETUNREACH share the
# same lower 6 bits once the 10000 offset is removed, so one table covers both.
_ERRNO_CODES = {
    54: "reset",      # ECONNRESET / WSAECONNRESET
    60: "timeout",    # ETIMEDOUT / WSAETIMEDOUT
    61: "refused",    # ECONNREFUSED / WSAECONNREFUSED
    65: "unreachable",  # EHOSTUNREACH / WSAEHOSTUNREACH
    51: "unreachable",  # ENETUNREACH / WSAENETUNREACH
    113: "unreachable", # EHOSTUNREACH (Linux)
    101: "unreachable", # ENETUNREACH (Linux)
    111: "refused",   # ECONNREFUSED (Linux)
    110: "timeout",   # ETIMEDOUT (Linux)
    104: "reset",     # ECONNRESET (Linux)
}


def _oserr_str(e) -> str:
    """把 socket OSError 归类为稳定错误码。"""
    # Prefer the numeric errno: on non-English Windows the message text is
    # localized, so substring matching alone misses refused/timeout errors.
    eno = getattr(e, "errno", None)
    if isinstance(eno, int):
        code = _ERRNO_CODES.get(eno)
        if code is None and eno >= 10000:
            code = _ERRNO_CODES.get(eno - 10000)  # WSABASEERR offset
        if code:
            return code
    s = str(e).lower()
    for k, code in _ERR_CODES.items():
        if k in s:
            return code
    if eno:
        return f"errno_{eno}"
    return "conn"


def _http_req_bytes(r) -> int:
    """估算一次 HTTP 请求实际发送的字节数（请求行 + 头 + 体）。"""
    try:
        req = r.request
        n = len(req.method) + len(req.url) + 12  # "GET url HTTP/1.1\r\n\r\n"
        for k, v in (req.headers or {}).items():
            n += len(k) + len(str(v)) + 4        # "Key: Value\r\n"
        body = req.body
        if body:
            if isinstance(body, str):
                body = body.encode("utf-8")
            n += len(body)
        return n
    except Exception:
        return 0


class StressEngine(QObject):
    snapshot = Signal(dict)      # 周期性实时统计
    report_ready = Signal(dict)  # 结束后的汇总报告
    ready = Signal()             # 所有 worker 线程已启动

    def __init__(self):
        super().__init__()
        self.running = False
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._resume_event = threading.Event()
        self._resume_event.set()
        self._reset()

    def _reset(self):
        self.total = 0
        self.success = 0
        self.fail = 0
        self.bytes_tx = 0           # 累计发送字节数
        self.latencies = []          # 采样延迟 ms
        self._recent = deque(maxlen=400)
        self._buckets = deque()      # [t, count] 100ms 桶
        self._lock = threading.Lock()
        self.config = None
        self._t0 = 0.0
        self._end = 0.0
        self._bucket = None
        self._paused_total = 0.0
        self._pause_started = None
        self._paused.clear()
        self._resume_event.set()
        self._threads = []
        self.errors = {}             # 失败原因 -> 次数
        self.last_error = ""         # 最近一次失败原因
        self._start_event = threading.Event()  # 线程同步启动屏障

    @property
    def paused(self) -> bool:
        return bool(self.running and self._paused.is_set())

    def pause(self) -> bool:
        if not self.running or self._stop.is_set():
            return False
        with self._lock:
            if self._pause_started is None:
                self._pause_started = time.monotonic()
            self._paused.set()
            self._resume_event.clear()
        return True

    def resume(self) -> bool:
        if not self.running or self._stop.is_set():
            return False
        with self._lock:
            if self._pause_started is not None:
                dt = max(0.0, time.monotonic() - self._pause_started)
                self._paused_total += dt
                self._end += dt
                self._pause_started = None
            self._paused.clear()
            if self._bucket is not None:
                self._bucket.reset_after_pause()
            self._resume_event.set()
        return True

    def _effective_elapsed_nolock(self, now: float) -> float:
        if self._t0 <= 0.0:
            return 0.0
        extra = max(0.0, now - self._pause_started) if self._pause_started is not None else 0.0
        return max(0.0, (now - self._t0) - self._paused_total - extra)

    def _remaining_nolock(self, now: float) -> float:
        if self._end <= 0.0:
            return 0.0
        if self._pause_started is not None:
            return max(0.0, self._end - self._pause_started)
        return max(0.0, self._end - now)

    def start(self, config: dict) -> bool:
        """启动压测。线程创建在后台线程执行，ready 信号表示所有 worker 已就绪。"""
        if self.running or not isinstance(config, dict):
            return False
        required = ("target", "protocol", "threads", "rate", "duration",
                    "packet_size", "timeout")
        if any(key not in config for key in required):
            return False
        try:
            numeric = {
                "threads": int(config["threads"]),
                "rate": float(config["rate"]),
                "duration": float(config["duration"]),
                "packet_size": int(config["packet_size"]),
                "timeout": float(config["timeout"]),
            }
        except (TypeError, ValueError, OverflowError):
            return False
        if (any(isinstance(config[key], bool) for key in numeric)
                or not math.isfinite(numeric["rate"])
                or not math.isfinite(numeric["duration"])
                or not math.isfinite(numeric["timeout"])
                or numeric["threads"] < 1 or numeric["rate"] <= 0
                or numeric["duration"] <= 0 or numeric["packet_size"] < 1
                or numeric["timeout"] <= 0):
            return False
        config = dict(config)
        config.update(numeric)
        self._reset()
        self.config = config
        self._stop.clear()
        # Clear before handing off to the launcher.  Clearing inside the
        # launcher races with an immediate stop() call and can resurrect a
        # task the user already cancelled.
        self._start_event.clear()
        self.running = True
        threading.Thread(target=self._launch_workers, args=(config,), daemon=True).start()
        return True

    def _launch_workers(self, config):
        """在后台线程中创建并启动所有 worker，尽早开始发送快照让UI响应。"""
        bucket = TokenBucket(config["rate"])
        self._bucket = bucket
        self._threads = []
        # Set the timing origin before workers are released so a short test
        # cannot expire while the launcher is still constructing threads.
        self._t0 = time.monotonic()
        self._end = self._t0 + config["duration"]
        # 创建所有线程（它们会在 _start_event 处等待）
        for _ in range(config["threads"]):
            t = threading.Thread(target=self._worker, args=(config, bucket), daemon=True)
            t.start()
            self._threads.append(t)
        # 所有线程已创建完成，放行所有 worker 统一开始
        self._start_event.set()
        self.ready.emit()
        # Start supervision only after the worker list is complete; otherwise
        # the supervisor can observe an empty list and end a short job early.
        threading.Thread(target=self._supervise, daemon=True).start()

    def stop(self):
        self._stop.set()
        self._start_event.set()  # 防止线程在等待启动事件时卡住
        self._resume_event.set()  # 唤醒处于暂停状态的 worker 线程

    # ---------- 内部 ----------

    @staticmethod
    def _lookup_plugin_protocol(proto: str):
        """查询插件注册的自定义协议 handler；延迟导入避免循环依赖。"""
        try:
            from app.services.plugins import plugin_manager
            return plugin_manager.protocol_handler(proto)
        except Exception:
            return None

    def _worker(self, c, bucket):
        proto = c["protocol"]
        # 插件协议：worker 启动时查一次 handler（局部变量，各线程独立）
        plugin_handler = None
        if proto not in ("HTTP", "HTTPS", "TCP", "UDP", "ICMP"):
            plugin_handler = self._lookup_plugin_protocol(proto)
            if plugin_handler is None:
                # 协议未注册（插件被删）：本 worker 全部计为失败并快速退出
                with self._lock:
                    self.fail += 1
                    self.errors["unknown_protocol"] = self.errors.get("unknown_protocol", 0) + 1
                return
        session = None
        if proto in ("HTTP", "HTTPS"):
            session = requests.Session()
            session.trust_env = False
        st = {"sock": None}
        payload = b"X" * max(1, c["packet_size"])
        timeout = c["timeout"] / 1000.0

        # 等待所有线程就绪后统一开始（同步屏障）；等待期间也要响应停止信号，
        # 防止 stop() 先于 _launch_workers 的 clear() 执行时线程永久阻塞
        while not self._start_event.wait(timeout=0.2):
            if self._stop.is_set():
                if session:
                    session.close()
                return
        # 如果在等待期间收到了停止信号，直接退出
        if self._stop.is_set():
            if session:
                session.close()
            return

        while not self._stop.is_set():
            if self._paused.is_set():
                self._resume_event.wait(timeout=0.1)
                continue
            with self._lock:
                if self._remaining_nolock(time.monotonic()) <= 0:
                    break
            if not bucket.acquire(0.2):
                continue
            if self._stop.is_set() or self._paused.is_set():
                continue
            t1 = time.monotonic()
            ok = False
            err = None
            nbytes = 0  # 本次请求实际发送的字节数
            try:
                # Redirects are never followed: they can point anywhere, and
                # the load must stay on the authorized host (as in the native
                # engine and the agent worker).
                if proto == "HTTP":
                    with session.get(c["url"], timeout=timeout,
                                     headers=c.get("headers"),
                                     allow_redirects=False) as r:
                        ok = r.status_code < 400
                        nbytes = _http_req_bytes(r)
                        if not ok:
                            err = f"HTTP {r.status_code}"
                elif proto == "HTTPS":
                    with session.get(c["url"], timeout=timeout,
                                     headers=c.get("headers"), verify=False,
                                     allow_redirects=False) as r:
                        ok = r.status_code < 400
                        nbytes = _http_req_bytes(r)
                        if not ok:
                            err = f"HTTP {r.status_code}"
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
                    # 插件自定义协议：handler 在 worker 线程执行，异常归为失败
                    if plugin_handler is None:
                        raise RuntimeError(f"unknown protocol: {proto}")
                    ok, err, nbytes = plugin_handler(c, timeout, st)
                    ok = bool(ok)
                    nbytes = max(0, int(nbytes or 0))
            except requests.exceptions.Timeout:
                err = "timeout"
            except requests.exceptions.ConnectionError as e:
                err = _classify_conn_error(e)
            except Exception as e:
                err = type(e).__name__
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
                if len(self.latencies) < 100000 and self.total % 5 == 0:
                    self.latencies.append(dt)
                now = time.monotonic()
                if self._buckets and now - self._buckets[-1][0] < 0.1:
                    self._buckets[-1][1] += 1
                else:
                    self._buckets.append([now, 1])
                    cutoff = now - 1.0
                    while self._buckets and self._buckets[0][0] < cutoff:
                        self._buckets.popleft()

        if session:
            session.close()
        if st["sock"]:
            try:
                st["sock"].close()
            except OSError:
                pass

    def _tcp_once(self, c, payload, timeout, st):
        try:
            if st["sock"] is None:
                st["sock"] = socket.create_connection((c["target"], c["port"]), timeout=timeout)
            st["sock"].sendall(payload)
            try:
                st["sock"].recv(1)
            except socket.timeout:
                pass
            return True, None
        except OSError as e:
            if st["sock"]:
                try:
                    st["sock"].close()
                except OSError:
                    pass
                st["sock"] = None
            return False, _oserr_str(e)

    def _udp_once(self, c, payload, timeout):
        # Resolve both address families so bracketed/unbracketed IPv6 targets
        # work the same way as TCP and HTTP targets.
        try:
            infos = socket.getaddrinfo(c["target"], c["port"], socket.AF_UNSPEC,
                                       socket.SOCK_DGRAM)
        except OSError as e:
            return False, _oserr_str(e)
        last_error = None
        for family, socktype, proto, _canonname, sockaddr in infos:
            try:
                with socket.socket(family, socktype, proto) as s:
                    s.settimeout(timeout)
                    s.sendto(payload, sockaddr)
                return True, None
            except OSError as e:
                last_error = e
        return False, _oserr_str(last_error) if last_error else "conn"

    def _icmp_once(self, c, timeout):
        try:
            from icmplib import ping
            r = ping(c["target"], count=1, timeout=timeout, privileged=False)
            return r.is_alive, None if r.is_alive else "icmp_dead"
        except Exception as e:
            return False, type(e).__name__

    def _qps(self):
        with self._lock:
            if not self._buckets:
                return 0.0
            now = time.monotonic()
            cutoff = now - 1.0
            while self._buckets and self._buckets[0][0] < cutoff:
                self._buckets.popleft()
            return float(sum(b[1] for b in self._buckets))

    def _supervise(self):
        poll_interval = 0.1  # 更频繁的检测间隔，UI更流畅、停止响应更快
        stop_deadline = None
        stopped_at = None
        while True:
            alive = any(t.is_alive() for t in self._threads)
            now = time.monotonic()
            with self._lock:
                is_paused = self._paused.is_set()
                left = self._remaining_nolock(now)
                elapsed = self._effective_elapsed_nolock(now)
            should_stop = self._stop.is_set() or (not is_paused and left <= 0)
            if should_stop and stop_deadline is None:
                # 刚进入停止阶段：设置总等待截止时间（1.5秒后放弃等待）
                stop_deadline = time.monotonic() + 1.5
                # The test window ends here (or at the planned end); the
                # time spent waiting for in-flight requests is not test time.
                stopped_at = min(elapsed, float(self.config["duration"]))
            if should_stop:
                if not alive or (stop_deadline and time.monotonic() > stop_deadline):
                    break
                # 等待线程退出阶段：缩短轮询间隔，不再发快照
                time.sleep(0.05)
                continue
            with self._lock:
                recent = list(self._recent)
                is_paused = self._paused.is_set()
                elapsed = self._effective_elapsed_nolock(time.monotonic())
                dur = max(0.1, float(self.config["duration"]))
                snap = {
                    "running": True,
                    "paused": is_paused,
                    "elapsed": min(elapsed, dur),
                    "duration": float(self.config["duration"]),
                    "total": self.total,
                    "success": self.success,
                    "fail": self.fail,
                    "tx": self.bytes_tx,
                    "qps": 0.0 if is_paused else self._qps_nolock(),
                    "avg": (sum(recent) / len(recent)) if recent else 0.0,
                    "active": 0 if is_paused else sum(1 for t in self._threads if t.is_alive()),
                    "progress": min(1.0, elapsed / dur),
                    "last_error": self.last_error,
                }
            self.snapshot.emit(snap)
            time.sleep(poll_interval)
        # 结束：快速等待worker退出（daemon线程，1秒总超时足够）
        self._stop.set()
        self._resume_event.set()
        deadline = time.monotonic() + 1.0
        for t in self._threads:
            remain = deadline - time.monotonic()
            if remain <= 0:
                break
            t.join(timeout=min(remain, 0.3))
        self.running = False
        self._paused.clear()
        with self._lock:
            lats = list(self.latencies)
            final_dur = stopped_at if stopped_at is not None else self._effective_elapsed_nolock(time.monotonic())
            report = {
                "target": self.config["target"],
                "protocol": self.config["protocol"],
                "duration": max(0.0, final_dur),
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
        self.report_ready.emit(report)

    def _qps_nolock(self):
        if not self._buckets:
            return 0.0
        now = time.monotonic()
        cutoff = now - 1.0
        while self._buckets and self._buckets[0][0] < cutoff:
            self._buckets.popleft()
        return float(sum(b[1] for b in self._buckets))


# ---------------------------------------------------------------------------
# Native (Rust) engine selection for local stress runs
# ---------------------------------------------------------------------------
# The native engine (engine/, driven through agent.engine_bridge) runs the hot
# path for HTTP/HTTPS/TCP targets. UDP, ICMP and plugin protocols stay on the
# Python StressEngine, and a missing/incompatible binary falls back to it too,
# so local runs never fail just because the native engine is unavailable.

# Desktop TCP keeps the Python engine: its per-thread connection reuse avoids
# the port exhaustion a new connection per request would cause at the high QPS
# the desktop allows. The agent (capped, per-request Python worker) runs TCP
# natively too.
NATIVE_PROTOCOLS = {"HTTP", "HTTPS"}


def _engine_mode():
    try:
        from app.services.settings import settings
        mode = str(getattr(settings, "engine", "auto") or "auto").strip().lower()
    except Exception:
        mode = "auto"
    return mode if mode in ("auto", "rust", "python") else "auto"


def _valid_native_config(config):
    """The same gate StressEngine.start applies, so the native path only runs a
    config the Python path would also accept."""
    if not isinstance(config, dict):
        return False
    required = ("target", "protocol", "threads", "rate", "duration",
                "packet_size", "timeout")
    if any(key not in config for key in required):
        return False
    numeric = ("threads", "rate", "duration", "packet_size", "timeout")
    if any(isinstance(config[key], bool) for key in numeric):
        return False
    try:
        threads = int(config["threads"])
        rate = float(config["rate"])
        duration = float(config["duration"])
        packet_size = int(config["packet_size"])
        timeout = float(config["timeout"])
    except (TypeError, ValueError, OverflowError):
        return False
    if (not math.isfinite(rate) or not math.isfinite(duration)
            or not math.isfinite(timeout) or threads < 1 or rate <= 0
            or duration <= 0 or packet_size < 1 or timeout <= 0):
        return False
    proto = str(config.get("protocol", "")).upper()
    if proto in ("HTTP", "HTTPS") and not str(config.get("url") or "").strip():
        return False
    if proto == "TCP":
        try:
            port = int(config.get("port"))
        except (TypeError, ValueError):
            return False
        if not (1 <= port <= 65535):
            return False
    return True


def _native_config(config):
    proto = str(config.get("protocol", "")).upper()
    try:
        port = int(config.get("port"))
    except (TypeError, ValueError):
        port = -1
    if not (1 <= port <= 65535):
        port = 443 if proto == "HTTPS" else 80
    headers = config.get("headers")
    if not isinstance(headers, dict):
        headers = None
    return {
        "target": str(config.get("target", "")),
        "protocol": proto,
        "url": str(config.get("url", "")),
        "port": port,
        "rate": float(config["rate"]),
        "duration": float(config["duration"]),
        "threads": int(config["threads"]),
        "packet_size": int(config["packet_size"]),
        "timeout": int(float(config["timeout"])),
        "headers": headers,
    }


class _AdaptiveStressEngine(QObject):
    """Runs one HTTP/HTTPS/TCP target on the native engine, falling back to the
    in-process Python StressEngine when the binary is missing or fails to start.

    It exposes the same signals and start/stop/config/_idx surface as
    StressEngine, so MultiStressEngine drives it identically.
    """

    snapshot = Signal(dict)
    report_ready = Signal(dict)
    ready = Signal()

    def __init__(self, require_native=False):
        super().__init__()
        self.config = None
        self.running = False
        self._idx = 0
        self._require_native = require_native
        self._job = None       # RustStressJob when native
        self._impl = None      # StressEngine when falling back

    def start(self, config) -> bool:
        if self._job is not None or self._impl is not None:
            return False
        self.config = dict(config) if isinstance(config, dict) else config
        if _valid_native_config(config) and self._start_native(config):
            return True
        if self._require_native:
            return False
        return self._start_python(config)

    def _start_native(self, config):
        try:
            from agent.engine_bridge import RustStressJob, find_engine_binary
        except Exception:
            return False
        binary = find_engine_binary()
        if not binary:
            return False
        job = RustStressJob(_native_config(config), self._on_native_snapshot,
                            self._on_native_report, binary)
        if not job.start():
            return False
        self._job = job
        # The job may already have reported (an engine that died right after
        # taking it), and that report cleared running; do not set it back.
        self.running = bool(job.running)
        # Emit ready after start() returns, on the GUI thread, so the parent has
        # finished registering this child (mirrors StressEngine's async ready).
        QTimer.singleShot(0, self.ready.emit)
        return True

    def _start_python(self, config):
        impl = StressEngine()
        impl.snapshot.connect(self.snapshot)
        impl.report_ready.connect(self.report_ready)
        impl.report_ready.connect(lambda _r: setattr(self, "running", False))
        impl.ready.connect(self.ready)
        if impl.start(config):
            self._impl = impl
            self.running = True
            return True
        return False

    @property
    def paused(self) -> bool:
        if self._job is not None:
            return bool(getattr(self._job, "paused", False))
        if self._impl is not None:
            return bool(getattr(self._impl, "paused", False))
        return False

    def pause(self) -> bool:
        if self._job is not None and hasattr(self._job, "pause"):
            return bool(self._job.pause())
        if self._impl is not None and hasattr(self._impl, "pause"):
            return bool(self._impl.pause())
        return False

    def resume(self) -> bool:
        if self._job is not None and hasattr(self._job, "resume"):
            return bool(self._job.resume())
        if self._impl is not None and hasattr(self._impl, "resume"):
            return bool(self._impl.resume())
        return False

    def stop(self):
        if self._job is not None:
            self._job.stop()
        elif self._impl is not None:
            self._impl.stop()

    def _on_native_snapshot(self, data):
        self.snapshot.emit(data)

    def _on_native_report(self, data):
        self.running = False
        if isinstance(data, dict):
            data.pop("engine_error", None)
        self.report_ready.emit(data)


def make_child_engine(config):
    """Pick the engine for one target: native for HTTP/HTTPS/TCP when enabled,
    otherwise the Python StressEngine (UDP/ICMP/plugin protocols, or the
    ``python`` engine mode)."""
    mode = _engine_mode()
    proto = str((config or {}).get("protocol", "")).upper()
    if mode != "python" and proto in NATIVE_PROTOCOLS:
        return _AdaptiveStressEngine(require_native=(mode == "rust"))
    return StressEngine()


class MultiStressEngine(QObject):
    """多目标管理器：每个目标一个独立 StressEngine，聚合实时统计与汇总报告。

    start() 接受 dict（单目标，兼容协同模式）或 list[dict]（多目标并行）。
    """

    snapshot = Signal(dict)      # 聚合实时统计（含分目标明细 targets）
    report_ready = Signal(dict)  # 聚合汇总报告（含分目标明细 targets）
    started = Signal()           # 所有 worker 线程已启动
    stopping = Signal()          # 收到停止信号，等待 worker 退出
    paused_changed = Signal(bool)  # 暂停/恢复状态变化

    def __init__(self):
        super().__init__()
        self.running = False
        self._is_paused = False
        self._children = []
        self._snaps = {}
        self._reports = {}
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._emit_aggregate)
        self._first_snap_emitted = False

    @property
    def paused(self) -> bool:
        return bool(self.running and self._is_paused)

    def start(self, configs) -> bool:
        if isinstance(configs, dict):
            configs = [configs]
        if self.running or not configs:
            return False
        # 插件生命周期：压测开始
        try:
            from app.services.plugins import plugin_manager
            plugin_manager.notify_test_start(configs)
        except Exception:
            pass
        self._children = []
        self._snaps = {}
        self._reports = {}
        self._first_snap_emitted = False
        self._is_paused = False
        self._ready_count = 0
        self._expected = len(configs)
        all_ok = False
        for i, c in enumerate(configs):
            e = make_child_engine(c)
            e._idx = i
            e.snapshot.connect(lambda d, e=e: self._on_child_snap(e, d))
            e.report_ready.connect(lambda r, e=e: self._on_child_report(e, r))
            e.ready.connect(self._on_child_ready)
            # 先连接信号再启动，避免 ready 信号在 connect 前发出
            if e.start(c):
                self._children.append(e)
                all_ok = True
            else:
                # Starting only a prefix of a multi-target job leaves those
                # workers running while the UI reports failure. Roll back
                # every child already launched and ignore their late signals.
                for child in self._children:
                    child.stop()
                self._children = []
                self._snaps = {}
                self._reports = {}
                self.running = False
                self._timer.stop()
                return False
        if not all_ok:
            self.running = False
            return False
        self.running = True
        self._timer.start()
        # started 信号将在所有子引擎 ready 后通过 _on_child_ready 发出
        return True

    def _on_child_ready(self):
        """每个子引擎 worker 全部启动后调用；全部就绪时 emit started。"""
        if not self.running:
            return
        self._ready_count += 1
        if self._ready_count >= len(self._children):
            self.started.emit()

    def pause(self) -> bool:
        if not self.running or self._is_paused:
            return False
        running_children = [e for e in self._children if getattr(e, "running", False)]
        if not running_children:
            return False
        paused_children = []
        for e in running_children:
            if hasattr(e, "pause") and e.pause():
                paused_children.append(e)
            else:
                for prev in paused_children:
                    if hasattr(prev, "resume"):
                        prev.resume()
                return False
        self._is_paused = True
        self.paused_changed.emit(True)
        self._emit_aggregate()
        return True

    def resume(self) -> bool:
        if not self.running or not self._is_paused:
            return False
        any_resumed = False
        for e in self._children:
            if hasattr(e, "resume") and e.resume():
                any_resumed = True
        if any_resumed:
            self._is_paused = False
            self.paused_changed.emit(False)
            self._emit_aggregate()
        return any_resumed

    def stop(self):
        if not self.running:
            return
        self._is_paused = False
        self.stopping.emit()
        for e in self._children:
            e.stop()

    # ---------- 内部 ----------

    def _on_child_snap(self, child, d):
        if child not in self._children:
            return   # a late signal from a previous run
        self._snaps[child._idx] = (d, child.config or {})

    def _on_child_report(self, child, r):
        if not self.running or child not in self._children:
            return
        self._reports[child._idx] = r
        if len(self._reports) >= len(self._children):
            self._finish()

    def _emit_aggregate(self):
        if not self._snaps:
            return
        # 插件指标订阅转发（主线程）
        try:
            from app.services.plugins import plugin_manager
        except Exception:
            plugin_manager = None
        snaps = [self._snaps[i] for i in sorted(self._snaps)]
        targets = []
        last_err = ""
        for d, c in snaps:
            targets.append({
                "host": c.get("target", "?"),
                "total": d["total"], "success": d["success"], "fail": d["fail"],
                "qps": d.get("qps", 0.0), "avg": d.get("avg", 0.0),
                "tx": d.get("tx", 0),
            })
            if d.get("last_error"):
                last_err = d["last_error"]
        agg = {
            "running": True,
            "paused": self._is_paused,
            "elapsed": max((float(d.get("elapsed", 0.0)) for d, _ in snaps), default=0.0),
            "duration": max((float(d.get("duration", c.get("duration", 0.0) or 0.0)) for d, c in snaps), default=0.0),
            "total": sum(t["total"] for t in targets),
            "success": sum(t["success"] for t in targets),
            "fail": sum(t["fail"] for t in targets),
            "tx": sum(t["tx"] for t in targets),
            "qps": 0.0 if self._is_paused else sum(t["qps"] for t in targets),
            "avg": (sum(t["avg"] * max(1, t["total"]) for t in targets)
                    / sum(max(1, t["total"]) for t in targets)),
            "active": 0 if self._is_paused else sum(d.get("active", 0) for d, _ in snaps),
            "progress": min(d.get("progress", 0.0) for d, _ in snaps),
            "last_error": last_err,
            "targets": targets,
        }
        self.snapshot.emit(agg)
        if plugin_manager is not None:
            try:
                plugin_manager.dispatch_metrics(agg)
            except Exception:
                pass

    def _finish(self):
        self._timer.stop()
        rs = [self._reports[i] for i in sorted(self._reports)]
        self.running = False
        self._is_paused = False
        self._children = []
        self._snaps = {}

        total = sum(r["total"] for r in rs)
        tw = total or 1

        def wavg(key):
            return sum(r[key] * r["total"] for r in rs) / tw

        errors = {}
        for r in rs:
            for k, v in (r.get("errors") or {}).items():
                errors[k] = errors.get(k, 0) + v
        single = len(rs) == 1
        report = {
            "target": rs[0]["target"] if single else f"{len(rs)}",
            "protocol": rs[0]["protocol"] if single else "MIX",
            "duration": max(r["duration"] for r in rs),
            "total": total,
            "success": sum(r["success"] for r in rs),
            "fail": sum(r["fail"] for r in rs),
            "avg": wavg("avg"), "p50": wavg("p50"),
            "p90": wavg("p90"), "p99": wavg("p99"),
            "traffic_mb": sum(r.get("traffic_mb", 0.0) for r in rs),
            "bytes_tx": sum(r.get("bytes_tx", 0) for r in rs),
            "rate_limit": sum(r.get("rate_limit", 0) for r in rs),
            "errors": errors,
            "targets": [{
                "target": r["target"], "protocol": r["protocol"],
                "duration": r["duration"], "total": r["total"],
                "success": r["success"], "fail": r["fail"],
                "avg": r["avg"], "p50": r["p50"], "p90": r["p90"], "p99": r["p99"],
                "bytes_tx": r.get("bytes_tx", 0), "rate_limit": r.get("rate_limit", 0),
                "errors": r.get("errors") or {},
            } for r in rs],
        }
        self.report_ready.emit(report)
        # 插件生命周期：压测结束
        try:
            from app.services.plugins import plugin_manager
            plugin_manager.notify_test_end(report)
        except Exception:
            pass


engine = MultiStressEngine()
