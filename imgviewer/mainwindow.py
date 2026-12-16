"""メインウィンドウ。

上部タブ: プレビュー(既定) / グループ / 編集。 画面下部: 同じフォルダの画像サムネイル(フォルダはタブで複数)。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QFile, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QPainter, QCursor, QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QColorDialog, QFileDialog, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QSplitter, QSplitterHandle, QStackedWidget, QTabBar, QTableWidget,
                               QTableWidgetItem, QToolBar, QToolButton, QVBoxLayout, QWidget)

from .appsettings import app_settings
from .dialogs import EditPanel, GroupFolderDialog, RenameDialog
from .groupboard import GroupBoard
from .groups import GroupStore
from .labels import COLORS, LabelStore
from .icons import app_icon, refresh_themed, set_themed_icon, svg_icon, themed
from .ops import get_date_taken, read_metadata
from .panes import ElidedLabel, StripPane, ThumbPane, ThumbService
from .qtutil import load_qimage
from .rename import _sanitize, undo_renames
from .settings_dialog import STYLES, SettingsDialog
from .theme import Prefs, apply_theme, effective_mode, set_titlebar_dark
from .viewer import ImageView

TAB_PREVIEW, TAB_GROUP, TAB_EDIT = 0, 1, 2
TABS = (("プレビュー", "image"), ("グループ", "layers"), ("編集", "edit"))


class GripHandle(QSplitterHandle):
    """つかめることが分かる、点のグリップ付きの分割ハンドル。ダブルクリックで下部の表示/非表示。"""

    def __init__(self, orientation, parent):
        super().__init__(orientation, parent)
        self._hover = False
        self._sync_look()

    def _sync_look(self):
        v = self.orientation() == Qt.Orientation.Vertical
        self.setCursor(Qt.CursorShape.SplitVCursor if v else Qt.CursorShape.SplitHCursor)
        self.setToolTip("ドラッグで" + ("高さ" if v else "幅") + "を変更 / ダブルクリックで画像一覧を隠す・表示")

    def enterEvent(self, e):
        self._hover = True
        self._sync_look()
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseDoubleClickEvent(self, e):
        w = self.window()
        if hasattr(w, "toggle_strip"):
            w.toggle_strip()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.window()
        tk = getattr(w, "tk", None) or {}
        c = QColor(tk.get("accent" if self._hover else "muted", "#888"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        cx, cy = self.width() // 2, self.height() // 2
        v = self.orientation() == Qt.Orientation.Vertical
        for d in (-18, -9, 0, 9, 18):
            x, y = (cx + d, cy) if v else (cx, cy + d)
            p.drawEllipse(x - 2, y - 2, 4, 4)


class GripSplitter(QSplitter):
    def createHandle(self):
        return GripHandle(self.orientation(), self)


class ModeRail(QWidget):
    """左端の縦のモード切替。アイコンの下に必ず文字を表示する。"""
    currentChanged = Signal(int)

    def __init__(self, items):
        super().__init__()
        self.setObjectName("modeRail")
        self.setFixedWidth(52)
        self.items = items
        self.btns: list[QToolButton] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 8)
        lay.setSpacing(2)
        for i, (text, _ic) in enumerate(items):
            b = QToolButton()
            b.setObjectName("modeBtn")
            b.setText(text)
            b.setCheckable(True)
            b.setAutoExclusive(False)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.setIconSize(QSize(24, 24))
            b.setMinimumHeight(44)
            b.setSizePolicy(b.sizePolicy().horizontalPolicy(), b.sizePolicy().verticalPolicy())
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(f"{text} (Ctrl+{i + 1})")
            b.clicked.connect(lambda _c=False, i=i: self.setCurrentIndex(i))
            lay.addWidget(b)
            self.btns.append(b)
        lay.addStretch(1)
        self.bottom = lay
        self._cur = 0
        self.btns[0].setChecked(True)

    def count(self):
        return len(self.btns)

    def currentIndex(self):
        return self._cur

    def tabText(self, i):
        return self.items[i][0]

    def setCurrentIndex(self, i: int):
        for j, b in enumerate(self.btns):
            b.setChecked(j == i)
        if i != self._cur:
            self._cur = i
            self.currentChanged.emit(i)

    def set_icons(self, color: str):
        for b, (_t, ic) in zip(self.btns, self.items):
            b.setIcon(svg_icon(ic, color, 48))


OLD_TOOLBAR_IDS = {"new_folder_pane": "new_folder_tab"}


def _dot_icon(color: str) -> QIcon:
    """メニュー用の色の丸アイコン。"""
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    pa = QPainter(pm)
    pa.setRenderHint(QPainter.RenderHint.Antialiasing)
    pa.setPen(Qt.PenStyle.NoPen)
    pa.setBrush(QColor(color))
    pa.drawEllipse(4, 4, 24, 24)
    pa.end()
    return QIcon(pm)


class MainWindow(QMainWindow):
    update_found = Signal(str)

    def __init__(self, start_folder: Path | None = None):
        super().__init__()
        self.setWindowTitle("Image Viewer")
        self.setWindowIcon(app_icon())
        self.resize(1500, 920)
        self.setAcceptDrops(True)
        self.settings = app_settings()
        self.prefs = Prefs.load(self.settings)
        self.store = GroupStore()
        self.store.history_pushed.connect(lambda: self._push_history("groups"))
        self.labels = LabelStore()
        self.thumbs = ThumbService(self)
        self.undo_stack: list[list[tuple[Path, Path]]] = []
        self.history: list[str] = []          # 元に戻す順: "rename" / "groups"
        self.closed_groups: list[list[dict]] = []
        self.board = None
        self.active: ThumbPane | None = None
        self._icon_widgets: list[tuple[QWidget, str]] = []
        self._actions: dict[str, QAction] = {}

        self.mode, self.tk = apply_theme(QApplication.instance(), self.prefs)
        set_titlebar_dark(self, self.mode == "dark")
        self._build_actions()
        self.toolbar = QToolBar("main")
        self.toolbar.setObjectName("toolbar")
        self.toolbar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.toolbar.customContextMenuRequested.connect(self._toolbar_menu)
        self.addToolBar(self.toolbar)
        self._build_menu()
        self.status_lbl = QLabel()
        self.sel_lbl = QLabel()
        self.sel_lbl.setObjectName("muted")
        self.statusBar().addWidget(self.status_lbl, 1)
        self.statusBar().addPermanentWidget(self.sel_lbl)

        # ---- 中央: 左のモード切替 | (モード名 + ページ / 下部フォルダ帯)
        self.tabbar = ModeRail(TABS)
        self.tabbar.currentChanged.connect(self._tab_changed)
        self.b_strip = QToolButton()
        self.b_strip.setObjectName("railToggle")
        self.b_strip.setCheckable(True)
        self.b_strip.setChecked(True)
        self.b_strip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        themed(self.b_strip, "chevron-down", "muted", 18)
        self.b_strip.setToolTip("下部の画像一覧を隠す / 表示 (Ctrl+B)")
        self.b_strip.clicked.connect(lambda: self.toggle_strip(self.b_strip.isChecked()))
        self.tabbar.bottom.addWidget(self.b_strip)

        self.mode_title = QLabel()
        self.mode_title.setObjectName("modeTitle")
        tabrow = QHBoxLayout()
        tabrow.setContentsMargins(14, 8, 14, 4)
        tabrow.setSpacing(10)
        tabrow.addWidget(self.mode_title)
        tabrow.addStretch(1)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_preview_page())
        self.board = GroupBoard(self)
        self.stack.addWidget(self.board)
        self.edit = EditPanel()
        self.edit.applied.connect(self._edit_applied)
        self.stack.addWidget(self.edit)

        top = QWidget()
        self._top = top
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(0)
        tl.addLayout(tabrow)
        tl.addWidget(self.stack, 1)

        self.strip = StripPane(self)
        self.wire_pane(self.strip)
        self.strip.title_changed.connect(lambda _p: QTimer.singleShot(0, self._autoselect))

        self.vsplit = GripSplitter(Qt.Orientation.Vertical)
        self.vsplit.setHandleWidth(12)
        self.vsplit.addWidget(top)
        self.vsplit.addWidget(self.strip)
        self.vsplit.setStretchFactor(0, 1)
        self.vsplit.setStretchFactor(1, 0)
        self.vsplit.setCollapsible(0, False)
        self.vsplit.setCollapsible(1, False)
        self.strip.setMinimumSize(0, 0)
        self.vsplit.setSizes([640, 300])
        self.vsplit.splitterMoved.connect(lambda *_: self._remember_split())
        self._strip_h = 300
        central = QWidget()
        cl = QHBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.tabbar)
        cl.addWidget(self.vsplit, 1)
        self.setCentralWidget(central)
        self._update_mode_title()

        self._prev_timer = QTimer(self, singleShot=True, interval=100)
        self._prev_timer.timeout.connect(self._update_views)

        for key, fn in (("Alt+Left", self.strip.go_back), ("Alt+Right", self.strip.go_forward),
                        ("Alt+Up", self.strip.go_up)):
            QShortcut(QKeySequence(key), self).activated.connect(fn)

        # 左右キー(プレビュー表示中のみ)
        for key, d in (("Left", -1), ("Right", 1)):
            sc = QShortcut(QKeySequence(key), self.preview_page)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(lambda d=d: self.step_selection(d))

        geo = self.settings.value("geometry")
        if geo:
            self.restoreGeometry(geo)
        self._restore_folders(start_folder)
        self._restore_strip_state()
        self.refresh_icons()
        self.rebuild_toolbar()
        self._set_active(self.strip)
        try:
            QApplication.instance().styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        except Exception:
            pass
        self.update_found.connect(self._on_update_found)
        self.labels.changed.connect(self._labels_changed)
        QTimer.singleShot(3000, self._startup_update_check)

    # ================================================================ ペイン接続
    def wire_pane(self, pane: ThumbPane):
        pane.selection_changed.connect(self._pane_selection)
        pane.activated.connect(self._set_active)
        pane.open_requested.connect(self._open_viewer)
        pane.context_requested.connect(self._pane_menu)

    def pane_removed(self, pane: ThumbPane):
        if pane is self.active:
            self.active = None
            self._prev_timer.start()

    # ================================================================ アクション
    def _def(self, ident, text, icon, slot, shortcut=None, tip=None):
        a = QAction(text, self)
        a.setProperty("icon_name", icon)
        tip = (tip or text).rstrip("…")
        a.triggered.connect(lambda _c=False: slot())
        if shortcut:
            a.setShortcut(shortcut)
            tip += f"  ({QKeySequence(shortcut).toString(QKeySequence.SequenceFormat.NativeText)})"
        a.setToolTip(tip)
        self._actions[ident] = a
        return a

    def _build_actions(self):
        d = self._def
        d("open_folder", "フォルダを開く", "folder-open", self.open_folder_action, "Ctrl+O", "このタブのフォルダを変更")
        d("new_folder_tab", "フォルダを新しいタブで開く", "columns", lambda: self.strip.add_tab_dialog(), "Ctrl+T")
        d("refresh", "更新", "refresh", self.refresh_all, "F5")
        d("rename", "一括リネーム", "rename", self.do_rename, "F2")
        d("edit", "編集タブへ", "edit", lambda: self.tabbar.setCurrentIndex(TAB_EDIT), "Ctrl+E")
        d("undo", "元に戻す", "undo", self.undo_last, "Ctrl+Z",
          "直前の操作を元に戻す(リネーム・グループへの追加/移動/新規作成/名前の変更/閉じる など)")
        d("delete", "削除", "trash", self.do_delete, "Del",
          "フォルダ一覧:ごみ箱へ移動 / グループ内:グループから外す(元ファイルは残る)")
        d("move", "移動…", "move", lambda: self.move_copy(True), None, "別のフォルダへ移動")
        d("copy", "コピー…", "copy", lambda: self.move_copy(False), None, "別のフォルダへコピー")
        d("group_new", "新規グループ", "tag", self.new_group, "Ctrl+G")
        d("group_add", "グループに追加", "plus", self.popup_assign_menu, None, "選択した画像をグループに追加")
        d("group_remove", "グループから外す", "minus", self.unassign_selected, None, "グループから外す(元ファイルは残る)")
        d("auto_group", "自動グループ", "wand", self.popup_auto_menu, None, "拡張子・日付・向きで自動グループ分け")
        d("create_folders", "グループ→フォルダ", "folder-plus", lambda: self.create_folders(),
          None, "グループごとにフォルダを作って移動/コピー")
        d("export_pdf", "PDF に書き出し・印刷…", "file-text", self.export_pdf, "Ctrl+P",
          "選択した画像・フォルダ・グループを PDF に書き出す")
        d("viewer", "拡大ビューア", "eye", self.open_viewer_selected)
        d("select_all", "すべて選択", "check-all", self.select_all, "Ctrl+A")
        d("reveal", "エクスプローラーで表示", "external", self.reveal)
        d("theme_toggle", "ライト/ダーク切替", "moon", self.toggle_theme)
        d("settings", "設定", "settings", self.open_settings, "Ctrl+,")
        d("customize_toolbar", "ツールバー編集", "palette", lambda: self.open_settings(2))
        d("shortcuts", "ショートカット一覧", "keyboard", self.show_shortcuts, "F1")
        d("slideshow", "スライドショー", "play", self.start_slideshow, "F11",
          "スライドショー(一覧に見えている画像を、選んでいる画像から全画面で)")
        d("find_similar", "似た画像・同じ画像を探す…", "similar", self.find_similar, "Ctrl+D",
          "似た画像・同じ画像を探す(今のフォルダ)")
        d("search", "画像を探す…", "search", self.open_search, "Ctrl+F",
          "画像を探す(フォルダをまたいで、名前・評価・色タグ・グループ・撮影日で)")
        d("xmp_export", "評価・色タグを写真に書き出す(XMP)…", "save", lambda: self.export_xmp(),
          None, "評価・色タグを写真の XMP に書き出す(Lightroom・Bridge・エクスプローラーで見える)")
        d("xmp_import", "写真から評価・色タグを読み込む(XMP)", "down", lambda: self.import_xmp(),
          None, "写真の XMP(Lightroom などで付けたもの)から評価・色タグを読み込む")
        d("photo_map", "撮影場所をまとめて地図で見る", "external", lambda: self.show_photo_map(), None,
          "選んだ画像(選んでいなければ一覧の画像)の撮影場所を 1 枚の地図に出す(ブラウザで開く)")
        d("export_kml", "撮影場所を KML に書き出す(Google マイマップ用)…", "save", lambda: self.export_kml(), None,
          "撮影場所を KML ファイルに。Google マイマップ(無料)に読み込むと Google の地図で見られる")
        d("compare", "並べて比べる", "compare", self.compare_selected, "Ctrl+K",
          "選んだ 2〜4 枚を並べて比べる(ズーム・位置が連動)")
        d("cull", "ふるい分け", "cull", self.start_cull, "Ctrl+J",
          "ふるい分け(1枚ずつ「残す / 不要」を付けて、最後にまとめて片付ける)")
        d("copy_image", "画像をクリップボードにコピー", "clipboard", self.copy_image, "Ctrl+Shift+C",
          "画像をクリップボードにコピー(メールや資料に貼れる。エクスプローラーに貼るとファイルのコピー)")
        d("check_update", "更新を確認…", "refresh", self.show_update, None, "GitHub に新しいバージョンがあるか確認")
        d("about", "バージョン情報", "info", self.show_about)
        d("toggle_strip", "下部の画像一覧を隠す/表示", "down", self.toggle_strip, "Ctrl+B")
        d("simple_preview", "画像だけ表示", "image", lambda: self.set_simple_preview(),
          "I", "プレビューを画像だけにする(情報欄・ボタンを隠す)/ 元に戻す")
        d("tab_preview", "プレビュー", "image", lambda: self.tabbar.setCurrentIndex(TAB_PREVIEW), "Ctrl+1")
        d("tab_group", "グループ", "layers", lambda: self.tabbar.setCurrentIndex(TAB_GROUP), "Ctrl+2")
        d("tab_edit", "編集", "edit", lambda: self.tabbar.setCurrentIndex(TAB_EDIT), "Ctrl+3")
        for n in range(1, 6):
            d(f"rate_{n}", f"評価 {'★' * n}", "star", lambda n=n: self.set_rating(n), str(n))
        d("rate_0", "評価を外す", "x", lambda: self.set_rating(0), "0")
        for i, (key, name, _c) in enumerate(COLORS, 1):
            d(f"color_{key}", f"色タグ: {name}", "tag", lambda key=key: self.toggle_color(key), f"Alt+{i}",
              f"色タグ: {name}(もう一度で外す)")
        d("color_none", "色タグを外す", "x", lambda: self.set_color(None), "Alt+0")
        self._actions["undo"].setEnabled(False)

    def act(self, ident) -> QAction:
        return self._actions[ident]

    def registry(self):
        return [(i, a.text(), a.icon()) for i, a in self._actions.items()]

    def register_icon_widget(self, w: QWidget):
        name = w.property("icon_name")
        self._icon_widgets.append((w, name))
        w.setIcon(svg_icon(name, self.tk["text"]))

    def refresh_icons(self):
        c = self.tk["text"]
        for ident, a in self._actions.items():
            n = a.property("icon_name")
            if ident == "theme_toggle":
                n = "sun" if self.mode == "dark" else "moon"
                a.setText("ライトモードにする" if self.mode == "dark" else "ダークモードにする")
            if a.property("dot_color"):          # 色タグは色の丸のまま
                a.setIcon(_dot_icon(a.property("dot_color")))
                continue
            a.setIcon(svg_icon(n, c))
        self.tabbar.set_icons(self.tk["muted"])
        if getattr(self, "label_editor", None) is not None:
            self.label_editor.set_muted(self.tk["muted"])
        refresh_themed(self.tk)
        alive = []
        for w, n in self._icon_widgets:
            try:
                w.setIcon(svg_icon(n, c))
                alive.append((w, n))
            except RuntimeError:
                pass
        self._icon_widgets = alive

    # ================================================================ メニュー・ツールバー
    def _build_menu(self):
        mb = self.menuBar()
        A = self.act
        f = mb.addMenu("ファイル(&F)")
        for i in ("open_folder", "new_folder_tab", "refresh", "search"):
            f.addAction(A(i))
        f.addSeparator()
        f.addAction(A("export_pdf"))
        f.addAction(A("export_kml"))
        f.addSeparator()
        f.addAction("終了", self.close)
        e = mb.addMenu("編集(&E)")
        for i in ("rename", "undo", None, "move", "copy", "delete", None, "copy_image", "select_all", None,
                  "find_similar"):
            e.addAction(A(i)) if i else e.addSeparator()
        lm = mb.addMenu("ラベル(&L)")
        self._fill_label_menu(lm)
        lm.addSeparator()
        lm.addAction(A("xmp_export"))
        lm.addAction(A("xmp_import"))
        g = mb.addMenu("グループ(&G)")
        for i in ("group_new", "group_add", "group_remove", None, "auto_group", "create_folders"):
            g.addAction(A(i)) if i else g.addSeparator()
        v = mb.addMenu("表示(&V)")
        self.act_videos = QAction("動画も一覧に出す", self)
        self.act_videos.setCheckable(True)
        self.act_videos.setChecked(self.show_videos())
        self.act_videos.toggled.connect(self._toggle_videos)
        v.addAction(self.act_videos)
        for i in ("tab_preview", "tab_group", "tab_edit", None, "slideshow", "compare", "cull", None, "simple_preview", "toggle_strip"):
            v.addAction(A(i)) if i else v.addSeparator()
        v.addAction(A("photo_map"))
        sm = v.addMenu("画像一覧の位置")
        from PySide6.QtGui import QActionGroup
        self._side_group = QActionGroup(self)
        for text, side in (("下", "bottom"), ("左", "left"), ("右", "right")):
            a = sm.addAction(text, lambda side=side: self.set_strip_side(side))
            a.setCheckable(True)
            a.setData(side)
            self._side_group.addAction(a)
        sm.aboutToShow.connect(lambda: [a.setChecked(a.data() == self.strip_side()) for a in self._side_group.actions()])
        for i in ("theme_toggle", "customize_toolbar", "settings"):
            v.addAction(A(i))
        h = mb.addMenu("ヘルプ(&H)")
        h.addAction(A("shortcuts"))
        h.addSeparator()
        h.addAction(A("check_update"))
        h.addAction(A("about"))

    def rebuild_toolbar(self):
        tb = self.toolbar
        tb.clear()
        seen = set()
        for ident in self.prefs.toolbar_items:
            ident = OLD_TOOLBAR_IDS.get(ident, ident)
            if ident == "|":
                tb.addSeparator()
            elif ident in self._actions and ident not in seen:
                seen.add(ident)
                tb.addAction(self._actions[ident])
        style = {"icon": Qt.ToolButtonStyle.ToolButtonIconOnly, "text": Qt.ToolButtonStyle.ToolButtonTextOnly,
                 "icon_text_side": Qt.ToolButtonStyle.ToolButtonTextBesideIcon,
                 "icon_text_under": Qt.ToolButtonStyle.ToolButtonTextUnderIcon}[self.prefs.toolbar_style]
        tb.setToolButtonStyle(style)
        tb.setIconSize(QSize(self.prefs.icon_size, self.prefs.icon_size))
        tb.setMovable(not self.prefs.toolbar_locked)
        tb.setFloatable(False)

    def _toolbar_menu(self, pos):
        m = QMenu(self)
        sm = m.addMenu("ボタンの表示形式")
        for t, v in STYLES:
            a = sm.addAction(t)
            a.setCheckable(True)
            a.setChecked(self.prefs.toolbar_style == v)
            a.triggered.connect(lambda _c=False, v=v: self._set_pref(toolbar_style=v))
        lock = m.addAction("ツールバーを固定")
        lock.setCheckable(True)
        lock.setChecked(self.prefs.toolbar_locked)
        lock.triggered.connect(lambda on: self._set_pref(toolbar_locked=on))
        m.addSeparator()
        m.addAction("ツールバーをカスタマイズ…", lambda: self.open_settings(2))
        m.exec(self.toolbar.mapToGlobal(pos))

    def _set_pref(self, **kw):
        self.apply_prefs(replace(self.prefs, **kw))

    # ================================================================ 設定・テーマ
    def apply_prefs(self, prefs: Prefs):
        self.prefs = prefs
        prefs.save(self.settings)
        self.mode, self.tk = apply_theme(QApplication.instance(), prefs)
        set_titlebar_dark(self, self.mode == "dark")
        self.refresh_icons()
        self.rebuild_toolbar()
        self.strip.apply_prefs()
        for card in self.board.cards.values():
            card.pane.apply_prefs()
            card.restyle()
        self.edit.compare.accent = QColor(self.tk["accent"])
        self.edit.compare.update()
        self._update_views()

    def open_settings(self, tab: int = 0):
        dlg = SettingsDialog(self.prefs, self.registry(), self, tab)
        dlg.applied.connect(self.apply_prefs)
        dlg.exec()

    def toggle_theme(self):
        self._set_pref(theme="light" if self.mode == "dark" else "dark")

    def _system_theme_changed(self, *_):
        if self.prefs.theme == "system":
            self.apply_prefs(self.prefs)

    def show_shortcuts(self):
        from .shortcut_dialog import ShortcutDialog
        ShortcutDialog(self, self._actions).exec()

    # ================================================================ バージョン・更新
    def show_about(self):
        import sys
        from PySide6.QtCore import qVersion
        from . import __version__
        where = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.getcwd()
        QMessageBox.information(self, "バージョン情報",
                                f"Image Viewer  バージョン {__version__}\n\n場所: {where}\nQt {qVersion()}")

    def show_update(self, auto_check: bool = True):
        from .update_dialog import UpdateDialog
        UpdateDialog(self, self.settings, auto_check).exec()

    def _startup_update_check(self):
        """起動時にこっそり新しい版を調べ、あればステータスバーで知らせる(ネットワークがなければ何もしない)。"""
        import threading
        from . import updater
        from .update_dialog import auto_enabled, get_repo
        if os.environ.get("IMGVIEWER_INI") or not auto_enabled(self.settings):   # テスト中は調べない
            return
        repo = get_repo(self.settings)

        def run():
            try:
                info = updater.check(repo)
            except Exception:
                return
            if info["newer"]:
                self.update_found.emit(info["version"])
        threading.Thread(target=run, daemon=True).start()

    def _on_update_found(self, version: str):
        btn = QPushButton(f"新しいバージョン {version} があります — 更新…")
        btn.setFlat(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)

        def go():
            self.statusBar().removeWidget(btn)
            btn.deleteLater()
            self.show_update()
        btn.clicked.connect(go)
        self.statusBar().addPermanentWidget(btn)

    # ================================================================ プレビューページ
    def _build_preview_page(self) -> QWidget:
        page = QWidget()
        self.preview_page = page
        self.view = ImageView()
        self.view.setObjectName("imageView")
        self.view.doubleClicked.connect(self.open_viewer_selected)
        self.hint = QLabel("下のフォルダ一覧から画像を選ぶと、ここに大きく表示されます")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setObjectName("muted")
        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(self.hint)
        self.view_stack.addWidget(self.view)

        self.prev_name = ElidedLabel()
        self.prev_name.setObjectName("paneTitle")
        row = QHBoxLayout()
        b_prev, b_next = QPushButton("前へ"), QPushButton("次へ")
        themed(b_prev, "chevron-left", "text", 16)
        themed(b_next, "chevron-right", "text", 16)
        b_next.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        b_fit, b_100, b_big = QPushButton("全体表示"), QPushButton("等倍"), QPushButton("拡大ビューア")
        for b, ic in ((b_fit, "fit"), (b_100, "zoom-in"), (b_big, "expand")):
            themed(b, ic, "text", 15)
        b_prev.setToolTip("前の画像 (←)")
        b_next.setToolTip("次の画像 (→)")
        b_big.setToolTip("拡大ビューアで開く (Enter / ダブルクリック)")
        b_prev.clicked.connect(lambda: self.step_selection(-1))
        b_next.clicked.connect(lambda: self.step_selection(1))
        b_fit.clicked.connect(lambda: self.view.fit_now())
        b_100.clicked.connect(lambda: self.view.actual_size())
        b_big.clicked.connect(self.open_viewer_selected)
        for b in (b_prev, b_next, b_fit, b_100):
            row.addWidget(b)
        row.addWidget(self.prev_name, 1)
        row.addWidget(b_big)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(10, 6, 6, 6)
        ll.addWidget(self.view_stack, 1)
        self.prev_bar = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        self.prev_bar.setLayout(row)
        b_simple = QPushButton("画像だけ")
        b_simple.setToolTip("情報欄とボタンを隠して、画像だけを表示 (I)")
        themed(b_simple, "image", "text", 15)
        b_simple.clicked.connect(lambda: self.set_simple_preview(True))
        row.addWidget(b_simple)
        ll.addWidget(self.prev_bar)
        self.prev_left = left
        # 画像だけ表示のとき、右上に出す「戻す」ボタン
        self.b_unsimple = QToolButton(left)
        self.b_unsimple.setText("情報を表示")
        self.b_unsimple.setToolTip("情報欄とボタンを表示に戻す (I / Esc)")
        self.b_unsimple.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        themed(self.b_unsimple, "info", "text", 15)
        self.b_unsimple.setStyleSheet("QToolButton{background:rgba(127,127,127,60);border:none;border-radius:6px;"
                                      "padding:3px 8px;} QToolButton:hover{background:rgba(127,127,127,110);}")
        self.b_unsimple.clicked.connect(lambda: self.set_simple_preview(False))
        self.b_unsimple.hide()
        left.installEventFilter(self)
        from PySide6.QtGui import QShortcut
        self.sc_unsimple = QShortcut(Qt.Key.Key_Escape, self, lambda: self.set_simple_preview(False))
        self.sc_unsimple.setEnabled(False)

        self.meta = QTableWidget(0, 2)
        self.meta.setHorizontalHeaderLabels(["項目", "値"])
        self.meta.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.meta.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.meta.verticalHeader().setVisible(False)
        self.meta.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.meta.setWordWrap(True)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 6, 10, 6)
        t = QLabel("情報")
        t.setObjectName("paneTitle")
        rl.addWidget(t)
        from .label_widgets import LabelEditor
        self.label_editor = LabelEditor()
        self.label_editor.ratingClicked.connect(self.set_rating)
        self.label_editor.colorClicked.connect(self.set_color)
        rl.addWidget(self.label_editor)
        from .photoextras import HistogramWidget
        self.b_hist = QToolButton()
        self.b_hist.setText("色の分布")
        self.b_hist.setCheckable(True)
        self.b_hist.setAutoRaise(True)
        self.b_hist.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.b_hist.setChecked(str(self.settings.value("show_histogram", "true")).lower() == "true")
        self.hist = HistogramWidget()
        self.hist.setVisible(self.b_hist.isChecked())

        def _hist_toggled(on):
            self.hist.setVisible(on)
            self.settings.setValue("show_histogram", on)
            themed(self.b_hist, "chevron-down" if on else "chevron-right", "muted", 14)
            if on:
                self._prev_timer.start()
        self.b_hist.toggled.connect(_hist_toggled)
        themed(self.b_hist, "chevron-down" if self.b_hist.isChecked() else "chevron-right", "muted", 14)
        rl.addWidget(self.b_hist)
        rl.addWidget(self.hist)
        rl.addWidget(self.meta, 1)
        self.b_map = QPushButton("撮影場所を地図で開く")
        self.b_map.setToolTip("写真の位置情報(GPS)の場所を、ブラウザの地図(OpenStreetMap)で開きます")
        themed(self.b_map, "external", "text", 15)
        self.b_map.clicked.connect(lambda: self.open_map())
        self.b_map.hide()
        rl.addWidget(self.b_map)

        self.prev_right = right
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setSizes([1000, 320])
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)
        return page

    # ================================================================ 画像一覧(置き場所・表示/非表示・大きさ)
    def strip_side(self) -> str:
        return getattr(self, "_strip_side", "bottom")

    def _size_key(self) -> str:
        return "strip_height" if self.strip_side() == "bottom" else "strip_width"

    def set_strip_side(self, side: str):
        """画像一覧を 下 / 左 / 右 に置く。"""
        side = side if side in ("bottom", "left", "right") else "bottom"
        self._strip_side = side
        sp = self.vsplit
        sp.setOrientation(Qt.Orientation.Vertical if side == "bottom" else Qt.Orientation.Horizontal)
        sp.insertWidget(0, self.strip if side == "left" else self._top)
        ti, si = sp.indexOf(self._top), sp.indexOf(self.strip)
        sp.setStretchFactor(ti, 1)
        sp.setStretchFactor(si, 0)
        sp.setCollapsible(ti, False)
        sp.setCollapsible(si, False)
        for i in range(sp.count()):
            h = sp.handle(i)
            if isinstance(h, GripHandle):
                h._sync_look()
                h.update()
        # 小さくしすぎて操作できなくならない程度の下限だけ付ける
        if side == "bottom":
            self.strip.setMinimumSize(0, 70)
            self._top.setMinimumSize(0, 120)
        else:
            self.strip.setMinimumSize(170, 0)
            self._top.setMinimumSize(240, 0)
        self.strip.set_side(side)
        self.settings.setValue("strip_side", side)
        try:
            self._strip_h = int(self.settings.value(self._size_key(), 300 if side == "bottom" else 360))
        except (TypeError, ValueError):
            self._strip_h = 300
        self._update_strip_button()
        if self.strip.isVisible():
            QTimer.singleShot(0, self._apply_strip_size)

    def _apply_strip_size(self):
        sp = self.vsplit
        total = sum(sp.sizes()) or (sp.height() if self.strip_side() == "bottom" else sp.width()) or 900
        n = max(60, min(self._strip_h, total - 120))
        sizes = [0, 0]
        sizes[sp.indexOf(self.strip)] = n
        sizes[sp.indexOf(self._top)] = max(100, total - n)
        sp.setSizes(sizes)

    def _update_strip_button(self):
        show = self.strip.isVisible() if self.isVisible() else str(self.settings.value("strip_visible", "true")).lower() != "false"
        arrow = {"bottom": ("chevron-down", "chevron-up"), "left": ("chevron-left", "chevron-right"),
                 "right": ("chevron-right", "chevron-left")}[self.strip_side()]
        set_themed_icon(self.b_strip, arrow[0] if show else arrow[1])

    def _remember_split(self):
        if self.strip.isVisible():
            h = self.vsplit.sizes()[self.vsplit.indexOf(self.strip)]
            if h > 0:
                self._strip_h = h
                self.settings.setValue(self._size_key(), h)

    def _restore_strip_state(self):
        self.set_strip_side(str(self.settings.value("strip_side", "bottom")))
        if str(self.settings.value("simple_preview", "false")).lower() == "true":
            self.set_simple_preview(True)
        if str(self.settings.value("strip_visible", "true")).lower() == "false":
            self.toggle_strip(False)
        else:
            self._apply_strip_size()

    def is_simple_preview(self) -> bool:
        return getattr(self, "_simple_preview", False)

    def set_simple_preview(self, on: bool | None = None):
        """プレビューを画像だけにする(情報欄・下のボタン・見出しを隠す)。"""
        if on is None:
            on = not self.is_simple_preview()
        self._simple_preview = on
        self.prev_right.setVisible(not on)
        self.prev_bar.setVisible(not on)
        self.prev_left.layout().setContentsMargins(*((0, 0, 0, 0) if on else (10, 6, 6, 6)))
        self.mode_title.setVisible(not (on and self.tabbar.currentIndex() == TAB_PREVIEW))
        self.b_unsimple.setVisible(on)
        self.sc_unsimple.setEnabled(on)
        self._place_unsimple()
        self.settings.setValue("simple_preview", "true" if on else "false")
        a = self.act("simple_preview")
        a.blockSignals(True)
        a.setText("画像だけ表示をやめる" if on else "画像だけ表示")
        a.blockSignals(False)
        if self.tabbar.currentIndex() == TAB_PREVIEW:
            QTimer.singleShot(0, self.view.fit_now)

    def _place_unsimple(self):
        b = self.b_unsimple
        b.adjustSize()
        b.move(self.prev_left.width() - b.width() - 10, 10)
        b.raise_()

    def toggle_strip(self, show: bool | None = None):
        if show is None:
            show = not self.strip.isVisible()
        self.strip.setVisible(show)
        self.b_strip.blockSignals(True)
        self.b_strip.setChecked(show)
        self.b_strip.blockSignals(False)
        self.settings.setValue("strip_visible", "true" if show else "false")
        self._update_strip_button()
        if show:
            self._apply_strip_size()

    # ================================================================ タブ・選択
    def _update_mode_title(self):
        i = self.tabbar.currentIndex()
        self.mode_title.setText(TABS[i][0])
        self.mode_title.setVisible(not (self.is_simple_preview() and i == TAB_PREVIEW))
        self.setProperty("modeIdx", i)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _tab_changed(self, i: int):
        self.stack.setCurrentIndex(i)
        self._update_mode_title()
        self._update_views()

    def _set_active(self, pane: ThumbPane):
        if self.active is pane:
            return
        if self.active is not None:
            try:
                self.active.set_active(False)
            except RuntimeError:
                pass
        self.active = pane
        pane.set_active(True)
        self._prev_timer.start()
        self._update_status()

    def _pane_selection(self, pane: ThumbPane):
        if pane.selected_paths():
            self._set_active(pane)
            for other in [self.strip] + [c.pane for c in self.board.cards.values()]:
                if other is not pane:
                    other.clear_selection_silent()
        if pane is self.active:
            self._prev_timer.start()
            self._update_status()

    def selected_paths(self) -> list[Path]:
        return self.active.selected_paths() if self.active else []

    def _need_selection(self) -> list[Path]:
        sel = self.selected_paths()
        if not sel:
            QMessageBox.information(self, "画像を選択", "対象の画像を選択してください。\n(Ctrl+A でそのパネルをすべて選択)")
        return sel

    def _text_focus(self):
        w = QApplication.focusWidget()
        return w if isinstance(w, QLineEdit) else None

    def select_all(self):
        if (w := self._text_focus()):
            w.selectAll()
        elif self.active:
            self.active.select_all()

    def step_selection(self, d: int):
        pane = self.strip
        if not pane.shown:
            return
        sel = pane.selected_paths()
        i = pane.shown.index(sel[0]) if sel and sel[0] in pane.shown else -1
        j = min(len(pane.shown) - 1, max(0, i + d))
        pane.select([pane.shown[j]])
        it = pane.items.get(str(pane.shown[j]))
        if it:
            pane.list.scrollToItem(it)

    def _autoselect(self):
        """フォルダを開いた直後に先頭の画像を選び、プレビューが空にならないようにする。"""
        if self.strip.shown and not self.selected_paths():
            self.strip.select([self.strip.shown[0]])

    def _update_status(self):
        sel = self.selected_paths()
        size = 0
        for p in sel:
            try:
                size += p.stat().st_size
            except OSError:
                pass
        where = str(self.strip.folder) if self.strip.folder else ""
        self.status_lbl.setText(f"{where}    {len(self.strip.paths)} 枚")
        self.sel_lbl.setText(f"選択 {len(sel)} 枚" + (f" ({size / 1048576:.1f} MB)" if sel else ""))

    def _update_views(self):
        sel = self.selected_paths()
        tab = self.tabbar.currentIndex()
        if tab == TAB_EDIT:
            from . import formats
            self.edit.set_files(formats.images_only(sel))
        elif tab == TAB_PREVIEW:
            self._update_preview(sel)

    def show_videos(self) -> bool:
        return str(self.settings.value("show_videos", "true")).lower() == "true"

    def _toggle_videos(self, on: bool):
        self.settings.setValue("show_videos", on)
        self.refresh_all()

    def _stop_media(self):
        if getattr(self, "_movie", None) is not None:
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None
        if getattr(self, "video_panel", None) is not None:
            self.video_panel.stop()

    def _video_panel(self):
        if getattr(self, "video_panel", None) is None:
            from .video import VideoPanel
            self.video_panel = VideoPanel()
            self.view_stack.addWidget(self.video_panel)
        return self.video_panel

    def _play_animation(self, p: Path) -> bool:
        """GIF・WebP のアニメーションなら動かして True。"""
        from . import formats
        if p.suffix.lower() not in formats.ANIM_EXTS:
            return False
        try:
            from PIL import Image
            with Image.open(p) as im:
                if getattr(im, "n_frames", 1) <= 1:
                    return False
        except Exception:  # noqa: BLE001
            return False
        from PySide6.QtGui import QMovie
        mv = QMovie(str(p), parent=self)
        if not mv.isValid():
            mv.deleteLater()
            return False
        mv.setCacheMode(QMovie.CacheMode.CacheAll)
        mv.jumpToFrame(0)
        self.view.set_image(mv.currentImage())
        mv.frameChanged.connect(lambda _i, mv=mv: self.view.item.setPixmap(mv.currentPixmap()))
        self._movie = mv
        mv.start()
        self.view_stack.setCurrentIndex(1)
        return True

    def _update_preview(self, sel: list[Path]):
        self._stop_media()
        if not sel:
            self.view_stack.setCurrentIndex(0)
            self.prev_name.set_full("")
            self.meta.setRowCount(0)
            self.label_editor.set_state(0, None, enabled=False)
            self.hist.set_data(None)
            self.b_map.hide()
            return
        p = sel[0]
        self.prev_name.set_full(p.name + (f"  (他 {len(sel) - 1} 枚を選択中)" if len(sel) > 1 else ""))
        self.label_editor.set_state(self.labels.rating_of(p), self.labels.color_of(p))
        from . import formats
        if formats.is_video(p):
            self._show_video_preview(p)
            return
        try:
            if not self._play_animation(p):
                self.view.set_image(load_qimage(p, 2600))
                self.view_stack.setCurrentIndex(1)
        except Exception as e:
            self.view.set_image(None)
            self.hint.setText(f"表示できません\n{e}")
            self.view_stack.setCurrentIndex(0)
        rows = [("場所", str(p.parent))]
        from .photoextras import format_latlon, gps_of, histogram
        if self.b_hist.isChecked():
            self.hist.set_data(histogram(p))
        gps = gps_of(p)
        self.b_map.setVisible(gps is not None)
        if gps:
            rows.append(("撮影場所", format_latlon(*gps)))
        g = self.store.group_of(p)
        if g:
            rows.append(("グループ", g))
        from .labels import COLOR_NAME, stars_text
        if self.labels.rating_of(p):
            rows.append(("評価", stars_text(self.labels.rating_of(p))))
        if self.labels.color_of(p):
            rows.append(("色タグ", COLOR_NAME[self.labels.color_of(p)]))
        try:
            rows += read_metadata(p)
        except OSError:      # 表示の直前にエクスプローラーで消された・移されたとき
            rows.append(("状態", "ファイルが見つかりません"))
        self.meta.setRowCount(len(rows))
        for r, (k, v) in enumerate(rows):
            self.meta.setItem(r, 0, QTableWidgetItem(k))
            self.meta.setItem(r, 1, QTableWidgetItem(v))
        self.meta.resizeRowsToContents()

    # ================================================================ 色タグ・評価
    def _fill_label_menu(self, m: QMenu, submenus: bool = False):
        from .labels import COLOR_HEX
        rm = m.addMenu(svg_icon("star"), "評価") if submenus else m
        for n in range(5, 0, -1):
            rm.addAction(self.act(f"rate_{n}"))
        rm.addAction(self.act("rate_0"))
        if not submenus:
            m.addSeparator()
        cm = m.addMenu(svg_icon("tag"), "色タグ") if submenus else m
        for key, _name, _c in COLORS:
            a = self.act(f"color_{key}")
            a.setProperty("dot_color", COLOR_HEX[key])
            a.setIcon(_dot_icon(COLOR_HEX[key]))
            cm.addAction(a)
        cm.addAction(self.act("color_none"))

    def _label_targets(self) -> list[Path]:
        # 入力欄で数字を打つときは、入力欄がキーを先に受け取るのでここまで来ない(テスト済み)
        return self.selected_paths()

    def set_rating(self, n: int):
        sel = self._label_targets()
        if sel:
            self.labels.set_rating(sel, n)
            self.statusBar().showMessage(f"{len(sel)} 枚の評価を{'外しました' if not n else '★' * n + ' にしました'}", 4000)

    def toggle_color(self, key: str):
        sel = self._label_targets()
        if sel:
            self.labels.toggle_color(sel, key)

    def set_color(self, key: str | None):
        sel = self._label_targets()
        if sel:
            self.labels.set_color(sel, key)

    def _labels_changed(self):
        self._prev_timer.start()       # 情報欄を更新

    def _show_video_preview(self, p: Path):
        self.hist.set_data(None)
        self.b_map.hide()
        try:
            panel = self._video_panel()
            panel.set_source(p)
            self.view_stack.setCurrentWidget(panel)
        except Exception as e:  # noqa: BLE001 — 動画の部品が使えない
            self.hint.setText(f"動画を再生できません\n{e}\n(右クリック →「既定のアプリで開く」)")
            self.view_stack.setCurrentIndex(0)
        rows = [("場所", str(p.parent)), ("種類", f"動画({p.suffix.lstrip('.').upper()})")]
        g = self.store.group_of(p)
        if g:
            rows.append(("グループ", g))
        try:
            st = p.stat()
            rows += [("ファイルサイズ", f"{st.st_size:,} bytes"),
                     ("更新日時", datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"))]
        except OSError:
            rows.append(("状態", "ファイルが見つかりません"))
        self.meta.setRowCount(len(rows))
        for r, (k, v) in enumerate(rows):
            self.meta.setItem(r, 0, QTableWidgetItem(k))
            self.meta.setItem(r, 1, QTableWidgetItem(v))
        self.meta.resizeRowsToContents()

    def _open_viewer(self, paths: list[Path], idx: int):
        if not paths:
            return
        from . import formats
        target = paths[idx] if 0 <= idx < len(paths) else paths[0]
        if formats.is_video(target):           # 動画はプレビューで再生(拡大ビューアは画像だけ)
            self.tabbar.setCurrentIndex(TAB_PREVIEW)
            if getattr(self, "video_panel", None) is not None:
                self.video_panel.toggle()
            return
        imgs = formats.images_only(paths)
        from .viewer import ViewerDialog
        ViewerDialog(imgs, imgs.index(target), self).exec()

    def start_slideshow(self):
        """一覧に見えている画像(絞り込み・並び順どおり)を、選んでいる画像から全画面で。"""
        from . import formats
        pane = self.active or self.strip
        files = formats.images_only(pane.shown)
        if not files:
            QMessageBox.information(self, "スライドショー", "一覧に画像がありません。")
            return
        sel = pane.selected_paths()
        start = files.index(sel[0]) if sel and sel[0] in files else 0
        from .slideshow import Slideshow, clamp_interval
        self.slideshow = Slideshow(files, start, clamp_interval(self.settings.value("slideshow_interval")),
                                   self.settings, None)
        self.slideshow.destroyed.connect(lambda *_: setattr(self, "slideshow", None))
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            self.slideshow.resize(1280, 800)
            self.slideshow.show()
        else:
            self.slideshow.showFullScreen()
        self.slideshow.activateWindow()

    def find_similar(self):
        folder = self.strip.folder
        if not folder or not Path(folder).is_dir():
            QMessageBox.information(self, "似た画像を探す", "先にフォルダを開いてください。")
            return
        from .dupdialog import DuplicateDialog
        self.dup_dialog = DuplicateDialog(self, folder)
        self.dup_dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.dup_dialog.destroyed.connect(lambda *_: setattr(self, "dup_dialog", None))
        self.dup_dialog.show()

    def open_map(self, path: Path | None = None) -> str | None:
        """撮影場所をブラウザの地図で開く。開いた URL を返す(位置情報が無ければ None)。"""
        from .photoextras import gps_of, map_url
        sel = [path] if path else self.selected_paths()
        gps = gps_of(sel[0]) if sel else None
        if not gps:
            self.statusBar().showMessage("この画像には位置情報(GPS)がありません", 4000)
            return None
        url = map_url(*gps)
        QDesktopServices.openUrl(QUrl(url))
        return url

    def _map_spots(self, paths):
        from . import formats
        from .photomap import collect
        paths = formats.images_only(list(paths) if paths else (self.selected_paths() if len(self.selected_paths()) > 1
                                                                else list(self.strip.shown)))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            spots = collect(paths)
        finally:
            QApplication.restoreOverrideCursor()
        if not spots:
            QMessageBox.information(self, "撮影場所", f"{len(paths)} 枚の中に、位置情報(GPS)のある画像がありません。")
        return spots, len(paths)

    def _map_title(self) -> str:
        return f"撮影場所 - {self.strip.folder.name}" if self.strip.folder else "撮影場所"

    def show_photo_map(self, paths=None) -> Path | None:
        """複数の画像の撮影場所を 1 枚の地図ページにしてブラウザで開く(OpenStreetMap。キー不要)。"""
        from .photomap import write_html
        spots, n = self._map_spots(paths)
        if not spots:
            return None
        f = write_html(spots, self._map_title())
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(f)))
        self.statusBar().showMessage(f"{n} 枚のうち {len(spots)} 枚の撮影場所を地図に出しました", 6000)
        return f

    def export_kml(self, paths=None) -> Path | None:
        """撮影場所を KML に書き出す。Google マイマップの「インポート」で読み込める。"""
        from .photomap import build_kml
        spots, n = self._map_spots(paths)
        if not spots:
            return None
        start = str((self.strip.folder or Path.home()) / "撮影場所.kml")
        fn, _ = QFileDialog.getSaveFileName(self, "KML に書き出す", start, "KML (*.kml)")
        if not fn:
            return None
        out = Path(fn)
        try:
            out.write_text(build_kml(spots, self._map_title()), encoding="utf-8")
        except OSError as e:
            QMessageBox.warning(self, "書き出せません", str(e))
            return None
        QMessageBox.information(self, "KML に書き出しました",
                                f"{len(spots)} か所を書き出しました。\n\n"
                                "Google マップで見るには: Google マイマップ(mymaps.google.com)で新しい地図を作り、"
                                "「インポート」からこのファイルを選びます(無料)。")
        return out

    # ================================================================ 探す
    def open_search(self):
        from .searchdialog import SearchDialog
        self.search_dialog = SearchDialog(self, self.strip.folder)
        self.search_dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.search_dialog.destroyed.connect(lambda *_: setattr(self, "search_dialog", None))
        self.search_dialog.show()
        self.search_dialog.activateWindow()

    # ================================================================ XMP
    def _xmp_targets(self, paths) -> list[Path]:
        return list(paths) if paths else (self.selected_paths() or list(self.strip.shown))

    def export_xmp(self, paths: list[Path] | None = None, confirm: bool = True) -> dict | None:
        """評価・色タグが付いている画像だけ、写真の XMP に書き出す。"""
        from . import xmp
        targets = [p for p in self._xmp_targets(paths)
                   if self.labels.rating_of(p) or self.labels.color_of(p)]
        if not targets:
            QMessageBox.information(self, "XMP に書き出す", "評価・色タグが付いた画像がありません。")
            return None
        n_jpg = sum(1 for p in targets if p.suffix.lower() in xmp.JPEG_EXTS)
        if confirm:
            msg = (f"評価・色タグが付いた {len(targets)} 枚を、写真の XMP に書き出します。\n\n"
                   f"・JPEG {n_jpg} 枚: ファイルの中の XMP だけを書き換えます(画質・EXIF・更新日時は変わりません)\n"
                   f"・そのほか {len(targets) - n_jpg} 枚: 同じ名前の .xmp ファイルを横に置きます\n"
                   "・既にある XMP の情報(Lightroom の現像設定など)は残し、評価と色だけを入れ替えます\n"
                   "・オレンジは Lightroom に無いので「Yellow(黄)」として書きます\n\n実行しますか?")
            if QMessageBox.question(self, "XMP に書き出す", msg) != QMessageBox.StandardButton.Yes:
                return None
        done = {"embedded": 0, "sidecar": 0}
        failed = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for p in targets:
                try:
                    done[xmp.write(p, self.labels.rating_of(p), self.labels.color_of(p))] += 1
                except Exception as e:  # noqa: BLE001
                    failed.append(f"{p.name}: {e}")
        finally:
            QApplication.restoreOverrideCursor()
        msg = f"書き出しました: JPEG の中 {done['embedded']} 枚、.xmp ファイル {done['sidecar']} 枚"
        if failed:
            QMessageBox.warning(self, "書き出せなかった画像", msg + "\n\n" + "\n".join(failed[:10]))
        else:
            self.statusBar().showMessage(msg, 6000)
        done["failed"] = len(failed)
        return done

    def import_xmp(self, paths: list[Path] | None = None) -> int:
        """写真の XMP から評価・色タグを読み込む(XMP に無いものは今のまま)。戻り値: 読み込んだ枚数。"""
        from . import xmp
        targets = self._xmp_targets(paths)
        by_rating: dict[int, list[Path]] = {}
        by_color: dict[str, list[Path]] = {}
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for p in targets:
                r, c = xmp.read(p)
                if r:
                    by_rating.setdefault(r, []).append(p)
                if c:
                    by_color.setdefault(c, []).append(p)
        finally:
            QApplication.restoreOverrideCursor()
        for r, ps in by_rating.items():
            self.labels.set_rating(ps, r)
        for c, ps in by_color.items():
            self.labels.set_color(ps, c)
        n = len({p for ps in list(by_rating.values()) + list(by_color.values()) for p in ps})
        self.statusBar().showMessage(f"{len(targets)} 枚を調べ、{n} 枚の評価・色タグを読み込みました", 6000)
        return n

    def open_viewer_selected(self):
        pane = self.active or self.strip
        sel = pane.selected_paths()
        if sel and sel[0] in pane.shown:
            self._open_viewer(pane.shown, pane.shown.index(sel[0]))

    # ================================================================ フォルダ
    def _restore_folders(self, start_folder: Path | None):
        tabs, current = [], 0
        if start_folder:
            tabs = [str(start_folder)]
        elif self.prefs.restore_panes:
            try:
                spec = json.loads(self.settings.value("strip_spec", "{}"))
                tabs, current = spec.get("tabs", []), int(spec.get("current", 0))
            except (ValueError, TypeError):
                tabs = []
        tabs = [t for t in tabs if Path(t).is_dir()]
        if not tabs:
            last = Path(self.settings.value("last_folder", str(Path.home() / "Pictures")))
            tabs = [str(last if last.is_dir() else Path.home())]
        for t in tabs:
            self.strip.add_tab(Path(t), activate=False)
        self.strip.tabs.setCurrentIndex(min(current, len(tabs) - 1) if not start_folder else 0)
        self.strip._tab_changed(self.strip.tabs.currentIndex())

    def open_folder_action(self):
        d = QFileDialog.getExistingDirectory(self, "画像フォルダを選択", str(self.strip.folder or Path.home()))
        if d:
            self.strip.set_folder(Path(d))
            self.settings.setValue("last_folder", d)

    def choose_folder_for(self, pane):
        self.open_folder_action()

    def refresh_all(self, select: list[Path] | None = None):
        self.strip.refresh(select=select if select is not None else None)
        self.board.refresh()
        self._update_status()

    # ================================================================ リネーム・編集・削除・移動
    def do_rename(self):
        sel = self._need_selection()
        if not sel:
            return
        groups = {p: self.store.group_of(p) or "" for p in sel}
        dlg = RenameDialog(sel, groups, self)
        if dlg.exec() != RenameDialog.DialogCode.Accepted or not dlg.renamed:
            return
        self.undo_stack.append(dlg.renamed)
        self._push_history("rename")
        self._after_rename(dlg.renamed, True)

    # ================================================================ 元に戻す
    def _push_history(self, kind: str):
        self.history.append(kind)
        del self.history[:-100]
        self._sync_undo()

    def _sync_undo(self):
        if "undo" not in getattr(self, "_actions", {}):
            return
        a = self.act("undo")
        if not self.history:
            a.setEnabled(False)
            a.setText("元に戻す")
            return
        a.setEnabled(True)
        a.setText("元に戻す: " + {"rename": "リネーム", "groups": "グループの変更"}[self.history[-1]])

    def undo_last(self):
        if (w := self._text_focus()):
            w.undo()
            return
        while self.history:
            kind = self.history.pop()
            if kind == "rename" and self.undo_stack:
                self.history.append(kind)
                if self.undo_rename():
                    self.history.pop()
                break
            if kind == "groups" and self.store.undo_last():
                self.statusBar().showMessage("グループの変更を元に戻しました", 5000)
                break
        self._sync_undo()

    def undo_rename(self) -> bool:
        if not self.undo_stack:
            return False
        done = self.undo_stack[-1]
        try:
            undo_renames(done)
        except Exception as e:
            QMessageBox.critical(self, "元に戻せません", str(e))
            return False
        self.undo_stack.pop()
        self._after_rename(done, False)
        return True

    def _after_rename(self, done, forward: bool):
        newsel = []
        with self.store.quiet():
            for src, dst in done:
                a, b = (src, dst) if forward else (dst, src)
                self.store.rename_file(a, b)
                self.labels.rename_file(a, b)
                self.thumbs.move(a, b)
                newsel.append(b)
            self.store.save()
        self.labels.save()
        self.refresh_all(select=newsel)
        self.statusBar().showMessage(f"{len(done)} 件の名前を{'変更' if forward else '元に戻'}しました", 5000)

    def _edit_applied(self, results):
        for r in results:
            self.thumbs.invalidate(r.src)
        self.refresh_all()

    def do_delete(self):
        """フォルダ一覧ではごみ箱へ。グループ内ではグループから外すだけ(元のファイルは消さない)。"""
        if (w := self._text_focus()):
            w.del_()
            return
        pane, sel = self.active, self.selected_paths()
        if not pane or not sel:
            return
        if pane.kind == "card":
            self.assign(sel, None)
            self.statusBar().showMessage(
                f"{len(sel)} 枚をグループ「{pane.group}」から外しました(元のファイルは残っています)", 6000)
            return
        if self.prefs.confirm_delete:
            names = "\n".join(f"・{p.name}" for p in sel[:8]) + (f"\n…ほか {len(sel) - 8} 件" if len(sel) > 8 else "")
            if QMessageBox.question(self, "ごみ箱へ移動", f"{len(sel)} 件をごみ箱へ移動しますか?\n\n{names}"
                                    ) != QMessageBox.StandardButton.Yes:
                return
        gone, failed = self.trash_files(sel)
        if failed:
            QMessageBox.warning(self, "削除できませんでした", "\n".join(failed[:10]))
        else:
            self.statusBar().showMessage(f"{len(gone)} 件をごみ箱へ移動しました", 5000)

    def trash_files(self, paths: list[Path]) -> tuple[list[Path], list[str]]:
        """ごみ箱へ移し(完全には消さない)、グループ・ラベルからも外して一覧を更新する。戻り値: (移せたもの, 失敗した名前)。"""
        failed, gone = [], []
        for p in paths:
            if QFile.moveToTrash(str(p)):
                gone.append(p)
                self.thumbs.invalidate(p)
            else:
                failed.append(p.name)
        if gone:
            with self.store.quiet():          # ファイルが無いので、グループだけ戻しても意味がない
                self.store.forget(gone)
            self.labels.forget(gone)
        self.refresh_all(select=[])
        return gone, failed

    def move_copy(self, move: bool):
        sel = self._need_selection()
        if not sel:
            return
        d = QFileDialog.getExistingDirectory(self, "移動先" if move else "コピー先",
                                             str(self.strip.folder or Path.home()))
        if not d:
            return
        dest_dir = Path(d)
        done, errors = 0, []
        for p in sel:
            dst = dest_dir / p.name
            i = 1
            while dst.exists():
                dst = dest_dir / f"{p.stem}_{i}{p.suffix}"
                i += 1
            try:
                if move:
                    shutil.move(str(p), str(dst))
                    self.store.rename_file(p, dst)
                    self.labels.rename_file(p, dst)
                    self.thumbs.move(p, dst)
                else:
                    shutil.copy2(p, dst)
                done += 1
            except OSError as e:
                errors.append(f"{p.name}: {e}")
        with self.store.quiet():
            self.store.save()
        self.labels.save()
        self.refresh_all(select=[])
        msg = f"{done} 件を{'移動' if move else 'コピー'}しました。"
        if errors:
            QMessageBox.warning(self, "一部失敗", msg + "\n\n" + "\n".join(errors[:8]))
        else:
            self.statusBar().showMessage(msg, 5000)

    # ================================================================ グループ
    def new_group(self, parent: str | None = None) -> str | None:
        parent = parent if isinstance(parent, str) and parent in self.store.groups else None
        title = f"「{parent}」の中に子グループ" if parent else "新規グループ"
        name, ok = QInputDialog.getText(self, title, "グループ名:", text=self.store.unique_name())
        name = name.strip()
        if not ok or not name:
            return None
        if name in self.store.groups:
            QMessageBox.warning(self, "作れません", "同じ名前のグループが既にあります")
            return None
        sel = self.selected_paths()
        self.store.ensure(name)
        if parent:
            self.store.set_parent(name, parent)
        if sel and QMessageBox.question(self, "グループに追加",
                                        f"選択中の {len(sel)} 枚を「{name}」に追加しますか?"
                                        ) == QMessageBox.StandardButton.Yes:
            self.assign(sel, name)
        return name

    def drop_to_new_group(self, paths: list[Path]):
        """空きスペースへのドロップ: 「新規グループ」を自動で作って追加。"""
        if not paths:
            return
        name = self.store.unique_name()
        self.store.ensure(name)
        self.assign(paths, name)
        self.statusBar().showMessage(f"グループ「{name}」を自動作成して {len(paths)} 枚を追加しました", 6000)

    def assign(self, paths: list[Path], group: str | None):
        if paths:
            self.store.set(paths, group)
            self._update_status()

    def unassign_selected(self):
        sel = self._need_selection()
        if sel:
            self.assign(sel, None)
            self.statusBar().showMessage(f"{len(sel)} 枚をグループから外しました(元のファイルは残っています)", 6000)

    def popup_assign_menu(self):
        if not self._need_selection():
            return
        m = QMenu(self)
        self._fill_assign_menu(m)
        m.exec(QCursor.pos())

    def _fill_assign_menu(self, menu: QMenu):
        for name, col in self.store.groups.items():
            pm = QPixmap(12, 12)
            pm.fill(QColor(col))
            menu.addAction(QIcon(pm), name, lambda n=name: self.assign(self.selected_paths(), n))
        if self.store.groups:
            menu.addSeparator()
        menu.addAction("＋ 新規グループに追加(名前は自動)", lambda: self.drop_to_new_group(self.selected_paths()))
        menu.addAction("＋ 名前を付けて新規グループ…", self.new_group)

    def popup_auto_menu(self):
        m = QMenu(self)
        self._fill_auto_menu(m)
        m.exec(QCursor.pos())

    def _fill_auto_menu(self, menu: QMenu):
        for label, kind in (("拡張子(形式)ごと", "ext"), ("撮影月ごと", "month"), ("撮影日ごと", "day"),
                            ("縦・横の向きごと", "orient")):
            menu.addAction(label, lambda k=kind: self.auto_group(k))

    def rename_group(self, old: str):
        new, ok = QInputDialog.getText(self, "グループ名を変更", "新しい名前:", text=old)
        new = new.strip()
        if ok and new and new != old:
            try:
                self.store.rename_group(old, new)
            except ValueError as e:
                QMessageBox.warning(self, "変更できません", str(e))

    def recolor_group(self, name: str):
        c = QColorDialog.getColor(QColor(self.store.color(name)), self, "グループの色")
        if c.isValid():
            self.store.set_color(name, c.name())

    def set_group_parent(self, name: str, parent: str | None):
        try:
            self.store.set_parent(name, parent)
        except ValueError as e:
            QMessageBox.warning(self, "変更できません", str(e))

    def clear_group(self, name: str):
        self.store.set(self.store.members(name), None)

    def close_group(self, name: str):
        """グループをすぐ閉じる(画像ファイルは残る)。「閉じたグループを戻す」で復元できる。"""
        if name not in self.store.groups:
            return
        names = [name] + self.store.descendants(name)        # 子グループもいっしょに閉じる
        self.closed_groups.append([self.store.snapshot(n) for n in names])
        for n in reversed(names):
            self.store.delete_group(n)
        self.statusBar().showMessage(f"グループ「{name}」を閉じました(画像ファイルは残っています)。"
                                     "「閉じたグループを戻す」で復元できます", 8000)
        if self.board:
            self.board.relayout()

    def close_all_groups(self):
        if not self.store.groups:
            return
        snaps = [self.store.snapshot(n) for n in list(self.store.groups)]
        self.closed_groups.append(snaps)
        for sn in snaps:
            self.store.groups.pop(sn["name"], None)
            self.store.meta.pop(sn["name"], None)
        self.store.assign.clear()
        self.store.display.clear()
        self.store._commit()
        self.statusBar().showMessage(f"{len(snaps)} 個のグループをすべて閉じました(画像ファイルは残っています)", 8000)
        if self.board:
            self.board.relayout()

    def restore_groups(self):
        if not self.closed_groups:
            return
        for sn in self.closed_groups.pop():
            self.store.restore(sn)
        if self.board:
            self.board.relayout()

    def delete_group(self, name: str):
        if QMessageBox.question(self, "グループ削除", f"「{name}」を削除しますか?(画像ファイルは消えません)"
                                ) == QMessageBox.StandardButton.Yes:
            self.store.delete_group(name)

    def auto_group(self, kind: str):
        targets = self.selected_paths() or list(self.strip.shown)
        if not targets:
            QMessageBox.information(self, "対象なし", "フォルダ一覧に画像がありません。")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        by: dict[str, list[Path]] = {}
        try:
            for p in targets:
                if kind == "ext":
                    n = p.suffix.lstrip(".").upper() or "(拡張子なし)"
                elif kind in ("month", "day"):
                    dt = get_date_taken(p) or datetime.fromtimestamp(p.stat().st_mtime)
                    n = dt.strftime("%Y-%m" if kind == "month" else "%Y-%m-%d")
                else:
                    try:
                        from PIL import Image
                        with Image.open(p) as im:
                            w, h = im.size
                            ori = im.getexif().get(0x0112, 1)
                        if ori in (5, 6, 7, 8):
                            w, h = h, w
                    except Exception:
                        w = h = 0
                    n = "横長" if w > h else "縦長" if h > w else "正方形"
                by.setdefault(n, []).append(p)
            for n, ps in sorted(by.items()):
                self.store.ensure(n)
                self.store.set(ps, n, notify=False)
            self.store.save()
            self.store.changed.emit()
        finally:
            QApplication.restoreOverrideCursor()
        self.statusBar().showMessage(f"{len(targets)} 枚を {len(by)} グループに分けました", 6000)

    def _default_folder_base(self, groups: list[str]) -> Path:
        """作成先の初期値。前回の作成先の中に画像がそろっていれば(= 一度フォルダを作った後)そこを使う。
        こうしないと、作ったフォルダを開いた状態で作り直したときにフォルダの中にフォルダができてしまう。"""
        st = self.store
        last = st.extra.get("folder_base")
        if last and Path(last).is_dir():
            lk = os.path.normcase(os.path.abspath(last))
            files = [p for g in groups for p in st.members(g)]

            def inside(p: Path) -> bool:
                try:
                    return os.path.commonpath([lk, os.path.normcase(os.path.abspath(str(p)))]) == lk
                except ValueError:
                    return False
            if files and all(inside(p.parent) for p in files):
                return Path(last)
            if self.strip.folder and inside(self.strip.folder):
                return Path(last)
        return self.strip.folder or Path.home()

    def create_folders(self, only_group: str | None = None):
        st = self.store
        names = [g for g in st.ordered()
                 if only_group is None or g == only_group or g in st.descendants(only_group)]
        counts = {g: st.count(g) for g in names}
        keep = {g for g, n in counts.items() if n}
        for g in list(keep):                               # 中身のある子の親も表に出す(親のフォルダを作るため)
            keep |= set(st.ancestors(g)) & set(names)
        counts = {g: counts[g] for g in names if g in keep}
        if not counts:
            QMessageBox.information(self, "グループがありません",
                                    "画像が入っているグループがありません。\n先にグループへ画像を追加してください。")
            return
        base = self._default_folder_base(list(counts))
        depth = {g: len(st.ancestors(g)) - 1 for g in counts}
        dlg = GroupFolderDialog(counts, base, self, depth=depth)
        if dlg.exec() != GroupFolderDialog.DialogCode.Accepted:
            return
        base, spec, move = dlg.result_spec()
        fnames = {g: _sanitize(fn) for g, fn in spec}
        done, errors, left = 0, [], set()
        made = set(st.extra.get("made_dirs", []))
        for group, fname in fnames.items():
            if not fname:
                errors.append(f"{group}: フォルダ名が空です")
                continue
            parts = [fnames[a] for a in st.ancestors(group) if fnames.get(a)]   # 子は親フォルダの中に
            dest_dir = base.joinpath(*parts)
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                errors.append(f"{group}: {e}")
                continue
            d = dest_dir
            while d != base and base in d.parents:
                made.add(str(d))
                d = d.parent
            for src in st.members(group):
                if move and os.path.normcase(str(src.parent)) == os.path.normcase(str(dest_dir)):
                    continue                                  # もう正しい場所にある
                dst = dest_dir / src.name
                i = 1
                while dst.exists():
                    dst = dest_dir / f"{src.stem}_{i}{src.suffix}"
                    i += 1
                try:
                    if move:
                        shutil.move(str(src), str(dst))
                        st.rename_file(src, dst)   # 移動後もグループ所属を保つ
                        self.labels.rename_file(src, dst)
                        self.thumbs.move(src, dst)
                        left.add(src.parent)
                    else:
                        shutil.copy2(src, dst)
                    done += 1
                except OSError as e:
                    errors.append(f"{src.name}: {e}")
        # 前に作って空になったフォルダを片付ける(このアプリが作った空のフォルダだけ)
        removed = 0
        for d in sorted(left, key=lambda p: -len(p.parts)):
            while str(d) in made and base in d.parents:
                try:
                    d.rmdir()
                except OSError:
                    break
                made.discard(str(d))
                removed += 1
                d = d.parent
        st.extra["folder_base"] = str(base)
        st.extra["made_dirs"] = sorted(m for m in made if Path(m).is_dir())
        with st.quiet():          # ファイルを動かしたので、グループだけ戻すことはしない
            st.save()
        self.labels.save()
        st.changed.emit()
        self.refresh_all(select=[])
        msg = f"{done} 枚を{'移動' if move else 'コピー'}しました。"
        if removed:
            msg += f"\n空になったフォルダ {removed} 個を片付けました。"
        if errors:
            msg += f"\n\nエラー {len(errors)} 件:\n" + "\n".join(errors[:8])
        (QMessageBox.warning if errors else QMessageBox.information)(self, "フォルダ作成", msg)

    # ================================================================ コンテキストメニュー
    # ================================================================ PDF 書き出し
    def _group_order(self, name: str) -> list[Path]:
        """グループカードの表示順(並べ替え・絞り込み後)。カードが無ければ名前順。"""
        card = self.board.cards.get(name) if self.board else None
        if card is not None and card.pane.shown:
            return list(card.pane.shown)
        from .formats import natural_key
        return sorted(self.store.members(name), key=lambda p: natural_key(p.name))

    def export_pdf(self, scope: str = "", only_group: str | None = None):
        from . import formats
        from .pdfdialog import PdfExportDialog
        sel = formats.images_only(self.selected_paths())
        folder = formats.images_only(self.strip.shown)
        ftitle = self.strip.folder.name if self.strip.folder else "フォルダ"
        groups = [(g, self.store.color(g), formats.images_only(self._group_order(g))) for g in self.store.ordered()]
        groups = [t for t in groups if t[2]]
        if not (sel or folder or groups):
            QMessageBox.information(self, "PDF に書き出し", "書き出す画像がありません。フォルダを開くか画像を選択してください。")
            return
        if only_group:
            scope = "groups"
        elif not scope:
            if len(sel) > 1:
                scope = "selection"
            elif self.tabbar.currentIndex() == TAB_GROUP and groups:
                scope = "groups"
            else:
                scope = "folder"
        if self.active is not None and self.active.kind == "card" and sel:
            stitle = getattr(self.active, "group", "") or ftitle
        else:
            stitle = sel[0].parent.name if sel else ftitle
        dlg = PdfExportDialog(self.settings, selection=sel, selection_title=stitle, folder=folder,
                              folder_title=ftitle, groups=groups, group_of=self.store.group_of, scope=scope,
                              checked_groups={only_group} if only_group else None,
                              edit_current=self.edit.edit_params(), parent=self)
        ok = dlg.exec()
        if ok and dlg.exported:
            try:
                size = f" ({dlg.exported.stat().st_size / 1048576:.1f} MB)"
            except OSError:
                size = ""
            self.statusBar().showMessage(f"PDF を書き出しました: {dlg.exported}{size}", 10000)
        elif ok and dlg.printed:
            self.statusBar().showMessage(f"{dlg.printed} ページを印刷に送りました", 8000)

    def _pane_menu(self, pane: ThumbPane, pos):
        self._set_active(pane)
        sel = pane.selected_paths()
        m = QMenu(self)
        if not sel:
            m.addAction(self.act("select_all"))
            m.exec(pos)
            return
        m.addAction("拡大ビューアで開く", self.open_viewer_selected)
        if 2 <= len(sel) <= 4:
            m.addAction(self.act("compare"))
        m.addAction(self.act("cull"))
        m.addSeparator()
        in_card = pane.kind == "card"
        gm = m.addMenu(self.act("group_add").icon(), "別のグループへ" if in_card else "グループに追加")
        self._fill_assign_menu(gm)
        if in_card:
            m.addAction(self.act("group_remove").icon(), "グループから外す(元ファイルは残る)",
                        lambda: self.unassign_selected())
        elif any(self.store.group_of(p) for p in sel):
            m.addAction(self.act("group_remove"))
        m.addSeparator()
        self._fill_label_menu(m, submenus=True)
        m.addSeparator()
        m.addAction(self.act("rename"))
        m.addAction("編集タブで編集", lambda: self.tabbar.setCurrentIndex(TAB_EDIT))
        pm = m.addMenu(self.act("edit").icon(), "保存した設定で一括編集")
        self._fill_preset_menu(pm)
        m.addAction(self.act("move"))
        m.addAction(self.act("copy"))
        m.addAction(self.act("export_pdf").icon(), "選択した画像を PDF に書き出し…", lambda: self.export_pdf("selection"))
        if not in_card:
            m.addAction(self.act("delete").icon(), "ごみ箱へ移動", self.do_delete)
        m.addSeparator()
        from .photoextras import gps_of
        if len(sel) > 1:
            m.addAction(svg_icon("external"), "撮影場所をまとめて地図で見る", lambda: self.show_photo_map(sel))
            m.addAction(svg_icon("save"), "撮影場所を KML に書き出す(Google マイマップ用)…", lambda: self.export_kml(sel))
        elif gps_of(sel[0]):
            m.addAction(svg_icon("external"), "撮影場所を地図で開く", lambda: self.open_map(sel[0]))
        m.addAction("エクスプローラーで表示", self.reveal)
        m.addAction("既定のアプリで開く", self.open_external)
        om = m.addMenu(svg_icon("launch"), "ほかのアプリで開く")
        self._fill_open_with_menu(om)
        m.addAction(self.act("copy_image"))
        m.addAction("パスをコピー", self.copy_path)
        m.exec(pos)

    # ================================================================ 並べて比べる・ふるい分け
    def compare_selected(self, paths: list[Path] | None = None):
        from . import formats
        sel = formats.images_only(paths or self.selected_paths())
        if not 2 <= len(sel) <= 4:
            QMessageBox.information(self, "並べて比べる", "比べる画像を 2〜4 枚選んでください。\n(Ctrl / Shift を押しながらクリック)")
            return
        from .sidebyside import CompareDialog
        self.compare_dialog = CompareDialog(sel, self)
        self.compare_dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.compare_dialog.destroyed.connect(lambda *_: setattr(self, "compare_dialog", None))
        self.compare_dialog.show()
        self.compare_dialog.activateWindow()

    def start_cull(self):
        from . import formats
        pane = self.active or self.strip
        files = formats.images_only(pane.shown)
        if not files:
            QMessageBox.information(self, "ふるい分け", "一覧に画像がありません。")
            return
        sel = pane.selected_paths()
        start = files.index(sel[0]) if sel and sel[0] in files else 0
        from .cull import CullDialog
        self.cull_dialog = CullDialog(self, files, start)
        self.cull_dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.cull_dialog.destroyed.connect(lambda *_: setattr(self, "cull_dialog", None))
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            self.cull_dialog.show()
        else:
            self.cull_dialog.showMaximized()
        self.cull_dialog.activateWindow()
        self.cull_dialog.raise_()

    # ================================================================ クリップボード
    def copy_image(self):
        from . import formats
        sel = self.selected_paths()
        if not formats.images_only(sel):
            return
        sel = formats.images_only(sel) + [p for p in sel if formats.is_video(p)]
        from PySide6.QtCore import QMimeData
        md = QMimeData()
        try:
            md.setImageData(load_qimage(sel[0], 8000))
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "コピーできません", f"{sel[0].name}\n{e}")
            return
        md.setUrls([QUrl.fromLocalFile(str(p)) for p in sel])     # エクスプローラーに貼るとファイルのコピー
        QApplication.clipboard().setMimeData(md)
        self.statusBar().showMessage(
            f"{sel[0].name} をクリップボードにコピーしました" + (f"(ファイルは {len(sel)} 件)" if len(sel) > 1 else ""), 4000)

    # ================================================================ 保存した設定で一括編集
    def _fill_preset_menu(self, m: QMenu):
        from .editpresets import load_all
        presets = load_all(self.settings)
        if not presets:
            a = m.addAction("(編集タブの「プリセット」で保存すると、ここに出ます)")
            a.setEnabled(False)
            return
        for name in presets:
            m.addAction(name, lambda n=name: self.run_preset(n))

    def run_preset(self, name: str, paths: list[Path] | None = None):
        from .dialogs import run_batch
        from .editpresets import describe, load_all, to_params
        from .ops import OutputParams
        d = load_all(self.settings).get(name)
        sel = paths or self.selected_paths()
        if not d or not sel:
            return None
        edit, meta, out = to_params(d)
        out = out or OutputParams()
        text = f"{len(sel)} 枚に「{name}」を実行します。\n\n{describe(d)}"
        results = run_batch(self, sel, edit, meta, out, confirm_text=text)
        if results is not None:
            self._edit_applied(results)
        return results

    # ================================================================ ほかのアプリで開く
    def open_with_apps(self) -> list[dict]:
        try:
            v = json.loads(self.settings.value("open_with_apps", "[]") or "[]")
        except (ValueError, TypeError):
            return []
        return [a for a in v if isinstance(a, dict) and a.get("path")]

    def set_open_with_apps(self, apps: list[dict]):
        self.settings.setValue("open_with_apps", json.dumps(apps, ensure_ascii=False))

    def _fill_open_with_menu(self, m: QMenu):
        apps = self.open_with_apps()
        from PySide6.QtWidgets import QFileIconProvider
        from PySide6.QtCore import QFileInfo
        prov = QFileIconProvider()
        for i, a in enumerate(apps):
            m.addAction(prov.icon(QFileInfo(a["path"])), a.get("name") or Path(a["path"]).stem,
                        lambda i=i: self.open_with(i))
        if apps:
            m.addSeparator()
        m.addAction(svg_icon("plus"), "アプリを追加…", self.add_open_with)
        if apps:
            rm = m.addMenu(svg_icon("x"), "一覧から外す")
            for i, a in enumerate(apps):
                rm.addAction(a.get("name") or Path(a["path"]).stem, lambda i=i: self.remove_open_with(i))

    def add_open_with(self, path: str | None = None, name: str | None = None):
        if path is None:
            path, _f = QFileDialog.getOpenFileName(self, "開くのに使うアプリを選ぶ", os.environ.get("ProgramFiles", ""),
                                                   "アプリ (*.exe *.bat *.cmd);;すべて (*.*)")
            if not path:
                return
        if name is None:
            from PySide6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(self, "表示名", "メニューに出す名前:", text=Path(path).stem)
            if not ok:
                return
        apps = [a for a in self.open_with_apps() if os.path.normcase(a["path"]) != os.path.normcase(path)]
        apps.append({"name": (name or Path(path).stem).strip(), "path": path})
        self.set_open_with_apps(apps)

    def remove_open_with(self, i: int):
        apps = self.open_with_apps()
        if 0 <= i < len(apps):
            apps.pop(i)
            self.set_open_with_apps(apps)

    def open_with(self, i: int, paths: list[Path] | None = None):
        apps = self.open_with_apps()
        sel = paths or self.selected_paths()
        if not (0 <= i < len(apps)) or not sel:
            return None
        exe = apps[i]["path"]
        if not Path(exe).exists():
            QMessageBox.warning(self, "アプリが見つかりません", f"{exe}\n\n「一覧から外す」で消して、追加し直してください。")
            return None
        try:
            return subprocess.Popen([exe, *[str(p) for p in sel]], cwd=str(Path(exe).parent))
        except OSError as e:
            QMessageBox.warning(self, "開けませんでした", f"{apps[i].get('name')}\n{e}")
            return None

    def reveal(self):
        sel = self.selected_paths()
        if sel and os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(str(sel[0]))])
        elif sel:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(sel[0].parent)))

    def open_external(self):
        sel = self.selected_paths()
        if sel:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(sel[0])))

    def copy_path(self):
        sel = self.selected_paths()
        if sel:
            QApplication.clipboard().setText("\n".join(str(p) for p in sel))
            self.statusBar().showMessage("パスをコピーしました", 3000)

    # ================================================================ ドラッグ&ドロップ / 終了
    def dragEnterEvent(self, e):
        from .panes import PATHS_MIME
        # アプリ内の一覧から掴んだもの(ファイルとしても渡している)は、ここで開き直さない
        if e.mimeData().hasUrls() and not e.mimeData().hasFormat(PATHS_MIME):
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = [str(Path(u.toLocalFile())) for u in e.mimeData().urls() if u.isLocalFile()]
        if urls:
            self.open_paths(urls[:1])

    def open_paths(self, paths: list[str]):
        """フォルダはタブで開き、画像はそのフォルダのタブで選ぶ(既に開いていればそのタブへ)。"""
        for s in paths:
            p = Path(s)
            if not p.exists():
                continue
            self.strip.add_tab(p if p.is_dir() else p.parent)
            if p.is_file():
                self.strip.select([p])

    def receive_paths(self, paths: list[str]):
        """2回目の起動から届いたパスを開き、ウィンドウを前に出す。"""
        self.open_paths(paths)
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        if obj is getattr(self, "prev_left", None) and ev.type() == QEvent.Type.Resize and self.b_unsimple.isVisible():
            self._place_unsimple()
        return super().eventFilter(obj, ev)

    def closeEvent(self, e):
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("strip_spec", json.dumps(self.strip.spec(), ensure_ascii=False))
        if self.strip.folder:
            self.settings.setValue("last_folder", str(self.strip.folder))
        self.thumbs.shutdown()
        super().closeEvent(e)
