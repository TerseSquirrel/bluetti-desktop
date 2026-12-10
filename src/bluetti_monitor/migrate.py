"""Carry settings and history over from the app's old name.

Before 1.1 the app ran as organization "bluetti-desktop", application
"Bluetti Desktop". Qt derives both the QSettings location and the data
directory (history.json) from those names, so the rename to
"bluetti-monitor" / "Bluetti Monitor" would otherwise start everyone fresh.
On the first run under the new name this copies the old settings and moves
the old data directory, then removes the old copies. It does nothing once
the new settings exist or when there is nothing old to carry over.
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSettings, QStandardPaths

OLD_ORG = "bluetti-desktop"
OLD_APP = "Bluetti Desktop"

log = logging.getLogger(__name__)


def _app_data_dir(org: str, app: str) -> Path:
    """AppDataLocation as it would be under the given organization and application names."""
    core = QCoreApplication.instance()
    cur_org, cur_app = core.organizationName(), core.applicationName()
    core.setOrganizationName(org)
    core.setApplicationName(app)
    try:
        return Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
    finally:
        core.setOrganizationName(cur_org)
        core.setApplicationName(cur_app)


def _remove_if_empty(path: Path) -> None:
    try:
        path.rmdir()
    except OSError:
        pass


def migrate_settings(new: QSettings, old: QSettings) -> bool:
    """Copy every old key into empty new settings, then clear the old ones. True if it copied."""
    keys = old.allKeys()
    if not keys or new.allKeys():
        return False
    for key in keys:
        new.setValue(key, old.value(key))
    new.sync()
    old.clear()
    old.sync()
    path = Path(old.fileName())
    if path.is_file():  # INI/plist file; on Windows fileName() is a registry path
        path.unlink(missing_ok=True)
        _remove_if_empty(path.parent)
    return True


def migrate_data_dir(new_dir: Path, old_dir: Path) -> bool:
    """Move the old data directory to the new location if the new one doesn't exist yet."""
    if not old_dir.is_dir() or new_dir.exists() or old_dir == new_dir:
        return False
    new_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(os.fspath(old_dir), os.fspath(new_dir))
    _remove_if_empty(old_dir.parent)
    return True


def migrate_old_name() -> None:
    """Run once at startup, after the application and organization names are set."""
    try:
        if migrate_settings(QSettings(), QSettings(OLD_ORG, OLD_APP)):
            log.info("Moved settings from %s/%s", OLD_ORG, OLD_APP)
        new_dir = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
        if migrate_data_dir(new_dir, _app_data_dir(OLD_ORG, OLD_APP)):
            log.info("Moved app data to %s", new_dir)
    except Exception:  # never stop the app from starting over a migration
        log.exception("Could not carry over settings from the old app name")
