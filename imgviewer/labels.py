"""画像の色タグ(赤・オレンジ・緑・青・紫)と星の評価(1〜5)。

画像ファイルは書き換えず、グループ情報と同じ保存場所の labels.json に記録する(パスで識別)。
保存形式: {"実パス": {"c": "red", "r": 3}, ...}  — c / r はどちらか片方だけでもよい。
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .groups import _data_dir, key_of

# (キー, 表示名, 色)
COLORS = (("red", "赤", "#e5534b"), ("orange", "オレンジ", "#f0883e"), ("green", "緑", "#57ab5a"),
          ("blue", "青", "#539bf5"), ("purple", "紫", "#986ee2"))
COLOR_HEX = {k: c for k, _n, c in COLORS}
COLOR_NAME = {k: n for k, n, _c in COLORS}
MAX_RATING = 5


def stars_text(n: int) -> str:
    return "★" * n + "☆" * (MAX_RATING - n) if n else ""


class LabelStore(QObject):
    changed = Signal()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (_data_dir() / "labels.json")
        self.data: dict[str, dict] = {}       # 正規化パス -> {"c":..., "r":...}
        self.display: dict[str, str] = {}     # 正規化パス -> 実パス
        self.load()

    # --- 永続化
    def load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for real, v in (raw.items() if isinstance(raw, dict) else []):
            if not isinstance(v, dict):
                continue
            d = {}
            if v.get("c") in COLOR_HEX:
                d["c"] = v["c"]
            if isinstance(v.get("r"), int) and 1 <= v["r"] <= MAX_RATING:
                d["r"] = v["r"]
            if d:
                k = key_of(real)
                self.data[k] = d
                self.display[k] = real

    def save(self):
        try:
            self.path.write_text(json.dumps({self.display[k]: v for k, v in self.data.items()},
                                            ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def _commit(self):
        self.save()
        self.changed.emit()

    # --- 参照
    def color_of(self, p) -> str | None:
        return self.data.get(key_of(p), {}).get("c")

    def rating_of(self, p) -> int:
        return self.data.get(key_of(p), {}).get("r", 0)

    def matches(self, p, colors: set[str], min_rating: int, unrated_only: bool = False) -> bool:
        """絞り込み: colors(空 = 条件なし。"none" = 色なし)のどれか、かつ評価の条件を満たすか。"""
        if colors:
            c = self.color_of(p) or "none"
            if c not in colors:
                return False
        r = self.rating_of(p)
        if unrated_only:
            return r == 0
        return r >= min_rating

    # --- 変更
    def _update(self, p, **kw):
        k = key_of(p)
        d = dict(self.data.get(k, {}))
        for key, val in kw.items():
            if val:
                d[key] = val
            else:
                d.pop(key, None)
        if d:
            self.data[k] = d
            self.display[k] = str(p)
        else:
            self.data.pop(k, None)
            self.display.pop(k, None)

    def set_color(self, paths, color: str | None):
        if color is not None and color not in COLOR_HEX:
            raise ValueError(color)
        for p in paths:
            self._update(p, c=color)
        self._commit()

    def toggle_color(self, paths, color: str):
        """すべてがその色なら外す、そうでなければその色にする(同じキーをもう一度押すと外れる)。"""
        paths = list(paths)
        if paths and all(self.color_of(p) == color for p in paths):
            self.set_color(paths, None)
        else:
            self.set_color(paths, color)

    def set_rating(self, paths, rating: int):
        rating = max(0, min(MAX_RATING, int(rating)))
        for p in paths:
            self._update(p, r=rating)
        self._commit()

    def rename_file(self, old, new):
        ko = key_of(old)
        if ko in self.data:
            d = self.data.pop(ko)
            self.display.pop(ko, None)
            kn = key_of(new)
            self.data[kn] = d
            self.display[kn] = str(new)

    def forget(self, paths):
        for p in paths:
            k = key_of(p)
            self.data.pop(k, None)
            self.display.pop(k, None)
        self._commit()
