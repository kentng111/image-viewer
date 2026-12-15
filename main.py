"""Image Viewer - 画像の閲覧・一括リネーム・一括編集・グループ分けツール。

使い方:  python main.py [フォルダ または 画像] [--new-window]
すでに起動していれば、そのウィンドウの新しいタブで開いて終わる(設定でオフ、または --new-window で別ウィンドウ)。
"""
import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication


def _install_error_log():
    """exe(コンソールなし)で動かすとき、予期しないエラーをログに残して画面にも知らせる。"""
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
    from imgviewer import single_instance
    from imgviewer.appsettings import app_settings

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    new_window = single_instance.NEW_WINDOW_ARG in sys.argv[1:]
    paths = [str(Path(a).resolve()) for a in args if Path(a).exists()]
    use_single = single_instance.enabled(app_settings())
    if use_single and not new_window and single_instance.send_to_running(paths):
        return                          # 起動中のウィンドウに渡した

    from imgviewer.icons import app_icon
    from imgviewer.mainwindow import MainWindow
    app.setWindowIcon(app_icon())
    app.setApplicationName("Image Viewer")
    start = Path(paths[0]) if paths else None
    w = MainWindow(start.parent if start and start.is_file() else start)
    if start and start.is_file():
        w.open_paths([str(start)])
    if use_single and not single_instance.is_running():     # --new-window の 2つ目は待ち受けない
        server = single_instance.InstanceServer(app)
        server.pathsReceived.connect(w.receive_paths)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
