"""グループ情報(フォルダ横断・全体共通)と永続化。

画像フォルダ内にはファイルを作らず、ユーザーのアプリデータ領域の 1 つの JSON に保存する。
画像はパスで識別するので、異なるフォルダの画像を同じグループに入れられる。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import QObject, Signal

PALETTE = ["#e5534b", "#f0883e", "#d4a72c", "#57ab5a", "#39c5cf", "#539bf5", "#986ee2", "#e275ad"]


def _data_dir() -> Path:
    """保存先(%APPDATA%\\ImageViewerApp)。環境変数 IMGVIEWER_DATA があればそこ(テストで本物のデータを触らない)。"""
    if os.environ.get("IMGVIEWER_DATA"):
        d = Path(os.environ["IMGVIEWER_DATA"])
        d.mkdir(parents=True, exist_ok=True)
        return d
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "ImageViewerApp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def key_of(p: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


class GroupStore(QObject):
    changed = Signal()
    layout_changed = Signal()     # 並び順・表示設定だけが変わった(中身は同じ)

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (_data_dir() / "groups.json")
        self.groups: dict[str, str] = {}      # グループ名 -> 色
        self.assign: dict[str, str] = {}      # 正規化パス -> グループ名
        self.display: dict[str, str] = {}     # 正規化パス -> 実パス(表示・復元用)
        self.meta: dict[str, dict] = {}       # グループ名 -> 表示設定(view/size/sort/collapsed/width)
        self.load()

    # --- 永続化
    def load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.groups = dict(data.get("groups", {}))
            self.meta = {g: dict(m) for g, m in data.get("meta", {}).items() if g in self.groups}
            for real, g in data.get("assign", {}).items():
                if g in self.groups:
                    k = key_of(real)
                    self.assign[k] = g
                    self.display[k] = real
        except (OSError, ValueError):
            pass

    def save(self):
        try:
            self.path.write_text(json.dumps({"groups": self.groups, "meta": self.meta,
                                             "assign": {self.display[k]: g for k, g in self.assign.items()}},
                                            ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def _commit(self):
        self.save()
        self.changed.emit()

    # --- 参照
    def group_of(self, p: Path) -> str | None:
        return self.assign.get(key_of(p))

    def members(self, group: str) -> list[Path]:
        out = [Path(self.display[k]) for k, g in self.assign.items() if g == group]
        return [p for p in out if p.exists()]

    def count(self, group: str) -> int:
        return len(self.members(group))

    def color(self, group: str | None) -> str:
        return self.groups.get(group or "", "#888888")

    # --- 操作
    def _next_color(self) -> str:
        """まだ使われていない色を自動で選ぶ(パレット → 足りなければ色相を黄金角でずらして生成)。"""
        used = {c.lower() for c in self.groups.values()}
        for c in PALETTE:
            if c.lower() not in used:
                return c
        from PySide6.QtGui import QColor
        i = len(self.groups)
        while True:
            c = QColor.fromHsvF((i * 0.618034) % 1.0, 0.6, 0.85).name()
            if c.lower() not in used:
                return c
            i += 1

    def unique_name(self, base: str = "新規グループ") -> str:
        if base not in self.groups:
            return base
        i = 2
        while f"{base} {i}" in self.groups:
            i += 1
        return f"{base} {i}"

    def ensure(self, name: str, color: str | None = None) -> str:
        if name not in self.groups:
            self.groups[name] = color or self._next_color()
            self._commit()
        return name

    def set(self, paths: list[Path], group: str | None, *, notify: bool = True):
        for p in paths:
            k = key_of(p)
            if group is None:
                self.assign.pop(k, None)
                self.display.pop(k, None)
            else:
                self.assign[k] = group
                self.display[k] = str(p)
        if notify:
            self._commit()

    def set_color(self, name: str, color: str):
        if name in self.groups:
            self.groups[name] = color
            self._commit()

    def rename_group(self, old: str, new: str):
        if old == new:
            return
        if new in self.groups:
            raise ValueError("同名のグループが既にあります")
        self.groups = {(new if k == old else k): v for k, v in self.groups.items()}
        if old in self.meta:
            self.meta[new] = self.meta.pop(old)
        self.assign = {k: (new if v == old else v) for k, v in self.assign.items()}
        self._commit()

    def delete_group(self, name: str):
        self.groups.pop(name, None)
        self.meta.pop(name, None)
        for k in [k for k, v in self.assign.items() if v == name]:
            self.assign.pop(k, None)
            self.display.pop(k, None)
        self._commit()

    # --- 表示設定・並び順(画像の中身は変わらないので changed は出さない)
    def get_meta(self, name: str, key: str, default=None):
        return self.meta.get(name, {}).get(key, default)

    def set_meta(self, name: str, **kw):
        if name in self.groups:
            self.meta.setdefault(name, {}).update(kw)
            self.save()

    def move_group(self, name: str, index: int):
        names = [n for n in self.groups if n != name]
        if name not in self.groups or list(self.groups).index(name) == min(index, len(names)):
            return
        names.insert(max(0, min(index, len(names))), name)
        self.groups = {n: self.groups[n] for n in names}
        self.save()
        self.layout_changed.emit()

    def sort_groups(self, key: str):
        nk = None
        from . import formats
        nk = formats.natural_key
        names = list(self.groups)
        if key == "name":
            names.sort(key=lambda n: nk(n))
        elif key == "name_r":
            names.sort(key=lambda n: nk(n), reverse=True)
        elif key == "count_r":
            names.sort(key=lambda n: -self.count(n))
        elif key == "count":
            names.sort(key=lambda n: self.count(n))
        self.groups = {n: self.groups[n] for n in names}
        self.save()
        self.layout_changed.emit()

    def snapshot(self, name: str) -> dict:
        return {"name": name, "color": self.groups.get(name), "meta": dict(self.meta.get(name, {})),
                "files": [str(p) for p in self.members(name)], "index": list(self.groups).index(name)}

    def restore(self, snap: dict):
        n = snap["name"]
        if n in self.groups:
            n = self.unique_name(n)
        self.groups[n] = snap["color"] or self._next_color()
        if snap.get("meta"):
            self.meta[n] = dict(snap["meta"])
        for f in snap["files"]:
            k = key_of(f)
            self.assign[k] = n
            self.display[k] = f
        names = [x for x in self.groups if x != n]
        names.insert(min(snap.get("index", len(names)), len(names)), n)
        self.groups = {x: self.groups[x] for x in names}
        self._commit()

    def rename_file(self, old: Path, new: Path):
        ko = key_of(old)
        if ko in self.assign:
            g = self.assign.pop(ko)
            self.display.pop(ko, None)
            kn = key_of(new)
            self.assign[kn] = g
            self.display[kn] = str(new)

    def forget(self, paths: list[Path]):
        self.set(paths, None)
