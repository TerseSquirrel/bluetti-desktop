"""Bridges the asyncio BLE client to the Qt UI.

bleak runs on its own thread with its own asyncio loop. On Windows that keeps
WinRT Bluetooth off Qt's single-threaded-apartment GUI thread (where bleak
callbacks would never fire); on Linux and macOS it keeps BLE timing independent
of the UI. The UI calls the public methods of ``StationMonitor`` (thread-safe)
and listens to its signals, which Qt delivers on the GUI thread.
"""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import Future
from typing import Any

from PySide6.QtCore import QObject, Signal

from .ble.availability import BluetoothProblem, bluetooth_problem
from .ble.client import StationClient, StationError
from .ble.scanner import FoundStation, find, scan
from .devices import build_device, display_name
from .reading import STATIC_FIELDS, Reading, plan_reads


class State:
    IDLE = "idle"
    SCANNING = "scanning"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    ERROR = "error"


class StationMonitor(QObject):
    stationsFound = Signal(list)          # list[FoundStation]
    stateChanged = Signal(str, str)       # state, message
    readingUpdated = Signal(object)       # Reading
    infoUpdated = Signal(dict)            # static fields: device type, serial, versions
    rawRead = Signal(int, int, object)    # start, count, bytes | str(error)
    logMessage = Signal(str)
    writeDone = Signal(str, bool, str)    # field, ok, message
    # A BluetoothProblem when Bluetooth becomes unusable (sent once per problem),
    # None when it works again; the bool says whether we keep retrying on our own.
    bluetoothChanged = Signal(object, bool)

    BLUETOOTH_RETRY = 5.0  # seconds between checks while Bluetooth is unusable

    def __init__(self, interval: float = 3.0):
        super().__init__()
        self.interval = interval
        self.state = State.IDLE
        self.station: FoundStation | None = None
        self._client: StationClient | None = None
        self._device = None
        self._want_connected = False
        self._poll_task: asyncio.Task | None = None
        self._wake: asyncio.Event | None = None
        self.bluetooth_problem: BluetoothProblem | None = None

        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="ble", daemon=True)
        self._thread.start()

    # ------------------------------------------------------------ public API

    def scan(self, seconds: float = 8.0) -> None:
        self._submit(self._scan(seconds))

    def connect_station(self, station: FoundStation | str) -> None:
        self._submit(self._connect(station))

    def disconnect_station(self) -> None:
        self._submit(self._disconnect())

    def set_switch(self, field: str, on: bool) -> None:
        self._submit(self._set_switch(field, on))

    def read_raw(self, start: int, count: int) -> None:
        self._submit(self._read_raw(start, count))

    def poll_now(self) -> None:
        self._loop.call_soon_threadsafe(self._poke)

    def shutdown(self) -> None:
        fut = self._submit(self._disconnect())
        try:
            fut.result(timeout=5)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=2)

    @property
    def switches(self) -> list[str]:
        if self._device is None:
            return []
        return [f.name for f in self._device.get_switch_fields()]

    # -------------------------------------------------------------- internals

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._wake = asyncio.Event()
        self._loop.run_forever()

    def _submit(self, coro) -> Future:
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        fut.add_done_callback(self._report_crash)
        return fut

    def _report_crash(self, fut: Future) -> None:
        if fut.cancelled():
            return
        err = fut.exception()
        if err is not None:
            self._log(f"Internal error: {err!r}")

    def _poke(self) -> None:
        if self._wake:
            self._wake.set()

    def _set_state(self, state: str, message: str = "") -> None:
        self.state = state
        self.stateChanged.emit(state, message)

    def _log(self, message: str) -> None:
        self.logMessage.emit(f"{time.strftime('%H:%M:%S')}  {message}")

    def _bluetooth_down(self, problem: BluetoothProblem, retrying: bool) -> None:
        status = f"{problem.title}. Waiting for Bluetooth…" if retrying else f"{problem.title}."
        self._set_state(State.ERROR, status)
        if problem != self.bluetooth_problem:
            self._log(f"Bluetooth unavailable: {problem.detail or problem.kind}")
            self.bluetooth_problem = problem
            self.bluetoothChanged.emit(problem, retrying)

    def _bluetooth_up(self) -> None:
        if self.bluetooth_problem is not None:
            self._log("Bluetooth is available again")
            self.bluetooth_problem = None
            self.bluetoothChanged.emit(None, False)

    async def _scan(self, seconds: float) -> None:
        if self.state in (State.CONNECTING, State.CONNECTED):
            # One radio: scanning while connected works on most stacks but
            # slows polling; still allowed so the list can be refreshed.
            pass
        previous = self.state
        if previous not in (State.CONNECTED, State.CONNECTING, State.RECONNECTING):
            self._set_state(State.SCANNING, "Scanning for Bluetti stations…")
        self._log("Scanning…")
        try:
            stations = await scan(seconds)
        except Exception as err:  # bleak raises backend-specific errors
            problem = bluetooth_problem(err)
            if problem:
                self._bluetooth_down(problem, retrying=False)
                return
            self._log(f"Scan failed: {err}")
            self._set_state(State.ERROR, f"Bluetooth scan failed: {err}")
            return
        self._bluetooth_up()
        self._log(f"Found {len(stations)} station(s)")
        self.stationsFound.emit(stations)
        if self.state == State.SCANNING:
            msg = "Pick a station and press Connect" if stations else "No Bluetti station found"
            self._set_state(State.IDLE, msg)

    async def _connect(self, target: FoundStation | str) -> None:
        await self._disconnect()
        self._want_connected = True
        self._poll_task = asyncio.get_running_loop().create_task(self._run(target))

    async def _resolve(self, address: str) -> FoundStation | None:
        """Scan for the station at ``address``, waiting while Bluetooth is unusable."""
        while self._want_connected:
            self._set_state(State.CONNECTING, f"Looking for {address}…")
            try:
                found = await find(address)
            except Exception as err:
                problem = bluetooth_problem(err)
                if problem is None:
                    raise
                self._bluetooth_down(problem, retrying=True)
                await asyncio.sleep(self.BLUETOOTH_RETRY)
                continue
            self._bluetooth_up()
            if found is None:
                self._log(f"Station {address} not found")
                self._set_state(State.ERROR, "Can't find your station. Make sure it's on, in range, "
                                             "and not connected to the BLUETTI phone app.")
                self._want_connected = False
            return found
        return None

    def _use(self, station: FoundStation) -> bool:
        self.station = station
        self._device = build_device(station.model)
        if self._device is None:
            self._set_state(State.ERROR, f"Unsupported model {station.model}")
            self._want_connected = False
            return False
        return True

    async def _disconnect(self) -> None:
        self._want_connected = False
        task, self._poll_task = self._poll_task, None
        if task:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        client, self._client = self._client, None
        if client:
            await client.disconnect()
        if self.state not in (State.IDLE, State.SCANNING):
            self._set_state(State.IDLE, "Disconnected")

    async def _open(self) -> StationClient:
        station = self.station
        assert station is not None
        client = StationClient(
            station.device,
            encrypted=station.encrypted,
            on_disconnect=self._poke,
            log=self._log,
        )
        await client.connect()
        return client

    async def _run(self, target: FoundStation | str) -> None:
        try:
            await self._run_station(target)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            self._log(f"Internal error: {err!r}")
            self._set_state(State.ERROR, f"Error: {err}")

    async def _run_station(self, target: FoundStation | str) -> None:
        """Connect, poll until told to stop, reconnect with backoff on failure."""
        if isinstance(target, FoundStation):
            address, station = target.address, target
        else:
            address, station = target, None
        backoff = 3.0
        first = True
        while self._want_connected:
            if station is None:
                station = await self._resolve(address)
                if station is None:
                    return
            if self.station is not station and not self._use(station):
                return
            name = display_name(station.model)
            self._set_state(State.CONNECTING if first else State.RECONNECTING,
                            f"Connecting to {name}…")
            try:
                self._client = await self._open()
            except StationError as err:
                problem = bluetooth_problem(err)
                if problem:
                    self._bluetooth_down(problem, retrying=True)
                    await asyncio.sleep(self.BLUETOOTH_RETRY)
                    station = None  # the adapter's device list is gone; find it again
                    continue
                self._log(str(err))
                self._set_state(State.RECONNECTING, f"{err} Retrying in {backoff:.0f} s…")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
                first = False
                continue
            self._bluetooth_up()
            backoff = 3.0
            first = False
            enc = " (encrypted)" if self._client.is_encrypted else ""
            self._set_state(State.CONNECTED, f"Connected to {name}{enc}")
            await self._read_static()
            try:
                await self._poll_loop()
            except StationError as err:
                self._log(f"Polling stopped: {err}")
            client, self._client = self._client, None
            if client:
                await client.disconnect()
            if self._want_connected:
                self._set_state(State.RECONNECTING, "Connection lost, reconnecting…")
                await asyncio.sleep(2)

    async def _read_static(self) -> None:
        info: dict[str, Any] = {}
        for f in self._device.fields:
            if f.name in STATIC_FIELDS:
                try:
                    payload = await self._client.read(f.address, f.size)
                    info.update(self._device.parse(f.address, payload))
                except StationError as err:
                    self._log(f"Could not read {f.name}: {err}")
        if info:
            self.infoUpdated.emit(info)

    async def _poll_loop(self) -> None:
        reads = plan_reads(self._device)
        failures = 0
        while self._want_connected:
            client = self._client
            if client is None or not client.is_connected:
                return
            values: dict[str, Any] = {}
            ok = False
            for start, count in reads:
                try:
                    payload = await client.read(start, count)
                except StationError as err:
                    self._log(f"Read {start}+{count} failed: {err}")
                    if not client.is_connected:
                        return
                    continue
                ok = True
                values.update(self._device.parse(start, payload))
            if ok:
                failures = 0
                self.readingUpdated.emit(Reading.from_values(self.station.model, values))
            else:
                failures += 1
                if failures >= 3:
                    raise StationError("station stopped answering")
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=self.interval)
            except asyncio.TimeoutError:
                pass

    async def _set_switch(self, field: str, on: bool) -> None:
        if self._client is None or self._device is None:
            self.writeDone.emit(field, False, "Not connected")
            return
        cmd = self._device.build_write_command(field, on)
        if cmd is None:
            self.writeDone.emit(field, False, f"{field} is not writable on this model")
            return
        self._log(f"Setting {field} -> {'on' if on else 'off'}")
        try:
            await self._client.write(cmd.address, cmd.value)
        except StationError as err:
            self.writeDone.emit(field, False, str(err))
            return
        self.writeDone.emit(field, True, "")
        await asyncio.sleep(0.5)
        self._poke()

    async def _read_raw(self, start: int, count: int) -> None:
        if self._client is None:
            self.rawRead.emit(start, count, "Not connected")
            return
        try:
            payload = await self._client.read(start, count)
        except StationError as err:
            self.rawRead.emit(start, count, str(err))
            return
        self.rawRead.emit(start, count, payload)
