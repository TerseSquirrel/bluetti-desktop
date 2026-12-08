"""Recognise "Bluetooth isn't usable" errors and explain them in plain words.

bleak reports a missing, switched-off or forbidden adapter with
``BleakBluetoothNotAvailableError`` (bleak 2+). Older bleak, and a Linux
system where BlueZ or D-Bus is not running, raise other errors; those are
recognised here too, so the UI can tell the user what to do instead of
showing a raw exception.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

from bleak.exc import BleakDBusError, BleakError

try:  # bleak >= 2.0
    from bleak.exc import BleakBluetoothNotAvailableError, BleakBluetoothNotAvailableReason
except ImportError:  # pragma: no cover - older bleak
    BleakBluetoothNotAvailableError = None
    BleakBluetoothNotAvailableReason = None

# Kinds of problem.
OFF = "off"                  # adapter present but powered off (or rfkill-blocked)
NO_ADAPTER = "no_adapter"    # no Bluetooth radio at all
NO_BLE = "no_ble"            # radio can't do Bluetooth Low Energy
NO_SERVICE = "no_service"    # Linux: BlueZ or the system D-Bus isn't running
DENIED = "denied"            # the OS or the user refused access
UNAVAILABLE = "unavailable"  # some other reason


def _cmd(command: str) -> str:
    """A shell command for rich text, on a line of its own so it can be copied."""
    return f"<pre>{command}</pre>"


@dataclass(frozen=True)
class BluetoothProblem:
    kind: str
    detail: str = ""

    @property
    def title(self) -> str:
        return {
            OFF: "Bluetooth is off",
            NO_ADAPTER: "No Bluetooth adapter found",
            NO_BLE: "This Bluetooth adapter can't do Bluetooth LE",
            NO_SERVICE: "The Bluetooth service isn't running",
            DENIED: "Bluetooth access was denied",
        }.get(self.kind, "Bluetooth isn't available")

    @property
    def advice(self) -> str:
        """What to do about it, for the platform we're running on."""
        mac = sys.platform == "darwin"
        win = sys.platform.startswith("win")
        if self.kind == OFF:
            if win:
                return "Turn on Bluetooth in Settings › Bluetooth &amp; devices, or from Quick Settings."
            if mac:
                return "Turn on Bluetooth in Control Center or System Settings › Bluetooth."
            return ("Turn it on from the Bluetooth icon in your panel or in your system's "
                    "Bluetooth settings. If it stays off, it may be blocked; unblock it in a "
                    f"terminal with:{_cmd('rfkill unblock bluetooth')}")
        if self.kind == NO_ADAPTER:
            hint = ("Bluetti Desktop needs Bluetooth to talk to the station. If this computer "
                    "has none, a USB Bluetooth adapter (Bluetooth 4.0 or newer) works.")
            if win:
                return hint + " If it has one, check that it is enabled in Device Manager."
            if mac:
                return hint
            return (f"{hint} If it has one, check that it isn't disabled in the BIOS or "
                    "blocked by <code>rfkill</code>.")
        if self.kind == NO_BLE:
            return ("Bluetti stations use Bluetooth Low Energy, which needs a Bluetooth 4.0 or "
                    "newer adapter.")
        if self.kind == NO_SERVICE:
            return ("Linux talks to Bluetooth through BlueZ. Start it in a terminal with:"
                    f"{_cmd('sudo systemctl enable --now bluetooth')}"
                    "If that fails, install it first (Ubuntu and Linux Mint):"
                    f"{_cmd('sudo apt install bluez')}")
        if self.kind == DENIED:
            if mac:
                return ("Allow Bluetooth for Bluetti Desktop in System Settings › Privacy &amp; "
                        "Security › Bluetooth, then try again.")
            return "Your system refused access to Bluetooth. Check its Bluetooth or privacy settings."
        return f"Details: {self.detail}" if self.detail else ""


_REASON_KINDS = {
    "NO_BLUETOOTH": NO_ADAPTER,
    "NO_BLE_CENTRAL_ROLE": NO_BLE,
    "POWERED_OFF": OFF,
    "DENIED_BY_USER": DENIED,
    "DENIED_BY_SYSTEM": DENIED,
    "DENIED_BY_UNKNOWN": DENIED,
}

# D-Bus errors meaning nobody provides org.bluez: BlueZ isn't running.
_NO_BLUEZ = {"org.freedesktop.DBus.Error.ServiceUnknown", "org.freedesktop.DBus.Error.NameHasNoOwner"}


def bluetooth_problem(err: BaseException) -> BluetoothProblem | None:
    """The Bluetooth problem behind ``err`` (or one it was raised from), if any."""
    seen = set()
    e: BaseException | None = err
    while e is not None and id(e) not in seen:
        seen.add(id(e))
        problem = _classify(e)
        if problem:
            return problem
        e = e.__cause__ or e.__context__
    return None


def _classify(e: BaseException) -> BluetoothProblem | None:
    if isinstance(e, BleakError) and e.args:
        detail = str(e.args[0])  # bleak packs extra values after the message
    else:
        detail = str(e) or type(e).__name__
    if BleakBluetoothNotAvailableError is not None and isinstance(e, BleakBluetoothNotAvailableError):
        return BluetoothProblem(_REASON_KINDS.get(e.reason.name, UNAVAILABLE), detail)
    if isinstance(e, BleakDBusError) and e.dbus_error in _NO_BLUEZ:
        return BluetoothProblem(NO_SERVICE, detail)
    if isinstance(e, BleakError):
        # bleak < 2 used plain BleakError for these.
        text = detail.lower()
        if "no powered bluetooth adapters" in text or "powered off" in text:
            return BluetoothProblem(OFF, detail)
        if "no bluetooth adapters" in text or "no bluetooth adapter found" in text:
            return BluetoothProblem(NO_ADAPTER, detail)
        return None
    if sys.platform.startswith("linux") and isinstance(e, (FileNotFoundError, ConnectionRefusedError)):
        # No system D-Bus socket: the D-Bus daemon (and so BlueZ) isn't running.
        return BluetoothProblem(NO_SERVICE, detail)
    return None
