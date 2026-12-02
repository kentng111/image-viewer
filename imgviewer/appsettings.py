"""アプリ設定(QSettings)の生成。環境変数 IMGVIEWER_INI があればその INI ファイルを使う(テスト用の隔離)。"""
import os

from PySide6.QtCore import QSettings


def app_settings() -> QSettings:
    ini = os.environ.get("IMGVIEWER_INI")
    if ini:
        return QSettings(ini, QSettings.Format.IniFormat)
    return QSettings("ImageViewerApp", "ImageViewer")
