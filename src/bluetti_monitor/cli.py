"""Command-line tool: scan, read and probe a station without the GUI.

    bluetti-monitor-cli scan
    bluetti-monitor-cli read  [ADDRESS]
    bluetti-monitor-cli dump  ADDRESS START COUNT
    bluetti-monitor-cli write ADDRESS REGISTER VALUE
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from .ble.client import StationClient, StationError
from .ble.scanner import find, scan
from .devices import build_device, display_name
from .reading import Reading, plan_reads


async def _resolve(address: str | None):
    if address:
        station = await find(address)
        if station is None:
            raise SystemExit(f"Station {address} not found (is it on and in range?)")
        return station
    stations = await scan()
    if not stations:
        raise SystemExit("No Bluetti station found")
    return stations[0]


async def cmd_scan(args) -> None:
    stations = await scan(args.seconds)
    if not stations:
        print("No Bluetti stations found")
        return
    for s in stations:
        enc = {True: "encrypted", False: "plain", None: "?"}[s.encrypted]
        print(f"{s.address}  {s.rssi:4d} dBm  {display_name(s.model):14s} {enc:9s}  {s.name}")


async def cmd_read(args) -> None:
    station = await _resolve(args.address)
    device = build_device(station.model)
    print(f"{station.name} ({display_name(station.model)}) at {station.address}")
    client = StationClient(station.device, encrypted=station.encrypted, log=_log(args))
    await client.connect()
    try:
        for _ in range(args.repeat):
            values = {}
            for addr, count in plan_reads(device):
                try:
                    payload = await client.read(addr, count)
                except StationError as err:
                    print(f"  read {addr}+{count}: {err}")
                    continue
                values.update(device.parse(addr, payload))
            for k, v in sorted(values.items()):
                print(f"  {k:28s} {v}")
            r = Reading.from_values(station.model, values)
            print(f"  -> {r.summary()}")
            if args.repeat > 1:
                await asyncio.sleep(args.interval)
    finally:
        await client.disconnect()


async def cmd_dump(args) -> None:
    station = await _resolve(args.address)
    client = StationClient(station.device, encrypted=station.encrypted, log=_log(args))
    await client.connect()
    try:
        start, end = args.start, args.start + args.count
        for addr in range(start, end, args.chunk):
            n = min(args.chunk, end - addr)
            try:
                payload = await client.read(addr, n)
            except StationError as err:
                print(f"{addr:6d}: {err}")
                continue
            words = [int.from_bytes(payload[i:i + 2], "big") for i in range(0, len(payload), 2)]
            text = "".join(chr(b) if 32 <= b < 127 else "." for b in payload)
            print(f"{addr:6d}: " + " ".join(f"{w:5d}" for w in words) + f"  |{text}|")
    finally:
        await client.disconnect()


async def cmd_write(args) -> None:
    station = await _resolve(args.address)
    client = StationClient(station.device, encrypted=station.encrypted, log=_log(args))
    await client.connect()
    try:
        await client.write(args.register, args.value)
        payload = await client.read(args.register, 1)
        print(f"register {args.register} = {int.from_bytes(payload, 'big')}")
    finally:
        await client.disconnect()


def _log(args):
    return print if args.verbose else (lambda _m: None)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bluetti-monitor-cli", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-v", "--verbose", action="store_true", help="show BLE traffic")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="list nearby stations")
    s.add_argument("--seconds", type=float, default=8)
    s.set_defaults(func=cmd_scan)

    r = sub.add_parser("read", help="read the station's known fields")
    r.add_argument("address", nargs="?")
    r.add_argument("--repeat", type=int, default=1)
    r.add_argument("--interval", type=float, default=3)
    r.set_defaults(func=cmd_read)

    d = sub.add_parser("dump", help="dump raw registers")
    d.add_argument("address")
    d.add_argument("start", type=int)
    d.add_argument("count", type=int)
    d.add_argument("--chunk", type=int, default=10)
    d.set_defaults(func=cmd_dump)

    w = sub.add_parser("write", help="write one register (careful!)")
    w.add_argument("address")
    w.add_argument("register", type=int)
    w.add_argument("value", type=int)
    w.set_defaults(func=cmd_write)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)
    try:
        asyncio.run(args.func(args))
    except StationError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
