"""Async client for the JSON API behind the pulse neo web interface (read only)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from typing import Any

import aiohttp

from .counter import MAX_HOUSE_POWER_W, MAX_POWER_W, CounterGuard
from .exceptions import VartaAuthError, VartaConnectionError

DEFAULT_TIMEOUT = aiohttp.ClientTimeout(total=10)

ENERGY_COUNTERS = {
    "charged_energy": MAX_POWER_W,
    "discharged_energy": MAX_POWER_W,
    "battery_charged_energy": MAX_POWER_W,
    "battery_discharged_energy": MAX_POWER_W,
    "grid_import_energy": MAX_HOUSE_POWER_W,
    "grid_export_energy": MAX_HOUSE_POWER_W,
    "pv_energy": MAX_HOUSE_POWER_W,
}


def _get(data: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _num(data: Any, *path: str, scale: float = 1) -> float | None:
    value = _get(data, *path)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value * scale if scale != 1 else value


@dataclass(frozen=True, slots=True)
class DeviceError:
    code: str | None
    description: str | None
    description_de: str | None
    last_seen: str | None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> DeviceError:
        return cls(
            code=raw.get("ERRENUM"),
            description=raw.get("DESCREN"),
            description_de=raw.get("DESCRDE"),
            last_seen=raw.get("LastSeen"),
        )


@dataclass(frozen=True, slots=True)
class WebData:
    """Values of `cgi/data` and `cgi/error`.

    Units: %, W, Wh, V, A, °C, minutes. A value the device does not report is None.
    """

    soh: float | None = None
    cycles: float | None = None
    target_power: float | None = None
    active_minutes: float | None = None
    charged_energy: float | None = None
    discharged_energy: float | None = None
    battery_charged_energy: float | None = None
    battery_discharged_energy: float | None = None
    grid_import_energy: float | None = None
    grid_export_energy: float | None = None
    pv_energy: float | None = None
    grid_voltage: float | None = None
    grid_current_l1: float | None = None
    grid_current_l2: float | None = None
    grid_current_l3: float | None = None
    battery_voltage: float | None = None
    battery_current: float | None = None
    cell_voltage_min: float | None = None
    cell_voltage_max: float | None = None
    cell_voltage_avg: float | None = None
    max_charge_current: float | None = None
    max_discharge_current: float | None = None
    max_charge_power: float | None = None
    max_discharge_power: float | None = None
    module_temperature: float | None = None
    module_temperature_1: float | None = None
    module_temperature_2: float | None = None
    ambient_temperature: float | None = None
    inverter_temperature: float | None = None
    charger_temperature: float | None = None
    ems_temperature: float | None = None
    fan_speed: float | None = None
    active_errors: list[DeviceError] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any], errors: dict[str, Any] | None = None) -> WebData:
        pulse = _get(data, "pulse")
        proc = _get(pulse, "procImg")
        counters = _get(proc, "counters")
        bm = _get(pulse, "bmAct")
        inv = _get(pulse, "invAct")
        ws_to_wh = 1 / 3600
        active = _get(errors, "active_errors")
        return cls(
            soh=_num(proc, "soh_pct"),
            cycles=_num(proc, "cycles"),
            target_power=_num(proc, "pTarget_W"),
            active_minutes=_num(counters, "countActiveMinutes_m"),
            charged_energy=_num(counters, "energyCounterAcIn_Ws", scale=ws_to_wh),
            discharged_energy=_num(counters, "energyCounterAcOut_Ws", scale=ws_to_wh),
            battery_charged_energy=_num(counters, "energyCounterBattIn_Ws", scale=ws_to_wh),
            battery_discharged_energy=_num(counters, "energyCounterBattOut_Ws", scale=ws_to_wh),
            grid_import_energy=_num(counters, "energyCounterHouseIn_Ws", scale=ws_to_wh),
            grid_export_energy=_num(counters, "energyCounterHouseOut_Ws", scale=ws_to_wh),
            pv_energy=_num(counters, "energyCounterPvOut_Ws", scale=ws_to_wh),
            grid_voltage=_num(proc, "gridVoltage_V"),
            grid_current_l1=_num(pulse, "emeterAct", "iL1ActiveGrid_cA", scale=0.01),
            grid_current_l2=_num(pulse, "emeterAct", "iL2ActiveGrid_cA", scale=0.01),
            grid_current_l3=_num(pulse, "emeterAct", "iL3ActiveGrid_cA", scale=0.01),
            battery_voltage=_num(bm, "batteryVoltage_cV", scale=0.01),
            battery_current=_num(bm, "batteryCurrent_dA", scale=0.1),
            cell_voltage_min=_num(bm, "minCellVoltage_mV", scale=0.001),
            cell_voltage_max=_num(bm, "maxCellVoltage_mV", scale=0.001),
            cell_voltage_avg=_num(bm, "avgCellVoltage_mV", scale=0.001),
            max_charge_current=_num(bm, "maxChargeCurrent_A"),
            max_discharge_current=_num(bm, "maxDischargeCurrent_A"),
            max_charge_power=_num(proc, "maxChargePower_W"),
            max_discharge_power=_num(proc, "maxDischargePower_W"),
            module_temperature=_num(bm, "modTempAvg_C"),
            module_temperature_1=_num(bm, "modTemp1_C"),
            module_temperature_2=_num(bm, "modTemp2_C"),
            ambient_temperature=_num(inv, "tempAmbient_C"),
            inverter_temperature=_num(inv, "tempIgbtHb_C"),
            charger_temperature=_num(pulse, "dcdcAct", "tempElectronic_C"),
            ems_temperature=_num(pulse, "tempEms_dC", scale=0.1),
            fan_speed=_num(inv, "fanSpd_dPct", scale=0.1),
            active_errors=[DeviceError.from_dict(e) for e in active if isinstance(e, dict)]
            if isinstance(active, list)
            else [],
            raw=data,
        )


class WebClient:
    """Reads `cgi/info`, `cgi/data` and `cgi/error`.

    The device serves a self-signed certificate, so certificate checks are off. The login is a
    session cookie set for the device's IP address: a passed-in session needs a cookie jar created
    with `aiohttp.CookieJar(unsafe=True)`. `read()` passes the energy counters through a
    `CounterGuard` unless `guard_counters` is False.
    """

    def __init__(
        self,
        host: str,
        username: str | None = None,
        password: str | None = None,
        *,
        session: aiohttp.ClientSession | None = None,
        base_url: str | None = None,
        guard_counters: bool = True,
    ) -> None:
        self._base = (base_url or f"https://{host}").rstrip("/") + "/"
        self._username = username
        self._password = password
        self._session = session
        self._own_session = session is None
        self._counters = (
            {key: CounterGuard(limit) for key, limit in ENERGY_COUNTERS.items()}
            if guard_counters
            else {}
        )

    @property
    def has_credentials(self) -> bool:
        return bool(self._username and self._password)

    def _client(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                cookie_jar=aiohttp.CookieJar(unsafe=True), timeout=DEFAULT_TIMEOUT
            )
        return self._session

    async def close(self) -> None:
        if self._own_session and self._session is not None:
            await self._session.close()
            self._session = None

    async def __aenter__(self) -> WebClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def login(self) -> None:
        if not self.has_credentials:
            raise VartaAuthError("No username and password given")
        form = aiohttp.FormData({"username": self._username, "password": self._password})
        try:
            async with self._client().post(self._base + "cgi/login", data=form, ssl=False) as resp:
                if resp.status in (401, 403, 423):
                    raise VartaAuthError(f"Login rejected ({resp.status})")
                resp.raise_for_status()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise VartaConnectionError(f"Login failed: {err!r}") from err

    async def _get(self, path: str, *, retry: bool = True) -> dict[str, Any]:
        try:
            async with self._client().get(self._base + path, ssl=False) as resp:
                if resp.status in (401, 403):
                    if retry and self.has_credentials:
                        await self.login()
                        return await self._get(path, retry=False)
                    raise VartaAuthError(f"{path}: not authorized ({resp.status})")
                resp.raise_for_status()
                result = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise VartaConnectionError(f"{path}: {err!r}") from err
        except ValueError as err:
            raise VartaConnectionError(f"{path}: invalid JSON") from err
        if not isinstance(result, dict):
            raise VartaConnectionError(f"{path}: unexpected answer")
        return result

    async def info(self) -> dict[str, Any]:
        """Device and firmware information. Needs no login."""
        return await self._get("cgi/info")

    async def read(self) -> WebData:
        """Read `cgi/data` and `cgi/error`. Logs in when needed."""
        data = await self._get("cgi/data")
        errors = await self._get("cgi/error")
        result = WebData.from_api(data, errors)
        if not self._counters:
            return result
        now = time.monotonic()
        guarded: dict[str, Any] = {
            key: guard.update(getattr(result, key), now) for key, guard in self._counters.items()
        }
        return replace(result, **guarded)
