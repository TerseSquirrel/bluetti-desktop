import sys
import time
import uuid

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtNetwork import QLocalServer

from bluetti_monitor.single_instance import SingleInstance, server_name


@pytest.fixture
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def name():
    n = f"bluetti-monitor-test-{uuid.uuid4().hex[:8]}"
    yield n
    QLocalServer.removeServer(n)


def pump(app, until, seconds=3.0):
    deadline = time.time() + seconds
    while not until() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)


def test_nothing_running(app, name):
    assert SingleInstance(name).notify_running(timeout_ms=200) is False


@pytest.mark.xfail(sys.platform == "win32", strict=False,
                   reason="named pipe: the SHOW message is lost when both ends share one process. "
                          "A real second launch (two processes) on Windows works, checked by hand 2026-12-10.")
def test_second_instance_shows_the_first(app, name):
    first = SingleInstance(name)
    assert first.listen()
    shown = []
    first.activated.connect(lambda: shown.append(True))

    assert SingleInstance(name).notify_running() is True
    pump(app, lambda: shown)
    assert shown == [True]


def test_stale_socket_is_replaced(app, name):
    dead = QLocalServer()
    assert dead.listen(name)
    dead.close()  # leaves nothing listening, like a crashed instance
    first = SingleInstance(name)
    assert SingleInstance(name).notify_running(timeout_ms=200) is False
    assert first.listen()


def test_server_name_is_per_user():
    n = server_name()
    assert n.startswith("bluetti-monitor-") and len(n) > len("bluetti-monitor-")
    assert "/" not in n and "\\" not in n
