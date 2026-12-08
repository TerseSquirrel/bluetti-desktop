# PyInstaller spec: a single executable on Linux and Windows, a .app bundle on macOS.
#   pyinstaller packaging/bluetti-desktop.spec
import sys

from PyInstaller.utils.hooks import collect_submodules

hidden = collect_submodules("bluetti_bt_lib") + collect_submodules("bleak")

a = Analysis(
    ["launch.py"],
    pathex=["../src"],
    hiddenimports=hidden,
    excludes=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQuick",
              "PySide6.QtQml", "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtPdf"],
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    # macOS apps are bundles; a one-file binary inside a .app only slows startup.
    exe = EXE(
        pyz, a.scripts, [],
        exclude_binaries=True,
        name="bluetti-desktop",
        console=False,
    )
    coll = COLLECT(exe, a.binaries, a.datas, name="bluetti-desktop")
    app = BUNDLE(
        coll,
        name="Bluetti Desktop.app",
        bundle_identifier="io.github.bluetti-desktop",
        info_plist={
            "NSBluetoothAlwaysUsageDescription":
                "Bluetti Desktop reads your power station's status over Bluetooth.",
            "LSUIElement": False,
            "NSHighResolutionCapable": True,
        },
    )
else:
    exe = EXE(
        pyz, a.scripts, a.binaries, a.datas, [],
        name="bluetti-desktop",
        console=False,
        upx=False,
    )
