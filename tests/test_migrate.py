from pathlib import Path

from PySide6.QtCore import QSettings

from bluetti_monitor.migrate import migrate_data_dir, migrate_settings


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
