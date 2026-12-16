"""フォルダをまたいで探す画面。

範囲: 今のフォルダ / サブフォルダも / 色タグ・評価・グループを付けたすべての画像(フォルダを回らないので速い)。
条件: 名前・評価(★いくつ以上)・色タグ・グループ・撮影日。結果は ダブルクリックでそのフォルダを開いて選ぶ、
「新しいグループにする」(フォルダをまたいだまま1つのカードに)、2〜4枚を「並べて比べる」。
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from . import formats
from .helpmark import help_label, with_help
from .helptexts import SEARCH
from .icons import themed
from .labels import COLOR_HEX, COLORS

MAX_RESULTS = 5000
ROLE = Qt.ItemDataRole.UserRole
SCOPES = (("今のフォルダ", "folder"), ("今のフォルダとサブフォルダ", "tree"),
          ("色タグ・評価・グループを付けたすべての画像", "labeled"))


class Criteria:
    def __init__(self, text="", min_rating=0, colors=None, group=None, date_from=None, date_to=None):
        self.text = text.strip().lower()
        self.min_rating = min_rating
        self.colors = set(colors or ())
        self.group = group                   # None = 指定なし / "*" = どれかのグループ / 名前
        self.date_from: date | None = date_from
        self.date_to: date | None = date_to

    def match(self, p: Path, labels, store) -> bool:
        if self.text and self.text not in p.name.lower():
            return False
        if labels is not None:
            if self.min_rating and labels.rating_of(p) < self.min_rating:
                return False
            if self.colors and (labels.color_of(p) or "none") not in self.colors:
                return False
        if self.group is not None and store is not None:
            g = store.group_of(p)
            if (self.group == "*" and not g) or (self.group != "*" and g != self.group):
                return False
        if self.date_from or self.date_to:
            from .shotinfo import info
            d, _c = info(p)
            if d is None:
                return False
            if self.date_from and d.date() < self.date_from:
                return False
            if self.date_to and d.date() > self.date_to:
                return False
        return True


def candidates(scope: str, folder: Path | None, labels, store, stop=lambda: False) -> list[Path]:
    import os
    if scope == "labeled":
        seen = {}
        for src in ((labels.display if labels else {}), (store.display if store else {})):
            for k, real in src.items():
                seen.setdefault(k, Path(real))
        return sorted((p for p in seen.values() if p.exists()), key=lambda p: formats.natural_key(str(p)))
    if folder is None or not folder.is_dir():
        return []
    if scope == "folder":
        return formats.list_images(folder)
    out = []
    for root, dirs, files in os.walk(folder):
        if stop():
            return out
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("_backup", "_archive")]
        out += [Path(root) / n for n in files if formats.is_image(Path(root) / n)]
    return sorted(out, key=lambda p: formats.natural_key(str(p)))


class SearchWorker(QThread):
    progressed = Signal(int, int)
    found = Signal(list, int)               # 結果, 調べた数

    def __init__(self, scope, folder, crit, labels, store):
        super().__init__()
        self.scope, self.folder, self.crit, self.labels, self.store = scope, folder, crit, labels, store
        self.stop = False

    def run(self):
        cands = candidates(self.scope, self.folder, self.labels, self.store, lambda: self.stop)
        out = []
        for i, p in enumerate(cands):
            if self.stop or len(out) >= MAX_RESULTS:
                break
            if i % 50 == 0:
                self.progressed.emit(i, len(cands))
            if self.crit.match(p, self.labels, self.store):
                out.append(p)
        self.found.emit(out, len(cands))


class SearchDialog(QDialog):
    def __init__(self, window, folder: Path | None):
        super().__init__(window)
        self.win = window
        self.folder = Path(folder) if folder else None
        self.worker: SearchWorker | None = None
        self.results: list[Path] = []
        self.setWindowTitle("画像を探す")
        self.resize(1000, 720)

        form = QFormLayout()
        self.scope = QComboBox()
        for t, k in SCOPES:
            self.scope.addItem(t, k)
        self.where = QLabel(str(self.folder) if self.folder else "(フォルダが開かれていません)")
        self.where.setObjectName("muted")
        sr = QHBoxLayout()
        sr.addWidget(self.scope)
        sr.addWidget(self.where, 1)
        form.addRow(help_label("範囲", SEARCH["scope"]), sr)
        self.text = QLineEdit()
        self.text.setPlaceholderText("名前の一部(空 = すべて)")
        self.text.setClearButtonEnabled(True)
        self.text.returnPressed.connect(self.start)
        form.addRow("名前", self.text)
        self.rating = QComboBox()
        for n, t in ((0, "指定なし"), (1, "★1 以上"), (2, "★2 以上"), (3, "★3 以上"), (4, "★4 以上"), (5, "★5")):
            self.rating.addItem(t, n)
        form.addRow(help_label("評価", SEARCH["rating"]), self.rating)
        cr = QHBoxLayout()
        self.color_boxes: dict[str, QCheckBox] = {}
        for key, name, col in COLORS + (("none", "色なし", ""),):
            cb = QCheckBox(name)
            if col:
                pm = QPixmap(14, 14)
                pm.fill(QColor(col))
                cb.setIcon(QIcon(pm))
            self.color_boxes[key] = cb
            cr.addWidget(cb)
        cr.addStretch(1)
        form.addRow(help_label("色タグ(どれか)", SEARCH["colors"]), cr)
        self.group = QComboBox()
        self.group.addItem("指定なし", None)
        self.group.addItem("どれかのグループに入っている", "*")
        store = getattr(window, "store", None)
        for g in (store.groups if store else {}):
            self.group.addItem(f"グループ: {g}", g)
        form.addRow(help_label("グループ", SEARCH["group"]), self.group)
        dr = QHBoxLayout()
        self.use_date = QCheckBox("撮影日で絞る")
        self.d_from = QDateEdit(QDate.currentDate().addYears(-1))
        self.d_to = QDateEdit(QDate.currentDate())
        for d in (self.d_from, self.d_to):
            d.setCalendarPopup(True)
            d.setDisplayFormat("yyyy-MM-dd")
            d.setEnabled(False)
        self.use_date.toggled.connect(lambda on: (self.d_from.setEnabled(on), self.d_to.setEnabled(on)))
        dr.addWidget(self.use_date)
        dr.addWidget(self.d_from)
        dr.addWidget(QLabel("〜"))
        dr.addWidget(self.d_to)
        dr.addStretch(1)
        form.addRow(help_label("撮影日", SEARCH["date"]), dr)

        btns = QHBoxLayout()
        self.b_find = QPushButton("探す")
        self.b_find.setDefault(True)
        self.b_find.clicked.connect(self.start)
        self.b_stop = QPushButton("中止")
        themed(self.b_stop, "x", "text", 14)
        self.b_stop.clicked.connect(self.cancel)
        self.b_stop.setEnabled(False)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.status = QLabel("条件を選んで「探す」を押してください。")
        self.status.setObjectName("muted")
        btns.addWidget(self.b_find)
        btns.addWidget(self.b_stop)
        btns.addWidget(self.status, 1)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(120, 120))
        self.list.setGridSize(QSize(150, 168))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.itemDoubleClicked.connect(lambda it: self.show_in_folder([Path(it.data(ROLE))]))
        self.list.itemSelectionChanged.connect(self._update_buttons)

        bottom = QHBoxLayout()
        self.b_show = QPushButton("フォルダで表示")
        self.b_show.setToolTip("選んだ画像のフォルダを開いて、その画像を選びます(ダブルクリックでも)")
        themed(self.b_show, "folder-open", "text", 15)
        self.b_show.clicked.connect(lambda: self.show_in_folder(self.selected()))
        self.b_group = QPushButton("新しいグループにする")
        self.b_group.setToolTip("選んだ画像(選んでいなければ結果すべて)を1つのグループにまとめます。フォルダはまたいだまま")
        themed(self.b_group, "tag", "text", 15)
        self.b_group.clicked.connect(lambda: self.make_group())
        self.b_cmp = QPushButton("並べて比べる")
        themed(self.b_cmp, "compare", "text", 15)
        self.b_cmp.clicked.connect(self.compare)
        b_close = QPushButton("閉じる")
        b_close.clicked.connect(self.close)
        for b in (self.b_show, self.b_group, self.b_cmp):
            bottom.addWidget(b)
        bottom.addStretch(1)
        bottom.addWidget(b_close)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(btns)
        lay.addWidget(self.bar)
        lay.addWidget(self.list, 1)
        lay.addLayout(bottom)
        for b in self.findChildren(QPushButton):
            if b is not self.b_find:
                b.setAutoDefault(False)
        thumbs = getattr(window, "thumbs", None)
        if thumbs is not None:
            thumbs.loaded.connect(self._thumb_loaded)
        self._update_buttons()

    # ---- 探す
    def criteria(self) -> Criteria:
        colors = {k for k, cb in self.color_boxes.items() if cb.isChecked()}
        df = self.d_from.date().toPython() if self.use_date.isChecked() else None
        dt = self.d_to.date().toPython() if self.use_date.isChecked() else None
        return Criteria(self.text.text(), self.rating.currentData(), colors, self.group.currentData(), df, dt)

    def start(self):
        if self.worker is not None:
            return
        scope = self.scope.currentData()
        if scope != "labeled" and not (self.folder and self.folder.is_dir()):
            self.status.setText("フォルダが開かれていません。範囲を「色タグ・評価・グループを付けたすべての画像」にしてください。")
            return
        self.list.clear()
        self.results = []
        self.bar.setRange(0, 0)
        self.status.setText("探しています…")
        self.b_find.setEnabled(False)
        self.b_stop.setEnabled(True)
        self.worker = SearchWorker(scope, self.folder, self.criteria(), getattr(self.win, "labels", None),
                                   getattr(self.win, "store", None))
        self.worker.progressed.connect(lambda d, t: (self.bar.setRange(0, max(1, t)), self.bar.setValue(d)))
        self.worker.found.connect(self._found)
        self.worker.finished.connect(self._done)
        self.worker.start()

    def cancel(self):
        if self.worker is not None:
            self.worker.stop = True

    def _done(self):
        w, self.worker = self.worker, None
        if w is not None:
            w.deleteLater()
        self.b_find.setEnabled(True)
        self.b_stop.setEnabled(False)
        self.bar.setRange(0, 1)
        self.bar.setValue(1)

    def wait_done(self, ms: int = 30000) -> bool:
        from PySide6.QtCore import QCoreApplication, QElapsedTimer
        t = QElapsedTimer()
        t.start()
        while self.worker is not None and t.elapsed() < ms:
            QCoreApplication.processEvents()
            QThread.msleep(10)
        QCoreApplication.processEvents()
        return self.worker is None

    def _found(self, paths: list, total: int):
        self.results = paths
        thumbs = getattr(self.win, "thumbs", None)
        self.list.setUpdatesEnabled(False)
        for p in paths:
            it = QListWidgetItem(p.name)
            it.setData(ROLE, str(p))
            it.setToolTip(str(p))
            if thumbs is not None:
                try:
                    img = thumbs.get(p, p.stat().st_mtime_ns)
                    if img is not None and not img.isNull():
                        it.setIcon(QIcon(QPixmap.fromImage(img)))
                except OSError:
                    pass
            self.list.addItem(it)
        self.list.setUpdatesEnabled(True)
        more = f"(多いので最初の {MAX_RESULTS} 件)" if len(paths) >= MAX_RESULTS else ""
        stopped = "(中止しました)" if self.worker is not None and self.worker.stop else ""
        self.status.setText(f"{total} 枚を調べて {len(paths)} 枚見つかりました{more}{stopped}")
        self._update_buttons()

    def _thumb_loaded(self, path: str):
        thumbs = getattr(self.win, "thumbs", None)
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(ROLE) == path:
                ent = thumbs.cache.get(path) if thumbs is not None else None
                if ent and not ent[1].isNull():
                    it.setIcon(QIcon(QPixmap.fromImage(ent[1])))
                break

    # ---- 結果の操作
    def selected(self) -> list[Path]:
        return [Path(it.data(ROLE)) for it in self.list.selectedItems()]

    def _update_buttons(self):
        n = len(self.selected())
        self.b_show.setEnabled(n >= 1)
        self.b_group.setEnabled(bool(self.results))
        self.b_cmp.setEnabled(2 <= n <= 4)

    def show_in_folder(self, paths: list[Path]):
        if paths and self.win is not None:
            self.win.open_paths([str(paths[0])])

    def make_group(self, name: str | None = None) -> str | None:
        paths = self.selected() or list(self.results)
        store = getattr(self.win, "store", None)
        if not paths or store is None:
            return None
        if name is None:
            from PySide6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(self, "新しいグループ", "グループの名前:",
                                            text=store.unique_name("検索結果"))
            if not ok or not name.strip():
                return None
        name = store.ensure(name.strip())
        store.set(paths, name)
        if hasattr(self.win, "tabbar"):
            from .mainwindow import TAB_GROUP
            self.win.tabbar.setCurrentIndex(TAB_GROUP)
        self.status.setText(f"{len(paths)} 枚をグループ「{name}」にまとめました。")
        return name

    def compare(self):
        sel = self.selected()
        if 2 <= len(sel) <= 4 and hasattr(self.win, "compare_selected"):
            self.win.compare_selected(sel)

    def closeEvent(self, e):
        if self.worker is not None:
            self.worker.stop = True
            self.worker.wait(5000)
        super().closeEvent(e)
