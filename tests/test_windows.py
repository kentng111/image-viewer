"""Windows 連携のテスト: 右クリック登録(テスト用のレジストリの場所)と二重起動防止。画面は出さない(offscreen)。

python tests/test_windows.py
"""
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["IMGVIEWER_INI"] = os.path.join(tempfile.mkdtemp(), "t.ini")
os.environ["IMGVIEWER_DATA"] = tempfile.mkdtemp()      # グループ・ラベルの保存先も本物と分ける
os.environ["IMGVIEWER_INSTANCE"] = "-test-" + uuid.uuid4().hex[:8]     # 本物の起動中アプリとは別の名前
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from imgviewer import shell_integration as si  # noqa: E402
from imgviewer import single_instance  # noqa: E402

TEST_ROOT = r"Software\ImageViewerAppTest\Classes"      # 本物の Software\Classes には書かない


def _cleanup_registry():
    import winreg
    si._delete_tree(winreg.HKEY_CURRENT_USER, r"Software\ImageViewerAppTest")


def test_shell_register():
    import winreg
    _cleanup_registry()
    try:
        assert not si.is_registered(TEST_ROOT) and not si.is_partly_registered(TEST_ROOT)
        si.register(TEST_ROOT)
        assert si.is_registered(TEST_ROOT)
        for base, arg in si.TARGETS:
            key = rf"{TEST_ROOT}\{base}\{si.KEY}"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                assert winreg.QueryValueEx(k, "")[0] == si.LABEL
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key + r"\command") as k:
                cmd = winreg.QueryValueEx(k, "")[0]
            assert cmd.endswith(f'"{arg}"') and "main.py" in cmd, cmd     # ソース実行では pythonw + main.py
        # 古い場所の登録(コマンドが違う)は「一部登録」扱い
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"{TEST_ROOT}\Directory\shell\{si.KEY}\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, '"C:\\old\\ImageViewer.exe" "%1"')
        assert not si.is_registered(TEST_ROOT) and si.is_partly_registered(TEST_ROOT)
        si.unregister(TEST_ROOT)
        assert not si.is_partly_registered(TEST_ROOT)
    finally:
        _cleanup_registry()
    # 本物の場所の登録状態はテストで変わらない(読むだけ)
    si.is_registered()


def test_settings_tab():
    from imgviewer.appsettings import app_settings
    from imgviewer.mainwindow import MainWindow
    from imgviewer.settings_dialog import SettingsDialog
    _cleanup_registry()
    w = MainWindow()
    SettingsDialog.SHELL_ROOT = TEST_ROOT
    try:
        d = SettingsDialog(w.prefs, w.registry(), w)
        assert "登録されていません" in d.shell_state.text() and not d.b_shell_unreg.isEnabled()
        d.b_shell_reg.click()
        assert "登録しました" in d.shell_state.text() and si.is_registered(TEST_ROOT)
        assert d.b_shell_unreg.isEnabled()
        d.b_shell_unreg.click()
        assert "解除しました" in d.shell_state.text() and not si.is_partly_registered(TEST_ROOT)
        assert d.single.isChecked()
        d.single.setChecked(False)
        assert not single_instance.enabled(app_settings())
        d.single.setChecked(True)
        assert single_instance.enabled(app_settings())
    finally:
        SettingsDialog.SHELL_ROOT = None
        _cleanup_registry()
        w.close()


def test_receive_paths():
    from imgviewer.mainwindow import MainWindow
    w = MainWindow()
    with tempfile.TemporaryDirectory() as d:
        sub = Path(d) / "フォルダ"
        sub.mkdir()
        w.receive_paths([str(sub), str(Path(d) / "ない")])
        tabs = [w.strip.tabs.tabData(i) for i in range(w.strip.tabs.count())]
        assert str(sub) in tabs, tabs
        n = len(tabs)
        w.receive_paths([str(sub)])                      # 同じフォルダは増やさない
        assert w.strip.tabs.count() == n
    w.close()


def _wait(cond, sec, events=True):
    """cond が真になるまで待つ。events=False は、この中で Qt のイベントを回さない
    (別プロセスの起動待ちで回すと、前のテストの残りのイベントと絡んで止まることがあった)。"""
    end = time.time() + sec
    while time.time() < end:
        if events:
            app.processEvents()
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_server_roundtrip():
    got = []
    srv = single_instance.InstanceServer()
    srv.pathsReceived.connect(got.append)
    assert srv.ok
    code = ("import sys; sys.path.insert(0, sys.argv[1]);"
            "from PySide6.QtCore import QCoreApplication; a = QCoreApplication([]);"
            "from imgviewer import single_instance as s;"
            "print(s.is_running(), s.send_to_running(['C:/写真/a.jpg', 'D:/b']))")
    p = subprocess.Popen([sys.executable, "-c", code, str(ROOT)], stdout=subprocess.PIPE, text=True,
                         encoding="utf-8")
    assert _wait(lambda: got, 15), "届かなかった"
    out = p.communicate(timeout=15)[0].strip()
    assert out == "True True", out
    assert got == [["C:/写真/a.jpg", "D:/b"]], got           # is_running() の確認では何も起きない
    srv.close()


def test_second_launch():
    """main.py を本当に2回起動: 2回目はすぐ終わり、--new-window はウィンドウとして残る。"""
    env = dict(os.environ)
    env["IMGVIEWER_INSTANCE"] = "-test-" + uuid.uuid4().hex[:8]
    main = str(ROOT / "main.py")
    first = subprocess.Popen([sys.executable, main], env=env)
    try:
        os.environ["IMGVIEWER_INSTANCE"], saved = env["IMGVIEWER_INSTANCE"], os.environ["IMGVIEWER_INSTANCE"]
        try:
            assert _wait(lambda: single_instance.is_running(), 40, events=False), "1つ目が待ち受けを始めない"
        finally:
            os.environ["IMGVIEWER_INSTANCE"] = saved
        t = time.time()
        second = subprocess.run([sys.executable, main, str(ROOT)], env=env, timeout=60)
        assert second.returncode == 0 and time.time() - t < 30
        assert first.poll() is None, "1つ目が終わってしまった"
        third = subprocess.Popen([sys.executable, main, "--new-window"], env=env)
        time.sleep(8)
        alive = third.poll() is None
        third.kill()
        assert alive, "--new-window なのにすぐ終わった"
    finally:
        first.kill()


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
            print("ok", name)
    print(f"{n} tests passed")
