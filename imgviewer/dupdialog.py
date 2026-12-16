"""似た画像・同じ画像を探す画面。

探す(別スレッド)→ 組ごとに一覧 → チェックした画像をごみ箱へ(確認あり・完全には消さない)/ 一覧で選択。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QProgressBar, QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from . import dupfind
from .helpmark import HelpMark
from .helptexts import DUP
from .icons import themed
from .qtutil import ScaledLabel, load_qimage

ICON = 64
ROLE_PATH = Qt.ItemDataRole.UserRole


class FindWorker(QThread):
    progressed = Signal(int, int, str)
    found = Signal(list, dict)          # [Cluster], {パス文字列: QImage}

    def __init__(self, folder: Path, recursive: bool, threshold: int, cache: dict):
        super().__init__()
        self.folder, self.recursive, self.threshold, self.cache = folder, recursive, threshold, cache
        self.stop = False

    def run(self):
        paths = dupfind.list_targets(self.folder, self.recursive)
        clusters = dupfind.find(paths, self.threshold, progress=lambda d, t, s: self.progressed.emit(d, t, s),
                                cancelled=lambda: self.stop, cache=self.cache)
        thumbs = {}
        for c in clusters:
            for it in c.items:
                if self.stop:
                    break
                try:
                    thumbs[str(it.path)] = load_qimage(it.path, ICON * 2)
                except Exception:  # noqa: BLE001
                    pass
        self.found.emit([] if self.stop else clusters, thumbs)


def _human(n: int) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:,.0f} {u}" if u == "B" else f"{n:,.1f} {u}"
        n /= 1024
    return str(n)


class DuplicateDialog(QDialog):
    def __init__(self, window, folder: Path):
        super().__init__(window)
        self.win = window
        self.folder = Path(folder)
        self.settings = getattr(window, "settings", None)
        self.cache: dict = {}
        self.worker: FindWorker | None = None
        self.clusters: list[dupfind.Cluster] = []
        self.setWindowTitle("似た画像・同じ画像を探す")
        self.resize(1080, 700)

        # 上: 条件
        top = QHBoxLayout()
        self.where = QLabel()
        self.where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.sub = QCheckBox("サブフォルダも含める")
        self.level = QComboBox()
        for text, th in dupfind.LEVELS:
            self.level.addItem(text, th)
        self.level.setToolTip("「ほぼ同じ」: サイズ違い・形式違い・少しの補正\n「似ている」: 少しトリミング・連写なども\n"
                              "「ゆるく」: 構図の似た別の写真も混ざります")
        if self.settings is not None:
            self.sub.setChecked(str(self.settings.value("dup_recursive", "false")).lower() == "true")
            th = int(self.settings.value("dup_level", dupfind.DEFAULT_LEVEL))
            i = self.level.findData(th)
            self.level.setCurrentIndex(i if i >= 0 else self.level.findData(dupfind.DEFAULT_LEVEL))
        else:
            self.level.setCurrentIndex(self.level.findData(dupfind.DEFAULT_LEVEL))
        self.b_find = QPushButton("探す")
        self.b_find.setDefault(True)
        self.b_find.clicked.connect(self.start)
        self.b_stop = QPushButton("中止")
        themed(self.b_stop, "x", "text", 14)
        self.b_stop.clicked.connect(self.cancel)
        self.b_stop.setEnabled(False)
        top.addWidget(QLabel("対象:"))
        top.addWidget(self.where, 1)
        top.addWidget(self.sub)
        top.addWidget(HelpMark(DUP["sub"]))
        top.addSpacing(10)
        top.addWidget(QLabel("似ている度合い:"))
        top.addWidget(self.level)
        top.addWidget(HelpMark(DUP["level"]))
        top.addWidget(self.b_find)
        top.addWidget(self.b_stop)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.status = QLabel("「探す」を押すと、このフォルダの画像を比べます。")
        self.status.setObjectName("muted")

        # 中: 結果と見本
        self.tree = QTreeWidget()
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(["名前", "大きさ", "ファイルサイズ", "更新日時", "場所", "メモ"])
        self.tree.setIconSize(QSize(ICON, ICON))
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setUniformRowHeights(False)
        hh = self.tree.header()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hh.resizeSection(0, 300)
        for c in (1, 2, 3, 5):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.currentItemChanged.connect(self._show_preview)
        self.tree.itemDoubleClicked.connect(self._open_viewer)
        self.preview = ScaledLabel("画像を選ぶとここに大きく表示します")
        self.preview.setMinimumWidth(260)
        self.pinfo = QLabel()
        self.pinfo.setWordWrap(True)
        self.pinfo.setObjectName("muted")
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(6, 0, 0, 0)
        rl.addWidget(self.preview, 1)
        rl.addWidget(self.pinfo)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.tree)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setSizes([760, 300])

        # 下: 操作
        bottom = QHBoxLayout()
        self.b_auto = QPushButton("各組で1枚を残してチェック")
        self.b_auto.setToolTip("組ごとに、画素数が多い → ファイルが大きい → 古い の順で1枚を残し、ほかにチェックを付けます")
        themed(self.b_auto, "check-all", "text", 15)
        self.b_auto.clicked.connect(self.check_all_but_keep)
        self.b_clear = QPushButton("チェックを外す")
        themed(self.b_clear, "x", "text", 15)
        self.b_clear.clicked.connect(lambda: self.set_all_checked(False))
        self.b_select = QPushButton("一覧で選ぶ")
        self.b_select.setToolTip("チェックした画像(チェックがなければ選んでいる画像)を、下の一覧で選んだ状態にして閉じます")
        themed(self.b_select, "eye", "text", 15)
        self.b_select.clicked.connect(self.select_in_list)
        self.b_compare = QPushButton("並べて比べる")
        self.b_compare.setToolTip("選んでいる画像(1枚だけならその組、最大4枚)を並べて比べます")
        themed(self.b_compare, "compare", "text", 15)
        self.b_compare.clicked.connect(self.compare)
        self.b_trash = QPushButton("チェックした画像をごみ箱へ")
        themed(self.b_trash, "trash", "text", 15)
        self.b_trash.clicked.connect(self.trash_checked)
        b_close = QPushButton("閉じる")
        b_close.clicked.connect(self.close)
        for b in (self.b_auto, self.b_clear, self.b_select, self.b_compare):
            bottom.addWidget(b)
        bottom.addStretch(1)
        bottom.addWidget(self.b_trash)
        bottom.addWidget(b_close)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.bar)
        lay.addWidget(self.status)
        lay.addWidget(split, 1)
        lay.addLayout(bottom)
        for b in self.findChildren(QPushButton):
            if b is not self.b_find:
                b.setAutoDefault(False)      # 青い主ボタンは「探す」だけ
        self._update_where()
        self.sub.toggled.connect(self._update_where)
        self._update_buttons()

    # ---- 探す
    def _update_where(self):
        self.where.setText(str(self.folder) + ("(サブフォルダも)" if self.sub.isChecked() else ""))

    def start(self):
        if self.worker is not None:
            return
        if not self.folder.is_dir():
            self.status.setText("フォルダが見つかりません。")
            return
        th = self.level.currentData()
        if self.settings is not None:
            self.settings.setValue("dup_level", th)
            self.settings.setValue("dup_recursive", self.sub.isChecked())
        self.tree.clear()
        self.clusters = []
        self.bar.setRange(0, 0)
        self.status.setText("画像の一覧を作っています…")
        self.b_find.setEnabled(False)
        self.b_stop.setEnabled(True)
        self.worker = FindWorker(self.folder, self.sub.isChecked(), th, self.cache)
        self.worker.progressed.connect(self._progress)
        self.worker.found.connect(self._found)
        self.worker.finished.connect(self._worker_done)
        self.worker.start()

    def cancel(self):
        if self.worker is not None:
            self.worker.stop = True
            self.status.setText("中止しています…")

    def _progress(self, done: int, total: int, name: str):
        self.bar.setRange(0, max(1, total))
        self.bar.setValue(done)
        self.status.setText(f"比べています… {done} / {total}  {name}" if name else "組にまとめています…")

    def _worker_done(self):
        w, self.worker = self.worker, None
        if w is not None:
            w.deleteLater()
        self.b_find.setEnabled(True)
        self.b_stop.setEnabled(False)
        self.bar.setRange(0, 1)
        self.bar.setValue(1)

    def _found(self, clusters: list, thumbs: dict):
        if self.worker is not None and self.worker.stop:
            self.status.setText("中止しました。")
            return
        self.clusters = clusters
        self._fill(thumbs)

    def wait_done(self, ms: int = 30000) -> bool:
        """テスト用: 探し終わるまで待つ。"""
        from PySide6.QtCore import QCoreApplication, QElapsedTimer
        t = QElapsedTimer()
        t.start()
        while self.worker is not None and t.elapsed() < ms:
            QCoreApplication.processEvents()
            QThread.msleep(10)
        QCoreApplication.processEvents()
        return self.worker is None

    # ---- 結果
    def _fill(self, thumbs: dict):
        self.tree.blockSignals(True)
        self.tree.clear()
        bold = QFont()
        bold.setBold(True)
        n_files = 0
        for ci, c in enumerate(self.clusters, 1):
            kind = "中身が同じ" if c.exact else ("ほぼ同じ" if c.distance <= 4 else "似ている")
            top = QTreeWidgetItem([f"組 {ci}  —  {len(c.items)} 枚({kind})"])
            top.setFont(0, bold)
            top.setFirstColumnSpanned(True)
            top.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tree.addTopLevelItem(top)
            shas = [it.sha1 for it in c.items if it.sha1]
            for it in c.items:
                n_files += 1
                memo = []
                if it.path == c.keep:
                    memo.append("残すおすすめ")
                if not c.exact and it.sha1 and shas.count(it.sha1) > 1:
                    memo.append("中身が同じものあり")
                ch = QTreeWidgetItem([it.path.name, f"{it.width} x {it.height}" if it.width else "",
                                      _human(it.size), datetime.fromtimestamp(it.mtime).strftime("%Y-%m-%d %H:%M"),
                                      str(it.path.parent), "・".join(memo)])
                ch.setData(0, ROLE_PATH, str(it.path))
                ch.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                ch.setCheckState(0, Qt.CheckState.Unchecked)
                ch.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                img = thumbs.get(str(it.path))
                if isinstance(img, QImage) and not img.isNull():
                    ch.setIcon(0, QIcon(QPixmap.fromImage(img)))
                if it.path == c.keep:
                    ch.setForeground(5, QColor("#3f9d55"))
                top.addChild(ch)
            top.setExpanded(True)
        self.tree.blockSignals(False)
        if self.clusters:
            self.status.setText(f"{len(self.clusters)} 組({n_files} 枚)見つかりました。"
                                "チェックした画像をごみ箱へ移せます(ごみ箱から戻せます)。")
        else:
            self.status.setText("似た画像・同じ画像は見つかりませんでした。")
        self._update_buttons()

    def file_items(self) -> list[QTreeWidgetItem]:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            out += [top.child(j) for j in range(top.childCount())]
        return out

    def checked_paths(self) -> list[Path]:
        return [Path(it.data(0, ROLE_PATH)) for it in self.file_items()
                if it.checkState(0) == Qt.CheckState.Checked]

    def set_all_checked(self, on: bool):
        self.tree.blockSignals(True)
        for it in self.file_items():
            it.setCheckState(0, Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.tree.blockSignals(False)
        self._update_buttons()

    def check_all_but_keep(self):
        keep = {str(c.keep) for c in self.clusters}
        self.tree.blockSignals(True)
        for it in self.file_items():
            if Path(it.data(0, ROLE_PATH)).exists():
                it.setCheckState(0, Qt.CheckState.Unchecked if it.data(0, ROLE_PATH) in keep
                                 else Qt.CheckState.Checked)
        self.tree.blockSignals(False)
        self._update_buttons()

    def _item_changed(self, _it, col):
        if col == 0:
            self._update_buttons()

    def _update_buttons(self):
        n = len(self.checked_paths())
        has = bool(self.file_items())
        self.b_trash.setText(f"チェックした {n} 枚をごみ箱へ" if n else "チェックした画像をごみ箱へ")
        self.b_trash.setEnabled(n > 0)
        for b in (self.b_auto, self.b_clear, self.b_select, self.b_compare):
            b.setEnabled(has)
        # どの組も全部チェックしていると全部消えてしまうので知らせる
        warn = []
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            kids = [top.child(j) for j in range(top.childCount())]
            if kids and all(k.checkState(0) == Qt.CheckState.Checked for k in kids):
                warn.append(str(i + 1))
        self.b_trash.setToolTip(("組 " + "・".join(warn) + " はすべてチェックされています(1枚も残りません)")
                                if warn else "ごみ箱へ移します(完全には消しません)")

    def _show_preview(self, cur, _prev=None):
        if cur is None or not cur.data(0, ROLE_PATH):
            self.preview.set_image(None)
            self.pinfo.setText("")
            return
        p = Path(cur.data(0, ROLE_PATH))
        try:
            self.preview.set_image(load_qimage(p, 1200))
        except Exception as e:  # noqa: BLE001
            self.preview.set_image(None)
            self.preview.setText(f"表示できません\n{e}")
        self.pinfo.setText(f"{p.name}\n{cur.text(1)}  {cur.text(2)}\n{p.parent}")

    def _open_viewer(self, item, _col):
        p = item.data(0, ROLE_PATH)
        if not p:
            return
        top = item.parent()
        files = [Path(top.child(j).data(0, ROLE_PATH)) for j in range(top.childCount())]
        files = [f for f in files if f.exists()]
        if Path(p) in files:
            from .viewer import ViewerDialog
            ViewerDialog(files, files.index(Path(p)), self).exec()

    # ---- 操作
    def trash_checked(self):
        paths = [p for p in self.checked_paths() if p.exists()]
        if not paths:
            return
        names = "\n".join(f"・{p.name}" for p in paths[:10]) + (f"\n…ほか {len(paths) - 10} 枚" if len(paths) > 10 else "")
        msg = f"{len(paths)} 枚をごみ箱へ移しますか?(ごみ箱から元に戻せます)\n\n{names}"
        if "すべてチェック" in self.b_trash.toolTip():
            msg += "\n\n注意: " + self.b_trash.toolTip()
        if QMessageBox.question(self, "ごみ箱へ移動", msg) != QMessageBox.StandardButton.Yes:
            return
        gone, failed = self.win.trash_files(paths)
        self._remove_from_tree(gone)
        text = f"{len(gone)} 枚をごみ箱へ移しました。"
        if failed:
            QMessageBox.warning(self, "移せなかった画像", "\n".join(failed[:10]))
        self.status.setText(text)

    def _remove_from_tree(self, gone: list[Path]):
        gone_s = {str(p) for p in gone}
        self.tree.blockSignals(True)
        for i in reversed(range(self.tree.topLevelItemCount())):
            top = self.tree.topLevelItem(i)
            for j in reversed(range(top.childCount())):
                if top.child(j).data(0, ROLE_PATH) in gone_s:
                    top.removeChild(top.child(j))
            if top.childCount() < 2:          # 1枚以下になった組はもう重複ではない
                self.tree.takeTopLevelItem(i)
        self.tree.blockSignals(False)
        self.clusters = [c for c in self.clusters
                         if sum(1 for it in c.items if str(it.path) not in gone_s) >= 2]
        for c in self.clusters:
            c.items = [it for it in c.items if str(it.path) not in gone_s]
            if c.keep is not None and str(c.keep) in gone_s:
                c.keep = dupfind._keep_choice(c.items)
        self._update_buttons()

    def compare_paths(self) -> list[Path]:
        """比べる画像: 選んでいる画像が2枚以上ならそれ、1枚ならその組、何もなければ最初の組(最大4枚)。"""
        items = [it for it in self.tree.selectedItems() if it.data(0, ROLE_PATH)]
        if len(items) < 2:
            cur = items[0] if items else self.tree.currentItem()
            top = (cur.parent() or cur) if cur is not None else self.tree.topLevelItem(0)
            if top is None:
                return []
            items = [top.child(j) for j in range(top.childCount())]
        paths = [Path(it.data(0, ROLE_PATH)) for it in items]
        return [p for p in paths if p.exists()][:4]

    def compare(self):
        paths = self.compare_paths()
        if len(paths) >= 2:
            from .sidebyside import CompareDialog
            dlg = CompareDialog(paths, self.win)
            dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            dlg.setParent(self, dlg.windowFlags())
            dlg.show()
            self._compare = dlg

    def select_in_list(self):
        paths = self.checked_paths() or [Path(it.data(0, ROLE_PATH)) for it in self.tree.selectedItems()
                                         if it.data(0, ROLE_PATH)]
        paths = [p for p in paths if p.exists()]
        if not paths:
            return
        strip = self.win.strip
        here = [p for p in paths if p in strip.shown]
        if here:
            strip.select(here)
            it = strip.items.get(str(here[0]))
            if it:
                strip.list.scrollToItem(it)
        self.win.statusBar().showMessage(
            f"{len(here)} 枚を一覧で選びました" + ("(サブフォルダなど、今の一覧にない画像は選べません)" if len(here) < len(paths) else ""),
            6000)
        self.close()

    def closeEvent(self, e):
        if self.worker is not None:
            self.worker.stop = True
            self.worker.wait(5000)
        super().closeEvent(e)
