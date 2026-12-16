"""「グループ」タブ: グループごとのカードを並べ、フォルダ一覧からドラッグ&ドロップで追加する。

カードは ×(すぐ閉じる)・最小化・幅/高さの変更・見出しのドラッグによる並べ替え・グループごとの表示形式/サムネサイズに対応。
並べ方は横(カードを左から右へ)と縦(上から下へ)。グループの中のグループ(子)は親カードの中に縦に並べる。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QBoxLayout, QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea,
                               QSizePolicy, QSlider, QToolButton, QVBoxLayout, QWidget)

from .icons import themed
from .panes import SORTS, VIEW_MODES, ElidedLabel, ThumbPane, mime_paths

CARD_W = 272
RAIL_W = 44          # 最小化したときの細い幅
MIN_W, MAX_W = 150, 4000
MIN_H, MAX_H = 90, 3000
CARD_H = 300         # 縦に並べたとき・子グループの一覧の高さ
THUMB_MIN, THUMB_MAX = 32, 800
QWIDGETSIZE_MAX = 16777215
CARD_VIEWS = tuple(v for v in VIEW_MODES if v[1] != "strip")
WIDTHS = (("狭い", 200), ("標準", CARD_W), ("広い", 420), ("とても広い", 640), ("特大", 960))
GROUP_SORTS = (("名前順", "name"), ("名前の逆順", "name_r"), ("枚数が多い順", "count_r"), ("枚数が少ない順", "count"))


class CardPane(ThumbPane):
    """グループ 1 つぶんのサムネイル一覧(ヘッダなし)。"""
    kind = "card"
    fit_aspect = True

    def __init__(self, ctx, group: str, card: "GroupCard"):
        super().__init__(ctx, accept_drop=True, mode="bare")
        self.fit_width = bool(ctx.store.get_meta(group, "fit", False))
        self.group = group
        self.card = card
        self.show_tags = False          # カード内は全部同じグループなので丸マークは出さない
        st = ctx.store
        self.size_slider.setRange(THUMB_MIN, THUMB_MAX)
        self.size_slider.setValue(int(st.get_meta(group, "size", 82)))
        si = self.sort_box.findData(st.get_meta(group, "sort", "name"))
        self.sort_box.setCurrentIndex(max(0, si))
        mode = st.get_meta(group, "view", "grid")
        self.set_view_mode(mode if mode in dict((v, t) for t, v in CARD_VIEWS) else "grid", initial=True)
        # 変更を保存(中身は変わらないので changed は出さない)
        self.size_slider.valueChanged.connect(lambda v: st.set_meta(self.group, size=v))
        self.sort_box.currentIndexChanged.connect(lambda: st.set_meta(self.group, sort=self.sort_box.currentData()))
        self.view_changed.connect(lambda m: st.set_meta(self.group, view=m))
        self.list.dropped.connect(self._dropped)
        self.refresh()

    def source_paths(self):
        return self.ctx.store.members(self.group)

    def empty_text(self):
        return "ここへドラッグして追加"

    def _dropped(self, paths: list[Path]):
        self.ctx.assign(paths, self.group)

    def set_active(self, on: bool):
        self.card.set_active(on)

    def spec(self):
        return {"kind": "card", "name": self.group}


class CardHeader(QWidget):
    """ドラッグで並べ替えできる見出し。ダブルクリックで最小化/展開。"""
    dragging = Signal(QPoint)      # カーソルのグローバル位置
    toggled = Signal()

    def __init__(self):
        super().__init__()
        self._down = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("ドラッグで並べ替え / ダブルクリックで最小化")

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._down = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            e.accept()

    def mouseMoveEvent(self, e):
        if self._down:
            self.dragging.emit(e.globalPosition().toPoint())

    def mouseReleaseEvent(self, e):
        self._down = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, e):
        self._down = False
        self.toggled.emit()


class VLabel(QWidget):
    """縦書き(上から下)のラベル。最小化したカードの名前表示に使う。"""

    def __init__(self, text=""):
        super().__init__()
        self._t = text
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setMinimumHeight(40)

    def setText(self, t):
        self._t = t
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        f = p.font()
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        p.setPen(self.palette().windowText().color())
        p.translate(self.width() / 2 - (fm.ascent() - fm.descent()) / 2, 0)
        p.rotate(90)
        p.drawText(0, 0, fm.elidedText(self._t, Qt.TextElideMode.ElideRight, max(10, self.height() - 4)))


class Grip(QWidget):
    """カードの右端(幅)・一覧の下端(高さ)をドラッグして大きさを変える。"""
    resized = Signal(int)

    def __init__(self, target: QWidget, vertical: bool = False):
        super().__init__()
        self.target = target
        self.vertical = vertical
        if vertical:
            self.setFixedHeight(7)
            self.setCursor(Qt.CursorShape.SizeVerCursor)
            self.setToolTip("ドラッグで高さを変更")
        else:
            self.setFixedWidth(7)
            self.setCursor(Qt.CursorShape.SizeHorCursor)
            self.setToolTip("ドラッグで幅を変更")
        self._p0 = self._s0 = 0
        self.setObjectName("widthGrip")

    def _pos(self, e):
        p = e.globalPosition().toPoint()
        return p.y() if self.vertical else p.x()

    def mousePressEvent(self, e):
        self._p0 = self._pos(e)
        self._s0 = self.target.height() if self.vertical else self.target.width()

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            v = self._s0 + self._pos(e) - self._p0
            self.resized.emit(max(MIN_H, min(MAX_H, v)) if self.vertical else max(MIN_W, min(MAX_W, v)))


WidthGrip = Grip     # 以前の名前


class GroupCard(QFrame):
    def __init__(self, ctx, group: str):
        super().__init__()
        self.ctx = ctx
        self.group = group
        self.setObjectName("groupCard")
        self.active = False
        self.stacked = False        # True = 縦に並べる/子グループ(幅は入れ物いっぱい、一覧の高さを決める)
        self.collapsed = bool(ctx.store.get_meta(group, "collapsed", False))
        self.card_w = int(ctx.store.get_meta(group, "width", CARD_W))
        self.card_h = int(ctx.store.get_meta(group, "height", CARD_H))
        self.setFixedWidth(self.card_w)

        self.pane = CardPane(ctx, group, self)

        # ---- 見出し 1 段目: (空き = つかんで並べ替え) 表示方法 _ … ×
        self.head = CardHeader()
        self.head.setObjectName("cardHeader")
        hv = QVBoxLayout(self.head)
        hv.setContentsMargins(8, 4, 4, 6)
        hv.setSpacing(2)
        r1 = QHBoxLayout()
        r1.setSpacing(2)
        self.view_box = QComboBox()
        self.view_box.setToolTip("このグループの表示方法")
        for t, v in CARD_VIEWS:
            self.view_box.addItem(t, v)
        self.view_box.setCurrentIndex(max(0, self.view_box.findData(self.pane.view_mode)))
        self.view_box.currentIndexChanged.connect(lambda: self.pane.set_view_mode(self.view_box.currentData()))
        self.view_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.pane.view_changed.connect(self._sync_view_box)
        self.b_min = self._hbtn("minus", "最小化 / 元に戻す", self.toggle_collapsed)
        self.menu_btn = QToolButton()
        themed(self.menu_btn, "dots", "muted", 15)
        self.menu_btn.setObjectName("cardMenu")
        self.menu_btn.setAutoRaise(True)
        self.menu_btn.setToolTip("このグループの操作")
        self.menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QMenu(self.menu_btn)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.menu_btn.setMenu(self.menu)
        self.b_close = self._hbtn("x", "このグループを閉じる(画像ファイルは残ります。「閉じたグループを戻す」で復元)",
                                  lambda: ctx.close_group(self.group))
        r1.addStretch(1)
        for w_ in (self.view_box, self.b_min, self.menu_btn, self.b_close):
            r1.addWidget(w_)
        # ---- 2 段目: ● グループ名(長くても折り返して全部見せる) 枚数
        r2 = QHBoxLayout()
        r2.setSpacing(6)
        self.dot = QLabel()
        self.dot.setFixedSize(16, 16)
        self.name = QLabel(group)
        self.name.setObjectName("paneTitle")
        self.name.setWordWrap(True)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.count = QLabel()
        self.count.setObjectName("muted")
        for w_ in (self.dot, self.name, self.count):
            w_.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        r2.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignTop)
        r2.addWidget(self.name, 1)
        r2.addWidget(self.count, 0, Qt.AlignmentFlag.AlignTop)
        hv.addLayout(r1)
        hv.addLayout(r2)
        self.head.toggled.connect(self.toggle_collapsed)

        # ---- サムネイルの大きさ: [最小] ─────── [最大]
        sl = self.pane.size_slider
        sl.setMinimumWidth(40)
        sl.setMaximumWidth(QWIDGETSIZE_MAX)
        sl.setToolTip("サムネイルの大きさ")
        self.b_small = self._hbtn("image", f"いちばん小さく ({THUMB_MIN}px)", lambda: self._set_size(THUMB_MIN), size=11)
        self.b_large = self._hbtn("image", f"いちばん大きく ({THUMB_MAX}px)", lambda: self._set_size(THUMB_MAX), size=19)
        self.b_fit = self._hbtn("fit", "幅いっぱいに表示(1 列。カードの幅に合わせて大きさが変わる)",
                                lambda: self._set_fit(self.b_fit.isChecked()), size=15)
        self.b_fit.setCheckable(True)
        self.b_fit.setChecked(self.pane.fit_width)
        sl.actionTriggered.connect(lambda _a: self._set_fit(False))   # つまみを動かしたら幅いっぱいは解除
        vrow = QHBoxLayout()
        vrow.setContentsMargins(4, 0, 4, 0)
        vrow.setSpacing(2)
        vrow.addWidget(self.b_small)
        vrow.addWidget(sl, 1)
        vrow.addWidget(self.b_large)
        vrow.addWidget(self.b_fit)

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(4)
        bl.addLayout(vrow)
        bl.addWidget(self.pane, 1)
        self.hgrip = Grip(self.pane, vertical=True)
        self.hgrip.resized.connect(self.set_height)
        bl.addWidget(self.hgrip)
        # 子グループの入れ物
        self.kids = QWidget()
        self.kids_lay = QVBoxLayout(self.kids)
        self.kids_lay.setContentsMargins(6, 2, 2, 2)
        self.kids_lay.setSpacing(8)
        self.kids.hide()
        bl.addWidget(self.kids)

        # 最小化時の細い縦長表示(横に並べるとき。ここへもドロップできる)
        self.rail = CardHeader()
        self.rail.setObjectName("cardHeader")
        rl = QVBoxLayout(self.rail)
        rl.setContentsMargins(2, 8, 2, 8)
        rl.setSpacing(6)
        self.rdot = QLabel()
        self.rdot.setFixedSize(16, 16)
        self.rdot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.rname = VLabel(group)
        self.rcount = QLabel()
        self.rcount.setObjectName("muted")
        self.rcount.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.rcount.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.rb_exp = self._hbtn("chevron-right", "展開する", self.toggle_collapsed)
        self.rb_close = self._hbtn("x", "このグループを閉じる", lambda: ctx.close_group(self.group))
        rl.addWidget(self.rdot, 0, Qt.AlignmentFlag.AlignHCenter)
        rl.addWidget(self.rb_exp)
        rl.addWidget(self.rname, 1)
        rl.addWidget(self.rcount)
        rl.addWidget(self.rb_close)
        self.rail.toggled.connect(self.toggle_collapsed)
        self.rail.setToolTip("ドラッグで並べ替え / ダブルクリックで展開 / 画像をドロップで追加")

        self.grip = Grip(self)
        self.grip.resized.connect(self.set_width)
        self.inner = QVBoxLayout()
        self.inner.setContentsMargins(2, 2, 0, 6)
        self.inner.setSpacing(4)
        self.inner.addWidget(self.head)
        self.inner.addWidget(self.body, 1)
        self.inner.addWidget(self.rail, 1)
        self.setAcceptDrops(True)
        self.drag_over = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(self.inner, 1)
        lay.addWidget(self.grip)
        self.restyle()
        self._apply_collapsed()

    def _set_size(self, v: int):
        self._set_fit(False)
        self.pane.size_slider.setValue(v)

    def _set_fit(self, on: bool):
        self.b_fit.setChecked(on)
        self.pane.set_fit_width(on)
        self.ctx.store.set_meta(self.group, fit=on)

    def _hbtn(self, icon, tip, slot, size=15):
        b = QToolButton()
        b.setObjectName("cardMenu")
        b.setAutoRaise(True)
        themed(b, icon, "muted", size)
        b.setToolTip(tip)
        b.clicked.connect(lambda _c=False: slot())
        return b

    def _sync_view_box(self, mode):
        if self.view_box.currentData() != mode:
            self.view_box.blockSignals(True)
            self.view_box.setCurrentIndex(max(0, self.view_box.findData(mode)))
            self.view_box.blockSignals(False)

    # --- 並べ方(横 / 縦・子)
    def set_stacked(self, on: bool):
        if self.stacked != on:
            self.stacked = on
            self._apply_collapsed()

    def set_has_kids(self, n: int):
        self.kids.setVisible(n > 0)

    # --- 最小化・幅・高さ
    def toggle_collapsed(self):
        self.set_collapsed(not self.collapsed)

    def set_collapsed(self, on: bool):
        self.collapsed = on
        self.ctx.store.set_meta(self.group, collapsed=on)
        self._apply_collapsed()
        board = getattr(self.ctx, 'board', None)
        if board is not None:
            board.relayout()

    def _apply_collapsed(self):
        c, st = self.collapsed, self.stacked
        rail = c and not st              # 横並びの最小化 = 細い縦長。縦並び・子の最小化 = 見出しだけ
        self.head.setVisible(not rail)
        self.body.setVisible(not c)
        self.rail.setVisible(rail)
        self.grip.setVisible(not c and not st)
        self.hgrip.setVisible(st and not c)
        if st:
            self.setMinimumWidth(0)
            self.setMaximumWidth(QWIDGETSIZE_MAX)
            self.pane.setFixedHeight(self.card_h)
        else:
            self.setFixedWidth(RAIL_W if c else self.card_w)
            self.pane.setMinimumHeight(60)
            self.pane.setMaximumHeight(QWIDGETSIZE_MAX)
        self.setSizePolicy(QSizePolicy.Policy.Preferred,
                           QSizePolicy.Policy.Maximum if st else QSizePolicy.Policy.Preferred)
        self.inner.setStretch(1, 0 if st else 1)
        self.restyle()
        from .icons import set_themed_icon
        set_themed_icon(self.b_min, "plus" if c else "minus")
        self.b_min.setToolTip("元に戻す" if c else "最小化")

    # --- 画像のドロップ(最小化していても受け入れる)
    def dragEnterEvent(self, e):
        if mime_paths(e.mimeData()):
            e.acceptProposedAction()
            self.drag_over = True
            self.restyle()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        e.acceptProposedAction() if mime_paths(e.mimeData()) else e.ignore()

    def dragLeaveEvent(self, e):
        self.drag_over = False
        self.restyle()

    def dropEvent(self, e):
        paths = mime_paths(e.mimeData())
        self.drag_over = False
        self.restyle()
        if paths:
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            self.ctx.assign(paths, self.group)

    def set_width(self, w: int):
        self.card_w = w
        if not self.collapsed and not self.stacked:
            self.setFixedWidth(w)
        self.ctx.store.set_meta(self.group, width=w)

    def set_height(self, h: int):
        self.card_h = h
        if self.stacked:
            self.pane.setFixedHeight(h)
        self.ctx.store.set_meta(self.group, height=h)

    def _fill_menu(self):
        m, g, c = self.menu, self.group, self.ctx
        st = c.store
        m.clear()
        m.addAction("名前を変更…", lambda: c.rename_group(g))
        m.addAction("色を変更…", lambda: c.recolor_group(g))
        m.addSeparator()
        m.addAction("この中に子グループを作る…", lambda: c.new_group(parent=g))
        pm = m.addMenu("親グループを変える")
        a = pm.addAction("(なし = いちばん上)", lambda: c.set_group_parent(g, None))
        a.setCheckable(True)
        a.setChecked(st.parent_of(g) is None)
        bad = set(st.descendants(g)) | {g}
        for n in st.ordered():
            if n in bad:
                continue
            a = pm.addAction("　" * (len(st.ancestors(n)) - 1) + n, lambda n=n: c.set_group_parent(g, n))
            a.setCheckable(True)
            a.setChecked(st.parent_of(g) == n)
        m.addSeparator()
        m.addAction("展開する" if self.collapsed else "最小化する", self.toggle_collapsed)
        if self.stacked:
            hm = m.addMenu("一覧の高さ")
            for t, h in (("低い", 160), ("標準", CARD_H), ("高い", 480), ("とても高い", 720)):
                a = hm.addAction(f"{t} ({h}px)", lambda h=h: self.set_height(h))
                a.setCheckable(True)
                a.setChecked(self.card_h == h)
        else:
            wm = m.addMenu("カードの幅")
            for t, w in WIDTHS:
                a = wm.addAction(f"{t} ({w}px)", lambda w=w: self.set_width(w))
                a.setCheckable(True)
                a.setChecked(self.card_w == w)
        vm = m.addMenu("表示形式")
        for t, v in CARD_VIEWS:
            a = vm.addAction(t, lambda v=v: self.pane.set_view_mode(v))
            a.setCheckable(True)
            a.setChecked(self.pane.view_mode == v)
        sm = m.addMenu("画像の並び順")
        for t, k in SORTS:
            a = sm.addAction(t, lambda k=k: self.pane.sort_box.setCurrentIndex(self.pane.sort_box.findData(k)))
            a.setCheckable(True)
            a.setChecked(self.pane.sort_box.currentData() == k)
        m.addSeparator()
        before, after = ("上へ移動", "下へ移動") if self.stacked else ("左へ移動", "右へ移動")
        m.addAction(before, lambda: c.board.move_card(g, -1))
        m.addAction(after, lambda: c.board.move_card(g, 1))
        m.addSeparator()
        m.addAction("このグループの画像をすべて選択", self.pane.select_all)
        m.addAction("このグループからフォルダを作成…", lambda: c.create_folders(only_group=g))
        m.addAction("このグループを PDF に書き出し…", lambda: c.export_pdf(only_group=g))
        m.addSeparator()
        m.addAction("グループを空にする(画像ファイルは残る)", lambda: c.clear_group(g))
        m.addAction("グループを閉じる(画像ファイルは残る)", lambda: c.close_group(g))

    def restyle(self):
        col = QColor(self.ctx.store.color(self.group))
        panel = self.ctx.tk.get("panel_a", self.ctx.tk["panel"])
        bw = 4 if self.drag_over else 3 if self.active else 2
        bottom = "9px" if self.collapsed else "0px"
        self.setStyleSheet(
            f"QFrame#groupCard {{ background: {panel}; border: {bw}px solid {col.name()}; border-radius: 12px; }}"
            f"QWidget#cardHeader {{ background: rgba({col.red()},{col.green()},{col.blue()},56);"
            f" border-top-left-radius: 9px; border-top-right-radius: 9px;"
            f" border-bottom-left-radius: {bottom}; border-bottom-right-radius: {bottom}; }}"
            f"QWidget#widthGrip {{ background: transparent; }} QWidget#widthGrip:hover {{ background: {col.name()}; }}")
        dot = f"background: {col.name()}; border: 2px solid white; border-radius: 8px;"
        self.dot.setStyleSheet(dot)
        self.rdot.setStyleSheet(dot)
        self.name.setText(self.group)
        self.name.setToolTip(self.group)
        self.rname.setText(self.group)
        st = self.ctx.store
        n = st.count(self.group)
        sub = sum(st.count(k) for k in st.descendants(self.group))
        self.count.setText(f"{n} 枚" + (f" +子 {sub}" if sub else ""))
        self.rcount.setText(str(n + sub))

    def set_active(self, on: bool):
        self.active = on
        self.restyle()


class DropArea(QWidget):
    """カードの外(空きスペース)へのドロップを受け取る。"""
    dropped = Signal(object)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if mime_paths(e.mimeData()) else e.ignore()

    def dragMoveEvent(self, e):
        e.acceptProposedAction() if mime_paths(e.mimeData()) else e.ignore()

    def dropEvent(self, e):
        paths = mime_paths(e.mimeData())
        if paths:
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            self.dropped.emit(paths)


class GroupBoard(QWidget):
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        ctx.board = self
        self.cards: dict[str, GroupCard] = {}

        # 上部: グループの設定
        bar = QHBoxLayout()
        bar.setSpacing(6)
        title = QLabel("グループ設定")
        title.setObjectName("paneTitle")
        self.b_new = QPushButton("新規グループ")
        self.b_new.setToolTip("新しいグループを作る (Ctrl+G)")
        self.b_new.clicked.connect(lambda: ctx.new_group())
        self.b_auto = QPushButton("自動でグループ分け")
        am = QMenu(self.b_auto)
        ctx._fill_auto_menu(am)
        self.b_auto.setMenu(am)
        self.b_export = QPushButton("グループからフォルダを作成…")
        self.b_export.clicked.connect(lambda: ctx.create_folders())

        self.b_sort = QPushButton("グループを並べ替え")
        sm = QMenu(self.b_sort)
        for t, k in GROUP_SORTS:
            sm.addAction(t, lambda k=k: ctx.store.sort_groups(k))
        sm.addSeparator()
        sm.addAction("(カードの見出しをドラッグすると自由に並べ替えできます)").setEnabled(False)
        self.b_sort.setMenu(sm)
        self.b_layout = QPushButton("縦に並べる")
        self.b_layout.setCheckable(True)
        self.b_layout.setToolTip("グループのカードを 縦(上から下)/ 横(左から右)に並べる")
        self.b_layout.setChecked(ctx.store.extra.get("layout") == "v")
        self.b_layout.toggled.connect(self.set_vertical)
        self.b_min_all = QPushButton("すべて最小化")
        self.b_min_all.clicked.connect(lambda: self.set_all_collapsed(True))
        self.b_exp_all = QPushButton("すべて展開")
        self.b_exp_all.clicked.connect(lambda: self.set_all_collapsed(False))
        self.b_close_all = QPushButton("すべて閉じる")
        self.b_close_all.setToolTip("全グループを閉じます(画像ファイルは残ります)")
        self.b_close_all.clicked.connect(ctx.close_all_groups)
        self.b_restore = QPushButton("閉じたグループを戻す")
        self.b_restore.clicked.connect(ctx.restore_groups)
        from .icons import themed
        for b, ic in ((self.b_new, "plus"), (self.b_auto, "wand"), (self.b_export, "folder-plus"),
                      (self.b_sort, "sort"), (self.b_layout, "layers"), (self.b_min_all, "collapse"),
                      (self.b_exp_all, "expand"), (self.b_close_all, "x"), (self.b_restore, "undo")):
            themed(b, ic, "text", 15)

        bar.addWidget(title)
        bar.addSpacing(6)
        for b in (self.b_new, self.b_auto, self.b_export, self.b_sort, self.b_layout, self.b_min_all,
                  self.b_exp_all, self.b_close_all, self.b_restore):
            bar.addWidget(b)
        bar.addStretch(1)

        # カードを並べる領域
        self.area = DropArea()
        self.area.dropped.connect(ctx.drop_to_new_group)
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.area)
        self.row.setContentsMargins(4, 4, 4, 4)
        self.row.setSpacing(12)
        self.empty = QLabel("画像をここへドラッグ&ドロップすると\n「新規グループ」を自動で作成して追加します")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("dropZone")
        self.zone = QLabel("＋\nここにドロップで\n新しいグループを作成")
        self.zone.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zone.setObjectName("dropZone")
        self.row.addWidget(self.empty, 1)
        self.row.addWidget(self.zone)
        self.row.addStretch(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.area)
        self.scroll.viewport().setAutoFillBackground(False)
        self.area.setAutoFillBackground(False)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(6)
        lay.addLayout(bar)
        lay.addWidget(self.scroll, 1)

        # グループの画像があるフォルダを見張り、エクスプローラーで消す・名前を変えると表示に反映する
        self.watcher = QFileSystemWatcher(self)
        self._wt = QTimer(self, singleShot=True, interval=500)
        self._wt.timeout.connect(self._folders_changed)
        self.watcher.directoryChanged.connect(lambda _p: self._wt.start())

        ctx.store.changed.connect(lambda: QTimer.singleShot(0, self.sync))
        ctx.store.layout_changed.connect(self.relayout)
        self._apply_direction()
        self.sync()

    # --- 横 / 縦
    def vertical(self) -> bool:
        return self.b_layout.isChecked()

    def set_vertical(self, on: bool):
        self.ctx.store.extra["layout"] = "v" if on else "h"
        self.ctx.store.save()
        self.b_layout.blockSignals(True)
        self.b_layout.setChecked(on)
        self.b_layout.blockSignals(False)
        self._apply_direction()
        self.relayout()

    def _apply_direction(self):
        v = self.vertical()
        self.b_layout.setText("横に並べる" if v else "縦に並べる")
        self.row.setDirection(QBoxLayout.Direction.TopToBottom if v else QBoxLayout.Direction.LeftToRight)
        if v:
            self.zone.setText("＋  ここにドロップで新しいグループを作成")
            self.zone.setMinimumWidth(0)
            self.zone.setMaximumWidth(QWIDGETSIZE_MAX)
            self.zone.setFixedHeight(70)
            self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        else:
            self.zone.setText("＋\nここにドロップで\n新しいグループを作成")
            self.zone.setMinimumHeight(0)
            self.zone.setMaximumHeight(QWIDGETSIZE_MAX)
            self.zone.setFixedWidth(190)
            self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def watched_dirs(self) -> set[str]:
        st = self.ctx.store
        return {str(Path(st.display[k]).parent) for k in st.assign if k in st.display}

    def _update_watch(self):
        want = {d for d in self.watched_dirs() if Path(d).is_dir()}
        have = set(self.watcher.directories())
        if have - want:
            self.watcher.removePaths(list(have - want))
        if want - have:
            self.watcher.addPaths(list(want - have))

    def _folders_changed(self):
        for card in list(self.cards.values()):
            try:
                card.pane.refresh()
                card.restyle()
            except RuntimeError:
                pass  # 破棄済み
        self._update_watch()

    @staticmethod
    def _detach(card: QWidget):
        p = card.parentWidget()
        if p is not None and p.layout() is not None:
            p.layout().removeWidget(card)

    def sync(self):
        st = self.ctx.store
        for name in list(self.cards):
            if name not in st.groups:
                card = self.cards.pop(name)
                self.ctx.pane_removed(card.pane)
                self._detach(card)
                card.hide()
                card.deleteLater()
        for name in st.groups:
            if name not in self.cards:
                card = GroupCard(self.ctx, name)
                card.head.dragging.connect(lambda gp, n=name: self._drag_card(n, gp))
                card.rail.dragging.connect(lambda gp, n=name: self._drag_card(n, gp))
                self.ctx.wire_pane(card.pane)
                self.cards[name] = card
        for card in self.cards.values():
            card.restyle()
        self.relayout()
        self._update_watch()

    def relayout(self):
        """並び順・親子をストアにそろえる(入れ直す)。子グループは親カードの中に縦に並べる。"""
        st = self.ctx.store
        v = self.vertical()
        for card in self.cards.values():
            self._detach(card)
        top = 0
        kids: dict[str, int] = {}
        for name in st.groups:
            card = self.cards.get(name)
            if card is None:
                continue
            parent = st.parent_of(name)
            if parent in self.cards:
                pc = self.cards[parent]
                pc.kids_lay.addWidget(card)
                kids[parent] = kids.get(parent, 0) + 1
                card.set_stacked(True)
            else:
                self.row.insertWidget(top, card)
                top += 1
                card.set_stacked(v)
            card.setVisible(True)
        for name, card in self.cards.items():
            card.set_has_kids(kids.get(name, 0))
            card.restyle()
        has = bool(self.cards)
        self.empty.setVisible(not has)
        self.zone.setVisible(has)
        for b in (self.b_sort, self.b_min_all, self.b_exp_all, self.b_close_all):
            b.setEnabled(has)
        self.b_restore.setEnabled(bool(self.ctx.closed_groups))

    def _drag_card(self, name: str, gpos):
        """見出しのドラッグ位置から、同じ親の中で入れ替える先を決める。"""
        st = self.ctx.store
        if isinstance(gpos, int):
            gpos = QPoint(gpos, 0)
        card = self.cards.get(name)
        if card is None:
            return
        use_y = card.stacked
        others = [self.cards[n] for n in st.children(st.parent_of(name)) if n != name and n in self.cards]

        def center(c):
            g = c.mapToGlobal(c.rect().center())
            return g.y() if use_y else g.x()
        at = gpos.y() if use_y else gpos.x()
        idx = sum(1 for c in others if center(c) < at)
        st.move_among_siblings(name, idx)

    def move_card(self, name: str, d: int):
        st = self.ctx.store
        sib = st.children(st.parent_of(name))
        if name in sib:
            st.move_among_siblings(name, max(0, min(len(sib) - 1, sib.index(name) + d)))

    def set_all_collapsed(self, on: bool):
        for c in self.cards.values():
            c.set_collapsed(on)
        self.relayout()

    def refresh(self):
        for card in self.cards.values():
            card.pane.refresh()
            card.restyle()
