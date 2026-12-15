"""Bounded, headless stress worker used by the server agent.

This module deliberately has no Qt dependency, so the agent can run on Linux,
Windows Server, and other Python platforms without a desktop environment.
"""
from __future__ import annotations

import socket
import statistics
import threading
import time
from collections import deque

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def percentile(values, p):
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((p / 100) * (len(ordered) - 1))))
    return float(ordered[index])


def error_code(exc):
    text = str(exc).lower()
    for key, value in {
        "timed out": "timeout", "timeout": "timeout",
        "refused": "refused", "reset": "reset", "unreachable": "unreachable",
        "getaddrinfo": "dns", "name or service not known": "dns",
        "certificate": "cert", "ssl": "tls", "closed": "closed",
    }.items():
        if key in text:
            return value
    return type(exc).__name__


def request_bytes(response):
    try:
        request = response.request
        total = len(request.method) + len(request.url) + 12
        total += sum(len(k) + len(str(v)) + 4 for k, v in (request.headers or {}).items())
        body = request.body
        if body:
            total += len(body.encode() if isinstance(body, str) else body)
        return total
    except Exception:
        return 0


class TokenBucket:
    def __init__(self, rate):
        self.rate = max(0.1, float(rate))
        self.capacity = max(1.0, self.rate)
        # Start with one token, not a full bucket: a full bucket let the first
        # second send the rate *plus* a whole burst, i.e. up to twice the
        # rate the job was authorized for (the desktop limiter starts at one).
        self.tokens = min(self.capacity, 1.0)
        self.updated = time.monotonic()
        self.lock = threading.Lock()

    def reset_after_pause(self):
        with self.lock:
            self.updated = time.monotonic()
            self.tokens = min(self.tokens, 1.0)

    def acquire(self, stop, pause=None):
        while not stop.is_set():
            if pause is not None and pause.is_set():
                return False
            with self.lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return True
                wait = min(0.1, (1 - self.tokens) / self.rate)
            stop.wait(wait)
        return False


class HeadlessStressJob:
    """One bounded target job with callbacks compatible with the agent."""

    def __init__(self, config, on_snapshot=None, on_report=None):
        self.config = config
        self.on_snapshot = on_snapshot or (lambda data: None)
        self.on_report = on_report or (lambda data: None)
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()
        self.resume_event = threading.Event()
        self.resume_event.set()
        self.running = False
        self.lock = threading.Lock()
        self.threads = []
        self.t0 = 0.0
        self.end = 0.0
        self._bucket = None
        self.paused_total = 0.0
        self.pause_started = None
        self.total = 0
        self.success = 0
        self.fail = 0
        self.bytes_tx = 0
        self.latencies = []
        self.recent = deque(maxlen=400)
        self.buckets = deque()
        self.errors = {}
        self.last_error = ""

    @property
    def paused(self):
        return bool(self.running and self.pause_event.is_set())

    def pause(self):
        if not self.running or self.stop_event.is_set():
            return False
        with self.lock:
            if self.pause_started is None:
                self.pause_started = time.monotonic()
            self.pause_event.set()
            self.resume_event.clear()
        return True

    def resume(self):
        if not self.running or self.stop_event.is_set():
            return False
        with self.lock:
            if self.pause_started is not None:
                dt = max(0.0, time.monotonic() - self.pause_started)
                self.paused_total += dt
                self.end += dt
                self.pause_started = None
            self.pause_event.clear()
            if self._bucket is not None:
                self._bucket.reset_after_pause()
            self.resume_event.set()
        return True

    def _effective_elapsed_nolock(self, now):
        if self.t0 <= 0.0:
            return 0.0
        extra = max(0.0, now - self.pause_started) if self.pause_started is not None else 0.0
        return max(0.0, (now - self.t0) - self.paused_total - extra)

    def _remaining_nolock(self, now):
        if self.end <= 0.0:
            return 0.0
        if self.pause_started is not None:
            return max(0.0, self.end - self.pause_started)
        return max(0.0, self.end - now)

    def start(self):
        if self.running:
            return False
        self.running = True
        self.paused_total = 0.0
        self.pause_started = None
        self.pause_event.clear()
        self.resume_event.set()
        self.t0 = time.monotonic()
        self.end = self.t0 + int(self.config["duration"])
        bucket = TokenBucket(self.config["rate"])
        self._bucket = bucket
        self.threads = [threading.Thread(target=self._worker, args=(bucket,), daemon=True, name="flowbench-worker")
                        for _ in range(int(self.config["threads"]))]
        for thread in self.threads:
            thread.start()
        threading.Thread(target=self._supervise, daemon=True, name="flowbench-supervisor").start()
        return True

    def stop(self):
        self.stop_event.set()
        self.resume_event.set()

    def _request(self, session, bucket, payload):
        proto = self.config["protocol"]
        timeout = self.config["timeout"] / 1000.0
        target = self.config["target"]
        port = self.config["port"]
        if proto in {"HTTP", "HTTPS"}:
            # Never follow a redirect: it can point anywhere, and the load must
            # stay on the authorized host (the native engine does the same).
            with session.get(self.config["url"], timeout=timeout,
                             headers=self.config.get("headers"),
                             verify=(proto == "HTTP"),
                             allow_redirects=False) as response:
                ok = response.status_code < 400
                error = None if ok else f"HTTP {response.status_code}"
                return ok, error, request_bytes(response)
        sock = socket.create_connection((target, port), timeout=timeout)
        try:
            sock.sendall(payload)
            sock.settimeout(timeout)
            try:
                sock.recv(1)
            except socket.timeout:
                pass
            return True, None, len(payload)
        finally:
            sock.close()

    def _worker(self, bucket):
        session = requests.Session()
        session.trust_env = False
        payload = b"X" * max(1, int(self.config["packet_size"]))
        try:
            while not self.stop_event.is_set():
                if self.pause_event.is_set():
                    self.resume_event.wait(0.1)
                    continue
                with self.lock:
                    if self._remaining_nolock(time.monotonic()) <= 0:
                        break
                if not bucket.acquire(self.stop_event, self.pause_event):
                    if self.pause_event.is_set() and not self.stop_event.is_set():
                        continue
                    break
                if self.stop_event.is_set() or self.pause_event.is_set():
                    continue
                started = time.monotonic()
                ok = False
                err = None
                sent = 0
                try:
                    ok, err, sent = self._request(session, bucket, payload)
                except Exception as exc:
                    err = error_code(exc)
                elapsed = (time.monotonic() - started) * 1000
                with self.lock:
                    self.total += 1
                    self.bytes_tx += int(sent or 0)
                    self.success += int(bool(ok))
                    self.fail += int(not ok)
                    if err:
                        self.errors[err] = self.errors.get(err, 0) + 1
                        self.last_error = err
                    self.recent.append(elapsed)
                    if len(self.latencies) < 100000:
                        self.latencies.append(elapsed)
                    now = time.monotonic()
                    if self.buckets and now - self.buckets[-1][0] < 0.1:
                        self.buckets[-1][1] += 1
                    else:
                        self.buckets.append([now, 1])
                    while self.buckets and self.buckets[0][0] < now - 1:
                        self.buckets.popleft()
        finally:
            session.close()

    def _snapshot(self):
        with self.lock:
            now = time.monotonic()
            while self.buckets and self.buckets[0][0] < now - 1:
                self.buckets.popleft()
            recent = list(self.recent)
            is_paused = self.pause_event.is_set()
            elapsed = self._effective_elapsed_nolock(now)
            dur = max(0.1, float(self.config["duration"]))
            return {
                "running": True, "paused": is_paused,
                "elapsed": min(elapsed, dur), "duration": float(self.config["duration"]),
                "total": self.total, "success": self.success,
                "fail": self.fail, "tx": self.bytes_tx,
                "qps": 0.0 if is_paused else float(sum(x[1] for x in self.buckets)),
                "avg": (sum(recent) / len(recent)) if recent else 0.0,
                "active": 0 if is_paused else sum(t.is_alive() for t in self.threads),
                "progress": min(1.0, elapsed / dur),
                "last_error": self.last_error,
            }

    def _supervise(self):
        while not self.stop_event.is_set():
            with self.lock:
                is_paused = self.pause_event.is_set()
                left = self._remaining_nolock(time.monotonic())
            if not is_paused and left <= 0:
                break
            self.on_snapshot(self._snapshot())
            self.stop_event.wait(0.5)  # wakes at once on stop
        # The test window ends here (or at the planned end); time spent waiting
        # for in-flight requests is not test time (as in the desktop and native
        # engines). It used to count, so a stop on a slow target reported a
        # duration several seconds too long.
        with self.lock:
            ended_duration = min(
                self._effective_elapsed_nolock(time.monotonic()),
                float(self.config["duration"]),
            )
        self.stop_event.set()
        self.resume_event.set()
        # Wait for the workers about 2 s in all, not 1 s each: with many threads
        # stuck on a slow target, a stop held the report for threads x 1 s.
        deadline = time.monotonic() + 2.0
        for thread in self.threads:
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
        with self.lock:
            lats = list(self.latencies)
            duration = max(0.0, ended_duration)
            report = {
                "target": self.config["target"], "protocol": self.config["protocol"],
                "duration": duration, "total": self.total, "success": self.success,
                "fail": self.fail, "avg": sum(lats) / len(lats) if lats else 0.0,
                "p50": percentile(lats, 50), "p90": percentile(lats, 90),
                "p99": percentile(lats, 99), "traffic_mb": self.bytes_tx / 1024 / 1024,
                "bytes_tx": self.bytes_tx, "rate_limit": self.config["rate"],
                "errors": dict(self.errors),
            }
        self.running = False
        self.pause_event.clear()
        self.on_report(report)
