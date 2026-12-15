# FlowBench MCP Server (AI Agent Integration)

FlowBench ships with a built-in **Model Context Protocol (MCP)** server (JSON-RPC 2.0, compatible with MCP `2024-11-05`, `2025-03-26`, and `2025-06-18`) with **zero extra third-party dependencies**, allowing AI agents (Claude Desktop, Cursor, Claude Code, Antigravity, Windsurf, VS Code Copilot, OpenAI Agents, etc.) to invoke **every FlowBench feature** safely and programmatically.

FlowBench 内置零额外依赖的 **MCP（Model Context Protocol）服务器**（兼容 `2024-11-05`、`2025-03-26`、`2025-06-18` 协议），支持 **stdio** 和 **Streamable HTTP** 两种接入方式，可让任意 AI Agent 调用 FlowBench 的全部功能。

> ⚠️ **Legal Compliance / 合规约束**
> MCP preserves FlowBench's full legal-compliance framework:
> - The legal disclaimer must be accepted via `accept_disclaimer(confirmed=true)` before starting local, collaborative, or server-agent stress tests.
> - Every stress-test target must be explicitly authorized via `authorize_target` before starting local, collaborative, or server-agent stress tests.
> - Per-target or combined rates above **500 QPS** require explicit `confirm_high_rate=true`.
> - All operations are recorded in FlowBench's persistent audit log.

---

## Quick Start / 快速开始

### Mode 1: stdio (Recommended for Local AI Agents / 本地 AI Agent 推荐)

Add FlowBench to your MCP client configuration (Claude Desktop, Cursor, Antigravity, Claude Code, etc.):

```json
{
  "mcpServers": {
    "flowbench": {
      "command": "python",
      "args": ["C:/flowbench/mcp_server.py"]
    }
  }
}
```

Or using the packaged executable (`FlowBench.exe --mcp` or `FlowBench-MCP.exe`):

```json
{
  "mcpServers": {
    "flowbench": {
      "command": "C:/path/to/FlowBench/FlowBench.exe",
      "args": ["--mcp"]
    }
  }
}
```

You can print ready-to-paste client configs at any time:

```bash
python mcp_server.py --print-config
python mcp_server.py --list-tools
```

### Mode 2: Streamable HTTP (Standalone CLI or Built into Desktop GUI)

**From Desktop GUI (with live GUI control / 桌面端内置，支持实时控制界面):**
1. Open FlowBench → **Settings → MCP Server (AI Agent)** (`设置 → MCP 服务器（AI Agent）`).
2. Toggle **Enable built-in HTTP MCP server** (listens on `127.0.0.1:8765/mcp` by default; optional Bearer token supported).
3. Click **Copy HTTP config** or **Copy stdio config** and paste into your AI agent client.

**From CLI (headless / 无界面命令行启动):**

```bash
# Loopback only (default)
python mcp_server.py --transport http --host 127.0.0.1 --port 8765

# With Bearer authentication
python mcp_server.py --transport http --host 127.0.0.1 --port 8765 --token "your-secret-token"
```

MCP client configuration for Streamable HTTP:

```json
{
  "mcpServers": {
    "flowbench": {
      "url": "http://127.0.0.1:8765/mcp",
      "headers": {
        "Authorization": "Bearer your-secret-token"
      }
    }
  }
}
```

> **Security**: Non-loopback bindings refuse to start without a Bearer token (unless `--allow-remote-no-auth` is explicitly passed). The HTTP transport also validates `Origin` headers to defend localhost against browser DNS-rebinding attacks.

---

## Complete Feature Coverage (73 Tools, 8 Resources, 2 Resource Templates, 3 Prompts)

### 1. Compliance & Target Authorization (`合规与目标授权`)
- `get_compliance_status` — version, mode (headless/GUI), disclaimer status, authorized count, high-rate threshold, engine availability
- `accept_disclaimer` — acknowledge legal disclaimer (`confirmed=true`)
- `list_authorized_targets` — list authorized hosts with notes, timestamps, private/local classification
- `check_target_authorization` — normalize target, validate, check authorization, resolve HTTP/HTTPS URL
- `authorize_target` — add authorized target with note (audit logged)
- `revoke_authorized_target` — remove a single target authorization
- `clear_authorized_targets` — clear all authorizations (`confirm=true`)

### 2. Local Stress Testing & Configs (`本地压力测试与配置`)
- `get_engine_info` — configured engine (`auto`/`rust`/`python`), native Rust binary status, built-in & plugin protocols
- `start_stress_test` — single/multi-target stress test (`HTTP`/`HTTPS`/`TCP`/`UDP`/`ICMP`/plugin protocols, sync `wait=true` or async)
- `get_stress_status` — live QPS, latency, success/fail, sent traffic, progress, per-target breakdown
- `stop_stress_test` — stop active test and return final report
- `get_stress_report` — latest report (avg/P50/P90/P99, errors, bytes_tx) or session history by `run_id`
- `export_stress_report` — export report to JSON, CSV, or any registered plugin exporter
- `get_stress_config` / `save_stress_config` — read/write persisted stress-test form & plan preview
- `import_stress_config` / `export_stress_config` — load/save FlowBench JSON config files

### 3. Real-Time System Monitoring (`系统监控`)
- `get_system_metrics` — local PC CPU, memory, network speed, TCP connections, processes & 1s history (up to 900 samples)
- `get_remote_metrics` — server agent CPU, memory, network, TCP connections, processes & history
- `clear_monitor_history` — clear local or per-agent history
- `export_monitor_csv` — export local or server agent metrics to CSV

### 4. Distributed Collaborative Testing (`分布式协同测试`)
- `collab_host_start` — start host room & generate 5-minute invite code (TCP direct LAN or public MQTT relay WAN)
- `collab_host_status` — invite code, remaining TTL, connected nodes & aggregated throughput
- `collab_host_broadcast_start` / `collab_host_broadcast_stop` — broadcast start/stop commands to joined nodes
- `collab_host_stop` — shut down collaborative room
- `collab_node_join` / `collab_node_status` / `collab_node_leave` — join/inspect/leave a collaborative session as a node

### 5. Server Agents, Hub & Node Bundles (`服务器节点与控制 Hub`)
- `get_agent_connection` / `configure_agent_connection` — read/save Hub or MQTT relay URL, token, and CA cert
- `list_server_agents` — query/search server agents with reported limits, online status, clock skew, last event & parsed refusal reason
- `check_agent_job_limits` — pre-check job against each agent's limits & preview auto-clamped configs
- `start_server_agent_job` / `stop_server_agent_job` / `sync_server_agent_targets` — batch remote start (with limit fitting & target sync), stop, and target sync
- `remove_server_agents_from_list` / `list_removed_server_agents` / `restore_server_agents` — manage local server visibility list per control channel
- `provision_server_agent` — create persistent agent credentials on an existing Hub
- `generate_server_node_bundle` — build deployable ZIP packages for `relay`, `existing_hub`, or `all_in_one` (HTTPS Hub + Agent + self-signed TLS cert)
- `start_local_hub` / `stop_local_hub` / `get_local_hub_status` — run an in-process FlowBench Control Hub

### 6. Plugin System & Plugin Marketplace (`插件系统与插件市场`)
- `list_plugins` / `enable_plugin` / `disable_plugin` / `reload_plugin` / `import_plugin` / `remove_plugin`
- `get_plugin_data` / `set_plugin_data` — read/write plugin private storage
- `list_plugin_extensions` / `fetch_plugin_targets` — inspect custom protocols, exporters, target providers and fetch plugin targets
- `search_marketplace_plugins` / `install_marketplace_plugin` (SHA-256 verified) / `manage_marketplace_favorites` / `get_marketplace_popular`

### 7. Settings, Backup, Diagnostics & Audit Log (`设置、备份、诊断与审计日志`)
- `get_settings` / `update_settings` — read/update validated safe preferences & MCP settings
- `export_settings_backup` / `import_settings_backup` / `reset_preferences`
- `get_diagnostics` — redacted diagnostic report
- `read_audit_log` / `export_audit_log`

### 8. Network Utilities & Updates (`网络工具与更新`)
- `get_network_info` — hostname, LAN IP, optional public IP probe, admin status
- `setup_upnp_port_mapping` — UPnP TCP port mapping
- `add_windows_firewall_rule` — Windows Firewall inbound TCP allow rule
- `check_for_updates` — check GitHub Releases for newer FlowBench versions

### 9. Live Desktop GUI Control (`桌面界面控制，内置模式可用`)
- `gui_get_state` — active page, window visibility/size, theme, available pages
- `gui_navigate` — switch active page (`dashboard`, `stress`, `collab`, `agents`, `monitor`, `mobile`, `plugins`, `settings`, or `plugin:<id>`)
- `gui_set_monitor_source` — switch Monitor source (local PC or server agent), time window, or chart pause state

---

## MCP Resources & Prompts

**Resources (`resources/read`):**
- `flowbench://status`
- `flowbench://settings`
- `flowbench://authorized-targets`
- `flowbench://stress/status`
- `flowbench://stress/report`
- `flowbench://monitor/local`
- `flowbench://plugins`
- `flowbench://audit-log`

**Resource Templates:**
- `flowbench://monitor/agent/{agent_id}`
- `flowbench://plugins/{plugin_id}/data`

**Prompts (`prompts/get`):**
- `authorized_stress_test`
- `distributed_server_benchmark`
- `system_health_check`
