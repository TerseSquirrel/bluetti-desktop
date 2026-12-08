"""One persistent BLE connection to a Bluetti power station.

Modbus-over-GATT: requests go to characteristic FF02, responses arrive as
notifications on FF01, possibly split over several packets.

Newer firmware (Elite 200 V2, AC180, AC70, ...) wraps every frame in AES after
a key exchange the station starts right after we subscribe. The crypto
primitives come from bluetti-bt-lib (``BluettiEncryption``); the framing,
fragment reassembly and request/response matching live here, so the connection
stays open between polls instead of reconnecting and redoing the handshake for
every reading.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Callable

from bleak import BleakClient
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bluetti_bt_lib.bluetooth.encryption import (
    AES_BLOCK_SIZE,
    BluettiEncryption,
    Message,
    MessageType,
)
from bluetti_bt_lib.const import NOTIFY_UUID, WRITE_UUID
from bluetti_bt_lib.registers import DeviceRegister, ReadableRegisters, WriteableRegister

_LOGGER = logging.getLogger(__name__)

KEX_MAGIC = b"**"


class StationError(Exception):
    """A user-presentable failure talking to the station."""


def hexsum(body: bytes) -> bytes:
    return (sum(body) & 0xFFFF).to_bytes(2, "big")


def is_challenge(data: bytes) -> bool:
    """The station's plain key-exchange challenge: ``2a 2a 01 04 <4 bytes> <sum>``."""
    return (
        len(data) == 10
        and data[:4] == b"\x2a\x2a\x01\x04"
        and hexsum(data[2:8]) == data[8:10]
    )


def encrypted_frame_length(buffer: bytes | bytearray, secure: bool) -> int | None:
    """Total length of the encrypted frame at the start of ``buffer``."""
    if len(buffer) < 2:
        return None
    length = (buffer[0] << 8) | buffer[1]
    header = 6 if secure else 2
    return header + (length + AES_BLOCK_SIZE - 1) // AES_BLOCK_SIZE * AES_BLOCK_SIZE


def expected_response_size(cmd: DeviceRegister, buffer: bytes | bytearray) -> int:
    if cmd.is_exception_response(buffer):
        return 5
    return cmd.response_size()


class StationClient:
    """Async client. Use ``connect()``, then ``read()``/``write()``, then ``disconnect()``.

    Requests are serialized with a lock; each waits for its own response.
    """

    def __init__(
        self,
        device: BLEDevice | str,
        *,
        encrypted: bool | None = None,
        on_disconnect: Callable[[], None] | None = None,
        log: Callable[[str], None] | None = None,
    ):
        self._device = device
        self._encrypted_hint = encrypted
        self._on_disconnect = on_disconnect
        self._log = log or (lambda msg: _LOGGER.debug(msg))

        self._client: BleakClient | None = None
        self._lock = asyncio.Lock()
        self._encryption: BluettiEncryption | None = None
        self._enc_buffer = bytearray()
        self._handshake_done: asyncio.Event = asyncio.Event()
        self._challenge_seen: asyncio.Event = asyncio.Event()
        self._handshake_error: str | None = None

        self._pending_cmd: DeviceRegister | None = None
        self._pending_future: asyncio.Future[bytes] | None = None
        self._response = bytearray()
        self._closing = False

    # ------------------------------------------------------------------ state

    @property
    def is_connected(self) -> bool:
        return self._client is not None and self._client.is_connected

    @property
    def is_encrypted(self) -> bool:
        return self._encryption is not None

    # ------------------------------------------------------------ connection

    async def connect(self, timeout: float = 20.0) -> None:
        self._closing = False
        self._reset_session()
        client = BleakClient(
            self._device,
            disconnected_callback=self._disconnected,
            timeout=timeout,
        )
        self._log(f"Connecting to {self._address()}…")
        try:
            await client.connect()
        except (BleakError, asyncio.TimeoutError, OSError) as err:
            raise StationError(f"Cannot connect: {err or type(err).__name__}") from err
        self._client = client

        if self._encrypted_hint:
            self._encryption = BluettiEncryption()

        try:
            await client.start_notify(NOTIFY_UUID, self._notified)
        except (BleakError, OSError) as err:
            await self._safe_disconnect()
            raise StationError(
                f"Not a Bluetti station, or it refused notifications: {err}"
            ) from err
        self._log("Subscribed to notifications")

        # Encrypted stations send their challenge right after we subscribe. If
        # the scan did not tell us, give it a moment to show up.
        if self._encrypted_hint is None:
            try:
                await asyncio.wait_for(self._challenge_seen.wait(), timeout=2.5)
            except asyncio.TimeoutError:
                self._log("No key-exchange challenge: plain (unencrypted) protocol")

        if self._encryption is not None:
            try:
                await asyncio.wait_for(self._handshake_done.wait(), timeout=15)
            except asyncio.TimeoutError:
                await self._safe_disconnect()
                raise StationError(
                    "Encryption handshake did not finish. Close the BLUETTI phone app "
                    "(the station accepts one connection at a time) and try again."
                ) from None
            if self._handshake_error is not None:
                await self._safe_disconnect()
                raise StationError(f"Encryption handshake failed: {self._handshake_error}")
            self._log("Encryption handshake complete")

    async def disconnect(self) -> None:
        self._closing = True
        await self._safe_disconnect()

    async def _safe_disconnect(self) -> None:
        client, self._client = self._client, None
        self._fail_pending(StationError("Disconnected"))
        if client is None:
            return
        try:
            if client.is_connected:
                try:
                    await client.stop_notify(NOTIFY_UUID)
                except (BleakError, OSError, KeyError):
                    pass
                await client.disconnect()
        except (BleakError, OSError) as err:
            self._log(f"Disconnect error (ignored): {err}")

    def _disconnected(self, _client: BleakClient) -> None:
        self._log("Connection closed" if self._closing else "Connection lost")
        self._fail_pending(StationError("Connection lost"))
        if not self._closing and self._on_disconnect:
            self._on_disconnect()

    def _reset_session(self) -> None:
        self._encryption = None
        self._enc_buffer.clear()
        self._handshake_done = asyncio.Event()
        self._challenge_seen = asyncio.Event()
        self._handshake_error = None

    def _address(self) -> str:
        return self._device if isinstance(self._device, str) else self._device.address

    # --------------------------------------------------------------- requests

    async def read(self, address: int, count: int, timeout: float = 5.0) -> bytes:
        """Read ``count`` 16-bit registers from ``address``; returns the raw payload."""
        cmd = ReadableRegisters(address, count)
        resp = await self._request(cmd, timeout)
        return cmd.parse_response(resp)

    async def write(self, address: int, value: int, timeout: float = 5.0) -> None:
        """Write one 16-bit register (Modbus function 6)."""
        cmd = WriteableRegister(address, value)
        await self._request(cmd, timeout)

    async def _request(self, cmd: DeviceRegister, timeout: float) -> bytes:
        async with self._lock:
            if not self.is_connected:
                raise StationError("Not connected")
            data = bytes(cmd)
            if self._encryption is not None:
                if not self._encryption.is_ready_for_commands:
                    raise StationError("Encryption handshake not finished")
                data = self._encryption.aes_encrypt(
                    data, self._encryption.secure_aes_key, None
                )
            loop = asyncio.get_running_loop()
            self._pending_cmd = cmd
            self._pending_future = loop.create_future()
            self._response = bytearray()
            try:
                self._log(f"TX {bytes(cmd).hex(' ')}")
                await self._write_raw(data)
                resp = await asyncio.wait_for(self._pending_future, timeout)
            except asyncio.TimeoutError:
                raise StationError("No response from the power station") from None
            finally:
                self._pending_cmd = None
                self._pending_future = None

            if not cmd.is_valid_response(resp):
                raise StationError("Bad checksum in response")
            if cmd.is_exception_response(resp):
                raise StationError(f"Station refused the request (Modbus code {resp[2]})")
            return resp

    async def _write_raw(self, data: bytes) -> None:
        assert self._client is not None
        try:
            await self._client.write_gatt_char(WRITE_UUID, data, response=True)
        except (BleakError, OSError) as err:
            raise StationError(f"Write failed: {err}") from err

    def _fail_pending(self, err: Exception) -> None:
        fut = self._pending_future
        if fut is not None and not fut.done():
            fut.set_exception(err)

    # ---------------------------------------------------------- notifications

    def _notified(self, _char, data: bytearray) -> None:
        data = bytes(data)
        if self._encryption is None and self._encrypted_hint is not False and not self._response \
                and is_challenge(data):
            self._log("Station uses BLE encryption; starting key exchange")
            self._encryption = BluettiEncryption()

        if self._encryption is None:
            self._deliver(data)
            return
        try:
            self._handle_encrypted(data)
        except Exception as err:  # crypto/protocol errors end the session
            # Some (e.g. cryptography's InvalidSignature) have an empty message.
            reason = str(err) or type(err).__name__
            self._log(f"Encryption error: {reason}")
            self._handshake_error = reason
            self._handshake_done.set()
            self._fail_pending(StationError(f"Encryption error: {reason}"))

    def _handle_encrypted(self, data: bytes) -> None:
        enc = self._encryption
        assert enc is not None

        if not self._enc_buffer and data[:2] == KEX_MAGIC:
            msg = Message(data)
            if msg.body[0] == MessageType.CHALLENGE.value:
                if enc.is_ready_for_commands:
                    raise RuntimeError("station restarted the key exchange")
                self._challenge_seen.set()
                reply = enc.msg_challenge(msg)
                if reply is None:
                    raise RuntimeError("bad challenge")
                self._send_soon(reply)
            elif msg.body[0] == MessageType.CHALLENGE_ACCEPTED.value:
                self._log("Challenge accepted")
            return

        if enc.unsecure_aes_key is None:
            return  # encrypted data before a challenge: not for us

        self._enc_buffer.extend(data)
        while True:
            secure = enc.secure_aes_key is not None
            length = encrypted_frame_length(self._enc_buffer, secure)
            if length is None or len(self._enc_buffer) < length:
                return
            frame = bytes(self._enc_buffer[:length])
            del self._enc_buffer[:length]
            key, iv = enc.getKeyIv()
            plain = enc.aes_decrypt(frame, key, iv)

            if plain[:2] == KEX_MAGIC:
                msg = Message(plain)
                kind = msg.body[0]
                if kind == MessageType.PEER_PUBKEY.value:
                    self._send_soon(enc.msg_peer_pubkey(msg))
                elif kind == MessageType.PUBKEY_ACCEPTED.value:
                    enc.msg_key_accepted(msg)
                    self._handshake_done.set()
                continue
            self._deliver(plain)

    def _send_soon(self, data: bytes) -> None:
        async def send():
            try:
                await self._write_raw(data)
            except StationError as err:
                self._handshake_error = str(err) or "write failed"
                self._handshake_done.set()

        asyncio.get_running_loop().create_task(send())

    def _deliver(self, data: bytes) -> None:
        """Collect a (decrypted) Modbus response."""
        cmd, fut = self._pending_cmd, self._pending_future
        if cmd is None or fut is None or fut.done():
            return
        self._response.extend(data)
        size = expected_response_size(cmd, self._response)
        if len(self._response) >= size:
            resp = bytes(self._response[:size])
            self._log(f"RX {resp.hex(' ')}")
            fut.set_result(resp)
