"""PDF 書き出しダイアログ(設定 + ページプレビュー)。"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDoubleSpinBox, QFileDialog, QFontComboBox, QFormLayout, QFrame, QGridLayout,
                               QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QProgressDialog, QPushButton, QRadioButton,
                               QScrollArea, QSpinBox, QTabWidget, QToolButton, QVBoxLayout, QWidget)

from .helpmark import HelpMark, help_label, with_help
from .helptexts import PDF
from .icons import themed
from .ops import EditParams
from .pdfexport import (PAGE_SIZES, TOKEN_HELP, PdfOptions, Section, build_document, export_pdf, make_loader,
                        page_size_mm, print_document, render_preview, setup_printer)
from .qtutil import ScaledLabel
from .rename import _sanitize

ALIGNS = (("左", "left"), ("中央", "center"), ("右", "right"))
GRID_PRESETS = (("1 枚 (1×1)", 1, 1), ("2 枚 (1×2)", 1, 2), ("4 枚 (2×2)", 2, 2), ("6 枚 (2×3)", 2, 3),
                ("9 枚 (3×3)", 3, 3), ("12 枚 (3×4)", 3, 4), ("20 枚 (4×5)", 4, 5), ("30 枚 (5×6)", 5, 6))
# 挿入メニュー: (表示名, トークン)
TOKENS = (("ファイル名(拡張子なし)", "{name}"), ("ファイル名", "{file}"), ("通し番号", "{n}"),
          ("グループ内の番号", "{gn}"), ("グループ名", "{group}"), ("フォルダ名", "{folder}"),
          ("フォルダのパス", "{path}"), ("撮影日", "{date:%Y/%m/%d}"), ("撮影日時", "{date}"),
          ("更新日", "{mdate:%Y/%m/%d}"), ("幅×高さ", "{w}×{h}"), ("ファイルサイズ", "{size}"),
          ("カメラ機種", "{camera}"), None,
          ("文書タイトル", "{title}"), ("見出し(グループ名/フォルダ名)", "{section}"), ("ページ番号", "{page}"),
          ("総ページ数", "{pages}"), ("ページ番号 / 総ページ数", "{page} / {pages}"), ("枚数(グループ)", "{count}"),
          ("全枚数", "{total}"), ("今日の日付", "{today}"), ("今日の日付(年月日)", "{today:%Y年%m月%d日}"),
          None, ("改行(キャプションのみ)", "\\n"))
CAPTION_PRESETS = (("ファイル名", "{name}"), ("番号 + ファイル名", "{n}. {name}"), ("ファイル名 + 撮影日", "{name}\\n{date:%Y/%m/%d}"),
                   ("ファイル名 + サイズ", "{file}\\n{w}×{h}  {size}"), ("撮影日時 + カメラ", "{date}\\n{camera}"),
                   ("グループ + 番号", "{group} - {gn}"))
SETTINGS_KEY = "pdf/options"
PRESETS_KEY = "pdf/presets"
CURRENT_EDIT = "@current"
# プリセットに含めない(書き出すたびに変わる)項目
NOT_IN_PRESET = ("open_after",)


class PdfExportDialog(QDialog):
    def __init__(self, settings, *, selection: list[Path], selection_title: str, folder: list[Path],
                 folder_title: str, groups: list[tuple[str, str, list[Path]]], group_of=None,
                 scope: str = "", checked_groups: set[str] | None = None, edit_current: EditParams | None = None,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("PDF に書き出し")
        self.resize(1280, 840)
        self.settings = settings
        self.src_sel, self.src_sel_title = selection, selection_title
        self.src_folder, self.src_folder_title = folder, folder_title
        self.src_groups = groups
        self.group_of = group_of
        self.pages = []
        self.page_idx = 0
        self._img_cache: dict[str, QImage] = {}
        self._cache_sig = None
        self.edit_current = edit_current
        self._last_edit: QLineEdit | None = None
        self.exported: Path | None = None
        self.printed = 0
        try:
            o = PdfOptions.from_dict(json.loads(settings.value(SETTINGS_KEY, "") or "{}"))
        except (ValueError, TypeError):
            o = PdfOptions()

        tabs = QTabWidget()
        tabs.addTab(self._scroll(self._page_scope(o, scope, checked_groups)), "範囲・用紙")
        tabs.addTab(self._scroll(self._page_layout(o)), "レイアウト")
        tabs.addTab(self._scroll(self._page_text(o)), "見出し・キャプション")
        tabs.addTab(self._scroll(self._page_hf(o)), "ヘッダー・フッター")
        tabs.addTab(self._scroll(self._page_front(o)), "表紙・目次")
        tabs.addTab(self._scroll(self._page_image(o)), "画像・透かし")
        tabs.addTab(self._scroll(self._page_print(o)), "製本・印刷")
        tabs.setUsesScrollButtons(True)
        tabs.setMinimumWidth(500)
        self.tabs = tabs

        # ---- 設定のプリセット
        self.preset_box = QComboBox()
        self.preset_box.setToolTip("保存した設定を呼び出します(書き出す範囲は変わりません)")
        b_psave = QPushButton("保存…")
        b_psave.setToolTip("今の設定に名前を付けて保存")
        b_pdel = QPushButton("削除")
        b_psave.clicked.connect(self._save_preset)
        b_pdel.clicked.connect(self._delete_preset)
        self.preset_box.activated.connect(lambda _i: self._apply_preset())
        prow = QHBoxLayout()
        prow.addWidget(QLabel("設定のプリセット"))
        prow.addWidget(self.preset_box, 1)
        prow.addWidget(b_psave)
        prow.addWidget(b_pdel)
        left = QVBoxLayout()
        left.addLayout(prow)
        left.addWidget(tabs, 1)
        self._reload_presets()

        # ---- プレビュー
        self.preview = ScaledLabel()
        self.preview.setObjectName("previewBox")
        self.preview.setMinimumSize(320, 320)
        self.b_prev = QToolButton()
        self.b_next = QToolButton()
        themed(self.b_prev, "chevron-left", "text", 16)
        themed(self.b_next, "chevron-right", "text", 16)
        self.b_prev.setToolTip("前のページ (ホイール上)")
        self.b_next.setToolTip("次のページ (ホイール下)")
        self.b_prev.clicked.connect(lambda: self._goto(self.page_idx - 1))
        self.b_next.clicked.connect(lambda: self._goto(self.page_idx + 1))
        self.page_lbl = QLabel()
        self.page_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nav = QHBoxLayout()
        nav.addStretch(1)
        nav.addWidget(self.b_prev)
        nav.addWidget(self.page_lbl)
        nav.addWidget(self.b_next)
        nav.addStretch(1)
        right = QVBoxLayout()
        right.addWidget(self.preview, 1)
        right.addLayout(nav)

        body = QHBoxLayout()
        body.addLayout(left, 0)
        body.addLayout(right, 1)

        self.b_export = QPushButton("PDF を書き出す…")
        self.b_export.setDefault(True)
        self.b_export.clicked.connect(self.do_export)
        self.b_print = QPushButton("印刷…")
        self.b_print.setToolTip("PDF を作らずにプリンターへ直接印刷します")
        self.b_print.clicked.connect(self.do_print)
        b_reset = QPushButton("設定を初期値に戻す")
        b_reset.clicked.connect(self.reset_options)
        b_close = QPushButton("閉じる")
        b_close.clicked.connect(self.reject)
        for b, ic in ((self.b_print, "printer"), (b_reset, "reset")):     # 青い「書き出す」は文字だけ(灰色が見えにくい)
            themed(b, ic, "text", 15)
        bottom = QHBoxLayout()
        bottom.addWidget(b_reset)
        bottom.addStretch(1)
        bottom.addWidget(b_close)
        bottom.addWidget(self.b_print)
        bottom.addWidget(self.b_export)

        lay = QVBoxLayout(self)
        lay.addLayout(body, 1)
        lay.addLayout(bottom)

        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self.refresh)
        self._connect_all()
        QApplication.instance().focusChanged.connect(self._focus_changed)
        self.refresh()

    # ================================================================ UI 部品
    @staticmethod
    def _scroll(w: QWidget) -> QScrollArea:
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.Shape.NoFrame)
        sa.setWidget(w)
        return sa

    @staticmethod
    def _spin(v, lo, hi, step=1.0, dec=0, suffix=""):
        s = QDoubleSpinBox() if dec else QSpinBox()
        if dec:
            s.setDecimals(dec)
            s.setSingleStep(step)
        s.setRange(lo, hi)
        s.setValue(v)
        if suffix:
            s.setSuffix(suffix)
        return s

    @staticmethod
    def _combo(items, value):
        c = QComboBox()
        for t, v in items:
            c.addItem(t, v)
        i = c.findData(value)
        c.setCurrentIndex(max(0, i))
        return c

    def _edit(self, text: str, placeholder: str = "") -> QLineEdit:
        e = QLineEdit(text)
        e.setPlaceholderText(placeholder)
        e.setToolTip(TOKEN_HELP)
        e.setProperty("tokenEdit", True)
        return e

    def _insert_button(self) -> QToolButton:
        b = QToolButton(text="項目を挿入")
        themed(b, "plus", "text", 14)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setToolTip("最後にクリックした入力欄のカーソル位置に項目を挿入します")
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(b)
        for t in TOKENS:
            if t is None:
                m.addSeparator()
            else:
                m.addAction(f"{t[0]}    {t[1]}", lambda tok=t[1]: self._insert_token(tok))
        b.setMenu(m)
        return b

    def _help(self) -> QLabel:
        lbl = QLabel(TOKEN_HELP)
        lbl.setObjectName("muted")
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return lbl

    # ---- タブ 1: 範囲・用紙
    def _page_scope(self, o: PdfOptions, scope: str, checked: set[str] | None) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)

        gb = QGroupBox("書き出す画像")
        gl = QVBoxLayout(gb)
        self.r_sel = QRadioButton(f"選択中の画像 ({len(self.src_sel)} 枚)")
        self.r_folder = QRadioButton(f"表示中のフォルダ: {self.src_folder_title} ({len(self.src_folder)} 枚)")
        self.r_groups = QRadioButton(f"グループ ({len(self.src_groups)} 個)")
        self.scope_grp = QButtonGroup(self)
        for i, r in enumerate((self.r_sel, self.r_folder, self.r_groups)):
            self.scope_grp.addButton(r, i)
            if r is self.r_groups:
                gl.addLayout(with_help(r, PDF["groups"]))
            else:
                gl.addWidget(r)
        self.r_sel.setEnabled(bool(self.src_sel))
        self.r_folder.setEnabled(bool(self.src_folder))
        self.r_groups.setEnabled(bool(self.src_groups))
        self.group_list = QListWidget()
        self.group_list.setMaximumHeight(170)
        self.group_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.group_list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.group_list.setToolTip("ドラッグ(または右の ↑ ↓)で書き出す順番を変えられます")
        for name, color, paths in self.src_groups:
            pm = QPixmap(12, 12)
            pm.fill(QColor(color or "#888888"))
            it = QListWidgetItem(QIcon(pm), f"{name}  ({len(paths)} 枚)")
            it.setData(Qt.ItemDataRole.UserRole, name)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            on = checked is None or name in checked
            it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
            self.group_list.addItem(it)
        gl.addWidget(self.group_list)
        row = QHBoxLayout()
        b_all = QPushButton("すべて選択")
        b_none = QPushButton("すべて解除")
        b_all.clicked.connect(lambda: self._check_all(True))
        b_none.clicked.connect(lambda: self._check_all(False))
        row.addWidget(b_all)
        row.addWidget(b_none)
        row.addStretch(1)
        from .icons import themed
        self.b_g_up = QPushButton()
        self.b_g_down = QPushButton()
        for b, ic, tip, d in ((self.b_g_up, "up", "選んだグループを前へ", -1), (self.b_g_down, "down", "選んだグループを後ろへ", 1)):
            themed(b, ic, "text", 15)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, d=d: self._move_group(d))
            row.addWidget(b)
        gl.addLayout(row)
        start = {"selection": self.r_sel, "folder": self.r_folder, "groups": self.r_groups}.get(scope)
        if not (start and start.isEnabled()):
            start = next((r for r in (self.r_sel, self.r_folder, self.r_groups) if r.isEnabled()), self.r_folder)
        start.setChecked(True)
        v.addWidget(gb)

        gb = QGroupBox("用紙")
        f = QFormLayout(gb)
        self.page_size = self._combo([(t, t) for t, _ in PAGE_SIZES], o.page_size)
        f.addRow("サイズ", self.page_size)
        orow = QHBoxLayout()
        self.r_portrait = QRadioButton("縦")
        self.r_landscape = QRadioButton("横")
        (self.r_landscape if o.landscape else self.r_portrait).setChecked(True)
        orow.addWidget(self.r_portrait)
        orow.addWidget(self.r_landscape)
        orow.addStretch(1)
        f.addRow("向き", orow)
        self.margin = self._spin(o.margin_mm, 0, 60, 1, 1, " mm")
        f.addRow(help_label("余白", PDF["margin"]), self.margin)
        v.addWidget(gb)

        gb = QGroupBox("文書")
        f = QFormLayout(gb)
        self.title = QLineEdit(o.title)
        self.title.setPlaceholderText("空欄ならグループ名 / フォルダ名")
        self.title.setToolTip("{title} に入る文字。PDF のタイトル情報にもなります")
        f.addRow(help_label("タイトル", PDF["title"]), self.title)
        self.font = QFontComboBox()
        self.font.setWritingSystem(QFontDatabase_WS_JAPANESE())
        fam = o.font or _default_font()
        self.font.setCurrentFont(QFont(fam))
        f.addRow("フォント", self.font)
        self.open_after = QCheckBox("書き出し後に PDF を開く")
        self.open_after.setChecked(o.open_after)
        f.addRow(self.open_after)
        v.addWidget(gb)
        v.addStretch(1)
        return w

    # ---- タブ 5: 表紙・目次
    def _page_front(self, o: PdfOptions) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addStretch(1)
        top.addWidget(self._insert_button())
        v.addLayout(top)

        self.cover_box = QGroupBox("表紙を付ける")
        self.cover_box.setCheckable(True)
        self.cover_box.setChecked(o.cover_on)
        f = QFormLayout(self.cover_box)
        self.cover_title = self._edit(o.cover_title, "例: {title}")
        f.addRow("タイトル", self.cover_title)
        self.cover_sub = self._edit(o.cover_sub, "例: 撮影記録 / 〇〇様")
        f.addRow("サブタイトル", self.cover_sub)
        self.cover_note = self._edit(o.cover_note, "例: {total} 枚\\n{today:%Y年%m月%d日}")
        self.cover_note.setToolTip("表紙の下部に入れる文字。\\n で改行します。\n\n" + TOKEN_HELP)
        f.addRow(help_label("下部の文字", PDF["cover_note"]), self.cover_note)
        self.cover_image = QCheckBox("最初の画像を表紙に大きく載せる")
        self.cover_image.setChecked(o.cover_image)
        f.addRow(with_help(self.cover_image, PDF["cover_image"]))
        note = QLabel("表紙にはヘッダー・フッターを付けません。")
        note.setObjectName("muted")
        f.addRow(note)
        v.addWidget(self.cover_box)

        self.toc_box = QGroupBox("目次を付ける")
        self.toc_box.setCheckable(True)
        self.toc_box.setChecked(o.toc_on)
        f = QFormLayout(self.toc_box)
        self.toc_title = QLineEdit(o.toc_title)
        f.addRow(help_label("見出し", PDF["toc"]), self.toc_title)
        self.toc_pt = self._spin(o.toc_pt, 6, 24, 0.5, 1, " pt")
        f.addRow("文字の大きさ", self.toc_pt)
        note = QLabel("グループ名・枚数・開始ページを一覧にします。項目をクリックするとそのページへ移動できます。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        f.addRow(note)
        v.addWidget(self.toc_box)

        gb = QGroupBox("しおり")
        f = QFormLayout(gb)
        self.bookmarks = QCheckBox("PDF にしおりを付ける(表紙・目次・グループごと)")
        self.bookmarks.setChecked(o.bookmarks)
        f.addRow(with_help(self.bookmarks, PDF["bookmarks"]))
        try:
            import pypdf  # noqa: F401
        except ImportError:
            self.bookmarks.setEnabled(False)
            self.bookmarks.setToolTip("pypdf が入っていないため使えません(pip install pypdf)")
        note = QLabel("ページ番号は表紙から数えます(PDF ビューアの番号と同じ)。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        v.addWidget(gb)
        v.addWidget(note)
        v.addStretch(1)
        return w

    # ---- タブ 6: 画像・透かし
    def _page_image(self, o: PdfOptions) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        gb = QGroupBox("画像")
        f = QFormLayout(gb)
        self.dpi = self._combo([("150 dpi(軽い)", 150), ("200 dpi(標準)", 200), ("300 dpi(印刷向け)", 300),
                                ("600 dpi(高画質・重い)", 600)], o.dpi)
        self.dpi.setToolTip("画像を埋め込む解像度。元画像より大きくはしません。\n高いほど細部まで残りますがファイルが大きくなります")
        f.addRow(help_label("解像度", PDF["dpi"]), self.dpi)
        self.gray = QCheckBox("画像をグレースケール(白黒)にする")
        self.gray.setChecked(o.gray)
        f.addRow(self.gray)
        self.edit_box = QComboBox()
        self.edit_box.addItem("反映しない", "")
        cur = self.edit_current
        label = "編集タブの今の設定" + ("" if cur and not cur.is_identity() else "(変更なし)")
        self.edit_box.addItem(label, CURRENT_EDIT)
        for n in _edit_presets(self.settings):
            self.edit_box.addItem(f"編集プリセット: {n}", n)
        i = self.edit_box.findData(o.edit)
        self.edit_box.setCurrentIndex(max(0, i))
        self.edit_box.setToolTip("明るさ・色・回転などの編集を PDF の画像にだけ反映します(元のファイルは変更しません)")
        f.addRow(help_label("編集の反映", PDF["edit"]), self.edit_box)
        v.addWidget(gb)

        self.compare_box = QGroupBox("編集前と編集後を並べる(比較)")
        self.compare_box.setCheckable(True)
        self.compare_box.setChecked(o.compare)
        f = QFormLayout(self.compare_box)
        self.compare_before = QLineEdit(o.compare_before)
        self.compare_before.setPlaceholderText("(ラベルなし)")
        f.addRow(help_label("前のラベル", PDF["compare"]), self.compare_before)
        self.compare_after = QLineEdit(o.compare_after)
        self.compare_after.setPlaceholderText("(ラベルなし)")
        f.addRow("後のラベル", self.compare_after)
        note = QLabel("1 枚の枠を 2 つに分けて並べます(横長の枠は左右、縦長の枠は上下)。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        f.addRow(note)
        self.compare_note = QLabel("※「編集の反映」で編集を選ぶと比較できます。")
        self.compare_note.setWordWrap(True)
        self.compare_note.setStyleSheet("color: #d4a72c;")
        self.compare_note.hide()
        f.addRow(self.compare_note)
        v.addWidget(self.compare_box)

        gb = QGroupBox("透かし")
        f = QFormLayout(gb)
        self.wm_text = self._edit(o.wm_text, "例: 社外秘 / DRAFT / © 2026 …(空欄なら透かしなし)")
        f.addRow(help_label("文字", PDF["wm_text"]), self.wm_text)
        self.wm_pt = self._spin(o.wm_pt, 8, 300, 2, 1, " pt")
        f.addRow("大きさ", self.wm_pt)
        self.wm_opacity = self._spin(o.wm_opacity, 1, 100, suffix=" %")
        f.addRow(help_label("濃さ", PDF["wm_opacity"]), self.wm_opacity)
        self.wm_angle = self._spin(o.wm_angle, -90, 90, suffix=" °")
        f.addRow("角度", self.wm_angle)
        self.wm_color_btn = QPushButton()
        self.wm_color_btn.clicked.connect(self._pick_wm_color)
        self._set_wm_color(o.wm_color)
        f.addRow("色", self.wm_color_btn)
        self.wm_tile = QCheckBox("ページ全体に敷き詰める")
        self.wm_tile.setChecked(o.wm_tile)
        f.addRow(with_help(self.wm_tile, PDF["wm_tile"]))
        self.wm_cover = QCheckBox("表紙・目次にも入れる")
        self.wm_cover.setChecked(o.wm_cover)
        f.addRow(self.wm_cover)
        v.addWidget(gb)
        v.addStretch(1)
        return w

    # ---- タブ 7: 製本・印刷
    def _page_print(self, o: PdfOptions) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        gb = QGroupBox("製本")
        f = QFormLayout(gb)
        self.gutter = self._spin(o.gutter_mm, 0, 50, 1, 1, " mm")
        self.gutter.setToolTip("とじる側に足す余白。片面なら左側、両面なら奇数ページは左・偶数ページは右")
        f.addRow(help_label("とじしろ", PDF["gutter"]), self.gutter)
        self.duplex = QCheckBox("両面印刷(見開き)にする")
        self.duplex.setChecked(o.duplex)
        self.duplex.setToolTip("偶数ページ(左ページ)はとじしろを右側にし、ヘッダー・フッターの左右を入れ替えて外側にそろえます")
        f.addRow(with_help(self.duplex, PDF["duplex"]))
        self.odd_start = QCheckBox("目次・各グループを奇数ページ(右ページ)から始める(必要なら白紙を入れる)")
        self.odd_start.setChecked(o.odd_start)
        f.addRow(with_help(self.odd_start, PDF["odd_start"]))
        note = QLabel("左とじ(横書き)を想定しています。1 ページ目は右ページです。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        f.addRow(note)
        v.addWidget(gb)

        gb = QGroupBox("印刷所向け")
        f = QFormLayout(gb)
        self.crop_marks = QCheckBox("トンボを付ける(PDF のみ)")
        self.crop_marks.setChecked(o.crop_marks)
        self.crop_marks.setToolTip("用紙の外側に 15 mm ずつ足して、角トンボ(仕上がり線+塗り足し 3 mm)と"
                                   "センタートンボを描きます。プリンターへの直接印刷では付けません")
        f.addRow(with_help(self.crop_marks, PDF["crop_marks"]))
        v.addWidget(gb)

        gb = QGroupBox("プリンターへ直接印刷")
        f = QFormLayout(gb)
        note = QLabel("下の「印刷…」ボタンから、PDF を作らずにプリンターへ印刷できます。用紙・向き・両面は"
                      "この画面の設定が初期値になり、印刷ダイアログでページ範囲や部数も指定できます。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        f.addRow(note)
        v.addWidget(gb)
        v.addStretch(1)
        return w

    def _set_wm_color(self, c: str):
        self._wm_color = QColor(c or "#808080").name()
        pm = QPixmap(14, 14)
        pm.fill(QColor(self._wm_color))
        self.wm_color_btn.setIcon(QIcon(pm))
        self.wm_color_btn.setText(self._wm_color)

    def _pick_wm_color(self):
        c = QColorDialog.getColor(QColor(self._wm_color), self, "透かしの色")
        if c.isValid():
            self._set_wm_color(c.name())
            self._timer.start()

    # ---- タブ 2: レイアウト
    def _page_layout(self, o: PdfOptions) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        gb = QGroupBox("1 ページの配置")
        f = QFormLayout(gb)
        self.grid_preset = QComboBox()
        self.grid_preset.addItem("よく使う配置を選ぶ…", None)
        for t, c, r in GRID_PRESETS:
            self.grid_preset.addItem(t, (c, r))
        f.addRow(self.grid_preset)
        gr = QHBoxLayout()
        self.cols = self._spin(o.cols, 1, 12)
        self.rows = self._spin(o.rows, 1, 12)
        gr.addWidget(QLabel("横"))
        gr.addWidget(self.cols)
        gr.addWidget(QLabel("× 縦"))
        gr.addWidget(self.rows)
        self.per_page = QLabel()
        self.per_page.setObjectName("muted")
        gr.addWidget(self.per_page)
        gr.addStretch(1)
        f.addRow(help_label("列 × 行", PDF["grid"]), gr)
        self.gap = self._spin(o.gap_mm, 0, 50, 0.5, 1, " mm")
        f.addRow("画像の間隔", self.gap)
        self.fit = self._combo([("全体を収める(余白あり)", "fit"), ("枠いっぱいに切り抜く", "fill")], o.fit)
        f.addRow(help_label("画像の収め方", PDF["fit"]), self.fit)
        self.auto_rotate = QCheckBox("枠と向きが違う画像を 90° 回して大きく載せる")
        self.auto_rotate.setChecked(o.auto_rotate)
        f.addRow(with_help(self.auto_rotate, PDF["auto_rotate"]))
        self.border = QCheckBox("画像に細い枠線を付ける")
        self.border.setChecked(o.border)
        f.addRow(self.border)
        v.addWidget(gb)

        gb = QGroupBox("複数のグループ・複数ページ")
        f = QFormLayout(gb)
        self.group_break = QCheckBox("グループごとに改ページする(見出しを付けられます)")
        self.group_break.setChecked(o.group_break)
        f.addRow(with_help(self.group_break, PDF["group_break"]))
        note = QLabel("オフにすると、グループをまたいで詰めて配置します(見出しは付きません。"
                      "キャプションやヘッダーの {group} は使えます)。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        f.addRow(note)
        v.addWidget(gb)
        v.addStretch(1)
        return w

    # ---- タブ 3: 見出し・キャプション
    def _page_text(self, o: PdfOptions) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addStretch(1)
        top.addWidget(self._insert_button())
        v.addLayout(top)

        self.heading_box = QGroupBox("見出し(グループ名・フォルダなど)")
        self.heading_box.setCheckable(True)
        self.heading_box.setChecked(o.heading_on)
        f = QFormLayout(self.heading_box)
        self.heading = self._edit(o.heading, "例: {section}")
        f.addRow(help_label("1 行目(太字)", PDF["heading"]), self.heading)
        self.heading_sub = self._edit(o.heading_sub, "例: {count} 枚  {path}")
        f.addRow("2 行目", self.heading_sub)
        self.heading_align = self._combo(ALIGNS, o.heading_align)
        f.addRow("配置", self.heading_align)
        self.heading_pt = self._spin(o.heading_pt, 6, 48, 1, 1, " pt")
        f.addRow("文字の大きさ", self.heading_pt)
        self.heading_every = QCheckBox("グループの 2 ページ目以降にも表示する")
        self.heading_every.setChecked(o.heading_every_page)
        f.addRow(with_help(self.heading_every, PDF["heading_every"]))
        self.heading_color = QCheckBox("グループの色の帯を付ける")
        self.heading_color.setChecked(o.heading_color)
        f.addRow(self.heading_color)
        v.addWidget(self.heading_box)

        self.caption_box = QGroupBox("画像ごとのキャプション")
        self.caption_box.setCheckable(True)
        self.caption_box.setChecked(o.caption_on)
        f = QFormLayout(self.caption_box)
        self.caption = self._edit(o.caption, "例: {name}")
        f.addRow(help_label("内容", PDF["caption"]), self.caption)
        self.caption_preset = QComboBox()
        self.caption_preset.addItem("例から選ぶ…", None)
        for t, s in CAPTION_PRESETS:
            self.caption_preset.addItem(f"{t}    {s}", s)
        f.addRow("", self.caption_preset)
        self.caption_pos = self._combo((("画像の下", "below"), ("画像の上", "above")), o.caption_pos)
        f.addRow("位置", self.caption_pos)
        self.caption_align = self._combo(ALIGNS, o.caption_align)
        f.addRow("配置", self.caption_align)
        self.caption_pt = self._spin(o.caption_pt, 4, 36, 0.5, 1, " pt")
        f.addRow("文字の大きさ", self.caption_pt)
        v.addWidget(self.caption_box)
        v.addWidget(self._help())
        v.addStretch(1)
        return w

    # ---- タブ 4: ヘッダー・フッター
    def _page_hf(self, o: PdfOptions) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(help_label("ヘッダー・フッターの使い方", PDF["hf"]))
        top.addStretch(1)
        top.addWidget(self._insert_button())
        v.addLayout(top)
        self.hf: dict[str, QLineEdit] = {}
        for title, prefix in (("ヘッダー(各ページの上)", "header"), ("フッター(各ページの下)", "footer")):
            gb = QGroupBox(title)
            g = QGridLayout(gb)
            for col, (lbl, suf) in enumerate((("左", "l"), ("中央", "c"), ("右", "r"))):
                e = self._edit(getattr(o, f"{prefix}_{suf}"), "(なし)")
                self.hf[f"{prefix}_{suf}"] = e
                g.addWidget(QLabel(lbl), 0, col)
                g.addWidget(e, 1, col)
            v.addWidget(gb)
        gb = QGroupBox("共通")
        f = QFormLayout(gb)
        self.hf_pt = self._spin(o.hf_pt, 4, 24, 0.5, 1, " pt")
        f.addRow("文字の大きさ", self.hf_pt)
        self.hf_line = QCheckBox("本文との間に区切り線を引く")
        self.hf_line.setChecked(o.hf_line)
        f.addRow(self.hf_line)
        v.addWidget(gb)
        v.addWidget(self._help())
        v.addStretch(1)
        return w

    # ================================================================ 設定の読み書き
    # ================================================================ 設定の読み書き
    def _bindings(self) -> dict:
        """PdfOptions の項目名 -> 入力部品。"""
        b = {
            "page_size": self.page_size, "margin_mm": self.margin, "cols": self.cols, "rows": self.rows,
            "gap_mm": self.gap, "fit": self.fit, "auto_rotate": self.auto_rotate, "border": self.border,
            "group_break": self.group_break, "heading_on": self.heading_box, "heading": self.heading,
            "heading_sub": self.heading_sub, "heading_align": self.heading_align, "heading_pt": self.heading_pt,
            "heading_every_page": self.heading_every, "heading_color": self.heading_color,
            "caption_on": self.caption_box, "caption": self.caption, "caption_pos": self.caption_pos,
            "caption_align": self.caption_align, "caption_pt": self.caption_pt, "hf_pt": self.hf_pt,
            "hf_line": self.hf_line, "title": self.title, "dpi": self.dpi, "open_after": self.open_after,
            "cover_on": self.cover_box, "cover_title": self.cover_title, "cover_sub": self.cover_sub,
            "cover_note": self.cover_note, "cover_image": self.cover_image, "toc_on": self.toc_box,
            "toc_title": self.toc_title, "toc_pt": self.toc_pt, "bookmarks": self.bookmarks, "gray": self.gray,
            "edit": self.edit_box, "wm_text": self.wm_text, "wm_pt": self.wm_pt, "wm_opacity": self.wm_opacity,
            "wm_angle": self.wm_angle, "wm_tile": self.wm_tile, "wm_cover": self.wm_cover,
            "duplex": self.duplex, "gutter_mm": self.gutter, "odd_start": self.odd_start,
            "crop_marks": self.crop_marks, "compare": self.compare_box, "compare_before": self.compare_before,
            "compare_after": self.compare_after,
        }
        b.update(self.hf)
        return b

    def options(self) -> PdfOptions:
        o = PdfOptions()
        for k, w in self._bindings().items():
            if isinstance(w, QComboBox):
                v = w.currentData()
            elif isinstance(w, (QCheckBox, QGroupBox)):
                v = w.isChecked()
            elif isinstance(w, QLineEdit):
                v = w.text()
            else:
                v = w.value()
            setattr(o, k, type(getattr(o, k))(v) if v is not None else getattr(o, k))
        o.title = o.title.strip()
        o.landscape = self.r_landscape.isChecked()
        o.font = self.font.currentFont().family()
        o.wm_color = self._wm_color
        return o

    def set_options(self, o: PdfOptions, *, keep_open_after: bool = False):
        for k, w in self._bindings().items():
            if keep_open_after and k == "open_after":
                continue
            v = getattr(o, k)
            if isinstance(w, QComboBox):
                w.setCurrentIndex(max(0, w.findData(v)))
            elif isinstance(w, (QCheckBox, QGroupBox)):
                w.setChecked(bool(v))
            elif isinstance(w, QLineEdit):
                w.setText(v)
            else:
                w.setValue(v)
        (self.r_landscape if o.landscape else self.r_portrait).setChecked(True)
        self.font.setCurrentFont(QFont(o.font or _default_font()))
        self._set_wm_color(o.wm_color)
        self._timer.start()

    def save_options(self):
        self.settings.setValue(SETTINGS_KEY, json.dumps(self.options().to_dict(), ensure_ascii=False))

    def reset_options(self):
        if QMessageBox.question(self, "初期値に戻す", "PDF の設定をすべて初期値に戻しますか？") \
                != QMessageBox.StandardButton.Yes:
            return
        self.set_options(PdfOptions())

    # ---- プリセット
    def _presets(self) -> dict:
        try:
            d = json.loads(self.settings.value(PRESETS_KEY, "") or "{}")
            return d if isinstance(d, dict) else {}
        except (ValueError, TypeError):
            return {}

    def _reload_presets(self, select: str | None = None):
        self.preset_box.blockSignals(True)
        self.preset_box.clear()
        self.preset_box.addItem("プリセットを選択…", None)
        for n in self._presets():
            self.preset_box.addItem(n, n)
        if select:
            self.preset_box.setCurrentIndex(max(0, self.preset_box.findData(select)))
        self.preset_box.blockSignals(False)

    def _save_preset(self):
        cur = self.preset_box.currentData() or ""
        name, ok = QInputDialog.getText(self, "設定を保存", "プリセット名(例: 納品用 / 確認用):", text=cur)
        name = name.strip()
        if not ok or not name:
            return
        d = self._presets()
        if name in d and name != cur and QMessageBox.question(
                self, "設定を保存", f"「{name}」を上書きしますか？") != QMessageBox.StandardButton.Yes:
            return
        od = self.options().to_dict()
        for k in NOT_IN_PRESET:
            od.pop(k, None)
        d[name] = od
        self.settings.setValue(PRESETS_KEY, json.dumps(d, ensure_ascii=False))
        self._reload_presets(name)

    def _delete_preset(self):
        name = self.preset_box.currentData()
        if not name:
            return
        if QMessageBox.question(self, "プリセットを削除", f"「{name}」を削除しますか？") \
                != QMessageBox.StandardButton.Yes:
            return
        d = self._presets()
        d.pop(name, None)
        self.settings.setValue(PRESETS_KEY, json.dumps(d, ensure_ascii=False))
        self._reload_presets()

    def _apply_preset(self):
        name = self.preset_box.currentData()
        d = self._presets().get(name) if name else None
        if d:
            self.set_options(PdfOptions.from_dict(d), keep_open_after=True)

    # ---- 編集の反映
    def edit_params(self, o: PdfOptions) -> EditParams | None:
        if not o.edit:
            return None
        if o.edit == CURRENT_EDIT:
            return self.edit_current
        d = _edit_presets(self.settings).get(o.edit)
        if not isinstance(d, dict):
            return None
        return EditParams(**{k: v for k, v in d.items() if k in EditParams.__dataclass_fields__})

    # ================================================================ 動作
    def _connect_all(self):
        sched = lambda *_: self._timer.start()  # noqa: E731
        for w in self.findChildren(QLineEdit):
            w.textChanged.connect(sched)
        for w in self.findChildren(QComboBox):
            w.currentIndexChanged.connect(sched)
        for w in self.findChildren(QSpinBox) + self.findChildren(QDoubleSpinBox):
            w.valueChanged.connect(sched)
        for w in self.findChildren(QCheckBox) + self.findChildren(QRadioButton):
            w.toggled.connect(sched)
        for w in (self.heading_box, self.caption_box, self.cover_box, self.toc_box, self.compare_box):
            w.toggled.connect(sched)
        self.group_list.itemChanged.connect(sched)
        self.group_list.model().rowsMoved.connect(lambda *_: sched())
        self._schedule_preview = sched
        self.group_list.itemChanged.connect(lambda *_: self.r_groups.setChecked(True))
        self.grid_preset.activated.connect(self._grid_preset)
        self.caption_preset.activated.connect(self._caption_preset)
        self.group_break.toggled.connect(lambda on: self.heading_box.setEnabled(on))
        self.heading_box.setEnabled(self.group_break.isChecked())
        self.duplex.toggled.connect(self.odd_start.setEnabled)
        self.odd_start.setEnabled(self.duplex.isChecked())

    def _grid_preset(self, i: int):
        d = self.grid_preset.itemData(i)
        if d:
            self.cols.setValue(d[0])
            self.rows.setValue(d[1])
        self.grid_preset.setCurrentIndex(0)

    def _caption_preset(self, i: int):
        s = self.caption_preset.itemData(i)
        if s:
            self.caption.setText(s)
            self.caption_box.setChecked(True)
        self.caption_preset.setCurrentIndex(0)

    def _move_group(self, d: int):
        L = self.group_list
        r = L.currentRow()
        if r < 0 or not (0 <= r + d < L.count()):
            return
        it = L.takeItem(r)
        L.insertItem(r + d, it)
        L.setCurrentRow(r + d)
        self.r_groups.setChecked(True)
        self._schedule_preview() if hasattr(self, "_schedule_preview") else None

    def _check_all(self, on: bool):
        st = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        for i in range(self.group_list.count()):
            self.group_list.item(i).setCheckState(st)

    def _focus_changed(self, _old, new):
        if isinstance(new, QLineEdit) and new.property("tokenEdit") and self.isAncestorOf(new):
            self._last_edit = new

    def _insert_token(self, tok: str):
        e = self._last_edit or self.caption
        e.insert(tok)
        e.setFocus()

    def sections(self) -> list[Section]:
        if self.r_sel.isChecked():
            return [Section(self.src_sel_title, list(self.src_sel), group_of=self.group_of)]
        if self.r_folder.isChecked():
            return [Section(self.src_folder_title, list(self.src_folder), group_of=self.group_of)]
        src = {n: (c, p) for n, c, p in self.src_groups}
        out = []
        for i in range(self.group_list.count()):          # 一覧に並んでいる順(ドラッグで変えられる)
            it = self.group_list.item(i)
            n = it.data(Qt.ItemDataRole.UserRole)
            if it.checkState() == Qt.CheckState.Checked and n in src:
                c, p = src[n]
                out.append(Section(n, list(p), group=n, color=c))
        return out

    def loaders(self, o: PdfOptions):
        """(画像の読み込み関数, 比較用「編集前」の読み込み関数 or None)。"""
        edit = self.edit_params(o)
        loader = make_loader(edit, o.gray)
        base = make_loader(None, o.gray) if (o.compare and edit is not None and not edit.is_identity()) else None
        return loader, base

    def _cached(self, tag: str, fn):
        """プレビュー用: 一度読んだ画像を使い回す(縮小は描画時に行う)。"""
        def load(path: Path, max_px: int):
            key = (tag, str(path))
            img = self._img_cache.get(key)
            if img is None or max(img.width(), img.height()) < min(max_px, 900) * 0.9:
                if len(self._img_cache) > 400:
                    self._img_cache.clear()
                img = fn(path, min(max(max_px, 240), 900))
                self._img_cache[key] = img
            return img
        return load

    def _preview_loaders(self, o: PdfOptions):
        sig = (repr(self.edit_params(o)), o.gray)
        if sig != self._cache_sig:                 # 編集・白黒が変わったら読み直す
            self._img_cache.clear()
            self._cache_sig = sig
        loader, base = self.loaders(o)
        return self._cached("e", loader), (self._cached("b", base) if base else None)

    def refresh(self):
        o = self.options()
        self.per_page.setText(f"= {o.cols * o.rows} 枚 / ページ")
        edit = self.edit_params(o)
        has_edit = edit is not None and not edit.is_identity()
        self.compare_note.setVisible(o.compare and not has_edit)
        secs = self.sections()
        self.pages = build_document(secs, o)
        self.total = sum(len(s.paths) for s in secs)
        n = len(self.pages)
        self.b_export.setEnabled(n > 0)
        self.b_print.setEnabled(n > 0)
        self.page_idx = max(0, min(self.page_idx, n - 1))
        self.b_prev.setEnabled(self.page_idx > 0)
        self.b_next.setEnabled(self.page_idx < n - 1)
        if not n:
            self.page_lbl.setText("書き出す画像がありません")
            self.preview.set_image(None)
            return
        pg = self.pages[self.page_idx]
        kind = {"cover": "  表紙", "toc": "  目次", "blank": "  白紙"}.get(pg.kind, "")
        side = ("  (右ページ)" if pg.number % 2 else "  (左ページ)") if o.duplex else ""
        self.page_lbl.setText(f"{self.page_idx + 1} / {n} ページ{kind}{side}    (画像 {self.total} 枚)")
        _pw, ph = page_size_mm(o)
        if o.crop_marks:
            ph += 30
        ratio = self.preview.devicePixelRatioF() if hasattr(self.preview, "devicePixelRatioF") else 1.0
        dpi = max(30.0, min(160.0, self.preview.height() * ratio / ph * 25.4))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            loader, base = self._preview_loaders(o)
            img = render_preview(pg, n, o, self.total, dpi, loader, base)
        finally:
            QApplication.restoreOverrideCursor()
        self.preview.set_image(img)

    def _goto(self, i: int):
        self.page_idx = i
        self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        # テーマの余白を含めた実際の幅で、タブが全部見えるようにする
        self.tabs.setMinimumWidth(max(500, self.tabs.tabBar().sizeHint().width() + 12))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "_timer"):
            self._timer.start()

    def wheelEvent(self, e):
        if self.preview.underMouse():
            self._goto(self.page_idx + (1 if e.angleDelta().y() < 0 else -1))
            return
        super().wheelEvent(e)

    def _run_with_progress(self, title: str, verb: str, fn) -> int | None:
        """進捗ダイアログを出して fn(progress) を実行する。失敗したら None。"""
        prog = QProgressDialog(f"{verb}しています…", "キャンセル", 0, 100, self)
        prog.setWindowTitle(title)
        prog.setWindowModality(Qt.WindowModality.WindowModal)
        prog.setMinimumDuration(300)

        def progress(i, n):
            prog.setMaximum(n)
            prog.setValue(i)
            prog.setLabelText(f"{verb}しています…  {i} / {n} ページ")
            QApplication.processEvents()
            return not prog.wasCanceled()

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return fn(progress)
        except Exception as ex:
            QApplication.restoreOverrideCursor()
            QApplication.setOverrideCursor(Qt.CursorShape.ArrowCursor)
            QMessageBox.warning(self, title, f"{verb}できませんでした。\n{ex}")
            return None
        finally:
            QApplication.restoreOverrideCursor()
            prog.close()

    def do_export(self):
        o = self.options()
        secs = self.sections()
        if not build_document(secs, o):
            return
        self.save_options()
        last = self.settings.value("pdf/last_dir", "") or str(Path.home() / "Documents")
        name = _sanitize(o.title or (secs[0].title if len(secs) == 1 else "画像一覧")) or "画像一覧"
        fn, _ = QFileDialog.getSaveFileName(self, "PDF の保存先", str(Path(last) / f"{name}.pdf"), "PDF (*.pdf)")
        if not fn:
            return
        if not fn.lower().endswith(".pdf"):
            fn += ".pdf"
        path = Path(fn)
        self.settings.setValue("pdf/last_dir", str(path.parent))
        loader, base = self.loaders(o)
        n = self._run_with_progress("PDF に書き出し", "PDF を書き出",
                                    lambda prog: export_pdf(path, secs, o, prog, loader, base))
        if not n:
            return
        self.exported = path
        if o.open_after:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        self.accept()

    def do_print(self):
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        o = self.options()
        secs = self.sections()
        pages = build_document(secs, o)
        if not pages:
            return
        self.save_options()
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        setup_printer(printer, o)
        dlg = QPrintDialog(printer, self)
        dlg.setWindowTitle("印刷")
        dlg.setMinMax(1, len(pages))
        dlg.setOption(QPrintDialog.PrintDialogOption.PrintToFile, False)
        dlg.setOption(QPrintDialog.PrintDialogOption.PrintSelection, False)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        loader, base = self.loaders(o)
        n = self._run_with_progress("印刷", "印刷",
                                    lambda prog: print_document(printer, secs, o, prog, loader, base))
        if n:
            self.printed = n
            self.accept()

    def done(self, r):
        try:
            self.save_options()
            QApplication.instance().focusChanged.disconnect(self._focus_changed)
        except (RuntimeError, TypeError):
            pass
        super().done(r)


def QFontDatabase_WS_JAPANESE():
    from PySide6.QtGui import QFontDatabase
    return QFontDatabase.WritingSystem.Japanese


def _default_font() -> str:
    from PySide6.QtGui import QFontDatabase
    fams = set(QFontDatabase.families())
    for f in ("Yu Gothic UI", "Yu Gothic", "游ゴシック", "Meiryo UI", "Meiryo", "メイリオ", "MS PGothic"):
        if f in fams:
            return f
    return QApplication.font().family()


def _edit_presets(settings) -> dict:
    """編集タブで保存したプリセット。"""
    try:
        d = json.loads(settings.value("edit_presets", "") or "{}")
        return d if isinstance(d, dict) else {}
    except (ValueError, TypeError):
        return {}
