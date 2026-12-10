import sys
import time

import pytest
from bleak.exc import BleakDBusError, BleakError

from bluetti_monitor.ble import availability
from bluetti_monitor.ble.availability import (
    DENIED, NO_ADAPTER, NO_BLE, NO_SERVICE, OFF, BluetoothProblem, bluetooth_problem,
)
from bluetti_monitor.ble.client import StationError

needs_bleak2 = pytest.mark.skipif(availability.BleakBluetoothNotAvailableError is None,
                                  reason="bleak < 2")


def not_available(reason: str):
    return availability.BleakBluetoothNotAvailableError(
        "msg", getattr(availability.BleakBluetoothNotAvailableReason, reason))


@needs_bleak2
@pytest.mark.parametrize("reason, kind", [
    ("POWERED_OFF", OFF),
    ("NO_BLUETOOTH", NO_ADAPTER),
    ("NO_BLE_CENTRAL_ROLE", NO_BLE),
    ("DENIED_BY_USER", DENIED),
    ("DENIED_BY_SYSTEM", DENIED),
])
def test_not_available_reasons(reason, kind):
    assert bluetooth_problem(not_available(reason)).kind == kind


@needs_bleak2
def test_problem_found_through_station_error():
    try:
        try:
            raise not_available("POWERED_OFF")
        except BleakError as err:
            raise StationError("Cannot connect") from err
    except StationError as err:
        assert bluetooth_problem(err) == BluetoothProblem(OFF, "msg")


def test_old_bleak_messages():
    assert bluetooth_problem(BleakError("No powered Bluetooth adapters found.")).kind == OFF
    assert bluetooth_problem(BleakError("No Bluetooth adapters found.")).kind == NO_ADAPTER


def test_bluez_not_running():
    err = BleakDBusError("org.freedesktop.DBus.Error.ServiceUnknown", [])
    assert bluetooth_problem(err).kind == NO_SERVICE


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux D-Bus only")
def test_no_system_dbus():
    assert bluetooth_problem(FileNotFoundError(2, "No such file or directory")).kind == NO_SERVICE


def test_unrelated_errors_are_not_bluetooth_problems():
    assert bluetooth_problem(BleakError("Characteristic not found")) is None
    assert bluetooth_problem(StationError("station stopped answering")) is None
    assert bluetooth_problem(ValueError("x")) is None


def test_every_kind_has_title_and_advice():
    for kind in (OFF, NO_ADAPTER, NO_BLE, NO_SERVICE, DENIED):
        p = BluetoothProblem(kind)
        assert p.title and p.advice


def test_monitor_waits_for_bluetooth(monkeypatch, qapp_or_skip):
    """Bluetooth off at start: one notice, keep retrying, then carry on when it's back."""
    from bluetti_monitor import monitor as monitor_mod

    calls = []

    async def fake_find(address, seconds=10.0):
        calls.append(address)
        if len(calls) < 3:
            raise BleakError("No powered Bluetooth adapters found.")
        return None  # Bluetooth back, station not in range

    monkeypatch.setattr(monitor_mod, "find", fake_find)
    mon = monitor_mod.StationMonitor()
    mon.BLUETOOTH_RETRY = 0.05
    events = []
    mon.bluetoothChanged.connect(lambda p, retrying: events.append((p and p.kind, retrying)))
    try:
        mon.connect_station("AA:BB:CC:DD:EE:FF")
        deadline = time.time() + 5
        while len(events) < 2 and time.time() < deadline:
            qapp_or_skip.processEvents()
            time.sleep(0.01)
        time.sleep(0.05)
        state = mon.state
    finally:
        mon.shutdown()
    assert len(calls) == 3
    assert events == [(OFF, True), (None, False)]
    assert state == monitor_mod.State.ERROR  # "not found", after Bluetooth came back


@pytest.fixture
def qapp_or_skip():
    from PySide6.QtCore import QCoreApplication
    return QCoreApplication.instance() or QCoreApplication([])
