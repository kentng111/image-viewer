import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import piexif
from PIL import Image

from imgviewer import formats  # noqa: F401  (HEIF 登録)
from imgviewer.ops import EditParams, MetaParams, OutputParams, process_file, read_metadata, get_date_taken
from imgviewer.rename import RenameOptions, build_plans, apply_plans, undo_renames


def make_samples(d: Path):
    exif = piexif.dump({"0th": {piexif.ImageIFD.Make: b"TestCam"},
                        "Exif": {piexif.ExifIFD.DateTimeOriginal: b"2024:05:01 10:00:00"}})
    Image.new("RGB", (400, 300), (200, 80, 40)).save(d / "a photo 1.JPG", exif=exif)
    Image.new("RGB", (320, 240), (40, 80, 200)).save(d / "b.png")
    Image.new("RGBA", (100, 100), (0, 255, 0, 128)).save(d / "c.webp")
    frames = [Image.new("RGB", (50, 50), c) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    frames[0].save(d / "anim.gif", save_all=True, append_images=frames[1:], duration=100, loop=0)
    import pillow_heif
    pillow_heif.from_pillow(Image.new("RGB", (64, 64), (10, 200, 10))).save(d / "h.heic")


def test_all():
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        make_samples(d)
        files = sorted(formats.list_images(d))
        assert len(files) == 5, files

        # 編集 + 別名保存(JPEG は EXIF 保持)
        e = EditParams(brightness=30, saturation=-50, hue=40, rotate=90, grayscale=False)
        r = process_file(d / "a photo 1.JPG", e, MetaParams(artist="Me"), OutputParams(mode="suffix"))
        assert r.ok, r.message
        with Image.open(r.dest) as im:
            assert im.size == (300, 400)
            ex = piexif.load(im.info["exif"])
            assert ex["0th"][piexif.ImageIFD.Artist] == b"Me"
            assert ex["0th"][piexif.ImageIFD.Make] == b"TestCam"

        # JPEG メタのみ → 無劣化(ピクセル同一)
        r = process_file(d / "a photo 1.JPG", EditParams(), MetaParams(copyright="(c) X", remove_gps=True),
                         OutputParams(mode="folder", folder_name="meta"))
        assert r.ok, r.message
        a = Image.open(d / "a photo 1.JPG").tobytes()
        b = Image.open(r.dest).tobytes()
        assert a == b

        # 全メタ削除
        r = process_file(d / "a photo 1.JPG", EditParams(), MetaParams(strip_all=True),
                         OutputParams(mode="folder", folder_name="strip"))
        assert get_date_taken(r.dest) is None

        # 日付設定(連番ずらし)
        r = process_file(d / "a photo 1.JPG", EditParams(), MetaParams(
            date_mode="set", date_value=datetime(2020, 1, 1, 0, 0, 0), date_step_sec=60),
            OutputParams(mode="folder", folder_name="dt"), index=2)
        assert get_date_taken(r.dest) == datetime(2020, 1, 1, 0, 2, 0)

        # PNG / WEBP(アルファ) / GIF(アニメ) / HEIC
        for n in ("b.png", "c.webp", "anim.gif", "h.heic"):
            r = process_file(d / n, EditParams(contrast=20, flip_h=True, resize_mode="percent", resize_value=50),
                             MetaParams(description="desc"), OutputParams(mode="folder", folder_name="o"))
            assert r.ok, (n, r.message)
        with Image.open(d / "o" / "anim.gif") as g:
            assert g.n_frames == 3 and g.size == (25, 25)
        with Image.open(d / "o" / "c.webp") as w:
            assert w.mode == "RGBA"

        # 形式変換
        r = process_file(d / "c.webp", EditParams(), MetaParams(), OutputParams(mode="suffix", convert_to=".jpg"))
        assert r.ok and r.dest.suffix == ".jpg"

        # 上書き + バックアップ
        before = (d / "b.png").stat().st_size
        r = process_file(d / "b.png", EditParams(invert=True), MetaParams(), OutputParams(mode="overwrite"))
        assert r.ok and (d / "_backup" / "b.png").stat().st_size == before
        assert not list(d.glob("tmp*"))

        # メタ読み取り
        rows = dict(read_metadata(d / "a photo 1.JPG"))
        assert rows["Make"] == "TestCam"

        # リネーム
        imgs = formats.list_images(d)
        plans = build_plans(imgs, RenameOptions(pattern="trip_{date:%Y%m%d}_{n}", padding=2, case="lower"))
        assert all(p.status == "ok" for p in plans), [(p.new_name, p.status) for p in plans]
        done = apply_plans(plans)
        assert (d / "trip_20240501_01.jpg").exists() or any("trip_20240501" in p.name for p in d.iterdir())
        undo_renames(done)
        assert (d / "a photo 1.JPG").exists() and (d / "b.png").exists()

        # 重複検出 / 入れ替え
        plans = build_plans(imgs, RenameOptions(pattern="same"))
        assert any(p.status == "conflict" for p in plans)
        swap = build_plans([d / "b.png", d / "c.webp"], RenameOptions(pattern="{n}", start=1, padding=1))
        apply_plans(swap)
        # 正規表現 / 連番ずらし
        p2 = build_plans([d / "1.png", d / "2.webp"], RenameOptions(pattern="{n}", start=2, padding=1))
        assert [p.new_name for p in p2] == ["2.png", "3.webp"] and all(p.status == "ok" for p in p2)
        apply_plans(p2)
        assert (d / "2.png").exists() and (d / "3.webp").exists()
        p3 = build_plans([d / "2.png"], RenameOptions(find=r"(\d)", replace=r"x\1", use_regex=True))
        assert p3[0].new_name == "x2.png"
        p4 = build_plans([d / "2.png"], RenameOptions(find="(", use_regex=True))
        assert p4[0].status == "invalid"

        # ナンバリング(接尾辞・形式・範囲)
        fs = [d / "x1.png", d / "x2.png", d / "x3.png", d / "x4.png"]
        for f in fs:
            f.write_bytes(b"")
        o = RenameOptions(num_enabled=True, num_style="hira", num_sep="-", start=3, range_from=2, range_to=3)
        pl = build_plans(fs, o)
        assert [x.new_name for x in pl] == ["x1.png", "x2-う.png", "x3-え.png", "x4.png"], [x.new_name for x in pl]
        o = RenameOptions(prefix="旅", suffix="_", num_enabled=True, num_pos="prefix", num_style="circled", num_sep="")
        assert build_plans(fs[:2], o)[1].new_name == "②旅x2_.png"
        o = RenameOptions(pattern="{n}", num_pattern="0##")
        assert build_plans(fs[:1], o)[0].new_name == "001.png"
        o = RenameOptions(num_enabled=True, num_pos="replace", num_style="digits", num_pattern="#")
        assert [x.new_name for x in build_plans(fs[:3], o)] == ["1.png", "2.png", "3.png"]


if __name__ == "__main__":
    test_all()
    print("core OK")
