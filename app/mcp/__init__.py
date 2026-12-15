"""FlowBench Model Context Protocol (MCP) server package."""
from app.mcp.controller import APP_VERSION, FlowBenchController
from app.mcp.http_transport import MCPHTTPServer
from app.mcp.protocol import MCPError, MCPServer, StdioTransport, ToolExecutionError
from app.mcp.tools import build_mcp_server

__all__ = [
    "APP_VERSION",
    "FlowBenchController",
    "MCPError",
    "MCPHTTPServer",
    "MCPServer",
    "StdioTransport",
    "ToolExecutionError",
    "build_mcp_server",
]
