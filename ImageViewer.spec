# -*- mode: python ; coding: utf-8 -*-
# PyInstaller の設定。build.bat から使う。
#   通常      : dist\ImageViewer\ImageViewer.exe(フォルダ形式。起動が速い)
#   ONEFILE=1 : dist\ImageViewer.exe(1 ファイル。持ち運びやすいが起動が少し遅い)
import os

from PyInstaller.utils.hooks import collect_all

ONEFILE = os.environ.get("ONEFILE") == "1"
NAME = "ImageViewer"
ICON = os.path.join("assets", "app.ico")

datas, binaries, hiddenimports = [], [], []
for pkg in ("pillow_heif",):                       # HEIC/AVIF のネイティブライブラリ
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
hiddenimports += ["PySide6.QtPrintSupport", "PySide6.QtSvg", "pypdf", "piexif"]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia",
              "PySide6.QtCharts", "PySide6.QtDataVisualization"],
    noarchive=False,
)
pyz = PYZ(a.pure)

VERSION = os.path.join("build", "version_info.txt")   # build.bat が tools/make_version_info.py で作る
if not os.path.exists(VERSION):
    VERSION = None

if ONEFILE:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=NAME, icon=ICON, console=False,
              upx=False, runtime_tmpdir=None, version=VERSION)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, icon=ICON, console=False, upx=False,
              version=VERSION)
    coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)
