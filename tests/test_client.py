"""StationClient against simulated stations (plain and encrypted), no Bluetooth needed."""

import asyncio
import hashlib
import os

import pytest
from bluetti_bt_lib.bluetooth import encryption as enc_mod
from bluetti_bt_lib.registers import modbus_crc
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import bluetti_monitor.ble.client as client_mod
from bluetti_monitor.ble.client import StationClient, StationError

REGISTERS = {102: 87, 140: 35, 142: 410, 144: 220, 146: 0, 2011: 0, 2012: 1}


def modbus_reply(request: bytes, registers: dict) -> bytes:
    fn, addr, val = request[1], int.from_bytes(request[2:4], "big"), int.from_bytes(request[4:6], "big")
    if fn == 3:
        body = b"".join(registers.get(addr + i, 0).to_bytes(2, "big") for i in range(val))
        frame = bytes([1, 3, len(body)]) + body
    elif fn == 6:
        registers[addr] = val
        frame = request[:6]
    else:
        frame = bytes([1, fn | 0x80, 1])
    return frame + modbus_crc(frame).to_bytes(2, "little")


def aes(key, iv, data, decrypt=False):
    c = Cipher(algorithms.AES(key), modes.CBC(iv))
    op = c.decryptor() if decrypt else c.encryptor()
    return op.update(data) + op.finalize()


def frame(plain: bytes, key: bytes, iv: bytes | None) -> bytes:
    header = len(plain).to_bytes(2, "big")
    if iv is None:
        seed = os.urandom(4)
        iv = hashlib.md5(seed).digest()
        header += seed
    padded = plain + bytes((16 - len(plain) % 16) % 16)
    return header + aes(key, iv, padded)


def unframe(data: bytes, key: bytes, iv: bytes | None) -> bytes:
    length = int.from_bytes(data[:2], "big")
    if iv is None:
        iv, data = hashlib.md5(data[2:6]).digest(), data[6:]
    else:
        data = data[2:]
    return aes(key, iv, data, decrypt=True)[:length]


def kex(kind: int, data: bytes) -> bytes:
    body = bytes([kind, len(data) & 0xFF]) + data
    return b"**" + body + (sum(body) & 0xFFFF).to_bytes(2, "big")


def chunks(data: bytes, size: int = 20):
    return [data[i:i + size] for i in range(0, len(data), size)]


class FakeStation:
    """Plays a Bluetti station's side of the GATT link."""

    def __init__(self, encrypted: bool, signing_key=None):
        self.encrypted = encrypted
        self.signing_key = signing_key
        self.registers = dict(REGISTERS)
        self.notify = None
        self.secure_key = None
        self.challenge = bytes.fromhex("a1b2c3d4")
        self.iv = hashlib.md5(self.challenge[::-1]).digest()
        self.tmp_key = bytes(a ^ b for a, b in zip(self.iv, bytes.fromhex(enc_mod.LOCAL_AES_KEY)))
        self.station_ecdh = ec.generate_private_key(ec.SECP256R1())

    def send(self, data: bytes):
        for part in chunks(data):
            asyncio.get_running_loop().call_soon(self.notify, None, bytearray(part))

    def subscribed(self):
        if self.encrypted:
            self.send(kex(1, self.challenge))

    def written(self, data: bytes):
        if not self.encrypted:
            self.send(modbus_reply(data, self.registers))
            return
        if data[:2] == b"**":  # challenge reply, plain
            assert data[2] == 2 and data[4:8] == self.iv[8:12]
            self.send(kex(3, b"\x00"))
            pub = self.station_ecdh.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)[1:]
            der = self.signing_key.sign(pub + self.iv, ec.ECDSA(hashes.SHA256()))
            sig = enc_mod.der_to_raw_ecdsa(der)
            self.send(frame(kex(4, pub + sig), self.tmp_key, self.iv))
            return
        if self.secure_key is None:
            msg = unframe(data, self.tmp_key, self.iv)
            assert msg[:4] == bytes.fromhex("2a2a0580")
            peer = enc_mod.pubkey_from_bytes(msg[4:68])
            self.secure_key = self.station_ecdh.exchange(ec.ECDH(), peer)
            self.send(frame(kex(6, b"\x00"), self.tmp_key, self.iv))
            return
        request = unframe(data, self.secure_key, None)
        self.send(frame(modbus_reply(request, self.registers), self.secure_key, None))


class FakeBleakClient:
    def __init__(self, station: FakeStation):
        self.station = station
        self.is_connected = False

    async def connect(self):
        self.is_connected = True

    async def disconnect(self):
        self.is_connected = False

    async def start_notify(self, _uuid, callback):
        self.station.notify = callback
        self.station.subscribed()

    async def stop_notify(self, _uuid):
        pass

    async def write_gatt_char(self, _uuid, data, response=None):
        self.station.written(bytes(data))


@pytest.fixture
def patch_bleak(monkeypatch):
    def install(station):
        monkeypatch.setattr(client_mod, "BleakClient", lambda *a, **k: FakeBleakClient(station))
    return install


async def test_plain_station(patch_bleak):
    station = FakeStation(encrypted=False)
    patch_bleak(station)
    client = StationClient("AA:BB", encrypted=None)
    await client.connect()
    assert not client.is_encrypted
    payload = await client.read(140, 7)
    assert int.from_bytes(payload[4:6], "big") == 410  # register 142
    await client.write(2011, 1)
    assert station.registers[2011] == 1
    await client.disconnect()


async def test_encrypted_station_handshake_read_write(patch_bleak, monkeypatch):
    signing = ec.generate_private_key(ec.SECP256R1())
    der = signing.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    monkeypatch.setattr(enc_mod, "PUBLIC_KEY_K2", der.hex())
    station = FakeStation(encrypted=True, signing_key=signing)
    patch_bleak(station)

    client = StationClient("AA:BB", encrypted=None)  # detect from the challenge
    await client.connect()
    assert client.is_encrypted
    assert int.from_bytes(await client.read(102, 1), "big") == 87
    await client.write(2012, 0)
    assert station.registers[2012] == 0
    await client.disconnect()


async def test_encrypted_station_with_wrong_signing_key(patch_bleak):
    # The real station key (K2) does not match this fake station's signature.
    station = FakeStation(encrypted=True, signing_key=ec.generate_private_key(ec.SECP256R1()))
    patch_bleak(station)
    client = StationClient("AA:BB", encrypted=True)
    with pytest.raises(StationError, match="handshake failed"):
        await client.connect()
