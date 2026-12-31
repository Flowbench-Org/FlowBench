<div align="center">

**English** · [简体中文](README_zh.md)

<a href="https://flowbench.org/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./.github/assets/flowbench-en-dark.webp">
    <img src="./.github/assets/flowbench-en-light.webp" alt="FlowBench stress test settings and monitoring dashboard with sample CPU, memory and network activity" width="100%">
  </picture>
</a>

**Legally-Authorized Network Stress Testing & Performance Monitoring Tool.**

[![Platform](https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-0078D6)](https://github.com/Flowbench-Org/FlowBench/releases/latest)
[![Python](https://img.shields.io/badge/Python-3.10+-3776AB)](https://www.python.org)
[![Release](https://img.shields.io/github/v/release/Flowbench-Org/FlowBench?color=0078D6)](https://github.com/Flowbench-Org/FlowBench/releases/latest)
[![License](https://img.shields.io/badge/License-MIT-orange)](LICENSE)

[Download](https://github.com/Flowbench-Org/FlowBench/releases/latest) · [Website](https://flowbench.org/) · [Plugins](PLUGINS.md) · [MCP](MCP.md) · [Engine](ENGINE.md) · [Server Agent](SERVER_AGENT.md) · [Changelog](CHANGELOG.md)

</div>

---

## Introduction

FlowBench is a Windows desktop application for network stress testing and performance monitoring, built with **Python + PySide6 + QFluentWidgets** following the **Windows 11 Fluent Design** language. A **legal-compliance framework** is built in: every test target must pass an authorization confirmation first, rate and concurrency are capped by a token bucket, and all operations are written to an audit log.

> ⚠️ **Disclaimer**: This tool is for learning, research, and performance testing **with written authorization only**. Stress-testing unauthorized targets is illegal; the user bears full legal responsibility.

## Features

| Module | Description |
|--------|-------------|
| 📊 **Dashboard** | Real-time CPU / memory / network cards and trend charts |
| 🔥 **Stress Test** | HTTP / HTTPS / TCP / UDP / ICMP protocols; live QPS, latency percentiles (P50/P90/P99), **total sent traffic** (auto-scaled B/KB/MB/GB/TB), classified failure reasons |
| 🤝 **Collaborative Test** | Host / node modes, one-click invite code copy, IPv4+IPv6 dual-stack listening, UPnP automatic port mapping (Internet collaboration supported) |
| 🧩 **Plugin System** | Full plugin platform: local plugin management (enable/disable/reload), **built-in plugin marketplace**, one-click install & update, custom icons, and **one-click publish/unpublish to GitHub** — no manual token required |
| 📈 **Monitoring** | Real-time CPU / memory / network speed curves for this PC or any server agent (switch under **Source**), smooth animated wheel zoom on the time axis, drag to pan when zoomed, double-click to resume live scrolling |
| 🤖 **MCP Server** | Built-in Model Context Protocol server (`stdio` + Streamable `HTTP`) exposing all FlowBench capabilities (stress test, monitoring, collab, server agents, plugins, marketplace, settings, audit logs, GUI control) to AI agents — see [`MCP.md`](MCP.md) |
| ⚙️ **Settings** | Dark / light theme, Chinese-English language selection (restart to fully apply), load-engine selection, default parameters, MCP server controls, audit log export |

## Native Rust Engine

- **Local tests**: select **Auto (recommended)**, **Native engine (Rust)** or **Python engine** in Settings. Rust supports local HTTP/HTTPS tests; TCP, UDP, ICMP and plugin protocols use Python. The status line shows whether the native binary was found. Changes apply to the next test.
- **Server nodes**: HTTP, HTTPS and TCP can use Rust. Each node reads its own `engine` setting in `agent.json`: `auto` (the default, including when omitted), `rust` or `python`. The desktop selector only affects local tests. `auto` falls back to Python when the native engine is missing or cannot start; `rust` requires it.
- **Release packages**: the Windows desktop app and Agent include the Windows engine. Generated Linux node bundles include an x86-64 engine built against glibc 2.17; ARM and musl nodes use Python in `auto` mode. No Rust toolchain is needed on the machine running a release package. Regenerate and redeploy node bundles to update existing servers.
- Authorization, target/protocol checks and node limits run before either engine starts. See [`ENGINE.md`](ENGINE.md) for the protocol, binary lookup order and shared request behavior, and [`engine/prebuilt/README.md`](engine/prebuilt/README.md) for rebuilding the Linux binary.

## Security & Compliance

- **First-launch disclaimer**: must read and accept before use
- **Authorized target list**: each target requires separate authorization (with note & timestamp)
- **High-rate double confirmation**: re-confirmation dialog above 500 QPS
- **Token-bucket rate limiting**: shared across threads, never exceeds the configured rate
- **Audit log**: start / stop / authorization events persisted to disk

## Plugin System (New in v1.1.0)

FlowBench v1.1.0 ships with a full plugin platform — extend the app with your own features:

- **Plugin Marketplace**: browse, search, install and update community plugins with one click (integrity-verified via SHA-256). Popular searches rank plugins by real installs over the last 30 days, using jsDelivr's public download statistics
- **Local Plugin Management**: enable / disable / reload / remove plugins instantly; metadata and icons stay visible when disabled
- **One-click Publish**: publish your own plugins to the marketplace directly from the app via GitHub OAuth device flow — no manual token generation. External submissions create pull requests for manual maintainer review
- **One-click Unpublish**: plugin authors can remove their own listings at any time
- **Custom Icons**: plugin authors can upload a PNG/JPG icon (also supports built-in Fluent icons); auto-generated colored initial badge as fallback
- **Rich Plugin API**: register custom protocols, exporters, target providers and metrics subscriptions; respond to test lifecycle events
- **Guarded lifecycle**: plugin load/page errors are logged and isolated where possible; plugins still run in-process and must be trusted

Check the built-in `example_hello.py` / `example_dns.py` plugins in the plugin folder for API usage examples. **Want to write your own?** See the [**Plugin Development Guide**](PLUGINS.md) — a minimal plugin is about 10 lines of Python.

## Install (End Users)

1. Go to the [**Releases**](https://github.com/Flowbench-Org/FlowBench/releases/latest) page
2. Download the latest `FlowBench-Setup-x.x.x.exe`
3. Run the installer: **Get started**, keep the default folder or choose another, then **Install**
   (desktop shortcut optional), and **Open FlowBench** at the end. It installs for the current
   user in `%LOCALAPPDATA%\Programs\FlowBench` without administrator rights, and removes an older
   Inno Setup install (1.2.7 and earlier) automatically. The globe button at the top right switches
   the installer between 中文 and English, the button next to it between light and dark
4. Launch from the Start menu or desktop

Later updates install from inside the app: **Settings → Check for Updates → Update now** downloads
the new installer with a progress bar, closes FlowBench, updates it and reopens it. If the download
fails, **Open in browser** opens the release page so you can download the installer yourself and run
it. Uninstall from
Windows **Settings → Apps**: the uninstaller has the same look as setup and starts in FlowBench's
language and theme. Settings, plugins and logs in `%APPDATA%\FlowBench` are kept unless you tick
**Also delete my settings, plugins and logs**.

## Run from Source (Developers)

```bash
git clone https://github.com/Flowbench-Org/FlowBench.git
cd FlowBenchPy
pip install -r requirements.txt
python main.py
```

## Build from Source

One step (stops at the first failure and prints the installer path):

```bash
powershell -ExecutionPolicy Bypass -File build_installer.ps1
# Output: installer/FlowBench-Setup-1.2.26.exe
```

Python, the packages in `requirements.txt` and PyInstaller build the application and its own
installer (`flowbench_installer/`); Inno Setup is no longer required. Rust 1.83 or newer is optional:
when Cargo is available, `build_agent.ps1` also builds the Windows native engine. Without Cargo,
an existing `flowbench-engine.exe` at the repository root or under `engine/target/release/` is
bundled; when none exists, Windows tests use Python in `auto` mode. The committed Linux x86-64
prebuilt is included in generated Linux node bundles even when building on Windows. See
[`ENGINE.md`](ENGINE.md) for native-engine build details. Or build step by step:

```bash
# 1. Build the server utilities and GUI with all icon/logo resources
powershell -File build_all.ps1

# 2. Build the uninstaller, pack the payload, build the installer
python -m PyInstaller --clean --noconfirm Uninstall.spec
python tools/make_payload.py
python -m PyInstaller --clean --noconfirm Setup.spec
# Output: dist/FlowBench-Setup-1.2.26.exe
```

To publish, upload `FlowBench-Setup-<version>.exe` to the GitHub release under exactly that
name: the in-app updater looks for it.

`app.ico` is the fixed icon for executables, shortcuts, the installer and the system tray.
The splash uses `app_logo.png` for light mode and `app_logo_dark.png` for dark mode,
according to the saved theme (light by default). Both PNGs are bundled by `FlowBench.spec`.

## Tech Stack

- **UI**: PySide6 + QFluentWidgets (Fluent Design)
- **Charts**: PySide6 QtCharts (native real-time curves)
- **System monitoring**: psutil
- **Networking**: requests / socket / icmplib
- **Native load engine**: Rust + Tokio + reqwest (HTTP/HTTPS locally; HTTP/HTTPS/TCP on server nodes)
- **Rate limiting**: custom token-bucket algorithm
- **Storage**: JSON (`%APPDATA%\FlowBench`)
- **Packaging**: PyInstaller + FlowBench's own installer (`flowbench_installer/`)

---

## Server Agent

To bring servers online as standalone nodes without running the desktop GUI on them, see [`SERVER_AGENT.md`](SERVER_AGENT.md). It covers the cross-platform headless Agent, Hub, control CLI, and packaging scripts; the desktop GUI and existing features remain unchanged.

## License

MIT License

## ☕ Support My Work

If you find my projects useful, consider supporting me!

[![Crypto Support](https://img.shields.io/badge/☕_Crypto_Support-Support_Me-FFDD00?style=for-the-badge)](https://noteller.com/carlown)
