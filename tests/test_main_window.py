"""Main window behaviour that doesn't need a station."""

import pytest
from PySide6.QtCore import QSettings, QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from bluetti_monitor.monitor import State


@pytest.fixture
def window(monkeypatch):
    QStandardPaths.setTestModeEnabled(True)  # keep real settings and history untouched
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    from bluetti_monitor.monitor import StationMonitor
    from bluetti_monitor.ui.main_window import MainWindow

    settings = QSettings("bluetti-monitor-test", "Main Window Test")
    settings.clear()
    monitor = StationMonitor()
    win = MainWindow(monitor, settings)

    class FakeTray:  # the offscreen platform has no tray
        def setIcon(self, *a): pass
        def setToolTip(self, *a): pass

    if win.tray is None:
        win.tray = FakeTray()
        win.tray_status = type("FakeAction", (), {"setText": lambda self, t: None})()
    quits = []
    monkeypatch.setattr(QApplication, "quit", lambda *a: quits.append(True))
    win.quits = quits
    win.show()
    yield win
    win.hide()
    settings.clear()
    monitor.shutdown()


def close_answering(win, button_text: str) -> None:
    def answer():
        app = QApplication.instance()
        box = next(w for w in app.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible())
        next(b for b in box.buttons() if b.text() == button_text).click()

    QTimer.singleShot(50, answer)
    win.close()


def test_first_close_quit_really_quits(window):
    close_answering(window, "Quit")
    assert window.quits == [True]
    assert window.settings.value("ui/tray_notice_shown", False, type=bool)


def test_first_close_keep_running_hides(window):
    close_answering(window, "Keep Running")
    assert window.quits == []
    assert not window.isVisible()
    window.show()
    window.close()  # no notice the second time
    assert not window.isVisible() and window.quits == []


def test_long_status_is_wrapped_not_repeated(window):
    message = ("Can't find your station. Make sure it's on, in range, "
               "and not connected to the BLUETTI phone app.")
    window._on_state(State.ERROR, message)
    assert window.subtitle.text() == message and window.subtitle.wordWrap()
    assert window.footer_text.text() == "Not connected"
    assert window.footer_text.toolTip() == message
