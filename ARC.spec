# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build specification for ARC Desktop Music Player (lean single-file Windows .exe)."""

from pathlib import Path

block_cipher = None
ROOT = Path(SPECPATH)

# Exclude heavy standard-library and unused Qt modules so the single-file .exe stays compact
EXCLUDED_MODULES = [
    "tkinter",
    "_tkinter",
    "unittest",
    "pydoc",
    "doctest",
    "test",
    "PIL",
    "setuptools",
    "pkg_resources",
    "distutils",
    "PyQt6.QtBluetooth",
    "PyQt6.QtDBus",
    "PyQt6.QtDesigner",
    "PyQt6.QtHelp",
    "PyQt6.QtNfc",
    "PyQt6.QtOpenGL",
    "PyQt6.QtOpenGLWidgets",
    "PyQt6.QtPdf",
    "PyQt6.QtPdfWidgets",
    "PyQt6.QtPositioning",
    "PyQt6.QtPrintSupport",
    "PyQt6.QtQml",
    "PyQt6.QtQuick",
    "PyQt6.QtQuick3D",
    "PyQt6.QtQuickWidgets",
    "PyQt6.QtRemoteObjects",
    "PyQt6.QtSensors",
    "PyQt6.QtSerialPort",
    "PyQt6.QtSpatialAudio",
    "PyQt6.QtSql",
    "PyQt6.QtStateMachine",
    "PyQt6.QtSvg",
    "PyQt6.QtSvgWidgets",
    "PyQt6.QtTest",
    "PyQt6.QtTextToSpeech",
    "PyQt6.QtWebChannel",
    "PyQt6.QtWebSockets",
    "PyQt6.QtXml",
]

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[(str(ROOT / "assets"), "assets")],
    hiddenimports=[
        "mutagen.id3",
        "mutagen.mp3",
        "mutagen.flac",
        "mutagen.mp4",
        "mutagen.oggvorbis",
        "mutagen.oggopus",
        "mutagen.wave",
        "mutagen.asf",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    noarchive=False,
    optimize=1,
)

# Drop unused Qt translations, software OpenGL fallback (~20 MB), and unneeded plugins
_SKIP_BINARY_SUBSTRINGS = (
    "opengl32sw.dll",
    "qt6quick",
    "qt6qml",
    "qt6pdf",
    "qt6sql",
    "qt6designer",
    "qt6help",
    "qt6virtualkeyboard",
    "qt6test",
    "qt6svg",
    "qt6printsupport",
    "sqldrivers\\",
    "sqldrivers/",
    "generic\\",
    "generic/",
    "iconengines\\",
    "iconengines/",
    "qtiff.dll",
    "qtga.dll",
    "qwbmp.dll",
    "qicns.dll",
)

a.binaries = [
    entry
    for entry in a.binaries
    if not any(sub in entry[0].lower() or sub in entry[1].lower() for sub in _SKIP_BINARY_SUBSTRINGS)
]

a.datas = [
    entry
    for entry in a.datas
    if "pyqt6\\qt6\\translations\\" not in entry[0].lower()
    and "pyqt6/qt6/translations/" not in entry[0].lower()
]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ARC",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "icons" / "arc_icon.ico"),
)
