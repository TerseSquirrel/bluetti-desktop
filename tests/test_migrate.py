import sys
import uuid
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from bluetti_monitor.migrate import migrate_data_dir, migrate_settings, old_data_dir


def ini(path: Path) -> QSettings:
    return QSettings(str(path), QSettings.IniFormat)


def test_settings_are_copied_once_and_old_file_removed(tmp_path):
    old_path = tmp_path / "bluetti-desktop" / "Bluetti Desktop.conf"
    old_path.parent.mkdir()
    old = ini(old_path)
    old.setValue("station/address", "B0:81:84:D1:4B:02")
    old.setValue("poll/interval", 5)
    old.sync()
    new = ini(tmp_path / "bluetti-monitor" / "Bluetti Monitor.conf")

    assert migrate_settings(new, old)
    assert new.value("station/address") == "B0:81:84:D1:4B:02"
    assert int(new.value("poll/interval")) == 5
    assert not old_path.exists() and not old_path.parent.exists()
    assert not migrate_settings(new, ini(old_path))  # second run: nothing to do


def test_existing_new_settings_are_never_overwritten(tmp_path):
    old = ini(tmp_path / "old.conf")
    old.setValue("station/address", "old")
    new = ini(tmp_path / "new.conf")
    new.setValue("station/address", "new")
    assert not migrate_settings(new, old)
    assert new.value("station/address") == "new"
    assert old.value("station/address") == "old"


def test_data_dir_moves_with_history(tmp_path):
    old_dir = tmp_path / "bluetti-desktop" / "Bluetti Desktop"
    old_dir.mkdir(parents=True)
    (old_dir / "history.json").write_text("[1, 2]")
    new_dir = tmp_path / "bluetti-monitor" / "Bluetti Monitor"

    assert migrate_data_dir(new_dir, old_dir)
    assert (new_dir / "history.json").read_text() == "[1, 2]"
    assert not old_dir.parent.exists()
    assert not migrate_data_dir(new_dir, old_dir)


def test_data_dir_left_alone_when_new_exists(tmp_path):
    old_dir, new_dir = tmp_path / "old", tmp_path / "new"
    old_dir.mkdir()
    new_dir.mkdir()
    assert not migrate_data_dir(new_dir, old_dir)
    assert old_dir.exists()


def test_old_data_dir_is_derived_from_the_new_one(tmp_path):
    new_dir = tmp_path / "share" / "bluetti-monitor" / "Bluetti Monitor"
    assert old_data_dir(new_dir) == tmp_path / "share" / "bluetti-desktop" / "Bluetti Desktop"


def _native_pair():
    """Native-format settings (plist on macOS, registry on Windows) with fallbacks on, as QSettings() has."""
    tag = uuid.uuid4().hex[:8]
    old = QSettings(f"bluetti-test-old-{tag}", "Old App")
    new = QSettings(f"bluetti-test-new-{tag}", "New App")
    assert old.fallbacksEnabled() and new.fallbacksEnabled()
    return old, new


def test_native_settings_with_fallbacks_migrate_only_our_keys():
    old, new = _native_pair()
    try:
        old.setValue("station/address", "B0:81:84:D1:4B:02")
        old.setValue("ui/start_hidden", True)
        old.sync()

        assert migrate_settings(new, old)
        assert not new.fallbacksEnabled() and not old.fallbacksEnabled()
        assert sorted(new.allKeys()) == ["station/address", "ui/start_hidden"]
        assert new.value("station/address") == "B0:81:84:D1:4B:02"
        assert old.allKeys() == []
    finally:
        new.clear()
        new.sync()
        old.clear()
        old.sync()


@pytest.mark.skipif(sys.platform != "win32", reason="registry keys exist only on Windows")
def test_windows_registry_keys_are_removed():
    import winreg

    old, new = _native_pair()
    org, app = old.organizationName(), old.applicationName()
    try:
        old.setValue("station/address", "B0:81:84:D1:4B:02")
        old.sync()
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\{org}\{app}").Close()  # exists before

        assert migrate_settings(new, old)
        for sub in (rf"Software\{org}\{app}", rf"Software\{org}"):
            with pytest.raises(FileNotFoundError):
                winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub)
    finally:
        new.clear()
        new.sync()
        for sub in (rf"Software\{new.organizationName()}\{new.applicationName()}",
                    rf"Software\{new.organizationName()}"):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except OSError:
                pass
