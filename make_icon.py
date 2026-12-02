"""assets/app.ico を生成する(ショートカット用アイコン)。アプリのウィンドウアイコンと同じ絵。"""
import io
import os
import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).parent))
from imgviewer.icons import draw_app_icon  # noqa: E402


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    draw_app_icon(256).save(buf, "PNG")
    im = Image.open(io.BytesIO(bytes(buf.data()))).convert("RGBA")
    out = Path(__file__).parent / "assets" / "app.ico"
    out.parent.mkdir(exist_ok=True)
    im.save(out, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(out)


if __name__ == "__main__":
    main()
