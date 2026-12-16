"""一括リネーム / 一括編集 / グループ→フォルダ作成 ダイアログ。"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDateTime, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDateTimeEdit, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QProgressDialog,
                               QPushButton, QRadioButton, QScrollArea, QSizePolicy, QSlider,
                               QSpinBox, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget)

from .appsettings import app_settings
from .compare import CompareWidget
from .formats import open_image
from . import helptexts
from .helpmark import HelpMark, help_label, with_help
from .helptexts import META, OUT, RENAME
from .ops import EditParams, MetaParams, OutputParams, apply_edits, process_file
from .qtutil import ScaledLabel, pil_to_qimage
from .rename import (NUM_PATTERNS, NUM_STYLES, TOKEN_HELP, RenameOptions, apply_plans, build_plans,
                     format_number)


# ====================================================================== リネーム
class RenameDialog(QDialog):
    def __init__(self, files: list[Path], groups: dict[Path, str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"一括リネーム ({len(files)} 件)")
        self.resize(1240, 760)
        self.files, self.groups = files, groups
        self.renamed: list[tuple[Path, Path]] = []
        self.plans = []

        # ---- ① 接頭辞・接尾辞
        self.prefix = QLineEdit()
        self.suffix = QLineEdit()
        self.prefix.setPlaceholderText("名前の前に付ける文字")
        self.suffix.setPlaceholderText("名前の後ろに付ける文字(拡張子の前)")

        # ---- ② 置換・削除
        self.find = QLineEdit()
        self.repl = QLineEdit()
        self.find.setPlaceholderText("この文字を")
        self.repl.setPlaceholderText("これに置き換える(空欄なら削除)")
        self.regex = QCheckBox("正規表現")
        self.case_s = QCheckBox("大文字小文字を区別")
        self.case_s.setChecked(True)
        self.rm_first = self._spin(0, 0, 999)
        self.rm_last = self._spin(0, 0, 999)

        # ---- ③ ナンバリング
        self.num_on = QCheckBox("番号(連番)を付ける")
        self.num_pos = QComboBox()
        for t, v in (("名前の後ろに付ける", "suffix"), ("名前の前に付ける", "prefix"),
                     ("名前を番号に置き換える", "replace")):
            self.num_pos.addItem(t, v)
        self.num_sep = QLineEdit("_")
        self.num_sep.setFixedWidth(60)
        self.num_sep.setToolTip("名前と番号の間に入れる文字")
        self.num_style = QComboBox()
        for t, v in NUM_STYLES:
            self.num_style.addItem(t, v)
        self.num_pat = QComboBox()
        self.num_pat.setEditable(True)
        self.num_pat.addItems(NUM_PATTERNS)
        self.num_pat.setCurrentText("0##")
        self.num_pat.setToolTip("# = 桁をそろえない(1, 2, 3)\n0# = 2桁(01, 02)\n0## = 3桁(001, 002)\n0 の個数+# の個数 = 桁数")
        self.start = self._spin(1, 0, 10**9)
        self.start.setToolTip("ひらがな・アルファベットなどは 1 = あ / a, 2 = い / b … の何番目から始めるか")
        self.step = self._spin(1, 1, 10**6)
        self.rng_from = self._spin(1, 1, 10**6)
        self.rng_to = self._spin(0, 0, 10**6)
        self.rng_to.setSpecialValueText("最後")
        self.reset_grp = QCheckBox("グループごとに番号をリセット")
        self.num_sample = QLabel()
        self.num_sample.setObjectName("muted")
        self.num_sample.setWordWrap(True)
        self.num_total = QLabel(f"/ 全 {len(files)} 件")
        self.num_total.setObjectName("muted")

        # ---- ④ 詳細
        self.pattern = QLineEdit("{name}")
        self.pattern.setToolTip(TOKEN_HELP)
        self.preset = QComboBox()
        self.preset.addItem("書式の例を選ぶ…", "")
        for label, pat in (("元の名前のまま", "{name}"), ("元の名前_撮影日", "{name}_{date:%Y%m%d}"),
                           ("撮影日_連番", "{date:%Y%m%d}_{n}"), ("撮影日時", "{date:%Y%m%d_%H%M%S}"),
                           ("フォルダ名_連番", "{parent}_{n}"), ("グループ名_連番", "{group}_{n}")):
            self.preset.addItem(f"{label}   {pat}", pat)
        self.preset.activated.connect(self._pick_preset)
        self.case = QComboBox()
        for t, v in (("変更しない", "keep"), ("すべて小文字", "lower"), ("すべて大文字", "upper"),
                     ("単語の先頭を大文字", "title")):
            self.case.addItem(t, v)
        self.spaces = QComboBox()
        for t, v in (("変更しない", None), ("_ (アンダーバー)", "_"), ("- (ハイフン)", "-"), ("削除", "")):
            self.spaces.addItem(t, v)
        self.ext_case = QComboBox()
        for t, v in (("変更しない", "keep"), ("小文字 (.jpg)", "lower"), ("大文字 (.JPG)", "upper")):
            self.ext_case.addItem(t, v)

        form_box = QWidget()
        lay = QVBoxLayout(form_box)
        g1 = QGroupBox("① 接頭辞・接尾辞")
        f1 = QFormLayout(g1)
        f1.addRow("接頭辞(前)", self.prefix)
        f1.addRow("接尾辞(後)", self.suffix)

        g2 = QGroupBox("② 同じ文字の置き換え・削除")
        f2 = QFormLayout(g2)
        f2.addRow("検索", self.find)
        f2.addRow("置換後", self.repl)
        r2 = QHBoxLayout()
        r2.addWidget(self.regex)
        r2.addWidget(HelpMark(RENAME["regex"]))
        r2.addSpacing(12)
        r2.addWidget(self.case_s)
        r2.addStretch(1)
        f2.addRow("", r2)
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("先頭から"))
        r3.addWidget(self.rm_first)
        r3.addWidget(QLabel("末尾から"))
        r3.addWidget(self.rm_last)
        r3.addWidget(QLabel("文字削除"))
        r3.addWidget(HelpMark(RENAME["trim"]))
        r3.addStretch(1)
        f2.addRow("", r3)

        g3 = QGroupBox("③ ナンバリング")
        f3 = QFormLayout(g3)
        f3.addRow(self.num_on)
        r = QHBoxLayout()
        r.addWidget(self.num_pos, 1)
        r.addWidget(QLabel("区切り"))
        r.addWidget(self.num_sep)
        f3.addRow(help_label("位置", RENAME["num_pos"]), r)
        f3.addRow(help_label("形式", RENAME["num_style"]), self.num_style)
        f3.addRow(help_label("桁(数字のとき)", RENAME["num_pat"]), self.num_pat)
        r = QHBoxLayout()
        for lbl, w in (("開始", self.start), ("増分", self.step)):
            r.addWidget(QLabel(lbl))
            r.addWidget(w)
        r.addStretch(1)
        f3.addRow(help_label("番号", RENAME["num_start"]), r)
        r = QHBoxLayout()
        r.addWidget(self.rng_from)
        r.addWidget(QLabel("番目 〜"))
        r.addWidget(self.rng_to)
        r.addWidget(QLabel("番目"))
        r.addWidget(self.num_total)
        r.addStretch(1)
        f3.addRow(help_label("付ける範囲", RENAME["num_range"]), r)
        f3.addRow("", with_help(self.reset_grp, RENAME["reset_grp"]))
        f3.addRow(self.num_sample)

        g4 = QGroupBox("④ 詳細(書式・仕上げ)")
        f4 = QFormLayout(g4)
        f4.addRow(help_label("書式", RENAME["pattern"]), self.pattern)
        f4.addRow("", self.preset)
        hint = QLabel(TOKEN_HELP)
        hint.setObjectName("muted")
        f4.addRow(hint)
        f4.addRow("大文字/小文字", self.case)
        f4.addRow(help_label("空白", RENAME["spaces"]), self.spaces)
        f4.addRow("拡張子", self.ext_case)
        for g in (g1, g2, g3, g4):
            lay.addWidget(g)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(form_box)
        scroll.setMinimumWidth(520)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        # ---- 右: プレビュー
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["#", "現在の名前", "新しい名前", "状態"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.summary = QLabel()
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(QLabel("プレビュー(実行前に結果を確認できます)"))
        rl.addWidget(self.table, 1)
        rl.addWidget(self.summary)

        split = QSplitter()
        split.addWidget(scroll)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([540, 640])

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._run)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("キャンセル")
        outer = QVBoxLayout(self)
        outer.addWidget(split, 1)
        outer.addWidget(self.buttons)

        self._timer = QTimer(self, singleShot=True, interval=150)
        self._timer.timeout.connect(self._refresh)
        for w in (self.pattern, self.find, self.repl, self.prefix, self.suffix, self.num_sep):
            w.textChanged.connect(self._timer.start)
        self.num_pat.editTextChanged.connect(self._timer.start)
        for w in (self.start, self.step, self.rm_first, self.rm_last, self.rng_from, self.rng_to):
            w.valueChanged.connect(self._timer.start)
        for w in (self.regex, self.case_s, self.reset_grp, self.num_on):
            w.toggled.connect(self._timer.start)
        for w in (self.case, self.spaces, self.ext_case, self.num_pos, self.num_style):
            w.currentIndexChanged.connect(self._timer.start)
        self.num_style.currentIndexChanged.connect(self._style_changed)
        self._style_changed()
        self._refresh()
        # 開いたらすぐ一番上の入力欄(接頭辞)に打ち込めるように
        self.prefix.setFocus(Qt.FocusReason.OtherFocusReason)

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, lambda: (self.activateWindow(), self.prefix.setFocus(Qt.FocusReason.ActiveWindowFocusReason)))

    @staticmethod
    def _spin(v, lo, hi):
        s = QSpinBox()
        s.setRange(lo, hi)
        s.setValue(v)
        return s

    def _style_changed(self):
        self.num_pat.setEnabled(self.num_style.currentData() in ("digits", "fullwidth"))

    def _pick_preset(self, i):
        pat = self.preset.itemData(i)
        if pat:
            self.pattern.setText(pat)

    def options(self) -> RenameOptions:
        pat = self.num_pat.currentText().strip()
        return RenameOptions(
            pattern=self.pattern.text(), start=self.start.value(), step=self.step.value(),
            padding=max(1, len(pat)) if pat.startswith("0") else 1,
            reset_per_group=self.reset_grp.isChecked(),
            find=self.find.text(), replace=self.repl.text(), use_regex=self.regex.isChecked(),
            case_sensitive=self.case_s.isChecked(), remove_first=self.rm_first.value(),
            remove_last=self.rm_last.value(), case=self.case.currentData(),
            spaces_to=self.spaces.currentData(), prefix=self.prefix.text(), suffix=self.suffix.text(),
            ext_case=self.ext_case.currentData(),
            num_enabled=self.num_on.isChecked(), num_pos=self.num_pos.currentData(), num_sep=self.num_sep.text(),
            num_style=self.num_style.currentData(), num_pattern=pat,
            range_from=self.rng_from.value(), range_to=self.rng_to.value())

    def _refresh(self):
        opt = self.options()
        self.plans = build_plans(self.files, opt, self.groups)
        labels_ = [format_number(opt.start + i * opt.step, opt.num_style, opt.num_pattern, opt.padding)
                   for i in range(6)]
        self.num_sample.setText("番号の例:  " + ",  ".join(labels_) + " …")
        colors = {"ok": None, "unchanged": QColor("gray"), "conflict": QColor("#e5534b"),
                  "invalid": QColor("#e5534b")}
        labels = {"ok": "変更", "unchanged": "変更なし", "conflict": "重複", "invalid": "エラー"}
        self.table.setRowCount(len(self.plans))
        for r, p in enumerate(self.plans):
            vals = (str(r + 1), p.src.name, p.new_name, labels[p.status] + (f" - {p.note}" if p.note else ""))
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if colors[p.status]:
                    it.setForeground(QBrush(colors[p.status]))
                self.table.setItem(r, c, it)
        n_ok = sum(p.status == "ok" for p in self.plans)
        n_bad = sum(p.status in ("conflict", "invalid") for p in self.plans)
        self.summary.setText(f"変更 {n_ok} 件 / 変更なし {sum(p.status == 'unchanged' for p in self.plans)} 件"
                             + (f" / <span style='color:#e5534b'>問題 {n_bad} 件(解消するまで実行できません)</span>" if n_bad else ""))
        ok_btn = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText(f"リネーム実行 ({n_ok} 件)")
        ok_btn.setEnabled(n_ok > 0 and n_bad == 0)

    def _run(self):
        try:
            self.renamed = apply_plans(self.plans)
        except Exception as e:
            QMessageBox.critical(self, "リネーム失敗", f"元に戻しました。\n{e}")
            return
        self.accept()


# ======================================================================== 一括編集
HELP = helptexts.EDIT     # 編集の説明文(テストからも参照)

class _Slider(QWidget):
    changed = Signal()

    def __init__(self, lo=-100, hi=100, unit="", scale=1):
        super().__init__()
        self.s = QSlider(Qt.Orientation.Horizontal)
        self.s.setRange(lo, hi)
        self.s.setValue(0)
        self.unit = unit
        self.scale = scale          # 10 なら 0.1 刻みで表示(値は整数のまま)
        if scale > 1:
            self.s.setPageStep(scale)
        self.lbl = QLabel("0")
        self.lbl.setFixedWidth(46)
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        from .icons import themed
        b = QPushButton()
        b.setObjectName("iconBtn")
        themed(b, "reset", "muted", 15)
        b.setToolTip("リセット")
        b.clicked.connect(lambda: self.s.setValue(0))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.s, 1)
        lay.addWidget(self.lbl)
        lay.addWidget(b)
        self.s.valueChanged.connect(self._on)

    def _on(self, v):
        if not v:
            self.lbl.setText("0")
        elif self.scale > 1:
            self.lbl.setText(f"{v / self.scale:+.1f}{self.unit}")
        else:
            self.lbl.setText(f"{v:+d}{self.unit}")
        self.changed.emit()

    def value(self) -> int:
        return self.s.value()

    def setValue(self, v):
        self.s.setValue(v)


def _with_grid(pm: QPixmap, n: int = 8) -> QPixmap:
    """プレビュー用に、細いグリッド線を重ねた複製を返す(縦横とも約 n 等分)。"""
    from PySide6.QtGui import QColor, QPainter, QPen
    out = QPixmap(pm)
    w, h = out.width(), out.height()
    if w < 2 or h < 2:
        return out
    step = max(w, h) / n
    p = QPainter(out)
    for color, width in ((QColor(0, 0, 0, 90), 3), (QColor(255, 255, 255, 170), 1)):
        p.setPen(QPen(color, width))
        x = step
        while x < w:
            p.drawLine(round(x), 0, round(x), h)
            x += step
        y = step
        while y < h:
            p.drawLine(0, round(y), w, round(y))
            y += step
    p.end()
    return out


class _BatchWorker(QThread):
    progress = Signal(int)
    finished_all = Signal(list)

    def __init__(self, files, edit, meta, out):
        super().__init__()
        self.files, self.edit, self.meta, self.out = files, edit, meta, out
        self.cancel = False

    def run(self):
        results = []
        for i, f in enumerate(self.files):
            if self.cancel:
                break
            results.append(process_file(f, self.edit, self.meta, self.out, i))
            self.progress.emit(i + 1)
        self.finished_all.emit(results)


class EditPanel(QWidget):
    """編集画面(タブに埋め込む)。選択中の画像すべてに同じ編集を適用する。"""
    applied = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        files: list[Path] = []
        self.files = files
        self.results = []

        # ---------------- 左: プレビュー
        self.pick = QComboBox()
        for f in files:
            self.pick.addItem(f.name, f)
        self.pick.currentIndexChanged.connect(self._preview)
        self.lbl_before = ScaledLabel()
        self.lbl_after = ScaledLabel()
        for l in (self.lbl_before, self.lbl_after):
            l.setMinimumSize(200, 240)
            l.setObjectName("previewBox")
        accent = QApplication.instance().property("accent") or "#3b82f6"
        self.compare = CompareWidget(accent)
        side = QWidget()
        row = QHBoxLayout(side)
        row.setContentsMargins(0, 0, 0, 0)
        cb, ca = QVBoxLayout(), QVBoxLayout()
        cb.addWidget(QLabel("編集前", alignment=Qt.AlignmentFlag.AlignCenter))
        cb.addWidget(self.lbl_before, 1)
        ca.addWidget(QLabel("編集後", alignment=Qt.AlignmentFlag.AlignCenter))
        ca.addWidget(self.lbl_after, 1)
        row.addLayout(cb)
        row.addLayout(ca)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.compare)
        self.stack.addWidget(side)
        self.view_mode = QComboBox()
        for t, v in (("スライダー比較(左右)", "slider_h"), ("スライダー比較(上下)", "slider_v"), ("横並び", "side")):
            self.view_mode.addItem(t, v)
        self.view_mode.currentIndexChanged.connect(self._mode_changed)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        top.addWidget(QLabel("プレビュー対象"))
        top.addWidget(self.pick, 1)
        top.addWidget(QLabel("表示"))
        top.addWidget(self.view_mode)
        ll.addLayout(top)
        ll.addWidget(self.stack, 1)
        hint = QLabel("バーをドラッグして編集前後を比較(ダブルクリックで中央へ)")
        hint.setObjectName("muted")
        ll.addWidget(hint)

        # ---------------- 右: タブ
        tabs = QTabWidget()
        tabs.addTab(self._tab_adjust(), "見た目")
        tabs.addTab(self._tab_geometry(), "ゆがみ補正")
        tabs.addTab(self._tab_meta(), "メタデータ")
        tabs.addTab(self._tab_output(), "出力")

        split = QSplitter()
        split.addWidget(left)
        split.addWidget(tabs)
        split.setStretchFactor(0, 1)
        split.setSizes([650, 520])

        self.info = QLabel()
        self.info.setObjectName("muted")
        self.apply_btn = QPushButton("適用")
        self.apply_btn.setDefault(True)
        self.apply_btn.clicked.connect(self._run)
        bar = QHBoxLayout()
        bar.addWidget(self.info, 1)
        bar.addWidget(self.apply_btn)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.addWidget(split, 1)
        outer.addLayout(bar)
        self._update_info()

        self._timer = QTimer(self, singleShot=True, interval=70)
        self._timer.timeout.connect(self._render_after)
        self._base = None
        self._preview()

    # ---- 見た目タブ
    def _tab_adjust(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        self.preset_box = QComboBox()
        self.preset_box.activated.connect(lambda _i: self._apply_preset())
        b_save, b_del = QPushButton("保存"), QPushButton("削除")
        b_save.clicked.connect(self._save_preset)
        b_del.clicked.connect(self._delete_preset)
        pr = QHBoxLayout()
        pr.addWidget(self.preset_box, 1)
        pr.addWidget(b_save)
        pr.addWidget(b_del)
        f.addRow(help_label("プリセット", HELP["preset"]), pr)
        self._reload_presets()
        self.sl = {}
        for key, label in (("brightness", "明度"), ("contrast", "コントラスト"), ("saturation", "彩度"),
                           ("sharpness", "シャープネス"), ("temperature", "色温度(寒↔暖)")):
            s = _Slider()
            s.changed.connect(self._timer_start)
            self.sl[key] = s
            f.addRow(help_label(label, HELP[key]), s)
        s = _Slider(-180, 180, "°")
        s.changed.connect(self._timer_start)
        self.sl["hue"] = s
        f.addRow(help_label("色相", HELP["hue"]), s)
        self.chk = {}
        row = QHBoxLayout()
        for key, label in (("grayscale", "白黒"), ("sepia", "セピア"), ("invert", "階調反転"),
                           ("auto_contrast", "自動コントラスト")):
            c = QCheckBox(label)
            c.toggled.connect(self._timer_start)
            self.chk[key] = c
            row.addWidget(c)
        f.addRow(help_label("フィルタ", HELP["filter"]), row)
        self.rot = QComboBox()
        for t, v in (("回転なし", 0), ("右へ 90°", 90), ("180°", 180), ("左へ 90°", 270)):
            self.rot.addItem(t, v)
        self.rot.currentIndexChanged.connect(self._timer_start)
        self.fh = QCheckBox("左右反転")
        self.fv = QCheckBox("上下反転")
        self.fh.toggled.connect(self._timer_start)
        self.fv.toggled.connect(self._timer_start)
        r = QHBoxLayout()
        r.addWidget(self.rot)
        r.addWidget(self.fh)
        r.addWidget(self.fv)
        f.addRow(help_label("向き", HELP["orient"]), r)
        self.rs_mode = QComboBox()
        for t, v in (("変更しない", "none"), ("拡大縮小 (%)", "percent"), ("長辺を指定 (px)", "long_side")):
            self.rs_mode.addItem(t, v)
        self.rs_val = QSpinBox()
        self.rs_val.setRange(1, 20000)
        self.rs_val.setValue(100)
        self.rs_mode.currentIndexChanged.connect(self._resize_mode_changed)
        r = QHBoxLayout()
        r.addWidget(self.rs_mode, 1)
        r.addWidget(self.rs_val)
        f.addRow(help_label("サイズ", HELP["size"]), r)
        self.rs_val.setEnabled(False)
        reset = QPushButton("すべてリセット")
        reset.clicked.connect(self._reset_all)
        f.addRow("", reset)
        return w

    # ---- ゆがみ補正タブ
    def _tab_geometry(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        for key, label, lo, hi, unit, scale, tip in (
                ("angle", "角度", -450, 450, "°", 10, HELP["angle"]),
                ("keystone_v", "縦のあおり", -100, 100, "", 1, HELP["keystone_v"]),
                ("keystone_h", "横のあおり", -100, 100, "", 1, HELP["keystone_h"]),
                ("lens", "レンズのゆがみ", -100, 100, "", 1, HELP["lens"])):
            s = _Slider(lo, hi, unit, scale)
            s.changed.connect(self._timer_start)
            self.sl[key] = s
            f.addRow(help_label(label, tip), s)
        self.g_crop = QCheckBox("補正で空いた角を切り落とす(大きさは元のまま)")
        self.g_crop.setChecked(True)
        self.g_crop.toggled.connect(self._timer_start)
        f.addRow("", with_help(self.g_crop, HELP["crop"]))
        self.g_grid = QCheckBox("プレビューにグリッド線を表示")
        self.g_grid.setChecked(True)
        self.g_grid.toggled.connect(self._timer_start)
        f.addRow("", with_help(self.g_grid, HELP["grid"]))
        reset = QPushButton("ゆがみ補正をリセット")
        reset.clicked.connect(self._reset_geometry)
        f.addRow("", reset)
        note = QLabel("選択中の画像すべてに同じ補正がかかります。1 枚ずつ直すときは 1 枚だけ選んでください。\n"
                      "90° 単位の回転と反転は「見た目」タブの「向き」で行います(その後にこの補正がかかります)。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        f.addRow(note)
        return w

    GEOMETRY_KEYS = ("angle", "keystone_v", "keystone_h", "lens")

    def _reset_geometry(self):
        for k in self.GEOMETRY_KEYS:
            self.sl[k].setValue(0)
        self.g_crop.setChecked(True)

    def _geometry_active(self) -> bool:
        return any(self.sl[k].value() for k in self.GEOMETRY_KEYS)

    def _resize_mode_changed(self):
        mode = self.rs_mode.currentData()
        self.rs_val.setEnabled(mode != "none")
        self.rs_val.setValue(100 if mode == "percent" else 1600)

    def _reset_all(self):
        for s in self.sl.values():
            s.setValue(0)
        for c in self.chk.values():
            c.setChecked(False)
        self.rot.setCurrentIndex(0)
        self.fh.setChecked(False)
        self.fv.setChecked(False)
        self.rs_mode.setCurrentIndex(0)
        self.g_crop.setChecked(True)

    # ---- メタデータタブ
    def _tab_meta(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.m_strip = QCheckBox("すべてのメタデータ(EXIF・位置情報など)を削除")
        self.m_gps = QCheckBox("位置情報(GPS)だけを削除")
        lay.addLayout(with_help(self.m_strip, META["strip"]))
        lay.addLayout(with_help(self.m_gps, META["gps"]))
        self.m_strip.toggled.connect(lambda on: self.m_gps.setEnabled(not on))
        box = QGroupBox("項目を設定")
        form = QFormLayout(box)
        form.addRow(with_help(QLabel("チェックした項目だけ書き換えます"), META["fields"]))
        self.m_fields = {}
        for key, label in (("artist", "撮影者・作者"), ("copyright", "著作権"), ("description", "説明・タイトル"),
                           ("software", "ソフトウェア"), ("user_comment", "コメント")):
            cb, le = QCheckBox(), QLineEdit()
            le.setEnabled(False)
            cb.toggled.connect(le.setEnabled)
            row = QHBoxLayout()
            row.addWidget(cb)
            row.addWidget(le, 1)
            form.addRow(label, row)
            self.m_fields[key] = (cb, le)
        lay.addWidget(box)

        dbox = QGroupBox("撮影日時")
        dl = QVBoxLayout(dbox)
        self.d_none = QRadioButton("変更しない")
        self.d_none.setChecked(True)
        self.d_set = QRadioButton("指定した日時に設定")
        self.d_shift = QRadioButton("今の撮影日時からずらす(カメラの時計ずれ補正など)")
        self.d_dt = QDateTimeEdit(QDateTime.currentDateTime())
        self.d_dt.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.d_dt.setCalendarPopup(True)
        self.d_step = QSpinBox()
        self.d_step.setRange(0, 86400)
        self.d_step.setSuffix(" 秒ずつ加算")
        self.d_days = QSpinBox()
        self.d_days.setRange(-3650, 3650)
        self.d_days.setSuffix(" 日")
        self.d_hours = QSpinBox()
        self.d_hours.setRange(-23, 23)
        self.d_hours.setSuffix(" 時間")
        self.d_mins = QSpinBox()
        self.d_mins.setRange(-59, 59)
        self.d_mins.setSuffix(" 分")
        r1 = QHBoxLayout()
        r1.addWidget(self.d_dt)
        r1.addWidget(self.d_step)
        r2 = QHBoxLayout()
        for s in (self.d_days, self.d_hours, self.d_mins):
            r2.addWidget(s)
        dl.addWidget(self.d_none)
        dl.addLayout(with_help(self.d_set, META["date_set"]))
        dl.addLayout(r1)
        dl.addLayout(with_help(self.d_shift, META["date_shift"]))
        dl.addLayout(r2)
        self.d_mtime = QCheckBox("ファイルの更新日時も撮影日時に合わせる")
        dl.addLayout(with_help(self.d_mtime, META["mtime"]))
        lay.addWidget(dbox)
        note = QLabel("※ JPEG は画像を再圧縮せずメタデータだけ書き換えます(見た目の編集をしない場合)。\n"
                      "   PNG / WebP / HEIC / AVIF も対応。GIF・BMP などは対応外です。")
        note.setStyleSheet("color:gray;")
        lay.addWidget(note)
        lay.addStretch(1)
        return w

    # ---- 出力タブ
    def _tab_output(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QGroupBox("保存方法")
        bl = QVBoxLayout(box)
        self.o_suffix = QRadioButton("同じフォルダに別名で保存(元ファイルは残る)")
        self.o_suffix.setChecked(True)
        self.o_suffix_t = QLineEdit("_edited")
        self.o_folder = QRadioButton("サブフォルダに保存(元ファイルは残る)")
        self.o_folder_t = QLineEdit("edited")
        self.o_over = QRadioButton("元ファイルを上書き")
        self.o_backup = QCheckBox("上書き前に _backup フォルダへ退避する")
        self.o_backup.setChecked(True)
        r = QHBoxLayout()
        r.addWidget(QLabel("   接尾辞"))
        r.addWidget(self.o_suffix_t)
        bl.addLayout(with_help(self.o_suffix, OUT["suffix"]))
        bl.addLayout(r)
        bl.addLayout(with_help(self.o_folder, OUT["folder"]))
        r = QHBoxLayout()
        r.addWidget(QLabel("   フォルダ名"))
        r.addWidget(self.o_folder_t)
        bl.addLayout(r)
        bl.addLayout(with_help(self.o_over, OUT["over"]))
        bl.addLayout(with_help(self.o_backup, OUT["backup"]))
        lay.addWidget(box)
        box2 = QGroupBox("形式・画質")
        f = QFormLayout(box2)
        self.o_conv = QComboBox()
        self.o_conv.addItem("元の形式のまま", None)
        for t, v in (("JPEG (.jpg)", ".jpg"), ("PNG (.png)", ".png"), ("WebP (.webp)", ".webp"),
                     ("HEIC (.heic)", ".heic"), ("TIFF (.tif)", ".tif"), ("BMP (.bmp)", ".bmp")):
            self.o_conv.addItem(t, v)
        self.o_q = QSpinBox()
        self.o_q.setRange(1, 100)
        self.o_q.setValue(92)
        f.addRow(help_label("変換先", OUT["convert"]), self.o_conv)
        f.addRow(help_label("JPEG/WebP/HEIC 画質", OUT["quality"]), self.o_q)
        lay.addWidget(box2)
        lay.addStretch(1)
        self.o_over.toggled.connect(self._over_toggled)
        self._over_toggled(False)
        return w

    def _over_toggled(self, on):
        self.o_backup.setEnabled(on)
        if on:
            self.o_conv.setCurrentIndex(0)
        self.o_conv.setEnabled(not on)

    # ---- パラメータ収集
    def edit_params(self) -> EditParams:
        return EditParams(
            brightness=self.sl["brightness"].value(), contrast=self.sl["contrast"].value(),
            saturation=self.sl["saturation"].value(), sharpness=self.sl["sharpness"].value(),
            hue=self.sl["hue"].value(), temperature=self.sl["temperature"].value(),
            grayscale=self.chk["grayscale"].isChecked(), sepia=self.chk["sepia"].isChecked(),
            invert=self.chk["invert"].isChecked(), auto_contrast=self.chk["auto_contrast"].isChecked(),
            rotate=self.rot.currentData(), flip_h=self.fh.isChecked(), flip_v=self.fv.isChecked(),
            angle=self.sl["angle"].value(), keystone_v=self.sl["keystone_v"].value(),
            keystone_h=self.sl["keystone_h"].value(), lens=self.sl["lens"].value(),
            auto_crop=self.g_crop.isChecked(),
            resize_mode=self.rs_mode.currentData(), resize_value=self.rs_val.value())

    def meta_params(self) -> MetaParams:
        m = MetaParams(strip_all=self.m_strip.isChecked(), remove_gps=self.m_gps.isChecked(),
                       set_mtime=self.d_mtime.isChecked())
        for key, (cb, le) in self.m_fields.items():
            if cb.isChecked():
                setattr(m, key, le.text())
        if self.d_set.isChecked():
            m.date_mode = "set"
            m.date_value = self.d_dt.dateTime().toPython()
            m.date_step_sec = self.d_step.value()
        elif self.d_shift.isChecked():
            m.date_mode = "shift"
            m.shift_seconds = ((self.d_days.value() * 24 + self.d_hours.value()) * 60 + self.d_mins.value()) * 60
        if m.strip_all:
            m.date_mode = "none"
        return m

    def out_params(self) -> OutputParams:
        mode = "overwrite" if self.o_over.isChecked() else "folder" if self.o_folder.isChecked() else "suffix"
        return OutputParams(mode=mode, suffix=self.o_suffix_t.text() or "_edited",
                            folder_name=self.o_folder_t.text().strip() or "edited",
                            backup=self.o_backup.isChecked(), convert_to=self.o_conv.currentData(),
                            quality=self.o_q.value())

    # ---- プレビュー
    def _timer_start(self, *_):
        self._timer.start()

    def _mode_changed(self):
        m = self.view_mode.currentData()
        self.stack.setCurrentIndex(1 if m == "side" else 0)
        self.compare.set_vertical(m == "slider_v")

    def set_files(self, files: list[Path]):
        if [str(f) for f in files] == [str(f) for f in self.files]:
            return
        self.files = list(files)
        self.pick.blockSignals(True)
        self.pick.clear()
        for f in self.files:
            self.pick.addItem(f.name, f)
        self.pick.blockSignals(False)
        self._update_info()
        self._preview()

    def _update_info(self):
        n = len(self.files)
        self.apply_btn.setText(f"{n} 件に適用" if n else "適用")
        self.apply_btn.setEnabled(n > 0)
        self.info.setText("下のフォルダ一覧で編集したい画像を選択してください(複数選択できます)" if not n
                          else f"{n} 件の画像に同じ編集を適用します")

    def _preview(self):
        f = self.pick.currentData()
        try:
            if f is None:
                raise ValueError("no file")
            im = open_image(f)
            im.thumbnail((1000, 1000))
            self._base = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
            self._before_pm = QPixmap.fromImage(pil_to_qimage(self._base))
        except Exception:
            self._base, self._before_pm = None, None
        self.lbl_before.set_image(self._before_pm)
        self._render_after()

    def _render_after(self):
        if self._base is None:
            self.lbl_after.set_image(None)
            self.compare.set_images(None, None)
            return
        try:
            pm = QPixmap.fromImage(pil_to_qimage(apply_edits(self._base, self.edit_params(), resize=False)))
        except Exception:
            pm = self._before_pm
        if pm is not None and self.g_grid.isChecked() and self._geometry_active():
            pm = _with_grid(pm)
        self.lbl_after.set_image(pm)
        self.compare.set_images(self._before_pm, pm)

    # ---- プリセット
    def _presets(self) -> dict:
        from .editpresets import load_all
        return load_all(app_settings())

    def _reload_presets(self):
        self.preset_box.blockSignals(True)
        self.preset_box.clear()
        self.preset_box.addItem("プリセットを選択…", None)
        for n in self._presets():
            self.preset_box.addItem(n, n)
        self.preset_box.blockSignals(False)

    def _save_preset(self):
        name, ok = QInputDialog.getText(
            self, "プリセット保存",
            "プリセット名(見た目・メタデータ・保存方法をまとめて保存します。撮影日時の書き換えは含みません):")
        name = name.strip()
        if not ok or not name:
            return
        from .editpresets import make, save_all
        d = self._presets()
        d[name] = make(self.edit_params(), self.meta_params(), self.out_params())
        save_all(app_settings(), d)
        self._reload_presets()
        self.preset_box.setCurrentIndex(self.preset_box.findData(name))

    def _delete_preset(self):
        name = self.preset_box.currentData()
        if not name:
            return
        from .editpresets import save_all
        d = self._presets()
        d.pop(name, None)
        save_all(app_settings(), d)
        self._reload_presets()

    def _apply_preset(self):
        name = self.preset_box.currentData()
        d = self._presets().get(name) if name else None
        if d:
            from .editpresets import to_params
            edit, meta, out = to_params(d)
            self._set_params(edit)
            if "meta" in d:
                self._set_meta(meta)
            if out is not None:
                self._set_out(out)

    def _set_meta(self, m):
        self.m_strip.setChecked(m.strip_all)
        self.m_gps.setChecked(m.remove_gps)
        for key, (cb, le) in self.m_fields.items():
            v = getattr(m, key)
            cb.setChecked(v is not None)
            le.setText(v or "")

    def _set_out(self, o):
        {"overwrite": self.o_over, "folder": self.o_folder}.get(o.mode, self.o_suffix).setChecked(True)
        self.o_suffix_t.setText(o.suffix)
        self.o_folder_t.setText(o.folder_name)
        self.o_backup.setChecked(o.backup)
        self.o_conv.setCurrentIndex(max(0, self.o_conv.findData(o.convert_to)))
        self.o_q.setValue(o.quality)

    def _set_params(self, p: EditParams):
        for k, sl in self.sl.items():
            sl.setValue(getattr(p, k))
        for k, c in self.chk.items():
            c.setChecked(getattr(p, k))
        self.rot.setCurrentIndex(max(0, self.rot.findData(p.rotate)))
        self.fh.setChecked(p.flip_h)
        self.fv.setChecked(p.flip_v)
        self.g_crop.setChecked(p.auto_crop)
        self.rs_mode.setCurrentIndex(max(0, self.rs_mode.findData(p.resize_mode)))
        self.rs_val.setValue(p.resize_value)

    # ---- 実行
    def _run(self):
        edit, meta, out = self.edit_params(), self.meta_params(), self.out_params()
        results = run_batch(self, self.files, edit, meta, out)
        if results is not None:
            self.results = results
            self.applied.emit(self.results)


def run_batch(parent, files, edit, meta, out, confirm_text: str | None = None):
    """一括編集を進み具合つきで実行し、結果をまとめて知らせる。やめたときは None。

    confirm_text を渡すと、実行前に必ず確認する(右クリックのプリセット実行用)。"""
    if edit.is_identity() and meta.is_noop() and out.convert_to is None:
        QMessageBox.information(parent, "編集なし", "変更内容が設定されていません。")
        return None
    if confirm_text and out.mode != "overwrite":
        if QMessageBox.question(parent, "一括編集の確認", confirm_text + "\n\n実行しますか?"
                                ) != QMessageBox.StandardButton.Yes:
            return None
    if out.mode == "overwrite":
        msg = (confirm_text + "\n\n" if confirm_text else "") + f"{len(files)} 件の元ファイルを上書きします。" + \
              ("\n(_backup フォルダに元ファイルを退避します)" if out.backup else
               "\n【バックアップなし】元に戻せません。")
        if QMessageBox.question(parent, "上書きの確認", msg + "\n\n実行しますか?") != QMessageBox.StandardButton.Yes:
            return None
    prog = QProgressDialog("処理中…", "中止", 0, len(files), parent)
    prog.setWindowModality(Qt.WindowModality.WindowModal)
    prog.setMinimumDuration(0)
    prog.setValue(0)
    worker = _BatchWorker(files, edit, meta, out)
    worker.progress.connect(prog.setValue)
    prog.canceled.connect(lambda: setattr(worker, "cancel", True))
    loop_done = []
    worker.finished_all.connect(lambda r: loop_done.append(r))
    worker.start()
    while worker.isRunning():
        QApplication.processEvents()
        worker.wait(20)
    QApplication.processEvents()
    prog.close()
    results = loop_done[0] if loop_done else []
    bad = [r for r in results if not r.ok]
    notes = [r for r in results if r.ok and r.message]
    msg = f"{len(results) - len(bad)} 件を保存しました。"
    if worker.cancel:
        msg += "\n(途中で中止されました)"
    if bad:
        msg += f"\n\n失敗 {len(bad)} 件:\n" + "\n".join(f"・{r.src.name}: {r.message}" for r in bad[:10])
    if notes:
        msg += "\n\n注意:\n" + "\n".join(f"・{r.src.name}: {r.message}" for r in notes[:5])
    (QMessageBox.warning if bad else QMessageBox.information)(parent, "完了", msg)
    return results


# ====================================================== グループ→フォルダ作成
class GroupFolderDialog(QDialog):
    def __init__(self, groups: dict[str, int], base: Path, parent=None, depth: dict[str, int] | None = None):
        super().__init__(parent)
        depth = depth or {}
        self.setWindowTitle("グループからフォルダを作成")
        self.resize(640, 460)
        self.base = base
        lay = QVBoxLayout(self)
        r = QHBoxLayout()
        r.addWidget(QLabel("作成先"))
        self.base_edit = QLineEdit(str(base))
        b = QPushButton("参照…")
        b.clicked.connect(self._browse)
        r.addWidget(self.base_edit, 1)
        r.addWidget(b)
        lay.addLayout(r)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["作成", "グループ", "フォルダ名(編集可)"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        for name, n in groups.items():
            row = self.table.rowCount()
            self.table.insertRow(row)
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk.setCheckState(Qt.CheckState.Checked)
            g = QTableWidgetItem("　" * depth.get(name, 0) + ("└ " if depth.get(name) else "") + f"{name}  ({n} 枚)")
            g.setFlags(Qt.ItemFlag.ItemIsEnabled)
            g.setData(Qt.ItemDataRole.UserRole, name)
            from .rename import _sanitize
            fn = QTableWidgetItem(_sanitize(name) or "group")
            self.table.setItem(row, 0, chk)
            self.table.setItem(row, 1, g)
            self.table.setItem(row, 2, fn)
        lay.addWidget(self.table, 1)
        note = QLabel("子グループは親グループのフォルダの中に作ります。"
                      "一度作った後に作り直すと、前回の作成先の中で並べ直します(移動のとき、空になったフォルダは片付けます)。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        self.move = QRadioButton("移動する(元の場所からは無くなります)")
        self.copy = QRadioButton("コピーする(元の画像も残す)")
        self.copy.setChecked(True)
        lay.addWidget(self.copy)
        lay.addWidget(self.move)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("フォルダを作成")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("キャンセル")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "作成先フォルダ", self.base_edit.text())
        if d:
            self.base_edit.setText(d)

    def result_spec(self):
        sel = []
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).checkState() == Qt.CheckState.Checked:
                sel.append((self.table.item(r, 1).data(Qt.ItemDataRole.UserRole),
                            self.table.item(r, 2).text().strip()))
        return Path(self.base_edit.text()), sel, self.move.isChecked()
