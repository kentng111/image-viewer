"""「更新を確認…」ダイアログ。GitHub のリリースを調べて、ダウンロード → 入れ替え → 再起動まで行う。

設定(QSettings): update_repo(既定 DEFAULT_REPO)、update_auto(起動時に確認。既定 true)。
"""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QVBoxLayout)

from . import DEFAULT_REPO, __version__, updater
from .helpmark import help_label, with_help
from .helptexts import UPDATE


def get_repo(settings) -> str:
    return updater.normalize_repo(str(settings.value("update_repo", "") or "")) or DEFAULT_REPO


def auto_enabled(settings) -> bool:
    return str(settings.value("update_auto", "true")).lower() != "false"


class _Worker(QObject):
    """ネットワークの処理を別スレッドで行う(画面を固めない)。"""
    checked = Signal(object, str)          # (情報 or None, エラー)
    progress = Signal(int, int)
    prepared = Signal(str, str, str)       # (新しい版のフォルダ, 作業フォルダ, エラー)

    def __init__(self):
        super().__init__()
        self.cancel = False

    def check(self, repo: str):
        def run():
            try:
                self.checked.emit(updater.check(repo), "")
            except Exception as e:
                self.checked.emit(None, str(e))
        threading.Thread(target=run, daemon=True).start()

    def fetch(self, info: dict):
        def run():
            work = updater.new_work_dir()
            try:
                z = updater.download(info, work, lambda a, b: self.progress.emit(a, b), lambda: self.cancel)
                self.prepared.emit(updater.prepare(z, work), work, "")
            except Exception as e:
                updater.cleanup(work)
                self.prepared.emit("", "", str(e))
        threading.Thread(target=run, daemon=True).start()


class UpdateDialog(QDialog):
    def __init__(self, window, settings, auto_check: bool = True):
        super().__init__(window)
        self.win, self.settings = window, settings
        self.info: dict | None = None
        self.setWindowTitle("更新を確認")
        self.resize(540, 420)
        self.w = _Worker()
        self.w.checked.connect(self._on_checked)
        self.w.progress.connect(self._on_progress)
        self.w.prepared.connect(self._on_prepared)

        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"いまのバージョン: {__version__}"))
        row = QHBoxLayout()
        row.addWidget(help_label("GitHub のリポジトリ:", UPDATE["repo"]))
        self.repo = QLineEdit(get_repo(settings))
        self.repo.setPlaceholderText("ユーザー名/リポジトリ名(例: " + DEFAULT_REPO + ")")
        row.addWidget(self.repo, 1)
        self.b_check = QPushButton("更新を確認")
        self.b_check.clicked.connect(self.start_check)
        row.addWidget(self.b_check)
        v.addLayout(row)
        self.auto = QCheckBox("起動時に新しいバージョンがあるか確認する")
        self.auto.setChecked(auto_enabled(settings))
        self.auto.toggled.connect(lambda on: settings.setValue("update_auto", "true" if on else "false"))
        v.addLayout(with_help(self.auto, UPDATE["auto"]))
        self.state = QLabel("")
        self.state.setWordWrap(True)
        v.addWidget(self.state)
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setPlaceholderText("新しいバージョンがあると、ここに変更内容が表示されます")
        v.addWidget(self.notes, 1)
        self.bar = QProgressBar()
        self.bar.hide()
        v.addWidget(self.bar)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.b_update = QPushButton("ダウンロードして更新(アプリが再起動します)")
        self.b_update.setEnabled(False)
        self.b_update.clicked.connect(self.start_update)
        b_close = QPushButton("閉じる")
        b_close.clicked.connect(self.reject)
        btns.addWidget(self.b_update)
        btns.addWidget(b_close)
        v.addLayout(btns)
        if auto_check:
            self.start_check()

    def _save_repo(self) -> str:
        repo = updater.normalize_repo(self.repo.text())
        if repo:
            self.repo.setText(repo)
            self.settings.setValue("update_repo", "" if repo == DEFAULT_REPO else repo)
        return repo

    def start_check(self):
        repo = self._save_repo()
        if not repo:
            self.state.setText("リポジトリを「ユーザー名/リポジトリ名」の形で入力してください。")
            return
        self.b_check.setEnabled(False)
        self.b_update.setEnabled(False)
        self.state.setText("確認しています…")
        self.w.check(repo)

    def _on_checked(self, info, err):
        self.b_check.setEnabled(True)
        if info is None:
            self.state.setText(f"確認できませんでした: {err}")
            return
        self.info = info
        self.notes.setPlainText(info["notes"])
        if info["newer"]:
            msg = f"新しいバージョン {info['version']} があります。"
            if updater.app_dir() is None:
                msg += "(ソースから実行しているため自動更新はできません。git pull で更新してください)"
            self.state.setText(msg)
            self.b_update.setEnabled(updater.app_dir() is not None)
        else:
            self.state.setText(f"最新です(公開されている最新版は {info['version']})。")

    def start_update(self):
        if not self.info:
            return
        self.b_update.setEnabled(False)
        self.b_check.setEnabled(False)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.state.setText("ダウンロードしています…")
        self.w.cancel = False
        self.w.fetch(self.info)

    def reject(self):
        self.w.cancel = True
        super().reject()

    def _on_progress(self, got: int, total: int):
        if total:
            self.bar.setRange(0, total)
            self.bar.setValue(got)
            self.state.setText(f"ダウンロードしています… {got // 1024 // 1024} / {total // 1024 // 1024} MB")

    def _on_prepared(self, new_dir: str, work: str, err: str):
        self.bar.hide()
        self.b_check.setEnabled(True)
        if err:
            self.state.setText(f"更新できませんでした: {err}")
            self.b_update.setEnabled(True)
            return
        try:
            proc = updater.launch_swap(new_dir, work)
        except Exception as e:
            updater.cleanup(work)
            self.state.setText(f"更新できませんでした: {e}")
            return
        self.state.setText("入れ替えのため、アプリを終了します…")
        self.accept()
        self.win.close()
        if self.win.isVisible():              # 終了をキャンセルされた → 入れ替えも取りやめる
            proc.terminate()
            updater.cleanup(work)
            QMessageBox.information(self.win, "Image Viewer", "終了が取り消されたため、更新を中止しました。")
