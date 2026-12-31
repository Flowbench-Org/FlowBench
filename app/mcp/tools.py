"""Tool, resource and prompt registration for the FlowBench MCP server."""
from __future__ import annotations

from typing import Any, Optional

from app.mcp.controller import APP_VERSION, FlowBenchController, HIGH_RATE
from app.mcp.protocol import MCPServer

SERVER_INSTRUCTIONS = (
    "FlowBench is a legally-authorized network stress testing and performance monitoring tool. "
    "Legal compliance rules are strictly enforced: "
    "(1) The legal disclaimer must be accepted via `accept_disclaimer(confirmed=true)` before running "
    "local, collaborative, or server-agent stress tests; "
    "(2) Every target host must be explicitly authorized via `authorize_target` before testing; "
    f"(3) Combined or per-target rates above {HIGH_RATE} QPS require `confirm_high_rate=true`; "
    "(4) All operations are persisted to the FlowBench audit log. "
    "Only test targets you own or have written authorization to test."
)


def build_mcp_server(controller: Optional[FlowBenchController] = None,
                     gui_bridge: Any = None) -> tuple[MCPServer, FlowBenchController]:
    """Create a fully populated FlowBench MCPServer and its controller."""
    ctrl = controller if controller is not None else FlowBenchController(gui_bridge=gui_bridge)
    server = MCPServer(name="flowbench", version=APP_VERSION, instructions=SERVER_INSTRUCTIONS)
    _register_tools(server, ctrl)
    _register_resources(server, ctrl)
    _register_prompts(server, ctrl)
    return server, ctrl


def _register_tools(server: MCPServer, c: FlowBenchController) -> None:
    # ------------------------------------------------------------------
    # 1. Compliance & Target Authorization
    # ------------------------------------------------------------------
    server.register_tool(
        "get_compliance_status",
        "Get FlowBench version, runtime mode (headless or GUI-embedded), legal disclaimer status, "
        "authorized target count, high-rate threshold, and native engine availability.",
        {"type": "object", "properties": {}},
        lambda _a: c.get_compliance_status(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "accept_disclaimer",
        "Record acceptance of FlowBench's legal disclaimer (only test targets you own or have written authorization for).",
        {
            "type": "object",
            "properties": {
                "confirmed": {"type": "boolean", "description": "Must be true to accept the legal disclaimer."},
            },
            "required": ["confirmed"],
        },
        lambda a: c.accept_disclaimer(confirmed=a["confirmed"]),
        idempotent=True,
    )
    server.register_tool(
        "list_authorized_targets",
        "List all currently authorized stress-test targets with notes, timestamps, and private/local classification.",
        {"type": "object", "properties": {}},
        lambda _a: c.list_authorized_targets(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "check_target_authorization",
        "Normalize a URL/host/IP and check whether it is valid, authorized, private/local, and what URL it resolves to.",
        {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Target URL, hostname, or IPv4/IPv6 address."},
                "protocol": {"type": "string", "default": "HTTP", "description": "Protocol (HTTP, HTTPS, TCP, UDP, ICMP, or plugin protocol)."},
                "port": {"type": "integer", "minimum": 1, "maximum": 65535, "description": "Optional port number."},
            },
            "required": ["target"],
        },
        lambda a: c.check_target_authorization(a["target"], protocol=a.get("protocol", "HTTP"), port=a.get("port")),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "authorize_target",
        "Add a target host/IP/URL to FlowBench's authorized target list (recorded in the audit log). "
        "Only authorize targets with explicit ownership or written authorization.",
        {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Target URL, hostname, or IPv4/IPv6 address."},
                "note": {"type": "string", "default": "", "description": "Authorization note / ticket / scope reference."},
            },
            "required": ["target"],
        },
        lambda a: c.authorize_target(a["target"], note=a.get("note", "")),
        idempotent=True,
    )
    server.register_tool(
        "revoke_authorized_target",
        "Remove a host from FlowBench's authorized target list.",
        {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Target host/IP/URL to remove from the authorized list."},
            },
            "required": ["target"],
        },
        lambda a: c.revoke_authorized_target(a["target"]),
        destructive=True, idempotent=True,
    )
    server.register_tool(
        "clear_authorized_targets",
        "Clear ALL saved target authorizations on this machine. Requires confirm=true.",
        {
            "type": "object",
            "properties": {
                "confirm": {"type": "boolean", "description": "Must be true to clear all authorizations."},
            },
            "required": ["confirm"],
        },
        lambda a: c.clear_authorized_targets(confirm=a.get("confirm", False)),
        destructive=True,
    )

    # ------------------------------------------------------------------
    # 2. Local Stress Testing & Configurations
    # ------------------------------------------------------------------
    server.register_tool(
        "get_engine_info",
        "Inspect load-engine configuration (auto/rust/python), whether the native Rust binary was found, "
        "and all available built-in and plugin protocols.",
        {"type": "object", "properties": {}},
        lambda _a: c.get_engine_info(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "start_stress_test",
        "Start a local single-target or multi-target stress test (HTTP, HTTPS, TCP, UDP, ICMP, or any loaded plugin protocol). "
        "Every target must already be authorized via authorize_target. Set wait=true to wait for completion and return the full report.",
        {
            "type": "object",
            "properties": {
                "targets": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "description": "List of target URLs, hostnames, or IP addresses.",
                },
                "protocol": {"type": "string", "default": "HTTP", "description": "HTTP, HTTPS, TCP, UDP, ICMP, or a loaded plugin protocol name."},
                "port": {"type": "integer", "minimum": 1, "maximum": 65535, "description": "Target port (defaults to 80 for HTTP, 443 for HTTPS)."},
                "threads": {"type": "integer", "minimum": 1, "maximum": 1024, "description": "Concurrency threads per target."},
                "rate": {"type": "number", "exclusiveMinimum": 0, "maximum": 100000, "description": "Token-bucket rate limit in QPS per target."},
                "duration": {"type": "number", "exclusiveMinimum": 0, "maximum": 2592000, "description": "Duration in seconds."},
                "packet_size": {"type": "integer", "minimum": 1, "maximum": 1048576, "description": "Payload size in bytes (TCP/UDP/plugin protocols)."},
                "timeout": {"type": "integer", "minimum": 50, "maximum": 60000, "description": "Per-request timeout in milliseconds."},
                "headers": {"type": "object", "additionalProperties": {"type": "string"}, "description": "Optional HTTP/HTTPS request headers."},
                "engine": {"type": "string", "enum": ["auto", "rust", "python"], "description": "Optional engine override (defaults to settings.engine)."},
                "confirm_high_rate": {"type": "boolean", "default": False, "description": f"Required to be true when rate > {HIGH_RATE} QPS."},
                "wait": {"type": "boolean", "default": False, "description": "If true, wait for test completion and return the final report."},
                "wait_timeout": {"type": "number", "exclusiveMinimum": 0, "description": "Optional maximum wait time in seconds when wait=true."},
            },
            "required": ["targets"],
        },
        lambda a: c.start_stress_test(
            targets=a["targets"],
            protocol=a.get("protocol", "HTTP"),
            port=a.get("port"),
            threads=a.get("threads"),
            rate=a.get("rate"),
            duration=a.get("duration"),
            packet_size=a.get("packet_size"),
            timeout=a.get("timeout"),
            headers=a.get("headers"),
            engine=a.get("engine"),
            confirm_high_rate=a.get("confirm_high_rate", False),
            wait=a.get("wait", False),
            wait_timeout=a.get("wait_timeout"),
        ),
        open_world=True,
    )
    server.register_tool(
        "get_stress_status",
        "Get current local stress test state: running flag, run_id, active configs, live QPS/latency/success/fail/traffic snapshot, and latest report.",
        {"type": "object", "properties": {}},
        lambda _a: c.get_stress_status(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "stop_stress_test",
        "Stop the currently running local stress test and return its final summary report.",
        {
            "type": "object",
            "properties": {
                "wait_timeout": {"type": "number", "default": 5.0, "description": "Seconds to wait for workers to exit cleanly."},
            },
        },
        lambda a: c.stop_stress_test(wait_timeout=float(a.get("wait_timeout", 5.0))),
        idempotent=True,
    )
    server.register_tool(
        "get_stress_report",
        "Get the latest completed local stress test report (P50/P90/P99 latency, QPS, total sent traffic, error breakdown) or fetch by run_id.",
        {
            "type": "object",
            "properties": {
                "run_id": {"type": "string", "description": "Optional run_id from this session's history."},
                "include_history": {"type": "boolean", "default": False, "description": "Include all historical reports from this session."},
            },
        },
        lambda a: c.get_stress_report(run_id=a.get("run_id"), include_history=bool(a.get("include_history", False))),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "export_stress_report",
        "Export the latest (or specified run_id) stress test report to disk as JSON, CSV, or using a loaded plugin exporter.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Destination file path."},
                "format": {"type": "string", "enum": ["json", "csv"], "default": "json", "description": "Built-in export format."},
                "run_id": {"type": "string", "description": "Optional run_id to export (defaults to latest)."},
                "plugin_exporter_name": {"type": "string", "description": "Optional registered plugin exporter display label (overrides format)."},
            },
            "required": ["path"],
        },
        lambda a: c.export_stress_report(
            path=a["path"],
            format=a.get("format", "json"),
            run_id=a.get("run_id"),
            plugin_exporter_name=a.get("plugin_exporter_name"),
        ),
    )
    server.register_tool(
        "get_stress_config",
        "Read the persisted FlowBench stress-test form configuration and its computed test plan preview (target authorization & totals).",
        {"type": "object", "properties": {}},
        lambda _a: c.get_stress_config(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "save_stress_config",
        "Save/update FlowBench's persisted stress-test form configuration (also syncs to the Stress Test GUI page if attached).",
        {
            "type": "object",
            "properties": {
                "targets": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "protocol": {"type": "string", "default": "HTTP"},
                "port": {"type": "integer", "minimum": 1, "maximum": 65535, "default": 80},
                "threads": {"type": "integer", "minimum": 1, "maximum": 1024},
                "rate": {"type": "integer", "minimum": 1, "maximum": 100000},
                "duration_value": {"type": "integer", "minimum": 1},
                "duration_unit": {"type": "string", "enum": ["sec", "min", "hour", "day"], "default": "sec"},
                "headers": {"type": "object", "additionalProperties": {"type": "string"}},
            },
            "required": ["targets"],
        },
        lambda a: c.save_stress_config(
            targets=a["targets"],
            protocol=a.get("protocol", "HTTP"),
            port=a.get("port", 80),
            threads=a.get("threads"),
            rate=a.get("rate"),
            duration_value=a.get("duration_value"),
            duration_unit=a.get("duration_unit", "sec"),
            headers=a.get("headers"),
        ),
        idempotent=True,
    )
    server.register_tool(
        "export_stress_config",
        "Export a FlowBench stress-test configuration JSON file (uses saved form if config is omitted).",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Destination .json path."},
                "config": {"type": "object", "description": "Optional explicit config object with targets/protocol/port/threads/rate/duration_value/duration_unit/headers."},
            },
            "required": ["path"],
        },
        lambda a: c.export_stress_config(path=a["path"], config=a.get("config")),
    )
    server.register_tool(
        "import_stress_config",
        "Import and validate a FlowBench JSON stress-test configuration file, optionally applying it to the saved stress form.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path to a FlowBench JSON stress config file."},
                "apply_to_saved_form": {"type": "boolean", "default": True},
            },
            "required": ["path"],
        },
        lambda a: c.import_stress_config(path=a["path"], apply_to_saved_form=bool(a.get("apply_to_saved_form", True))),
    )

    # ------------------------------------------------------------------
    # 3. Real-Time System Monitoring (Local & Remote Server Nodes)
    # ------------------------------------------------------------------
    server.register_tool(
        "get_system_metrics",
        "Get real-time local PC system metrics (CPU %, memory %, used/total GB, download/upload KB/s, TCP connections, process count) and sampled history.",
        {
            "type": "object",
            "properties": {
                "window_points": {"type": "integer", "minimum": 1, "maximum": 900, "default": 60, "description": "Number of 1-second history samples to return."},
                "include_history": {"type": "boolean", "default": True},
            },
        },
        lambda a: c.get_system_metrics(
            window_points=int(a.get("window_points", 60)),
            include_history=bool(a.get("include_history", True)),
        ),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "get_remote_metrics",
        "Get system metrics and sampled history reported by server agents over the Hub or MQTT relay control channel.",
        {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Specific server agent ID (omit to get a summary of all agents)."},
                "window_points": {"type": "integer", "minimum": 1, "maximum": 900, "default": 60},
                "refresh": {"type": "boolean", "default": True, "description": "Poll the control channel before reading cached history."},
                "hub_url": {"type": "string", "description": "Optional override control URL."},
                "controller_token": {"type": "string", "description": "Optional override controller token."},
                "ca_file": {"type": "string", "description": "Optional override CA PEM file."},
            },
        },
        lambda a: c.get_remote_metrics(
            agent_id=a.get("agent_id"),
            window_points=int(a.get("window_points", 60)),
            refresh=bool(a.get("refresh", True)),
            hub_url=a.get("hub_url"),
            controller_token=a.get("controller_token"),
            ca_file=a.get("ca_file"),
        ),
        read_only=True, open_world=True,
    )
    server.register_tool(
        "clear_monitor_history",
        "Clear cached monitoring sample history for the local PC (omit agent_id) or for a specific server agent.",
        {
            "type": "object",
            "properties": {
                "agent_id": {"type": "string", "description": "Optional server agent ID; omit to clear local PC monitor history."},
            },
        },
        lambda a: c.clear_monitor_history(agent_id=a.get("agent_id")),
        idempotent=True,
    )
    server.register_tool(
        "export_monitor_csv",
        "Export local PC or server agent monitoring sample history to a CSV file.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Destination .csv file path."},
                "agent_id": {"type": "string", "description": "Optional server agent ID; omit for local PC."},
                "window_points": {"type": "integer", "minimum": 1, "maximum": 900, "default": 900},
            },
            "required": ["path"],
        },
        lambda a: c.export_monitor_csv(
            path=a["path"], agent_id=a.get("agent_id"),
            window_points=int(a.get("window_points", 900)),
        ),
    )

    # ------------------------------------------------------------------
    # 4. Distributed Collaborative Testing (Host & Node)
    # ------------------------------------------------------------------
    server.register_tool(
        "collab_host_start",
        "Start a collaborative testing host session and generate a 5-minute invite code (TCP direct LAN or public MQTT relay WAN).",
        {
            "type": "object",
            "properties": {
                "max_nodes": {"type": "integer", "minimum": 1, "maximum": 64, "default": 8},
                "use_relay": {"type": "boolean", "default": False, "description": "True for public MQTT relay (WAN), False for LAN TCP direct."},
                "port": {"type": "integer", "minimum": 0, "maximum": 65535, "default": 50505, "description": "TCP listen port in direct mode (0 picks an ephemeral port)."},
            },
        },
        lambda a: c.collab_host_start(
            max_nodes=int(a.get("max_nodes", 8)),
            use_relay=bool(a.get("use_relay", False)),
            port=int(a.get("port", 50505)),
        ),
        open_world=True,
    )
    server.register_tool(
        "collab_host_status",
        "Get collaborative host session status, invite code, remaining TTL, connected nodes, and aggregated stats.",
        {"type": "object", "properties": {}},
        lambda _a: c.collab_host_status(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "collab_host_broadcast_start",
        "Broadcast a stress-test start command to all connected collaborative nodes (target must be authorized).",
        {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Authorized target URL/host/IP."},
                "protocol": {"type": "string", "default": "HTTP"},
                "port": {"type": "integer", "minimum": 1, "maximum": 65535},
                "threads": {"type": "integer", "minimum": 1, "maximum": 1024},
                "rate": {"type": "number", "exclusiveMinimum": 0, "maximum": 100000},
                "duration": {"type": "number", "exclusiveMinimum": 0, "maximum": 2592000},
                "packet_size": {"type": "integer", "minimum": 1, "maximum": 1048576},
                "timeout": {"type": "integer", "minimum": 50, "maximum": 60000},
                "headers": {"type": "object", "additionalProperties": {"type": "string"}},
                "confirm_high_rate": {"type": "boolean", "default": False},
            },
            "required": ["target"],
        },
        lambda a: c.collab_host_broadcast_start(
            target=a["target"],
            protocol=a.get("protocol", "HTTP"),
            port=a.get("port"),
            threads=a.get("threads"),
            rate=a.get("rate"),
            duration=a.get("duration"),
            packet_size=a.get("packet_size"),
            timeout=a.get("timeout"),
            headers=a.get("headers"),
            confirm_high_rate=a.get("confirm_high_rate", False),
        ),
        open_world=True,
    )
    server.register_tool(
        "collab_host_broadcast_stop",
        "Broadcast a stop command to all connected collaborative nodes.",
        {"type": "object", "properties": {}},
        lambda _a: c.collab_host_broadcast_stop(),
        idempotent=True,
    )
    server.register_tool(
        "collab_host_stop",
        "Shut down the active collaborative host room and disconnect all nodes.",
        {"type": "object", "properties": {}},
        lambda _a: c.collab_host_stop(),
        idempotent=True,
    )
    server.register_tool(
        "collab_node_join",
        "Join an existing collaborative testing session as a worker node (TCP direct or MQTT relay).",
        {
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "Host invite code."},
                "name": {"type": "string", "default": "", "description": "Display name for this node."},
                "use_relay": {"type": "boolean", "default": False, "description": "True for public MQTT relay, False for direct TCP."},
                "host": {"type": "string", "default": "", "description": "Host address (IP or host:port) required for direct TCP mode."},
                "auto_execute": {"type": "boolean", "default": True, "description": "Automatically run host start/stop commands on authorized targets."},
            },
            "required": ["code"],
        },
        lambda a: c.collab_node_join(
            code=a["code"],
            name=a.get("name", ""),
            use_relay=bool(a.get("use_relay", False)),
            host=a.get("host", ""),
            auto_execute=bool(a.get("auto_execute", True)),
        ),
        open_world=True,
    )
    server.register_tool(
        "collab_node_status",
        "Get collaborative worker node connection status and last command received from the host.",
        {"type": "object", "properties": {}},
        lambda _a: c.collab_node_status(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "collab_node_leave",
        "Leave the current collaborative testing session.",
        {"type": "object", "properties": {}},
        lambda _a: c.collab_node_leave(),
        idempotent=True,
    )

    # ------------------------------------------------------------------
    # 5. Server Agents, Hub Control & Node Bundles
    # ------------------------------------------------------------------
    server.register_tool(
        "get_agent_connection",
        "Get saved server-agent control channel configuration (Hub URL or MQTT relay URL, CA file, whether token is configured).",
        {
            "type": "object",
            "properties": {
                "include_token": {"type": "boolean", "default": False, "description": "Set true only if the raw controller token is explicitly needed."},
            },
        },
        lambda a: c.get_agent_connection(include_token=bool(a.get("include_token", False))),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "configure_agent_connection",
        "Configure and persist the server-agent control channel (HTTPS Hub URL or mqtt(s):// relay URL, controller token, optional CA file).",
        {
            "type": "object",
            "properties": {
                "hub_url": {"type": "string", "description": "Control Hub URL (https://...) or MQTT relay URL (mqtt://broker:8000/<relay_id>)."},
                "controller_token": {"type": "string", "description": "Controller token (at least 16 characters when hub_url is non-empty)."},
                "ca_file": {"type": "string", "default": "", "description": "Optional path to self-signed Hub CA .pem certificate."},
            },
            "required": ["hub_url", "controller_token"],
        },
        lambda a: c.configure_agent_connection(
            hub_url=a["hub_url"],
            controller_token=a["controller_token"],
            ca_file=a.get("ca_file", ""),
        ),
        idempotent=True,
    )
    server.register_tool(
        "list_server_agents",
        "List server agents from the configured Hub or MQTT relay, with optional keyword search, reported limits, online status, and last event.",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": "", "description": "Whitespace-separated search terms (matches name, ID, hostname, platform, online/offline, state)."},
                "include_removed": {"type": "boolean", "default": False, "description": "Include agents hidden via local remove list."},
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
                "ca_file": {"type": "string"},
            },
        },
        lambda a: c.list_server_agents(
            query=a.get("query", ""),
            include_removed=bool(a.get("include_removed", False)),
            hub_url=a.get("hub_url"),
            controller_token=a.get("controller_token"),
            ca_file=a.get("ca_file"),
        ),
        read_only=True, open_world=True,
    )
    server.register_tool(
        "check_agent_job_limits",
        "Pre-check a stress job configuration against each server agent's reported limits (rate, duration, threads, packet_size, protocols) and preview fitted configs.",
        {
            "type": "object",
            "properties": {
                "agent_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "target": {"type": "string"},
                "protocol": {"type": "string", "default": "HTTP"},
                "port": {"type": "integer", "minimum": 1, "maximum": 65535},
                "threads": {"type": "integer", "minimum": 1, "maximum": 1024},
                "rate": {"type": "number", "exclusiveMinimum": 0, "maximum": 100000},
                "duration": {"type": "number", "exclusiveMinimum": 0, "maximum": 2592000},
                "packet_size": {"type": "integer", "minimum": 1, "maximum": 1048576},
                "timeout": {"type": "integer", "minimum": 50, "maximum": 60000},
                "headers": {"type": "object", "additionalProperties": {"type": "string"}},
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
                "ca_file": {"type": "string"},
            },
            "required": ["agent_ids", "target"],
        },
        lambda a: c.check_agent_job_limits(
            agent_ids=a["agent_ids"],
            target=a["target"],
            protocol=a.get("protocol", "HTTP"),
            port=a.get("port"),
            threads=a.get("threads"),
            rate=a.get("rate"),
            duration=a.get("duration"),
            packet_size=a.get("packet_size"),
            timeout=a.get("timeout"),
            headers=a.get("headers"),
            hub_url=a.get("hub_url"),
            controller_token=a.get("controller_token"),
            ca_file=a.get("ca_file"),
        ),
        read_only=True, open_world=True,
    )
    server.register_tool(
        "start_server_agent_job",
        "Dispatch an authorized stress job to one or more remote server agents (optionally syncing target allow-lists and clamping to each agent's limits).",
        {
            "type": "object",
            "properties": {
                "agent_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "target": {"type": "string", "description": "Authorized target URL/host/IP."},
                "protocol": {"type": "string", "default": "HTTP"},
                "port": {"type": "integer", "minimum": 1, "maximum": 65535},
                "threads": {"type": "integer", "minimum": 1, "maximum": 1024},
                "rate": {"type": "number", "exclusiveMinimum": 0, "maximum": 100000},
                "duration": {"type": "number", "exclusiveMinimum": 0, "maximum": 2592000},
                "packet_size": {"type": "integer", "minimum": 1, "maximum": 1048576},
                "timeout": {"type": "integer", "minimum": 50, "maximum": 60000},
                "headers": {"type": "object", "additionalProperties": {"type": "string"}},
                "fit_to_limits": {"type": "boolean", "default": True, "description": "Automatically clamp job parameters to each agent's reported limits."},
                "sync_targets": {"type": "boolean", "default": True, "description": "Send sync_targets before start so the agent allow-list includes the target."},
                "confirm_high_rate": {"type": "boolean", "default": False},
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
                "ca_file": {"type": "string"},
            },
            "required": ["agent_ids", "target"],
        },
        lambda a: c.start_server_agent_job(
            agent_ids=a["agent_ids"],
            target=a["target"],
            protocol=a.get("protocol", "HTTP"),
            port=a.get("port"),
            threads=a.get("threads"),
            rate=a.get("rate"),
            duration=a.get("duration"),
            packet_size=a.get("packet_size"),
            timeout=a.get("timeout"),
            headers=a.get("headers"),
            fit_to_limits=a.get("fit_to_limits", True),
            sync_targets=a.get("sync_targets", True),
            confirm_high_rate=a.get("confirm_high_rate", False),
            hub_url=a.get("hub_url"),
            controller_token=a.get("controller_token"),
            ca_file=a.get("ca_file"),
        ),
        open_world=True,
    )
    server.register_tool(
        "stop_server_agent_job",
        "Send a stop command to one or more remote server agents.",
        {
            "type": "object",
            "properties": {
                "agent_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
                "ca_file": {"type": "string"},
            },
            "required": ["agent_ids"],
        },
        lambda a: c.stop_server_agent_job(
            agent_ids=a["agent_ids"],
            hub_url=a.get("hub_url"),
            controller_token=a.get("controller_token"),
            ca_file=a.get("ca_file"),
        ),
        idempotent=True, open_world=True,
    )
    server.register_tool(
        "sync_server_agent_targets",
        "Synchronize locally authorized targets to specified server agents' allow-lists.",
        {
            "type": "object",
            "properties": {
                "agent_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "targets": {"type": "array", "items": {"type": "string"}, "description": "Optional subset of authorized targets (defaults to all locally authorized hosts)."},
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
                "ca_file": {"type": "string"},
            },
            "required": ["agent_ids"],
        },
        lambda a: c.sync_server_agent_targets(
            agent_ids=a["agent_ids"],
            targets=a.get("targets"),
            hub_url=a.get("hub_url"),
            controller_token=a.get("controller_token"),
            ca_file=a.get("ca_file"),
        ),
        idempotent=True, open_world=True,
    )
    server.register_tool(
        "remove_server_agents_from_list",
        "Remove server agents from this computer's local server & Monitor lists (does not stop the remote agent or running jobs).",
        {
            "type": "object",
            "properties": {
                "agent_ids": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
            },
            "required": ["agent_ids"],
        },
        lambda a: c.remove_server_agents_from_list(
            agent_ids=a["agent_ids"], hub_url=a.get("hub_url"), controller_token=a.get("controller_token"),
        ),
        idempotent=True,
    )
    server.register_tool(
        "list_removed_server_agents",
        "List server agents that were previously removed from this computer's local list for the current control channel.",
        {
            "type": "object",
            "properties": {
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
            },
        },
        lambda a: c.list_removed_server_agents(hub_url=a.get("hub_url"), controller_token=a.get("controller_token")),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "restore_server_agents",
        "Restore previously removed server agents back into this computer's local server & Monitor lists.",
        {
            "type": "object",
            "properties": {
                "agent_ids": {"type": "array", "items": {"type": "string"}, "description": "Specific IDs to restore (omit to restore all)."},
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
            },
        },
        lambda a: c.restore_server_agents(
            agent_ids=a.get("agent_ids"), hub_url=a.get("hub_url"), controller_token=a.get("controller_token"),
        ),
        idempotent=True,
    )
    server.register_tool(
        "provision_server_agent",
        "Provision a new persistent server-agent credential on an existing HTTP/HTTPS FlowBench Hub.",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Display name for the new server node."},
                "agent_id": {"type": "string", "default": "", "description": "Optional custom agent_id (auto-generated if omitted)."},
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
                "ca_file": {"type": "string"},
            },
            "required": ["name"],
        },
        lambda a: c.provision_server_agent(
            name=a["name"],
            agent_id=a.get("agent_id", ""),
            hub_url=a.get("hub_url"),
            controller_token=a.get("controller_token"),
            ca_file=a.get("ca_file"),
        ),
        open_world=True,
    )
    server.register_tool(
        "generate_server_node_bundle",
        "Generate a deployable server-node ZIP package for 'relay' (public MQTT relay), 'existing_hub', or 'all_in_one' (self-hosted HTTPS Hub + Agent + self-signed cert).",
        {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Server node name (e.g. server-hk-01)."},
                "output_path": {"type": "string", "description": "Destination .zip path."},
                "mode": {"type": "string", "enum": ["relay", "existing_hub", "all_in_one"], "default": "relay"},
                "server_address": {"type": "string", "default": "", "description": "Public IP or domain (optionally with :port), required for all_in_one mode."},
                "max_rate": {"type": "number", "default": 100, "exclusiveMinimum": 0},
                "max_duration": {"type": "integer", "default": 300, "minimum": 1},
                "max_threads": {"type": "integer", "default": 32, "minimum": 1},
                "max_packet_size": {"type": "integer", "default": 65536, "minimum": 1},
                "save_connection": {"type": "boolean", "default": True, "description": "Persist the generated Hub/relay connection info to FlowBench settings."},
                "hub_url": {"type": "string"},
                "controller_token": {"type": "string"},
                "ca_file": {"type": "string"},
            },
            "required": ["name", "output_path"],
        },
        lambda a: c.generate_server_node_bundle(
            name=a["name"],
            output_path=a["output_path"],
            mode=a.get("mode", "relay"),
            server_address=a.get("server_address", ""),
            max_rate=a.get("max_rate", 100),
            max_duration=a.get("max_duration", 300),
            max_threads=a.get("max_threads", 32),
            max_packet_size=a.get("max_packet_size", 65536),
            save_connection=bool(a.get("save_connection", True)),
            hub_url=a.get("hub_url"),
            controller_token=a.get("controller_token"),
            ca_file=a.get("ca_file"),
        ),
    )
    server.register_tool(
        "start_local_hub",
        "Start an in-process FlowBench Agent Control Hub HTTP server (for orchestrating local/LAN server agents).",
        {
            "type": "object",
            "properties": {
                "host": {"type": "string", "default": "127.0.0.1"},
                "port": {"type": "integer", "minimum": 0, "maximum": 65535, "default": 8787},
                "controller_token": {"type": "string", "default": "", "description": "Optional >=16-char token (auto-generated if omitted)."},
                "agents": {"type": "array", "items": {"type": "object"}, "description": "Optional initial agent entries [{agent_id, name, token}]."},
                "config_path": {"type": "string", "description": "Optional hub.json path to persist provisioned agents."},
                "save_connection": {"type": "boolean", "default": False, "description": "Save this local Hub URL and token into FlowBench settings."},
            },
        },
        lambda a: c.start_local_hub(
            host=a.get("host", "127.0.0.1"),
            port=int(a.get("port", 8787)),
            controller_token=a.get("controller_token", ""),
            agents=a.get("agents"),
            config_path=a.get("config_path"),
            save_connection=bool(a.get("save_connection", False)),
        ),
    )
    server.register_tool(
        "stop_local_hub",
        "Stop the in-process local FlowBench Agent Control Hub.",
        {"type": "object", "properties": {}},
        lambda _a: c.stop_local_hub(),
        idempotent=True,
    )
    server.register_tool(
        "get_local_hub_status",
        "Get status and connected agents of the in-process local FlowBench Control Hub.",
        {"type": "object", "properties": {}},
        lambda _a: c.get_local_hub_status(),
        read_only=True, idempotent=True,
    )

    # ------------------------------------------------------------------
    # 6. Plugin System & Plugin Marketplace
    # ------------------------------------------------------------------
    server.register_tool(
        "list_plugins",
        "Discover and list all local FlowBench plugins (state, metadata, errors) and active plugin extensions.",
        {
            "type": "object",
            "properties": {
                "rescan": {"type": "boolean", "default": True},
            },
        },
        lambda a: c.list_plugins(rescan=bool(a.get("rescan", True))),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "enable_plugin",
        "Enable and immediately load a local FlowBench plugin by ID.",
        {
            "type": "object",
            "properties": {"plugin_id": {"type": "string"}},
            "required": ["plugin_id"],
        },
        lambda a: c.set_plugin_enabled(a["plugin_id"], True),
        idempotent=True,
    )
    server.register_tool(
        "disable_plugin",
        "Disable and immediately unload a local FlowBench plugin by ID.",
        {
            "type": "object",
            "properties": {"plugin_id": {"type": "string"}},
            "required": ["plugin_id"],
        },
        lambda a: c.set_plugin_enabled(a["plugin_id"], False),
        idempotent=True,
    )
    server.register_tool(
        "reload_plugin",
        "Unload and re-import a local FlowBench plugin by ID.",
        {
            "type": "object",
            "properties": {"plugin_id": {"type": "string"}},
            "required": ["plugin_id"],
        },
        lambda a: c.reload_plugin(a["plugin_id"]),
    )
    server.register_tool(
        "import_plugin",
        "Import a local .py plugin file or plugin folder (containing main.py) into FlowBench's plugins directory and load it.",
        {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Path to .py file or plugin folder."}},
            "required": ["path"],
        },
        lambda a: c.import_plugin(a["path"]),
    )
    server.register_tool(
        "remove_plugin",
        "Unload and delete a local FlowBench plugin from disk. Requires confirm=true.",
        {
            "type": "object",
            "properties": {
                "plugin_id": {"type": "string"},
                "confirm": {"type": "boolean", "description": "Must be true to delete the plugin."},
            },
            "required": ["plugin_id", "confirm"],
        },
        lambda a: c.remove_plugin(a["plugin_id"], confirm=a.get("confirm", False)),
        destructive=True,
    )
    server.register_tool(
        "get_plugin_data",
        "Read private key-value configuration stored for a FlowBench plugin.",
        {
            "type": "object",
            "properties": {
                "plugin_id": {"type": "string"},
                "key": {"type": "string", "description": "Optional specific key (omit to return the full dict)."},
            },
            "required": ["plugin_id"],
        },
        lambda a: c.get_plugin_data(a["plugin_id"], key=a.get("key")),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "set_plugin_data",
        "Write a key-value entry in a FlowBench plugin's private persistent storage.",
        {
            "type": "object",
            "properties": {
                "plugin_id": {"type": "string"},
                "key": {"type": "string"},
                "value": {"description": "Any JSON-serializable value."},
            },
            "required": ["plugin_id", "key", "value"],
        },
        lambda a: c.set_plugin_data(a["plugin_id"], a["key"], a["value"]),
        idempotent=True,
    )
    server.register_tool(
        "list_plugin_extensions",
        "List all custom protocols, report exporters, and target providers registered by currently loaded plugins.",
        {"type": "object", "properties": {}},
        lambda _a: c.list_plugin_extensions(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "fetch_plugin_targets",
        "Invoke registered plugin target providers to retrieve target addresses.",
        {
            "type": "object",
            "properties": {
                "provider_name": {"type": "string", "description": "Optional target provider display label (omit to invoke all providers)."},
            },
        },
        lambda a: c.fetch_plugin_targets(provider_name=a.get("provider_name")),
        read_only=True,
    )
    server.register_tool(
        "search_marketplace_plugins",
        "Browse and search the FlowBench community plugin marketplace (with local cache fallback, category filter, favorites, install status, and optional 30-day install counts).",
        {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "category": {"type": "string", "enum": ["", "tool", "protocol", "ui", "other"], "default": ""},
                "favorites_only": {"type": "boolean", "default": False},
                "include_install_counts": {"type": "boolean", "default": False},
                "cache_only": {"type": "boolean", "default": False},
            },
        },
        lambda a: c.search_marketplace_plugins(
            query=a.get("query", ""),
            category=a.get("category", ""),
            favorites_only=bool(a.get("favorites_only", False)),
            include_install_counts=bool(a.get("include_install_counts", False)),
            cache_only=bool(a.get("cache_only", False)),
        ),
        read_only=True, open_world=True,
    )
    server.register_tool(
        "install_marketplace_plugin",
        "Download a plugin from the FlowBench marketplace, verify its SHA-256 checksum, and install/load it locally.",
        {
            "type": "object",
            "properties": {
                "plugin_id": {"type": "string", "description": "Marketplace plugin ID."},
            },
            "required": ["plugin_id"],
        },
        lambda a: c.install_marketplace_plugin(a["plugin_id"]),
        open_world=True,
    )
    server.register_tool(
        "manage_marketplace_favorites",
        "List, add, or remove favorite marketplace plugin IDs.",
        {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "add", "remove"], "default": "list"},
                "plugin_id": {"type": "string", "default": ""},
            },
        },
        lambda a: c.manage_marketplace_favorites(action=a.get("action", "list"), plugin_id=a.get("plugin_id", "")),
        idempotent=True,
    )
    server.register_tool(
        "get_marketplace_popular",
        "Get 30-day marketplace plugin install counts from jsDelivr statistics.",
        {
            "type": "object",
            "properties": {
                "refresh": {"type": "boolean", "default": False},
            },
        },
        lambda a: c.get_marketplace_popular(refresh=bool(a.get("refresh", False))),
        read_only=True, open_world=True,
    )

    # ------------------------------------------------------------------
    # 7. Settings, Backup/Restore, Diagnostics & Audit Log
    # ------------------------------------------------------------------
    server.register_tool(
        "get_settings",
        "Get FlowBench's redacted application preferences and non-secret runtime settings.",
        {"type": "object", "properties": {}},
        lambda _a: c.get_settings(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "update_settings",
        "Validate and update safe FlowBench preferences (theme, theme_color, theme_adaptive_icons, language, animations_enabled, "
        "default_threads, default_timeout_ms, default_rate, default_duration, default_packet_size, "
        "minimize_to_tray, auto_check_updates, china_mirror, engine, mcp_enabled, mcp_host, mcp_port).",
        {
            "type": "object",
            "properties": {
                "updates": {
                    "type": "object",
                    "description": "Key-value map of preference keys to update.",
                },
            },
            "required": ["updates"],
        },
        lambda a: c.update_settings(a["updates"]),
        idempotent=True,
    )
    server.register_tool(
        "export_settings_backup",
        "Export a versioned, redacted FlowBench settings backup JSON file (excludes tokens, authorizations, and private plugin data).",
        {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
        lambda a: c.export_settings_backup(a["path"]),
    )
    server.register_tool(
        "import_settings_backup",
        "Validate and restore safe preferences from a FlowBench settings backup JSON file (automatically creates settings.json.bak).",
        {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
        lambda a: c.import_settings_backup(a["path"]),
    )
    server.register_tool(
        "reset_preferences",
        "Reset safe FlowBench preferences to defaults without clearing authorizations, tokens, or plugins. Requires confirm=true.",
        {
            "type": "object",
            "properties": {"confirm": {"type": "boolean"}},
            "required": ["confirm"],
        },
        lambda a: c.reset_preferences(confirm=a.get("confirm", False)),
        destructive=True,
    )
    server.register_tool(
        "get_diagnostics",
        "Generate a redacted FlowBench diagnostic summary (version, OS, Python/Qt, native engine, safe preferences, log sizes, plugin counts).",
        {"type": "object", "properties": {}},
        lambda _a: c.get_diagnostics(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "read_audit_log",
        "Read recent entries from FlowBench's persistent audit log with optional level and keyword filtering.",
        {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 2000, "default": 100},
                "level": {"type": "string", "default": "", "description": "Optional level filter: INFO, WARNING, ERROR."},
                "search": {"type": "string", "default": "", "description": "Optional case-insensitive substring filter."},
            },
        },
        lambda a: c.read_audit_log(
            limit=int(a.get("limit", 100)),
            level=a.get("level", ""),
            search=a.get("search", ""),
        ),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "export_audit_log",
        "Export today's full FlowBench audit log file to a target path.",
        {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
        lambda a: c.export_audit_log(a["path"]),
    )

    # ------------------------------------------------------------------
    # 8. Network Utilities & Updates
    # ------------------------------------------------------------------
    server.register_tool(
        "get_network_info",
        "Get local hostname, LAN IP, default collaborative port, admin status, and optionally probe external public IP.",
        {
            "type": "object",
            "properties": {
                "check_public_ip": {"type": "boolean", "default": False},
            },
        },
        lambda a: c.get_network_info(check_public_ip=bool(a.get("check_public_ip", False))),
        read_only=True, open_world=True,
    )
    server.register_tool(
        "setup_upnp_port_mapping",
        "Attempt UPnP automatic TCP port mapping on the local router for collaborative testing.",
        {
            "type": "object",
            "properties": {
                "port": {"type": "integer", "minimum": 1, "maximum": 65535, "default": 50505},
            },
        },
        lambda a: c.setup_upnp_port_mapping(port=int(a.get("port", 50505))),
        open_world=True,
    )
    server.register_tool(
        "add_windows_firewall_rule",
        "Add the Windows Firewall inbound TCP allow rule for FlowBench collaborative testing (requires Windows administrator privileges).",
        {
            "type": "object",
            "properties": {
                "port": {"type": "integer", "minimum": 1, "maximum": 65535, "default": 50505},
            },
        },
        lambda a: c.add_windows_firewall_rule(port=int(a.get("port", 50505))),
    )
    server.register_tool(
        "check_for_updates",
        "Check GitHub Releases for the latest FlowBench version and installer asset info.",
        {"type": "object", "properties": {}},
        lambda _a: c.check_for_updates(),
        read_only=True, open_world=True,
    )

    # ------------------------------------------------------------------
    # 9. Desktop GUI Control (when running inside MainWindow)
    # ------------------------------------------------------------------
    server.register_tool(
        "gui_get_state",
        "Inspect whether the FlowBench desktop GUI is attached, its active page, visibility, theme, window size, and available pages.",
        {"type": "object", "properties": {}},
        lambda _a: c.gui_get_state(),
        read_only=True, idempotent=True,
    )
    server.register_tool(
        "gui_navigate",
        "Switch the attached FlowBench desktop window to a specific page (dashboard, stress, collab, agents, monitor, mobile, plugins/market, settings, or plugin:<id>).",
        {
            "type": "object",
            "properties": {
                "page": {"type": "string", "description": "Target page key."},
                "bring_to_front": {"type": "boolean", "default": False},
            },
            "required": ["page"],
        },
        lambda a: c.gui_navigate(a["page"], bring_to_front=bool(a.get("bring_to_front", False))),
        idempotent=True,
    )
    server.register_tool(
        "gui_set_monitor_source",
        "Switch the attached FlowBench Monitor page source ('' for local PC or a server agent_id), time window (60/300/900s), or pause state.",
        {
            "type": "object",
            "properties": {
                "source": {"type": "string", "default": "", "description": "Empty string for local PC, or a server agent_id."},
                "window_seconds": {"type": "integer", "enum": [60, 300, 900]},
                "paused": {"type": "boolean"},
            },
        },
        lambda a: c.gui_set_monitor_source(
            source=a.get("source"),
            window_seconds=a.get("window_seconds"),
            paused=a.get("paused"),
        ),
        idempotent=True,
    )


def _register_resources(server: MCPServer, c: FlowBenchController) -> None:
    server.register_resource(
        "flowbench://status",
        "FlowBench Status",
        "Overall runtime status: compliance, engine, stress test, collab, server agents, local hub, plugins, and GUI attachment.",
        lambda: c.overall_status(),
    )
    server.register_resource(
        "flowbench://settings",
        "FlowBench Settings",
        "Redacted FlowBench application preferences and non-secret runtime settings.",
        lambda: c.get_settings(),
    )
    server.register_resource(
        "flowbench://authorized-targets",
        "Authorized Targets",
        "List of targets currently authorized for stress testing on this machine.",
        lambda: c.list_authorized_targets(),
    )
    server.register_resource(
        "flowbench://stress/status",
        "Live Stress Test Status",
        "Real-time local stress test snapshot, active configuration, and latest report.",
        lambda: c.get_stress_status(),
    )
    server.register_resource(
        "flowbench://stress/report",
        "Latest Stress Test Report",
        "Most recent completed local stress test summary report.",
        lambda: c.get_stress_report(include_history=False),
    )
    server.register_resource(
        "flowbench://monitor/local",
        "Local System Metrics",
        "Local PC CPU, memory, network throughput, TCP connections, and recent 60-second history.",
        lambda: c.get_system_metrics(window_points=60, include_history=True),
    )
    server.register_resource(
        "flowbench://plugins",
        "Local Plugins & Extensions",
        "Discovered local plugins and their registered protocols, exporters, and target providers.",
        lambda: c.list_plugins(rescan=True),
    )
    server.register_resource(
        "flowbench://audit-log",
        "Recent Audit Log",
        "Most recent 100 entries from the FlowBench audit log.",
        lambda: c.read_audit_log(limit=100),
    )

    # Dynamic resource templates
    server.register_resource_template(
        "flowbench://monitor/agent/{agent_id}",
        "Server Agent Metrics",
        "System metrics and sampled history for a specific FlowBench server agent.",
        lambda params: c.get_remote_metrics(agent_id=params["agent_id"], window_points=60, refresh=False),
    )
    server.register_resource_template(
        "flowbench://plugins/{plugin_id}/data",
        "Plugin Private Data",
        "Persistent private key-value configuration stored for a specific FlowBench plugin.",
        lambda params: c.get_plugin_data(params["plugin_id"]),
    )


def _register_prompts(server: MCPServer, _c: FlowBenchController) -> None:
    server.register_prompt(
        "authorized_stress_test",
        "Guided workflow to safely run an authorized FlowBench stress test, inspect P50/P90/P99 latencies, and export a report.",
        [
            {"name": "target", "description": "Target URL, hostname, or IP address.", "required": True},
            {"name": "protocol", "description": "Protocol (HTTP, HTTPS, TCP, UDP, ICMP).", "required": False},
            {"name": "rate", "description": "Target rate limit in QPS.", "required": False},
            {"name": "duration", "description": "Test duration in seconds.", "required": False},
        ],
        lambda a: {
            "description": "Safely run an authorized FlowBench stress test and analyze results.",
            "messages": [{
                "role": "user",
                "content": {
                    "type": "text",
                    "text": (
                        f"Use FlowBench MCP tools to run a legally-authorized stress test against {a.get('target', '<target>')}.\n"
                        f"Parameters: protocol={a.get('protocol', 'HTTP')}, rate={a.get('rate', 50)} QPS, "
                        f"duration={a.get('duration', 15)}s.\n"
                        "Steps:\n"
                        "1. Call `get_compliance_status` and `check_target_authorization`.\n"
                        "2. If not yet authorized, confirm with the user that written authorization exists before calling `authorize_target`.\n"
                        "3. Call `get_engine_info` and `get_system_metrics` for baseline health.\n"
                        "4. Run `start_stress_test` with `wait=true` (pass `confirm_high_rate=true` only with explicit user approval if rate > 500 QPS).\n"
                        "5. Summarize total/success/fail, error breakdown, avg/P50/P90/P99 latency, and sent traffic."
                    ),
                },
            }],
        },
    )
    server.register_prompt(
        "distributed_server_benchmark",
        "Guided workflow to inspect FlowBench server agents, verify per-node limits, run a distributed test, and monitor server telemetry.",
        [
            {"name": "target", "description": "Authorized target URL/host/IP.", "required": True},
            {"name": "query", "description": "Optional search filter for server agents.", "required": False},
        ],
        lambda a: {
            "description": "Coordinate a multi-node FlowBench server-agent benchmark.",
            "messages": [{
                "role": "user",
                "content": {
                    "type": "text",
                    "text": (
                        f"Orchestrate a FlowBench server-agent benchmark targeting {a.get('target', '<target>')}.\n"
                        "Steps:\n"
                        "1. Call `get_agent_connection` and `list_server_agents`"
                        + (f" with query='{a['query']}'" if a.get("query") else "") + ".\n"
                        "2. Verify target authorization with `check_target_authorization`.\n"
                        "3. Call `check_agent_job_limits` across the online agents.\n"
                        "4. Dispatch with `start_server_agent_job` (fit_to_limits=true).\n"
                        "5. Monitor progress and server CPU/memory/network via `list_server_agents` and `get_remote_metrics`.\n"
                        "6. Summarize aggregated throughput, failures, and server resource utilization."
                    ),
                },
            }],
        },
    )
    server.register_prompt(
        "system_health_check",
        "Collect local PC metrics, remote server metrics (if configured), diagnostics, and recent audit log entries.",
        [],
        lambda _a: {
            "description": "FlowBench local & remote health and diagnostics report.",
            "messages": [{
                "role": "user",
                "content": {
                    "type": "text",
                    "text": (
                        "Perform a FlowBench system health & diagnostics check:\n"
                        "1. Call `get_diagnostics` and `get_engine_info`.\n"
                        "2. Call `get_system_metrics` for the local machine.\n"
                        "3. Check `get_agent_connection`; if configured, call `list_server_agents` and `get_remote_metrics`.\n"
                        "4. Review recent `read_audit_log` entries (especially WARNING/ERROR).\n"
                        "5. Present a concise health summary and any recommended actions."
                    ),
                },
            }],
        },
    )
