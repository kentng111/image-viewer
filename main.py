"""Image Viewer - 画像の閲覧・一括リネーム・一括編集・グループ分けツール。

使い方:  python main.py [フォルダ]
"""
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from imgviewer.mainwindow import MainWindow


def _install_error_log():
    """exe(コンソールなし)で動かすとき、予期しないエラーをログに残して画面にも知らせる。"""
    import os
    import traceback

    log_dir = Path(os.environ.get("APPDATA") or Path.home()) / "ImageViewerApp"

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            from datetime import datetime
            with open(log_dir / "error.log", "a", encoding="utf-8") as f:
                f.write(f"--- {datetime.now():%Y-%m-%d %H:%M:%S}\n{text}\n")
        except OSError:
            pass
        try:
            from PySide6.QtWidgets import QMessageBox
            if QApplication.instance():
                QMessageBox.critical(None, "Image Viewer", f"エラーが発生しました。\n{value}\n\n"
                                     f"詳細: {log_dir / 'error.log'}")
        except Exception:
            pass

    sys.excepthook = hook


def main():
    if getattr(sys, "frozen", False):
        _install_error_log()
    if sys.platform == "win32":     # タスクバーに専用アイコンで表示させる
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ImageViewerApp.ImageViewer")
        except Exception:
            pass
    app = QApplication(sys.argv)
    from imgviewer.icons import app_icon
    app.setWindowIcon(app_icon())
    app.setApplicationName("Image Viewer")
    start = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if start and not start.is_dir():
        start = start.parent if start.is_file() else None
    w = MainWindow(start)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
