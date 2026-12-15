"""imgviewer/__init__.py のバージョンから、exe に埋め込むバージョン情報ファイルを作る。

使い方: python tools/make_version_info.py  ->  build/version_info.txt (build.bat が呼ぶ)
バージョンの書き換えは imgviewer/__init__.py の __version__ だけで済む。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_version() -> str:
    text = open(os.path.join(ROOT, "imgviewer", "__init__.py"), encoding="utf-8").read()
    return re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)


def main() -> None:
    ver = read_version()
    nums = (re.findall(r"\d+", ver) + ["0", "0", "0", "0"])[:4]
    t = ", ".join(nums)
    out = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({t}), prodvers=({t}), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0),
  kids=[
    StringFileInfo([StringTable('041104b0', [
      StringStruct('CompanyName', ''),
      StringStruct('FileDescription', 'Image Viewer'),
      StringStruct('FileVersion', '{ver}'),
      StringStruct('InternalName', 'ImageViewer'),
      StringStruct('OriginalFilename', 'ImageViewer.exe'),
      StringStruct('ProductName', 'Image Viewer'),
      StringStruct('ProductVersion', '{ver}')])]),
    VarFileInfo([VarStruct('Translation', [0x0411, 1200])])
  ]
)
"""
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)
    with open(os.path.join(ROOT, "build", "version_info.txt"), "w", encoding="utf-8") as f:
        f.write(out)
    print(ver)


if __name__ == "__main__":
    main()
