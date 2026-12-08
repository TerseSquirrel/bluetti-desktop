"""Keep one copy of the app running per user.

The first instance listens on a local socket (a Unix socket, or a named pipe
on Windows). A later instance connects to it, asks it to show its window, and
exits, so it never opens a second Bluetooth connection to the station.
"""

from __future__ import annotations

import getpass
import re

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SHOW = b"show\n"


def server_name(app_id: str = "bluetti-desktop") -> str:
    """Per-user name: named pipes on Windows are shared by every user."""
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    return f"{app_id}-{re.sub(r'[^A-Za-z0-9_.-]', '_', user)}"


class SingleInstance(QObject):
    activated = Signal()  # another instance asked us to show the window

    def __init__(self, name: str | None = None, parent: QObject | None = None):
        super().__init__(parent)
        self.name = name or server_name()
        self._server: QLocalServer | None = None

    def notify_running(self, timeout_ms: int = 500) -> bool:
        """True if another instance is running; it has been asked to show itself."""
        sock = QLocalSocket()
        sock.connectToServer(self.name)
        if not sock.waitForConnected(timeout_ms):
            return False
        sock.write(SHOW)
        sock.waitForBytesWritten(timeout_ms)
        sock.disconnectFromServer()
        return True

    def listen(self) -> bool:
        """Become the running instance. False if the socket can't be created."""
        server = QLocalServer(self)
        server.setSocketOptions(QLocalServer.UserAccessOption)
        if not server.listen(self.name):
            # A crashed instance can leave its Unix socket behind; nobody
            # answered on it above, so it's stale.
            QLocalServer.removeServer(self.name)
            if not server.listen(self.name):
                return False
        server.newConnection.connect(self._on_connection)
        self._server = server
        return True

    def _on_connection(self) -> None:
        while self._server and self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._on_message(s))
            sock.disconnected.connect(sock.deleteLater)
            if sock.bytesAvailable():
                self._on_message(sock)

    def _on_message(self, sock: QLocalSocket) -> None:
        if bytes(sock.readAll()).strip() == SHOW.strip():
            self.activated.emit()
