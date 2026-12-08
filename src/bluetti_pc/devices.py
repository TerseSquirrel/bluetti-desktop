"""Model lookup on top of bluetti-bt-lib's register maps.

bluetti-bt-lib (MIT) supplies the maps for 29 models. The Elite 200 V2 is not
in a release yet. A real unit (firmware with BLE encryption, BMS 41275) answers
with the same register layout as the Elite 100 V2: battery 102, time remaining
104, power 140-146, grid voltage/current 1314/1315, AC output voltage 1511,
output switches 2011/2012 and settings 2014-2023 all hold plausible values, so
the Elite 100 V2 map is reused. Writing the DC switch (2012) over the encrypted
link was confirmed on the same unit: off, read back 0, on, read back 1.
"""

from __future__ import annotations

import re

from bluetti_bt_lib.base_devices import BluettiDevice
from bluetti_bt_lib.devices import DEVICE_NAME_RE, DEVICES
from bluetti_bt_lib.devices.el100v2 import EL100V2


class Elite200V2(EL100V2):
    """Elite 200 V2: the Elite 100 V2 register map (checked on hardware)."""


EXTRA_DEVICES: dict[str, type[BluettiDevice]] = {
    "Elite 200 V2": Elite200V2,
    "E200V2": Elite200V2,
    "PR200V2": Elite200V2,
}

EXTRA_NAME_RE = re.compile(r"^(PR200V2|E200V2|Elite\s200\sV2)(\d+)$")

# Usable capacity in Wh, for the time-to-full/empty estimate.
CAPACITY_WH: dict[str, float] = {
    "AC2A": 204, "AC60": 403, "AC60P": 504, "AC70": 768, "AC70P": 864,
    "AC180": 1152, "AC180P": 1440, "AC200L": 2048, "AC200M": 2048, "AC200PL": 2048,
    "AC300": 3072, "AC500": 5120, "EB3A": 268, "EP500": 5100, "EP500P": 5100,
    "EL30V2": 288, "PR30V2": 288, "EL100V2": 1024, "PR100V2": 1024,
    "Elite 200 V2": 2073.6, "E200V2": 2073.6, "PR200V2": 2073.6,
}

DISPLAY_NAMES: dict[str, str] = {
    "EL30V2": "Elite 30 V2", "PR30V2": "Elite 30 V2",
    "EL100V2": "Elite 100 V2", "PR100V2": "Elite 100 V2",
    "E200V2": "Elite 200 V2", "PR200V2": "Elite 200 V2",
    "EL10": "Elite 10",
}


def model_from_name(name: str | None) -> str | None:
    """Model prefix from a BLE name such as ``Elite 200 V22439000498574``."""
    if not name:
        return None
    for regex in (DEVICE_NAME_RE, EXTRA_NAME_RE):
        m = regex.match(name)
        if m and (m[1] in DEVICES or m[1] in EXTRA_DEVICES):
            return m[1]
    return None


def build_device(model: str) -> BluettiDevice | None:
    cls = DEVICES.get(model) or EXTRA_DEVICES.get(model)
    return cls() if cls else None


def display_name(model: str) -> str:
    return DISPLAY_NAMES.get(model, model)


def capacity_wh(model: str) -> float | None:
    return CAPACITY_WH.get(model)
