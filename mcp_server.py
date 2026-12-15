"""FlowBench MCP Server CLI entrypoint (stdio & Streamable HTTP).

Examples:
    # Run stdio MCP server (for Claude Desktop, Cursor, Claude Code, Antigravity, etc.)
    python mcp_server.py

    # Run Streamable HTTP MCP server on localhost
    python mcp_server.py --transport http --host 127.0.0.1 --port 8765

    # Inspect registered tools or print ready-to-paste MCP client config JSON
    python mcp_server.py --list-tools
    python mcp_server.py --print-config
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional

# Ensure repository root is importable regardless of current working directory.
_ROOT = os.path.dirname(os.path.abspath(__file__))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _valid_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid port: {value!r}") from exc
    if not (0 <= port <= 65535):
        raise argparse.ArgumentTypeError("port must be between 0 and 65535")
    return port


def _write_err(message: str) -> None:
    if sys.stderr is not None:
        sys.stderr.write(message + "\n")
        sys.stderr.flush()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="flowbench-mcp",
        description="FlowBench Model Context Protocol (MCP) server for AI agents.",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "http"),
        default="stdio",
        help="MCP transport mode: 'stdio' (default) or Streamable 'http'.",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Bind host for HTTP transport (default: settings.mcp_host or 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=_valid_port,
        default=None,
        help="Bind port for HTTP transport (0-65535; default: settings.mcp_port or 8765).",
    )
    parser.add_argument(
        "--token",
        default=None,
        help="Optional Bearer token for HTTP transport (or set FLOWBENCH_MCP_TOKEN).",
    )
    parser.add_argument(
        "--allow-remote-no-auth",
        action="store_true",
        help="Allow binding HTTP transport to a non-loopback host without a Bearer token (not recommended).",
    )
    parser.add_argument(
        "--list-tools",
        action="store_true",
        help="Print all registered MCP tools as JSON and exit.",
    )
    parser.add_argument(
        "--print-config",
        action="store_true",
        help="Print ready-to-paste MCP client configuration snippets (stdio + HTTP) and exit.",
    )
    args = parser.parse_args(argv)

    # Import settings lazily so `--help` does not touch %APPDATA%\FlowBench.
    from app.mcp.gui_bridge import build_client_config_snippets
    from app.mcp.http_transport import MCPHTTPServer, is_loopback_host
    from app.mcp.protocol import StdioTransport, dumps_json
    from app.mcp.tools import build_mcp_server
    from app.services.settings import settings

    host = str(args.host if args.host is not None else settings.mcp_host or "127.0.0.1").strip() or "127.0.0.1"
    port = int(args.port if args.port is not None else settings.mcp_port or 8765)
    env_token = os.environ.get("FLOWBENCH_MCP_TOKEN")
    if args.token is not None:
        token = args.token.strip()
    elif env_token:
        token = env_token.strip()
    else:
        token = str(settings.mcp_token or "").strip()

    if args.print_config:
        snippets = build_client_config_snippets(host=host, port=port, token=token)
        if sys.stdout is not None:
            print(json.dumps(snippets, ensure_ascii=False, indent=2))
        return 0

    # Validate HTTP options before loading plugins or starting background services.
    if not args.list_tools and args.transport == "http":
        if not is_loopback_host(host) and not token and not args.allow_remote_no_auth:
            _write_err(
                "[flowbench-mcp] Error: binding HTTP transport to a non-loopback address requires "
                "--token / FLOWBENCH_MCP_TOKEN (or --allow-remote-no-auth)."
            )
            return 2

    # Protect stdout from noisy plugin print() calls during startup in stdio / --list-tools modes.
    real_stdout = sys.stdout
    protect_stdout = (args.list_tools or args.transport == "stdio") and sys.stderr is not None
    if protect_stdout:
        sys.stdout = sys.stderr

    try:
        server, controller = build_mcp_server()
    except Exception as exc:
        if protect_stdout:
            sys.stdout = real_stdout
        _write_err(f"[flowbench-mcp] Startup failed: {exc}")
        return 1

    try:
        if args.list_tools:
            if protect_stdout:
                sys.stdout = real_stdout
            tools = server.list_tools()
            if sys.stdout is not None:
                print(dumps_json({
                    "server": server.name,
                    "version": server.version,
                    "tool_count": len(tools),
                    "tools": [{"name": t["name"], "description": t["description"]} for t in tools],
                    "resources": [r["uri"] for r in server.list_resources()],
                    "resource_templates": [r["uriTemplate"] for r in server.list_resource_templates()],
                    "prompts": [p["name"] for p in server.list_prompts()],
                }, indent=2))
            return 0

        if args.transport == "stdio":
            transport = StdioTransport(server, stdout=real_stdout)
            return transport.run()

        try:
            http_server = MCPHTTPServer(
                server,
                host=host,
                port=port,
                token=token,
                allow_remote_without_token=bool(args.allow_remote_no_auth),
                info_provider=lambda: {"gui_attached": False},
            )
            bound_url = http_server.bind()
        except (ValueError, OSError) as exc:
            _write_err(f"[flowbench-mcp] Failed to start HTTP server: {exc}")
            return 1

        _write_err(f"[flowbench-mcp] Streamable HTTP MCP server listening on {bound_url}")
        try:
            http_server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            http_server.stop()
        return 0
    finally:
        if protect_stdout:
            sys.stdout = real_stdout
        controller.close()


if __name__ == "__main__":
    sys.exit(main())
