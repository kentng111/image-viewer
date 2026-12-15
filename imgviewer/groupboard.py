"""「グループ」タブ: グループごとのカードを並べ、フォルダ一覧からドラッグ&ドロップで追加する。

カードは ×(すぐ閉じる)・最小化・幅の変更・ヘッダのドラッグによる並べ替え・グループごとの表示形式/サムネサイズに対応。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QSlider,
                               QToolButton, QVBoxLayout, QWidget)

from .icons import themed
from .panes import SORTS, VIEW_MODES, ElidedLabel, ThumbPane, mime_paths

CARD_W = 272
RAIL_W = 44          # 最小化したときの細い幅
MIN_W, MAX_W = 190, 900
QWIDGETSIZE_MAX = 16777215
CARD_VIEWS = tuple(v for v in VIEW_MODES if v[1] != "strip")
WIDTHS = (("狭い", 200), ("標準", CARD_W), ("広い", 420), ("とても広い", 640))
GROUP_SORTS = (("名前順", "name"), ("名前の逆順", "name_r"), ("枚数が多い順", "count_r"), ("枚数が少ない順", "count"))


class CardPane(ThumbPane):
    """グループ 1 つぶんのサムネイル一覧(ヘッダなし)。"""
    kind = "card"

    def __init__(self, ctx, group: str, card: "GroupCard"):
        super().__init__(ctx, accept_drop=True, mode="bare")
        self.group = group
        self.card = card
        self.show_tags = False          # カード内は全部同じグループなので丸マークは出さない
        st = ctx.store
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
    """ドラッグで並べ替えできるヘッダ。ダブルクリックで最小化/展開。"""
    dragging = Signal(int)        # カーソルのグローバル x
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
            self.dragging.emit(e.globalPosition().toPoint().x())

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


class WidthGrip(QWidget):
    """カード右端をドラッグして幅を変える。"""
    resized = Signal(int)

    def __init__(self, card: QWidget):
        super().__init__()
        self.card = card
        self.setFixedWidth(7)
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip("ドラッグで幅を変更")
        self._x0 = self._w0 = 0
        self.setObjectName("widthGrip")

    def mousePressEvent(self, e):
        self._x0 = e.globalPosition().toPoint().x()
        self._w0 = self.card.width()

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            w = self._w0 + e.globalPosition().toPoint().x() - self._x0
            self.resized.emit(max(MIN_W, min(MAX_W, w)))


class GroupCard(QFrame):
    def __init__(self, ctx, group: str):
        super().__init__()
        self.ctx = ctx
        self.group = group
        self.setObjectName("groupCard")
        self.active = False
        self.collapsed = bool(ctx.store.get_meta(group, "collapsed", False))
        self.card_w = int(ctx.store.get_meta(group, "width", CARD_W))
        self.setFixedWidth(self.card_w)

        self.head = CardHeader()
        self.head.setObjectName("cardHeader")
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(10, 4, 4, 4)
        hl.setSpacing(6)
        self.dot = QLabel()
        self.dot.setFixedSize(16, 16)
        self.name = ElidedLabel(group)
        self.name.setObjectName("paneTitle")
        self.count = QLabel()
        self.count.setObjectName("muted")
        for w_ in (self.dot, self.name, self.count):
            w_.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.b_min = self._hbtn("chevron-down", "最小化 / 元のサイズに戻す", self.toggle_collapsed)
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
        hl.addWidget(self.dot)
        hl.addWidget(self.name, 1)
        hl.addWidget(self.count)
        hl.addWidget(self.b_min)
        hl.addWidget(self.menu_btn)
        hl.addWidget(self.b_close)
        self.head.toggled.connect(self.toggle_collapsed)

        self.pane = CardPane(ctx, group, self)
        # 表示設定の行(表示形式 + サムネサイズ)
        self.view_box = QComboBox()
        self.view_box.setToolTip("このグループの表示形式")
        for t, v in CARD_VIEWS:
            self.view_box.addItem(t, v)
        self.view_box.setCurrentIndex(max(0, self.view_box.findData(self.pane.view_mode)))
        self.view_box.currentIndexChanged.connect(lambda: self.pane.set_view_mode(self.view_box.currentData()))
        self.pane.view_changed.connect(self._sync_view_box)
        sl = self.pane.size_slider
        sl.setMinimumWidth(40)
        sl.setMaximumWidth(QWIDGETSIZE_MAX)
        sl.setToolTip("サムネイルの大きさ")
        vrow = QHBoxLayout()
        vrow.setContentsMargins(6, 0, 6, 0)
        vrow.setSpacing(6)
        vrow.addWidget(self.view_box)
        vrow.addWidget(sl, 1)

        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(4)
        bl.addLayout(vrow)
        bl.addWidget(self.pane, 1)

        # 最小化時の細い縦長表示(ここへもドロップできる)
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

        self.grip = WidthGrip(self)
        self.grip.resized.connect(self.set_width)
        inner = QVBoxLayout()
        inner.setContentsMargins(2, 2, 0, 6)
        inner.setSpacing(4)
        inner.addWidget(self.head)
        inner.addWidget(self.body, 1)
        inner.addWidget(self.rail, 1)
        self.setAcceptDrops(True)
        self.drag_over = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(inner, 1)
        lay.addWidget(self.grip)
        self.restyle()
        self._apply_collapsed()

    def _hbtn(self, icon, tip, slot):
        b = QToolButton()
        b.setObjectName("cardMenu")
        b.setAutoRaise(True)
        themed(b, icon, "muted", 15)
        b.setToolTip(tip)
        b.clicked.connect(lambda _c=False: slot())
        return b

    def _sync_view_box(self, mode):
        if self.view_box.currentData() != mode:
            self.view_box.blockSignals(True)
            self.view_box.setCurrentIndex(max(0, self.view_box.findData(mode)))
            self.view_box.blockSignals(False)

    # --- 最小化・幅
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
        c = self.collapsed
        self.head.setVisible(not c)
        self.body.setVisible(not c)
        self.grip.setVisible(not c)
        self.rail.setVisible(c)
        self.setFixedWidth(RAIL_W if c else self.card_w)
        self.restyle()
        from .icons import set_themed_icon
        set_themed_icon(self.b_min, "chevron-right" if c else "chevron-down")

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
        if not self.collapsed:
            self.setFixedWidth(w)
        self.ctx.store.set_meta(self.group, width=w)

    def _fill_menu(self):
        m, g, c = self.menu, self.group, self.ctx
        m.clear()
        m.addAction("名前を変更…", lambda: c.rename_group(g))
        m.addAction("色を変更…", lambda: c.recolor_group(g))
        m.addSeparator()
        m.addAction("展開する" if self.collapsed else "最小化する", self.toggle_collapsed)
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
        m.addAction("◀ 左へ移動", lambda: c.board.move_card(g, -1))
        m.addAction("▶ 右へ移動", lambda: c.board.move_card(g, 1))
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
        self.name.set_full(self.group)
        self.rname.setText(self.group)
        n = self.ctx.store.count(self.group)
        self.count.setText(f"{n} 枚")
        self.rcount.setText(str(n))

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
        self.b_new.clicked.connect(ctx.new_group)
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
        sm.addAction("(カードのヘッダをドラッグすると自由に並べ替えできます)").setEnabled(False)
        self.b_sort.setMenu(sm)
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
                      (self.b_sort, "sort"), (self.b_min_all, "collapse"), (self.b_exp_all, "expand"),
                      (self.b_close_all, "x"), (self.b_restore, "undo")):
            themed(b, ic, "text", 15)

        bar.addWidget(title)
        bar.addSpacing(6)
        for b in (self.b_new, self.b_auto, self.b_export, self.b_sort, self.b_min_all, self.b_exp_all,
                  self.b_close_all, self.b_restore):
            bar.addWidget(b)
        bar.addStretch(1)

        # カードを横に並べる領域
        self.area = DropArea()
        self.area.dropped.connect(ctx.drop_to_new_group)
        self.row = QHBoxLayout(self.area)
        self.row.setContentsMargins(4, 4, 4, 4)
        self.row.setSpacing(12)
        self.empty = QLabel("画像をここへドラッグ&ドロップすると\n「新規グループ」を自動で作成して追加します")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("dropZone")
        self.zone = QLabel("＋\nここにドロップで\n新しいグループを作成")
        self.zone.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zone.setObjectName("dropZone")
        self.zone.setFixedWidth(190)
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
        self.sync()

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

    def sync(self):
        st = self.ctx.store
        for name in list(self.cards):
            if name not in st.groups:
                card = self.cards.pop(name)
                self.ctx.pane_removed(card.pane)
                self.row.removeWidget(card)
                card.deleteLater()
        for name in st.groups:
            if name not in self.cards:
                card = GroupCard(self.ctx, name)
                card.head.dragging.connect(lambda gx, n=name: self._drag_card(n, gx))
                card.rail.dragging.connect(lambda gx, n=name: self._drag_card(n, gx))
                self.ctx.wire_pane(card.pane)
                self.cards[name] = card
        for card in self.cards.values():
            card.restyle()
        self.relayout()
        self._update_watch()

    def relayout(self):
        """並び順をストアの順にそろえる(丸ごと入れ直す)。"""
        st = self.ctx.store
        for card in self.cards.values():
            self.row.removeWidget(card)
        for i, name in enumerate(st.groups):
            if name in self.cards:
                self.row.insertWidget(i, self.cards[name])
        has = bool(self.cards)
        self.empty.setVisible(not has)
        self.zone.setVisible(has)
        for b in (self.b_sort, self.b_min_all, self.b_exp_all, self.b_close_all):
            b.setEnabled(has)
        self.b_restore.setEnabled(bool(self.ctx.closed_groups))

    def _drag_card(self, name: str, gx: int):
        """ヘッダのドラッグ位置から、カードを入れ替える先を決める。"""
        st = self.ctx.store
        x = self.area.mapFromGlobal(QPoint(gx, 0)).x()
        others = [self.cards[n] for n in st.groups if n != name and n in self.cards]
        idx = sum(1 for c in others if c.geometry().center().x() < x)
        st.move_group(name, idx)

    def move_card(self, name: str, d: int):
        names = list(self.ctx.store.groups)
        if name in names:
            self.ctx.store.move_group(name, max(0, min(len(names) - 1, names.index(name) + d)))

    def set_all_collapsed(self, on: bool):
        for c in self.cards.values():
            c.set_collapsed(on)
        self.relayout()

    def refresh(self):
        for card in self.cards.values():
            card.pane.refresh()
            card.restyle()
