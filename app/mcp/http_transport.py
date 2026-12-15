"""Streamable HTTP transport for the FlowBench MCP server.

Implements the MCP Streamable HTTP endpoint (``/mcp``) plus a non-sensitive
``/health`` endpoint using Python's standard ``ThreadingHTTPServer``.

Security defaults:
- Binds to ``127.0.0.1`` by default (also supports IPv6 ``::1`` / ``[::1]``).
- Uses ``SO_EXCLUSIVEADDRUSE`` on Windows to prevent silent double-bind / port hijacking.
- Refuses non-loopback bind without a Bearer token unless explicitly allowed.
- Validates HTTP ``Origin`` and ``Host`` headers to defend localhost against
  browser DNS-rebinding and cross-origin attacks, and requires ``application/json``
  on ``POST /mcp``.
- Validates ``Mcp-Session-Id`` per MCP Streamable HTTP spec (returns ``404`` for
  unknown or deleted sessions).
- Supports optional ``Authorization: Bearer <token>`` authentication (RFC 9110
  case-insensitive scheme, UTF-8 safe constant-time comparison).
"""
from __future__ import annotations

import ipaddress
import secrets
import socket
import socketserver
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from app.mcp.protocol import (
    ERR_INVALID_REQUEST,
    ERR_PARSE,
    SUPPORTED_PROTOCOL_VERSIONS,
    MCPServer,
    dumps_json,
    parse_json_strict,
)

MAX_BODY_BYTES = 2 * 1024 * 1024  # 2 MiB
MAX_SESSIONS = 256


def _clean_host(host: str) -> str:
    return str(host or "").strip().strip("[]")


def is_loopback_host(host: str) -> bool:
    clean = _clean_host(host).lower()
    if clean in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        return ipaddress.ip_address(clean).is_loopback
    except ValueError:
        return False


def _is_ipv6_host(host: str) -> bool:
    clean = _clean_host(host)
    if not clean:
        return False
    try:
        return ipaddress.ip_address(clean).version == 6
    except ValueError:
        return False


def _origin_allowed(origin: str, bind_host: str) -> bool:
    """Validate an HTTP Origin header strictly against localhost/bind_host."""
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if is_loopback_host(host):
        return True
    if not is_loopback_host(bind_host):
        return host == _clean_host(bind_host).lower()
    return False


def _host_header_allowed(host_hdr: str, bind_host: str) -> bool:
    """Defend loopback binds against DNS rebinding via non-loopback Host headers."""
    if not is_loopback_host(bind_host):
        return True
    raw = str(host_hdr or "").strip()
    if not raw:
        return True
    try:
        parsed = urlsplit(f"//{raw}")
        hostname = (parsed.hostname or "").strip().lower()
        _ = parsed.port
    except ValueError:
        return False
    return bool(hostname) and is_loopback_host(hostname)


class _FlowBenchMCPHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True

    def __init__(self, server_address, handler_class, *, mcp_server: MCPServer,
                 bind_host: str, token: str, info_provider=None):
        if _is_ipv6_host(bind_host):
            self.address_family = socket.AF_INET6
        self.mcp_server = mcp_server
        self.bind_host = bind_host
        self.token = token
        self.info_provider = info_provider
        self.sessions: Dict[str, float] = {}
        self.sessions_lock = threading.Lock()
        super().__init__(server_address, handler_class)

    def server_bind(self) -> None:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        # Skip HTTPServer.server_bind()'s socket.getfqdn() reverse-DNS lookup,
        # which can block ~5s on Windows when binding non-loopback addresses.
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)

    def register_session(self) -> str:
        sid = uuid.uuid4().hex
        now = time.time()
        with self.sessions_lock:
            if len(self.sessions) >= MAX_SESSIONS:
                oldest = sorted(self.sessions.items(), key=lambda kv: kv[1])[: MAX_SESSIONS // 4]
                for key, _ in oldest:
                    self.sessions.pop(key, None)
            self.sessions[sid] = now
        return sid

    def touch_session(self, sid: str) -> bool:
        with self.sessions_lock:
            if sid in self.sessions:
                self.sessions[sid] = time.time()
                return True
            return False

    def delete_session(self, sid: str) -> bool:
        with self.sessions_lock:
            return self.sessions.pop(sid, None) is not None


class _MCPHTTPRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30  # prevent slowloris worker starvation

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _valid_origin_for_cors(self) -> str:
        origins = self.headers.get_all("Origin") or []
        if len(origins) != 1:
            return ""
        origin = origins[0].strip()
        if origin and _origin_allowed(origin, self.server.bind_host):
            return origin
        return ""

    def _send_bytes(self, status: int, body: bytes, content_type: str = "application/json; charset=utf-8",
                    extra_headers: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.close_connection = True
        cors_origin = self._valid_origin_for_cors()
        if cors_origin:
            self.send_header("Access-Control-Allow-Origin", cors_origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers",
                             "Content-Type, Accept, Authorization, Mcp-Session-Id, MCP-Protocol-Version")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, DELETE, OPTIONS")
            self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")
        for key, val in (extra_headers or {}).items():
            self.send_header(key, val)
        self.end_headers()
        if status != 204 and body:
            self.wfile.write(body)

    def _send_json(self, status: int, payload: Any, extra_headers: Optional[Dict[str, str]] = None) -> None:
        body = dumps_json(payload).encode("utf-8")
        self._send_bytes(status, body, extra_headers=extra_headers)

    def _check_origin_and_host(self) -> bool:
        if not _host_header_allowed(self.headers.get("Host", ""), self.server.bind_host):
            self._send_json(403, {"error": "forbidden host"})
            return False
        origins = self.headers.get_all("Origin")
        if origins is not None:
            if len(origins) != 1:
                self._send_json(403, {"error": "forbidden origin"})
                return False
            origin = origins[0].strip()
            if not origin or not _origin_allowed(origin, self.server.bind_host):
                self._send_json(403, {"error": "forbidden origin"})
                return False
        return True

    def _is_authenticated(self) -> bool:
        expected = self.server.token
        if not expected:
            return True
        auth = self.headers.get("Authorization", "").strip()
        parts = auth.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            provided = parts[1].strip()
            expected_bytes = expected.encode("utf-8")
            try:
                wire_bytes = provided.encode("latin-1")
            except UnicodeEncodeError:
                wire_bytes = provided.encode("utf-8")
            if secrets.compare_digest(wire_bytes, expected_bytes):
                return True
            return secrets.compare_digest(provided.encode("utf-8"), expected_bytes)
        return False

    def _check_auth(self) -> bool:
        if self._is_authenticated():
            return True
        self._send_json(401, {"error": "unauthorized"},
                        extra_headers={"WWW-Authenticate": 'Bearer realm="FlowBench MCP"'})
        return False

    def _check_protocol_version_header(self) -> bool:
        ver = self.headers.get("MCP-Protocol-Version")
        if ver is not None and ver.strip() not in SUPPORTED_PROTOCOL_VERSIONS:
            self._send_json(400, {"error": f"unsupported MCP-Protocol-Version: {ver.strip()}"})
            return False
        return True

    def _read_request_body(self) -> Optional[bytes]:
        te = (self.headers.get("Transfer-Encoding") or "").strip().lower()
        if te:
            if "chunked" not in [part.strip() for part in te.split(",")]:
                self._send_json(400, {"error": "unsupported Transfer-Encoding"})
                return None
            return self._read_chunked_body()

        cl_headers = self.headers.get_all("Content-Length")
        if not cl_headers:
            self._send_json(411, {"error": "Content-Length header is required"})
            return None
        if len(cl_headers) > 1:
            self._send_json(400, {"error": "duplicate Content-Length headers"})
            return None
        raw_len = cl_headers[0].strip()
        if not raw_len or not raw_len.isascii() or not raw_len.isdigit():
            self._send_json(400, {"error": "invalid Content-Length"})
            return None
        length = int(raw_len)
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"error": "request body too large"})
            return None
        data = bytearray()
        while len(data) < length:
            chunk = self.rfile.read(length - len(data))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) != length:
            self._send_json(400, {"error": "truncated request body"})
            return None
        return bytes(data)

    def _read_chunked_body(self) -> Optional[bytes]:
        buf = bytearray()
        while True:
            line = self.rfile.readline(1024)
            if not line or not line.endswith(b"\n"):
                self._send_json(400, {"error": "malformed chunked encoding"})
                return None
            size_part = line.split(b";", 1)[0].strip()
            try:
                size = int(size_part, 16)
            except ValueError:
                self._send_json(400, {"error": "invalid chunk size"})
                return None
            if size < 0:
                self._send_json(400, {"error": "invalid chunk size"})
                return None
            if size == 0:
                # Consume trailing headers until blank line.
                while True:
                    trailer = self.rfile.readline(1024)
                    if not trailer or trailer in (b"\r\n", b"\n"):
                        break
                return bytes(buf)
            if len(buf) + size > MAX_BODY_BYTES:
                self._send_json(413, {"error": "request body too large"})
                return None
            chunk = self.rfile.read(size)
            if len(chunk) != size:
                self._send_json(400, {"error": "truncated chunk"})
                return None
            buf.extend(chunk)
            crlf = self.rfile.read(2)
            if crlf != b"\r\n":
                self._send_json(400, {"error": "missing chunk CRLF"})
                return None

    def _clean_path(self) -> str:
        return urlsplit(self.path).path.rstrip("/") or "/"

    def do_OPTIONS(self) -> None:
        if not self._check_origin_and_host():
            return
        self._send_bytes(204, b"")

    def do_GET(self) -> None:
        if not self._check_origin_and_host():
            return
        path = self._clean_path()
        if path == "/health":
            info: Dict[str, Any] = {
                "ok": True,
                "service": "flowbench-mcp",
                "auth_required": bool(self.server.token),
            }
            if self._is_authenticated():
                info.update({
                    "name": self.server.mcp_server.name,
                    "version": self.server.mcp_server.version,
                    "tools": len(self.server.mcp_server.list_tools()),
                })
                if callable(self.server.info_provider):
                    try:
                        info.update(self.server.info_provider() or {})
                    except Exception:
                        pass
            self._send_json(200, info)
            return
        if path == "/mcp":
            if not self._check_auth() or not self._check_protocol_version_header():
                return
            self._send_json(405, {"error": "GET SSE stream not supported; use POST /mcp"},
                            extra_headers={"Allow": "POST, DELETE, OPTIONS"})
            return
        self._send_json(404, {"error": "not found"})

    def do_DELETE(self) -> None:
        if not self._check_origin_and_host():
            return
        path = self._clean_path()
        if path != "/mcp":
            self._send_json(404, {"error": "not found"})
            return
        if not self._check_auth() or not self._check_protocol_version_header():
            return
        sid = (self.headers.get("Mcp-Session-Id") or "").strip()
        if not sid:
            self._send_json(400, {"error": "Mcp-Session-Id header is required"})
            return
        if not self.server.delete_session(sid):
            self._send_json(404, {"error": "session not found"})
            return
        self._send_json(200, {"ok": True})

    def do_POST(self) -> None:
        if not self._check_origin_and_host():
            return
        path = self._clean_path()
        if path != "/mcp":
            self._send_json(404, {"error": "not found"})
            return
        if not self._check_auth() or not self._check_protocol_version_header():
            return

        # Require application/json to block cross-origin text/plain simple POSTs.
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._send_json(415, {"error": "Content-Type must be application/json"})
            return

        raw = self._read_request_body()
        if raw is None:
            return
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            self._send_json(400, MCPServer._error_response(None, ERR_PARSE, "Body must be UTF-8"))
            return

        try:
            payload = parse_json_strict(text)
        except Exception as exc:
            self._send_json(400, MCPServer._error_response(None, ERR_PARSE, f"Parse error: {exc}"))
            return

        sid = (self.headers.get("Mcp-Session-Id") or "").strip()
        is_init = isinstance(payload, dict) and payload.get("method") == "initialize"
        extra_headers: Dict[str, str] = {}
        if not is_init and sid:
            if not self.server.touch_session(sid):
                self._send_json(404, {"error": "session not found"})
                return
            extra_headers["Mcp-Session-Id"] = sid

        response = self.server.mcp_server.handle_message(payload)
        if response is None:
            self._send_bytes(202, b"", extra_headers=extra_headers)
            return

        # Mint a session ONLY when initialize succeeded with a result.
        if is_init and isinstance(response, dict) and "result" in response:
            new_sid = self.server.register_session()
            extra_headers["Mcp-Session-Id"] = new_sid

        if isinstance(response, dict) and "error" in response:
            code = response["error"].get("code")
            if code in (ERR_PARSE, ERR_INVALID_REQUEST):
                self._send_json(400, response, extra_headers=extra_headers)
                return

        self._send_json(200, response, extra_headers=extra_headers)


class MCPHTTPServer:
    """Lifecycle wrapper around the Streamable HTTP MCP server."""

    def __init__(
        self,
        mcp_server: MCPServer,
        host: str = "127.0.0.1",
        port: int = 8765,
        token: str = "",
        allow_remote_without_token: bool = False,
        info_provider=None,
    ):
        host = _clean_host(host) or "127.0.0.1"
        if isinstance(port, bool):
            raise ValueError("port must be an integer between 0 and 65535")
        port = int(port)
        token = str(token or "").strip()
        if not (0 <= port <= 65535):
            raise ValueError("port must be between 0 and 65535")
        if not is_loopback_host(host) and not token and not allow_remote_without_token:
            raise ValueError(
                "Binding the MCP HTTP server to a non-loopback address requires a Bearer token "
                "(pass --token or configure mcp_token)."
            )
        self.mcp_server = mcp_server
        self.host = host
        self.port = port
        self.token = token
        self.info_provider = info_provider
        self._httpd: Optional[_FlowBenchMCPHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._serving = False
        self._lock = threading.RLock()

    @property
    def running(self) -> bool:
        with self._lock:
            return self._httpd is not None

    @property
    def bound_port(self) -> int:
        with self._lock:
            if self._httpd is not None:
                return int(self._httpd.server_address[1])
            return self.port

    @property
    def url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http://{host}:{self.bound_port}/mcp"

    def _create_httpd(self) -> _FlowBenchMCPHTTPServer:
        return _FlowBenchMCPHTTPServer(
            (self.host, self.port),
            _MCPHTTPRequestHandler,
            mcp_server=self.mcp_server,
            bind_host=self.host,
            token=self.token,
            info_provider=self.info_provider,
        )

    def bind(self) -> str:
        """Bind the listening socket immediately and return the bound MCP URL."""
        with self._lock:
            if self._httpd is None:
                self._httpd = self._create_httpd()
            return self.url

    def start(self) -> str:
        """Start serving in a background daemon thread and return the MCP URL."""
        with self._lock:
            if self._httpd is not None and self._thread is not None and self._thread.is_alive():
                return self.url
            if self._httpd is None:
                self._httpd = self._create_httpd()
            httpd = self._httpd
            self._serving = True
            def _serve():
                try:
                    httpd.serve_forever(poll_interval=0.2)
                finally:
                    with self._lock:
                        if self._httpd is httpd:
                            self._serving = False
            thread = threading.Thread(
                target=_serve,
                name="flowbench-mcp-http",
                daemon=True,
            )
            self._thread = thread
            thread.start()
            return self.url

    def serve_forever(self) -> None:
        """Run the HTTP server in the current thread until interrupted."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError("MCPHTTPServer is already running in a background thread")
            if self._httpd is None:
                self._httpd = self._create_httpd()
            httpd = self._httpd
            self._serving = True
        try:
            httpd.serve_forever(poll_interval=0.2)
        finally:
            with self._lock:
                self._serving = False
            self.stop()

    def stop(self) -> None:
        with self._lock:
            httpd = self._httpd
            thread = self._thread
            was_serving = self._serving
            self._httpd = None
            self._thread = None
            self._serving = False
        if httpd is not None:
            if was_serving:
                try:
                    httpd.shutdown()
                except Exception:
                    pass
            try:
                httpd.server_close()
            except Exception:
                pass
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.0)
