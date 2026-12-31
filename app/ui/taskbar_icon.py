"""Windows 任务栏图标同步：生成缓存 .ico 并通过窗口 PropertyStore / ITaskbarList 实时刷新。

背景：``main.py`` 为进程绑定了 ``AppUserModelID = "FlowBench.App"`` 以保证
Windows 10/11 托盘气泡/Toast 正常弹出；而安装程序写入的开始菜单快捷方式
``FlowBench.lnk`` 同样带有 ``FlowBench.App`` 并指向静态的 ``FlowBench.exe,0``。
在 Windows 10/11 上，一旦窗口的 AUMID 命中了开始菜单快捷方式，任务栏按钮会优先
使用快捷方式图标而忽略 ``WM_SETICON``。

本模块保留进程级 ``FlowBench.App``（托盘通知不受影响），仅在主窗口 HWND 上通过
``SHGetPropertyStoreForWindow`` 设置窗口级 ``PKEY_AppUserModel_ID`` 与
``PKEY_AppUserModel_RelaunchIconResource``，并在可见状态下切换主题时调用
``ITaskbarList::DeleteTab`` / ``AddTab`` 通知资源管理器立即重绘任务栏按钮。
"""
from __future__ import annotations

import ctypes
import hashlib
import os
import struct
import sys
import tempfile
from typing import Callable, Iterable, Optional

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QIcon, QImage, QPainter, QPixmap

APP_USER_MODEL_ID_LIGHT = "FlowBench.App"
APP_USER_MODEL_ID_DARK = "FlowBench.App.Dark"
APP_ICON_SIZES = (16, 20, 24, 28, 32, 40, 48, 56, 64, 72, 96, 128, 256)
_APP_ICON_IMAGE_CACHE: dict[tuple[str, tuple[int, ...]], tuple[float, tuple[QImage, ...]]] = {}

_IID_IPROPERTY_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
_FMTID_APP_USER_MODEL = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"
_PID_RELAUNCH_COMMAND = 2
_PID_RELAUNCH_ICON = 3
_PID_RELAUNCH_DISPLAY_NAME = 4
_PID_APP_USER_MODEL_ID = 5

_CLSID_TASKBAR_LIST = "{56FDF344-FD6D-11D0-958A-006097C9A090}"
_IID_ITASKBAR_LIST = "{56FDF342-FD6D-11D0-958A-006097C9A090}"

_VT_EMPTY = 0
_VT_LPWSTR = 31
_COINIT_APARTMENTTHREADED = 0x2
_CLSCTX_INPROC_SERVER = 0x1
_RPC_E_CHANGED_MODE = 0x80010106


def _image_to_dib_ico_frame(image: QImage) -> bytes:
    """将 QImage 编码为 32-bit BGRA BMP/DIB 格式的 ICO 帧（兼容所有 Win32 图标接口）。"""
    argb = image.convertToFormat(QImage.Format_ARGB32)
    w, h = argb.width(), argb.height()
    # ICO 中的 DIB 头高度必须是实际像素高度的 2 倍（XOR 彩色位图 + AND 掩码）
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = bytes(argb.constBits())
    stride = argb.bytesPerLine()
    xor_rows = b"".join(
        bits[y * stride:y * stride + w * 4] for y in range(h - 1, -1, -1)
    )
    mask_stride = ((w + 31) // 32) * 4
    and_mask = b"\x00" * (mask_stride * h)
    return header + xor_rows + and_mask


def _image_to_png_ico_frame(image: QImage) -> bytes:
    """将大尺寸（>=256px）QImage 编码为 PNG 压缩的 ICO 帧。"""
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    try:
        if not image.save(buf, "PNG"):
            return b""
        return bytes(buf.data())
    finally:
        buf.close()


def encode_ico_bytes(images: Iterable[QImage]) -> bytes:
    """将多分辨率方形 QImage 列表打包为标准 Windows ``.ico`` 二进制内容。"""
    frames = []
    for img in images:
        if img is None or img.isNull() or img.width() <= 0 or img.height() <= 0:
            continue
        w, h = img.width(), img.height()
        if w >= 256 or h >= 256:
            payload = _image_to_png_ico_frame(img)
        else:
            payload = _image_to_dib_ico_frame(img)
        if payload:
            frames.append((w, h, payload))
    if not frames:
        return b""

    ico_header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = []
    for w, h, payload in frames:
        entries.append(struct.pack(
            "<BBBBHHII",
            0 if w >= 256 else w,
            0 if h >= 256 else h,
            0, 0, 1, 32,
            len(payload),
            offset,
        ))
        offset += len(payload)
    return ico_header + b"".join(entries) + b"".join(p for _, _, p in frames)


def _default_icon_cache_dirs() -> tuple[str, ...]:
    dirs = []
    for env_key in ("LOCALAPPDATA", "APPDATA"):
        root = os.environ.get(env_key)
        if root:
            dirs.append(os.path.join(root, "FlowBench", "icons"))
    dirs.append(os.path.join(tempfile.gettempdir(), "FlowBench", "icons"))
    return tuple(dict.fromkeys(dirs))


def _file_digest(path: str) -> str:
    h = hashlib.sha1()
    try:
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()[:10]
    except OSError:
        try:
            st = os.stat(path)
            return hashlib.sha1(f"{st.st_size}:{st.st_mtime_ns}".encode()).hexdigest()[:10]
        except OSError:
            return "default"


def ensure_cached_ico(
    source_path: str,
    images: Iterable[QImage],
    *,
    cache_dir: Optional[str] = None,
) -> str:
    """将源 PNG 对应的多分辨率图标写入本地 ``.ico`` 缓存并返回路径。

    文件名包含源文件内容摘要，避免版本升级替换 Logo 后命中 Windows 图标缓存；
    已有同名非空文件时直接复用，不重复写盘。
    """
    if not source_path:
        return ""
    if source_path.lower().endswith(".ico") and os.path.isfile(source_path):
        return os.path.abspath(source_path)

    stem = os.path.splitext(os.path.basename(source_path))[0] or "app_icon"
    digest = _file_digest(source_path)
    filename = f"{stem}_{digest}.ico"

    candidates = (cache_dir,) if cache_dir else _default_icon_cache_dirs()
    ico_bytes = None
    for directory in candidates:
        if not directory:
            continue
        target = os.path.join(directory, filename)
        try:
            if os.path.isfile(target) and os.path.getsize(target) > 0:
                return os.path.abspath(target)
            os.makedirs(directory, exist_ok=True)
            if ico_bytes is None:
                ico_bytes = encode_ico_bytes(images)
                if not ico_bytes:
                    return ""
            fd, tmp_path = tempfile.mkstemp(prefix=f"{stem}_", suffix=".tmp", dir=directory)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(ico_bytes)
                os.replace(tmp_path, target)
            except Exception:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise
            # 顺手清理旧摘要缓存文件（资源管理器仍持有句柄时静默忽略）
            prefix = f"{stem}_"
            try:
                for entry in os.listdir(directory):
                    if entry != filename and entry.startswith(prefix) and entry.endswith(".ico"):
                        try:
                            os.unlink(os.path.join(directory, entry))
                        except OSError:
                            pass
            except OSError:
                pass
            return os.path.abspath(target)
        except OSError:
            continue
    return ""


def get_app_icon_candidates(dark: bool) -> tuple[str, ...]:
    """返回当前主题对应的任务栏与托盘图标候选资源（按优先级排序）。"""
    if dark:
        return ("app_logo_dark.png", "app.ico", "app_logo.png")
    return ("app.ico", "app_logo.png", "app_logo_dark.png")


def render_app_icon_images(path: str, sizes=APP_ICON_SIZES) -> tuple[QImage, ...]:
    """将品牌 PNG 逐级降采样为多分辨率方形 QImage，按 mtime 缓存（不缓存 QPixmap）。"""
    size_key = tuple(sorted({int(sz) for sz in sizes if int(sz) > 0}))
    if not size_key:
        return ()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return ()
    cache_key = (path, size_key)
    cached = _APP_ICON_IMAGE_CACHE.get(cache_key)
    if cached is not None and cached[0] == mtime:
        return cached[1]

    source = QImage(path)
    if source.isNull() or source.width() <= 0 or source.height() <= 0:
        return ()

    # Build a progressive halving pyramid once so small tray/taskbar sizes
    # (16..48 px) retain smooth anti-aliased edges without one-shot aliasing.
    pyramid = [source]
    while max(pyramid[-1].width(), pyramid[-1].height()) >= 32:
        prev = pyramid[-1]
        half_w = max(1, prev.width() // 2)
        half_h = max(1, prev.height() // 2)
        aspect = Qt.IgnoreAspectRatio if prev.width() == prev.height() else Qt.KeepAspectRatio
        step = prev.scaled(half_w, half_h, aspect, Qt.SmoothTransformation)
        if step.isNull() or step.size() == prev.size():
            break
        pyramid.append(step)

    images = []
    for sz in size_key:
        base = pyramid[0]
        for level in pyramid:
            if max(level.width(), level.height()) >= sz:
                base = level
            else:
                break
        if base.width() == sz and base.height() == sz:
            scaled = base
        else:
            scaled = base.scaled(sz, sz, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if scaled.isNull():
            continue
        if scaled.width() != sz or scaled.height() != sz:
            canvas = QImage(sz, sz, QImage.Format_ARGB32_Premultiplied)
            canvas.fill(Qt.transparent)
            painter = QPainter(canvas)
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            painter.drawImage(
                (sz - scaled.width()) // 2,
                (sz - scaled.height()) // 2,
                scaled,
            )
            painter.end()
            scaled = canvas
        images.append(scaled)

    result = tuple(images)
    if result:
        _APP_ICON_IMAGE_CACHE[cache_key] = (mtime, result)
    return result


def load_theme_icon_bundle(
    dark: bool,
    resolve_path: Callable[[str], Optional[object]],
    *,
    cache_dir: Optional[str] = None,
) -> tuple[QIcon, str, str]:
    """按当前深浅主题加载任务栏图标，返回 ``(QIcon, source_path, ico_path)``。

    浅色主题优先使用原始 ``app.ico``；深色主题优先使用 ``app_logo_dark.png``
    构建的多分辨率图标并生成本地缓存 ``.ico``（供 Windows Shell 任务栏属性使用）；
    资源缺失或损坏时自动按优先级回退。
    """
    for name in get_app_icon_candidates(dark):
        resolved = resolve_path(name)
        path = str(resolved) if resolved else ""
        if not path or not os.path.isfile(path):
            continue
        if path.lower().endswith(".ico"):
            icon = QIcon(path)
            if not icon.isNull():
                return icon, path, os.path.abspath(path)
            continue
        images = render_app_icon_images(path)
        if not images:
            continue
        icon = QIcon()
        for img in images:
            icon.addPixmap(QPixmap.fromImage(img))
        if not icon.isNull():
            ico_path = ensure_cached_ico(path, images, cache_dir=cache_dir)
            return icon, path, ico_path
    return QIcon(), "", ""


def default_relaunch_command(main_script_path: Optional[str] = None) -> str:
    """构造写入窗口 PropertyStore 的重启动命令，使固定到任务栏后可正常启动。"""
    exe = os.path.abspath(sys.executable)
    if getattr(sys, "frozen", False):
        return f'"{exe}"'
    if main_script_path and os.path.isfile(main_script_path):
        return f'"{exe}" "{os.path.abspath(main_script_path)}"'
    return f'"{exe}"'


if sys.platform == "win32":
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_ulong),
            ("Data2", ctypes.c_ushort),
            ("Data3", ctypes.c_ushort),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", _GUID), ("pid", ctypes.c_ulong)]

    class _PROPVARIANT(ctypes.Structure):
        _fields_ = [
            ("vt", ctypes.c_ushort),
            ("wReserved1", ctypes.c_ushort),
            ("wReserved2", ctypes.c_ushort),
            ("wReserved3", ctypes.c_ushort),
            ("val1", ctypes.c_void_p),
            ("val2", ctypes.c_void_p),
        ]

    def _make_guid(text: str) -> _GUID:
        g = _GUID()
        ctypes.oledll.ole32.CLSIDFromString(text, ctypes.byref(g))
        return g

    def _com_call(obj: ctypes.c_void_p, slot: int, *argtypes):
        vtable = ctypes.cast(
            ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0],
            ctypes.POINTER(ctypes.c_void_p),
        )
        fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[slot])
        return lambda *args: fn(obj, *args)

    def _com_release(obj: Optional[ctypes.c_void_p]) -> None:
        if obj and obj.value:
            try:
                _com_call(obj, 2)()
            except Exception:
                pass

    def _co_init():
        ole32 = ctypes.windll.ole32
        hr = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED) & 0xFFFFFFFF
        return hr in (0, 1)

    def _co_uninit(initialized: bool) -> None:
        if initialized:
            try:
                ctypes.windll.ole32.CoUninitialize()
            except Exception:
                pass


def apply_window_taskbar_properties(
    hwnd: int,
    *,
    dark: bool,
    ico_path: str = "",
    relaunch_command: str = "",
    display_name: str = "FlowBench",
    app_id: Optional[str] = None,
) -> bool:
    """为指定主窗口 HWND 写入主题对应的 Windows 任务栏 PropertyStore 属性。

    深色模式使用独立的窗口级 AUMID (默认 ``FlowBench.App.Dark``) 与深色 ``.ico``
    资源路径，避免 Windows 10/11 资源管理器强行套用开始菜单 ``FlowBench.lnk``
    中的静态亮色图标；浅色模式恢复 ``FlowBench.App``（或传入的 ``app_id``）与原 ``app.ico``。
    """
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        hwnd_val = int(hwnd)
        if hwnd_val <= 0 or not ctypes.windll.user32.IsWindow(wintypes.HWND(hwnd_val)):
            return False
    except Exception:
        return False

    com_inited = False
    store = ctypes.c_void_p()
    try:
        com_inited = _co_init()
        iid_ps = _make_guid(_IID_IPROPERTY_STORE)
        hr = ctypes.windll.shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(hwnd_val),
            ctypes.byref(iid_ps),
            ctypes.byref(store),
        )
        if hr != 0 or not store.value:
            return False

        fmtid = _make_guid(_FMTID_APP_USER_MODEL)
        set_value = _com_call(
            store, 6, ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT)
        )
        commit = _com_call(store, 7)

        resolved_app_id = app_id or (APP_USER_MODEL_ID_DARK if dark else APP_USER_MODEL_ID_LIGHT)
        entries = [(_PID_APP_USER_MODEL_ID, resolved_app_id)]
        if relaunch_command:
            entries.append((_PID_RELAUNCH_COMMAND, relaunch_command))
        if display_name:
            entries.append((_PID_RELAUNCH_DISPLAY_NAME, display_name))
        if ico_path and os.path.isfile(ico_path):
            entries.append((_PID_RELAUNCH_ICON, f"{os.path.abspath(ico_path)},0"))
        else:
            entries.append((_PID_RELAUNCH_ICON, None))

        for pid, text in entries:
            key = _PROPERTYKEY(fmtid, pid)
            if text is None:
                pv = _PROPVARIANT(_VT_EMPTY, 0, 0, 0, None, None)
                set_value(ctypes.byref(key), ctypes.byref(pv))
            else:
                buf = ctypes.create_unicode_buffer(text)
                pv = _PROPVARIANT(_VT_LPWSTR, 0, 0, 0, ctypes.addressof(buf), None)
                set_value(ctypes.byref(key), ctypes.byref(pv))
        commit()
        return True
    except Exception:
        return False
    finally:
        _com_release(store)
        _co_uninit(com_inited)


def refresh_window_taskbar_button(hwnd: int, *, active: bool = False) -> bool:
    """通过 ``ITaskbarList::DeleteTab`` / ``AddTab`` 促使 Windows 任务栏立即重绘图标。"""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        hwnd_val = int(hwnd)
        if hwnd_val <= 0 or not ctypes.windll.user32.IsWindow(wintypes.HWND(hwnd_val)):
            return False
    except Exception:
        return False

    com_inited = False
    taskbar = ctypes.c_void_p()
    try:
        com_inited = _co_init()
        clsid = _make_guid(_CLSID_TASKBAR_LIST)
        iid = _make_guid(_IID_ITASKBAR_LIST)
        hr = ctypes.windll.ole32.CoCreateInstance(
            ctypes.byref(clsid),
            None,
            _CLSCTX_INPROC_SERVER,
            ctypes.byref(iid),
            ctypes.byref(taskbar),
        )
        if hr != 0 or not taskbar.value:
            return False

        hr_init = _com_call(taskbar, 3)
        add_tab = _com_call(taskbar, 4, wintypes.HWND)
        delete_tab = _com_call(taskbar, 5, wintypes.HWND)
        activate_tab = _com_call(taskbar, 6, wintypes.HWND)
        if hr_init() != 0:
            return False

        win_handle = wintypes.HWND(hwnd_val)
        delete_tab(win_handle)
        add_tab(win_handle)
        if active:
            activate_tab(win_handle)
        return True
    except Exception:
        return False
    finally:
        _com_release(taskbar)
        _co_uninit(com_inited)


def clear_window_taskbar_properties(hwnd: int) -> bool:
    """窗口销毁前清空通过 ``SHGetPropertyStoreForWindow`` 写入的属性（遵循 MS 文档要求）。"""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        hwnd_val = int(hwnd)
        if hwnd_val <= 0 or not ctypes.windll.user32.IsWindow(wintypes.HWND(hwnd_val)):
            return False
    except Exception:
        return False

    com_inited = False
    store = ctypes.c_void_p()
    try:
        com_inited = _co_init()
        iid_ps = _make_guid(_IID_IPROPERTY_STORE)
        hr = ctypes.windll.shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(hwnd_val),
            ctypes.byref(iid_ps),
            ctypes.byref(store),
        )
        if hr != 0 or not store.value:
            return False

        fmtid = _make_guid(_FMTID_APP_USER_MODEL)
        set_value = _com_call(
            store, 6, ctypes.POINTER(_PROPERTYKEY), ctypes.POINTER(_PROPVARIANT)
        )
        commit = _com_call(store, 7)
        empty = _PROPVARIANT(_VT_EMPTY, 0, 0, 0, None, None)
        for pid in (
            _PID_APP_USER_MODEL_ID,
            _PID_RELAUNCH_COMMAND,
            _PID_RELAUNCH_ICON,
            _PID_RELAUNCH_DISPLAY_NAME,
        ):
            key = _PROPERTYKEY(fmtid, pid)
            set_value(ctypes.byref(key), ctypes.byref(empty))
        commit()
        return True
    except Exception:
        return False
    finally:
        _com_release(store)
        _co_uninit(com_inited)
