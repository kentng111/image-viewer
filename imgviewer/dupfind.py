"""同じ画像・似た画像を探す(画面なしの計算部分)。

- 同じ画像: ファイルの中身がまったく同じ(大きさが同じものだけ SHA-1 を比べる)
- 似た画像: 縮小した白黒画像の明るさの並び(dHash 64 ビット)の違いが少ないもの。
  サイズ違い・形式違い・少しの補正なら「似ている」になる
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import formats

# 似ている度合い(違ってよいビット数。64 ビット中)
LEVELS = (("同じ画像だけ(中身が完全に一致)", -1), ("ほぼ同じ", 4), ("似ている", 8), ("ゆるく(別の写真も混ざりやすい)", 12))
DEFAULT_LEVEL = 8


@dataclass
class Info:
    path: Path
    size: int
    mtime: float
    width: int = 0
    height: int = 0
    dhash: int | None = None
    sha1: str | None = None


@dataclass
class Cluster:
    items: list[Info]
    exact: bool                      # すべて中身が同じ
    distance: int = 0                # 組の中の最大の違い(ビット数)
    keep: Path | None = field(default=None)   # 残すとよさそうな1枚


def list_targets(folder: Path, recursive: bool) -> list[Path]:
    if not recursive:
        return formats.list_images(folder)
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in files:
            p = Path(root) / n
            if formats.is_image(p):
                out.append(p)
    out.sort(key=lambda p: formats.natural_key(str(p)))
    return out


def dhash(path: Path, size: int = 8) -> tuple[int, int, int]:
    """(dHash, 幅, 高さ)。向き補正のあとで計算する。"""
    with formats.open_image(path) as im:
        w, h = im.size
        g = im.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = list(g.getdata())
    v = 0
    for r in range(size):
        row = px[r * (size + 1):(r + 1) * (size + 1)]
        for c in range(size):
            v = (v << 1) | (1 if row[c] > row[c + 1] else 0)
    return v, w, h


def sha1_of(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _keep_choice(items: list[Info]) -> Path:
    """残す1枚: 画素数が多い → ファイルが大きい → 古い → 名前が短い の順。"""
    best = max(items, key=lambda i: (i.width * i.height, i.size, -i.mtime, -len(i.path.name)))
    return best.path


class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def find(paths: list[Path], threshold: int = DEFAULT_LEVEL, progress=None, cancelled=None,
         cache: dict | None = None) -> list[Cluster]:
    """paths の中から同じ・似た画像の組を返す。threshold < 0 なら中身が同じものだけ。

    progress(done, total, text) で進み具合を知らせる。cancelled() が True を返したら途中でやめて [] を返す。
    cache は {(パス, mtime, size): (dhash, w, h)} で、同じ画面で探し直すときに使い回す。
    """
    cache = {} if cache is None else cache
    infos: list[Info] = []
    for p in paths:
        try:
            st = p.stat()
        except OSError:
            continue
        infos.append(Info(p, st.st_size, st.st_mtime))
    n = len(infos)
    uf = _UF(n)
    exact_pairs: set[tuple[int, int]] = set()

    # 1) 中身が同じ: 大きさが同じものだけ SHA-1
    by_size: dict[int, list[int]] = {}
    for i, inf in enumerate(infos):
        by_size.setdefault(inf.size, []).append(i)
    by_sha: dict[str, list[int]] = {}
    for idxs in by_size.values():
        if len(idxs) < 2:
            continue
        for i in idxs:
            if cancelled and cancelled():
                return []
            try:
                infos[i].sha1 = sha1_of(infos[i].path)
            except OSError:
                continue
            by_sha.setdefault(infos[i].sha1, []).append(i)
    for idxs in by_sha.values():
        for j in idxs[1:]:
            uf.union(idxs[0], j)
            exact_pairs.add((min(idxs[0], j), max(idxs[0], j)))

    # 2) 似た画像: dHash(画素数も残す画像の判断に使うので、同じ画像だけのときも読む)
    for i, inf in enumerate(infos):
        if cancelled and cancelled():
            return []
        if progress:
            progress(i, n, inf.path.name)
        key = (str(inf.path), inf.mtime, inf.size)
        try:
            if key not in cache:
                cache[key] = dhash(inf.path)
            inf.dhash, inf.width, inf.height = cache[key]
        except Exception:  # noqa: BLE001 — 読めない画像は比べない
            inf.dhash = None
    if threshold >= 0:
        hashed = [i for i in range(n) if infos[i].dhash is not None]
        for a_pos, a in enumerate(hashed):
            if cancelled and a_pos % 200 == 0 and cancelled():
                return []
            ha = infos[a].dhash
            for b in hashed[a_pos + 1:]:
                if (ha ^ infos[b].dhash).bit_count() <= threshold:
                    uf.union(a, b)
    if progress:
        progress(n, n, "")

    groups: dict[int, list[int]] = {}
    for i in range(n):
        groups.setdefault(uf.find(i), []).append(i)
    out = []
    for idxs in groups.values():
        if len(idxs) < 2:
            continue
        items = [infos[i] for i in idxs]
        exact = len({it.sha1 for it in items}) == 1 and items[0].sha1 is not None
        hs = [it.dhash for it in items if it.dhash is not None]
        dist = max(((x ^ y).bit_count() for k, x in enumerate(hs) for y in hs[k + 1:]), default=0)
        out.append(Cluster(items=sorted(items, key=lambda it: formats.natural_key(it.path.name)),
                           exact=exact, distance=0 if exact else dist, keep=_keep_choice(items)))
    out.sort(key=lambda c: (not c.exact, c.distance, formats.natural_key(c.items[0].path.name)))
    return out
