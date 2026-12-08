"""BLE scan for Bluetti power stations."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from ..devices import model_from_name
from .bluez import drop_stale_connection


@dataclass
class FoundStation:
    name: str
    model: str
    address: str
    rssi: int
    encrypted: bool | None
    device: BLEDevice


def encrypted_from_advert(manufacturer_data: dict[int, bytes]) -> bool | None:
    """Bluetti advertises "BLUETTI" (plain) or "BLUETTE"/"BLUETTF" (encrypted).

    bleak splits off the 2-byte company id, which may itself hold the first
    letters of the marker, so search the reassembled bytes.
    """
    marker = b"BLUETT"
    for company, payload in manufacturer_data.items():
        data = company.to_bytes(2, "little") + bytes(payload)
        index = data.find(marker)
        while index != -1 and index + len(marker) < len(data):
            flag = data[index + len(marker)]
            if flag == ord("I"):
                return False
            if flag in (ord("E"), ord("F")):
                return True
            index = data.find(marker, index + 1)
    return None


async def scan(seconds: float = 8.0) -> list[FoundStation]:
    """All Bluetti stations seen within ``seconds``, strongest signal first."""
    found = await BleakScanner.discover(timeout=seconds, return_adv=True)
    stations: list[FoundStation] = []
    for device, adv in found.values():
        station = _station(device, adv)
        if station:
            stations.append(station)
    return sorted(stations, key=lambda s: s.rssi, reverse=True)


async def find(address: str, seconds: float = 10.0) -> FoundStation | None:
    """Look for one station by address (MAC on Linux/Windows, UUID on macOS).

    On Linux, a link left open by a killed process stops the station from
    advertising; that link is dropped and the scan retried.
    """
    station = await _find(address, seconds)
    if station is None and await drop_stale_connection(address):
        await asyncio.sleep(1.0)
        station = await _find(address, seconds)
    return station


async def _find(address: str, seconds: float) -> FoundStation | None:
    target = address.upper()
    result: dict[str, FoundStation] = {}

    def match(device: BLEDevice, adv: AdvertisementData) -> bool:
        if device.address.upper() != target:
            return False
        station = _station(device, adv)
        if station:
            result["s"] = station
        return True

    device = await BleakScanner.find_device_by_filter(match, timeout=seconds)
    if device is None:
        return None
    return result.get("s")


def _station(device: BLEDevice, adv: AdvertisementData) -> FoundStation | None:
    name = adv.local_name or device.name
    if not name:
        return None
    model = model_from_name(name)
    if model is None:
        return None
    return FoundStation(
        name=name,
        model=model,
        address=device.address,
        rssi=adv.rssi,
        encrypted=encrypted_from_advert(adv.manufacturer_data),
        device=device,
    )
