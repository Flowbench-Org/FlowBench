"""双语文案助手：支持跟随系统语言（无 Qt 环境时自动回退系统 API / 标准库 locale）。"""
import locale
import sys

try:
    from PySide6.QtCore import QLocale
except Exception:
    QLocale = None

from app.services.settings import settings


def _detect_system_lang() -> str:
    if QLocale is not None:
        sys_locale = QLocale.system()
        ui_langs = []
        try:
            ui_langs = list(sys_locale.uiLanguages() or [])
        except Exception:
            ui_langs = []
        name = ui_langs[0] if ui_langs else sys_locale.name()
        return "zh-CN" if str(name).lower().startswith(("zh", "chinese")) else "en-US"
    if sys.platform == "win32":
        try:
            import ctypes
            lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            if (lcid & 0x3FF) == 0x04:
                return "zh-CN"
            return "en-US"
        except Exception:
            pass
    name = (locale.getlocale()[0] or "")
    return "zh-CN" if str(name).lower().startswith(("zh", "chinese")) else "en-US"


_session_lang: str | None = None


def _resolve_lang(lang: str) -> str:
    if lang == "auto":
        return _detect_system_lang()
    return lang


def lock_session_language(lang: str | None = None) -> str:
    """冻结当前运行会话的界面语言，避免设置页切换语言后重启前出现中英混杂。"""
    global _session_lang
    _session_lang = _resolve_lang(settings.language if lang is None else lang)
    return _session_lang


def unlock_session_language() -> None:
    """解除会话语言冻结（供单元测试按需动态切换语言）。"""
    global _session_lang
    _session_lang = None


def current_lang() -> str:
    """解析当前语言：若已冻结会话语言则沿用之，否则按设置/系统语言解析。"""
    if _session_lang is not None:
        return _session_lang
    return _resolve_lang(settings.language)


def L(zh: str, en: str) -> str:
    return zh if current_lang() == "zh-CN" else en
