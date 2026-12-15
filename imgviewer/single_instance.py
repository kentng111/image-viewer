"""二重起動の防止: 2回目の起動は、開くフォルダ・画像を起動中のウィンドウに渡して終了する(k_pdf-viewer を簡略化)。

- 最初に起動したウィンドウが、ユーザーごとの名前で待ち受ける(`InstanceServer`)
- 2回目は `send_to_running(paths)` でパスの一覧(JSON)を送る。届けば True → そのプロセスは終わる
- 空の一覧でも送る(既存のウィンドウを前に出すだけ)
- 設定 `single_instance`(既定 true)を false にするか、`--new-window` を付けると、別のウィンドウで起動する
"""
from __future__ import annotations

import getpass
import hashlib
import json

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

NEW_WINDOW_ARG = "--new-window"


def server_name(suffix: str = "") -> str:
    """ユーザーごとの待ち受け名。環境変数 IMGVIEWER_INSTANCE があれば付け足す(テストで本物と分ける)。"""
    import os
    user = hashlib.sha1(getpass.getuser().encode("utf-8", "replace")).hexdigest()[:10]
    return f"imageviewer-{user}{os.environ.get('IMGVIEWER_INSTANCE', '')}{suffix}"


def enabled(settings) -> bool:
    return str(settings.value("single_instance", "true")).lower() != "false"


def _allow_foreground() -> None:
    try:  # 既存ウィンドウが前面に出られるよう許可する(Windows のフォーカス制限対策)
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except Exception:
        pass


def is_running(name: str | None = None) -> bool:
    """待ち受けているウィンドウがあるか(何も送らない)。"""
    sock = QLocalSocket()
    sock.connectToServer(name or server_name())
    if not sock.waitForConnected(500):
        return False
    sock.disconnectFromServer()
    if sock.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        sock.waitForDisconnected(1000)
    return True


def send_to_running(paths: list[str], name: str | None = None) -> bool:
    """起動中のウィンドウがあればパスを渡して True。なければ False。"""
    sock = QLocalSocket()
    sock.connectToServer(name or server_name())
    if not sock.waitForConnected(500):
        return False
    _allow_foreground()
    sock.write(json.dumps({"paths": list(paths)}, ensure_ascii=False).encode("utf-8"))
    sock.flush()
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    if sock.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        sock.waitForDisconnected(1000)
    return True


class InstanceServer(QObject):
    """最初のウィンドウ側。届いたパスの一覧を pathsReceived で知らせる(空の一覧 = 前に出すだけ)。"""
    pathsReceived = Signal(list)

    def __init__(self, parent=None, name: str | None = None):
        super().__init__(parent)
        self.name = name or server_name()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        QLocalServer.removeServer(self.name)        # 前回落ちたときの残りを消す
        self.ok = self.server.listen(self.name)
        self.server.newConnection.connect(self._on_connection)

    def _on_connection(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            buf = bytearray()
            sock.readyRead.connect(lambda s=sock, b=buf: b.extend(bytes(s.readAll())))
            sock.disconnected.connect(lambda s=sock, b=buf: self._finish(s, b))

    def _finish(self, sock: QLocalSocket, buf: bytearray):
        buf.extend(bytes(sock.readAll()))
        sock.deleteLater()
        if not buf:               # is_running() の確認だけ
            return
        try:
            data = json.loads(buf.decode("utf-8")) if buf else {}
        except ValueError:
            data = {}
        paths = data.get("paths", []) if isinstance(data, dict) else []
        self.pathsReceived.emit([p for p in paths if isinstance(p, str)])

    def close(self):
        self.server.close()
