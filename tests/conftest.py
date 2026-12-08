import os

import pytest

# Widgets need a QApplication (not a bare QCoreApplication), created before any
# test makes its own; offscreen so the tests run without a display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session", autouse=True)
def qapplication():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])
