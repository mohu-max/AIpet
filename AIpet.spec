# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for AIpet (--onedir + --windowed, slim PySide6 build)."""

import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

PROJECT_ROOT = Path(SPECPATH).resolve()

# Ensure Conda Library/bin and DLLs are searchable so libssl/libcrypto/ffi/expat/lzma/bz2 resolve cleanly
_extra_dll_dirs = [
    Path(sys.prefix) / "Library" / "bin",
    Path(sys.prefix) / "DLLs",
    Path(sys.base_prefix) / "Library" / "bin",
    Path(sys.base_prefix) / "DLLs",
]
_cur_path = os.environ.get("PATH", "")
_prepend = [str(d) for d in _extra_dll_dirs if d.is_dir() and str(d) not in _cur_path]
if _prepend:
    os.environ["PATH"] = os.pathsep.join(_prepend) + os.pathsep + _cur_path

datas = [
    (str(PROJECT_ROOT / "assets" / "app_icon.ico"), "assets"),
    (str(PROJECT_ROOT / "assets" / "builtin_skins"), "assets/builtin_skins"),
]
binaries = []

for pkg in ("certifi", "_sounddevice_data", "_soundfile_data"):
    try:
        datas += collect_data_files(pkg)
    except Exception:
        pass
    try:
        binaries += collect_dynamic_libs(pkg)
    except Exception:
        pass

hiddenimports = [
    "sounddevice",
    "_sounddevice",
    "soundfile",
    "_soundfile",
    "cffi",
    "_cffi_backend",
    "certifi",
    "truststore",
    "mss",
    "mss.windows",
    "PIL",
    "PIL.Image",
    "PIL.JpegImagePlugin",
    "PIL.PngImagePlugin",
    "PIL.WebPImagePlugin",
    "PIL.GifImagePlugin",
    "PIL.IcoImagePlugin",
    "openai",
    "httpx",
    "httpcore",
    "anyio",
    "anyio._backends._asyncio",
    "pydantic",
    "pydantic_core",
    "jiter",
    "sniffio",
    "h11",
    "idna",
]

excludes = [
    # Removed / unused third-party packages
    "gradio",
    "gradio_client",
    "edge_tts",
    "aiohttp",
    "aiohappyeyeballs",
    "aiosignal",
    "frozenlist",
    "multidict",
    "yarl",
    "huggingface_hub",
    "hf_xet",
    "fsspec",
    "yaml",
    "tabulate",
    "tqdm",
    "tkinter",
    "_tkinter",
    "matplotlib",
    "scipy",
    "pandas",
    "torch",
    "IPython",
    "pytest",
    "unittest",
    "pydoc",
    "doctest",
    "PIL._avif",
    "PIL.AvifImagePlugin",
    # Unused heavy PySide6 modules
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtWebView",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuick3D",
    "PySide6.QtQml",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.Qt3DAnimation",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSpatialAudio",
    "PySide6.QtTextToSpeech",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtGraphs",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtLocation",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSerialBus",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtNetwork",
    "PySide6.QtNetworkAuth",
    "PySide6.QtPrintSupport",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtXml",
    "PySide6.QtStateMachine",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtVirtualKeyboard",
    "PySide6.QtHttpServer",
    "PySide6.QtDBus",
    "PySide6.QtConcurrent",
    "PySide6.QtAxContainer",
    "PySide6.QtUiTools",
]

a = Analysis(
    [str(PROJECT_ROOT / "main.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# Trim unused Qt & PIL binaries/plugins/translations to keep dist/AIpet lean
_DROP_BINARY_TOKENS = (
    "qt6webengine",
    "qt6pdf",
    "qt6qml",
    "qt6quick",
    "qt6multimedia",
    "qt63d",
    "qt6network",
    "qt6sql",
    "qt6svg",
    "qt6opengl",
    "qt6dbus",
    "qt6virtualkeyboard",
    "qt6designer",
    "qt6charts",
    "qt6graphs",
    "qt6bluetooth",
    "qt6positioning",
    "qt6location",
    "qt6sensors",
    "qt6serial",
    "qt6printsupport",
    "qt6xml",
    "qt6websockets",
    "qt6httpserver",
    "qpdf.dll",
    "qsvg.dll",
    "qsvgicon.dll",
    "qtiff.dll",
    "qicns.dll",
    "qtga.dll",
    "qwbmp.dll",
    "qdirect2d.dll",
    "qminimal.dll",
    "qoffscreen.dll",
    "opengl32sw.dll",
    "d3dcompiler_47.dll",
    "libegl.dll",
    "libglesv2.dll",
    "avcodec",
    "avformat",
    "avutil",
    "swresample",
    "swscale",
    "_avif.",
    "libportaudio.dylib",
    "libportaudio32bit",
    "libportaudioarm64",
)

_DROP_DATA_TOKENS = (
    "pyside6\\translations\\",
    "pyside6/translations/",
    "pyside6\\resources\\",
    "pyside6/resources/",
    "qtwebengine",
    "aiohttp-",
    "libportaudio.dylib",
    "libportaudio32bit",
    "libportaudioarm64",
)


def _keep_entry(entry, drop_tokens):
    dest = str(entry[0]).lower()
    src = str(entry[1]).lower()
    for tok in drop_tokens:
        if tok in dest or tok in src:
            return False
    return True


a.binaries = [b for b in a.binaries if _keep_entry(b, _DROP_BINARY_TOKENS)]
a.datas = [d for d in a.datas if _keep_entry(d, _DROP_DATA_TOKENS)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AIpet",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(PROJECT_ROOT / "assets" / "app_icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="AIpet",
)
