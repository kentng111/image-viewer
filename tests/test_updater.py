"""自動更新(imgviewer/updater.py)のテスト。ネットワークには接続しない。

python tests/test_updater.py
"""
import hashlib
import io
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from imgviewer import DEFAULT_REPO, __version__, updater  # noqa: E402


def test_versions():
    assert updater.parse_version("v0.17.0") == (0, 17, 0)
    assert updater.is_newer("v0.2.0", "0.1.9")
    assert updater.is_newer("0.10.0", "0.9.0")            # 文字の比較ではなく数の比較
    assert not updater.is_newer("v0.1.0", "0.1.0")
    assert not updater.is_newer("v0.0.9", "0.1.0")


def test_repo():
    assert updater.normalize_repo("kentng111/image-viewer") == "kentng111/image-viewer"
    assert updater.normalize_repo("https://github.com/kentng111/image-viewer.git") == "kentng111/image-viewer"
    assert updater.normalize_repo("https://github.com/kentng111/image-viewer/releases") == "kentng111/image-viewer"
    assert updater.normalize_repo("bad repo") == ""
    assert updater.normalize_repo(DEFAULT_REPO) == DEFAULT_REPO


def test_url_guard():
    updater._check_url("https://github.com/x/y/releases/download/v1/a.zip")
    updater._check_url("https://objects.githubusercontent.com/abc")
    for bad in ("http://github.com/x", "https://evil.example.com/a.zip", "https://github.com.evil.com/a"):
        try:
            updater._check_url(bad)
        except updater.UpdateError:
            continue
        raise AssertionError(bad)


def test_parse_release():
    rel = {"tag_name": "v99.0.0", "body": "変更点",
           "assets": [{"name": "other.txt", "browser_download_url": "https://github.com/o"},
                      {"name": "ImageViewer-99.0.0-win64.zip", "size": 10,
                       "browser_download_url": "https://github.com/z"},
                      {"name": "ImageViewer-99.0.0-win64.zip.sha256",
                       "browser_download_url": "https://github.com/s"}]}
    info = updater.parse_release(rel)
    assert info["version"] == "99.0.0" and info["newer"] and info["url"].endswith("/z")
    assert info["sha_url"].endswith("/s") and info["notes"] == "変更点"
    rel["tag_name"] = "v" + __version__
    assert not updater.parse_release(rel)["newer"]
    try:
        updater.parse_release({"tag_name": "v1", "assets": []})
    except updater.UpdateError:
        pass
    else:
        raise AssertionError("zip なしでエラーにならない")


class _Resp(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _make_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("ImageViewer-9.9.9/ImageViewer/ImageViewer.exe", b"exe")
        z.writestr("ImageViewer-9.9.9/ImageViewer/_internal/x.dll", b"dll")
        z.writestr("ImageViewer-9.9.9/install.bat", b"rem")
    return buf.getvalue()


def test_download_and_prepare():
    data = _make_zip()
    sha = hashlib.sha256(data).hexdigest()
    orig = updater._open
    try:
        for good in (True, False):
            updater._open = lambda url, accept=None: _Resp(data if url.endswith(".zip")
                                                           else (sha if good else "0" * 64).encode())
            info = {"url": "https://github.com/a.zip", "sha_url": "https://github.com/a.zip.sha256", "size": 0}
            with tempfile.TemporaryDirectory() as work:
                seen = []
                try:
                    z = updater.download(info, work, lambda a, b: seen.append((a, b)))
                except updater.UpdateError:
                    assert not good, "正しいチェックサムでエラーになった"
                    continue
                assert good, "壊れたファイルを通してしまった"
                assert seen and seen[-1][0] == len(data)
                new = updater.prepare(z, work)
                assert os.path.isfile(os.path.join(new, "ImageViewer.exe"))
                assert os.path.basename(new) == "ImageViewer"
    finally:
        updater._open = orig


def test_prepare_rejects_zip_slip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil.exe", b"x")
    with tempfile.TemporaryDirectory() as work:
        p = os.path.join(work, "u.zip")
        Path(p).write_bytes(buf.getvalue())
        try:
            updater.prepare(p, work)
        except updater.UpdateError:
            return
    raise AssertionError("zip の外へ書き出す名前を通してしまった")


def test_swap_script_ascii():
    updater.SWAP_PS1.encode("ascii")
    assert "ImageViewer.exe" in updater.SWAP_PS1
    assert updater.app_dir() is None            # ソース実行では入れ替えない


def test_check_uses_api():
    calls = []
    rel = {"tag_name": "v0.0.1", "assets": [{"name": "ImageViewer-0.0.1-win64.zip",
                                              "browser_download_url": "https://github.com/z"}]}
    orig = updater._open
    try:
        def fake(url, accept=None):
            calls.append(url)
            return _Resp(json.dumps(rel).encode())
        updater._open = fake
        info = updater.check("https://github.com/kentng111/image-viewer")
        assert calls == ["https://api.github.com/repos/kentng111/image-viewer/releases/latest"]
        assert not info["newer"]
    finally:
        updater._open = orig


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests passed")
