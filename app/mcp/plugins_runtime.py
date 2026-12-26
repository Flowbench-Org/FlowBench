"""Unified plugin & marketplace runtime usable both with and without PySide6.

When PySide6 is installed (the desktop GUI or a full Python install), this
module delegates to the live ``app.services.plugins.plugin_manager`` singleton
so GUI and MCP share one consistent set of loaded plugins. When running in a
minimal headless Python environment without PySide6, it provides an API-compatible
``HeadlessPluginManager`` that reads the exact same ``%APPDATA%/FlowBench/plugins``
directory and honors ``settings.plugins_disabled`` and ``settings.plugin_data``.
"""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from app.services.logger import log
from app.services.mirror import (
    GITEE_INDEX_API,
    GITEE_INDEX_RAW,
    GITEE_RAW_PLUGIN_BASE,
    use_china_mirror,
)
from app.services.settings import settings
from app.services.version import APP_VERSION
from app.ui.i18n import L, current_lang

PLUGIN_API_VERSION = 1
_REPO = "Flowbench-Org/FlowBench"
_BRANCH = "master"
INDEX_SOURCES = [
    (f"https://api.github.com/repos/{_REPO}/contents/marketplace/plugins-index.json?ref={_BRANCH}", "api"),
    (f"https://raw.githubusercontent.com/{_REPO}/{_BRANCH}/marketplace/plugins-index.json", "raw"),
]
CDN_PLUGIN_BASE = f"https://cdn.jsdelivr.net/gh/{_REPO}@{_BRANCH}/marketplace/"
RAW_PLUGIN_BASE = f"https://raw.githubusercontent.com/{_REPO}/{_BRANCH}/marketplace/"
STATS_API = f"https://data.jsdelivr.com/v1/stats/packages/gh/{_REPO}"
STATS_MAX_AGE = 6 * 3600
_MAX_PLUGIN_BYTES = 2 * 1024 * 1024
_MARKET_PLUGIN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_STATS_VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$")


def plugins_dir() -> str:
    base = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "FlowBench", "plugins")
    os.makedirs(base, exist_ok=True)
    return base


def _i18n_text(value: Any) -> str:
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return str(value[0]) if current_lang() == "zh-CN" else str(value[1])
    return str(value or "")


def _ver_tuple(v: str) -> Tuple[int, int, int]:
    nums = []
    for part in str(v or "0").strip().lstrip("vV").split("."):
        digits = ""
        for ch in part:
            if ch.isdigit():
                digits += ch
            else:
                break
        nums.append(int(digits) if digits else 0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])  # type: ignore[return-value]


def _http_get_bytes(url: str, headers: Optional[Dict[str, str]] = None,
                    timeout: float = 10.0, max_bytes: int = _MAX_PLUGIN_BYTES) -> Tuple[int, bytes]:
    hdrs = {"User-Agent": "FlowBench"}
    if headers:
        hdrs.update(headers)
    try:
        import requests
        with requests.get(url, headers=hdrs, timeout=timeout, stream=True) as r:
            buf = bytearray()
            for chunk in r.iter_content(64 * 1024):
                if not chunk:
                    continue
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise ValueError(f"response exceeds {max_bytes} byte limit")
            return r.status_code, bytes(buf)
    except ImportError:
        pass

    req = Request(url, headers=hdrs, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            buf = bytearray()
            while True:
                chunk = resp.read(64 * 1024)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise ValueError(f"response exceeds {max_bytes} byte limit")
            return int(getattr(resp, "status", 200)), bytes(buf)
    except HTTPError as exc:
        try:
            body = exc.read(max_bytes)
        except Exception:
            body = b""
        return int(exc.code), body


def is_valid_market_plugin_id(value: Any) -> bool:
    return type(value) is str and bool(_MARKET_PLUGIN_ID_RE.fullmatch(value))


def is_safe_market_file(value: Any) -> bool:
    if type(value) is not str:
        return False
    v = value.strip()
    if not v or any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in v):
        return False
    if v.startswith("https://"):
        try:
            parsed = urlsplit(v)
        except ValueError:
            return False
        return bool(parsed.hostname)
    if v.startswith(("/", "\\")) or "\\" in v or ":" in v or "://" in v:
        return False
    parts = v.split("/")
    return not any(part in ("", ".", "..") for part in parts)


def active_index_sources(mirror: Optional[bool] = None) -> List[Tuple[str, str]]:
    is_mirror = use_china_mirror() if mirror is None else bool(mirror)
    if is_mirror:
        return [
            (GITEE_INDEX_RAW, "raw"),
            (GITEE_INDEX_API, "gitee_api"),
            *INDEX_SOURCES,
        ]
    return list(INDEX_SOURCES)


def plugin_download_urls(file_value: str, *, mirror: Optional[bool] = None) -> List[str]:
    v = str(file_value or "").strip()
    if not is_safe_market_file(v):
        raise ValueError(f"Unsafe marketplace plugin file path or URL: {file_value!r}")
    if v.startswith("https://"):
        return [v]
    is_mirror = use_china_mirror() if mirror is None else bool(mirror)
    if is_mirror:
        return [GITEE_RAW_PLUGIN_BASE + v, CDN_PLUGIN_BASE + v, RAW_PLUGIN_BASE + v]
    return [CDN_PLUGIN_BASE + v, RAW_PLUGIN_BASE + v]


# ---------------------------------------------------------------------------
# Headless PluginManager fallback (used only when PySide6 is not installed)
# ---------------------------------------------------------------------------

class HeadlessFlowBenchPlugin:
    id = "unknown"
    name = "Unnamed Plugin"
    version = "1.0"
    author = ""
    description = ""
    icon = ""
    category = ""
    api_version = PLUGIN_API_VERSION

    def on_load(self, ctx: "HeadlessPluginContext"):
        pass

    def on_unload(self):
        pass

    def create_widget(self, parent):
        return None

    def page_title(self):
        t = getattr(self, "title", None)
        return _i18n_text(t) if t else _i18n_text(self.name)

    def on_test_start(self, configs):
        pass

    def on_test_end(self, report):
        pass


class HeadlessPluginContext:
    def __init__(self, pid: str, manager: "HeadlessPluginManager", app_version: str):
        self.plugin_id = pid
        self._manager = manager
        self.app_version = app_version
        self.logger = log

    @staticmethod
    def tr(zh: str, en: str) -> str:
        return L(zh, en)

    def get(self, key: str, default: Any = None) -> Any:
        data = settings.plugin_data or {}
        return data.get(self.plugin_id, {}).get(key, default)

    def set(self, key: str, value: Any) -> None:
        with settings._lock:
            data = dict(settings.plugin_data or {})
            slot = dict(data.get(self.plugin_id, {}))
            slot[key] = value
            data[self.plugin_id] = slot
            settings.set("plugin_data", data)

    def register_protocol(self, name: str, handler) -> None:
        self._manager._register_protocol(self.plugin_id, name, handler)

    def register_exporter(self, label, callback) -> None:
        self._manager._register_exporter(self.plugin_id, label, callback)

    def register_target_provider(self, label, callback) -> None:
        self._manager._register_target_provider(self.plugin_id, label, callback)

    def subscribe_metrics(self, callback) -> None:
        self._manager._subscribe_metrics(self.plugin_id, callback)


class _HeadlessPluginRecord:
    def __init__(self, path: str):
        self.path = path
        self.plugin: Any = None
        self.error: Optional[str] = None
        self._meta: Dict[str, Any] = {}

    def _cache_meta(self) -> None:
        p = self.plugin
        if p is None:
            return
        self._meta = {
            "name": getattr(p, "name", ""),
            "version": getattr(p, "version", ""),
            "author": getattr(p, "author", ""),
            "description": getattr(p, "description", ""),
            "icon": getattr(p, "icon", ""),
        }

    @property
    def pid(self) -> str:
        d = os.path.dirname(self.path)
        root = plugins_dir()
        if os.path.dirname(d) == root:
            return os.path.basename(d)
        return os.path.splitext(os.path.basename(self.path))[0]

    @property
    def disabled(self) -> bool:
        return self.pid in set(settings.plugins_disabled or [])

    @property
    def state(self) -> str:
        if self.disabled:
            return "disabled"
        if self.error:
            return "error"
        return "loaded" if self.plugin else "unloaded"

    @property
    def display_name(self):
        return self.plugin.name if self.plugin is not None else self._meta.get("name", self.pid)

    @property
    def display_version(self):
        return self.plugin.version if self.plugin is not None else self._meta.get("version", "")

    @property
    def display_author(self):
        return self.plugin.author if self.plugin is not None else self._meta.get("author", "")

    @property
    def display_description(self):
        return self.plugin.description if self.plugin is not None else self._meta.get("description", "")


class HeadlessPluginManager:
    """Zero-Qt mirror of ``app.services.plugins.PluginManager``."""

    def __init__(self, app_version: str = APP_VERSION):
        self._app_version = app_version
        self._records: List[_HeadlessPluginRecord] = []
        self._protocols: Dict[str, Dict[str, Any]] = {}
        self._exporters: Dict[str, Dict[str, Any]] = {}
        self._target_providers: Dict[str, Dict[str, Any]] = {}
        self._metric_subs: List[Dict[str, Any]] = []
        self.discover()

    def _register_protocol(self, pid: str, name: str, handler) -> None:
        key = str(name).strip().upper()
        if key:
            self._protocols[key] = {"pid": pid, "fn": handler}

    def _register_exporter(self, pid: str, label, callback) -> None:
        self._exporters[f"{pid}::{id(callback)}"] = {"pid": pid, "label": label, "fn": callback}

    def _register_target_provider(self, pid: str, label, callback) -> None:
        self._target_providers[f"{pid}::{id(callback)}"] = {"pid": pid, "label": label, "fn": callback}

    def _subscribe_metrics(self, pid: str, callback) -> None:
        self._metric_subs.append({"pid": pid, "fn": callback})

    def _cleanup_registrations(self, pid: str) -> None:
        self._protocols = {k: v for k, v in self._protocols.items() if v["pid"] != pid}
        self._exporters = {k: v for k, v in self._exporters.items() if v["pid"] != pid}
        self._target_providers = {k: v for k, v in self._target_providers.items() if v["pid"] != pid}
        self._metric_subs = [s for s in self._metric_subs if s["pid"] != pid]

    def protocol_names(self) -> List[str]:
        return sorted(self._protocols.keys())

    def protocol_handler(self, name: str):
        ent = self._protocols.get(str(name).strip().upper())
        return ent["fn"] if ent else None

    def exporters(self):
        return [(_i18n_text(v["label"]), v["fn"]) for v in self._exporters.values()]

    def target_providers(self):
        return [(_i18n_text(v["label"]), v["fn"]) for v in self._target_providers.values()]

    def notify_test_start(self, configs) -> None:
        for rec in self._records:
            if rec.plugin is not None:
                try:
                    rec.plugin.on_test_start(configs)
                except Exception as exc:
                    log.error(f"Plugin on_test_start failed: {rec.pid}: {exc}")

    def notify_test_end(self, report) -> None:
        for rec in self._records:
            if rec.plugin is not None:
                try:
                    rec.plugin.on_test_end(report)
                except Exception as exc:
                    log.error(f"Plugin on_test_end failed: {rec.pid}: {exc}")

    def dispatch_metrics(self, snapshot: dict) -> None:
        for sub in list(self._metric_subs):
            try:
                sub["fn"](snapshot)
            except Exception as exc:
                log.error(f"Plugin metrics callback failed: {exc}")

    def discover(self):
        old = {r.pid: r for r in self._records}
        self._records = []
        seen_pids = set()
        root = plugins_dir()
        try:
            entries = sorted(os.listdir(root))
        except OSError:
            entries = []
        for entry in entries:
            path = os.path.join(root, entry)
            main_py = None
            if os.path.isfile(path) and entry.lower().endswith(".py") and entry.lower() != "__init__.py":
                main_py = path
            elif os.path.isdir(path) and os.path.isfile(os.path.join(path, "main.py")):
                main_py = os.path.join(path, "main.py")
            if main_py:
                fresh = _HeadlessPluginRecord(main_py)
                if fresh.pid in seen_pids:
                    continue
                seen_pids.add(fresh.pid)
                prev = old.pop(fresh.pid, None)
                if prev is not None:
                    prev.path = fresh.path
                    self._records.append(prev)
                else:
                    self._records.append(fresh)
        return self._records

    def records(self):
        return list(self._records)

    def record(self, pid: str):
        for r in self._records:
            if r.pid == pid:
                return r
        return None

    def load_all(self) -> int:
        n = 0
        for rec in self.records():
            if self.load(rec):
                n += 1
        return n

    def load(self, rec: _HeadlessPluginRecord) -> bool:
        if rec.plugin is not None or rec.disabled:
            return rec.plugin is not None
        pid = rec.pid
        rec.error = None
        try:
            mod_name = f"flowbench_plugin_{pid}"
            spec = importlib.util.spec_from_file_location(mod_name, rec.path)
            mod = importlib.util.module_from_spec(spec)
            mod.__dict__["FlowBenchPlugin"] = HeadlessFlowBenchPlugin
            mod.__dict__["NetPulsePlugin"] = HeadlessFlowBenchPlugin
            mod.__dict__["PluginContext"] = HeadlessPluginContext
            sys.modules[mod_name] = mod
            spec.loader.exec_module(mod)
            cls = None
            for obj in vars(mod).values():
                if (isinstance(obj, type) and issubclass(obj, HeadlessFlowBenchPlugin)
                        and obj is not HeadlessFlowBenchPlugin and obj.__module__ == mod.__name__):
                    cls = obj
            if cls is None:
                raise RuntimeError(f"no FlowBenchPlugin subclass found in {os.path.basename(rec.path)}")
            plugin = cls()
            plugin.id = pid
            plugin.on_load(HeadlessPluginContext(pid, self, self._app_version))
            rec.plugin = plugin
            rec._cache_meta()
            log.info(L(f"插件已加载：{pid}", f"Plugin loaded: {pid}"))
            return True
        except Exception as exc:
            rec.error = f"{exc}"
            self._cleanup_registrations(pid)
            mod_prefix = f"flowbench_plugin_{pid}"
            for key in list(sys.modules.keys()):
                if key == mod_prefix or key.startswith(mod_prefix + "."):
                    del sys.modules[key]
            log.error(f"Plugin load failed: {pid} — {exc}\n{traceback.format_exc(limit=3)}")
            return False

    def unload(self, pid: str) -> bool:
        rec = self.record(pid)
        if rec is None or rec.plugin is None:
            return False
        try:
            rec.plugin.on_unload()
        except Exception:
            pass
        rec.plugin = None
        self._cleanup_registrations(pid)
        mod_prefix = f"flowbench_plugin_{pid}"
        for key in list(sys.modules.keys()):
            if key == mod_prefix or key.startswith(mod_prefix + "."):
                del sys.modules[key]
        log.info(L(f"插件已卸载：{pid}", f"Plugin unloaded: {pid}"))
        return True

    def set_enabled(self, pid: str, enabled: bool) -> bool:
        with settings._lock:
            dis = set(settings.plugins_disabled or [])
            if enabled:
                dis.discard(pid)
            else:
                dis.add(pid)
            if not settings.set("plugins_disabled", sorted(dis)):
                return False
        if not enabled:
            self.unload(pid)
            return True
        rec = self.record(pid)
        if rec and rec.plugin is None:
            return self.load(rec)
        return True

    def reload(self, pid: str) -> bool:
        rec = self.record(pid)
        if rec is None:
            return False
        self.unload(pid)
        self.discover()
        rec = self.record(pid)
        return self.load(rec) if rec else False

    def import_from(self, src: str) -> Tuple[bool, str]:
        src = os.path.abspath(os.path.expanduser(str(src)))
        if not os.path.exists(src):
            return False, "Source path not found"
        root = plugins_dir()
        base = os.path.basename(src.rstrip("\\/"))
        if not base or base in (".", ".."):
            return False, "Invalid plugin path"

        is_dir = os.path.isdir(src)
        if is_dir:
            if not os.path.isfile(os.path.join(src, "main.py")):
                return False, "Folder plugin must contain main.py"
        else:
            if not src.lower().endswith(".py"):
                return False, "Only .py plugin files supported"
            if base.lower() == "__init__.py":
                return False, "Invalid plugin path"

        dst = os.path.join(root, base)
        target_pid = os.path.splitext(base)[0] if not is_dir else base
        existing = self.record(target_pid)
        if existing is not None and existing.plugin is not None:
            self.unload(target_pid)
        try:
            if is_dir:
                if os.path.normcase(src) != os.path.normcase(os.path.abspath(dst)):
                    if os.path.exists(dst):
                        shutil.rmtree(dst)
                    shutil.copytree(src, dst)
                alt_file = os.path.join(root, f"{target_pid}.py")
                if os.path.isfile(alt_file):
                    os.remove(alt_file)
            else:
                if os.path.normcase(src) != os.path.normcase(os.path.abspath(dst)):
                    shutil.copy2(src, dst)
                alt_dir = os.path.join(root, target_pid)
                if os.path.isdir(alt_dir) and os.path.isfile(os.path.join(alt_dir, "main.py")):
                    shutil.rmtree(alt_dir)
        except Exception as exc:
            return False, f"Copy failed: {exc}"
        dis = set(settings.plugins_disabled or [])
        if target_pid in dis:
            dis.discard(target_pid)
            settings.set("plugins_disabled", sorted(dis))
        self.discover()
        rec = self.record(target_pid)
        if rec is None:
            return False, "Plugin record not found"
        if self.load(rec):
            return True, f"Plugin imported: {base}"
        return False, f"Imported but failed to load: {rec.error or 'unknown error'}"

    def remove(self, pid: str) -> bool:
        rec = self.record(pid)
        if rec is None:
            return False
        self.unload(pid)
        root = plugins_dir()
        d = os.path.dirname(rec.path)
        target = d if os.path.dirname(d) == root else rec.path
        try:
            if os.path.isdir(target):
                shutil.rmtree(target)
            else:
                os.remove(target)
            icon_f = os.path.join(root, f"{pid}.icon.png")
            if os.path.isfile(icon_f):
                os.remove(icon_f)
        except Exception as exc:
            log.error(f"Plugin remove failed: {pid} — {exc}")
            return False
        self.discover()
        return True


def get_plugin_manager(app_version: str = APP_VERSION, auto_load: bool = True):
    """Return the live Qt ``plugin_manager`` if available, else a headless one."""
    try:
        from app.services.plugins import plugin_manager
        if auto_load:
            plugin_manager.discover()
            plugin_manager.load_all()
        return plugin_manager
    except Exception:
        mgr = HeadlessPluginManager(app_version=app_version)
        if auto_load:
            mgr.load_all()
        return mgr


# ---------------------------------------------------------------------------
# Synchronous Marketplace Helpers (zero-Qt)
# ---------------------------------------------------------------------------

def _cache_file() -> str:
    return os.path.join(os.path.dirname(plugins_dir()), "market_cache.json")


def _stats_file() -> str:
    return os.path.join(os.path.dirname(plugins_dir()), "market_stats.json")


def parse_market_index(data: Any) -> Optional[List[Dict[str, Any]]]:
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
        return None
    out = []
    for entry in data["plugins"]:
        if not isinstance(entry, dict):
            continue
        pid = entry.get("id")
        file_val = entry.get("file")
        digest = str(entry.get("sha256") or "")
        if (not is_valid_market_plugin_id(pid)
                or not is_safe_market_file(file_val)
                or re.fullmatch(r"[0-9a-fA-F]{64}", digest) is None):
            continue
        out.append(entry)
    return out


def fetch_marketplace_index(use_cache_only: bool = False) -> Tuple[List[Dict[str, Any]], bool]:
    """Return ``(entries, from_cache)`` from Gitee/GitHub API / raw / local cache."""
    if not use_cache_only:
        token = str(settings.github_token or "").strip()
        for url, kind in active_index_sources():
            try:
                headers = {"Cache-Control": "no-cache"}
                target_url = url
                if kind == "api":
                    headers["Accept"] = "application/vnd.github+json"
                    if token:
                        headers["Authorization"] = f"Bearer {token}"
                    status, raw = _http_get_bytes(target_url, headers=headers)
                    if status == 401 and token:
                        headers.pop("Authorization", None)
                        status, raw = _http_get_bytes(target_url, headers=headers)
                    if status >= 400:
                        continue
                    payload = json.loads(raw.decode("utf-8"))
                    text = base64.b64decode(payload["content"]).decode("utf-8")
                elif kind == "gitee_api":
                    headers["Accept"] = "application/json"
                    status, raw = _http_get_bytes(target_url, headers=headers)
                    if status >= 400:
                        continue
                    payload = json.loads(raw.decode("utf-8"))
                    text = base64.b64decode(payload["content"]).decode("utf-8")
                else:
                    bust = f"{url}{'&' if '?' in url else '?'}cachebust={time.time_ns()}"
                    status, raw = _http_get_bytes(bust, headers=headers)
                    if status >= 400:
                        continue
                    text = raw.decode("utf-8")
                data = json.loads(text)
                entries = parse_market_index(data)
                if entries is not None:
                    try:
                        with open(_cache_file(), "w", encoding="utf-8") as fh:
                            json.dump(data, fh, ensure_ascii=False, indent=2)
                    except OSError:
                        pass
                    return entries, False
            except Exception:
                continue

    try:
        with open(_cache_file(), "r", encoding="utf-8") as fh:
            entries = parse_market_index(json.load(fh))
        if entries is not None:
            return entries, True
    except Exception:
        pass
    raise RuntimeError("Could not fetch marketplace index and no local cache is available")


def fetch_marketplace_install_counts(refresh: bool = False) -> Dict[str, int]:
    """Return 30-day jsDelivr install counts per repository plugin file."""
    if use_china_mirror():
        return {}
    saved_counts: Optional[Dict[str, int]] = None
    saved_fetched = 0.0
    try:
        with open(_stats_file(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data.get("counts"), dict):
            saved_counts = {str(k): int(v) for k, v in data["counts"].items() if int(v) > 0}
            saved_fetched = float(data.get("fetched") or 0)
    except Exception:
        pass
    if not refresh and saved_counts is not None and 0 <= time.time() - saved_fetched < STATS_MAX_AGE:
        return saved_counts
    try:
        status, raw = _http_get_bytes(f"{STATS_API}/versions?period=month&limit=100")
        if status >= 400:
            raise RuntimeError(f"HTTP {status}")
        versions = json.loads(raw.decode("utf-8"))
        if not isinstance(versions, list):
            raise ValueError("bad stats format")

        def hits(item: Any) -> int:
            try:
                return max(0, int((item.get("hits") or {}).get("total") or 0))
            except Exception:
                return 0

        valid = [v for v in versions if isinstance(v, dict) and hits(v) > 0
                 and _STATS_VERSION_RE.fullmatch(str(v.get("version") or ""))]
        valid.sort(key=hits, reverse=True)
        counts: Dict[str, int] = {}
        for ver in valid[:10]:
            st2, raw2 = _http_get_bytes(f"{STATS_API}@{ver['version']}/files?period=month&limit=100")
            if st2 >= 400:
                continue
            files = json.loads(raw2.decode("utf-8"))
            if not isinstance(files, list):
                continue
            for item in files:
                name = item.get("name") if isinstance(item, dict) else None
                if isinstance(name, str) and name.startswith("/marketplace/") and name.endswith(".py"):
                    key = name[len("/marketplace/"):]
                    counts[key] = counts.get(key, 0) + hits(item)
        counts = {k: v for k, v in counts.items() if v > 0}
        try:
            with open(_stats_file(), "w", encoding="utf-8") as fh:
                json.dump({"fetched": time.time(), "counts": counts}, fh, ensure_ascii=False, indent=2)
        except OSError:
            pass
        return counts
    except Exception:
        return saved_counts or {}


def installed_plugin_state(entry: Dict[str, Any], manager: Any) -> str:
    rec = manager.record(str(entry.get("id") or ""))
    if rec is None:
        return "absent"
    if rec.disabled:
        return "disabled"
    local_ver = getattr(rec.plugin, "version", None) if rec.plugin is not None else rec.display_version
    return "same" if _ver_tuple(str(local_ver or "0")) >= _ver_tuple(str(entry.get("version") or "0")) else "update"


def download_and_install_market_plugin(
    entry: Dict[str, Any],
    manager: Any,
    importer=None,
) -> Dict[str, Any]:
    """Download a marketplace plugin, verify its SHA-256 checksum, and import it."""
    pid = str(entry.get("id") or "")
    if not is_valid_market_plugin_id(pid):
        raise ValueError(f"Invalid marketplace plugin id: {pid!r}")
    expect = str(entry.get("sha256") or "").strip().lower()
    if re.fullmatch(r"[0-9a-f]{64}", expect) is None:
        raise ValueError("Marketplace entry has missing or invalid sha256")
    file_val = str(entry.get("file") or "").strip()
    if not file_val:
        raise ValueError("Marketplace entry has missing file")

    content: Optional[bytes] = None
    last_err = "download failed"
    used_url = ""
    for url in plugin_download_urls(file_val):
        try:
            status, data = _http_get_bytes(url, max_bytes=_MAX_PLUGIN_BYTES)
            if status >= 400:
                last_err = f"HTTP {status}"
                continue
        except Exception as exc:
            last_err = str(exc)
            continue
        got = hashlib.sha256(data).hexdigest()
        if got == expect:
            content = data
            used_url = url
            break
        last_err = f"sha256 mismatch: {got[:12]}... != {expect[:12]}..."

    if content is None:
        raise RuntimeError(f"Failed to download verified plugin '{pid}': {last_err}")

    tmp_dir = tempfile.mkdtemp(prefix="flowbench_mcp_market_")
    try:
        tmp_path = os.path.join(tmp_dir, f"{pid}.py")
        with open(tmp_path, "wb") as fh:
            fh.write(content)
        do_import = importer if callable(importer) else manager.import_from
        ok, message = do_import(tmp_path)
        if not ok:
            raise RuntimeError(message)
        return {
            "ok": True,
            "plugin_id": pid,
            "version": entry.get("version", ""),
            "bytes": len(content),
            "sha256": expect,
            "source_url": used_url,
            "message": message,
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
