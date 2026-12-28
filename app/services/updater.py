"""检查更新：查询 GitHub Releases 最新版本，发现新版时弹窗提示。

安装版（由 FlowBench 自带安装程序安装）可以在软件内下载新版安装包，
带进度条，下载完成后自动退出并交给安装程序完成更新、重新打开软件。
"""
import hashlib
import html
from html.parser import HTMLParser
import os
import re
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

import requests
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from app.services.mirror import (
    GITEE_LATEST_RELEASE_API,
    GITEE_LATEST_RELEASE_URL,
    GITEE_RELEASES_URL,
    GITEE_REPO,
    use_china_mirror,
)
from app.services.version import APP_VERSION

REPO = "Flowbench-Org/FlowBench"
LATEST_URL = f"https://github.com/{REPO}/releases/latest"
_API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"


def active_releases_url(mirror: bool = None) -> str:
    """返回当前启用的发布页地址（GitHub 或 Gitee 镜像）。"""
    is_mirror = use_china_mirror() if mirror is None else bool(mirror)
    return GITEE_RELEASES_URL if is_mirror else LATEST_URL

_keep_alive = []  # 防止后台检查器被 GC

SETUP_ASSET_RE = re.compile(r"^FlowBench-Setup-[0-9A-Za-z._-]+\.exe$", re.IGNORECASE)
INSTALL_MARKER = "FlowBench.install.json"   # written by flowbench_installer
DOWNLOAD_CHUNK = 256 * 1024


class DownloadError(Exception):
    pass


class DownloadCancelled(Exception):
    pass


class NoPublishedReleaseError(Exception):
    """Raised when the release source has no published release yet (e.g. Gitee 404)."""
    pass


def download_error_kind(exc: BaseException) -> str:
    """Sort a failed download into what the user can do about it."""
    if isinstance(exc, DownloadError):
        return "corrupt"            # wrong size or hash: the file was not kept
    if isinstance(exc, requests.HTTPError):
        return "http"
    # Checked before OSError: requests' exceptions derive from it.
    if isinstance(exc, requests.RequestException):
        return "network"
    if isinstance(exc, OSError):
        return "disk"
    return "other"


def pick_setup_asset(release: dict, *, allow_gitee: bool = False):
    """Return the installer asset of a GitHub or Gitee release, or None."""
    if not isinstance(release, dict):
        return None
    version = str(release.get("tag_name", "")).strip().lstrip("vV")
    candidates = []
    for asset in release.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name", ""))
        url = str(asset.get("browser_download_url", ""))
        parsed = urlparse(url)
        host_ok = parsed.hostname == "github.com" or (
            allow_gitee
            and parsed.hostname == "gitee.com"
            and parsed.path.lower().startswith(f"/{GITEE_REPO.lower()}/")
        )
        if SETUP_ASSET_RE.match(name) and parsed.scheme == "https" and host_ok:
            candidates.append(asset)
    if not candidates:
        return None
    candidates.sort(key=lambda a: version not in str(a.get("name", "")))
    asset = candidates[0]
    digest = str(asset.get("digest") or "")
    try:
        size = max(0, int(asset.get("size") or 0))
    except (TypeError, ValueError):
        size = 0
    return {"name": str(asset["name"]), "url": str(asset["browser_download_url"]),
            "size": size,
            "sha256": digest[7:].lower() if digest.lower().startswith("sha256:") else ""}


def managed_install_dir():
    """Install folder when running from FlowBench's own installer, else None."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    folder = Path(sys.executable).resolve().parent
    return folder if (folder / INSTALL_MARKER).is_file() else None


def can_self_update(info: dict) -> bool:
    """Download-and-install works for the packaged Windows app with a setup asset."""
    return bool(info.get("asset")) and sys.platform == "win32" and getattr(sys, "frozen", False)


def downloads_dir() -> Path:
    return Path(tempfile.gettempdir()) / "FlowBench" / "updates"


def setup_path_for(tag: str) -> Path:
    safe = re.sub(r"[^0-9A-Za-z._-]", "", str(tag).lstrip("vV")) or "latest"
    return downloads_dir() / f"FlowBench-Setup-{safe}.exe"


def cleanup_downloads(current: str = APP_VERSION, folder=None) -> None:
    """Delete downloaded installers for versions that are no longer newer."""
    folder = Path(folder) if folder else downloads_dir()
    try:
        entries = list(folder.iterdir())
    except OSError:
        return
    for entry in entries:
        match = re.match(r"^FlowBench-Setup-(.+?)\.exe(?:\.[0-9a-f]{8})?(\.part)?$",
                         entry.name, re.IGNORECASE)
        if match and (match.group(2) or not is_newer(match.group(1), current)):
            try:
                entry.unlink()
            except OSError:
                pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verified_download(path: Path, size: int, sha256: str) -> bool:
    try:
        if not path.is_file():
            return False
        actual_size = path.stat().st_size
        if size:
            if actual_size != size:
                return False
        elif actual_size <= 0:
            return False
        return not sha256 or _sha256(path) == sha256.lower()
    except OSError:
        return False


def download_file(url: str, dest: Path, size: int = 0, sha256: str = "",
                  progress=None, cancelled=None, session=None) -> Path:
    """Stream ``url`` to ``dest`` via a .part file, then verify size and hash."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Unique per attempt: a cancelled download may still be finishing its
    # last read when the user starts a new one.
    part = dest.with_name(f"{dest.name}.{secrets.token_hex(4)}.part")
    http = session or requests
    try:
        with http.get(url, stream=True, timeout=(10, 30),
                      headers={"Accept": "application/octet-stream"}) as resp:
            resp.raise_for_status()
            total = size or int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(part, "wb") as out:
                for block in resp.iter_content(DOWNLOAD_CHUNK):
                    if cancelled and cancelled():
                        raise DownloadCancelled()
                    if not block:
                        continue
                    out.write(block)
                    done += len(block)
                    if progress:
                        progress(done, total)
        if size and done != size:
            raise DownloadError(f"size mismatch: got {done} bytes, expected {size}")
        if sha256 and _sha256(part) != sha256.lower():
            raise DownloadError("SHA-256 mismatch")
        os.replace(part, dest)
        return dest
    except BaseException:
        try:
            part.unlink()
        except OSError:
            pass
        raise


def setup_command(setup: Path, install_dir, lang: str, theme: str, pid: int = None,
                  accent: str = ""):
    """Command line for the downloaded installer.

    A FlowBench-installed copy is updated in place (``--update``); anything
    else (e.g. an old Inno Setup install) gets the normal setup wizard, which
    migrates it.
    """
    if install_dir is None:
        return [str(setup)]
    command = [str(setup), "--update", "--pid", str(os.getpid() if pid is None else pid),
               "--dir", str(install_dir), "--lang", lang, "--theme", theme]
    if accent:
        command += ["--accent", accent]
    return command


def _ver_tuple(v: str):
    nums = []
    for part in v.strip().lstrip("vV").split("."):
        digits = ""
        for ch in part:
            if ch.isdigit():
                digits += ch
            else:
                break
        nums.append(int(digits) if digits else 0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def is_newer(latest: str, current: str = APP_VERSION) -> bool:
    try:
        return _ver_tuple(latest) > _ver_tuple(current)
    except Exception:
        return False


_TAG_PAGE_RE = re.compile(r"^/[^/]+/[^/]+/releases/tag/([^/?#]+)$")
_REPO_DOWNLOAD_PREFIX = f"/{REPO.lower()}/releases/download/"
_EXPANDED_ASSETS_URL = f"https://github.com/{REPO}/releases/expanded_assets/"
_LI_BLOCK_RE = re.compile(r"<li\b[^>]*>.*?</li>", re.IGNORECASE | re.DOTALL)
_HREF_RE = re.compile(r"""href\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.IGNORECASE)
_SHA256_INLINE_RE = re.compile(r"\bsha256:([0-9a-fA-F]{64})\b", re.IGNORECASE)
_HUMAN_SIZE_RE = re.compile(
    r">\s*([0-9]+(?:\.[0-9]+)?\s*(?:Bytes|B|KB|MB|GB))\s*<", re.IGNORECASE
)
_SHA256SUM_NAME_RE = re.compile(r"^SHA256SUMS[0-9A-Za-z._-]*\.txt$", re.IGNORECASE)
_SHA256SUM_LINE_RE = re.compile(r"^\s*([0-9a-fA-F]{64})\s+\*?(\S+)\s*$")


def latest_tag_from_page(http=requests):
    """The newest release's tag, read from where ``/releases/latest`` leads.

    This page is not counted against the GitHub API's limit of 60 requests an
    hour.
    """
    r = http.head(LATEST_URL, allow_redirects=True, timeout=8,
                  headers={"User-Agent": "FlowBench"})
    r.raise_for_status()
    final = urlparse(str(r.url))
    match = _TAG_PAGE_RE.match(final.path)
    if final.scheme != "https" or final.hostname != "github.com" or not match:
        raise ValueError("no published release")
    return unquote(match.group(1)), str(r.url)


def parse_sha256sums_text(text: str, filename: str) -> str:
    """Extract the 64-hex SHA-256 digest for ``filename`` from a SHA256SUMS file."""
    target = str(filename or "").strip().lower()
    if not target or not isinstance(text, str):
        return ""
    for line in text.splitlines():
        m = _SHA256SUM_LINE_RE.match(line)
        if not m:
            continue
        digest, name = m.group(1).lower(), m.group(2).strip()
        if name.lower() == target or Path(name).name.lower() == target:
            return digest
    return ""


def _resolve_github_download_href(href: str):
    """Validate a GitHub release asset href and return (filename, https_url) or None."""
    raw = html.unescape(str(href or "").strip())
    if not raw:
        return None
    if raw.startswith("/"):
        full_url = f"https://github.com{raw}"
    else:
        full_url = raw
    parsed = urlparse(full_url)
    if (parsed.scheme != "https"
            or parsed.hostname != "github.com"
            or not parsed.path.lower().startswith(_REPO_DOWNLOAD_PREFIX)):
        return None
    rel = parsed.path[len(_REPO_DOWNLOAD_PREFIX):]
    parts = [p for p in rel.split("/") if p]
    if len(parts) < 2:
        return None
    name = unquote(parts[-1])
    if "/" in name or "\\" in name or ".." in name:
        return None
    return name, full_url


def parse_expanded_assets_html(html_text: str, tag: str = ""):
    """Parse GitHub's ``/releases/expanded_assets/<tag>`` HTML fragment.

    Returns ``(asset_dict_or_None, sha256sums_url)``. The web fragment is not
    subject to the ``api.github.com`` 60 req/hr unauthenticated rate limit, so
    shared-IP/proxy users can still run in-app self-updates when the API returns 403.
    """
    if not isinstance(html_text, str) or not html_text:
        return None, ""
    version = str(tag or "").strip().lstrip("vV")
    candidates = []
    sha256sums_url = ""

    blocks = _LI_BLOCK_RE.findall(html_text)
    if not blocks:
        blocks = [html_text]

    seen_urls = set()
    for block in blocks:
        for match in _HREF_RE.finditer(block):
            href = match.group(1) or match.group(2)
            resolved = _resolve_github_download_href(href)
            if not resolved:
                continue
            name, full_url = resolved
            if _SHA256SUM_NAME_RE.match(name) and not sha256sums_url:
                sha256sums_url = full_url
                continue
            if not SETUP_ASSET_RE.match(name) or full_url in seen_urls:
                continue
            seen_urls.add(full_url)
            sha_match = _SHA256_INLINE_RE.search(block)
            size_match = _HUMAN_SIZE_RE.search(block)
            candidates.append({
                "name": name,
                "url": full_url,
                "size": 0,  # rounded display text is not exact bytes; Content-Length is used
                "size_text": size_match.group(1).strip() if size_match else "",
                "sha256": sha_match.group(1).lower() if sha_match else "",
            })

    if not candidates:
        return None, sha256sums_url
    candidates.sort(key=lambda a: (bool(version) and version not in a["name"], a["name"]))
    return candidates[0], sha256sums_url


class _ReleaseNotesHTMLParser(HTMLParser):
    """Convert GitHub's rendered ``div.markdown-body`` HTML back into clean Markdown."""

    _SKIP_TAGS = frozenset({"script", "style", "svg"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._in_body = False
        self._done = False
        self._div_depth = 0
        self._skip_depth = 0
        self._in_pre = False
        self._in_code = False
        self._in_blockquote = False
        self._list_stack = []   # list of [kind ('ul'|'ol'), counter]
        self._li_has_content = []  # stack tracking whether current <li> already emitted content
        self._link_stack = []   # list of (href_or_None, buf_list)
        self._in_table = False
        self._table_rows = []   # list of (is_header_row: bool, cells: list[str])
        self._current_row = None
        self._current_row_is_header = False
        self._in_cell = False
        self._cell_buf = []
        self._out = []

    def _active_buffer(self):
        if self._link_stack:
            return self._link_stack[-1][1]
        if self._in_cell:
            return self._cell_buf
        return self._out

    def _emit(self, text: str):
        if not text:
            return
        if self._li_has_content and text.strip():
            self._li_has_content[-1] = True
        self._active_buffer().append(text)

    def _flush_table(self):
        rows = self._table_rows
        self._table_rows = []
        if not rows:
            return
        col_count = max((len(cells) for _, cells in rows), default=0)
        if col_count == 0:
            return
        lines = []
        first_cells = rows[0][1]
        header = [first_cells[i] if i < len(first_cells) else "" for i in range(col_count)]
        lines.append("| " + " | ".join(header) + " |")
        lines.append("| " + " | ".join(["---"] * col_count) + " |")
        for _, cells in rows[1:]:
            padded = [cells[i] if i < len(cells) else "" for i in range(col_count)]
            lines.append("| " + " | ".join(padded) + " |")
        self._out.append("\n\n" + "\n".join(lines) + "\n\n")

    def handle_starttag(self, tag, attrs):
        if self._done:
            return
        t = tag.lower()
        attr_map = dict(attrs)
        if not self._in_body:
            if t == "div":
                classes = str(attr_map.get("class") or "").split()
                if "markdown-body" in classes:
                    self._in_body = True
                    self._div_depth = 1
            return

        if t == "div":
            self._div_depth += 1
        if t in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return

        if t == "table":
            self._in_table = True
            self._table_rows = []
            self._current_row = None
            return
        if self._in_table:
            if t == "tr":
                self._current_row = []
                self._current_row_is_header = False
                return
            if t in ("th", "td"):
                self._in_cell = True
                self._cell_buf = []
                if t == "th":
                    self._current_row_is_header = True
                return

        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(t[1])
            self._emit(f"\n\n{'#' * level} ")
        elif t == "p":
            if self._in_cell:
                if self._cell_buf:
                    self._emit(" ")
            elif self._li_has_content:
                # GitHub loose lists wrap item text in <li><p>...</p></li>.
                if self._li_has_content[-1]:
                    indent = "  " * len(self._list_stack)
                    self._emit(f"\n{indent}")
            elif self._in_blockquote:
                self._emit("\n> ")
            else:
                self._emit("\n\n")
        elif t == "br":
            self._emit(" " if self._in_cell else "\n")
        elif t == "hr":
            self._emit("\n\n---\n\n")
        elif t == "ul":
            self._list_stack.append(["ul", 0])
            if len(self._list_stack) == 1:
                self._emit("\n")
        elif t == "ol":
            self._list_stack.append(["ol", 0])
            if len(self._list_stack) == 1:
                self._emit("\n")
        elif t == "li":
            indent = "  " * max(0, len(self._list_stack) - 1)
            if self._list_stack and self._list_stack[-1][0] == "ol":
                self._list_stack[-1][1] += 1
                prefix = f"{self._list_stack[-1][1]}. "
            else:
                prefix = "- "
            self._active_buffer().append(f"\n{indent}{prefix}")
            self._li_has_content.append(False)
        elif t == "input":
            if str(attr_map.get("type") or "").lower() == "checkbox" and self._li_has_content:
                self._emit("[x] " if "checked" in attr_map else "[ ] ")
        elif t == "blockquote":
            self._in_blockquote = True
            self._emit("\n")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t in ("del", "s"):
            self._emit("~~")
        elif t == "pre":
            self._in_pre = True
            self._emit("\n\n```\n")
        elif t == "code":
            self._in_code = True
            if not self._in_pre:
                self._emit("`")
        elif t == "a":
            href = str(attr_map.get("href") or "").strip()
            safe = href if href.lower().startswith(("https://", "http://")) else None
            self._link_stack.append((safe, []))

    def handle_endtag(self, tag):
        if not self._in_body or self._done:
            return
        t = tag.lower()
        if t in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
            return
        if t == "div":
            self._div_depth -= 1
            if self._div_depth <= 0:
                self._in_body = False
                self._done = True
            return
        if self._skip_depth > 0:
            return

        if self._in_table:
            if t in ("th", "td") and self._in_cell:
                cell_text = "".join(self._cell_buf).strip().replace("|", "\\|")
                if self._current_row is not None:
                    self._current_row.append(cell_text)
                self._in_cell = False
                self._cell_buf = []
                return
            if t == "tr" and self._current_row is not None:
                if self._current_row:
                    self._table_rows.append((self._current_row_is_header, self._current_row))
                self._current_row = None
                return
            if t == "table":
                self._in_table = False
                self._in_cell = False
                self._current_row = None
                self._flush_table()
                return

        if t in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self._emit("\n")
        elif t == "p":
            if not self._in_cell and not self._li_has_content:
                self._emit("\n")
        elif t == "li":
            if self._li_has_content:
                self._li_has_content.pop()
        elif t in ("ul", "ol"):
            if self._list_stack:
                self._list_stack.pop()
            if not self._list_stack:
                self._emit("\n")
        elif t == "blockquote":
            self._in_blockquote = False
            self._emit("\n")
        elif t in ("strong", "b"):
            self._emit("**")
        elif t in ("em", "i"):
            self._emit("*")
        elif t in ("del", "s"):
            self._emit("~~")
        elif t == "code":
            if not self._in_pre:
                self._emit("`")
            self._in_code = False
        elif t == "pre":
            self._emit("\n```\n\n")
            self._in_pre = False
        elif t == "a" and self._link_stack:
            href, buf = self._link_stack.pop()
            label = "".join(buf).strip()
            if label and href:
                self._emit(f"[{label}]({href})")
            elif label:
                self._emit(label)

    def handle_data(self, data):
        if not self._in_body or self._done or self._skip_depth > 0:
            return
        if self._in_pre:
            self._emit(data)
            return
        text = re.sub(r"[ \t\r\n]+", " ", data)
        buf = self._active_buffer()
        if text == " " and (not buf or buf[-1].endswith(("\n", " "))):
            return
        if buf and buf[-1].endswith(("\n", " ")) and text.startswith(" "):
            text = text.lstrip(" ")
            if not text:
                return
        self._emit(text)

    def markdown(self) -> str:
        raw = "".join(self._out)
        lines = [line.rstrip() for line in raw.splitlines()]
        text = "\n".join(lines)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()


def extract_release_notes_from_html(html_text: str) -> str:
    """Extract release notes Markdown from a GitHub release tag HTML page."""
    if not isinstance(html_text, str) or "markdown-body" not in html_text:
        return ""
    parser = _ReleaseNotesHTMLParser()
    try:
        parser.feed(html_text)
        parser.close()
    except Exception:
        return ""
    return parser.markdown()


def fetch_release_details_from_web(tag: str, page_url: str, http=requests):
    """Best-effort fetch of installer asset & release notes from GitHub web pages.

    Used when ``api.github.com`` fails (e.g. HTTP 403 rate limit on shared proxy
    IPs). Never raises: returns ``(asset_or_None, notes_str)``.
    """
    headers = {"User-Agent": "FlowBench", "Accept": "text/html, */*;q=0.8"}
    asset = None
    notes = ""

    # 1. Fetch installer asset + SHA-256 from expanded_assets (not API rate-limited)
    try:
        assets_url = f"{_EXPANDED_ASSETS_URL}{quote(str(tag).strip(), safe='')}"
        r = http.get(assets_url, timeout=8, headers=headers)
        r.raise_for_status()
        text = getattr(r, "text", None)
        if isinstance(text, str) and text:
            asset, sha256sums_url = parse_expanded_assets_html(text, tag)
            if asset and not asset.get("sha256") and sha256sums_url:
                try:
                    sr = http.get(sha256sums_url, timeout=6,
                                  headers={"User-Agent": "FlowBench"})
                    sr.raise_for_status()
                    stext = getattr(sr, "text", None)
                    if isinstance(stext, str):
                        digest = parse_sha256sums_text(stext, asset["name"])
                        if digest:
                            asset["sha256"] = digest
                except Exception:
                    pass
    except Exception:
        asset = None

    # 2. Fetch release notes from the release tag page
    try:
        parsed = urlparse(str(page_url or ""))
        if parsed.scheme == "https" and parsed.hostname == "github.com":
            pr = http.get(page_url, timeout=8, headers=headers)
            pr.raise_for_status()
            ptext = getattr(pr, "text", None)
            if isinstance(ptext, str) and ptext:
                notes = extract_release_notes_from_html(ptext)
    except Exception:
        notes = ""

    return asset, notes


def _is_trusted_gitee_download_url(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    return (
        parsed.scheme == "https"
        and parsed.hostname == "gitee.com"
        and parsed.path.lower().startswith(f"/{GITEE_REPO.lower()}/")
    )


def _fetch_gitee_latest_release_web(http=requests) -> dict:
    """Fallback to Gitee's web ``/releases/latest`` endpoint when ``/api/v5`` is rate-limited.

    Gitee's unauthenticated REST API aggressively returns ``403 Forbidden (Rate Limit Exceeded)``
    on shared/NAT IPs, whereas ``https://gitee.com/<repo>/releases/latest`` with
    ``Accept: application/json`` returns structured release metadata (tag, Markdown
    description, and ``attach_files`` download URLs) without API rate limits.
    """
    headers = {"User-Agent": "FlowBench", "Accept": "application/json"}
    r = http.get(GITEE_LATEST_RELEASE_URL, timeout=8, headers=headers)
    if getattr(r, "status_code", None) == 404:
        raise NoPublishedReleaseError("Gitee mirror has no published release (404)")
    r.raise_for_status()

    tag = ""
    html_url = ""
    notes = ""
    asset = None
    sha256sums_url = ""

    final_url = str(getattr(r, "url", "") or "")
    final_parsed = urlparse(final_url)
    final_match = (
        _TAG_PAGE_RE.match(final_parsed.path)
        if final_parsed.scheme == "https" and final_parsed.hostname == "gitee.com"
        else None
    )

    data = None
    try:
        parsed_json = r.json()
        if isinstance(parsed_json, dict):
            data = parsed_json
    except Exception:
        data = None

    if data is not None:
        outer = data.get("release") if isinstance(data.get("release"), dict) else data
        tag_obj = outer.get("tag") if isinstance(outer.get("tag"), dict) else {}
        rel_obj = outer.get("release") if isinstance(outer.get("release"), dict) else outer
        tag = str(tag_obj.get("name") or rel_obj.get("tag_name") or "").strip()
        rel_path = str(rel_obj.get("path") or "").strip()
        if rel_path.startswith("/"):
            html_url = f"https://gitee.com{rel_path}"
        notes = str(rel_obj.get("description") or rel_obj.get("body") or "").strip()

        norm_assets = []
        for item in rel_obj.get("attach_files") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            dl = str(item.get("cli_download_url") or "").strip()
            if not dl:
                raw_dl = str(item.get("download_url") or "").strip()
                if raw_dl.startswith("/"):
                    dl = f"https://gitee.com{raw_dl}"
                else:
                    dl = raw_dl
            if not name or not dl:
                continue
            if _SHA256SUM_NAME_RE.match(name) and _is_trusted_gitee_download_url(dl) and not sha256sums_url:
                sha256sums_url = dl
            norm_assets.append({
                "name": name,
                "browser_download_url": dl,
                "size": item.get("size") or 0,
            })
        if tag and norm_assets:
            asset = pick_setup_asset({"tag_name": tag, "assets": norm_assets}, allow_gitee=True)

    if not tag and final_match:
        tag = unquote(final_match.group(1)).strip()
    if not tag:
        raise NoPublishedReleaseError("Gitee mirror returned no published release")

    if not html_url:
        html_url = final_url if final_match else f"{GITEE_RELEASES_URL}/tag/{tag}"

    newer = is_newer(tag)
    if asset and not asset.get("sha256") and sha256sums_url and newer:
        try:
            sr = http.get(sha256sums_url, timeout=6, headers={"User-Agent": "FlowBench"})
            sr.raise_for_status()
            stext = getattr(sr, "text", None)
            if isinstance(stext, str):
                digest = parse_sha256sums_text(stext, asset["name"])
                if digest:
                    asset["sha256"] = digest
        except Exception:
            pass

    return {
        "ok": True,
        "tag": tag,
        "url": html_url,
        "newer": newer,
        "asset": asset,
        "notes": notes,
        "mirror": True,
    }


def _fetch_gitee_latest_release(http=requests) -> dict:
    """Check Gitee mirror for the newest published release (does not fall back to Git tags)."""
    headers = {"User-Agent": "FlowBench", "Accept": "application/json"}
    try:
        r = http.get(GITEE_LATEST_RELEASE_API, timeout=8, headers=headers)
        if getattr(r, "status_code", None) == 404:
            raise NoPublishedReleaseError("Gitee mirror has no published release (404)")
        r.raise_for_status()
        d = r.json()
        if not isinstance(d, dict) or not str(d.get("tag_name") or "").strip():
            raise NoPublishedReleaseError("Gitee mirror returned no published release")
        tag = str(d.get("tag_name", "")).strip()
        html_url = str(d.get("html_url") or "").strip()
        if not html_url:
            html_url = f"{GITEE_RELEASES_URL}/tag/{tag}"
        return {
            "ok": True,
            "tag": tag,
            "url": html_url,
            "newer": is_newer(tag),
            "asset": pick_setup_asset(d, allow_gitee=True),
            "notes": str(d.get("body") or "").strip(),
            "mirror": True,
        }
    except NoPublishedReleaseError:
        raise
    except requests.HTTPError as api_error:
        resp = api_error.response
        if resp is not None and resp.status_code == 404:
            raise NoPublishedReleaseError("Gitee mirror has no published release (404)") from api_error
        try:
            return _fetch_gitee_latest_release_web(http)
        except NoPublishedReleaseError:
            raise
        except Exception:
            raise api_error
    except Exception as api_error:
        try:
            return _fetch_gitee_latest_release_web(http)
        except NoPublishedReleaseError:
            raise
        except Exception:
            raise api_error


def fetch_latest_release(http=requests, *, mirror: bool = None) -> dict:
    """Check GitHub (or Gitee when China mirror is enabled) for the newest release.

    The API gives the installer and Markdown release notes for an in-app update.
    When it fails, for example once its hourly IP limit is used up on shared
    proxy nodes, fall back to GitHub's release web pages (redirect +
    ``expanded_assets`` + release tag HTML) so in-app updates still work; if
    those do not yield an installer asset, fall back to opening the release page
    in the browser.
    """
    if use_china_mirror() if mirror is None else bool(mirror):
        return _fetch_gitee_latest_release(http)
    try:
        r = http.get(
            _API_URL,
            timeout=8,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "FlowBench"},
        )
        r.raise_for_status()
        d = r.json()
        tag = str(d.get("tag_name", ""))
        return {
            "ok": True,
            "tag": tag,
            "url": d.get("html_url") or LATEST_URL,
            "newer": is_newer(tag),
            "asset": pick_setup_asset(d),
            "notes": str(d.get("body") or "").strip(),
            "mirror": False,
        }
    except Exception as api_error:
        try:
            tag, url = latest_tag_from_page(http)
        except Exception:
            raise api_error
        newer = is_newer(tag)
        asset, notes = (None, "")
        if newer:
            asset, notes = fetch_release_details_from_web(tag, url, http)
        return {
            "ok": True,
            "tag": tag,
            "url": url,
            "newer": newer,
            "asset": asset,
            "notes": notes,
            "mirror": False,
        }


def check_error_kind(exc: BaseException) -> str:
    """Sort a failed update check: no_release, rate_limit, network or other."""
    if isinstance(exc, NoPublishedReleaseError):
        return "no_release"
    if isinstance(exc, requests.HTTPError):
        resp = exc.response
        if resp is not None and resp.status_code in (403, 429):
            remaining = str(resp.headers.get("X-RateLimit-Remaining", ""))
            body = ""
            try:
                raw_text = getattr(resp, "text", "")
                if isinstance(raw_text, str):
                    body = raw_text[:512].lower()
            except Exception:
                body = ""
            if remaining == "0" or "rate limit" in str(exc).lower() or "rate limit" in body:
                return "rate_limit"
        return "other"
    if isinstance(exc, requests.RequestException):
        return "network"
    return "other"


def _check_failure_text(kind: str, L, *, mirror: bool = False) -> str:
    if mirror:
        if kind == "no_release":
            return L("Gitee 镜像暂未发布发行版，请前往发布页查看或关闭中国大陆镜像。",
                     "No release has been published on the Gitee mirror yet. Open the release page or disable the Mainland China mirror.")
        if kind == "rate_limit":
            return L("Gitee 镜像暂时限制了查询次数，请过一会儿再试，或者打开发布页查看。",
                     "Gitee mirror is limiting requests for now. Try again later, or open the release page.")
        if kind == "network":
            return L("连不上 Gitee 镜像，请检查网络设置。",
                     "Could not reach the Gitee mirror. Check your network settings.")
        return L("Gitee 镜像返回了意外的结果，请稍后再试。",
                 "Gitee mirror sent an unexpected reply. Try again later.")
    if kind == "rate_limit":
        return L("GitHub 暂时限制了查询次数，请过一会儿再试，或者打开发布页查看。",
                 "GitHub is limiting requests for now. Try again later, or open the release page.")
    if kind == "network":
        return L("连不上 GitHub，请检查网络或代理设置。",
                 "Could not reach GitHub. Check your network or proxy settings.")
    return L("GitHub 返回了意外的结果，请稍后再试。",
             "GitHub sent an unexpected reply. Try again later.")


class _Checker(QObject):
    done = Signal(dict)

    def go(self):
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        cleanup_downloads()
        mirror = use_china_mirror()
        try:
            self.done.emit(fetch_latest_release(mirror=mirror))
        except Exception as e:
            self.done.emit({
                "ok": False,
                "error": str(e),
                "kind": check_error_kind(e),
                "mirror": mirror,
            })


def check_for_updates(parent=None, manual: bool = False, on_finished=None):
    """后台检查 GitHub 最新 Release。

    manual=False（启动自动检查）：仅在有新版本且未跳过时弹窗；
    manual=True（设置页手动检查）：无论结果都给出提示。
    on_finished: 检查完成后的回调（无论成功失败）。
    """
    from app.ui.i18n import L
    from app.services.settings import settings

    # 自动检查：如果用户关闭了自动检查，直接返回
    if not manual and not settings.auto_check_updates:
        if on_finished:
            try:
                on_finished()
            except Exception:
                pass
        return

    c = _Checker()
    _keep_alive.append(c)

    def on_done(d):
        try:
            try:
                _keep_alive.remove(c)
            except ValueError:
                pass
            try:
                if not d.get("ok"):
                    if manual:
                        _show_check_failure(parent, d, L)
                elif d.get("newer"):
                    _notify_settings_update(parent, d)
                    # 自动检查时，如果该版本已被用户跳过，不再弹窗
                    if not manual and settings.skip_version == d["tag"]:
                        pass
                    else:
                        _show_update_dialog(parent, d["tag"], d["url"], L, d)
                elif manual:
                    from qfluentwidgets import InfoBar
                    if d.get("mirror"):
                        up_to_date = L(
                            f"当前版本 v{APP_VERSION}，与 Gitee 镜像最新版本一致。",
                            f"You are on the latest version (v{APP_VERSION}) on the Gitee mirror.",
                        )
                    else:
                        up_to_date = L(
                            f"当前版本 v{APP_VERSION}，与 GitHub 最新版本一致。",
                            f"You are on the latest version (v{APP_VERSION}).",
                        )
                    InfoBar.success(L("已是最新版本", "Up to date"),
                                    up_to_date,
                                    parent=parent, duration=4000)
            except Exception:
                import traceback
                traceback.print_exc()
        finally:
            if on_finished:
                try:
                    on_finished()
                except Exception:
                    pass

    c.done.connect(on_done)
    c.go()


def _show_check_failure(parent, result, L):
    """A short reason plus a link to the release page; the raw error is the tooltip."""
    from PySide6.QtCore import Qt
    from qfluentwidgets import HyperlinkButton, InfoBar, InfoBarIcon, InfoBarPosition
    from app.ui import info_bar_fit
    info_bar_fit.install()
    mirror = bool(result.get("mirror"))
    bar = InfoBar(InfoBarIcon.ERROR, L("检查更新失败", "Update check failed"),
                  _check_failure_text(result.get("kind", "other"), L, mirror=mirror),
                  Qt.Horizontal, True, 8000, InfoBarPosition.TOP_RIGHT, parent)
    bar.setToolTip(str(result.get("error", "")))
    # The browser may get through where the app cannot (proxy, VPN), and the
    # link must be in place before the bar is shown and positioned.
    bar.addWidget(HyperlinkButton(active_releases_url(mirror), L("打开发布页", "Open release page"), bar))
    bar.show()
    return bar


def format_version_tag(tag: str) -> str:
    clean = str(tag or "").strip().lstrip("vV")
    return f"v{clean}" if clean else str(tag or "").strip()


def version_badge_stylesheet(dark: bool, *, clickable: bool = False) -> str:
    """Crisp blue rounded-outline pill style for highlighting new version numbers."""
    if dark:
        fg = "#8AB4F8"
        bg = "rgba(23, 43, 77, 0.85)"
        bg_hover = "rgba(33, 60, 104, 0.95)"
        border = "rgba(138, 180, 248, 0.82)"
    else:
        fg = "#0B57D0"
        bg = "rgba(232, 240, 254, 0.80)"
        bg_hover = "rgba(211, 227, 253, 0.95)"
        border = "rgba(11, 87, 208, 0.78)"
    selector = "QPushButton" if clickable else "QLabel"
    hover_rule = (
        f" {selector}:hover {{ background-color: {bg_hover}; }}"
        if clickable else ""
    )
    return (
        f"{selector} {{"
        f" color: {fg};"
        f" background-color: {bg};"
        f" border: 1.5px solid {border};"
        f" border-radius: 11px;"
        f" min-height: 18px;"
        f" padding: 2px 10px;"
        f" font-size: 12px;"
        f" font-weight: 600;"
        f"}}{hover_rule}"
    )


def _make_update_dialog(parent, tag, url, L, info=None):
    import shiboken6
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
    from qfluentwidgets import (CaptionLabel, CheckBox, MessageBoxBase,
                                SubtitleLabel, TextBrowser, isDarkTheme, qconfig)
    from app.ui.markdown_render import is_safe_external_url, markdown_to_html

    info = info or {}
    self_update = can_self_update(info)
    notes = str(info.get("notes") or "").strip()
    asset = info.get("asset") if isinstance(info.get("asset"), dict) else None

    box = MessageBoxBase(parent)
    box.viewLayout.setSpacing(10)

    # Header row: title + optional release page link
    header_row = QHBoxLayout()
    header_row.setContentsMargins(0, 0, 0, 0)
    header_row.setSpacing(8)
    title = SubtitleLabel(L("发现新版本", "Update available"), box)
    header_row.addWidget(title)
    header_row.addStretch(1)

    mirror = bool(info.get("mirror")) if "mirror" in info else use_china_mirror()
    page_url = url or active_releases_url(mirror)
    open_page_btn = QPushButton(L("打开发布页", "Open release page"), box)
    open_page_btn.setCursor(Qt.PointingHandCursor)
    open_page_btn.setFlat(True)
    open_page_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(page_url)))
    header_row.addWidget(open_page_btn, 0, Qt.AlignVCenter)
    box.viewLayout.addLayout(header_row)

    # Version summary card: vCurrent -> [blue pill vNew] + asset info
    ver_card = QFrame(box)
    ver_card.setObjectName("updateVersionCard")
    vc_layout = QVBoxLayout(ver_card)
    vc_layout.setContentsMargins(12, 9, 12, 9)
    vc_layout.setSpacing(4)

    ver_row = QHBoxLayout()
    ver_row.setContentsMargins(0, 0, 0, 0)
    ver_row.setSpacing(8)

    old_ver = QLabel(f"v{APP_VERSION}", ver_card)
    arrow_lbl = QLabel("→", ver_card)
    new_badge = QLabel(format_version_tag(tag), ver_card)
    new_badge.setObjectName("newVersionBadge")

    ver_row.addWidget(old_ver)
    ver_row.addWidget(arrow_lbl)
    ver_row.addWidget(new_badge)
    ver_row.addStretch(1)
    vc_layout.addLayout(ver_row)

    asset_lbl = None
    if asset and asset.get("name"):
        size_bytes = int(asset.get("size") or 0)
        size_text = str(asset.get("size_text") or "").strip()
        size_part = (
            f" · {_format_mb(size_bytes)}" if size_bytes > 0
            else (f" · {size_text}" if size_text else "")
        )
        asset_lbl = QLabel(f"{asset['name']}{size_part}", ver_card)
        asset_lbl.setWordWrap(True)
        vc_layout.addWidget(asset_lbl)

    box.viewLayout.addWidget(ver_card)

    ctrl = find_update_controller(parent)
    same_tag = bool(
        ctrl is not None
        and format_version_tag(ctrl.tag) == format_version_tag(tag)
    )
    already_ready = bool(self_update and same_tag and ctrl.state == UPDATE_STATE_READY)
    already_downloading = bool(self_update and same_tag and ctrl.state == UPDATE_STATE_DOWNLOADING)

    # Action hint
    if already_ready:
        hint_text = L(
            "新版安装包已在后台下载完成，点“重启以更新”将立即安装并重新打开 FlowBench。",
            "The update is already downloaded in the background. Click Restart to update now.",
        )
    elif already_downloading:
        hint_text = L(
            "正在后台下载更新包，可点“查看进度”打开下载窗口，或继续使用 FlowBench。",
            "The update is downloading in the background. Click View progress or keep using FlowBench.",
        )
    elif self_update:
        hint_text = L(
            "点“立即更新”在软件内下载并安装；点“后台下载”可在后台下载，完成后点击标题栏蓝色按钮重启更新。",
            "Update now downloads and installs right away, or choose Download in background and click the blue title bar pill to restart when ready.",
        )
    elif mirror:
        hint_text = L(
            "点“去更新”将在浏览器中打开 Gitee 发布页下载安装包。",
            "Click Update to open the Gitee Releases page in your browser.",
        )
    else:
        hint_text = L(
            "点“去更新”将在浏览器中打开 GitHub 发布页下载安装包。",
            "Click Update to open the GitHub Releases page in your browser.",
        )
    msg = CaptionLabel(hint_text, box)
    msg.setWordWrap(True)
    box.viewLayout.addWidget(msg)

    # Rendered Markdown release notes card
    notes_card = None
    header_bar = None
    hb_lbl = None
    notes_browser = None
    if notes:
        notes_card = QFrame(box)
        notes_card.setObjectName("releaseNotesCard")
        nc_layout = QVBoxLayout(notes_card)
        nc_layout.setContentsMargins(0, 0, 0, 0)
        nc_layout.setSpacing(0)

        header_bar = QWidget(notes_card)
        header_bar.setObjectName("releaseNotesHeader")
        hb_layout = QHBoxLayout(header_bar)
        hb_layout.setContentsMargins(12, 6, 12, 6)
        hb_lbl = QLabel(L("更新说明", "Release Notes"), header_bar)
        hb_layout.addWidget(hb_lbl)
        hb_layout.addStretch(1)
        nc_layout.addWidget(header_bar)

        notes_browser = TextBrowser(notes_card)
        notes_browser.setReadOnly(True)
        notes_browser.setOpenExternalLinks(False)
        notes_browser.setFrameShape(QFrame.NoFrame)
        notes_browser.viewport().setAutoFillBackground(False)
        notes_browser.setStyleSheet(
            "TextBrowser, QTextBrowser { background: transparent; border: none; padding: 8px 10px; }"
        )
        notes_browser.anchorClicked.connect(
            lambda qurl: QDesktopServices.openUrl(qurl)
            if is_safe_external_url(qurl.toString()) else None
        )
        nc_layout.addWidget(notes_browser)
        box.viewLayout.addWidget(notes_card)

    # Compact preference checkboxes (direct layout so checkboxes inherit dialog surface cleanly)
    checks_layout = QVBoxLayout()
    checks_layout.setContentsMargins(0, 2, 0, 0)
    checks_layout.setSpacing(6)
    skipCheck = CheckBox(L("跳过此版本（不再提示本次更新）", "Skip this version (don't remind me again)"), box)
    autoCheck = CheckBox(L("不再自动检查更新", "Don't check for updates automatically"), box)
    checks_layout.addWidget(skipCheck)
    checks_layout.addWidget(autoCheck)
    box.viewLayout.addLayout(checks_layout)

    box.download_in_background = False
    background_btn = None
    if self_update and not already_ready and not already_downloading:
        background_btn = QPushButton(L("后台下载", "Download in background"), box.buttonGroup)
        background_btn.setObjectName("cancelButton")
        background_btn.setAttribute(Qt.WA_LayoutUsesWidgetRect)

        def _choose_bg():
            box.download_in_background = True
            box.accept()

        background_btn.clicked.connect(_choose_bg)
        box.buttonLayout.insertWidget(1, background_btn, 1, Qt.AlignVCenter)

    if already_ready:
        yes_label = L("重启以更新", "Restart to update")
    elif already_downloading:
        yes_label = L("查看进度", "View progress")
    elif self_update:
        yes_label = L("立即更新", "Update now")
    else:
        yes_label = L("去更新", "Update")

    box.yesButton.setText(yes_label)
    box.cancelButton.setText(L("稍后再说", "Later"))

    base_width = (
        560 if (notes and background_btn is not None)
        else (520 if notes else (540 if background_btn is not None else 468))
    )
    visible_btns = [b for b in (box.yesButton, background_btn, box.cancelButton) if b is not None]
    for b in visible_btns:
        b.ensurePolished()
    # Give every button breathing room so long English labels ("Download in background")
    # never clip or feel cramped even at higher DPI scales.
    btn_needed = (
        sum(b.sizeHint().width() + 12 for b in visible_btns)
        + 48  # buttonLayout horizontal margins (24 + 24)
        + 12 * max(0, len(visible_btns) - 1)
    )
    dialog_width = min(640, max(base_width, btn_needed))
    box.widget.setFixedWidth(dialog_width)

    def _apply_theme(*_args):
        if not shiboken6.isValid(box):
            return
        dark = bool(isDarkTheme())
        link_color = "#8AB4F8" if dark else "#0B57D0"
        card_bg = "rgba(255, 255, 255, 0.05)" if dark else "rgba(15, 23, 42, 0.035)"
        card_border = "rgba(255, 255, 255, 0.09)" if dark else "rgba(15, 23, 42, 0.09)"
        muted_fg = "#A6AEBC" if dark else "#5A6270"
        open_page_btn.setStyleSheet(
            f"QPushButton {{ color: {link_color}; background: transparent; border: none; "
            f"font-size: 12px; font-weight: 500; padding: 2px 6px; border-radius: 6px; }}"
            f"QPushButton:hover {{ background: {'rgba(138,180,248,0.12)' if dark else 'rgba(11,87,208,0.08)'}; }}"
        )
        ver_card.setStyleSheet(
            f"QFrame#updateVersionCard {{ background-color: {card_bg}; "
            f"border: 1px solid {card_border}; border-radius: 10px; }}"
        )
        old_ver.setStyleSheet(
            f"color: {muted_fg}; font-size: 13px; font-weight: 500; background: transparent;"
        )
        arrow_lbl.setStyleSheet(
            f"color: {muted_fg}; font-size: 13px; background: transparent;"
        )
        new_badge.setStyleSheet(version_badge_stylesheet(dark, clickable=False))
        if asset_lbl is not None:
            asset_lbl.setStyleSheet(
                f"color: {muted_fg}; font-size: 11.5px; background: transparent;"
            )
        if notes_card is not None and header_bar is not None and hb_lbl is not None and notes_browser is not None:
            notes_bg = "#161A22" if dark else "#FFFFFF"
            notes_header_bg = "rgba(255, 255, 255, 0.03)" if dark else "#F7F9FC"
            notes_card.setStyleSheet(
                f"QFrame#releaseNotesCard {{ background-color: {notes_bg}; "
                f"border: 1px solid {card_border}; border-radius: 10px; }}"
            )
            header_bar.setStyleSheet(
                f"QWidget#releaseNotesHeader {{ background-color: {notes_header_bg}; "
                f"border-top-left-radius: 9px; border-top-right-radius: 9px; "
                f"border-bottom: 1px solid {card_border}; }}"
            )
            hb_lbl.setStyleSheet(
                f"color: {muted_fg}; font-size: 12px; font-weight: 600; background: transparent;"
            )
            notes_browser.setHtml(markdown_to_html(notes, dark=dark))
            doc = notes_browser.document()
            doc.setDocumentMargin(2)
            doc.setTextWidth(max(360, dialog_width - 78))
            ideal_h = int(doc.size().height()) + 24
            notes_browser.setFixedHeight(max(92, min(250, ideal_h)))

    _apply_theme()
    qconfig.themeChanged.connect(_apply_theme)
    _theme_disconnected = [False]

    def _disconnect_theme(*_args):
        if _theme_disconnected[0]:
            return
        _theme_disconnected[0] = True
        try:
            qconfig.themeChanged.disconnect(_apply_theme)
        except (RuntimeError, TypeError):
            pass

    box.finished.connect(_disconnect_theme)
    box.destroyed.connect(_disconnect_theme)

    box.versionBadge = new_badge
    box.notesBrowser = notes_browser
    box.skipCheck = skipCheck
    box.autoCheck = autoCheck
    box.openPageButton = open_page_btn
    box.backgroundButton = background_btn
    return box


def _show_update_dialog(parent, tag, url, L, info=None):
    from app.services.settings import settings

    info = info or {}
    self_update = can_self_update(info)
    box = _make_update_dialog(parent, tag, url, L, info)
    accepted = box.exec()

    # 保存用户选择
    if box.skipCheck.isChecked():
        settings.set("skip_version", tag)
    else:
        # 如果用户没勾选跳过，但当前 skip_version 正是此版本，清除它（手动触发更新时）
        if settings.skip_version == tag:
            settings.set("skip_version", "")
    if box.autoCheck.isChecked():
        if settings.set("auto_check_updates", False):
            _sync_settings_view(parent)

    if accepted:
        if self_update:
            if getattr(box, "download_in_background", False):
                start_background_update(parent, tag, info["asset"], url)
            else:
                start_self_update(parent, tag, info["asset"], url)
        else:
            mirror = bool(info.get("mirror")) if "mirror" in info else use_china_mirror()
            QDesktopServices.openUrl(QUrl(url or active_releases_url(mirror)))


class _Downloader(QObject):
    progress = Signal(int, int)
    done = Signal(dict)

    def __init__(self, asset: dict, dest: Path):
        super().__init__()
        self.asset = asset
        self.dest = Path(dest)
        self._cancel = False

    def go(self):
        self._cancel = False
        threading.Thread(target=self._work, daemon=True).start()

    def cancel(self):
        self._cancel = True

    def _work(self):
        try:
            if verified_download(self.dest, self.asset.get("size", 0),
                                 self.asset.get("sha256", "")):
                path = self.dest          # already downloaded earlier
            else:
                path = download_file(self.asset["url"], self.dest,
                                     self.asset.get("size", 0),
                                     self.asset.get("sha256", ""),
                                     progress=self.progress.emit,
                                     cancelled=lambda: self._cancel)
            self.done.emit({"ok": True, "path": str(path)})
        except DownloadCancelled:
            self.done.emit({"ok": False, "cancelled": True})
        except Exception as e:
            self.done.emit({"ok": False, "error": str(e), "kind": download_error_kind(e)})


def _format_mb(n: int) -> str:
    return f"{n / (1024 * 1024):.1f} MB"


def _download_failure_text(kind: str, L, *, mirror: bool = False) -> str:
    if kind == "network":
        if mirror:
            return L("无法连接 Gitee 镜像，或者下载中途断开了。", "Could not reach the Gitee mirror, or the download was interrupted.")
        return L("无法连接 GitHub，或者下载中途断开了。", "Could not reach GitHub, or the download was interrupted.")
    if kind == "http":
        if mirror:
            return L("Gitee 镜像暂时无法提供这个文件。", "Gitee mirror could not provide the file right now.")
        return L("GitHub 暂时无法提供这个文件。", "GitHub could not provide the file right now.")
    if kind == "corrupt":
        return L("下载的文件不完整或已损坏，已经删除。", "The downloaded file was incomplete or damaged, so it was deleted.")
    if kind == "disk":
        return L("无法保存安装包，请检查磁盘空间。", "Could not save the installer. Check that there is enough disk space.")
    return L("下载没有完成。", "The download did not finish.")


UPDATE_STATE_IDLE = "idle"
UPDATE_STATE_DOWNLOADING = "downloading"
UPDATE_STATE_READY = "ready"
UPDATE_STATE_FAILED = "failed"


def _top_window(parent):
    if parent is None:
        return None
    try:
        return parent.window() if hasattr(parent, "window") else parent
    except Exception:
        return parent


def _is_mirror_asset(asset: dict) -> bool:
    asset_host = urlparse(str((asset or {}).get("url") or "")).hostname or ""
    return asset_host == "gitee.com" or (not asset_host and use_china_mirror())


class BackgroundUpdateController(QObject):
    """Per-window coordinator for foreground and background update downloads.

    Allows starting a download in the background, detaching a foreground
    download dialog to the background without losing progress, driving the
    title bar update pill, and restarting to install once complete.
    """

    stateChanged = Signal(str)
    progressChanged = Signal(int, int, float)
    downloadFinished = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = UPDATE_STATE_IDLE
        self.tag = ""
        self.asset = None
        self.page_url = ""
        self.setup_path = None
        self.done_bytes = 0
        self.total_bytes = 0
        self.speed_bps = 0.0
        self.error = ""
        self.error_kind = "other"
        self.mirror = False
        self.in_background = False
        self._downloader = None
        self._started = 0.0
        self._serial = 0
        self._installing = False

    @property
    def percent(self):
        if self.total_bytes > 0:
            return max(0, min(100, int(self.done_bytes * 100 / self.total_bytes)))
        return None

    def _set_state(self, new_state: str):
        self.state = new_state
        self.stateChanged.emit(new_state)

    def start(self, tag: str, asset: dict, page_url: str = "", *, background: bool = False):
        tag_str = str(tag or "").strip()
        asset_copy = dict(asset or {})
        mirror = _is_mirror_asset(asset_copy)
        resolved_url = page_url or active_releases_url(mirror)

        # Reuse active download for the same release instead of duplicating it.
        if (self.state == UPDATE_STATE_DOWNLOADING
                and self._downloader is not None
                and format_version_tag(self.tag) == format_version_tag(tag_str)
                and (self.asset or {}).get("url") == asset_copy.get("url")):
            self.in_background = bool(background)
            self.page_url = resolved_url
            self.stateChanged.emit(self.state)
            return

        # Reuse an already-downloaded verified installer for the same release.
        if (self.state == UPDATE_STATE_READY
                and self.setup_path
                and format_version_tag(self.tag) == format_version_tag(tag_str)
                and verified_download(
                    Path(self.setup_path),
                    int(asset_copy.get("size") or 0),
                    str(asset_copy.get("sha256") or ""),
                )):
            self.in_background = bool(background)
            self.page_url = resolved_url
            self.stateChanged.emit(self.state)
            self.downloadFinished.emit({"ok": True, "path": self.setup_path})
            return

        if self._downloader is not None:
            self._downloader.cancel()
            self._downloader = None

        self._serial += 1
        serial = self._serial
        self._installing = False
        self.tag = tag_str
        self.asset = asset_copy
        self.mirror = mirror
        self.page_url = resolved_url
        self.setup_path = None
        self.done_bytes = 0
        self.total_bytes = int(asset_copy.get("size") or 0)
        self.speed_bps = 0.0
        self.error = ""
        self.error_kind = "other"
        self.in_background = bool(background)
        self._started = time.monotonic()

        from PySide6.QtCore import Qt
        dl = _Downloader(asset_copy, setup_path_for(tag_str))
        self._downloader = dl
        dl.progress.connect(
            lambda done, total, s=serial: self._on_progress(s, done, total),
            Qt.QueuedConnection,
        )
        dl.done.connect(
            lambda res, s=serial: self._on_done(s, res),
            Qt.QueuedConnection,
        )
        self._set_state(UPDATE_STATE_DOWNLOADING)
        dl.go()

    def set_background(self, flag: bool):
        self.in_background = bool(flag)
        if self.state != UPDATE_STATE_IDLE:
            self.stateChanged.emit(self.state)

    def retry(self, *, background: bool = False):
        if not self.tag or not self.asset:
            return
        self.start(self.tag, self.asset, self.page_url, background=background)

    def cancel(self):
        self._serial += 1
        self._installing = False
        if self._downloader is not None:
            self._downloader.cancel()
            self._downloader = None
        self.setup_path = None
        self.done_bytes = 0
        self.total_bytes = 0
        self.speed_bps = 0.0
        self.error = ""
        self.error_kind = "other"
        self.in_background = False
        if self.state != UPDATE_STATE_IDLE:
            self._set_state(UPDATE_STATE_IDLE)

    def _on_progress(self, serial: int, done: int, total: int):
        if serial != self._serial or self.state != UPDATE_STATE_DOWNLOADING:
            return
        elapsed = max(0.001, time.monotonic() - self._started)
        self.done_bytes = int(done)
        if total:
            self.total_bytes = int(total)
        self.speed_bps = float(done) / elapsed
        self.progressChanged.emit(self.done_bytes, self.total_bytes, self.speed_bps)

    def _on_done(self, serial: int, result: dict):
        if serial != self._serial:
            return
        self._downloader = None
        if result.get("ok"):
            self.setup_path = str(result["path"])
            if self.total_bytes > 0:
                self.done_bytes = self.total_bytes
            self._set_state(UPDATE_STATE_READY)
            self.downloadFinished.emit(dict(result))
            if self.in_background:
                _notify_background_download_ready(self.parent(), self.tag)
        elif result.get("cancelled"):
            self.setup_path = None
            self.in_background = False
            self._set_state(UPDATE_STATE_IDLE)
            self.downloadFinished.emit(dict(result))
        else:
            self.error = str(result.get("error") or "")
            self.error_kind = str(result.get("kind") or "other")
            self._set_state(UPDATE_STATE_FAILED)
            self.downloadFinished.emit(dict(result))
            if self.in_background:
                _notify_background_download_failed(
                    self.parent(), self.tag, self.error_kind, self.mirror, self.error
                )

    def install_ready(self, parent=None) -> bool:
        if self._installing:
            return False
        target_parent = parent if parent is not None else self.parent()
        if not self.setup_path:
            return False
        asset = self.asset or {}
        if not verified_download(
            Path(self.setup_path),
            int(asset.get("size") or 0),
            str(asset.get("sha256") or ""),
        ):
            # Temp file was cleaned up before the user restarted; re-download.
            self.setup_path = None
            if self.tag and self.asset:
                self.start(self.tag, self.asset, self.page_url, background=True)
            else:
                self.cancel()
            return False
        self._installing = True
        launched = False
        try:
            launched = _launch_installer_and_quit(target_parent, self.setup_path, self.page_url)
        finally:
            if not launched:
                self._installing = False
        return launched

    def handle_pill_clicked(self, parent=None):
        target_parent = parent if parent is not None else self.parent()
        if self.state == UPDATE_STATE_READY:
            self.install_ready(target_parent)
        elif self.state in (UPDATE_STATE_DOWNLOADING, UPDATE_STATE_FAILED):
            open_download_progress_dialog(target_parent, self)


def find_update_controller(parent):
    """Return the window's BackgroundUpdateController if already attached, else None."""
    win = _top_window(parent)
    if win is None:
        return None
    ctrl = getattr(win, "_update_controller", None)
    return ctrl if isinstance(ctrl, BackgroundUpdateController) else None


def get_update_controller(parent) -> BackgroundUpdateController:
    """Get or create the BackgroundUpdateController attached to ``parent``'s window."""
    win = _top_window(parent)
    if win is not None:
        ctrl = getattr(win, "_update_controller", None)
        if isinstance(ctrl, BackgroundUpdateController):
            return ctrl
        ctrl = BackgroundUpdateController(win)
        win._update_controller = ctrl
        attach = getattr(win, "_attach_update_controller", None)
        if callable(attach):
            attach(ctrl)
        return ctrl
    return BackgroundUpdateController()


def _notify_background_download_ready(parent, tag: str):
    """Notify the user when a background update download finishes."""
    from app.ui.i18n import L

    win = _top_window(parent)
    if win is None:
        return
    title = L(f"FlowBench {format_version_tag(tag)} 已下载完成",
              f"FlowBench {format_version_tag(tag)} is ready")
    body = L("点击右上角蓝色“重启以更新”按钮即可重启并安装更新。",
             "Click the blue Restart to update button in the title bar to install.")
    try:
        if hasattr(win, "isVisible") and win.isVisible():
            from qfluentwidgets import InfoBar
            InfoBar.success(title, body, parent=win, duration=8000)
        else:
            tray = getattr(win, "tray_icon", None)
            if tray is not None and tray.isVisible():
                from PySide6.QtWidgets import QSystemTrayIcon
                if QSystemTrayIcon.supportsMessages():
                    tray.showMessage(title, body, QSystemTrayIcon.Information, 6000)
    except Exception:
        pass


def _notify_background_download_failed(parent, tag: str, kind: str, mirror: bool, error: str = ""):
    """Notify the user when a background update download fails."""
    from app.ui.i18n import L

    win = _top_window(parent)
    if win is None:
        return
    title = L(f"后台下载 {format_version_tag(tag)} 失败",
              f"Background download of {format_version_tag(tag)} failed")
    reason = _download_failure_text(kind, L, mirror=mirror)
    body = f"{reason} " + L("点击右上角提示可重试或用浏览器下载。",
                            "Click the title bar pill to retry or open in browser.")
    try:
        if hasattr(win, "isVisible") and win.isVisible():
            from qfluentwidgets import InfoBar
            bar = InfoBar.error(
                title,
                body,
                parent=win,
                duration=8000,
            )
            if error:
                bar.setToolTip(error)
        else:
            tray = getattr(win, "tray_icon", None)
            if tray is not None and tray.isVisible():
                from PySide6.QtWidgets import QSystemTrayIcon
                if QSystemTrayIcon.supportsMessages():
                    tray.showMessage(title, body, QSystemTrayIcon.Warning, 6000)
    except Exception:
        pass


def _make_download_dialog(parent, tag, asset, L, page_url=None, controller=None, *, attach_failed: bool = True):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QPushButton
    from qfluentwidgets import (CaptionLabel, IndeterminateProgressBar,
                                MessageBoxBase, ProgressBar, SubtitleLabel)

    ver = format_version_tag(tag) or str(tag or "").strip()
    name = str(asset.get("name") or f"FlowBench-Setup-{str(tag).lstrip('vV')}.exe")
    mirror = _is_mirror_asset(asset)
    connecting_text = (
        L("正在连接 Gitee 镜像…", "Connecting to Gitee mirror…")
        if mirror else L("正在连接 GitHub…", "Connecting to GitHub…")
    )
    resolved_page_url = page_url or active_releases_url(mirror)

    class UpdateDownloadDialog(MessageBoxBase):
        """下载新版安装包，带进度条；支持转入后台下载，失败可重试或改用浏览器下载。"""

        def __init__(self):
            super().__init__(parent)
            self.setup_path = None
            self.page_url = resolved_page_url
            self.setup_name = name
            self.opened_browser = False
            self.moved_to_background = False
            self._failed = False
            self._detached = False
            self._closing = False
            self._auto_accept = False
            self._owns_controller = controller is None
            self.controller = (
                controller if controller is not None else BackgroundUpdateController(self)
            )
            self.titleLabel = SubtitleLabel(
                L(f"正在下载 FlowBench {ver}", f"Downloading FlowBench {ver}"), self
            )
            self.bar = ProgressBar(self)
            self.bar.setRange(0, 1000)
            self.bar.setValue(0)
            self.indetBar = IndeterminateProgressBar(self, start=False)
            self.indetBar.hide()
            self.detail = CaptionLabel(connecting_text, self)
            self.detail.setWordWrap(True)
            self.viewLayout.addWidget(self.titleLabel)
            self.viewLayout.addSpacing(6)
            self.viewLayout.addWidget(self.bar)
            self.viewLayout.addWidget(self.indetBar)
            self.viewLayout.addWidget(self.detail)
            self.widget.setFixedWidth(500)       # three equal buttons once it fails
            self.yesButton.setText(L("后台下载", "Download in background"))
            # Same look as the dialog's own secondary button.
            self.browserButton = QPushButton(L("用浏览器下载", "Open in browser"), self.buttonGroup)
            self.browserButton.setObjectName("cancelButton")
            self.browserButton.setAttribute(Qt.WA_LayoutUsesWidgetRect)
            self.browserButton.clicked.connect(self.open_in_browser)
            self.buttonLayout.insertWidget(1, self.browserButton, 1, Qt.AlignVCenter)
            self.browserButton.hide()
            self.cancelButton.setText(L("取消", "Cancel"))

            self.controller.progressChanged.connect(self._on_progress)
            self.controller.downloadFinished.connect(self._on_done)

            same_tag = format_version_tag(self.controller.tag) == format_version_tag(tag)
            if same_tag and self.controller.state == UPDATE_STATE_DOWNLOADING:
                self.controller.set_background(False)
                self._sync_downloading_ui()
            elif attach_failed and same_tag and self.controller.state == UPDATE_STATE_FAILED:
                self.controller.set_background(False)
                self._show_failed_ui(self.controller.error_kind, self.controller.error)
            elif same_tag and self.controller.state == UPDATE_STATE_READY and self.controller.setup_path:
                self.controller.set_background(False)
                self._on_done({"ok": True, "path": self.controller.setup_path})
            else:
                self.start()

        def _set_indeterminate(self, active: bool):
            if active:
                self.bar.hide()
                self.indetBar.show()
                if not self.indetBar.isStarted():
                    self.indetBar.start()
            else:
                if self.indetBar.isStarted():
                    self.indetBar.stop()
                self.indetBar.hide()
                self.bar.show()

        def _lock_buttons_for_close(self):
            self._closing = True
            self._set_indeterminate(False)
            for btn in (self.yesButton, self.browserButton, self.cancelButton):
                btn.setEnabled(False)

        def _disconnect_controller(self):
            if self._detached:
                return
            self._detached = True
            try:
                self.controller.progressChanged.disconnect(self._on_progress)
            except (RuntimeError, TypeError):
                pass
            try:
                self.controller.downloadFinished.disconnect(self._on_done)
            except (RuntimeError, TypeError):
                pass

        def _sync_downloading_ui(self):
            self._failed = False
            self.yesButton.setText(L("后台下载", "Download in background"))
            self.yesButton.show()
            self.browserButton.hide()
            self.cancelButton.setText(L("取消", "Cancel"))
            self.detail.setToolTip("")
            self.titleLabel.setText(L(f"正在下载 FlowBench {ver}", f"Downloading FlowBench {ver}"))
            self.bar.setError(False)
            if self.controller.done_bytes > 0:
                self._on_progress(
                    self.controller.done_bytes,
                    self.controller.total_bytes,
                    self.controller.speed_bps,
                )
            else:
                self.bar.setValue(0)
                self._set_indeterminate(True)
                self.detail.setText(connecting_text)

        def _show_failed_ui(self, kind: str, error: str = ""):
            self._failed = True
            self._set_indeterminate(False)
            self.titleLabel.setText(L("下载失败", "Download failed"))
            reason = _download_failure_text(kind, L, mirror=mirror)
            # The file name on its own line: it has no spaces to wrap at.
            hint = L(f"点“重试”再试一次，或者点“用浏览器下载”，从发布页下载并运行：\n{name}",
                     f"Click Retry to try again, or Open in browser to download and run "
                     f"this file from the release page:\n{name}")
            self.detail.setText(f"{reason}\n{hint}")
            self.detail.setToolTip(error or "")    # the technical detail
            self.bar.setError(True)
            self.yesButton.setText(L("重试", "Retry"))
            self.yesButton.show()
            self.browserButton.show()
            self.cancelButton.setText(L("关闭", "Close"))

        def start(self):
            self._failed = False
            self.yesButton.setText(L("后台下载", "Download in background"))
            self.yesButton.show()
            self.browserButton.hide()
            self.cancelButton.setText(L("取消", "Cancel"))
            self.detail.setToolTip("")
            self.titleLabel.setText(L(f"正在下载 FlowBench {ver}", f"Downloading FlowBench {ver}"))
            self.detail.setText(connecting_text)
            self.bar.setError(False)
            self.bar.setValue(0)
            self._set_indeterminate(True)
            self.controller.start(tag, asset, self.page_url, background=False)

        def showEvent(self, event):
            super().showEvent(event)
            if self._auto_accept:
                self._auto_accept = False
                QTimer.singleShot(0, self.accept)

        def keyPressEvent(self, event):
            if self._closing and event.key() == Qt.Key_Escape:
                event.ignore()
                return
            super().keyPressEvent(event)

        def validate(self):
            if self._closing:
                return False
            if self._failed:
                # “重试”按钮：重新下载，不关闭对话框
                self.start()
                return False
            # “后台下载”按钮：保留后台下载，关闭弹窗但不取消下载
            self.moved_to_background = True
            self._lock_buttons_for_close()
            self._disconnect_controller()
            if self._owns_controller and parent is not None:
                win = _top_window(parent)
                if win is not None:
                    self.controller.setParent(win)
                    win._update_controller = self.controller
                    attach = getattr(win, "_attach_update_controller", None)
                    if callable(attach):
                        attach(self.controller)
            self.controller.set_background(True)
            super().reject()
            return False

        def reject(self):
            if self._closing:
                return
            self._lock_buttons_for_close()
            self._disconnect_controller()
            self.controller.cancel()
            super().reject()

        def open_in_browser(self):
            if self._closing:
                return
            if QDesktopServices.openUrl(QUrl(self.page_url)):
                self.opened_browser = True
                self.reject()
                return
            self.detail.setText(L(f"无法打开浏览器，请手动访问：\n{self.page_url}",
                                  f"Could not open a browser. Visit this page yourself:\n{self.page_url}"))
            self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)

        def _on_progress(self, done: int, total: int, speed_bps: float = 0.0):
            if self._detached or self._closing:
                return
            speed = f"{_format_mb(int(speed_bps))}/s"
            if total:
                self._set_indeterminate(False)
                self.bar.setValue(min(1000, int(done * 1000 / total)))
                self.detail.setText(f"{_format_mb(done)} / {_format_mb(total)} · {speed}")
            else:
                self._set_indeterminate(True)
                self.detail.setText(f"{_format_mb(done)} · {speed}")

        def _on_done(self, result: dict):
            if self._detached:
                return
            if result.get("ok"):
                self.setup_path = result["path"]
                self._lock_buttons_for_close()
                self.bar.setValue(1000)
                self.detail.setText(L("下载完成，正在启动安装程序…", "Downloaded. Starting the installer…"))
                self._disconnect_controller()
                if self.isVisible():
                    self.accept()
                else:
                    self._auto_accept = True
            elif not result.get("cancelled"):
                self._show_failed_ui(result.get("kind", "other"), result.get("error", ""))

    return UpdateDownloadDialog()


def _launch_installer_and_quit(parent, setup_path, url=None) -> bool:
    """提示运行中测试 → 启动安装程序 → 退出 FlowBench。"""
    from qfluentwidgets import InfoBar, MessageBox
    from app.ui.i18n import L, current_lang
    from app.services.settings import settings

    try:
        from app.services.stress import engine
        running = bool(getattr(engine, "running", False))
    except Exception:
        running = False
    if running:
        ask = MessageBox(L("测试正在进行", "A test is running"),
                         L("现在更新会停止当前测试。要立即更新吗？\n选“稍后”的话，安装包会保留，下次更新不用重新下载。",
                           "Updating now stops the running test. Update now?\n"
                           "If you choose Later, the download is kept for next time."),
                         parent)
        ask.yesButton.setText(L("立即更新", "Update now"))
        ask.cancelButton.setText(L("稍后", "Later"))
        if not ask.exec():
            return False

    command = setup_command(Path(setup_path), managed_install_dir(),
                            "zh" if current_lang() == "zh-CN" else "en",
                            "dark" if settings.theme == "dark" else "light",
                            accent=str(settings.theme_color or ""))
    try:
        from flowbench_installer.winplat import launch_detached
        launch_detached(command[0], command[1:], Path(setup_path).parent)
    except Exception as e:
        InfoBar.error(L("无法启动安装程序", "Could not start the installer"), str(e),
                      parent=parent, duration=6000)
        if url:
            QDesktopServices.openUrl(QUrl(url))
        return False
    _quit_for_update(parent)
    return True


def open_download_progress_dialog(parent, controller: BackgroundUpdateController) -> bool:
    """Open or re-attach the download dialog to an existing BackgroundUpdateController."""
    from qfluentwidgets import InfoBar
    from app.ui.i18n import L

    if not controller or not controller.tag or not controller.asset:
        return False
    if controller.state == UPDATE_STATE_READY:
        return controller.install_ready(parent)

    box = _make_download_dialog(
        parent,
        controller.tag,
        controller.asset,
        L,
        controller.page_url,
        controller=controller,
        attach_failed=True,
    )
    if box.setup_path:
        return _launch_installer_and_quit(parent, box.setup_path, controller.page_url)
    if not box.exec() or not box.setup_path:
        if box.opened_browser:
            InfoBar.success(L("已在浏览器中打开发布页", "Opened the release page in your browser"),
                            L(f"下载 {box.setup_name} 后运行它，就能完成更新。",
                              f"Download {box.setup_name} and run it to finish updating."),
                            parent=parent, duration=8000)
        return False
    return _launch_installer_and_quit(parent, box.setup_path, controller.page_url)


def start_background_update(parent, tag, asset, url=None) -> BackgroundUpdateController:
    """在后台静默下载安装包，并在标题栏显示进度与「重启以更新」按钮。"""
    ctrl = get_update_controller(parent)
    ctrl.start(tag, asset, url or "", background=True)
    return ctrl


def start_self_update(parent, tag, asset, url=None):
    """下载安装包 → 退出软件 → 安装程序更新并重新打开 FlowBench。"""
    from qfluentwidgets import InfoBar
    from app.ui.i18n import L

    ctrl = get_update_controller(parent)
    if (ctrl.state == UPDATE_STATE_READY
            and format_version_tag(ctrl.tag) == format_version_tag(tag)
            and ctrl.setup_path):
        return ctrl.install_ready(parent)

    box = _make_download_dialog(
        parent, tag, asset, L, url, controller=ctrl, attach_failed=False
    )
    if box.setup_path:
        return _launch_installer_and_quit(parent, box.setup_path, url)
    if not box.exec() or not box.setup_path:
        if box.opened_browser:
            InfoBar.success(L("已在浏览器中打开发布页", "Opened the release page in your browser"),
                            L(f"下载 {box.setup_name} 后运行它，就能完成更新。",
                              f"Download {box.setup_name} and run it to finish updating."),
                            parent=parent, duration=8000)
        return False
    return _launch_installer_and_quit(parent, box.setup_path, url)


def _quit_for_update(parent):
    """退出软件，让安装程序替换文件（托盘最小化设置不影响）。"""
    from PySide6.QtWidgets import QApplication
    window = parent.window() if parent is not None and hasattr(parent, "window") else None
    quit_app = getattr(window, "_quit_app", None)
    if callable(quit_app):
        quit_app()
    else:
        QApplication.quit()


def _sync_settings_view(parent):
    """Immediately refresh the Settings page after changing update checks."""
    if parent is None:
        return
    try:
        window = parent.window() if hasattr(parent, "window") else parent
        view = getattr(window, "settingsView", None)
        sync = getattr(view, "_sync_preference_controls", None)
        if callable(sync):
            sync()
    except Exception:
        # A headless updater check may not have a Settings page.
        pass


def _notify_settings_update(parent, info: dict):
    """Display the blue new-version pill in Settings → About when an update is found."""
    if parent is None or not isinstance(info, dict):
        return
    try:
        window = parent.window() if hasattr(parent, "window") else parent
        view = getattr(window, "settingsView", None)
        setter = getattr(view, "set_available_update", None)
        if callable(setter):
            setter(info)
    except Exception:
        pass
