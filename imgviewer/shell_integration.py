"""エクスプローラーの右クリックに「Image Viewer で開く」を出す(HKEY_CURRENT_USER のみ、管理者権限不要)。

登録先(どれも Software\\Classes の下):
  Directory\\shell\\ImageViewer             フォルダを右クリック            → "%1"
  Directory\\Background\\shell\\ImageViewer  フォルダの中の何もない所を右クリック → "%V"
  SystemFileAssociations\\image\\shell\\ImageViewer  画像ファイルを右クリック  → "%1"
Windows 11 では「その他のオプションを確認」(Shift+右クリック)の中に出る。
テストでは `classes_root` に別の場所を渡し、本物の設定には書かない。
"""
from __future__ import annotations

import os
import sys

KEY = "ImageViewer"
LABEL = "Image Viewer で開く"
CLASSES = r"Software\Classes"
TARGETS = (                      # (登録先, コマンドに渡す引数)
    (r"Directory\shell", "%1"),
    (r"Directory\Background\shell", "%V"),
    (r"SystemFileAssociations\image\shell", "%1"),
)


def app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def launch_parts() -> tuple[str, str, str]:
    """(起動するプログラム, 先頭の引数, アイコン)。exe 化前は pythonw + main.py。"""
    if getattr(sys, "frozen", False):
        return sys.executable, "", sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    return pyw, f'"{os.path.join(app_dir(), "main.py")}"', os.path.join(app_dir(), "assets", "app.ico")


def command_for(arg: str) -> str:
    prog, first, _ico = launch_parts()
    return " ".join(x for x in (f'"{prog}"', first, f'"{arg}"') if x)


def _keys(classes_root: str) -> list[tuple[str, str]]:
    return [(rf"{classes_root}\{base}\{KEY}", arg) for base, arg in TARGETS]


def is_registered(classes_root: str = CLASSES) -> bool:
    """3か所すべてに、いま動いているこのアプリのコマンドで登録されていれば True。"""
    if sys.platform != "win32":
        return False
    import winreg
    try:
        for key, arg in _keys(classes_root):
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key + r"\command") as k:
                if winreg.QueryValueEx(k, "")[0] != command_for(arg):
                    return False
        return True
    except OSError:
        return False


def is_partly_registered(classes_root: str = CLASSES) -> bool:
    """どこか1か所でも登録が残っているか(別の場所の古い exe の登録を含む)。"""
    if sys.platform != "win32":
        return False
    import winreg
    for key, _arg in _keys(classes_root):
        try:
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, key).Close()
            return True
        except OSError:
            continue
    return False


def register(classes_root: str = CLASSES) -> None:
    import winreg
    hk = winreg.HKEY_CURRENT_USER
    _prog, _first, icon = launch_parts()
    for key, arg in _keys(classes_root):
        with winreg.CreateKey(hk, key) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, LABEL)
            winreg.SetValueEx(k, "MUIVerb", 0, winreg.REG_SZ, LABEL)
            if icon and os.path.exists(icon):
                winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, icon)
        with winreg.CreateKey(hk, key + r"\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, command_for(arg))
    _notify(classes_root)


def unregister(classes_root: str = CLASSES) -> None:
    import winreg
    for key, _arg in _keys(classes_root):
        _delete_tree(winreg.HKEY_CURRENT_USER, key)
    _notify(classes_root)


def _delete_tree(root, path: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _delete_tree(root, rf"{path}\{sub}")
        winreg.DeleteKey(root, path)
    except OSError:
        pass


def _notify(classes_root: str) -> None:
    """エクスプローラーに変更を知らせる(テスト用の場所なら何もしない)。"""
    if classes_root != CLASSES:
        return
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception:
        pass
