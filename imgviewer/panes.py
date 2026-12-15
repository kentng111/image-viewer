"""サムネイル一覧パネル(フォルダ用 / グループ用)。複数起動できる。"""
from __future__ import annotations

import json
import os
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (QDir, QFileSystemWatcher, QMimeData, QUrl, QObject, QPoint, QRect, QSize, Qt, QThreadPool, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QDrag, QFont, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileSystemModel, QTreeView, QComboBox, QHeaderView, QTreeWidget, QTreeWidgetItem, QFrame, QTabBar, QHBoxLayout, QLabel, QLineEdit,
                               QListView, QListWidget, QListWidgetItem, QMenu, QSizePolicy, QSlider, QSplitter, QToolButton,
                               QVBoxLayout, QWidget)

from . import formats
from .icons import svg_icon
from .qtutil import THUMB_SIZE, ThumbSignals, ThumbTask

SORTS = (("名前", "name"), ("名前(逆)", "name_r"), ("更新日(新しい順)", "mtime_r"), ("更新日(古い順)", "mtime"),
         ("サイズ(大きい順)", "size_r"), ("拡張子", "ext"), ("グループ順", "group"), ("評価(高い順)", "rating_r"),
         ("撮影日(新しい順)", "shot_r"), ("撮影日(古い順)", "shot"))
MAX_CACHE = 1500


class ThumbService(QObject):
    """全パネル共通のサムネイル読み込み・キャッシュ。"""
    loaded = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache: OrderedDict[str, tuple[int, QImage]] = OrderedDict()
        self.pending: set[str] = set()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(max(2, min(8, os.cpu_count() or 4)))
        self.signals = ThumbSignals()
        self.signals.done.connect(self._done)
        self.grabber = None              # 動画のコマ取り出し(最初に動画が来たときに作る)

    def get(self, path: Path, mtime_ns: int) -> QImage | None:
        k = str(path)
        ent = self.cache.get(k)
        if ent and ent[0] == mtime_ns:
            self.cache.move_to_end(k)
            return ent[1]
        if k not in self.pending:
            self.pending.add(k)
            self.pool.start(ThumbTask(mtime_ns, path, self.signals))
        return None

    def _done(self, mtime_ns, path: str, img: QImage):
        self.pending.discard(path)
        self.cache[path] = (mtime_ns, img)
        while len(self.cache) > MAX_CACHE:
            self.cache.popitem(last=False)
        self.loaded.emit(path)
        if formats.is_video(Path(path)) and os.environ.get("IMGVIEWER_NO_VIDEO_THUMBS") != "1":
            if self.grabber is None:
                from .video import FrameGrabber
                self.grabber = FrameGrabber(THUMB_SIZE, self)
                self.grabber.grabbed.connect(self._grabbed)
            self.grabber.request(Path(path), mtime_ns)

    def _grabbed(self, path: str, mtime_ns, img: QImage):
        ent = self.cache.get(path)
        if img.isNull() or not ent or ent[0] != mtime_ns:
            return
        self.cache[path] = (mtime_ns, img)
        self.loaded.emit(path)

    def invalidate(self, path: Path):
        self.cache.pop(str(path), None)

    def move(self, old: Path, new: Path):
        ent = self.cache.pop(str(old), None)
        if ent:
            self.cache[str(new)] = ent

    def shutdown(self):
        self.pool.clear()
        self.pool.waitForDone(3000)


class ElidedLabel(QLabel):
    def __init__(self, text=""):
        super().__init__()
        self._full = text
        self.setMinimumWidth(20)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_full(text)

    def set_full(self, t: str):
        self._full = t
        self.setToolTip(t)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, max(10, self.width())))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()


PATHS_MIME = "application/x-imgviewer-paths"


def mime_paths(mime) -> list[Path]:
    """ドラッグされてきた画像のパス一覧(無ければ空)。"""
    if mime is not None and mime.hasFormat(PATHS_MIME):
        try:
            return [Path(x) for x in json.loads(bytes(mime.data(PATHS_MIME)).decode("utf-8"))]
        except (ValueError, TypeError):
            pass
    return []


class DragMixin:
    """サムネイルのドラッグ開始を自前で処理する。

    QListView はアイコン表示+Movement.Static だと標準のドラッグが始まらないため、
    QDrag を自分で作る。複数選択したまま掴めるよう、選択済みを押したときは離すまで選択を変えない。
    """

    def _init_drag(self):
        self._press_pos: QPoint | None = None
        self._defer = None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            pos = e.position().toPoint()
            it = self.itemAt(pos)
            self._press_pos = pos if it is not None else None
            self._defer = None
            mods = e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
            if it is not None and it.isSelected() and not mods and len(self.selectedItems()) > 1:
                self._defer = it
                self.focused.emit()
                e.accept()
                return
        super().mousePressEvent(e)
        self.focused.emit()

    def mouseMoveEvent(self, e):
        if self._press_pos is not None and (e.buttons() & Qt.MouseButton.LeftButton):
            if (e.position().toPoint() - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                self._press_pos = None
                self._defer = None
                self._begin_drag()
                return
            if self._defer is not None:
                return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        d, self._defer, self._press_pos = self._defer, None, None
        if d is not None and e.button() == Qt.MouseButton.LeftButton:
            self.clearSelection()
            d.setSelected(True)
            self.setCurrentItem(d)
            return
        super().mouseReleaseEvent(e)

    def _begin_drag(self):
        paths = self.pane.selected_paths()
        if not paths:
            return
        mime = QMimeData()
        mime.setData(PATHS_MIME, json.dumps([str(p) for p in paths], ensure_ascii=False).encode("utf-8"))
        # ファイルとしても渡す → エクスプローラー・メール・Word などへドロップするとコピーになる(移動はしない)
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = QPixmap(88, 88)
        pm.fill(Qt.GlobalColor.transparent)
        it = self.pane.items.get(str(paths[0]))
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(0.9)
        if it is not None:
            painter.drawPixmap(0, 0, it.icon().pixmap(88, 88))
        painter.setOpacity(1)
        if len(paths) > 1:
            painter.setBrush(QColor("#3b82f6"))
            painter.setPen(QPen(QColor("white"), 2))
            painter.drawEllipse(QRect(56, 0, 30, 30))
            painter.setPen(QColor("white"))
            painter.drawText(QRect(56, 0, 30, 30), Qt.AlignmentFlag.AlignCenter, str(len(paths)))
        painter.end()
        drag.setPixmap(pm)
        drag.setHotSpot(QPoint(44, 44))
        drag.exec(Qt.DropAction.CopyAction)


class DragList(DragMixin, QListWidget):
    """サムネイル一覧。ドラッグ元になり、他パネルからのドロップ受け入れも任意で有効化。"""
    dropped = Signal(object)      # ドロップされた画像のパス一覧 list[Path]
    focused = Signal()

    def __init__(self, pane: "ThumbPane", accept_drop: bool):
        super().__init__()
        self._init_drag()
        self.pane = pane
        self.accept_drop = accept_drop
        self.setDragEnabled(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly if accept_drop
                             else QAbstractItemView.DragDropMode.NoDragDrop)
        self._fix_drops()

    def _fix_drops(self):
        # setMovement / setViewMode が viewport の acceptDrops を落とすので掛け直す
        self.setAcceptDrops(self.accept_drop)
        self.viewport().setAcceptDrops(self.accept_drop)

    def setMovement(self, m):
        super().setMovement(m)
        self._fix_drops()

    def setViewMode(self, m):
        super().setViewMode(m)
        self._fix_drops()

    def _acceptable(self, e) -> bool:
        return self.accept_drop and e.source() is not self and bool(mime_paths(e.mimeData()))

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if self._acceptable(e) else e.ignore()

    def dragMoveEvent(self, e):
        e.acceptProposedAction() if self._acceptable(e) else e.ignore()

    def dropEvent(self, e):
        if self._acceptable(e):
            paths = mime_paths(e.mimeData())
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            self.dropped.emit(paths)
        else:
            e.ignore()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.focused.emit()


class DetailTree(DragMixin, QTreeWidget):
    """「詳細」表示用の表。選択状態は ThumbPane 側の一覧と同期する。"""
    focused = Signal()

    def __init__(self, pane: "ThumbPane"):
        super().__init__()
        self._init_drag()
        self.pane = pane
        self.setDragEnabled(False)
        self.setAcceptDrops(False)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.focused.emit()


VIEW_MODES = (("横一列", "strip"), ("サムネイル", "grid"), ("一覧", "list"), ("詳細", "detail"))


def _human_size(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{max(1, n // 1024):,} KB"


class ThumbPane(QWidget):
    view_changed = Signal(str)
    selection_changed = Signal(object)
    activated = Signal(object)
    open_requested = Signal(object, int)
    context_requested = Signal(object, object)
    title_changed = Signal(object)

    kind = "base"

    def __init__(self, ctx, accept_drop: bool = False, mode: str = "full"):
        super().__init__()
        self.mode = mode          # full / compact(横一列の帯) / bare(ヘッダなし)
        self.ctx = ctx
        self.paths: list[Path] = []
        self.shown: list[Path] = []
        self.st: dict[Path, os.stat_result] = {}
        self.items: dict[str, QListWidgetItem] = {}
        self.show_tags = True
        self.view_mode = "strip" if mode == "compact" else "grid"
        self._syncing = False
        self.tree_items: dict[str, QTreeWidgetItem] = {}

        # ---- ヘッダ
        self.sort_box = QComboBox()
        for t, k in SORTS:
            self.sort_box.addItem(t, k)
        self.sort_box.currentIndexChanged.connect(lambda: self.rebuild())
        self.search = QLineEdit()
        self.search.setPlaceholderText("名前で絞り込み")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda: self.rebuild())
        self.f_colors: set[str] = set()      # 色の絞り込み("none" = 色なし)。空 = 条件なし
        self.f_min_rating = 0                # この星の数以上
        self.f_unrated = False               # 評価なしだけ
        self.f_months: set[str] = set()      # 撮影した月("2026-08" / "日付なし")
        self.f_cameras: set[str] = set()     # カメラ名("不明" = 情報なし)
        self.b_filter = QToolButton()
        self.b_filter.setAutoRaise(True)
        self.b_filter.setCheckable(True)
        self.b_filter.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.b_filter.setToolTip("色タグ・評価・撮影日・カメラで絞り込み")
        from .icons import themed
        themed(self.b_filter, "filter", "muted", 16)
        self.filter_menu = QMenu(self.b_filter)
        self.filter_menu.aboutToShow.connect(self._fill_filter_menu)
        self.b_filter.setMenu(self.filter_menu)
        self.header = None
        self.row1 = QHBoxLayout()
        self.row1.setSpacing(4)
        if mode != "bare":
            self.header = QFrame()
            self.header.setObjectName("paneHeader")
            self.header.setProperty("active", False)
            hl = QVBoxLayout(self.header)
            hl.setContentsMargins(8, 6, 8, 6)
            hl.setSpacing(5)
            hl.addLayout(self.row1)
            if mode == "full":
                row2 = QHBoxLayout()
                row2.setSpacing(4)
                row2.addWidget(self.sort_box)
                row2.addWidget(self.search, 1)
                row2.addWidget(self.b_filter)
                hl.addLayout(row2)

        # ---- 一覧
        self.list = DragList(self, accept_drop)
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setUniformItemSizes(True)
        self.list.setWordWrap(True)
        self.list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.list.setSpacing(3)
        self.list.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(lambda pos: self.context_requested.emit(
            self, self.list.mapToGlobal(pos)))
        self.list.itemSelectionChanged.connect(lambda: self.selection_changed.emit(self))
        self.list.itemActivated.connect(lambda it: self.open_requested.emit(self.shown, self.list.row(it)))
        self.list.focused.connect(lambda: self.activated.emit(self))
        # 詳細表示(表)
        self.tree = DetailTree(self)
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(["名前", "種類", "サイズ", "更新日時", "グループ", "評価"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setIconSize(QSize(40, 40))
        hh = self.tree.header()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3, 4, 5):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(
            lambda pos: self.context_requested.emit(self, self.tree.viewport().mapToGlobal(pos)))
        self.tree.itemSelectionChanged.connect(self._tree_selection_changed)
        self.tree.itemActivated.connect(lambda it: self.open_requested.emit(
            self.shown, self.tree.indexOfTopLevelItem(it)))
        self.tree.focused.connect(lambda: self.activated.emit(self))
        self.tree.hide()
        self.empty = QLabel()
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)

        # ---- フッタ
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(48, 220)
        self.size_slider.setValue(ctx.prefs.thumb_size)
        self.size_slider.setFixedWidth(110)
        self.size_slider.valueChanged.connect(self.apply_view)
        self.count_lbl = QLabel()
        self.count_lbl.setObjectName("muted")
        foot = None
        if mode == "full":
            foot = QHBoxLayout()
            foot.addWidget(self._size_icon())
            foot.addWidget(self.size_slider)
            foot.addStretch(1)
            foot.addWidget(self.count_lbl)
        elif mode == "compact":
            self.search.setFixedWidth(150)
            self.row1.addWidget(self.sort_box)
            self.row1.addWidget(self.search)
            self.row1.addWidget(self.b_filter)
            self.row1.addWidget(self._size_icon())
            self.row1.addWidget(self.size_slider)
            self.row1.addWidget(self.count_lbl)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(*((0, 0, 0, 0) if mode == "bare" else (6, 6, 6, 6)))
        lay.setSpacing(6)
        if self.header:
            lay.addWidget(self.header)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.empty)
        if foot:
            lay.addLayout(foot)

        if self.b_filter.parent() is None:     # ヘッダのないパネル(グループのカード)では使わない
            self.b_filter.setParent(self)
            self.b_filter.hide()
        ctx.thumbs.loaded.connect(self._thumb_loaded)
        ctx.store.changed.connect(self._store_changed)
        if getattr(ctx, "labels", None) is not None:
            ctx.labels.changed.connect(self._labels_changed)
        self.set_view_mode(self.view_mode, initial=True)

    # ---- サブクラスが実装
    def source_paths(self) -> list[Path]:
        return []

    def empty_text(self) -> str:
        return ""

    # ---- 共通
    def names_visible(self) -> bool:
        return True if self.view_mode in ("list", "detail") else self.ctx.prefs.show_names

    def set_view_mode(self, mode: str, initial: bool = False):
        self.view_mode = mode
        L = self.list
        detail = mode == "detail"
        L.setVisible(not detail)
        self.tree.setVisible(detail)
        self.tree.setColumnHidden(4, self.kind == "card")
        if not detail:
            compact = self.mode == "compact"
            L.setViewMode(QListView.ViewMode.ListMode if mode == "list" else QListView.ViewMode.IconMode)
            L.setMovement(QListView.Movement.Static)
            L.setResizeMode(QListView.ResizeMode.Adjust)
            L.setUniformItemSizes(mode != "list")
            L.setFlow(QListView.Flow.TopToBottom if mode == "list" else QListView.Flow.LeftToRight)
            L.setWrapping(mode == "grid" or (mode == "list" and compact))
            L.setSpacing(2 if mode == "list" else 3)
            sbp = Qt.ScrollBarPolicy
            horizontal = mode == "strip" or (mode == "list" and compact)
            L.setHorizontalScrollBarPolicy(sbp.ScrollBarAsNeeded if horizontal else sbp.ScrollBarAlwaysOff)
            L.setVerticalScrollBarPolicy(sbp.ScrollBarAlwaysOff if horizontal else sbp.ScrollBarAsNeeded)
        self.size_slider.setEnabled(not detail)
        self.apply_view()
        if not initial:
            self.rebuild()
            self.view_changed.emit(mode)

    def _fill_tree(self):
        t = self.tree
        self._syncing = True
        t.blockSignals(True)
        t.clear()
        self.tree_items = {}
        store = self.ctx.store
        for p in self.shown:
            st = self.st.get(p)
            g = store.group_of(p) or ""
            it = QTreeWidgetItem([p.name, p.suffix.lstrip(".").upper(), _human_size(st.st_size) if st else "",
                                  datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M") if st else "", g])
            it.setData(0, Qt.ItemDataRole.UserRole, str(p))
            li = self.items.get(str(p))
            if li is not None:
                it.setIcon(0, li.icon())
            if g:
                pm = QPixmap(14, 14)
                pm.fill(QColor(store.color(g)))
                it.setIcon(4, QIcon(pm))
            it.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            lab = self._labels()
            if lab is not None:
                from .labels import COLOR_HEX, COLOR_NAME, stars_text
                it.setText(5, stars_text(lab.rating_of(p)))
                c = lab.color_of(p)
                if c:
                    pm = QPixmap(14, 14)
                    pm.fill(QColor(COLOR_HEX[c]))
                    it.setIcon(5, QIcon(pm))
                    it.setToolTip(5, "色タグ: " + COLOR_NAME[c])
            t.addTopLevelItem(it)
            self.tree_items[str(p)] = it
        t.blockSignals(False)
        self._sync_tree_from_list()
        self._syncing = False

    def _sync_tree_from_list(self):
        sel = {str(p) for p in self.selected_paths()}
        self._syncing = True
        self.tree.blockSignals(True)
        self.tree.clearSelection()
        for k, it in self.tree_items.items():
            if k in sel:
                it.setSelected(True)
        self.tree.blockSignals(False)
        self._syncing = False

    def _tree_selection_changed(self):
        if self._syncing:
            return
        paths = {it.data(0, Qt.ItemDataRole.UserRole) for it in self.tree.selectedItems()}
        self._syncing = True
        self.list.blockSignals(True)
        for k, it in self.items.items():
            it.setSelected(k in paths)
        self.list.blockSignals(False)
        self._syncing = False
        self.selection_changed.emit(self)

    def set_active(self, on: bool):
        if self.header is None:
            return
        self.header.setProperty("active", on)
        self.header.style().unpolish(self.header)
        self.header.style().polish(self.header)

    def _size_icon(self) -> QToolButton:
        """サムネイルの大きさスライダーの目印(押せないアイコン。テーマ色に追従)。"""
        from .icons import themed
        b = QToolButton()
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        b.setToolTip("サムネイルの大きさ")
        themed(b, "image", "muted", 15)
        return b

    def tool_button(self, icon: str, tip: str, slot=None) -> QToolButton:
        b = QToolButton()
        b.setToolTip(tip)
        b.setAutoRaise(True)
        b.setProperty("icon_name", icon)
        b.setIconSize(QSize(18, 18))
        if slot:
            b.clicked.connect(slot)
        self.ctx.register_icon_widget(b)
        return b

    def refresh(self, select: list[Path] | None = None):
        sel = select if select is not None else self.selected_paths()
        self.paths = self.source_paths()
        self.st = {}
        for p in self.paths:
            try:
                self.st[p] = p.stat()
            except OSError:
                pass
        self.paths = [p for p in self.paths if p in self.st]
        self.rebuild(select=sel)

    def _store_changed(self):
        QTimer.singleShot(0, self._after_store_change)

    def _after_store_change(self):
        try:
            self.refresh()
        except RuntimeError:
            pass  # 破棄済み

    def _sorted(self, files: list[Path]) -> list[Path]:
        k = self.sort_box.currentData()
        nk = formats.natural_key
        st = self.st
        if k == "name_r":
            return sorted(files, key=lambda p: nk(p.name), reverse=True)
        if k == "mtime_r":
            return sorted(files, key=lambda p: st[p].st_mtime, reverse=True)
        if k == "mtime":
            return sorted(files, key=lambda p: st[p].st_mtime)
        if k == "size_r":
            return sorted(files, key=lambda p: st[p].st_size, reverse=True)
        if k == "ext":
            return sorted(files, key=lambda p: (p.suffix.lower(), nk(p.name)))
        if k in ("shot", "shot_r"):
            # 撮影日が無いものは更新日時で代わりに並べる
            from .shotinfo import info

            def when(p):
                d, _c = info(p, st[p].st_mtime_ns if p in st else None)
                return d.timestamp() if d else (st[p].st_mtime if p in st else 0)
            return sorted(files, key=lambda p: (when(p), nk(p.name)), reverse=(k == "shot_r"))
        if k == "rating_r" and self._labels() is not None:
            lab = self._labels()
            return sorted(files, key=lambda p: (-lab.rating_of(p), nk(p.name)))
        if k == "group":
            order = list(self.ctx.store.groups)

            def gk(p):
                g = self.ctx.store.group_of(p)
                return (order.index(g) if g in order else len(order), nk(p.name))
            return sorted(files, key=gk)
        return sorted(files, key=lambda p: nk(p.name))

    def rebuild(self, select: list[Path] | None = None):
        if select is None:
            select = self.selected_paths()
        want = {str(p) for p in select}
        q = self.search.text().strip().lower()
        files = [p for p in self.paths if not q or q in p.name.lower()]
        lab = self._labels()
        if lab is not None and self.filter_active():
            files = [p for p in files if lab.matches(p, self.f_colors, self.f_min_rating, self.f_unrated)]
        if self.f_months or self.f_cameras:
            from .shotinfo import camera_key, info, month_key
            keep = []
            for p in files:
                d, c = info(p, self.st[p].st_mtime_ns if p in self.st else None)
                if self.f_months and month_key(d) not in self.f_months:
                    continue
                if self.f_cameras and camera_key(c) not in self.f_cameras:
                    continue
                keep.append(p)
            files = keep
        self._sync_filter_button()
        self.shown = self._sorted(files)
        self.list.blockSignals(True)
        self.list.setUpdatesEnabled(False)
        self.list.clear()
        self.items = {}
        for p in self.shown:
            it = QListWidgetItem(p.name if self.names_visible() else "")
            it.setData(Qt.ItemDataRole.UserRole, str(p))
            self.items[str(p)] = it
            self._set_icon(it, p)
            self.list.addItem(it)
            if str(p) in want:
                it.setSelected(True)
        self.list.setUpdatesEnabled(True)
        self.list.blockSignals(False)
        self.count_lbl.setText(f"{len(self.shown)} 枚" + (f" / 全 {len(self.paths)}" if len(self.shown) != len(self.paths) else ""))
        txt = self.empty_text() if not self.paths else ("該当する画像がありません" if not self.shown else "")
        self.empty.setText(txt)
        self.empty.setVisible(bool(txt))
        if self.view_mode == "detail":
            self._fill_tree()
        self.selection_changed.emit(self)

    def apply_view(self):
        s = self.size_slider.value()
        names = self.names_visible()
        if self.view_mode == "list":
            self.list.setIconSize(QSize(30, 30))
            self.list.setGridSize(QSize())
        else:
            self.list.setIconSize(QSize(s, s))
            self.list.setGridSize(QSize(s + 18, s + (44 if names else 16)))
        for p, it in self.items.items():
            it.setText(Path(p).name if names else "")

    def apply_prefs(self):
        self.apply_view()
        self.rebuild()

    def _set_icon(self, it: QListWidgetItem, p: Path):
        st = self.st.get(p)
        img = self.ctx.thumbs.get(p, st.st_mtime_ns) if st else None
        g = self.ctx.store.group_of(p) if self.show_tags else None
        lab = self._labels()
        color = lab.color_of(p) if lab is not None else None
        rating = lab.rating_of(p) if lab is not None else 0
        it.setIcon(QIcon(self._compose(img, g, color, rating)))
        tip = f"{p}\n{st.st_size / 1024:,.0f} KB" if st else str(p)
        gg = self.ctx.store.group_of(p)
        if gg:
            tip += f"\nグループ: {gg}"
        if rating or color:
            from .labels import COLOR_NAME, stars_text
            if rating:
                tip += f"\n評価: {stars_text(rating)}"
            if color:
                tip += f"\n色タグ: {COLOR_NAME[color]}"
        it.setToolTip(tip)

    def _thumb_loaded(self, path: str):
        it = self.items.get(path)
        if it is not None:
            try:
                self._set_icon(it, Path(path))
                ti = self.tree_items.get(path)
                if ti is not None:
                    ti.setIcon(0, it.icon())
            except RuntimeError:
                pass

    def _compose(self, img: QImage | None, group: str | None, color: str | None = None,
                 rating: int = 0) -> QPixmap:
        S = THUMB_SIZE
        pm = QPixmap(S, S)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if img is not None and not img.isNull():
            r = QRect((S - img.width()) // 2, (S - img.height()) // 2, img.width(), img.height())
            p.drawImage(r.topLeft(), img)
        else:
            r = QRect(S // 8, S // 8, S * 3 // 4, S * 3 // 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(128, 128, 128, 60))
            p.drawRoundedRect(r, 12, 12)
        if group:   # 左上にグループ色の丸マーク
            col = QColor(self.ctx.store.color(group))
            d = 46
            dot = QRect(r.left() + 8, r.top() + 8, d, d)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 110), 11))
            p.drawEllipse(dot)
            p.setBrush(col)
            p.setPen(QPen(QColor("white"), 6))
            p.drawEllipse(dot)
        if color:   # 下端に色タグの帯
            from .labels import COLOR_HEX
            h = max(14, S // 14)
            bar = QRect(r.left(), r.bottom() - h + 1, r.width(), h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(COLOR_HEX[color]))
            p.drawRect(bar)
        if rating:  # 下の中央に星(暗い下地)
            f = QFont()
            f.setPixelSize(max(18, S // 9))
            p.setFont(f)
            txt = "★" * rating
            fm = p.fontMetrics()
            w, h = fm.horizontalAdvance(txt) + 16, fm.height() + 4
            off = (max(14, S // 14) + 4) if color else 6
            pill = QRect(r.center().x() - w // 2, r.bottom() - off - h, w, h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawRoundedRect(pill, h // 2, h // 2)
            p.setPen(QColor("#ffd34d"))
            p.drawText(pill, Qt.AlignmentFlag.AlignCenter, txt)
        p.end()
        return pm

    # ---- 色タグ・評価
    def _labels(self):
        return getattr(self.ctx, "labels", None)

    def _labels_changed(self):
        QTimer.singleShot(0, self._after_labels_change)

    def _after_labels_change(self):
        try:
            self.rebuild()
        except RuntimeError:
            pass  # 破棄済み

    def filter_active(self) -> bool:
        return (bool(self.f_colors) or self.f_min_rating > 0 or self.f_unrated
                or bool(self.f_months) or bool(self.f_cameras))

    def set_filter(self, colors=None, min_rating=None, unrated=None, months=None, cameras=None):
        if months is not None:
            self.f_months = set(months)
        if cameras is not None:
            self.f_cameras = set(cameras)
        if colors is not None:
            self.f_colors = set(colors)
        if min_rating is not None:
            self.f_min_rating = min_rating
            if min_rating:
                self.f_unrated = False
        if unrated is not None:
            self.f_unrated = unrated
            if unrated:
                self.f_min_rating = 0
        self.rebuild()

    def _sync_filter_button(self):
        from .labels import COLOR_NAME
        on = self.filter_active()
        self.b_filter.setChecked(on)
        parts = []
        if self.f_colors:
            parts.append("色: " + "・".join("色なし" if c == "none" else COLOR_NAME.get(c, c)
                                             for c in sorted(self.f_colors)))
        if self.f_min_rating:
            parts.append(f"★{self.f_min_rating} 以上")
        if self.f_unrated:
            parts.append("評価なし")
        if self.f_months:
            parts.append("撮影: " + "・".join(sorted(self.f_months)))
        if self.f_cameras:
            parts.append("カメラ: " + "・".join(sorted(self.f_cameras)))
        self.b_filter.setToolTip("色タグ・評価・撮影日・カメラで絞り込み"
                                 + (f"(今: {'、'.join(parts)})" if parts else ""))

    def _fill_filter_menu(self):
        from .labels import COLOR_HEX, COLORS
        m = self.filter_menu
        m.clear()
        t = m.addAction("色タグ")
        t.setEnabled(False)
        for key, name, _c in COLORS + (("none", "色なし", ""),):
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(key in self.f_colors)
            if key in COLOR_HEX:
                pm = QPixmap(16, 16)
                pm.fill(QColor(COLOR_HEX[key]))
                a.setIcon(QIcon(pm))
            a.toggled.connect(lambda on, k=key: self.set_filter(
                colors=(self.f_colors | {k}) if on else (self.f_colors - {k})))
        m.addSeparator()
        t2 = m.addAction("評価")
        t2.setEnabled(False)
        for n, text in ((0, "すべて"), (1, "★1 以上"), (2, "★2 以上"), (3, "★3 以上"), (4, "★4 以上"), (5, "★5")):
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(not self.f_unrated and self.f_min_rating == n)
            a.triggered.connect(lambda _c=False, n=n: self.set_filter(min_rating=n, unrated=False))
        a = m.addAction("評価なし")
        a.setCheckable(True)
        a.setChecked(self.f_unrated)
        a.triggered.connect(lambda _c=False: self.set_filter(unrated=True))
        m.addSeparator()
        self._fill_shot_menus(m)
        m.addSeparator()
        clr = m.addAction("絞り込みを解除", lambda: self.set_filter(colors=set(), min_rating=0, unrated=False,
                                                                 months=set(), cameras=set()))
        clr.setEnabled(self.filter_active())

    def shot_values(self) -> tuple[dict[str, int], dict[str, int]]:
        """今のフォルダにある 撮影した月 / カメラ と、それぞれの枚数。"""
        from .shotinfo import camera_key, info, month_key
        months: dict[str, int] = {}
        cams: dict[str, int] = {}
        for p in self.paths:
            d, c = info(p, self.st[p].st_mtime_ns if p in self.st else None)
            months[month_key(d)] = months.get(month_key(d), 0) + 1
            cams[camera_key(c)] = cams.get(camera_key(c), 0) + 1
        return months, cams

    def _fill_shot_menus(self, m: QMenu):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            months, cams = self.shot_values()
        finally:
            QApplication.restoreOverrideCursor()
        from .shotinfo import NO_CAMERA, NO_DATE
        mm = m.addMenu("撮影した月" + (f"({len(self.f_months)})" if self.f_months else ""))
        for key in sorted(months, key=lambda k: (k == NO_DATE, k), reverse=False):
            a = mm.addAction(f"{key}  ({months[key]})")
            a.setCheckable(True)
            a.setChecked(key in self.f_months)
            a.toggled.connect(lambda on, k=key: self.set_filter(
                months=(self.f_months | {k}) if on else (self.f_months - {k})))
        mm.setEnabled(bool(months))
        cm = m.addMenu("カメラ" + (f"({len(self.f_cameras)})" if self.f_cameras else ""))
        for key in sorted(cams, key=lambda k: (k == NO_CAMERA, k.lower())):
            a = cm.addAction(f"{key}  ({cams[key]})")
            a.setCheckable(True)
            a.setChecked(key in self.f_cameras)
            a.toggled.connect(lambda on, k=key: self.set_filter(
                cameras=(self.f_cameras | {k}) if on else (self.f_cameras - {k})))
        cm.setEnabled(bool(cams))

    # ---- 選択
    def selected_paths(self) -> list[Path]:
        return [Path(it.data(Qt.ItemDataRole.UserRole)) for it in
                sorted(self.list.selectedItems(), key=lambda i: self.list.row(i))]

    def select(self, paths: list[Path]):
        want = {str(p) for p in paths}
        self.list.blockSignals(True)
        for k, it in self.items.items():
            it.setSelected(k in want)
        self.list.blockSignals(False)
        if self.view_mode == "detail":
            self._sync_tree_from_list()
        self.selection_changed.emit(self)

    def clear_selection_silent(self):
        self.list.blockSignals(True)
        self.list.clearSelection()
        self.list.blockSignals(False)
        self.tree.blockSignals(True)
        self.tree.clearSelection()
        self.tree.blockSignals(False)

    def select_all(self):
        (self.tree if self.view_mode == "detail" else self.list).selectAll()

    def window_title(self) -> str:
        return ""

    def spec(self) -> dict:
        return {"kind": self.kind}


# ===================================================================== フォルダ
class FolderPane(ThumbPane):
    kind = "folder"

    def __init__(self, ctx, folder: Path | None = None, mode: str = "full"):
        super().__init__(ctx, accept_drop=False, mode=mode)
        self.folder: Path | None = None
        self.path_lbl = ElidedLabel()
        self.path_lbl.setObjectName("paneTitle")
        self.row1.addWidget(self.path_lbl, 1)
        self.b_up = self.tool_button("up", "親フォルダへ", self.go_up)
        self.b_sub = self.tool_button("folder", "サブフォルダを開く")
        self.b_sub.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.sub_menu = QMenu(self.b_sub)
        self.sub_menu.aboutToShow.connect(self._fill_sub)
        self.b_sub.setMenu(self.sub_menu)
        self.b_open = self.tool_button("folder-open", "フォルダを選ぶ…", self.choose)
        self.b_ref = self.tool_button("refresh", "更新 (F5)", lambda: self.refresh())
        for b in (self.b_up, self.b_sub, self.b_open, self.b_ref):
            self.row1.addWidget(b)
        self.watcher = QFileSystemWatcher(self)
        self._wt = QTimer(self, singleShot=True, interval=500)
        self._wt.timeout.connect(self.refresh)
        self.watcher.directoryChanged.connect(lambda _p: self._wt.start())
        if folder:
            self.set_folder(folder)
        else:
            self.refresh()

    def source_paths(self):
        if not (self.folder and self.folder.is_dir()):
            return []
        return formats.list_media(self.folder, getattr(self.ctx, "show_videos", lambda: True)())

    def empty_text(self):
        return "フォルダを選んでください" if not self.folder else "このフォルダに画像がありません"

    def set_folder(self, folder: Path):
        if self.watcher.directories():
            self.watcher.removePaths(self.watcher.directories())
        self.folder = Path(folder)
        if self.folder.is_dir():
            self.watcher.addPath(str(self.folder))
        self.path_lbl.set_full(str(self.folder))
        self.title_changed.emit(self)
        self.refresh(select=[])

    def choose(self):
        self.ctx.choose_folder_for(self)

    def go_up(self):
        if self.folder and self.folder.parent != self.folder:
            self.set_folder(self.folder.parent)

    def _fill_sub(self):
        self.sub_menu.clear()
        if not self.folder:
            return
        try:
            subs = sorted((d for d in self.folder.iterdir() if d.is_dir() and not d.name.startswith((".", "$"))),
                          key=lambda d: formats.natural_key(d.name))
        except OSError:
            subs = []
        if not subs:
            self.sub_menu.addAction("(サブフォルダなし)").setEnabled(False)
        for d in subs[:80]:
            self.sub_menu.addAction(d.name, lambda d=d: self.set_folder(d))

    def window_title(self):
        return f"📁 {self.folder.name or self.folder}" if self.folder else "📁 フォルダ"

    def spec(self):
        return {"kind": "folder", "path": str(self.folder) if self.folder else ""}


# ===================================================================== 画面下のフォルダ帯
def _quick_access_pins() -> list[str]:
    """エクスプローラーのクイックアクセスで「ピン留め」されたフォルダ(Windows)。"""
    import subprocess
    import sys
    if sys.platform != "win32":
        return []
    ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
          "$ns=(New-Object -ComObject Shell.Application).Namespace('shell:::{679f85cb-0220-4080-b29b-5540cc05aab6}');"
          "foreach($i in $ns.Items()){ $v=($i.Verbs() | % { $_.Name }) -join '|'; "
          "if($v -match '外す|[Uu]npin' -and $i.Path -notlike '::*'){ $i.Path } }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=15,
                           creationflags=0x08000000)
        return [ln.strip() for ln in r.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
    except Exception:
        return []


class _PinSignals(QObject):
    done = Signal(list)


class FolderTree(QListWidget):
    """クイックアクセスのピン留めフォルダ(名前付き)。クリックでタブに追加。末尾から他のフォルダも選べる。"""
    open_folder = Signal(object)
    browse = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("pinned")
        self.setViewMode(QListView.ViewMode.ListMode)
        self.setIconSize(QSize(18, 18))
        self.setUniformItemSizes(True)
        self.setFixedWidth(158)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setToolTip("クイックアクセス(ピン留め)")
        self.itemClicked.connect(self._clicked)
        self._paths: list = []
        self._sig = _PinSignals()
        self._sig.done.connect(self._fill)
        self._fill([])
        import threading
        threading.Thread(target=self._collect_and_send, daemon=True).start()

    def _collect_and_send(self):
        paths = self._collect()
        try:
            self._sig.done.emit(paths)
        except RuntimeError:
            pass  # 調べ終わる前にウィンドウが閉じられた

    @staticmethod
    def _collect() -> list:
        paths = _quick_access_pins()
        if not paths:
            home = Path.home()
            paths = [str(home / n) for n in ("Desktop", "Pictures", "Documents", "Downloads")]
        return [p for p in paths if Path(p).is_dir()]

    def _clicked(self, it):
        p = it.data(Qt.ItemDataRole.UserRole)
        if p:
            self.open_folder.emit(Path(p))
        else:
            self.browse.emit()

    def _fill(self, paths: list):
        from PySide6.QtCore import QFileInfo
        from PySide6.QtWidgets import QFileIconProvider
        from .icons import svg_icon
        prov = QFileIconProvider()
        self.clear()
        for p in paths:
            it = QListWidgetItem(prov.icon(QFileInfo(p)), Path(p).name or p)
            it.setData(Qt.ItemDataRole.UserRole, p)
            it.setToolTip(p)
            self.addItem(it)
        more = QListWidgetItem(svg_icon("folder-plus", "#888888"), "他のフォルダを選ぶ…")
        more.setData(Qt.ItemDataRole.UserRole, "")
        more.setToolTip("クイックアクセス以外のフォルダを選んでタブに追加")
        self.addItem(more)

    def reveal(self, folder: Path):
        pass


class StripPane(FolderPane):
    """画面下部: フォルダのタブ + 左にフォルダツリー + 画像一覧(表示形式を選べる)。"""
    kind = "strip"

    def __init__(self, ctx):
        super().__init__(ctx, None, mode="compact")
        self.path_lbl.hide()
        self.setObjectName("stripArea")

        self.tabs = QTabBar()
        self.tabs.setTabsClosable(False)
        self.tabs.setMovable(True)
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.setObjectName("folderTabs")
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tabs.tabCloseRequested.connect(self._tab_close)
        self.b_add = self.tool_button("plus", "フォルダを新しいタブで開く (Ctrl+T)", self.add_tab_dialog)
        self.b_tree = self.tool_button("folder", "クイックアクセスの表示/非表示", None)
        self.b_tree.setCheckable(True)
        self.b_open.setToolTip("このタブのフォルダを変更 (Ctrl+O)")

        # 表示形式
        self.view_box = QComboBox()
        self.view_box.setToolTip("表示形式")
        for t, v in VIEW_MODES:
            self.view_box.addItem(t, v)
        self.view_box.currentIndexChanged.connect(lambda: self.set_view_mode(self.view_box.currentData()))
        self.row1.insertWidget(0, self.b_tree)
        self.row1.insertWidget(1, self.view_box)

        self.size_slider.setRange(48, 160)
        self.size_slider.setValue(int(ctx.settings.value("strip_thumb", 92)))
        self.size_slider.valueChanged.connect(lambda v: ctx.settings.setValue("strip_thumb", v))
        self.view_changed.connect(lambda m: ctx.settings.setValue("strip_view", m))

        # フォルダツリー
        self.ftree = FolderTree()
        self.ftree.open_folder.connect(self.add_tab)
        self.ftree.browse.connect(self.add_tab_dialog)

        # 並べ替え: タブ行(上) / 本体 = ツリー | (ヘッダ + 一覧)
        lay = self.layout()
        for w in (self.header, self.list, self.tree, self.empty):
            lay.removeWidget(w)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(4)
        for w, st in ((self.header, 0), (self.list, 1), (self.tree, 1), (self.empty, 0)):
            rl.addWidget(w, st)
        self.hsplit = QSplitter(Qt.Orientation.Horizontal)
        self.hsplit.setChildrenCollapsible(False)
        self.hsplit.addWidget(self.ftree)
        self.hsplit.addWidget(right)
        self.hsplit.setStretchFactor(1, 1)
        self.hsplit.setSizes([158, 1000])

        trow = QHBoxLayout()
        trow.setContentsMargins(6, 0, 6, 0)
        trow.setSpacing(2)
        trow.addWidget(self.tabs)
        trow.addWidget(self.b_add)
        trow.addStretch(1)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(trow)
        body = QFrame()
        body.setObjectName("stripBody")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(6, 6, 6, 6)
        bl.addWidget(self.hsplit)
        lay.addWidget(body, 1)
        self.header.setObjectName("stripHeader")

        show_tree = str(ctx.settings.value("strip_tree", "true")).lower() != "false"
        self.b_tree.setChecked(show_tree)
        self.ftree.setVisible(show_tree)
        self.b_tree.toggled.connect(self._toggle_tree)
        mode = str(ctx.settings.value("strip_view", "strip"))
        if mode not in dict((v, t) for t, v in VIEW_MODES):
            mode = "strip"
        self.view_box.blockSignals(True)
        self.view_box.setCurrentIndex(self.view_box.findData(mode))
        self.view_box.blockSignals(False)
        self.set_view_mode(mode, initial=True)

    def _toggle_tree(self, on: bool):
        self.ftree.setVisible(on)
        self.ctx.settings.setValue("strip_tree", "true" if on else "false")

    def set_view_mode(self, mode: str, initial: bool = False):
        super().set_view_mode(mode, initial)
        if hasattr(self, "view_box") and self.view_box.currentData() != mode:
            self.view_box.blockSignals(True)
            self.view_box.setCurrentIndex(self.view_box.findData(mode))
            self.view_box.blockSignals(False)

    # --- タブ操作
    def add_tab(self, folder: Path, activate: bool = True):
        folder = Path(folder)
        for i in range(self.tabs.count()):       # 既に開いていればそのタブへ
            if self.tabs.tabData(i) == str(folder):
                if activate:
                    self.tabs.setCurrentIndex(i)
                return
        self.tabs.blockSignals(True)
        i = self.tabs.addTab(folder.name or str(folder))
        self.tabs.setTabData(i, str(folder))
        self.tabs.setTabToolTip(i, str(folder))
        from .icons import themed
        from PySide6.QtWidgets import QTabBar as _TB
        close = QToolButton()
        close.setObjectName("tabClose")
        close.setAutoRaise(True)
        themed(close, "x", "muted", 13)
        close.setToolTip("このタブを閉じる")
        close.clicked.connect(lambda _c=False, b=close: self._close_button(b))
        self.tabs.setTabButton(i, _TB.ButtonPosition.RightSide, close)
        self.tabs.blockSignals(False)
        if activate:
            self.tabs.setCurrentIndex(i)
            self._tab_changed(i)

    def add_tab_dialog(self):
        from PySide6.QtWidgets import QFileDialog
        d = QFileDialog.getExistingDirectory(self, "新しいタブで開くフォルダ", str(self.folder or Path.home()))
        if d:
            self.add_tab(Path(d))

    def _tab_changed(self, i: int):
        if i >= 0:
            FolderPane.set_folder(self, Path(self.tabs.tabData(i)))
            self.ftree.reveal(Path(self.tabs.tabData(i)))

    def _close_button(self, btn):
        from PySide6.QtWidgets import QTabBar as _TB
        for i in range(self.tabs.count()):
            if self.tabs.tabButton(i, _TB.ButtonPosition.RightSide) is btn:
                self._tab_close(i)
                return

    def _tab_close(self, i: int):
        if self.tabs.count() > 1:
            self.tabs.removeTab(i)

    def set_folder(self, folder: Path):
        """現在のタブのフォルダを変更(上へ・サブフォルダ・開く)。タブが無ければ作る。"""
        if self.tabs.count() == 0:
            self.add_tab(folder)
            return
        FolderPane.set_folder(self, folder)
        i = self.tabs.currentIndex()
        self.tabs.setTabData(i, str(folder))
        self.tabs.setTabText(i, Path(folder).name or str(folder))
        self.tabs.setTabToolTip(i, str(folder))
        self.ftree.reveal(Path(folder))

    def spec(self):
        return {"kind": "strip", "current": self.tabs.currentIndex(),
                "tabs": [self.tabs.tabData(i) for i in range(self.tabs.count())]}
