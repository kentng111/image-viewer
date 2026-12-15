"""一括編集の設定(プリセット)。見た目・メタデータ・保存方法をまとめて名前を付けて保存する。

設定 `edit_presets` に JSON で保存: {名前: {"edit": {...}, "meta": {...}, "out": {...}}}。
以前の形式(見た目だけの平らな辞書)も読める。撮影日時の書き換えは毎回変わるので保存しない。
"""
from __future__ import annotations

import json
from dataclasses import asdict, fields

from .ops import EditParams, MetaParams, OutputParams

META_KEYS = ("strip_all", "remove_gps", "artist", "copyright", "description", "software", "user_comment")
OUT_KEYS = tuple(f.name for f in fields(OutputParams))


def _pick(cls, d: dict, keys=None):
    names = {f.name for f in fields(cls)}
    keys = set(keys) & names if keys else names
    return cls(**{k: v for k, v in (d or {}).items() if k in keys})


def load_all(settings) -> dict[str, dict]:
    try:
        raw = json.loads(settings.value("edit_presets", "{}") or "{}")
    except (ValueError, TypeError):
        return {}
    out = {}
    for name, v in (raw.items() if isinstance(raw, dict) else []):
        if not isinstance(v, dict):
            continue
        out[name] = v if "edit" in v else {"edit": v}       # 古い形式
    return out


def save_all(settings, presets: dict[str, dict]):
    settings.setValue("edit_presets", json.dumps(presets, ensure_ascii=False))


def make(edit: EditParams, meta: MetaParams | None, out: OutputParams | None) -> dict:
    d = {"edit": asdict(edit)}
    if meta is not None:
        m = asdict(meta)
        d["meta"] = {k: m[k] for k in META_KEYS}
    if out is not None:
        d["out"] = asdict(out)
    return d


def to_params(d: dict) -> tuple[EditParams, MetaParams, OutputParams | None]:
    edit = _pick(EditParams, d.get("edit"))
    meta = _pick(MetaParams, d.get("meta"), META_KEYS)
    out = _pick(OutputParams, d["out"]) if "out" in d else None
    return edit, meta, out


def describe(d: dict) -> str:
    """確認画面に出す、設定の短い説明。"""
    edit, meta, out = to_params(d)
    parts = []
    e = asdict(edit)
    base = asdict(EditParams())
    names = {"brightness": "明度", "contrast": "コントラスト", "saturation": "彩度", "sharpness": "シャープネス",
             "hue": "色相", "temperature": "色温度", "grayscale": "白黒", "sepia": "セピア", "invert": "反転",
             "auto_contrast": "自動コントラスト", "rotate": "回転", "flip_h": "左右反転", "flip_v": "上下反転",
             "keystone_v": "縦のあおり", "keystone_h": "横のあおり", "lens": "レンズのゆがみ"}
    if edit.angle:
        parts.append(f"角度 {edit.angle / 10:+.1f}°")
    for k, label in names.items():
        if e.get(k) != base.get(k):
            v = e[k]
            parts.append(label if isinstance(v, bool) else f"{label} {v:+d}" if isinstance(v, int) and k != "rotate"
                         else f"{label} {v}°")
    if not edit.auto_crop and (edit.angle or edit.keystone_v or edit.keystone_h or edit.lens):
        parts.append("補正の角を切らない")
    if edit.resize_mode and edit.resize_mode != "none":
        parts.append(f"{edit.resize_value}% に縮小・拡大" if edit.resize_mode == "percent"
                     else f"長い辺を {edit.resize_value}px に")
    if meta.strip_all:
        parts.append("メタデータをすべて削除")
    elif meta.remove_gps:
        parts.append("位置情報を削除")
    for k, label in (("artist", "作者"), ("copyright", "著作権"), ("description", "説明"),
                     ("software", "ソフトウェア"), ("user_comment", "コメント")):
        if getattr(meta, k) is not None:
            parts.append(f"{label}を設定")
    if out is not None:
        if out.convert_to:
            parts.append(f"{out.convert_to} に変換(画質 {out.quality})")
        parts.append({"overwrite": "元ファイルを上書き" + ("(_backup へ退避)" if out.backup else "(退避なし)"),
                      "folder": f"サブフォルダ「{out.folder_name}」に保存",
                      "suffix": f"同じフォルダに「{out.suffix}」を付けて保存"}.get(out.mode, out.mode))
    return "、".join(parts) or "(変更なし)"
