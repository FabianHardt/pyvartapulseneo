from __future__ import annotations

import asyncio
import struct

import pytest

from pyvartapulseneo import ModbusClient, State, VartaConnectionError, decode

from .conftest import REAL_BLOCK, block_with


def test_decode_real_registers():
    data = decode(REAL_BLOCK, 0)
    assert data.ems_version == "2.60.6"
    assert data.software_version == "1.5.4"
    assert data.serial == "123456789"
    assert data.table_version == 13
    assert data.battery_modules == 1
    assert data.state is State.STANDBY
    assert data.capacity == 5860
    assert data.charged_energy == 2_097_018
    assert data.grid_power == -1277
    assert data.grid_import_power == 1277
    assert data.grid_export_power == 0
    assert data.grid_frequency == 50.0
    assert data.available_charge_power == 2500
    assert data.usable_charge_energy == 5867
    assert data.usable_discharge_energy == 0
    assert data.timestamp == 1_797_796_073


def test_signed_values():
    data = decode(block_with(r1066=-1500, r1087=-120), None)
    assert data.active_power == -1500
    assert data.discharge_power == 1500
    assert data.charge_power == 0
    assert data.reactive_power == -120
    assert decode(block_with(r1066=800), None).charge_power == 800


def test_unknown_state():
    data = decode(block_with(r1065=42))
    assert data.state is None
    assert data.state_code == 42


def test_short_block():
    with pytest.raises(VartaConnectionError):
        decode(REAL_BLOCK[:10])


class FakeDevice:
    """Minimal Modbus TCP server answering function code 3 from a register map."""

    def __init__(self, registers: dict[int, int], *, delay: float = 0, wrong_tid: bool = False):
        self.registers = registers
        self.delay = delay
        self.wrong_tid = wrong_tid
        self.requests: list[tuple[int, int, int]] = []
        self.connections = 0

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        try:
            while True:
                tid, _, _, unit, fc, address, count = struct.unpack(
                    ">HHHBBHH", await reader.readexactly(12)
                )
                self.requests.append((unit, address, count))
                await asyncio.sleep(self.delay)
                if self.wrong_tid:
                    tid = (tid + 7) % 0x10000
                values = [self.registers.get(address + i) for i in range(count)]
                if None in values:
                    pdu = struct.pack(">BB", fc | 0x80, 2)
                else:
                    pdu = struct.pack(f">BB{count}H", fc, count * 2, *values)
                writer.write(struct.pack(">HHHB", tid, 0, len(pdu) + 1, unit) + pdu)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()


async def _serve(device: FakeDevice):
    server = await asyncio.start_server(device.handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def test_client_reads_block_and_pv():
    device = FakeDevice({1000 + i: v for i, v in enumerate(REAL_BLOCK)} | {1102: 321})
    server, port = await _serve(device)
    async with server, ModbusClient("127.0.0.1", port, unit_id=255) as client:
        data = await client.read()
        await client.read()
    assert data.serial == "123456789"
    assert data.pv_power == 321
    assert device.requests[0] == (255, 1000, 92)
    assert device.connections == 1


async def test_pv_register_rejected():
    device = FakeDevice({1000 + i: v for i, v in enumerate(REAL_BLOCK)})
    server, port = await _serve(device)
    async with server, ModbusClient("127.0.0.1", port) as client:
        data = await client.read()
    assert data.pv_power is None
    assert data.soc == 0


async def test_timeout_reconnects():
    device = FakeDevice({1000 + i: v for i, v in enumerate(REAL_BLOCK)}, delay=0.3)
    server, port = await _serve(device)
    async with server, ModbusClient("127.0.0.1", port, timeout=0.1) as client:
        with pytest.raises(VartaConnectionError):
            await client.read()
        device.delay = 0
        assert (await client.read()).serial == "123456789"
    assert device.connections == 2


async def test_transaction_id_mismatch():
    device = FakeDevice({1000 + i: v for i, v in enumerate(REAL_BLOCK)}, wrong_tid=True)
    server, port = await _serve(device)
    async with server, ModbusClient("127.0.0.1", port) as client:
        with pytest.raises(VartaConnectionError, match="transaction id"):
            await client.read_registers(1000, 92)


async def test_unreachable():
    async with ModbusClient("127.0.0.1", 1, timeout=1) as client:
        with pytest.raises(VartaConnectionError):
            await client.read()


@pytest.mark.parametrize(("guard", "expected"), [(True, 2_097_018), (False, 0)])
async def test_charged_energy_drop(guard, expected):
    device = FakeDevice({1000 + i: v for i, v in enumerate(REAL_BLOCK)} | {1102: 0})
    server, port = await _serve(device)
    async with server, ModbusClient("127.0.0.1", port, guard_counters=guard) as client:
        await client.read()
        device.registers[1069] = device.registers[1070] = 0
        data = await client.read()
    assert data.charged_energy == expected
