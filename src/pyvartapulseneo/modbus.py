"""Async Modbus TCP client for the VARTA pulse neo."""

from __future__ import annotations

import asyncio
import contextlib
import struct
import time
from dataclasses import dataclass, replace
from enum import StrEnum

from .counter import CounterGuard
from .exceptions import VartaConnectionError

READ_HOLDING_REGISTERS = 3

BLOCK_START = 1000
BLOCK_COUNT = 92  # 1000..1091
PV_REGISTER = 1102


class State(StrEnum):
    BUSY = "busy"
    RUN = "run"
    CHARGE = "charge"
    DISCHARGE = "discharge"
    STANDBY = "standby"
    ERROR = "error"
    PASSIVE = "passive"
    ISLANDING = "islanding"
    DEEP_SLEEP = "deep_sleep"
    SHUTDOWN = "shutdown"
    OFF = "off"


STATE_CODES: dict[int, State] = {
    0: State.BUSY,
    1: State.RUN,
    2: State.CHARGE,
    3: State.DISCHARGE,
    4: State.STANDBY,
    5: State.ERROR,
    6: State.PASSIVE,
    7: State.ISLANDING,
    8: State.DEEP_SLEEP,
    99: State.SHUTDOWN,
    100: State.OFF,
}


@dataclass(frozen=True, slots=True)
class ModbusData:
    """Values of one Modbus read. Power in W, energy in Wh, frequency in Hz."""

    ems_version: str
    ens_version: str
    software_version: str
    table_version: int
    timestamp: int
    serial: str
    battery_modules: int
    state: State | None
    state_code: int
    active_power: int
    apparent_power: int
    soc: int
    charged_energy: int
    capacity: int
    error_code: int
    grid_power: int
    grid_frequency: float
    available_charge_power: int
    available_discharge_power: int
    usable_charge_energy: int
    usable_discharge_energy: int
    reactive_power: int
    pv_power: int | None

    @property
    def charge_power(self) -> int:
        return max(self.active_power, 0)

    @property
    def discharge_power(self) -> int:
        return max(-self.active_power, 0)

    @property
    def grid_import_power(self) -> int:
        return max(-self.grid_power, 0)

    @property
    def grid_export_power(self) -> int:
        return max(self.grid_power, 0)


def _int16(value: int) -> int:
    return value - 0x10000 if value & 0x8000 else value


def _uint32_low_first(low: int, high: int) -> int:
    return (high << 16) | low


def _string(registers: list[int]) -> str:
    # The pulse neo stores one ASCII character per register.
    chars = []
    for reg in registers:
        for byte in (reg >> 8, reg & 0xFF):
            if 32 <= byte < 127:
                chars.append(chr(byte))
    return "".join(chars).strip()


def decode(block: list[int], pv_power: int | None = None) -> ModbusData:
    """Decode the registers BLOCK_START .. BLOCK_START + BLOCK_COUNT - 1."""
    if len(block) < BLOCK_COUNT:
        raise VartaConnectionError(f"Expected {BLOCK_COUNT} registers, got {len(block)}")

    def r(address: int) -> int:
        return block[address - BLOCK_START]

    def regs(address: int, count: int) -> list[int]:
        return block[address - BLOCK_START : address - BLOCK_START + count]

    return ModbusData(
        ems_version=_string(regs(1000, 17)),
        ens_version=_string(regs(1017, 17)),
        software_version=_string(regs(1034, 17)),
        table_version=r(1051),
        timestamp=_uint32_low_first(r(1052), r(1053)),
        serial=_string(regs(1054, 10)),
        battery_modules=r(1064),
        state=STATE_CODES.get(r(1065)),
        state_code=r(1065),
        active_power=_int16(r(1066)),
        apparent_power=_int16(r(1067)),
        soc=r(1068),
        charged_energy=_uint32_low_first(r(1069), r(1070)),
        capacity=r(1071) * 10,
        error_code=r(1072),
        grid_power=_int16(r(1078)),
        grid_frequency=r(1082) / 100,
        available_charge_power=r(1083),
        available_discharge_power=r(1084),
        usable_charge_energy=r(1085),
        usable_discharge_energy=r(1086),
        reactive_power=_int16(r(1087)),
        pv_power=pv_power,
    )


class ModbusClient:
    """Reads holding registers over one persistent TCP connection. Never writes.

    `read()` passes the charged energy counter through a `CounterGuard` unless
    `guard_counters` is False.
    """

    def __init__(
        self,
        host: str,
        port: int = 502,
        unit_id: int = 1,
        timeout: float = 5,
        *,
        guard_counters: bool = True,
    ) -> None:
        self._host = host
        self._port = port
        self._unit_id = unit_id
        self._timeout = timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._tid = 0
        self._lock = asyncio.Lock()
        self._charged = CounterGuard() if guard_counters else None

    async def __aenter__(self) -> ModbusClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            with contextlib.suppress(OSError):
                await self._writer.wait_closed()
        self._reader = self._writer = None

    async def read_registers(self, address: int, count: int) -> list[int]:
        async with self._lock:
            try:
                return await asyncio.wait_for(self._read(address, count), self._timeout)
            except (TimeoutError, OSError, asyncio.IncompleteReadError) as err:
                await self.close()
                raise VartaConnectionError(f"Reading {address}+{count} failed: {err!r}") from err

    async def _read(self, address: int, count: int) -> list[int]:
        if self._writer is None:
            self._reader, self._writer = await asyncio.open_connection(self._host, self._port)
        assert self._reader is not None
        self._tid = (self._tid + 1) % 0x10000
        self._writer.write(
            struct.pack(
                ">HHHBBHH", self._tid, 0, 6, self._unit_id, READ_HOLDING_REGISTERS, address, count
            )
        )
        await self._writer.drain()
        tid, _, length, _ = struct.unpack(">HHHB", await self._reader.readexactly(7))
        pdu = await self._reader.readexactly(length - 1)
        if tid != self._tid:
            # A late answer to a timed-out request: the stream is out of sync, reconnect.
            await self.close()
            raise VartaConnectionError(f"Unexpected transaction id {tid}")
        if pdu[0] & 0x80:
            raise VartaConnectionError(f"Device returned Modbus exception {pdu[1]}")
        return list(struct.unpack(f">{pdu[1] // 2}H", pdu[2 : 2 + pdu[1]]))

    async def read(self) -> ModbusData:
        """Read all values. The PV register is optional and None if the device rejects it."""
        block = await self.read_registers(BLOCK_START, BLOCK_COUNT)
        try:
            pv = (await self.read_registers(PV_REGISTER, 1))[0]
        except VartaConnectionError:
            pv = None
        data = decode(block, pv)
        if self._charged is None:
            return data
        charged = self._charged.update(data.charged_energy, time.monotonic())
        assert charged is not None
        return replace(data, charged_energy=int(charged))
