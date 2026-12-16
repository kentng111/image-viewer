"""設定ダイアログ(外観・表示・ツールバー編集)。"""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPixmap, QIcon
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QRadioButton, QSlider, QSpinBox, QTabWidget, QVBoxLayout,
                               QWidget)

from .helpmark import HelpMark, help_label, with_help
from .helptexts import SETTINGS
from .theme import ACCENTS, DEFAULT_TOOLBAR, Prefs

STYLES = (("アイコンのみ", "icon"), ("テキストのみ", "text"), ("アイコン + テキスト(横)", "icon_text_side"),
          ("アイコン + テキスト(下)", "icon_text_under"))


class ToolbarEditor(QWidget):
    def __init__(self, registry: list[tuple[str, str, QIcon]], current: list[str]):
        super().__init__()
        self.registry = {i: (t, ic) for i, t, ic in registry}
        self.avail = QListWidget()
        self.cur = QListWidget()
        for w in (self.avail, self.cur):
            w.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        b_add, b_rm = QPushButton("追加"), QPushButton("外す")
        b_sep = QPushButton("区切り線を追加")
        b_up, b_dn = QPushButton("上へ"), QPushButton("下へ")
        b_def = QPushButton("初期設定に戻す")
        from .icons import themed
        for b, ic in ((b_add, "chevron-right"), (b_rm, "chevron-left"), (b_sep, "minus"), (b_up, "up"),
                      (b_dn, "down"), (b_def, "reset")):
            themed(b, ic, "text", 15)
        b_add.setLayoutDirection(Qt.LayoutDirection.RightToLeft)     # 「追加 >」の向きに
        b_add.clicked.connect(self._add)
        b_rm.clicked.connect(self._remove)
        b_sep.clicked.connect(lambda: self._insert("|"))
        b_up.clicked.connect(lambda: self._move(-1))
        b_dn.clicked.connect(lambda: self._move(1))
        b_def.clicked.connect(lambda: self.set_items(list(DEFAULT_TOOLBAR)))
        self.avail.itemDoubleClicked.connect(lambda _i: self._add())
        self.cur.itemDoubleClicked.connect(lambda _i: self._remove())
        mid = QVBoxLayout()
        for b in (b_add, b_rm, b_sep, b_up, b_dn):
            mid.addWidget(b)
        mid.addStretch(1)
        mid.addWidget(b_def)
        lay = QHBoxLayout(self)
        l1, l2 = QVBoxLayout(), QVBoxLayout()
        l1.addWidget(QLabel("使えるボタン"))
        l1.addWidget(self.avail)
        l2.addWidget(help_label("ツールバー(上から順 = 左から順)", SETTINGS["toolbar"]))
        l2.addWidget(self.cur)
        lay.addLayout(l1, 1)
        lay.addLayout(mid)
        lay.addLayout(l2, 1)
        self.set_items(current)

    def _item(self, ident: str) -> QListWidgetItem:
        if ident == "|":
            it = QListWidgetItem("──────  区切り線  ──────")
        else:
            t, ic = self.registry.get(ident, (ident, QIcon()))
            it = QListWidgetItem(ic, t)
        it.setData(Qt.ItemDataRole.UserRole, ident)
        return it

    def set_items(self, items: list[str]):
        self.cur.clear()
        for i in items:
            if i == "|" or i in self.registry:
                self.cur.addItem(self._item(i))
        self._fill_avail()

    def _fill_avail(self):
        used = {self.cur.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.cur.count())}
        self.avail.clear()
        for ident in self.registry:
            if ident not in used:
                self.avail.addItem(self._item(ident))

    def _insert(self, ident: str):
        row = self.cur.currentRow()
        self.cur.insertItem(row + 1 if row >= 0 else self.cur.count(), self._item(ident))
        self.cur.setCurrentRow(row + 1 if row >= 0 else self.cur.count() - 1)

    def _add(self):
        it = self.avail.currentItem()
        if it:
            self._insert(it.data(Qt.ItemDataRole.UserRole))
            self._fill_avail()

    def _remove(self):
        r = self.cur.currentRow()
        if r >= 0:
            self.cur.takeItem(r)
            self._fill_avail()

    def _move(self, d: int):
        r = self.cur.currentRow()
        n = r + d
        if r < 0 or not (0 <= n < self.cur.count()):
            return
        it = self.cur.takeItem(r)
        self.cur.insertItem(n, it)
        self.cur.setCurrentRow(n)

    def items(self) -> list[str]:
        return [self.cur.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.cur.count())]


class SettingsDialog(QDialog):
    applied = Signal(object)

    def __init__(self, prefs: Prefs, registry, parent=None, start_tab: int = 0):
        super().__init__(parent)
        self.setWindowTitle("設定")
        self.resize(720, 560)
        self.prefs = replace(prefs, toolbar_items=list(prefs.toolbar_items))
        self.accent = prefs.accent

        tabs = QTabWidget()
        tabs.addTab(self._tab_look(), "外観")
        tabs.addTab(self._tab_view(), "表示")
        self.tb_editor = ToolbarEditor(registry, prefs.toolbar_items)
        tabs.addTab(self.tb_editor, "ツールバー")
        self.qsettings = getattr(parent, "settings", None)
        if self.qsettings is not None:
            tabs.addTab(self._tab_windows(), "Windows 連携")
        tabs.setCurrentIndex(start_tab)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Apply
                              | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("OK")
        bb.button(QDialogButtonBox.StandardButton.Apply).setText("適用")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("キャンセル")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(lambda: self.applied.emit(self.result_prefs()))
        lay = QVBoxLayout(self)
        lay.addWidget(tabs, 1)
        lay.addWidget(bb)

    def _tab_look(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("テーマ")
        gl = QHBoxLayout(g)
        self.r_theme = {}
        for t, v in (("システムに合わせる", "system"), ("ライト", "light"), ("ダーク", "dark")):
            r = QRadioButton(t)
            r.setChecked(self.prefs.theme == v)
            self.r_theme[v] = r
            gl.addWidget(r)
        gl.addWidget(HelpMark(SETTINGS["theme"]))
        gl.addStretch(1)
        lay.addWidget(g)

        g2 = QGroupBox("アクセントカラー")
        gl2 = QHBoxLayout(g2)
        self.swatches = []
        for name, col in ACCENTS.items():
            b = QPushButton()
            b.setFixedSize(34, 34)
            b.setToolTip(name)
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, c=col: self._set_accent(c))
            self.swatches.append((b, col))
            gl2.addWidget(b)
        bc = QPushButton("その他…")
        bc.clicked.connect(self._custom_accent)
        gl2.addWidget(bc)
        gl2.addWidget(HelpMark(SETTINGS["accent"]))
        gl2.addStretch(1)
        lay.addWidget(g2)
        self._paint_swatches()

        g3 = QGroupBox("文字")
        f3 = QFormLayout(g3)
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 16)
        self.font_size.setValue(self.prefs.font_size)
        self.font_size.setSuffix(" pt")
        f3.addRow(help_label("UI の文字サイズ", SETTINGS["font_size"]), self.font_size)
        lay.addWidget(g3)
        lay.addStretch(1)
        return w

    def _paint_swatches(self):
        for b, col in self.swatches:
            on = col.lower() == self.accent.lower()
            b.setChecked(on)
            b.setStyleSheet(f"QPushButton {{ background:{col}; border:{'3px solid white' if on else '1px solid #00000040'};"
                            f" border-radius:17px; padding:0; }}")

    def _set_accent(self, c: str):
        self.accent = c
        self._paint_swatches()

    def _custom_accent(self):
        c = QColorDialog.getColor(QColor(self.accent), self, "アクセントカラー")
        if c.isValid():
            self._set_accent(c.name())

    def _tab_view(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("ツールバー")
        f = QFormLayout(g)
        self.tb_style = QComboBox()
        for t, v in STYLES:
            self.tb_style.addItem(t, v)
        self.tb_style.setCurrentIndex(max(0, self.tb_style.findData(self.prefs.toolbar_style)))
        self.icon_size = QSpinBox()
        self.icon_size.setRange(14, 48)
        self.icon_size.setValue(self.prefs.icon_size)
        self.icon_size.setSuffix(" px")
        self.tb_lock = QCheckBox("ツールバーの位置を固定する(ドラッグで動かせなくする)")
        self.tb_lock.setChecked(self.prefs.toolbar_locked)
        f.addRow("ボタンの表示", self.tb_style)
        f.addRow("アイコンの大きさ", self.icon_size)
        f.addRow("", with_help(self.tb_lock, SETTINGS["tb_lock"]))
        lay.addWidget(g)

        g2 = QGroupBox("サムネイル一覧")
        f2 = QFormLayout(g2)
        self.thumb = QSlider(Qt.Orientation.Horizontal)
        self.thumb.setRange(64, 220)
        self.thumb.setValue(self.prefs.thumb_size)
        self.lbl_thumb = QLabel(str(self.prefs.thumb_size))
        self.thumb.valueChanged.connect(lambda v: self.lbl_thumb.setText(f"{v} px"))
        r = QHBoxLayout()
        r.addWidget(self.thumb, 1)
        r.addWidget(self.lbl_thumb)
        f2.addRow(help_label("新しいパネルの大きさ", SETTINGS["thumb"]), r)
        self.show_names = QCheckBox("ファイル名を表示")
        self.show_names.setChecked(self.prefs.show_names)
        self.show_tags = QCheckBox("フォルダ一覧でグループ名タグ・色枠を表示")
        self.show_tags.setChecked(self.prefs.show_tags)
        f2.addRow("", self.show_names)
        f2.addRow("", with_help(self.show_tags, SETTINGS["show_tags"]))
        lay.addWidget(g2)

        g3 = QGroupBox("動作")
        f3 = QVBoxLayout(g3)
        self.restore = QCheckBox("起動時に前回のフォルダ(タブ)を復元する")
        self.restore.setChecked(self.prefs.restore_panes)
        self.confirm_del = QCheckBox("削除(ごみ箱へ移動)の前に確認する")
        self.confirm_del.setChecked(self.prefs.confirm_delete)
        f3.addLayout(with_help(self.restore, SETTINGS["restore"]))
        f3.addWidget(self.confirm_del)
        lay.addWidget(g3)
        lay.addStretch(1)
        return w

    # ---------------------------------------------------------------- Windows 連携
    SHELL_ROOT = None        # テストで別の登録場所に差し替える(None = 本物の Software\Classes)

    def _shell_root(self) -> str:
        from . import shell_integration as si
        return self.SHELL_ROOT or si.CLASSES

    def _tab_windows(self) -> QWidget:
        from . import single_instance
        from .icons import themed
        w = QWidget()
        lay = QVBoxLayout(w)
        g = QGroupBox("エクスプローラーの右クリック")
        gl = QVBoxLayout(g)
        note = QLabel("フォルダ・フォルダの中の空き場所・画像ファイルを右クリックしたときに「Image Viewer で開く」を出します。\n"
                      "Windows 11 では「その他のオプションを確認」(Shift+右クリック)の中に出ます。"
                      "このユーザーだけの設定で、管理者権限はいりません。")
        note.setWordWrap(True)
        note.setObjectName("muted")
        gl.addWidget(note)
        self.shell_state = QLabel()
        gl.addWidget(self.shell_state)
        row = QHBoxLayout()
        self.b_shell_reg = QPushButton("登録する")
        self.b_shell_unreg = QPushButton("解除する")
        themed(self.b_shell_reg, "plus", "text", 15)
        themed(self.b_shell_unreg, "x", "text", 15)
        self.b_shell_reg.clicked.connect(self._shell_register)
        self.b_shell_unreg.clicked.connect(self._shell_unregister)
        row.addWidget(self.b_shell_reg)
        row.addWidget(self.b_shell_unreg)
        row.addWidget(HelpMark(SETTINGS["shell"]))
        row.addStretch(1)
        gl.addLayout(row)
        lay.addWidget(g)

        g2 = QGroupBox("起動")
        gl2 = QVBoxLayout(g2)
        self.single = QCheckBox("すでに起動していれば、そのウィンドウの新しいタブで開く(二重に起動しない)")
        self.single.setChecked(single_instance.enabled(self.qsettings))
        self.single.toggled.connect(
            lambda on: self.qsettings.setValue("single_instance", "true" if on else "false"))
        gl2.addLayout(with_help(self.single, SETTINGS["single"]))
        n2 = QLabel("次に起動したときから効きます。")
        n2.setObjectName("muted")
        gl2.addWidget(n2)
        lay.addWidget(g2)
        lay.addStretch(1)
        self._shell_refresh()
        return w

    def _shell_refresh(self, msg: str = ""):
        from . import shell_integration as si
        root = self._shell_root()
        if si.is_registered(root):
            state = "登録されています。"
        elif si.is_partly_registered(root):
            state = "別の場所のアプリで登録されています(「登録する」でこのアプリに直せます)。"
        else:
            state = "登録されていません。"
        self.shell_state.setText((msg + "  " if msg else "") + "今の状態: " + state)
        self.b_shell_unreg.setEnabled(si.is_partly_registered(root))

    def _shell_register(self):
        from . import shell_integration as si
        try:
            si.register(self._shell_root())
            self._shell_refresh("登録しました。")
        except OSError as e:
            self._shell_refresh(f"登録できませんでした: {e}")

    def _shell_unregister(self):
        from . import shell_integration as si
        si.unregister(self._shell_root())
        self._shell_refresh("解除しました。")

    def result_prefs(self) -> Prefs:
        p = self.prefs
        theme = next(v for v, r in self.r_theme.items() if r.isChecked())
        return replace(p, theme=theme, accent=self.accent, font_size=self.font_size.value(),
                       toolbar_style=self.tb_style.currentData(), icon_size=self.icon_size.value(),
                       toolbar_locked=self.tb_lock.isChecked(), toolbar_items=self.tb_editor.items(),
                       thumb_size=self.thumb.value(), show_names=self.show_names.isChecked(),
                       show_tags=self.show_tags.isChecked(), restore_panes=self.restore.isChecked(),
                       confirm_delete=self.confirm_del.isChecked())

    def _ok(self):
        self.applied.emit(self.result_prefs())
        self.accept()
