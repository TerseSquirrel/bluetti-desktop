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
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths

OLD_ORG = "bluetti-desktop"
OLD_APP = "Bluetti Desktop"

log = logging.getLogger(__name__)


def old_data_dir(new_dir: Path, old_org: str = OLD_ORG, old_app: str = OLD_APP) -> Path:
    """AppDataLocation is <base>/<organization>/<application> on Linux, Windows and macOS."""
    return new_dir.parent.parent / old_org / old_app


def _remove_if_empty(path: Path) -> None:
    try:
        path.rmdir()
    except OSError:
        pass


def _remove_registry_keys(org: str, app: str) -> None:
    """Delete HKCU\\Software\\<org>\\<app>, then the org key. DeleteKey refuses keys with subkeys."""
    import winreg

    for sub in (rf"Software\{org}\{app}", rf"Software\{org}"):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
        except OSError:
            pass


def migrate_settings(new: QSettings, old: QSettings) -> bool:
    """Copy every old key into empty new settings, then remove the old ones. True if it copied."""
    # With fallbacks on, allKeys() also lists keys from fallback locations; on macOS
    # that includes the global domain (AppleLanguages, AppleLocale, ...).
    new.setFallbacksEnabled(False)
    old.setFallbacksEnabled(False)
    keys = old.allKeys()
    if not keys or new.allKeys():
        return False
    for key in keys:
        new.setValue(key, old.value(key))
    new.sync()
    old.clear()
    old.sync()
    if old.format() == QSettings.NativeFormat and sys.platform == "win32":
        _remove_registry_keys(old.organizationName(), old.applicationName())
    else:
        path = Path(old.fileName())
        if path.is_file():  # INI or plist file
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
        if migrate_data_dir(new_dir, old_data_dir(new_dir)):
            log.info("Moved app data to %s", new_dir)
    except Exception:  # never stop the app from starting over a migration
        log.exception("Could not carry over settings from the old app name")
