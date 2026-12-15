"""ゆがみ補正: 細かい角度・縦横のあおり・レンズのゆがみ(GUI 非依存)。

出力の点 → 元画像の点 の対応(逆写像)を 1 つの関数にまとめ、Pillow の MESH 変形で 1 回だけ再標本化する。
逆写像の順番: 出力 →(はみ出しを切る拡大)→ 回転 → あおり(射影)→ レンズのゆがみ → 元画像。
座標は画像の中心を原点に、長い辺の半分を 1 とした値で計算する。
"""
from __future__ import annotations

import math

from PIL import Image

GRID = 32           # MESH の分割数(1 辺あたり)
KEYSTONE_MAX = 0.5  # あおり ±100 のときの強さ
LENS_MAX = 0.3      # レンズのゆがみ ±100 のときの強さ


def is_active(angle_tenths: int, keystone_v: int, keystone_h: int, lens: int) -> bool:
    return bool(angle_tenths or keystone_v or keystone_h or lens)


def make_mapper(size: tuple[int, int], angle_tenths: int = 0, keystone_v: int = 0,
                keystone_h: int = 0, lens: int = 0):
    """出力の画素座標 (x, y) → 元画像の画素座標 を返す関数(拡大率 k を引数に取る)を作る。

    angle_tenths: 0.1° 単位、正 = 時計回りに回す。
    keystone_v: 正 = 上がすぼまった(見上げた)写真をまっすぐに。keystone_h: 正 = 左がすぼまった写真を。
    lens: 正 = たる型(ふくらみ)を直す、負 = 糸巻き型を直す。
    """
    w, h = size
    cx, cy = w / 2.0, h / 2.0
    s = max(w, h) / 2.0
    diag2 = (cx * cx + cy * cy) / (s * s)       # 角までの距離の 2 乗(正規化後)
    th = math.radians(angle_tenths / 10.0)
    cos_t, sin_t = math.cos(th), math.sin(th)
    a = keystone_v / 100.0 * KEYSTONE_MAX
    b = keystone_h / 100.0 * KEYSTONE_MAX
    kl = -lens / 100.0 * LENS_MAX / diag2

    def mapper(x: float, y: float, k: float = 1.0) -> tuple[float, float]:
        u, v = (x - cx) / s * k, (y - cy) / s * k
        # 時計回りに回した画像を作る = 出力の点を反時計回りに戻して元を見る
        u, v = u * cos_t + v * sin_t, -u * sin_t + v * cos_t
        if a or b:
            d = 1.0 - a * v - b * u
            if d <= 0.05:
                d = 0.05
            u, v = u / d, v / d
        if kl:
            f = 1.0 + kl * (u * u + v * v)
            u, v = u * f, v * f
        return u * s + cx, v * s + cy

    return mapper


def _boundary(w: int, h: int, n: int = 48):
    for i in range(n + 1):
        t = i / n
        yield t * w, 0.0
        yield t * w, float(h)
        yield 0.0, t * h
        yield float(w), t * h


def crop_scale(size: tuple[int, int], mapper) -> float:
    """出力の縁がすべて元画像の内側に入る、いちばん大きい拡大率(1 以下)を二分探索で求める。"""
    w, h = size
    pts = list(_boundary(w, h))

    def inside(k: float) -> bool:
        for x, y in pts:
            sx, sy = mapper(x, y, k)
            # 画素の中心は縁から半画素内側、なめらかに補間するので周りの画素も使う → 1.5 画素の余裕
            if sx < 1.5 or sy < 1.5 or sx > w - 1.5 or sy > h - 1.5:
                return False
        return True

    if inside(1.0):
        return 1.0
    if not inside(lo := 0.05):
        return lo
    hi = 1.0
    for _ in range(24):
        mid = (lo + hi) / 2
        if inside(mid):
            lo = mid
        else:
            hi = mid
    return lo


def _mesh(size: tuple[int, int], mapper, k: float):
    w, h = size
    nx = min(GRID, max(1, w // 8))
    ny = min(GRID, max(1, h // 8))
    xs = [round(i * w / nx) for i in range(nx + 1)]
    ys = [round(j * h / ny) for j in range(ny + 1)]
    pts = {(i, j): mapper(xs[i], ys[j], k) for i in range(nx + 1) for j in range(ny + 1)}
    out = []
    for j in range(ny):
        for i in range(nx):
            if xs[i] == xs[i + 1] or ys[j] == ys[j + 1]:
                continue
            nw, sw, se, ne = pts[i, j], pts[i, j + 1], pts[i + 1, j + 1], pts[i + 1, j]
            out.append(((xs[i], ys[j], xs[i + 1], ys[j + 1]), (*nw, *sw, *se, *ne)))
    return out


def correct(im: Image.Image, alpha: Image.Image | None, *, angle_tenths: int = 0, keystone_v: int = 0,
            keystone_h: int = 0, lens: int = 0, auto_crop: bool = True):
    """補正した (画像, アルファ) を返す。大きさは元と同じ。

    auto_crop が偽のときは、外側の空いたところを黒(アルファがあれば透明)で埋める。
    """
    if not is_active(angle_tenths, keystone_v, keystone_h, lens):
        return im, alpha
    mapper = make_mapper(im.size, angle_tenths, keystone_v, keystone_h, lens)
    k = crop_scale(im.size, mapper) if auto_crop else 1.0
    mesh = _mesh(im.size, mapper, k)
    fill = (0,) * len(im.getbands())
    im = im.transform(im.size, Image.Transform.MESH, mesh, Image.Resampling.BICUBIC, fillcolor=fill)
    if alpha is not None:
        alpha = alpha.transform(alpha.size, Image.Transform.MESH, mesh, Image.Resampling.BICUBIC, fillcolor=0)
    return im, alpha
