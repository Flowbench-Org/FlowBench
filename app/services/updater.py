"""检查更新：查询 GitHub Releases 最新版本，发现新版时弹窗提示。

安装版（由 FlowBench 自带安装程序安装）可以在软件内下载新版安装包，
带进度条，下载完成后自动退出并交给安装程序完成更新、重新打开软件。
"""
import hashlib
import os
import re
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

import requests
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices

from app.services.mirror import (
    GITEE_LATEST_RELEASE_API,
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
        if not path.is_file() or (size and path.stat().st_size != size):
            return False
        return not sha256 or _sha256(path) == sha256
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


def latest_tag_from_page(http=requests):
    """The newest release's tag, read from where ``/releases/latest`` leads.

    This page is not counted against the GitHub API's limit of 60 requests an
    hour, but it lists no installer details.
    """
    r = http.head(LATEST_URL, allow_redirects=True, timeout=8,
                  headers={"User-Agent": "FlowBench"})
    r.raise_for_status()
    final = urlparse(str(r.url))
    match = _TAG_PAGE_RE.match(final.path)
    if final.scheme != "https" or final.hostname != "github.com" or not match:
        raise ValueError("no published release")
    return unquote(match.group(1)), str(r.url)


def _fetch_gitee_latest_release(http=requests) -> dict:
    """Check Gitee mirror for the newest published release (does not fall back to Git tags)."""
    headers = {"User-Agent": "FlowBench", "Accept": "application/json"}
    try:
        r = http.get(GITEE_LATEST_RELEASE_API, timeout=8, headers=headers)
        if getattr(r, "status_code", None) == 404:
            raise NoPublishedReleaseError("Gitee mirror has no published release (404)")
        r.raise_for_status()
    except requests.HTTPError as exc:
        resp = exc.response
        if resp is not None and resp.status_code == 404:
            raise NoPublishedReleaseError("Gitee mirror has no published release (404)") from exc
        raise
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


def fetch_latest_release(http=requests, *, mirror: bool = None) -> dict:
    """Check GitHub (or Gitee when China mirror is enabled) for the newest release.

    The API gives the installer and Markdown release notes for an in-app update.
    When it fails, for example once its hourly limit is used up, the release page
    still tells which version is newest; the update then opens that page in the browser.
    """
    if use_china_mirror() if mirror is None else bool(mirror):
        return _fetch_gitee_latest_release(http)
    try:
        r = http.get(_API_URL, timeout=8, headers={"Accept": "application/vnd.github+json"})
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
        return {
            "ok": True,
            "tag": tag,
            "url": url,
            "newer": is_newer(tag),
            "asset": None,
            "notes": "",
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
            if remaining == "0" or "rate limit" in str(exc).lower():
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
        f" padding: 2px 10px;"
        f" font-size: 12px;"
        f" font-weight: 600;"
        f"}}{hover_rule}"
    )


def _make_update_dialog(parent, tag, url, L, info=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
    from qfluentwidgets import (CaptionLabel, CheckBox, MessageBoxBase,
                                SubtitleLabel, TextBrowser, isDarkTheme)
    from app.ui.markdown_render import is_safe_external_url, markdown_to_html

    info = info or {}
    self_update = can_self_update(info)
    notes = str(info.get("notes") or "").strip()
    asset = info.get("asset") if isinstance(info.get("asset"), dict) else None
    dark = bool(isDarkTheme())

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
    link_color = "#8AB4F8" if dark else "#0B57D0"
    open_page_btn = QPushButton(L("打开发布页", "Open release page"), box)
    open_page_btn.setCursor(Qt.PointingHandCursor)
    open_page_btn.setFlat(True)
    open_page_btn.setStyleSheet(
        f"QPushButton {{ color: {link_color}; background: transparent; border: none; "
        f"font-size: 12px; font-weight: 500; padding: 2px 6px; border-radius: 6px; }}"
        f"QPushButton:hover {{ background: {'rgba(138,180,248,0.12)' if dark else 'rgba(11,87,208,0.08)'}; }}"
    )
    open_page_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(page_url)))
    header_row.addWidget(open_page_btn, 0, Qt.AlignVCenter)
    box.viewLayout.addLayout(header_row)

    # Version summary card: vCurrent -> [blue pill vNew] + asset info
    card_bg = "rgba(255, 255, 255, 0.05)" if dark else "rgba(15, 23, 42, 0.035)"
    card_border = "rgba(255, 255, 255, 0.09)" if dark else "rgba(15, 23, 42, 0.09)"
    muted_fg = "#A6AEBC" if dark else "#5A6270"

    ver_card = QFrame(box)
    ver_card.setObjectName("updateVersionCard")
    ver_card.setStyleSheet(
        f"QFrame#updateVersionCard {{ background-color: {card_bg}; "
        f"border: 1px solid {card_border}; border-radius: 10px; }}"
    )
    vc_layout = QVBoxLayout(ver_card)
    vc_layout.setContentsMargins(12, 9, 12, 9)
    vc_layout.setSpacing(4)

    ver_row = QHBoxLayout()
    ver_row.setContentsMargins(0, 0, 0, 0)
    ver_row.setSpacing(8)

    old_ver = QLabel(f"v{APP_VERSION}", ver_card)
    old_ver.setStyleSheet(
        f"color: {muted_fg}; font-size: 13px; font-weight: 500; background: transparent;"
    )
    arrow_lbl = QLabel("→", ver_card)
    arrow_lbl.setStyleSheet(
        f"color: {muted_fg}; font-size: 13px; background: transparent;"
    )
    new_badge = QLabel(format_version_tag(tag), ver_card)
    new_badge.setObjectName("newVersionBadge")
    new_badge.setStyleSheet(version_badge_stylesheet(dark, clickable=False))

    ver_row.addWidget(old_ver)
    ver_row.addWidget(arrow_lbl)
    ver_row.addWidget(new_badge)
    ver_row.addStretch(1)
    vc_layout.addLayout(ver_row)

    if asset and asset.get("name"):
        size_bytes = int(asset.get("size") or 0)
        size_part = f" · {_format_mb(size_bytes)}" if size_bytes > 0 else ""
        asset_lbl = QLabel(f"{asset['name']}{size_part}", ver_card)
        asset_lbl.setStyleSheet(
            f"color: {muted_fg}; font-size: 11.5px; background: transparent;"
        )
        asset_lbl.setWordWrap(True)
        vc_layout.addWidget(asset_lbl)

    box.viewLayout.addWidget(ver_card)

    # Action hint
    if self_update:
        hint_text = L(
            "点“立即更新”将在软件内下载并自动安装，完成后自动重新打开 FlowBench。",
            "Update now downloads and installs it, then reopens FlowBench automatically.",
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
    notes_browser = None
    if notes:
        notes_bg = "#161A22" if dark else "#FFFFFF"
        notes_header_bg = "rgba(255, 255, 255, 0.03)" if dark else "#F7F9FC"
        notes_card = QFrame(box)
        notes_card.setObjectName("releaseNotesCard")
        notes_card.setStyleSheet(
            f"QFrame#releaseNotesCard {{ background-color: {notes_bg}; "
            f"border: 1px solid {card_border}; border-radius: 10px; }}"
        )
        nc_layout = QVBoxLayout(notes_card)
        nc_layout.setContentsMargins(0, 0, 0, 0)
        nc_layout.setSpacing(0)

        header_bar = QWidget(notes_card)
        header_bar.setObjectName("releaseNotesHeader")
        header_bar.setStyleSheet(
            f"QWidget#releaseNotesHeader {{ background-color: {notes_header_bg}; "
            f"border-top-left-radius: 9px; border-top-right-radius: 9px; "
            f"border-bottom: 1px solid {card_border}; }}"
        )
        hb_layout = QHBoxLayout(header_bar)
        hb_layout.setContentsMargins(12, 6, 12, 6)
        hb_lbl = QLabel(L("更新说明", "Release Notes"), header_bar)
        hb_lbl.setStyleSheet(
            f"color: {muted_fg}; font-size: 12px; font-weight: 600; background: transparent;"
        )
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
        notes_browser.setHtml(markdown_to_html(notes, dark=dark))
        notes_browser.anchorClicked.connect(
            lambda qurl: QDesktopServices.openUrl(qurl)
            if is_safe_external_url(qurl.toString()) else None
        )
        doc = notes_browser.document()
        doc.setDocumentMargin(2)
        doc.setTextWidth(442)
        ideal_h = int(doc.size().height()) + 24
        notes_browser.setFixedHeight(max(92, min(250, ideal_h)))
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

    box.widget.setFixedWidth(520 if notes else 468)
    box.yesButton.setText(L("立即更新", "Update now") if self_update else L("去更新", "Update"))
    box.cancelButton.setText(L("稍后再说", "Later"))

    box.versionBadge = new_badge
    box.notesBrowser = notes_browser
    box.skipCheck = skipCheck
    box.autoCheck = autoCheck
    box.openPageButton = open_page_btn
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


def _make_download_dialog(parent, tag, asset, L, page_url=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton
    from qfluentwidgets import CaptionLabel, MessageBoxBase, ProgressBar, SubtitleLabel

    name = str(asset.get("name") or f"FlowBench-Setup-{tag.lstrip('vV')}.exe")
    asset_host = urlparse(str(asset.get("url") or "")).hostname or ""
    mirror = asset_host == "gitee.com" or (
        not asset_host and use_china_mirror()
    )
    connecting_text = (
        L("正在连接 Gitee 镜像…", "Connecting to Gitee mirror…")
        if mirror else L("正在连接 GitHub…", "Connecting to GitHub…")
    )

    class UpdateDownloadDialog(MessageBoxBase):
        """下载新版安装包，带进度条；失败可重试，或改用浏览器从发布页下载。"""

        def __init__(self):
            super().__init__(parent)
            self.setup_path = None
            self.page_url = page_url or active_releases_url(mirror)
            self.setup_name = name
            self.opened_browser = False
            self.titleLabel = SubtitleLabel(L(f"正在下载 FlowBench {tag}", f"Downloading FlowBench {tag}"), self)
            self.bar = ProgressBar(self)
            self.bar.setRange(0, 1000)
            self.bar.setValue(0)
            self.detail = CaptionLabel(connecting_text, self)
            self.detail.setWordWrap(True)
            self.viewLayout.addWidget(self.titleLabel)
            self.viewLayout.addSpacing(6)
            self.viewLayout.addWidget(self.bar)
            self.viewLayout.addWidget(self.detail)
            self.widget.setFixedWidth(500)       # three equal buttons once it fails
            self.yesButton.setText(L("重试", "Retry"))
            self.yesButton.hide()
            # Same look as the dialog's own secondary button.
            self.browserButton = QPushButton(L("用浏览器下载", "Open in browser"), self.buttonGroup)
            self.browserButton.setObjectName("cancelButton")
            self.browserButton.setAttribute(Qt.WA_LayoutUsesWidgetRect)
            self.browserButton.clicked.connect(self.open_in_browser)
            self.buttonLayout.insertWidget(1, self.browserButton, 1, Qt.AlignVCenter)
            self.browserButton.hide()
            self.cancelButton.setText(L("取消", "Cancel"))
            self._started = 0.0
            self.downloader = _Downloader(asset, setup_path_for(tag))
            self.downloader.progress.connect(self._on_progress)
            self.downloader.done.connect(self._on_done)
            self.start()

        def start(self):
            self.yesButton.hide()
            self.browserButton.hide()
            self.cancelButton.setText(L("取消", "Cancel"))
            self.detail.setToolTip("")
            self.titleLabel.setText(L(f"正在下载 FlowBench {tag}", f"Downloading FlowBench {tag}"))
            self.detail.setText(connecting_text)
            self.bar.setError(False)
            self.bar.setValue(0)
            self._started = time.monotonic()
            self.downloader.go()

        def validate(self):
            # “重试”按钮：重新下载，不关闭对话框
            self.start()
            return False

        def reject(self):
            self.downloader.cancel()
            super().reject()

        def open_in_browser(self):
            if QDesktopServices.openUrl(QUrl(self.page_url)):
                self.opened_browser = True
                self.reject()
                return
            self.detail.setText(L(f"无法打开浏览器，请手动访问：\n{self.page_url}",
                                  f"Could not open a browser. Visit this page yourself:\n{self.page_url}"))
            self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)

        def _on_progress(self, done: int, total: int):
            elapsed = max(0.001, time.monotonic() - self._started)
            speed = f"{_format_mb(int(done / elapsed))}/s"
            if total:
                self.bar.setValue(min(1000, int(done * 1000 / total)))
                self.detail.setText(f"{_format_mb(done)} / {_format_mb(total)} · {speed}")
            else:
                self.detail.setText(f"{_format_mb(done)} · {speed}")

        def _on_done(self, result: dict):
            if result.get("ok"):
                self.setup_path = result["path"]
                self.bar.setValue(1000)
                self.detail.setText(L("下载完成，正在启动安装程序…", "Downloaded. Starting the installer…"))
                self.accept()
            elif not result.get("cancelled"):
                self.titleLabel.setText(L("下载失败", "Download failed"))
                reason = _download_failure_text(result.get("kind", "other"), L, mirror=mirror)
                # The file name on its own line: it has no spaces to wrap at.
                hint = L(f"点“重试”再试一次，或者点“用浏览器下载”，从发布页下载并运行：\n{name}",
                         f"Click Retry to try again, or Open in browser to download and run "
                         f"this file from the release page:\n{name}")
                self.detail.setText(f"{reason}\n{hint}")
                self.detail.setToolTip(result.get("error", ""))    # the technical detail
                self.bar.setError(True)
                self.yesButton.show()
                self.browserButton.show()
                self.cancelButton.setText(L("关闭", "Close"))

    return UpdateDownloadDialog()


def start_self_update(parent, tag, asset, url=None):
    """下载安装包 → 退出软件 → 安装程序更新并重新打开 FlowBench。"""
    from qfluentwidgets import InfoBar, MessageBox
    from app.ui.i18n import L, current_lang
    from app.services.settings import settings

    box = _make_download_dialog(parent, tag, asset, L, url)
    if not box.exec() or not box.setup_path:
        if box.opened_browser:
            InfoBar.success(L("已在浏览器中打开发布页", "Opened the release page in your browser"),
                            L(f"下载 {box.setup_name} 后运行它，就能完成更新。",
                              f"Download {box.setup_name} and run it to finish updating."),
                            parent=parent, duration=8000)
        return False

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

    command = setup_command(Path(box.setup_path), managed_install_dir(),
                            "zh" if current_lang() == "zh-CN" else "en",
                            "dark" if settings.theme == "dark" else "light",
                            accent=str(settings.theme_color or ""))
    try:
        from flowbench_installer.winplat import launch_detached
        launch_detached(command[0], command[1:], Path(box.setup_path).parent)
    except Exception as e:
        InfoBar.error(L("无法启动安装程序", "Could not start the installer"), str(e),
                      parent=parent, duration=6000)
        if url:
            QDesktopServices.openUrl(QUrl(url))
        return False
    _quit_for_update(parent)
    return True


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
