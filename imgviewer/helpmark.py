"""ヘルプマーク(丸に ?)。マウスを乗せるとすぐ、短い操作説明を出す。クリックでも出す。

使い方:
    help_label("角度", "細かく回して…")      → 項目名 + マーク(QFormLayout の左側に)
    with_help(チェックボックス, "説明")       → 部品 + マーク(横並びのレイアウト)
    HelpMark("説明")                        → マークだけ(横並びの行に足す)
"""
from __future__ import annotations

import html

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QToolButton, QToolTip, QWidget

from .icons import themed


def _rich(tip: str) -> str:
    """改行を活かし、長い行は折り返す HTML にする。

    Qt のツールチップは max-width を無視して狭く折り返すので、幅を決めた表で包む(短い説明は表を使わない)。
    """
    lines = tip.splitlines()
    body = "<br>".join(html.escape(line) for line in lines)
    if max((len(x) for x in lines), default=0) <= 24:
        return f"<span>{body}</span>"
    return f"<table width='340' cellpadding='0' cellspacing='0'><tr><td>{body}</td></tr></table>"


class HelpMark(QToolButton):
    """丸に ? のマーク。ホバーで説明を即表示。"""

    def __init__(self, tip: str, parent=None):
        super().__init__(parent)
        self.setObjectName("helpMark")
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.WhatsThisCursor)
        themed(self, "help", "muted", 15)
        self.set_tip(tip)
        self.clicked.connect(self.show_tip)

    def set_tip(self, tip: str):
        self.tip = tip
        self.setToolTip(_rich(tip))          # 念のため通常のツールチップにも(キーボード操作・読み上げ用)

    def show_tip(self):
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height() + 2)), self.toolTip(), self)

    def enterEvent(self, e):
        self.show_tip()
        super().enterEvent(e)

    def leaveEvent(self, e):
        QToolTip.hideText()
        super().leaveEvent(e)


def _row(*widgets, stretch: bool) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(3)
    for x in widgets:
        lay.addWidget(x)
    if stretch:
        lay.addStretch(1)
    return w


def help_label(text: str, tip: str) -> QWidget:
    """フォームの項目名 + ヘルプマーク。"""
    w = _row(QLabel(text), HelpMark(tip), stretch=True)
    w.setObjectName("helpLabel")
    return w


def with_help(widget: QWidget, tip: str) -> QHBoxLayout:
    """部品の右にヘルプマークを置いた横並び(レイアウト)。

    部品を別のウィジェットに入れないので、丸いボタン(QRadioButton)の連動が切れない。
    QFormLayout.addRow("", …) や QVBoxLayout.addLayout(…) にそのまま渡す。
    """
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(3)
    lay.addWidget(widget)
    lay.addWidget(HelpMark(tip))
    lay.addStretch(1)
    return lay


def marks_in(widget: QWidget) -> list[HelpMark]:
    return widget.findChildren(HelpMark)
