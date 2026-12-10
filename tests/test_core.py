from decimal import Decimal

from bluetti_bt_lib.registers import ReadableRegisters

from bluetti_monitor.ble.client import encrypted_frame_length, hexsum, is_challenge
from bluetti_monitor.ble.scanner import encrypted_from_advert
from bluetti_monitor.devices import build_device, capacity_wh, display_name, model_from_name
from bluetti_monitor.reading import Reading, format_minutes, format_power, plan_reads


def test_model_from_name():
    assert model_from_name("Elite 200 V22439000498574") == "Elite 200 V2"
    assert model_from_name("E200V22512004479393") == "E200V2"
    assert model_from_name("PR200V22513003331388") == "PR200V2"
    assert model_from_name("AC200PL2425000061395") == "AC200PL"
    assert model_from_name("EL100V22400000000001") == "EL100V2"
    assert model_from_name("Handsfree 12345") == "Handsfree 1"
    assert model_from_name("Elite 200 V2") is None
    assert model_from_name("JBL TUNE FLEX-LE") is None
    assert model_from_name(None) is None


def test_elite_200_v2_profile():
    device = build_device("Elite 200 V2")
    names = {f.name for f in device.fields}
    assert {"total_battery_percent", "ac_input_power", "dc_output_power", "ctrl_ac", "ctrl_dc"} <= names
    assert {f.name for f in device.get_switch_fields()} >= {"ctrl_ac", "ctrl_dc"}
    reads = plan_reads(device)
    # battery + time remaining, power, grid V/A, AC out V, settings
    assert reads[0] == (102, 3)
    assert (140, 7) in reads
    assert all(count <= 32 for _, count in reads)
    assert display_name("E200V2") == "Elite 200 V2"
    assert capacity_wh("Elite 200 V2") == 2073.6


def test_parse_elite_registers():
    """Values captured from a real Elite 200 V2 (registers 100-149)."""
    device = build_device("Elite 200 V2")
    words = [3997, 0, 99, 0, 5994, 5994, 0, 1, 1, 0]
    payload = b"".join(w.to_bytes(2, "big") for w in words)
    values = device.parse(100, payload)
    assert values["total_battery_percent"] == 99
    r = Reading.from_values("Elite 200 V2", values)
    assert r.soc == 99
    assert r.reported_minutes is None  # 99.9 h = idle


def test_reading_eta_and_format():
    r = Reading(model="Elite 200 V2", soc=50, ac_in=1100, dc_in=0, ac_out=100, dc_out=0)
    assert r.eta() == ("full", 62)
    r = Reading(model="Elite 200 V2", soc=50, ac_in=0, dc_in=0, ac_out=500, dc_out=18)
    assert r.eta()[0] == "empty"
    assert Reading(model="Elite 200 V2", soc=100, ac_in=200, ac_out=200).eta() == ("charged", 0)
    assert Reading(model="Elite 200 V2", soc=60, ac_in=10, ac_out=0).eta() is None
    assert format_minutes(62) == "1 h 2 min"
    assert format_minutes(45) == "45 min"
    assert format_power(1500) == "1.5 kW"
    assert format_power(None) == "—"
    r = Reading.from_values("EL100V2", {"time_remaining": Decimal(3), "ac_input_voltage": Decimal("121.3")})
    assert r.reported_minutes == 180
    assert r.grid_voltage == 121.3


def test_frames():
    assert bytes(ReadableRegisters(102, 1)).hex() == "0103006600016415"
    assert is_challenge(bytes.fromhex("2a2a0104a1b2c3d402ef"))
    assert not is_challenge(bytes.fromhex("2a2a0104a1b2c3d40000"))
    assert not is_challenge(bytes.fromhex("0103020057f9ba"))
    assert hexsum(bytes([0x05, 0x80]) + bytes(128)) == bytes.fromhex("0085")
    response = bytes.fromhex("0007010203047dc57feb64a2f04b7390b3ae53c72153")
    assert encrypted_frame_length(response, secure=True) == len(response)
    assert encrypted_frame_length(b"\x00", secure=False) is None


def test_encrypted_advert_marker():
    assert encrypted_from_advert({0x4C42: b"UETTF12"}) is True     # "BL" in the company id
    assert encrypted_from_advert({0x1234: b"BLUETTI123"}) is False
    assert encrypted_from_advert({0x1234: b"\x01\x02"}) is None
    assert encrypted_from_advert({}) is None
