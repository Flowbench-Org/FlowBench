# -*- mode: python ; coding: utf-8 -*-
# FlowBench-Setup-<version>.exe: our own installer (replaces Inno Setup).
# Build order: build_all.ps1 -> Uninstall.spec -> tools/make_payload.py -> this.
import json
import os

with open(os.path.join("build", "payload", "payload.json"), encoding="utf-8") as fh:
    VERSION = json.load(fh)["version"]

a = Analysis(
    ["flowbench_installer/setup_main.py"], pathex=["."], binaries=[],
    datas=[
        ("build/payload/FlowBench-payload.tar.xz", "payload"),
        ("build/payload/payload.json", "payload"),
        ("app.ico", "."),
        ("app_logo.png", "."),
        ("app_logo_dark.png", "."),
    ],
    hiddenimports=["shiboken6.Shiboken"], hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=["requests", "urllib3", "cryptography", "paho", "icmplib", "tkinter",
              "numpy", "torch", "scipy", "pandas", "matplotlib", "IPython",
              "PIL", "colorthief",
              "PySide6.QtCharts", "PySide6.QtNetwork", "PySide6.QtMultimedia",
              "PySide6.QtWebEngineCore", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf",
              "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.Qt3DCore",
              "PySide6.QtVirtualKeyboard"],
    noarchive=False,
)

# Same ICU + unused Qt DLL exclusions as Uninstall.spec so the setup wrapper
# stays compact (~29 MB instead of ~47 MB).
_DROP_BINARIES = {
    "icuuc.dll", "icudt78.dll",
    # Software OpenGL / Direct3D compiler: unused by a plain widgets window.
    "opengl32sw.dll", "d3dcompiler_47.dll",
    "qt6pdf.dll", "qpdf.dll", "qt6quick.dll", "qt6qml.dll",
    "qt6qmlmodels.dll", "qt6network.dll", "qt6virtualkeyboard.dll",
}
a.binaries = [
    item for item in a.binaries
    if os.path.basename(item[0]).lower() not in _DROP_BINARIES
]
# Qt's own translations: the installer carries its own Chinese and English text.
a.datas = [
    item for item in a.datas
    if not item[0].replace("\\", "/").lower().startswith("pyside6/translations/")
]

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=f"FlowBench-Setup-{VERSION}",
          console=False, upx=False, icon="app.ico")
