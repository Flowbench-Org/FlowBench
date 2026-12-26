"""跨平台开机自启动管理（Windows 注册表 Run / Linux XDG / macOS LaunchAgents）。

不依赖 Qt，可在主程序、设置页、安装/卸载器与测试中直接复用。
"""
from __future__ import annotations

import os
import plistlib
import shlex
import sys
from pathlib import Path
from typing import Optional, Tuple

APP_NAME = "FlowBench"
AUTOSTART_ARG = "--autostart"

# Windows 当前用户开机启动项（无需管理员权限，并在任务管理器“启动应用”中原生可见）
WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WIN_STARTUP_APPROVED_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
)

MAC_PLIST_LABEL = "org.flowbench.app"
LINUX_DESKTOP_NAME = "flowbench.desktop"


def is_supported(platform_name: Optional[str] = None) -> bool:
    """当前操作系统是否支持开机自启动。"""
    plat = sys.platform if platform_name is None else platform_name
    return plat == "win32" or plat.startswith("linux") or plat == "darwin"


def _project_main_py() -> Path:
    return Path(__file__).resolve().parents[2] / "main.py"


def _source_python_executable(executable: Optional[str] = None) -> str:
    """源码运行模式下优先使用 pythonw.exe，避免 Windows 开机弹出黑色终端窗口。"""
    exe = os.path.abspath(executable or sys.executable)
    if sys.platform == "win32":
        exe_path = Path(exe)
        if exe_path.name.lower() == "python.exe":
            pythonw = exe_path.with_name("pythonw.exe")
            if pythonw.is_file():
                return str(pythonw)
    return exe


def build_command_argv(
    *,
    frozen: Optional[bool] = None,
    executable: Optional[str] = None,
    main_script: Optional[Path] = None,
) -> list[str]:
    """返回注册给系统开机自启的命令行参数列表。"""
    is_frozen = getattr(sys, "frozen", False) if frozen is None else bool(frozen)
    if is_frozen:
        exe = os.path.abspath(executable or sys.executable)
        return [exe, AUTOSTART_ARG]
    py_exe = _source_python_executable(executable)
    script = os.path.abspath(str(main_script or _project_main_py()))
    return [py_exe, script, AUTOSTART_ARG]


def build_windows_command(
    *,
    frozen: Optional[bool] = None,
    executable: Optional[str] = None,
    main_script: Optional[Path] = None,
) -> str:
    """构造写入 Windows HKCU\\...\\Run 的命令字符串。"""
    argv = build_command_argv(
        frozen=frozen, executable=executable, main_script=main_script
    )
    parts = []
    for arg in argv:
        if arg.startswith("--") and " " not in arg and '"' not in arg:
            parts.append(arg)
        else:
            escaped = arg.replace('"', '\\"')
            parts.append(f'"{escaped}"')
    return " ".join(parts)


# ---------------------------------------------------------------- Windows --

def _win_is_approved_disabled() -> bool:
    """检查用户是否在 Windows 任务管理器 -> 启动应用中手动禁用了该项。"""
    import winreg
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, WIN_STARTUP_APPROVED_KEY, 0, winreg.KEY_READ
        ) as key:
            data, _ = winreg.QueryValueEx(key, APP_NAME)
        if isinstance(data, (bytes, bytearray)) and len(data) >= 1:
            # Windows 使用首字节最低位区分启用(偶数如 0x02/0x06)与禁用(奇数如 0x03)
            return bool(data[0] & 0x01)
    except OSError:
        pass
    return False


def _win_clear_startup_approved() -> None:
    """清除任务管理器遗留的禁用标记，确保重新开启后真正生效。"""
    import winreg
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, WIN_STARTUP_APPROVED_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, APP_NAME)
    except OSError:
        pass


def _win_get_command() -> Optional[str]:
    import winreg
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_READ
        ) as key:
            value, _ = winreg.QueryValueEx(key, APP_NAME)
        return str(value) if value else None
    except OSError:
        return None


def _win_is_enabled() -> bool:
    cmd = _win_get_command()
    if not cmd or not cmd.strip():
        return False
    return not _win_is_approved_disabled()


def _win_set_enabled(enabled: bool, command: Optional[str] = None) -> None:
    import winreg
    if enabled:
        cmd = command if command is not None else build_windows_command()
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
        _win_clear_startup_approved()
    else:
        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, WIN_RUN_KEY, 0, winreg.KEY_SET_VALUE
            ) as key:
                winreg.DeleteValue(key, APP_NAME)
        except FileNotFoundError:
            pass
        _win_clear_startup_approved()


# ------------------------------------------------------------------ Linux --

def _linux_desktop_path() -> Path:
    config_home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(config_home) / "autostart" / LINUX_DESKTOP_NAME


def _linux_is_enabled() -> bool:
    return _linux_desktop_path().is_file()


def _linux_set_enabled(enabled: bool) -> None:
    path = _linux_desktop_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        exec_line = " ".join(shlex.quote(a) for a in build_command_argv())
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            f"Name={APP_NAME}\n"
            f"Exec={exec_line}\n"
            "X-GNOME-Autostart-enabled=true\n"
        )
        path.write_text(content, encoding="utf-8")
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


# ------------------------------------------------------------------ macOS --

def _mac_plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{MAC_PLIST_LABEL}.plist"


def _mac_is_enabled() -> bool:
    return _mac_plist_path().is_file()


def _mac_set_enabled(enabled: bool) -> None:
    path = _mac_plist_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "Label": MAC_PLIST_LABEL,
            "ProgramArguments": build_command_argv(),
            "RunAtLoad": True,
        }
        with open(path, "wb") as fh:
            plistlib.dump(payload, fh)
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass


# --------------------------------------------------------------- Public API --

def is_enabled() -> bool:
    """读取操作系统中 FlowBench 当前是否已启用开机自启。"""
    try:
        if sys.platform == "win32":
            return _win_is_enabled()
        if sys.platform.startswith("linux"):
            return _linux_is_enabled()
        if sys.platform == "darwin":
            return _mac_is_enabled()
    except Exception:
        return False
    return False


def set_enabled(enabled: bool) -> Tuple[bool, str]:
    """开启或关闭开机自启；返回 ``(成功, 错误信息)``。"""
    enabled = bool(enabled)
    if not is_supported():
        return False, f"unsupported platform: {sys.platform}"
    try:
        if sys.platform == "win32":
            _win_set_enabled(enabled)
        elif sys.platform.startswith("linux"):
            _linux_set_enabled(enabled)
        elif sys.platform == "darwin":
            _mac_set_enabled(enabled)
        return True, ""
    except Exception as exc:
        return False, str(exc)


def sync_if_enabled(setting_enabled: bool) -> None:
    """打包版本迁移安装路径后，若用户已开启开机自启，自动刷新为当前可执行路径。"""
    if not setting_enabled or not getattr(sys, "frozen", False):
        return
    if not is_enabled():
        return
    try:
        if sys.platform == "win32":
            desired = build_windows_command()
            if _win_get_command() != desired:
                _win_set_enabled(True, command=desired)
        elif sys.platform.startswith("linux"):
            _linux_set_enabled(True)
        elif sys.platform == "darwin":
            _mac_set_enabled(True)
    except Exception:
        pass
