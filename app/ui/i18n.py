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


def current_lang() -> str:
    """解析当前语言：auto 时按系统显示语言检测（中文系统→zh-CN，其余→en-US）。"""
    lang = settings.language
    if lang == "auto":
        return _detect_system_lang()
    return lang


def L(zh: str, en: str) -> str:
    return zh if current_lang() == "zh-CN" else en
