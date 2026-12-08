"""Linux-only BlueZ helpers.

If the app is killed while connected, BlueZ can keep the link to the station
open. A connected station stops advertising, so a scan no longer finds it and
we cannot reconnect until the link times out. ``drop_stale_connection`` asks
BlueZ to disconnect it so it advertises again.
"""

from __future__ import annotations

import sys


async def drop_stale_connection(address: str) -> bool:
    """Disconnect ``address`` if BlueZ reports it connected. True if it did."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        from dbus_fast import BusType
        from dbus_fast.aio import MessageBus
    except ImportError:
        return False

    target = address.upper()
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    try:
        intro = await bus.introspect("org.bluez", "/")
        manager = bus.get_proxy_object("org.bluez", "/", intro).get_interface(
            "org.freedesktop.DBus.ObjectManager")
        objects = await manager.call_get_managed_objects()
        for path, interfaces in objects.items():
            dev = interfaces.get("org.bluez.Device1")
            if not dev or str(dev["Address"].value).upper() != target:
                continue
            if not dev.get("Connected") or not dev["Connected"].value:
                return False
            intro = await bus.introspect("org.bluez", path)
            device = bus.get_proxy_object("org.bluez", path, intro).get_interface("org.bluez.Device1")
            await device.call_disconnect()
            return True
        return False
    except Exception:
        return False
    finally:
        bus.disconnect()
