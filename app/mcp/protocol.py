"""Model Context Protocol (MCP) JSON-RPC 2.0 server and stdio transport.

Pure Python standard-library implementation compatible with MCP protocol
versions 2024-11-05, 2025-03-26 and 2025-06-18, with zero third-party
dependencies so it works both inside the packaged FlowBench desktop app and
as a lightweight headless CLI server.
"""
from __future__ import annotations

import io
import json
import math
import re
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set
from urllib.parse import unquote

SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[0]

# JSON-RPC 2.0 & MCP standard error codes
ERR_PARSE = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603
ERR_RESOURCE_NOT_FOUND = -32002

MAX_STDIO_MESSAGE_BYTES = 16 * 1024 * 1024  # 16 MiB

_VALID_LOG_LEVELS = {
    "debug", "info", "notice", "warning",
    "error", "critical", "alert", "emergency",
}


class MCPError(Exception):
    """JSON-RPC protocol error returned in the top-level ``error`` object."""

    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = int(code)
        self.message = str(message)
        self.data = data

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.data is not None:
            payload["data"] = sanitize_json_value(self.data)
        return payload


class ToolExecutionError(Exception):
    """Domain/validation error reported inside a tool result with ``isError=True``."""

    def __init__(self, message: str, code: str = "error", details: Any = None):
        super().__init__(message)
        self.message = str(message)
        self.code = str(code)
        self.details = details

    def to_payload(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"ok": False, "error": self.message, "code": self.code}
        if self.details is not None:
            out["details"] = self.details
        return out


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Invalid JSON constant: {token}")


def parse_json_strict(text: str) -> Any:
    """Parse strict RFC 8259 JSON, rejecting NaN/Infinity/-Infinity."""
    return json.loads(text, parse_constant=_reject_json_constant)


def sanitize_json_value(value: Any, _seen: Optional[Set[int]] = None) -> Any:
    """Convert arbitrary Python values into strict RFC 8259 JSON-safe values."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (dict, list, tuple, set)):
        seen = set() if _seen is None else _seen
        obj_id = id(value)
        if obj_id in seen:
            return "<circular>"
        seen.add(obj_id)
        try:
            if isinstance(value, dict):
                return {str(k): sanitize_json_value(v, seen) for k, v in value.items()}
            return [sanitize_json_value(v, seen) for v in value]
        finally:
            seen.discard(obj_id)
    return str(value)


def dumps_json(value: Any, *, indent: Optional[int] = None) -> str:
    clean = sanitize_json_value(value)
    if indent is None:
        return json.dumps(clean, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return json.dumps(clean, ensure_ascii=False, indent=indent, allow_nan=False)


def _validate_schema_value(path: str, value: Any, schema: Dict[str, Any]) -> None:
    """Validate a tool argument value against its declared JSON Schema."""
    if not isinstance(schema, dict):
        return

    expected_type = schema.get("type")
    if expected_type == "boolean":
        if type(value) is not bool:
            raise ToolExecutionError(
                f"Argument '{path}' must be a boolean (true/false), got {type(value).__name__}",
                code="invalid_argument",
            )
    elif expected_type == "integer":
        if type(value) is not int:
            raise ToolExecutionError(
                f"Argument '{path}' must be an integer, got {type(value).__name__}",
                code="invalid_argument",
            )
    elif expected_type == "number":
        if type(value) not in (int, float) or not math.isfinite(float(value)):
            raise ToolExecutionError(
                f"Argument '{path}' must be a finite number, got {type(value).__name__}",
                code="invalid_argument",
            )
    elif expected_type == "string":
        if type(value) is not str:
            raise ToolExecutionError(
                f"Argument '{path}' must be a string, got {type(value).__name__}",
                code="invalid_argument",
            )
    elif expected_type == "array":
        if type(value) is not list:
            raise ToolExecutionError(
                f"Argument '{path}' must be an array, got {type(value).__name__}",
                code="invalid_argument",
            )
        min_items = schema.get("minItems")
        if isinstance(min_items, int) and len(value) < min_items:
            raise ToolExecutionError(
                f"Argument '{path}' must contain at least {min_items} item(s)",
                code="invalid_argument",
            )
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                _validate_schema_value(f"{path}[{idx}]", item, item_schema)
    elif expected_type == "object":
        if type(value) is not dict:
            raise ToolExecutionError(
                f"Argument '{path}' must be a JSON object, got {type(value).__name__}",
                code="invalid_argument",
            )
        add_props = schema.get("additionalProperties")
        if isinstance(add_props, dict):
            for k, v in value.items():
                _validate_schema_value(f"{path}.{k}", v, add_props)

    if "enum" in schema:
        allowed = schema["enum"]
        # Prevent True == 1 / False == 0 accidental enum matches.
        matched = any(value == opt and (type(value) is bool) == (type(opt) is bool) for opt in allowed)
        if not matched:
            raise ToolExecutionError(
                f"Argument '{path}' must be one of {allowed!r}",
                code="invalid_argument",
            )

    if type(value) in (int, float) and type(value) is not bool:
        if "minimum" in schema and value < schema["minimum"]:
            raise ToolExecutionError(
                f"Argument '{path}' must be >= {schema['minimum']}",
                code="invalid_argument",
            )
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            raise ToolExecutionError(
                f"Argument '{path}' must be > {schema['exclusiveMinimum']}",
                code="invalid_argument",
            )
        if "maximum" in schema and value > schema["maximum"]:
            raise ToolExecutionError(
                f"Argument '{path}' must be <= {schema['maximum']}",
                code="invalid_argument",
            )


@dataclass
class ToolDef:
    name: str
    description: str
    input_schema: Dict[str, Any]
    handler: Callable[[Dict[str, Any]], Any]
    annotations: Dict[str, Any] = field(default_factory=dict)

    def to_mcp(self) -> Dict[str, Any]:
        entry: Dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }
        if self.annotations:
            entry["annotations"] = dict(self.annotations)
        return entry


@dataclass
class ResourceDef:
    uri: str
    name: str
    description: str
    mime_type: str
    handler: Callable[[], Any]

    def to_mcp(self) -> Dict[str, Any]:
        return {
            "uri": self.uri,
            "name": self.name,
            "description": self.description,
            "mimeType": self.mime_type,
        }


@dataclass
class ResourceTemplateDef:
    uri_template: str
    name: str
    description: str
    mime_type: str
    pattern: re.Pattern
    handler: Callable[[Dict[str, str]], Any]

    def to_mcp(self) -> Dict[str, Any]:
        return {
            "uriTemplate": self.uri_template,
            "name": self.name,
            "description": self.description,
            "mimeType": self.mime_type,
        }


@dataclass
class PromptDef:
    name: str
    description: str
    arguments: List[Dict[str, Any]]
    handler: Callable[[Dict[str, Any]], Dict[str, Any]]

    def to_mcp(self) -> Dict[str, Any]:
        entry: Dict[str, Any] = {
            "name": self.name,
            "description": self.description,
        }
        if self.arguments:
            entry["arguments"] = list(self.arguments)
        return entry


class MCPServer:
    """Protocol-level MCP JSON-RPC 2.0 router for tools, resources and prompts."""

    def __init__(self, name: str, version: str, instructions: str = ""):
        self.name = str(name)
        self.version = str(version)
        self.instructions = str(instructions or "")
        self._tools: Dict[str, ToolDef] = {}
        self._resources: Dict[str, ResourceDef] = {}
        self._resource_templates: List[ResourceTemplateDef] = []
        self._prompts: Dict[str, PromptDef] = {}
        self._log_level = "info"
        self._lock = threading.RLock()

    # ---------- Registration ----------

    def register_tool(
        self,
        name: str,
        description: str,
        input_schema: Dict[str, Any],
        handler: Callable[[Dict[str, Any]], Any],
        *,
        read_only: bool = False,
        destructive: bool = False,
        idempotent: bool = False,
        open_world: bool = False,
    ) -> None:
        annotations = {
            "readOnlyHint": bool(read_only),
            "destructiveHint": bool(destructive),
            "idempotentHint": bool(idempotent),
            "openWorldHint": bool(open_world),
        }
        schema = dict(input_schema or {})
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})
        with self._lock:
            self._tools[name] = ToolDef(
                name=name,
                description=description,
                input_schema=schema,
                handler=handler,
                annotations=annotations,
            )

    def register_resource(
        self,
        uri: str,
        name: str,
        description: str,
        handler: Callable[[], Any],
        mime_type: str = "application/json",
    ) -> None:
        with self._lock:
            self._resources[uri] = ResourceDef(
                uri=uri,
                name=name,
                description=description,
                mime_type=mime_type,
                handler=handler,
            )

    def register_resource_template(
        self,
        uri_template: str,
        name: str,
        description: str,
        handler: Callable[[Dict[str, str]], Any],
        mime_type: str = "application/json",
    ) -> None:
        regex = "^" + re.sub(
            r"\\\{([A-Za-z_][A-Za-z0-9_]*)\\\}",
            r"(?P<\1>[^/]+)",
            re.escape(uri_template),
        ) + "$"
        with self._lock:
            self._resource_templates.append(ResourceTemplateDef(
                uri_template=uri_template,
                name=name,
                description=description,
                mime_type=mime_type,
                pattern=re.compile(regex),
                handler=handler,
            ))

    def register_prompt(
        self,
        name: str,
        description: str,
        arguments: List[Dict[str, Any]],
        handler: Callable[[Dict[str, Any]], Dict[str, Any]],
    ) -> None:
        with self._lock:
            self._prompts[name] = PromptDef(
                name=name,
                description=description,
                arguments=list(arguments or []),
                handler=handler,
            )

    def list_tools(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [tool.to_mcp() for tool in self._tools.values()]

    def list_resources(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [res.to_mcp() for res in self._resources.values()]

    def list_resource_templates(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [tpl.to_mcp() for tpl in self._resource_templates]

    def list_prompts(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [prompt.to_mcp() for prompt in self._prompts.values()]

    def call_tool_direct(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Direct Python helper to invoke a registered tool by name."""
        return self._dispatch_tool_call({"name": name, "arguments": arguments or {}})

    # ---------- JSON-RPC Handling ----------

    def handle_json(self, raw_text: str) -> Optional[str]:
        try:
            payload = parse_json_strict(raw_text)
        except Exception as exc:
            return dumps_json(self._error_response(None, ERR_PARSE, f"Parse error: {exc}"))
        response = self.handle_message(payload)
        if response is None:
            return None
        return dumps_json(response)

    def handle_message(self, payload: Any) -> Any:
        if isinstance(payload, list):
            if not payload:
                return self._error_response(None, ERR_INVALID_REQUEST, "Empty JSON-RPC batch")
            responses = []
            for item in payload:
                resp = self._handle_single(item)
                if resp is not None:
                    responses.append(resp)
            return responses if responses else None
        return self._handle_single(payload)

    def _handle_single(self, message: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(message, dict):
            return self._error_response(None, ERR_INVALID_REQUEST, "Request must be a JSON object")

        has_id = "id" in message
        req_id = message.get("id")
        # JSON-RPC 2.0 + MCP forbid boolean and null request IDs.
        if has_id and (isinstance(req_id, bool) or not isinstance(req_id, (str, int))):
            return self._error_response(None, ERR_INVALID_REQUEST, "Invalid request id")

        if message.get("jsonrpc") != "2.0":
            return self._error_response(req_id if has_id else None, ERR_INVALID_REQUEST, "jsonrpc must be '2.0'")

        method = message.get("method")
        if not isinstance(method, str) or not method:
            return self._error_response(req_id if has_id else None, ERR_INVALID_REQUEST, "method must be a non-empty string")

        params = message.get("params")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            if not has_id:
                return None
            return self._error_response(req_id, ERR_INVALID_PARAMS, "params must be an object")

        # Notifications carry no id and MUST NOT receive a response.
        if not has_id:
            self._handle_notification(method, params)
            return None

        try:
            result = self._dispatch_request(method, params)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": sanitize_json_value(result),
            }
        except MCPError as exc:
            return self._error_response(req_id, exc.code, exc.message, exc.data)
        except Exception as exc:
            return self._error_response(req_id, ERR_INTERNAL, f"Internal error: {exc}")

    def _handle_notification(self, method: str, params: Dict[str, Any]) -> None:
        return

    def _dispatch_request(self, method: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if method == "initialize":
            return self._handle_initialize(params)
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.list_tools()}
        if method == "tools/call":
            return self._dispatch_tool_call(params)
        if method == "resources/list":
            return {"resources": self.list_resources()}
        if method == "resources/templates/list":
            return {"resourceTemplates": self.list_resource_templates()}
        if method == "resources/read":
            return self._dispatch_resource_read(params)
        if method == "prompts/list":
            return {"prompts": self.list_prompts()}
        if method == "prompts/get":
            return self._dispatch_prompt_get(params)
        if method == "logging/setLevel":
            level = params.get("level")
            if not isinstance(level, str) or level.strip().lower() not in _VALID_LOG_LEVELS:
                raise MCPError(ERR_INVALID_PARAMS, f"Unsupported logging level: {level!r}")
            self._log_level = level.strip().lower()
            return {}
        raise MCPError(ERR_METHOD_NOT_FOUND, f"Method not found: {method}")

    def _handle_initialize(self, params: Dict[str, Any]) -> Dict[str, Any]:
        raw_ver = params.get("protocolVersion")
        if raw_ver is not None and not isinstance(raw_ver, str):
            raise MCPError(ERR_INVALID_PARAMS, "protocolVersion must be a string")
        requested = (raw_ver or "").strip()
        if requested in SUPPORTED_PROTOCOL_VERSIONS:
            negotiated = requested
        else:
            negotiated = DEFAULT_PROTOCOL_VERSION
        result: Dict[str, Any] = {
            "protocolVersion": negotiated,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
                "prompts": {"listChanged": False},
                "logging": {},
            },
            "serverInfo": {
                "name": self.name,
                "version": self.version,
            },
        }
        if self.instructions:
            result["instructions"] = self.instructions
        return result

    def _dispatch_tool_call(self, params: Dict[str, Any]) -> Dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise MCPError(ERR_INVALID_PARAMS, "Tool 'name' must be a non-empty string")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise MCPError(ERR_INVALID_PARAMS, "Tool 'arguments' must be a JSON object")

        with self._lock:
            tool = self._tools.get(name)
        if tool is None:
            raise MCPError(ERR_INVALID_PARAMS, f"Unknown tool: {name}")

        # Validate required arguments (allow explicit JSON null when the property
        # schema omits "type" or permits "null", e.g. set_plugin_data(value=None)).
        required = tool.input_schema.get("required") or []
        props = tool.input_schema.get("properties") or {}
        missing = []
        for key in required:
            if key not in arguments:
                missing.append(key)
            elif arguments[key] is None:
                prop_type = props.get(key, {}).get("type") if isinstance(props.get(key), dict) else None
                if prop_type is not None and prop_type != "null" and not (isinstance(prop_type, list) and "null" in prop_type):
                    missing.append(key)
        if missing:
            err_payload = {
                "ok": False,
                "error": f"Missing required argument(s): {', '.join(missing)}",
                "code": "missing_arguments",
                "missing": missing,
            }
            return {
                "content": [{"type": "text", "text": dumps_json(err_payload, indent=2)}],
                "isError": True,
            }

        # Strict JSON Schema validation for every provided property.
        try:
            for key, val in arguments.items():
                if key in props:
                    _validate_schema_value(key, val, props[key])
            outcome = tool.handler(dict(arguments))
        except ToolExecutionError as exc:
            return {
                "content": [{"type": "text", "text": dumps_json(exc.to_payload(), indent=2)}],
                "isError": True,
            }
        except ValueError as exc:
            payload = {"ok": False, "error": str(exc), "code": "invalid_argument"}
            return {
                "content": [{"type": "text", "text": dumps_json(payload, indent=2)}],
                "isError": True,
            }
        except Exception as exc:
            payload = {
                "ok": False,
                "error": str(exc) or type(exc).__name__,
                "code": type(exc).__name__,
            }
            return {
                "content": [{"type": "text", "text": dumps_json(payload, indent=2)}],
                "isError": True,
            }

        text = outcome if isinstance(outcome, str) else dumps_json(outcome, indent=2)
        return {
            "content": [{"type": "text", "text": text}],
            "isError": False,
        }

    def _dispatch_resource_read(self, params: Dict[str, Any]) -> Dict[str, Any]:
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri.strip():
            raise MCPError(ERR_INVALID_PARAMS, "Resource 'uri' is required")
        uri = uri.strip()

        with self._lock:
            static = self._resources.get(uri)
            templates = list(self._resource_templates)

        if static is not None:
            try:
                data = static.handler()
            except ToolExecutionError as exc:
                raise MCPError(ERR_RESOURCE_NOT_FOUND, exc.message) from exc
            mime_type = static.mime_type
        else:
            matched = None
            match_groups: Dict[str, str] = {}
            for tpl in templates:
                m = tpl.pattern.match(uri)
                if m is not None:
                    matched = tpl
                    match_groups = {k: unquote(v) for k, v in m.groupdict().items()}
                    break
            if matched is None:
                raise MCPError(ERR_RESOURCE_NOT_FOUND, f"Resource not found: {uri}")
            try:
                data = matched.handler(match_groups)
            except ToolExecutionError as exc:
                raise MCPError(ERR_RESOURCE_NOT_FOUND, exc.message) from exc
            mime_type = matched.mime_type

        text = data if isinstance(data, str) else dumps_json(data, indent=2)
        return {
            "contents": [{
                "uri": uri,
                "mimeType": mime_type,
                "text": text,
            }]
        }

    def _dispatch_prompt_get(self, params: Dict[str, Any]) -> Dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise MCPError(ERR_INVALID_PARAMS, "Prompt 'name' is required")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise MCPError(ERR_INVALID_PARAMS, "Prompt 'arguments' must be an object")
        with self._lock:
            prompt = self._prompts.get(name)
        if prompt is None:
            raise MCPError(ERR_INVALID_PARAMS, f"Unknown prompt: {name}")

        # Validate declared required prompt arguments.
        missing = []
        for arg_spec in prompt.arguments:
            arg_name = arg_spec.get("name")
            if arg_spec.get("required") and arg_name:
                val = arguments.get(arg_name)
                if val is None or (isinstance(val, str) and not val.strip()):
                    missing.append(arg_name)
        if missing:
            raise MCPError(ERR_INVALID_PARAMS, f"Missing required prompt argument(s): {', '.join(missing)}")
        for k, v in arguments.items():
            if v is not None and not isinstance(v, (str, int, float, bool)):
                raise MCPError(ERR_INVALID_PARAMS, f"Prompt argument '{k}' must be a scalar value")
        return prompt.handler(dict(arguments))

    @staticmethod
    def _error_response(req_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
        err: Dict[str, Any] = {"code": int(code), "message": str(message)}
        if data is not None:
            err["data"] = sanitize_json_value(data)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": err,
        }


class _FramingError(Exception):
    """Malformed Content-Length framing error (emits -32700 without exiting)."""


class StdioTransport:
    """Newline-delimited JSON-RPC stdio transport (plus byte-exact Content-Length).

    While serving, ``sys.stdout`` is redirected to ``sys.stderr`` so stray
    ``print()`` calls from plugins or libraries never corrupt the JSON-RPC
    wire stream.
    """

    def __init__(self, server: MCPServer, stdin: Any = None, stdout: Any = None):
        self.server = server
        self._stdin = stdin
        self._stdout = stdout
        self._write_lock = threading.Lock()
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    @staticmethod
    def _ensure_utf8_writer(stream: Any) -> Any:
        if stream is None:
            return None
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
                return stream
            except Exception:
                pass
        buf = getattr(stream, "buffer", None)
        if buf is not None:
            return io.TextIOWrapper(buf, encoding="utf-8", errors="replace",
                                    newline="\n", line_buffering=True)
        return stream

    @staticmethod
    def _binary_reader(stream: Any) -> Any:
        """Return a binary reader for byte-exact Content-Length framing."""
        if stream is None:
            return None
        buf = getattr(stream, "buffer", None)
        if buf is not None:
            return buf
        if isinstance(stream, (io.RawIOBase, io.BufferedIOBase)):
            return stream
        # Text stream (e.g. io.StringIO in unit tests): encode to UTF-8 bytes.
        return io.BytesIO(stream.read().encode("utf-8"))

    def _write_line(self, out: Any, line: str) -> None:
        with self._write_lock:
            if isinstance(out, (io.RawIOBase, io.BufferedIOBase)):
                out.write((line + "\n").encode("utf-8"))
            else:
                out.write(line + "\n")
            out.flush()

    @staticmethod
    def _is_header_line(raw_line: bytes) -> bool:
        stripped = raw_line.strip()
        if not stripped or stripped.startswith((b"{", b"[")):
            return False
        lower = stripped.lower()
        return lower.startswith((b"content-length:", b"content-type:"))

    def _read_message_bytes(self, bin_in: Any) -> Optional[str]:
        while not self._stop.is_set():
            line = bin_in.readline()
            if not line:
                return None  # EOF
            stripped = line.strip()
            if not stripped:
                continue
            if self._is_header_line(line):
                headers: Dict[str, str] = {}
                cur = line
                while cur and cur.strip():
                    try:
                        decoded = cur.decode("ascii")
                    except UnicodeDecodeError as exc:
                        raise _FramingError("Non-ASCII framing header") from exc
                    if ":" not in decoded:
                        raise _FramingError(f"Malformed header: {decoded.strip()!r}")
                    k, v = decoded.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
                    cur = bin_in.readline()
                raw_len = headers.get("content-length")
                if raw_len is None or not raw_len.isascii() or not raw_len.isdigit():
                    raise _FramingError(f"Invalid Content-Length: {raw_len!r}")
                length = int(raw_len)
                if length <= 0 or length > MAX_STDIO_MESSAGE_BYTES:
                    raise _FramingError(f"Content-Length out of range: {length}")
                body = bytearray()
                while len(body) < length:
                    chunk = bin_in.read(length - len(body))
                    if not chunk:
                        break
                    body.extend(chunk)
                if len(body) != length:
                    return None  # truncated stream at EOF
                try:
                    return body.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise _FramingError(f"Invalid UTF-8 body: {exc}") from exc
            try:
                return stripped.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise _FramingError(f"Invalid UTF-8 line: {exc}") from exc
        return None

    def run(self) -> int:
        raw_in = self._stdin if self._stdin is not None else sys.stdin
        raw_out = self._stdout if self._stdout is not None else sys.stdout
        if raw_in is None or raw_out is None:
            return 1
        bin_in = self._binary_reader(raw_in)
        out = self._ensure_utf8_writer(raw_out)
        if bin_in is None or out is None:
            return 1

        saved_stdout = sys.stdout
        redirect_stdout = self._stdout is None and sys.stderr is not None
        if redirect_stdout:
            sys.stdout = sys.stderr
        try:
            while not self._stop.is_set():
                try:
                    raw_msg = self._read_message_bytes(bin_in)
                except _FramingError as exc:
                    err = MCPServer._error_response(None, ERR_PARSE, f"Parse error: {exc}")
                    self._write_line(out, dumps_json(err))
                    continue
                if raw_msg is None:
                    break
                reply = self.server.handle_json(raw_msg)
                if reply is not None:
                    self._write_line(out, reply)
        except KeyboardInterrupt:
            pass
        finally:
            if redirect_stdout:
                sys.stdout = saved_stdout
        return 0
