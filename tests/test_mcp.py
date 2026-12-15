"""Comprehensive test suite for FlowBench MCP server (protocol, transports, and all tools)."""
from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

# Isolate APPDATA/LOCALAPPDATA before importing FlowBench settings so tests
# never touch the user's real %APPDATA%\FlowBench profile.
_ORIG_APPDATA = os.environ.get("APPDATA")
_ORIG_LOCALAPPDATA = os.environ.get("LOCALAPPDATA")
_TEST_PROFILE = tempfile.mkdtemp(prefix="flowbench-mcp-tests-")
os.environ["APPDATA"] = os.path.join(_TEST_PROFILE, "APPDATA")
os.environ["LOCALAPPDATA"] = os.path.join(_TEST_PROFILE, "LOCALAPPDATA")
os.makedirs(os.environ["APPDATA"], exist_ok=True)
os.makedirs(os.environ["LOCALAPPDATA"], exist_ok=True)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.mcp.http_transport import MCPHTTPServer
from app.mcp.protocol import (
    DEFAULT_PROTOCOL_VERSION,
    ERR_INVALID_REQUEST,
    ERR_METHOD_NOT_FOUND,
    ERR_PARSE,
    ERR_RESOURCE_NOT_FOUND,
    StdioTransport,
)
from app.mcp.tools import build_mcp_server
from app.services.settings import settings


def tearDownModule():
    if _ORIG_APPDATA is None:
        os.environ.pop("APPDATA", None)
    else:
        os.environ["APPDATA"] = _ORIG_APPDATA
    if _ORIG_LOCALAPPDATA is None:
        os.environ.pop("LOCALAPPDATA", None)
    else:
        os.environ["LOCALAPPDATA"] = _ORIG_LOCALAPPDATA
    shutil.rmtree(_TEST_PROFILE, ignore_errors=True)


def _call_tool(server, name: str, arguments: dict | None = None):
    resp = server.handle_message({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    })
    assert "result" in resp, resp
    result = resp["result"]
    text = result["content"][0]["text"]
    return json.loads(text), bool(result.get("isError", False))


class _LoopbackHTTP(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class MCPProtocolAndTransportTests(unittest.TestCase):
    def setUp(self):
        self.server, self.ctrl = build_mcp_server()
        self.addCleanup(self.ctrl.close)

    def test_initialize_ping_and_capabilities(self):
        init = self.server.handle_message({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "test"}},
        })
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(init["result"]["serverInfo"]["name"], "flowbench")
        self.assertIn("tools", init["result"]["capabilities"])
        self.assertIn("resources", init["result"]["capabilities"])
        self.assertIn("prompts", init["result"]["capabilities"])

        # Unknown version falls back to DEFAULT_PROTOCOL_VERSION.
        init2 = self.server.handle_message({
            "jsonrpc": "2.0", "id": 2, "method": "initialize",
            "params": {"protocolVersion": "1999-01-01"},
        })
        self.assertEqual(init2["result"]["protocolVersion"], DEFAULT_PROTOCOL_VERSION)

        # Notification must return None.
        notif = self.server.handle_message({
            "jsonrpc": "2.0", "method": "notifications/initialized",
        })
        self.assertIsNone(notif)

        # Ping and logging level.
        ping = self.server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "ping"})
        self.assertEqual(ping["result"], {})
        lvl = self.server.handle_message({
            "jsonrpc": "2.0", "id": 4, "method": "logging/setLevel", "params": {"level": "debug"},
        })
        self.assertEqual(lvl["result"], {})

    def test_tools_resources_prompts_schemas(self):
        tools_resp = self.server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        tools = tools_resp["result"]["tools"]
        self.assertGreaterEqual(len(tools), 70)
        names = [t["name"] for t in tools]
        self.assertEqual(len(names), len(set(names)))
        for tool in tools:
            self.assertTrue(tool["description"])
            self.assertEqual(tool["inputSchema"]["type"], "object")
            self.assertIn("properties", tool["inputSchema"])
            self.assertIn("annotations", tool)

        res_list = self.server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})
        uris = [r["uri"] for r in res_list["result"]["resources"]]
        self.assertIn("flowbench://status", uris)
        self.assertIn("flowbench://authorized-targets", uris)
        for uri in uris:
            read_resp = self.server.handle_message({
                "jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": uri},
            })
            self.assertIn("result", read_resp, uri)
            content = read_resp["result"]["contents"][0]
            self.assertEqual(content["uri"], uri)
            json.loads(content["text"])

        tpl_list = self.server.handle_message({"jsonrpc": "2.0", "id": 4, "method": "resources/templates/list"})
        self.assertEqual(len(tpl_list["result"]["resourceTemplates"]), 2)
        tpl_read = self.server.handle_message({
            "jsonrpc": "2.0", "id": 5, "method": "resources/read",
            "params": {"uri": "flowbench://plugins/demo/data"},
        })
        self.assertEqual(json.loads(tpl_read["result"]["contents"][0]["text"])["plugin_id"], "demo")

        prompts = self.server.handle_message({"jsonrpc": "2.0", "id": 6, "method": "prompts/list"})["result"]["prompts"]
        self.assertEqual(len(prompts), 3)
        for p in prompts:
            got = self.server.handle_message({
                "jsonrpc": "2.0", "id": 7, "method": "prompts/get",
                "params": {"name": p["name"], "arguments": {"target": "http://127.0.0.1"}},
            })
            self.assertTrue(got["result"]["messages"])

    def test_error_handling_and_batches(self):
        bad_json = json.loads(self.server.handle_json("{broken"))
        self.assertEqual(bad_json["error"]["code"], ERR_PARSE)

        unknown = self.server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "no/such/method"})
        self.assertEqual(unknown["error"]["code"], ERR_METHOD_NOT_FOUND)

        # Missing required tool argument returns isError=True inside tools/call.
        data, is_err = _call_tool(self.server, "authorize_target", {})
        self.assertTrue(is_err)
        self.assertEqual(data["code"], "missing_arguments")

        # JSON-RPC batch (one request + one notification -> single response array).
        batch = self.server.handle_message([
            {"jsonrpc": "2.0", "id": 10, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
        ])
        self.assertIsInstance(batch, list)
        self.assertEqual(len(batch), 1)
        self.assertEqual(batch[0]["id"], 10)

    def test_stdio_transport_in_memory_and_subprocess(self):
        req1 = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        req2 = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
        req3 = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                           "params": {"name": "get_compliance_status", "arguments": {}}})
        # Also test Content-Length framing compatibility.
        framed = f"Content-Length: {len(req3.encode('utf-8'))}\r\n\r\n{req3}"
        inp = io.StringIO(req1 + "\n" + req2 + "\n" + framed + "\n")
        out = io.StringIO()
        transport = StdioTransport(self.server, stdin=inp, stdout=out)
        self.assertEqual(transport.run(), 0)
        lines = [ln for ln in out.getvalue().splitlines() if ln.strip()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["id"], 1)
        self.assertEqual(json.loads(lines[1])["id"], 2)

        # Real subprocess stdio round-trip!
        env = dict(os.environ)
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "mcp_server.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", env=env,
        )
        try:
            stdout_text, stderr_text = proc.communicate(
                input=req1 + "\n" + req2 + "\n" + req3 + "\n", timeout=10,
            )
            self.assertEqual(proc.returncode, 0, stderr_text)
            out_lines = [ln for ln in stdout_text.splitlines() if ln.strip()]
            self.assertEqual(len(out_lines), 2, stdout_text)
            r1, r2 = json.loads(out_lines[0]), json.loads(out_lines[1])
            self.assertEqual(r1["result"]["serverInfo"]["name"], "flowbench")
            payload = json.loads(r2["result"]["content"][0]["text"])
            self.assertEqual(payload["mode"], "headless")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_streamable_http_transport_auth_origin_and_sessions(self):
        # Non-loopback bind without token must be rejected.
        with self.assertRaises(ValueError):
            MCPHTTPServer(self.server, host="0.0.0.0", port=0, token="")

        http_srv = MCPHTTPServer(self.server, host="127.0.0.1", port=0, token="secret-mcp-token-123")
        url = http_srv.start()
        self.addCleanup(http_srv.stop)
        base = url.rsplit("/mcp", 1)[0]

        # /health works without leaking token or internal metadata when unauthenticated.
        with urlopen(base + "/health", timeout=5) as resp:
            health = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(health["ok"])
        self.assertTrue(health["auth_required"])
        self.assertNotIn("version", health)

        # Authenticated /health includes metadata.
        with urlopen(Request(base + "/health", headers={"Authorization": "Bearer secret-mcp-token-123"}), timeout=5) as resp:
            health_auth = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(health_auth["name"], "flowbench")
        self.assertIn("version", health_auth)

        # Missing Bearer token -> 401.
        req_unauth = Request(url, data=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                             headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req_unauth, timeout=5)
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()

        # Non-JSON Content-Type -> 415.
        req_bad_ct = Request(url, data=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                             headers={"Content-Type": "text/plain",
                                      "Authorization": "Bearer secret-mcp-token-123"}, method="POST")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req_bad_ct, timeout=5)
        self.assertEqual(ctx.exception.code, 415)
        ctx.exception.close()

        # Unsupported MCP-Protocol-Version header -> 400.
        req_bad_ver = Request(url, data=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                              headers={"Content-Type": "application/json",
                                       "Authorization": "Bearer secret-mcp-token-123",
                                       "MCP-Protocol-Version": "1999-01-01"}, method="POST")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req_bad_ver, timeout=5)
        self.assertEqual(ctx.exception.code, 400)
        ctx.exception.close()

        # Evil Origin header -> 403 (DNS rebinding defense).
        req_evil = Request(url, data=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                           headers={"Content-Type": "application/json",
                                    "Authorization": "Bearer secret-mcp-token-123",
                                    "Origin": "https://evil.example"}, method="POST")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req_evil, timeout=5)
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Evil Host header -> 403 (DNS rebinding defense).
        req_host = Request(url, data=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                           headers={"Content-Type": "application/json",
                                    "Authorization": "Bearer secret-mcp-token-123",
                                    "Host": "evil.example:8765"}, method="POST")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req_host, timeout=5)
        self.assertEqual(ctx.exception.code, 403)
        ctx.exception.close()

        # Valid initialize returns Mcp-Session-Id (case-insensitive 'bearer' accepted).
        headers = {
            "Content-Type": "application/json",
            "Authorization": "bearer secret-mcp-token-123",
            "Origin": "http://127.0.0.1:3000",
        }
        init_body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}).encode("utf-8")
        with urlopen(Request(url, data=init_body, headers=headers, method="POST"), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            sid = resp.headers.get("Mcp-Session-Id")
            self.assertTrue(sid)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["result"]["serverInfo"]["name"], "flowbench")

        # Unknown Mcp-Session-Id returns 404.
        bad_sid_headers = dict(headers, **{"Mcp-Session-Id": "nonexistent-session"})
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(url, data=b'{"jsonrpc":"2.0","id":2,"method":"ping"}',
                            headers=bad_sid_headers, method="POST"), timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

        # Notification returns 202 Accepted.
        notif_body = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("utf-8")
        headers["Mcp-Session-Id"] = sid
        with urlopen(Request(url, data=notif_body, headers=headers, method="POST"), timeout=5) as resp:
            self.assertEqual(resp.status, 202)

        # GET /mcp returns 405 Method Not Allowed.
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(url, headers=headers, method="GET"), timeout=5)
        self.assertEqual(ctx.exception.code, 405)
        ctx.exception.close()

        # DELETE /mcp terminates session; subsequent reuse returns 404.
        with urlopen(Request(url, headers=headers, method="DELETE"), timeout=5) as resp:
            self.assertEqual(resp.status, 200)
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(url, data=b'{"jsonrpc":"2.0","id":3,"method":"ping"}',
                            headers=headers, method="POST"), timeout=5)
        self.assertEqual(ctx.exception.code, 404)
        ctx.exception.close()

    def test_protocol_and_transport_security_regressions(self):
        # 1. Strict RFC 8259 JSON rejects NaN / Infinity.
        for bad_raw in (
            '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"x":NaN}}',
            '{"jsonrpc":"2.0","id":1,"method":"ping","params":{"x":Infinity}}',
        ):
            err_resp = json.loads(self.server.handle_json(bad_raw))
            self.assertEqual(err_resp["error"]["code"], ERR_PARSE)

        # 2. Strict JSON-RPC id rejects bool and null.
        for bad_id in (True, False, None):
            resp = self.server.handle_message({"jsonrpc": "2.0", "id": bad_id, "method": "ping"})
            self.assertEqual(resp["error"]["code"], ERR_INVALID_REQUEST)

        # 3. Strict JSON Schema rejects string "false" for boolean & bool for int.
        data, is_err = _call_tool(self.server, "accept_disclaimer", {"confirmed": "false"})
        self.assertTrue(is_err)
        self.assertEqual(data["code"], "invalid_argument")
        data2, is_err2 = _call_tool(self.server, "get_system_metrics", {"window_points": True})
        self.assertTrue(is_err2)
        self.assertEqual(data2["code"], "invalid_argument")

        # 4. Unknown resource returns ERR_RESOURCE_NOT_FOUND (-32002), and URL-encoded template param decodes.
        nf = self.server.handle_message({
            "jsonrpc": "2.0", "id": 9, "method": "resources/read",
            "params": {"uri": "flowbench://does-not-exist"},
        })
        self.assertEqual(nf["error"]["code"], ERR_RESOURCE_NOT_FOUND)
        dec = self.server.handle_message({
            "jsonrpc": "2.0", "id": 10, "method": "resources/read",
            "params": {"uri": "flowbench://plugins/my%20plugin/data"},
        })
        self.assertEqual(json.loads(dec["result"]["contents"][0]["text"])["plugin_id"], "my plugin")

        # 5. prompts/get rejects missing required arguments and non-object arguments.
        bad_prompt = self.server.handle_message({
            "jsonrpc": "2.0", "id": 11, "method": "prompts/get",
            "params": {"name": "authorized_stress_test", "arguments": {}},
        })
        self.assertIn("error", bad_prompt)
        bad_prompt2 = self.server.handle_message({
            "jsonrpc": "2.0", "id": 12, "method": "prompts/get",
            "params": {"name": "authorized_stress_test", "arguments": "nope"},
        })
        self.assertIn("error", bad_prompt2)

        # 6. Binary byte-exact UTF-8 Content-Length framing + arbitrary header order + bad Content-Length recovery.
        utf8_req = json.dumps({
            "jsonrpc": "2.0", "id": 42, "method": "tools/call",
            "params": {"name": "check_target_authorization", "arguments": {"target": "127.0.0.1"}},
        }, ensure_ascii=False).encode("utf-8")
        # Include a multibyte Chinese comment in another request so char len != byte len.
        utf8_req2 = json.dumps({
            "jsonrpc": "2.0", "id": 43, "method": "tools/call",
            "params": {"name": "authorize_target", "arguments": {"target": "127.0.0.1", "note": "中文备注测试"}},
        }, ensure_ascii=False).encode("utf-8")
        stream_bytes = (
            b"Content-Type: application/vscode-jsonrpc; charset=utf-8\r\n"
            + f"Content-Length: {len(utf8_req2)}\r\n\r\n".encode("ascii")
            + utf8_req2
            + b"Content-Length: 0\r\n\r\n"
            + f"Content-Length: {len(utf8_req)}\r\n\r\n".encode("ascii")
            + utf8_req
        )
        raw_out = io.BytesIO()
        StdioTransport(self.server, stdin=io.BytesIO(stream_bytes), stdout=raw_out).run()
        out_lines = [json.loads(ln) for ln in raw_out.getvalue().decode("utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(out_lines), 3)
        self.assertEqual(out_lines[0]["id"], 43)
        self.assertEqual(out_lines[1]["error"]["code"], ERR_PARSE)
        self.assertEqual(out_lines[2]["id"], 42)

        # 7. Non-ASCII Bearer token + Windows exclusive bind + chunked POST body.
        utf8_tok = "令牌-token-123"
        srv_u = MCPHTTPServer(self.server, host="127.0.0.1", port=0, token=utf8_tok)
        u_url = srv_u.start()
        self.addCleanup(srv_u.stop)
        if sys.platform == "win32":
            srv_dup = MCPHTTPServer(self.server, host="127.0.0.1", port=srv_u.bound_port, token=utf8_tok)
            with self.assertRaises(OSError):
                srv_dup.start()

        # Raw socket test with chunked Transfer-Encoding and UTF-8 token.
        body_bytes = b'{"jsonrpc":"2.0","id":7,"method":"ping"}'
        chunked_req = (
            f"POST /mcp HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{srv_u.bound_port}\r\n"
            f"Authorization: Bearer {utf8_tok}\r\n"
            f"Content-Type: application/json\r\n"
            f"Transfer-Encoding: chunked\r\n"
            f"Connection: close\r\n\r\n"
        ).encode("utf-8") + f"{len(body_bytes):x}\r\n".encode("ascii") + body_bytes + b"\r\n0\r\n\r\n"
        with socket.create_connection(("127.0.0.1", srv_u.bound_port), timeout=5) as sock:
            sock.sendall(chunked_req)
            chunks = []
            while True:
                buf = sock.recv(4096)
                if not buf:
                    break
                chunks.append(buf)
        raw_resp = b"".join(chunks).decode("utf-8", errors="replace")
        self.assertTrue(raw_resp.startswith("HTTP/1.1 200 "), raw_resp)
        resp_body = json.loads(raw_resp.split("\r\n\r\n", 1)[1])
        self.assertEqual(resp_body["id"], 7)

        # 8. CLI --port range check & --help doesn't create APPDATA profile.
        with tempfile.TemporaryDirectory() as tmp_app:
            env = dict(os.environ)
            env["APPDATA"] = tmp_app
            env["LOCALAPPDATA"] = tmp_app
            p_help = subprocess.run([sys.executable, str(ROOT / "mcp_server.py"), "--help"],
                                    capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(p_help.returncode, 0)
            self.assertFalse(os.path.exists(os.path.join(tmp_app, "FlowBench")))
            p_bad = subprocess.run([sys.executable, str(ROOT / "mcp_server.py"), "--port", "70000"],
                                   capture_output=True, text=True, env=env, timeout=10)
            self.assertNotEqual(p_bad.returncode, 0)


class MCPFunctionalTests(unittest.TestCase):
    def setUp(self):
        settings.set("disclaimer_accepted", True)
        settings.set("authorized", [])
        settings.set("plugins_disabled", [])
        settings.set("plugin_data", {})
        settings.set("plugin_market_favorites", [])
        settings.set("mcp_token", "")
        settings.set("engine", "python")
        self.server, self.ctrl = build_mcp_server()
        self.addCleanup(self.ctrl.close)

    def test_compliance_and_authorization_gates(self):
        # Stress test is blocked until legal disclaimer is accepted.
        settings.set("disclaimer_accepted", False)
        _call_tool(self.server, "authorize_target", {"target": "127.0.0.1", "note": "pre"})
        res, err = _call_tool(self.server, "start_stress_test", {
            "targets": ["http://127.0.0.1:8080"], "duration": 1, "rate": 10,
        })
        self.assertTrue(err)
        self.assertEqual(res["code"], "disclaimer_required")
        settings.set("authorized", [])

        # Disclaimer requires confirmed=true.
        res, err = _call_tool(self.server, "accept_disclaimer", {"confirmed": False})
        self.assertTrue(err)
        res, err = _call_tool(self.server, "accept_disclaimer", {"confirmed": True})
        self.assertFalse(err)
        self.assertTrue(res["disclaimer_accepted"])

        # Unauthorized target must be rejected before starting a test.
        res, err = _call_tool(self.server, "start_stress_test", {
            "targets": ["http://127.0.0.1:8080"], "duration": 1, "rate": 10,
        })
        self.assertTrue(err)
        self.assertEqual(res["code"], "target_not_authorized")

        # Authorize target and verify high-rate gate (> 500 QPS single AND combined).
        res, err = _call_tool(self.server, "authorize_target", {"target": "http://127.0.0.1:8080/health", "note": "unit-test"})
        self.assertFalse(err)
        self.assertEqual(res["host"], "127.0.0.1")
        self.assertTrue(res["is_private"])

        chk, err = _call_tool(self.server, "check_target_authorization", {"target": "127.0.0.1", "protocol": "HTTPS", "port": 8443})
        self.assertFalse(err)
        self.assertTrue(chk["authorized"])
        self.assertEqual(chk["resolved_url"], "https://127.0.0.1:8443")

        res, err = _call_tool(self.server, "start_stress_test", {
            "targets": ["127.0.0.1"], "duration": 1, "rate": 600,
        })
        self.assertTrue(err)
        self.assertEqual(res["code"], "high_rate_confirmation_required")

        # Combined multi-target rate (> 500 QPS across 2 targets at 300 each) also requires confirmation.
        res_comb, err_comb = _call_tool(self.server, "start_stress_test", {
            "targets": ["http://127.0.0.1:8081/a", "http://127.0.0.1:8082/b"],
            "duration": 1, "rate": 300,
        })
        self.assertTrue(err_comb)
        self.assertEqual(res_comb["code"], "high_rate_confirmation_required")

        # IPv6 canonicalization: authorizing ::1 authorizes [0:0:0:0:0:0:0:1].
        _call_tool(self.server, "authorize_target", {"target": "::1", "note": "ipv6"})
        chk6, err6 = _call_tool(self.server, "check_target_authorization", {"target": "http://[0:0:0:0:0:0:0:1]:8080/test"})
        self.assertFalse(err6)
        self.assertEqual(chk6["host"], "::1")
        self.assertTrue(chk6["authorized"])
        _call_tool(self.server, "revoke_authorized_target", {"target": "::1"})

        # Revoke & clear.
        _call_tool(self.server, "authorize_target", {"target": "localhost", "note": "temp"})
        listed, _ = _call_tool(self.server, "list_authorized_targets")
        self.assertEqual(listed["count"], 2)
        _call_tool(self.server, "revoke_authorized_target", {"target": "localhost"})
        listed, _ = _call_tool(self.server, "list_authorized_targets")
        self.assertEqual(listed["count"], 1)
        _, err = _call_tool(self.server, "clear_authorized_targets", {"confirm": False})
        self.assertTrue(err)
        res, err = _call_tool(self.server, "clear_authorized_targets", {"confirm": True})
        self.assertFalse(err)
        self.assertEqual(res["cleared_count"], 1)

    def test_local_stress_http_tcp_udp_reports_and_configs(self):
        # Start a local loopback HTTP server.
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackHTTP)
        http_port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)

        # Start a local loopback TCP echo server.
        tcp_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tcp_srv.bind(("127.0.0.1", 0))
        tcp_srv.listen(8)
        tcp_port = tcp_srv.getsockname()[1]
        tcp_stop = threading.Event()

        def tcp_accept():
            tcp_srv.settimeout(0.2)
            while not tcp_stop.is_set():
                try:
                    c, _ = tcp_srv.accept()
                    c.settimeout(0.2)
                    try:
                        c.recv(64)
                        c.sendall(b"1")
                    except OSError:
                        pass
                    c.close()
                except OSError:
                    pass

        threading.Thread(target=tcp_accept, daemon=True).start()
        self.addCleanup(tcp_srv.close)
        self.addCleanup(tcp_stop.set)

        _call_tool(self.server, "authorize_target", {"target": "127.0.0.1", "note": "loopback"})

        # 1. Blocking HTTP stress test.
        res, err = _call_tool(self.server, "start_stress_test", {
            "targets": [f"http://127.0.0.1:{http_port}/ping"],
            "protocol": "HTTP",
            "port": http_port,
            "threads": 2,
            "rate": 40,
            "duration": 1.0,
            "engine": "python",
            "wait": True,
        })
        self.assertFalse(err, res)
        self.assertTrue(res["completed"])
        rep = res["report"]
        self.assertGreater(rep["total"], 0)
        self.assertEqual(rep["fail"], 0)
        self.assertGreater(rep["bytes_tx"], 0)

        # 2. Export report to JSON & CSV.
        with tempfile.TemporaryDirectory() as tmp:
            jpath = os.path.join(tmp, "report.json")
            cpath = os.path.join(tmp, "report.csv")
            _, err = _call_tool(self.server, "export_stress_report", {"path": jpath, "format": "json"})
            self.assertFalse(err)
            self.assertTrue(os.path.isfile(jpath))
            _, err = _call_tool(self.server, "export_stress_report", {"path": cpath, "format": "csv"})
            self.assertFalse(err)
            csv_text = Path(cpath).read_text(encoding="utf-8-sig")
            self.assertIn("row_type,target,protocol", csv_text)
            self.assertIn("summary,ALL", csv_text)

            # 3. Config save/export/import round-trip.
            cfg_path = os.path.join(tmp, "cfg.json")
            _, err = _call_tool(self.server, "save_stress_config", {
                "targets": [f"http://127.0.0.1:{http_port}"], "protocol": "HTTP", "port": http_port,
                "threads": 4, "rate": 50, "duration_value": 10, "duration_unit": "sec",
            })
            self.assertFalse(err)
            _, err = _call_tool(self.server, "export_stress_config", {"path": cfg_path})
            self.assertFalse(err)
            imp, err = _call_tool(self.server, "import_stress_config", {"path": cfg_path})
            self.assertFalse(err)
            self.assertEqual(imp["config"]["port"], http_port)

        # 4. Async TCP stress test + status + early stop.
        started, err = _call_tool(self.server, "start_stress_test", {
            "targets": ["127.0.0.1"], "protocol": "TCP", "port": tcp_port,
            "threads": 2, "rate": 25, "duration": 5.0, "wait": False,
        })
        self.assertFalse(err, started)
        time.sleep(0.35)
        st, err = _call_tool(self.server, "get_stress_status")
        self.assertFalse(err)
        self.assertTrue(st["running"])
        stopped, err = _call_tool(self.server, "stop_stress_test")
        self.assertFalse(err)
        self.assertTrue(stopped["was_running"])
        self.assertGreater(stopped["report"]["total"], 0)

        # 5. UDP stress test.
        udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_sock.bind(("127.0.0.1", 0))
        udp_port = udp_sock.getsockname()[1]
        self.addCleanup(udp_sock.close)
        udp_res, err = _call_tool(self.server, "start_stress_test", {
            "targets": ["127.0.0.1"], "protocol": "UDP", "port": udp_port,
            "threads": 1, "rate": 20, "duration": 0.5, "wait": True,
        })
        self.assertFalse(err, udp_res)
        self.assertGreater(udp_res["report"]["success"], 0)

    def test_monitor_and_csv_export(self):
        metrics, err = _call_tool(self.server, "get_system_metrics", {"window_points": 10})
        self.assertFalse(err, metrics)
        self.assertTrue(metrics["available"])
        self.assertIsNotNone(metrics["latest"])
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = os.path.join(tmp, "mon.csv")
            exp, err = _call_tool(self.server, "export_monitor_csv", {"path": csv_path})
            self.assertFalse(err, exp)
            self.assertGreaterEqual(exp["rows"], 1)
        clr, err = _call_tool(self.server, "clear_monitor_history")
        self.assertFalse(err)
        self.assertEqual(clr["cleared"], "local")

    def test_collab_host_and_node_loopback(self):
        host_res, err = _call_tool(self.server, "collab_host_start", {
            "max_nodes": 4, "use_relay": False, "port": 0,
        })
        self.assertFalse(err, host_res)
        self.assertTrue(host_res["active"])
        code = host_res["code"]
        listen_port = host_res["listen_port"]

        join_res, err = _call_tool(self.server, "collab_node_join", {
            "code": code, "name": "worker-1", "use_relay": False,
            "host": f"127.0.0.1:{listen_port}", "auto_execute": False,
        })
        self.assertFalse(err, join_res)
        self.assertTrue(join_res["connected"])

        time.sleep(0.1)
        st, err = _call_tool(self.server, "collab_host_status")
        self.assertFalse(err)
        self.assertEqual(st["node_count"], 1)
        self.assertEqual(st["nodes"][0]["name"], "worker-1")

        # Unauthorized target broadcast is blocked.
        _, err = _call_tool(self.server, "collab_host_broadcast_start", {"target": "127.0.0.1"})
        self.assertTrue(err)

        _call_tool(self.server, "authorize_target", {"target": "127.0.0.1"})
        bstart, err = _call_tool(self.server, "collab_host_broadcast_start", {
            "target": "127.0.0.1", "protocol": "HTTP", "rate": 10, "duration": 2,
        })
        self.assertFalse(err, bstart)
        self.assertEqual(bstart["notified_nodes"], 1)
        time.sleep(0.15)
        nst, _ = _call_tool(self.server, "collab_node_status")
        self.assertEqual(nst["last_command"]["type"], "start")

        bstop, err = _call_tool(self.server, "collab_host_broadcast_stop")
        self.assertFalse(err)
        self.assertEqual(bstop["notified_nodes"], 1)

        _call_tool(self.server, "collab_node_leave")
        _call_tool(self.server, "collab_host_stop")

    def test_server_agents_local_hub_limits_registry_and_bundles(self):
        hub, err = _call_tool(self.server, "start_local_hub", {
            "host": "127.0.0.1", "port": 0, "save_connection": True,
        })
        self.assertFalse(err, hub)
        hub_url = hub["hub_url"]

        prov, err = _call_tool(self.server, "provision_server_agent", {"name": "hk-node-01"})
        self.assertFalse(err, prov)
        aid = prov["agent_id"]
        atok = prov["token"]

        # Simulate the remote agent registering and sending a heartbeat with limits + system metrics.
        def hub_post(path, payload):
            req = Request(hub_url + path, data=json.dumps(payload).encode("utf-8"),
                          headers={"Content-Type": "application/json",
                                   "Authorization": f"Bearer {atok}"}, method="POST")
            with urlopen(req, timeout=5) as r:
                return json.loads(r.read().decode("utf-8"))

        hub_post("/v1/agents/register", {
            "agent_id": aid,
            "token": atok,
            "metadata": {
                "hostname": "hk-01.internal",
                "platform": "Linux-x86_64",
                "limits": {
                    "max_rate": 50, "max_duration": 60, "max_threads": 8,
                    "max_packet_size": 4096, "protocols": ["HTTP", "HTTPS", "TCP"],
                },
            },
        })
        hub_post(f"/v1/agents/{aid}/heartbeat", {
            "state": "idle",
            "system": {
                "v": 1, "available": True, "source": "proc", "interval": 1.0,
                "samples": [{
                    "ts": time.time(), "cpu": 12.5, "mem_percent": 40.0,
                    "mem_used_gb": 3.2, "mem_total_gb": 8.0,
                    "down_kbs": 100.0, "up_kbs": 50.0, "tcp_conns": 22, "proc_count": 90,
                }],
            },
        })

        # List & search agents.
        listed, err = _call_tool(self.server, "list_server_agents", {"query": "hk online"})
        self.assertFalse(err, listed)
        self.assertEqual(listed["total"], 1)
        self.assertEqual(listed["agents"][0]["reported_limits"]["max_rate"], 50.0)

        # Remote monitoring & CSV export.
        rm, err = _call_tool(self.server, "get_remote_metrics", {"agent_id": aid})
        self.assertFalse(err, rm)
        self.assertEqual(rm["status"], "ok")
        self.assertEqual(rm["latest"]["cpu_percent"], 12.5)

        # Check limits and dispatch fitted job.
        _call_tool(self.server, "authorize_target", {"target": "127.0.0.1"})
        chk, err = _call_tool(self.server, "check_agent_job_limits", {
            "agent_ids": [aid], "target": "127.0.0.1", "rate": 200, "threads": 16, "duration": 120,
        })
        self.assertFalse(err, chk)
        self.assertFalse(chk["evaluations"][0]["can_run_as_is"])
        self.assertTrue(chk["evaluations"][0]["can_run_fitted"])
        self.assertEqual(chk["evaluations"][0]["fitted_job"]["rate"], 50.0)

        dispatched, err = _call_tool(self.server, "start_server_agent_job", {
            "agent_ids": [aid], "target": "127.0.0.1", "rate": 200, "threads": 16, "duration": 120,
            "fit_to_limits": True,
        })
        self.assertFalse(err, dispatched)
        self.assertTrue(dispatched["ok"])
        self.assertEqual(dispatched["results"][0]["job"]["rate"], 50.0)

        stopped, err = _call_tool(self.server, "stop_server_agent_job", {"agent_ids": [aid]})
        self.assertFalse(err, stopped)
        self.assertTrue(stopped["ok"])

        # Remove & restore from local list.
        _call_tool(self.server, "remove_server_agents_from_list", {"agent_ids": [aid]})
        listed2, _ = _call_tool(self.server, "list_server_agents")
        self.assertEqual(listed2["total"], 0)
        rem, _ = _call_tool(self.server, "list_removed_server_agents")
        self.assertEqual(rem["count"], 1)
        _call_tool(self.server, "restore_server_agents", {"agent_ids": [aid]})
        listed3, _ = _call_tool(self.server, "list_server_agents")
        self.assertEqual(listed3["total"], 1)

        # Generate node bundles (existing_hub + relay).
        with tempfile.TemporaryDirectory() as tmp:
            hub_zip = os.path.join(tmp, "hub_node.zip")
            b1, err = _call_tool(self.server, "generate_server_node_bundle", {
                "name": "node-hub", "output_path": hub_zip, "mode": "existing_hub",
            })
            self.assertFalse(err, b1)
            with zipfile.ZipFile(hub_zip) as zf:
                names = set(zf.namelist())
                self.assertIn("linux/server_agent.py", names)
                self.assertIn("linux/agent.json", names)
                self.assertIn("linux/start-agent.sh", names)

            relay_zip = os.path.join(tmp, "relay_node.zip")
            b2, err = _call_tool(self.server, "generate_server_node_bundle", {
                "name": "node-relay", "output_path": relay_zip, "mode": "relay",
                "save_connection": False,
            })
            self.assertFalse(err, b2)
            self.assertTrue(b2["hub_url"].startswith("mqtt://"))

        _call_tool(self.server, "stop_local_hub")

    def test_plugins_custom_protocol_exporter_targets_and_marketplace(self):
        plugin_code = (
            'def _write_mock(r, p):\n'
            '    with open(p, "w", encoding="utf-8") as fh:\n'
            '        fh.write("OK:" + str(r["total"]))\n'
            'class DemoMCPPlugin(FlowBenchPlugin):\n'
            '    name = ("演示插件", "Demo MCP Plugin")\n'
            '    version = "1.0.0"\n'
            '    author = "Tester"\n'
            '    description = ("测试扩展", "Test extensions")\n'
            '    def on_load(self, ctx):\n'
            '        ctx.register_protocol("MOCKPROTO", lambda c, t, st: (True, None, 16))\n'
            '        ctx.register_exporter("Mock Export", _write_mock)\n'
            '        ctx.register_target_provider("Mock Targets", lambda: ["127.0.0.1"])\n'
        )
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "demo_mcp_plugin.py")
            Path(src).write_text(plugin_code, encoding="utf-8")

            imp, err = _call_tool(self.server, "import_plugin", {"path": src})
            self.assertFalse(err, imp)

            ext, err = _call_tool(self.server, "list_plugin_extensions")
            self.assertFalse(err)
            self.assertIn("MOCKPROTO", ext["protocols"])
            self.assertIn("Mock Export", ext["exporters"])
            self.assertIn("Mock Targets", ext["target_providers"])

            targs, err = _call_tool(self.server, "fetch_plugin_targets", {"provider_name": "Mock Targets"})
            self.assertFalse(err)
            self.assertEqual(targs["targets"], ["127.0.0.1"])

            # Run stress test with plugin protocol & export via plugin exporter.
            _call_tool(self.server, "authorize_target", {"target": "127.0.0.1"})
            run, err = _call_tool(self.server, "start_stress_test", {
                "targets": ["127.0.0.1"], "protocol": "MOCKPROTO",
                "threads": 1, "rate": 20, "duration": 0.4, "wait": True,
            })
            self.assertFalse(err, run)
            self.assertGreater(run["report"]["success"], 0)

            exp_file = os.path.join(tmp, "custom.txt")
            _, err = _call_tool(self.server, "export_stress_report", {
                "path": exp_file, "plugin_exporter_name": "Mock Export",
            })
            self.assertFalse(err)
            self.assertTrue(Path(exp_file).read_text(encoding="utf-8").startswith("OK:"))

            # Plugin private data, disable/enable/reload/remove.
            _call_tool(self.server, "set_plugin_data", {"plugin_id": "demo_mcp_plugin", "key": "k", "value": 42})
            got, _ = _call_tool(self.server, "get_plugin_data", {"plugin_id": "demo_mcp_plugin", "key": "k"})
            self.assertEqual(got["value"], 42)
            _call_tool(self.server, "disable_plugin", {"plugin_id": "demo_mcp_plugin"})
            _call_tool(self.server, "enable_plugin", {"plugin_id": "demo_mcp_plugin"})
            _call_tool(self.server, "reload_plugin", {"plugin_id": "demo_mcp_plugin"})
            _, err = _call_tool(self.server, "remove_plugin", {"plugin_id": "demo_mcp_plugin", "confirm": True})
            self.assertFalse(err)

            # Marketplace cache search, favorites & SHA-256 verified install.
            sample_bytes = plugin_code.encode("utf-8")
            digest = hashlib.sha256(sample_bytes).hexdigest()
            cache_path = os.path.join(os.environ["APPDATA"], "FlowBench", "market_cache.json")
            Path(cache_path).write_text(json.dumps({
                "plugins": [{
                    "id": "cached_demo",
                    "name": "Cached Demo",
                    "version": "1.2.0",
                    "author": "FlowBench",
                    "category": "protocol",
                    "file": "cached_demo.py",
                    "sha256": digest,
                }],
            }), encoding="utf-8")

            found, err = _call_tool(self.server, "search_marketplace_plugins", {
                "query": "cached", "category": "protocol", "cache_only": True,
            })
            self.assertFalse(err, found)
            self.assertEqual(found["count"], 1)

            favs, err = _call_tool(self.server, "manage_marketplace_favorites", {
                "action": "add", "plugin_id": "cached_demo",
            })
            self.assertFalse(err)
            self.assertIn("cached_demo", favs["favorites"])

            with patch("app.mcp.plugins_runtime.fetch_marketplace_index",
                       return_value=([found["plugins"][0]], True)), \
                 patch("app.mcp.plugins_runtime._http_get_bytes", return_value=(200, sample_bytes)):
                inst, err = _call_tool(self.server, "install_marketplace_plugin", {"plugin_id": "cached_demo"})
                self.assertFalse(err, inst)
                self.assertEqual(inst["sha256"], digest)
            _call_tool(self.server, "remove_plugin", {"plugin_id": "cached_demo", "confirm": True})

    def test_settings_backup_diagnostics_audit_network_and_gui_bridge(self):
        upd, err = _call_tool(self.server, "update_settings", {
            "updates": {"theme": "dark", "default_threads": 12, "mcp_port": 9001},
        })
        self.assertFalse(err, upd)
        self.assertEqual(upd["settings"]["preferences"]["theme"], "dark")
        self.assertEqual(upd["settings"]["runtime"]["mcp_port"], 9001)

        # Reject disallowed/secret key via update_settings.
        _, err = _call_tool(self.server, "update_settings", {"updates": {"github_token": "bad"}})
        self.assertTrue(err)

        with tempfile.TemporaryDirectory() as tmp:
            bpath = os.path.join(tmp, "settings-backup.json")
            lpath = os.path.join(tmp, "audit.log")
            _, err = _call_tool(self.server, "export_settings_backup", {"path": bpath})
            self.assertFalse(err)
            _, err = _call_tool(self.server, "reset_preferences", {"confirm": True})
            self.assertFalse(err)
            self.assertEqual(settings.theme, "light")
            _, err = _call_tool(self.server, "import_settings_backup", {"path": bpath})
            self.assertFalse(err)
            self.assertEqual(settings.theme, "dark")

            diag, err = _call_tool(self.server, "get_diagnostics")
            self.assertFalse(err)
            self.assertIn("app_version", diag)

            audit, err = _call_tool(self.server, "read_audit_log", {"limit": 20})
            self.assertFalse(err)
            self.assertGreaterEqual(audit["returned"], 1)

            exp_log, err = _call_tool(self.server, "export_audit_log", {"path": lpath})
            self.assertFalse(err)
            self.assertGreaterEqual(exp_log["lines"], 1)

        net, err = _call_tool(self.server, "get_network_info", {"check_public_ip": False})
        self.assertFalse(err)
        self.assertTrue(net["lan_ip"])

        # Headless GUI state reports gui_available=False.
        gui_st, err = _call_tool(self.server, "gui_get_state")
        self.assertFalse(err)
        self.assertFalse(gui_st["gui_available"])
        _, err = _call_tool(self.server, "gui_navigate", {"page": "stress"})
        self.assertTrue(err)

        # Attached GUI bridge delegates cleanly.
        class _FakeGuiBridge:
            def get_state(self):
                return {"active_page": "dashboardView", "visible": True}

            def navigate(self, page, bring_to_front=False):
                return {"ok": True, "active_page": f"{page}View", "bring_to_front": bring_to_front}

            def set_monitor_source(self, source="", window_seconds=None, paused=None):
                return {"ok": True, "source": source, "window_seconds": window_seconds or 60, "paused": bool(paused)}

        gui_srv, gui_ctrl = build_mcp_server(gui_bridge=_FakeGuiBridge())
        self.addCleanup(gui_ctrl.close)
        st2, err = _call_tool(gui_srv, "gui_get_state")
        self.assertFalse(err)
        self.assertTrue(st2["gui_available"])
        nav, err = _call_tool(gui_srv, "gui_navigate", {"page": "monitor", "bring_to_front": True})
        self.assertFalse(err)
        self.assertEqual(nav["active_page"], "monitorView")
        mon, err = _call_tool(gui_srv, "gui_set_monitor_source", {"source": "srv-1", "window_seconds": 300, "paused": True})
        self.assertFalse(err)
        self.assertEqual(mon["source"], "srv-1")

    def test_specs_and_settings_view_i18n_hygiene(self):
        # Verify MCP.spec uses app.ico (matching FlowBench packaging invariants).
        tree = ast.parse((ROOT / "MCP.spec").read_text(encoding="utf-8"))
        exe_call = next(n for n in ast.walk(tree)
                        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "EXE")
        icon = next(kw.value for kw in exe_call.keywords if kw.arg == "icon")
        self.assertEqual(ast.literal_eval(icon), "app.ico")

        # Verify settings_view.py parses cleanly and has no Chinese chars in English L(zh, en) args.
        sv_tree = ast.parse((ROOT / "app" / "ui" / "settings_view.py").read_text(encoding="utf-8"))
        han_re = re.compile(r"[\u4e00-\u9fff]")
        for node in ast.walk(sv_tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "L":
                if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                    self.assertIsNone(han_re.search(node.args[1].value),
                                      f"Chinese text in English UI string: {node.args[1].value!r}")

    def test_runtime_and_security_regressions(self):
        # 1. Explicit engine='rust' on unsupported TCP protocol must fail instead of silently falling back.
        _call_tool(self.server, "authorize_target", {"target": "127.0.0.1"})
        res_rust, err_rust = _call_tool(self.server, "start_stress_test", {
            "targets": ["127.0.0.1"], "protocol": "TCP", "port": 80,
            "duration": 0.5, "rate": 5, "engine": "rust",
        })
        self.assertTrue(err_rust)

        # 2. Multi-target same host with distinct paths keeps both targets and reports HTTP (not MIX).
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), _LoopbackHTTP)
        http_port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        multi, err_m = _call_tool(self.server, "start_stress_test", {
            "targets": [f"http://127.0.0.1:{http_port}/a", f"http://127.0.0.1:{http_port}/b"],
            "protocol": "HTTP", "threads": 1, "rate": 20, "duration": 0.4, "engine": "python", "wait": True,
        })
        self.assertFalse(err_m, multi)
        self.assertEqual(len(multi["report"]["targets"]), 2)
        self.assertEqual(multi["report"]["protocol"], "HTTP")

        # 3. Collab remote start refuses mismatched url host & reports stats back to host.
        self.ctrl._on_collab_remote_start({
            "target": "127.0.0.1",
            "url": "http://evil.example/steal",
            "protocol": "HTTP",
            "port": 80,
            "threads": 1,
            "rate": 5,
            "duration": 1,
            "packet_size": 64,
            "timeout": 1000,
        })
        self.assertFalse(self.ctrl._stress.running)

        # Corrupt non-numeric peer stats do not crash collab_host_status.
        host_res, err = _call_tool(self.server, "collab_host_start", {"port": 0, "use_relay": False})
        self.assertFalse(err)
        self.ctrl._collab_host._sessions["fake:1"] = {
            "sock": None, "name": "bad-peer",
            "stats": {"total": "corrupt", "success": None, "fail": True, "qps": float("nan"), "tx": "bad"},
        }
        st_h, err_h = _call_tool(self.server, "collab_host_status")
        self.assertFalse(err_h, st_h)
        self.assertEqual(st_h["aggregate"]["total"], 0)
        self.ctrl._collab_host._sessions.pop("fake:1", None)
        _call_tool(self.server, "collab_host_stop")

        # 4. Hub rejects '/' in agent_id; unknown agent in check_agent_job_limits cannot run; remove evicts monitor cache.
        hub, err = _call_tool(self.server, "start_local_hub", {"host": "127.0.0.1", "port": 0, "save_connection": True})
        self.assertFalse(err, hub)
        bad_prov, err_bp = _call_tool(self.server, "provision_server_agent", {"name": "bad", "agent_id": "a/b"})
        self.assertTrue(err_bp)

        chk_u, err_cu = _call_tool(self.server, "check_agent_job_limits", {
            "agent_ids": ["ghost-agent"], "target": "127.0.0.1", "rate": 10,
        })
        self.assertFalse(err_cu)
        ev = chk_u["evaluations"][0]
        self.assertFalse(ev["found"])
        self.assertFalse(ev["can_run_as_is"])
        self.assertFalse(ev["can_run_fitted"])
        self.assertIsNone(ev["fitted_job"])

        prov_ok, _ = _call_tool(self.server, "provision_server_agent", {"name": "evict-me"})
        aid = prov_ok["agent_id"]
        self.ctrl._remote_monitor.ingest([{"agent_id": aid, "name": "evict-me", "online": True}])
        _call_tool(self.server, "remove_server_agents_from_list", {"agent_ids": [aid]})
        _, err_ev = _call_tool(self.server, "get_remote_metrics", {"agent_id": aid, "refresh": False})
        self.assertTrue(err_ev)

        # 5. Node bundle rejects bad limits & handles bare IPv6 all_in_one.
        with tempfile.TemporaryDirectory() as tmp:
            _, err_lim = _call_tool(self.server, "generate_server_node_bundle", {
                "name": "bad", "output_path": os.path.join(tmp, "b.zip"),
                "mode": "relay", "max_rate": -5,
            })
            self.assertTrue(err_lim)
            v6_zip = os.path.join(tmp, "v6.zip")
            b_v6, err_v6 = _call_tool(self.server, "generate_server_node_bundle", {
                "name": "v6-node", "output_path": v6_zip, "mode": "all_in_one",
                "server_address": "::1", "save_connection": False,
            })
            self.assertFalse(err_v6, b_v6)
            self.assertEqual(b_v6["hub_url"], "https://[::1]:8787")
        _call_tool(self.server, "stop_local_hub")

        # 6. Non-loopback mcp_host rejected without mcp_token.
        res_h, err_mh = _call_tool(self.server, "update_settings", {"updates": {"mcp_host": "0.0.0.0"}})
        self.assertTrue(err_mh)
        self.assertEqual(res_h["code"], "token_required")

        # 7. Marketplace path traversal & http:// rejected.
        from app.mcp.plugins_runtime import parse_market_index, plugin_download_urls
        digest = "a" * 64
        parsed = parse_market_index({"plugins": [
            {"id": "bad1", "file": "../escape.py", "sha256": digest},
            {"id": "bad2", "file": "http://insecure.example/x.py", "sha256": digest},
            {"id": "good1", "file": "safe_plugin.py", "sha256": digest},
        ]})
        self.assertEqual([e["id"] for e in parsed], ["good1"])
        with self.assertRaises(ValueError):
            plugin_download_urls("../escape.py")
        with self.assertRaises(ValueError):
            plugin_download_urls("http://insecure.example/x.py")

        # 8. Audit log level filter matches header prefix & normalizes WARN -> WARNING.
        from app.services.logger import log
        log.info("marker with [ERROR] inside info message")
        log.warn("marker warning line")
        err_logs, _ = _call_tool(self.server, "read_audit_log", {"level": "ERROR", "search": "marker with [ERROR]"})
        self.assertEqual(err_logs["total_matched"], 0)
        warn_logs, _ = _call_tool(self.server, "read_audit_log", {"level": "WARN", "search": "marker warning line"})
        self.assertGreaterEqual(warn_logs["total_matched"], 1)

        # 9. Plugin import rejects __init__.py without touching settings.
        with tempfile.TemporaryDirectory() as tmp:
            init_py = os.path.join(tmp, "__init__.py")
            Path(init_py).write_text("# not a plugin\n", encoding="utf-8")
            _, err_init = _call_tool(self.server, "import_plugin", {"path": init_py})
            self.assertTrue(err_init)


class MCPGuiIntegrationTests(unittest.TestCase):
    def test_embedded_gui_bridge_monitor_source_navigation_and_settings(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication, QWidget
            from app.ui.main_window import MainWindow
        except Exception as exc:
            self.skipTest(f"PySide6 unavailable: {exc}")

        app = QApplication.instance() or QApplication([])
        settings.set("animations_enabled", False)
        settings.set("minimize_to_tray", False)
        settings.set("mcp_enabled", False)
        settings.set("mcp_host", "127.0.0.1")
        settings.set("mcp_port", 8765)
        settings.set("mcp_token", "")

        with patch("app.services.market.MarketClient.fetch_index"):
            win = MainWindow()
            win.tray_icon.hide()
            self.addCleanup(lambda: (win.stop_embedded_mcp(), win.close(), win.deleteLater(), app.processEvents()))

            mgr = win.ensure_mcp_manager()
            bridge = mgr._bridge

            # 1. Monitor source switches properly with tuple _source_items and rejects unknown source.
            mon = win.monitor
            mon._source_items = [("", "This PC"), ("srv-hk-1", "HK Node")]
            mon._updating_sources = True
            mon.sourceCombo.clear()
            for aid, lbl in mon._source_items:
                mon.sourceCombo.addItem(lbl, userData=aid)
            mon._updating_sources = False

            res = bridge.set_monitor_source(source="srv-hk-1", window_seconds=300, paused=True)
            self.assertEqual(res["source"], "srv-hk-1")
            self.assertEqual(res["window_seconds"], 300)
            self.assertTrue(res["paused"])
            from app.mcp.protocol import ToolExecutionError
            with self.assertRaises(ToolExecutionError) as ctx:
                bridge.set_monitor_source(source="no-such-agent")
            self.assertEqual(ctx.exception.code, "unknown_source")

            # 2. Case-preserving plugin:<id> navigation.
            dummy = QWidget(win)
            dummy.setObjectName("plugin_MyCamelPlugin")
            win.stackedWidget.addWidget(dummy)
            win._plugin_pages["MyCamelPlugin"] = dummy
            nav_res = bridge.navigate("plugin:MyCamelPlugin")
            self.assertEqual(nav_res["active_page"], "plugin_MyCamelPlugin")

            # 3. StressView _restore_form clears headersEdit when headers is empty.
            win.stress.headersEdit.setPlainText('{"X-Old": "1"}')
            settings.set("stress_form", {"target": "127.0.0.1", "headers": ""})
            win.stress._restore_form()
            self.assertEqual(win.stress.headersEdit.toPlainText(), "")

            # 4. Embedded MCP server starts, copies live URL, recovers on port change, and stops cleanly on closeEvent.
            url = mgr.start(host="127.0.0.1", port=0)
            self.assertTrue(mgr.running)
            win.settingsView._copy_mcp_config("http")
            clip = json.loads(QApplication.clipboard().text())
            self.assertEqual(clip["mcpServers"]["flowbench"]["url"], url)

            # Port-conflict recovery: stop server while mcp_enabled=True, then pick a free port -> restarts cleanly.
            settings.set("mcp_enabled", True)
            mgr.stop()
            self.assertFalse(mgr.running)
            self.assertEqual(mgr.last_error, "")
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
                probe.bind(("127.0.0.1", 0))
                free_port = probe.getsockname()[1]
            win.settingsView._mcp_port_changed(free_port)
            self.assertTrue(mgr.running)
            self.assertEqual(mgr.url, f"http://127.0.0.1:{free_port}/mcp")

            win.close()
            app.processEvents()
            self.assertFalse(mgr.running)


if __name__ == "__main__":
    unittest.main()
