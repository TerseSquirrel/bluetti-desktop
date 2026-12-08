# PyInstaller spec: one-folder app for Linux/Windows, .app bundle on macOS.
#   pyinstaller packaging/bluetti-pc.spec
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
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="bluetti-pc",
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="bluetti-pc")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Bluetti PC.app",
        bundle_identifier="io.github.bluetti-pc",
        info_plist={
            "NSBluetoothAlwaysUsageDescription":
                "Bluetti PC reads your power station's status over Bluetooth.",
            "LSUIElement": False,
            "NSHighResolutionCapable": True,
        },
    )
