"""A snapshot of the station's state, built from parsed register values."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from bluetti_bt_lib.base_devices import BluettiDevice

from .devices import capacity_wh, display_name

# Fields shown in the dashboard. Everything else lands in Reading.extra.
_CORE = {
    "total_battery_percent", "ac_input_power", "dc_input_power",
    "ac_output_power", "dc_output_power", "ctrl_ac", "ctrl_dc",
    "ac_output_on", "dc_output_on", "ac_input_voltage", "time_remaining",
    "device_type", "device_sn",
}


# Read once on connect, not on every poll.
STATIC_FIELDS = {"device_type", "device_sn", "wifi_name", "version_bms", "version_arm", "version_dsp"}


def plan_reads(device: BluettiDevice, max_gap: int = 8, max_count: int = 32) -> list[tuple[int, int]]:
    """Merge nearby fields into as few (start, count) reads as possible.

    bluetti-bt-lib reads every field on its own; merging cuts a poll from ~10
    round trips to ~3. The device type/serial are static and left out.
    """
    groups: list[list[int]] = []
    fields = [f for f in device.fields if f.name not in STATIC_FIELDS]
    for f in sorted(fields, key=lambda f: f.address):
        end = f.address + f.size
        if groups and f.address - (groups[-1][0] + groups[-1][1]) <= max_gap \
                and end - groups[-1][0] <= max_count:
            groups[-1][1] = max(groups[-1][1], end - groups[-1][0])
        else:
            groups.append([f.address, f.size])
    return [(a, c) for a, c in groups]


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    return None


def _minutes(v: Any) -> float | None:
    """time_remaining is in hours (minutes / 60); 99.9 h means "idle"."""
    hours = _num(v)
    if hours is None or hours <= 0 or hours >= 99.8:
        return None
    return hours * 60


def _flag(v: Any) -> bool | None:
    return v if isinstance(v, bool) else None


@dataclass
class Reading:
    model: str
    updated: float = field(default_factory=time.time)
    soc: float | None = None
    ac_in: float | None = None
    dc_in: float | None = None
    ac_out: float | None = None
    dc_out: float | None = None
    ac_on: bool | None = None
    dc_on: bool | None = None
    grid_voltage: float | None = None
    reported_minutes: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_values(cls, model: str, values: dict[str, Any]) -> "Reading":
        voltage = _num(values.get("ac_input_voltage"))
        if voltage is not None and not 0 <= voltage <= 300:
            voltage = None
        return cls(
            model=model,
            soc=_num(values.get("total_battery_percent")),
            ac_in=_num(values.get("ac_input_power")),
            dc_in=_num(values.get("dc_input_power")),
            ac_out=_num(values.get("ac_output_power")),
            dc_out=_num(values.get("dc_output_power")),
            ac_on=_flag(values.get("ctrl_ac", values.get("ac_output_on"))),
            dc_on=_flag(values.get("ctrl_dc", values.get("dc_output_on"))),
            grid_voltage=voltage,
            reported_minutes=_minutes(values.get("time_remaining")),
            extra={k: v for k, v in values.items() if k not in _CORE},
        )

    @property
    def total_in(self) -> float:
        return (self.ac_in or 0) + (self.dc_in or 0)

    @property
    def total_out(self) -> float:
        return (self.ac_out or 0) + (self.dc_out or 0)

    def eta(self) -> tuple[str, int] | None:
        """("full"|"empty", minutes), ("charged", 0), or None.

        A rough estimate from capacity and net power; ignores inverter losses
        and charge tapering. Small net values are noise or grid passthrough.
        """
        cap = capacity_wh(self.model)
        if self.soc is None or cap is None:
            return None
        net = self.total_in - self.total_out
        if self.soc >= 100 and self.total_in > 0:
            return ("charged", 0)
        if net > 30 and self.soc < 100:
            minutes = (100 - self.soc) / 100 * cap / net * 60
            return ("full", round(minutes)) if minutes <= 99 * 60 else None
        if net < -30 and self.soc > 0:
            minutes = self.soc / 100 * cap / -net * 60
            return ("empty", round(minutes)) if minutes <= 99 * 60 else None
        return None

    def summary(self) -> str:
        soc = "—" if self.soc is None else f"{self.soc:.0f}%"
        text = f"{display_name(self.model)} {soc}  in {self.total_in:.0f} W  out {self.total_out:.0f} W"
        eta = self.eta()
        if eta and eta[0] != "charged":
            text += f"  ({format_minutes(eta[1])} to {eta[0]})"
        return text


def format_minutes(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    h, m = divmod(minutes, 60)
    return f"{h} h {m} min" if m else f"{h} h"


def format_power(w: float | None) -> str:
    if w is None:
        return "—"
    if abs(w) >= 1000:
        return f"{w / 1000:.1f} kW"
    return f"{w:.0f} W"
