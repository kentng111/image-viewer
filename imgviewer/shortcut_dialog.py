"""ショートカット一覧の画面(F1)。メニューの機能のキーと、画面ごとの固定のキーを表で表示し、文字で絞り込める。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QLabel, QLineEdit, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

# (キー, 操作, 場所) — アクションに登録されていない固定のキー
FIXED_KEYS = (
    ("← →", "前の画像 / 次の画像", "プレビュー"),
    ("Enter / ダブルクリック", "拡大ビューアで開く", "プレビュー・一覧"),
    ("ホイール", "拡大・縮小", "プレビュー・拡大ビューア"),
    ("← → ↑ ↓ / Space / Backspace", "前後の画像", "拡大ビューア"),
    ("0", "全体表示", "拡大ビューア"),
    ("1", "等倍", "拡大ビューア"),
    ("+ / -", "拡大 / 縮小", "拡大ビューア"),
    ("F", "全画面の切り替え", "拡大ビューア"),
    ("Esc", "画像だけ表示をやめる", "プレビュー"),
    ("Esc", "閉じる", "拡大ビューア"),
    ("Space", "一時停止 / 再開", "スライドショー"),
    ("← → / クリック・右クリック / ホイール", "前後の画像", "スライドショー"),
    ("↑ / ↓", "切り替えの間隔を長く / 短く", "スライドショー"),
    ("R", "順番のシャッフル(もう一度で元の順)", "スライドショー"),
    ("Esc", "終了", "スライドショー"),
    ("P / ↑", "残す(印を付けて次へ)", "ふるい分け"),
    ("X / ↓ / Del", "不要(印を付けて次へ)", "ふるい分け"),
    ("U", "印を外す", "ふるい分け"),
    ("← → / Space", "前後の画像", "ふるい分け"),
    ("1〜5", "星を付ける", "ふるい分け・並べて比べる"),
    ("Esc", "終わる(片付け方を選ぶ)", "ふるい分け"),
    ("クリック / ← →", "画像を選ぶ", "並べて比べる"),
    ("ホイール / + / -", "ズーム(連動)", "並べて比べる"),
    ("0", "全体表示", "並べて比べる"),
    ("Del", "グループから外す(元のファイルは残る)", "グループ"),
    ("Alt+← / Alt+→ / Alt+↑", "戻る / 進む / 親フォルダへ", "画像一覧"),
    ("ダブルクリック / 中クリック", "フォルダに入る / 新しいタブで開く", "画像一覧"),
    ("ドラッグ&ドロップ", "画像をグループへ追加(空き場所なら新規グループ)", "グループ"),
    ("ヘッダのダブルクリック", "グループの最小化 / 展開", "グループ"),
    ("ホイール", "ページ送り", "PDF のプレビュー"),
)

HINT = "ツールバーを右クリックすると、ボタンの表示形式やカスタマイズを変更できます。"


def action_rows(actions: dict) -> list[tuple[str, str, str]]:
    """{id: QAction} から (キー, 操作, 場所) の行を作る。キーのないものは除く。"""
    rows = []
    for a in actions.values():
        keys = "、".join(s.toString(QKeySequence.SequenceFormat.NativeText) for s in a.shortcuts())
        if keys:
            rows.append((keys, a.text().replace("&", "").rstrip("…"), "どこでも"))
    return rows


class ShortcutDialog(QDialog):
    def __init__(self, parent, actions: dict):
        super().__init__(parent)
        self.setWindowTitle("ショートカット一覧")
        self.resize(640, 600)
        self.rows = action_rows(actions) + list(FIXED_KEYS)
        v = QVBoxLayout(self)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("絞り込み(例: グループ、Ctrl、ビューア)")
        self.filter.setClearButtonEnabled(True)
        try:
            from .icons import svg_icon
            self.filter.addAction(svg_icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        except Exception:
            pass
        self.filter.textChanged.connect(self._apply_filter)
        v.addWidget(self.filter)
        self.table = QTableWidget(len(self.rows), 3)
        self.table.setHorizontalHeaderLabels(["キー", "操作", "場所"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        for r, row in enumerate(self.rows):
            for c, text in enumerate(row):
                it = QTableWidgetItem(text)
                if c == 0:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.table.setItem(r, c, it)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        v.addWidget(self.table, 1)
        hint = QLabel(HINT)
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        v.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).setText("閉じる")
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.filter.setFocus(Qt.FocusReason.OtherFocusReason)

    def _apply_filter(self, text: str):
        t = text.strip().lower()
        for r, row in enumerate(self.rows):
            self.table.setRowHidden(r, bool(t) and not any(t in s.lower() for s in row))

    def visible_count(self) -> int:
        return sum(not self.table.isRowHidden(r) for r in range(self.table.rowCount()))
