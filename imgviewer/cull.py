"""ふるい分けモード(カリング)。

1枚ずつ大きく表示し、キー1つで「残す / 不要」の印を付けて次へ進む。最後にまとめて片付ける:
不要をごみ箱へ(確認あり・ごみ箱から戻せる)/ 残すを一覧で選ぶ / 色タグにする(残す = 緑、不要 = 赤)。
印はこの画面の中だけのもの(画像ファイルには何も書かない)。
キー: P か ↑ = 残す、X か ↓ = 不要、U = 印を外す、← → 前後、1〜5 星、0 全体表示、Esc 終わる。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout)

from .helpmark import HelpMark
from .helptexts import CULL
from .icons import themed
from .qtutil import load_qimage
from .viewer import ImageView

KEEP, REJECT = "keep", "reject"
MARK_TEXT = {KEEP: "残す", REJECT: "不要", None: "未定"}
MARK_COLOR = {KEEP: "#2f9e44", REJECT: "#e03131", None: "#868e96"}


class CullDialog(QDialog):
    def __init__(self, window, files: list[Path], start: int = 0):
        super().__init__(window)
        self.win = window
        self.labels = getattr(window, "labels", None)
        self.files = [Path(p) for p in files]
        self.index = max(0, min(start, len(self.files) - 1)) if self.files else 0
        self.marks: dict[Path, str] = {}
        self.result_action = None
        self.setWindowTitle("ふるい分け")
        self.resize(1300, 860)

        self.view = ImageView()
        self.view.setBackgroundBrush(Qt.GlobalColor.black)
        self.badge = QLabel()
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setMinimumWidth(80)
        self.name = QLabel()
        self.counts = QLabel()
        self.counts.setObjectName("muted")

        self.b_keep = QPushButton("残す")
        self.b_keep.setToolTip("残す (P / ↑)")
        themed(self.b_keep, "check-all", "text", 15)
        self.b_keep.clicked.connect(lambda: self.mark(KEEP))
        self.b_reject = QPushButton("不要")
        self.b_reject.setToolTip("不要 (X / ↓)")
        themed(self.b_reject, "trash", "text", 15)
        self.b_reject.clicked.connect(lambda: self.mark(REJECT))
        self.b_clear = QPushButton("印を外す")
        self.b_clear.setToolTip("印を外す (U)")
        themed(self.b_clear, "undo", "text", 15)
        self.b_clear.clicked.connect(lambda: self.mark(None))
        b_prev = QPushButton("前へ")
        themed(b_prev, "chevron-left", "text", 15)
        b_prev.clicked.connect(lambda: self.go(-1))
        b_next = QPushButton("次へ")
        themed(b_next, "chevron-right", "text", 15)
        b_next.clicked.connect(lambda: self.go(+1))
        self.auto = QCheckBox("印を付けたら次へ")
        self.auto.setChecked(True)
        self.b_done = QPushButton("終わる…")
        self.b_done.setToolTip("片付け方を選んで終わります (Esc)")
        self.b_done.clicked.connect(lambda: self.finish())

        row1 = QHBoxLayout()
        row1.addWidget(self.badge)
        row1.addWidget(self.name, 1)
        row1.addWidget(self.counts)
        row2 = QHBoxLayout()
        for b in (b_prev, b_next):
            row2.addWidget(b)
        row2.addSpacing(16)
        for b in (self.b_keep, self.b_reject, self.b_clear):
            row2.addWidget(b)
        row2.addWidget(self.auto)
        row2.addWidget(HelpMark(CULL["auto"]))
        row2.addStretch(1)
        hint = QLabel("P/↑ 残す   X/↓ 不要   U 外す   ←→ 前後   1〜5 星   Esc 終わる")
        hint.setObjectName("muted")
        row2.addWidget(hint)
        row2.addWidget(self.b_done)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self.view, 1)
        lay.addLayout(row1)
        lay.addLayout(row2)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)          # フォーカスで青い主ボタンにならないように
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._show()

    # ---- 表示
    def current(self) -> Path | None:
        return self.files[self.index] if self.files else None

    def _show(self):
        p = self.current()
        if p is None:
            self.view.set_image(None)
            self.name.setText("画像がありません")
            return
        try:
            self.view.set_image(load_qimage(p, 3000))
        except Exception as e:  # noqa: BLE001
            self.view.set_image(None)
            self.name.setText(f"表示できません: {e}")
        self._update_info()

    def _update_info(self):
        p = self.current()
        if p is None:
            return
        m = self.marks.get(p)
        self.badge.setText(MARK_TEXT[m])
        self.badge.setStyleSheet(f"background:{MARK_COLOR[m]}; color:white; border-radius:6px; padding:3px 10px;"
                                 "font-weight:bold;")
        stars = ""
        if self.labels is not None and self.labels.rating_of(p):
            stars = "    " + "★" * self.labels.rating_of(p)
        self.name.setText(f"{self.index + 1} / {len(self.files)}    {p.name}{stars}")
        k, r = self.count(KEEP), self.count(REJECT)
        self.counts.setText(f"残す {k}   不要 {r}   未定 {len(self.files) - k - r}")

    def count(self, kind: str) -> int:
        return sum(1 for v in self.marks.values() if v == kind)

    # ---- 操作
    def go(self, d: int):
        if self.files:
            self.index = max(0, min(len(self.files) - 1, self.index + d))
            self._show()

    def mark(self, kind: str | None):
        p = self.current()
        if p is None:
            return
        if kind is None:
            self.marks.pop(p, None)
        else:
            self.marks[p] = kind
        if kind is not None and self.auto.isChecked() and self.index < len(self.files) - 1:
            self.go(+1)
        else:
            self._update_info()

    def rate(self, n: int):
        p = self.current()
        if p is not None and self.labels is not None:
            self.labels.set_rating([p], n)
            self._update_info()

    def keyPressEvent(self, e: QKeyEvent):
        k = e.key()
        if k in (Qt.Key.Key_P, Qt.Key.Key_Up):
            self.mark(KEEP)
        elif k in (Qt.Key.Key_X, Qt.Key.Key_Down, Qt.Key.Key_Delete):
            self.mark(REJECT)
        elif k == Qt.Key.Key_U:
            self.mark(None)
        elif k in (Qt.Key.Key_Right, Qt.Key.Key_Space, Qt.Key.Key_PageDown):
            self.go(+1)
        elif k in (Qt.Key.Key_Left, Qt.Key.Key_Backspace, Qt.Key.Key_PageUp):
            self.go(-1)
        elif Qt.Key.Key_1 <= k <= Qt.Key.Key_5:
            self.rate(k - Qt.Key.Key_0)
        elif k == Qt.Key.Key_0:
            self.view.resetTransform()
            self.view.fit_now()
        elif k == Qt.Key.Key_Escape:
            self.finish()
        else:
            super().keyPressEvent(e)

    # ---- 終わる
    def ask_finish(self) -> str:
        """片付け方を聞く。戻り値: trash / select / tag / discard / cancel。"""
        k, r = self.count(KEEP), self.count(REJECT)
        box = QMessageBox(self)
        box.setWindowTitle("ふるい分けを終わる")
        box.setText(f"残す {k} 枚、不要 {r} 枚、未定 {len(self.files) - k - r} 枚です。どうしますか?")
        box.setInformativeText("ごみ箱へ移した画像は、ごみ箱から元に戻せます。")
        b_trash = box.addButton(f"不要 {r} 枚をごみ箱へ", QMessageBox.ButtonRole.AcceptRole)
        b_trash.setEnabled(r > 0)
        b_tag = box.addButton("色タグにする(残す=緑・不要=赤)", QMessageBox.ButtonRole.ActionRole)
        b_sel = box.addButton(f"残す {k} 枚を一覧で選ぶ", QMessageBox.ButtonRole.ActionRole)
        b_sel.setEnabled(k > 0)
        b_drop = box.addButton("印を捨てて閉じる", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("続ける", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return {b_trash: "trash", b_tag: "tag", b_sel: "select", b_drop: "discard"}.get(box.clickedButton(), "cancel")

    def finish(self, choice: str | None = None):
        if not self.marks:
            self.result_action = "close"
            self.accept()
            return
        choice = choice or self.ask_finish()
        keep = [p for p in self.files if self.marks.get(p) == KEEP]
        reject = [p for p in self.files if self.marks.get(p) == REJECT]
        if choice == "cancel":
            return
        if choice == "trash" and reject:
            gone, failed = self.win.trash_files(reject)
            if failed:
                QMessageBox.warning(self, "移せなかった画像", "\n".join(failed[:10]))
            self.win.statusBar().showMessage(f"不要 {len(gone)} 枚をごみ箱へ移しました", 6000)
        elif choice == "tag" and self.labels is not None:
            if keep:
                self.labels.set_color(keep, "green")
            if reject:
                self.labels.set_color(reject, "red")
            self.win.statusBar().showMessage(f"残す {len(keep)} 枚を緑、不要 {len(reject)} 枚を赤の色タグにしました", 6000)
        elif choice == "select":
            strip = self.win.strip
            here = [p for p in keep if p in strip.shown]
            if here:
                strip.select(here)
        self.result_action = choice
        self.accept()

    def reject(self):
        """Esc や×ボタンでも、印があれば片付け方を聞く。"""
        if self.result_action is None and self.marks:
            self.finish()
        else:
            super().reject()

    def done(self, r):
        if self.result_action is None and self.marks and r == QDialog.DialogCode.Rejected:
            return
        super().done(r)
