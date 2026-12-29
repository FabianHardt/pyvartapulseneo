# pyvartapulseneo

Async, read-only Python client for the **VARTA pulse neo** home battery. It reads the battery
locally over Modbus TCP and over the JSON API behind the battery's web interface.

> Unofficial project, not affiliated with, endorsed by or supported by VARTA AG or VARTA Storage
> GmbH. "VARTA" and "pulse neo" are trademarks of their respective owners and are used only to
> describe which device this library works with.

The library never writes to the device. It was built for the
[VARTA pulse neo Home Assistant integration](https://github.com/FabianHardt/ha-varta-pulse-neo).

## Install

```bash
pip install pyvartapulseneo
```

## Usage

```python
import asyncio

from pyvartapulseneo import ModbusClient, WebClient


async def main() -> None:
    async with ModbusClient("192.0.2.10") as modbus:
        data = await modbus.read()
        print(data.serial, data.soc, data.state, data.active_power, data.grid_power)

    # Username and password are the customer login of the web interface (https://<ip>).
    async with WebClient("192.0.2.10", "user", "password") as web:
        values = await web.read()
        print(values.soh, values.cycles, values.discharged_energy, values.module_temperature)
        for error in values.active_errors:
            print(error.code, error.description)


asyncio.run(main())
```

`ModbusClient(host, port=502, unit_id=1, timeout=5, *, guard_counters=True)` keeps one TCP connection open and reconnects
after errors. `WebClient` logs in on demand and again when the session expires. Pass an existing
`aiohttp.ClientSession` with `session=`; it needs `cookie_jar=aiohttp.CookieJar(unsafe=True)`,
because the login cookie is set for an IP address. The device uses a self-signed certificate, so
certificate verification is disabled for these requests.

### Energy counters

The battery briefly reports its energy counters as 0 while its energy management system restarts.
Code that sums up energy, such as Home Assistant's statistics, would take that for a meter reset
and count the whole history again. Both clients therefore pass the counters (`charged_energy` of
`ModbusData`, all `*_energy` values of `WebData`) through a `CounterGuard`: a reading that goes
backwards, or rises faster than plausible since the last accepted one (10 kW for the battery
counters, 100 kW for the grid and PV counters), is ignored and the last value is reported instead.
After 10 plausible readings in a row, the new level is accepted, so a real reset is picked up. The
guard keeps its state in the client, so reuse one client for all reads.
`WebData.raw` always holds the unfiltered answer. Pass `guard_counters=False` to get the raw
counters.

Errors are raised as `VartaConnectionError` (device unreachable or unexpected answer) and
`VartaAuthError` (login rejected or missing), both subclasses of `VartaError`.

## Data

### Modbus (`ModbusData`)

Power in W, energy in Wh.

| Field | Register | Notes |
|---|---|---|
| `ems_version`, `ens_version`, `software_version` | 1000, 1017, 1034 | |
| `table_version` | 1051 | |
| `timestamp` | 1052 | Unix time of the device |
| `serial` | 1054 | |
| `battery_modules` | 1064 | |
| `state`, `state_code` | 1065 | `State` enum, None for unknown codes |
| `active_power` | 1066 | positive while charging; `charge_power`, `discharge_power` split it |
| `apparent_power` | 1067 | |
| `soc` | 1068 | % |
| `charged_energy` | 1069 | AC side, lifetime |
| `capacity` | 1071 | installed capacity |
| `error_code` | 1072 | |
| `grid_power` | 1078 | negative while importing; `grid_import_power`, `grid_export_power` split it |
| `grid_frequency` | 1082 | Hz |
| `available_charge_power`, `available_discharge_power` | 1083, 1084 | |
| `usable_charge_energy`, `usable_discharge_energy` | 1085, 1086 | |
| `reactive_power` | 1087 | var |
| `pv_power` | 1102 | only with a VARTA PV sensor, else None |

Register addresses follow VARTA's public Modbus TCP documentation (table version 13) plus the
community-known error code register 1072, verified against a real device.

### Web API (`WebData`)

State of health, charge cycles, operating time, target power; lifetime energy counters (charged and
discharged on the AC side and at the battery, grid import and export, PV); grid voltage and current
per phase; battery voltage and current; minimum, maximum and average cell voltage; current charge
and discharge limits; module, ambient, inverter, charger and EMS temperatures; fan speed; active
errors with code and description. A value the device does not report is None; `raw` holds the
complete `cgi/data` answer.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest --cov=pyvartapulseneo
.venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy
```

Releases are published to PyPI by GitHub Actions when a GitHub release is created.

## License

MIT, see [LICENSE](LICENSE).
