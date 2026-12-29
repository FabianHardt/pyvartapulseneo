from __future__ import annotations

from types import SimpleNamespace

import aiohttp
import pytest
from aiohttp import web

from pyvartapulseneo import VartaAuthError, VartaConnectionError, WebClient, WebData

from .conftest import load

USER, PASSWORD = "user", "secret"
CALLS = web.AppKey("calls", dict)


DATA = web.AppKey("data", dict)


def make_app(*, data_status: int = 200, data_body: str | None = None) -> web.Application:
    sessions: set[str] = set()
    calls = {"login": 0}

    async def login(request: web.Request) -> web.Response:
        calls["login"] += 1
        form = await request.post()
        if form.get("username") != USER or form.get("password") != PASSWORD:
            return web.Response(status=401)
        resp = web.Response(text="ok")
        sessions.add("abc")
        resp.set_cookie("beaker.session.id", "abc")
        return resp

    def authorized(request: web.Request) -> bool:
        return request.cookies.get("beaker.session.id") in sessions

    async def info(request: web.Request) -> web.Response:
        return web.json_response({"pulse": {"emsSwVersion": "2.60.6"}})

    async def data(request: web.Request) -> web.Response:
        if not authorized(request):
            return web.Response(status=401)
        if data_body is not None:
            return web.Response(status=data_status, text=data_body)
        return web.json_response(request.app[DATA], status=data_status)

    async def error(request: web.Request) -> web.Response:
        if not authorized(request):
            return web.Response(status=403)
        return web.json_response(load("cgi_error.json"))

    app = web.Application()
    app[CALLS] = calls
    app[DATA] = load("cgi_data.json")
    app.router.add_post("/cgi/login", login)
    app.router.add_get("/cgi/info", info)
    app.router.add_get("/cgi/data", data)
    app.router.add_get("/cgi/error", error)
    return app


async def _client(aiohttp_server, app, **kwargs) -> WebClient:
    server = await aiohttp_server(app)
    return WebClient("127.0.0.1", base_url=str(server.make_url("/")), **kwargs)


async def test_read_logs_in_and_parses(aiohttp_server):
    app = make_app()
    async with await _client(aiohttp_server, app, username=USER, password=PASSWORD) as client:
        data = await client.read()
        await client.read()
    assert app[CALLS]["login"] == 1
    assert data.soh == 85
    assert data.cycles == 686
    assert data.charged_energy == pytest.approx(7_549_266_446 / 3600)
    assert data.grid_import_energy == pytest.approx(38_504_419_335 / 3600)
    assert data.battery_voltage == pytest.approx(48.0)
    assert data.cell_voltage_max == pytest.approx(3.473)
    assert data.grid_current_l1 == pytest.approx(-3.38)
    assert data.module_temperature == 24
    assert data.ems_temperature == pytest.approx(25.7)
    assert data.fan_speed == pytest.approx(39.1)
    assert data.charger_temperature == 33
    assert data.active_errors[0].code == "ERR_PU_ENS_UGRID_LOW"
    assert data.active_errors[0].description == "ENS: Grid voltage too low"
    assert data.raw["pulse"]["procImg"]["soh_pct"] == 85


async def test_info_needs_no_login(aiohttp_server):
    app = make_app()
    async with await _client(aiohttp_server, app) as client:
        assert (await client.info())["pulse"]["emsSwVersion"] == "2.60.6"
    assert app[CALLS]["login"] == 0


async def test_wrong_password(aiohttp_server):
    async with await _client(aiohttp_server, make_app(), username=USER, password="wrong") as client:
        with pytest.raises(VartaAuthError):
            await client.read()


async def test_no_credentials(aiohttp_server):
    async with await _client(aiohttp_server, make_app()) as client:
        assert not client.has_credentials
        with pytest.raises(VartaAuthError):
            await client.read()
        with pytest.raises(VartaAuthError):
            await client.login()


async def test_server_error(aiohttp_server):
    app = make_app(data_status=500, data_body="boom")
    async with await _client(aiohttp_server, app, username=USER, password=PASSWORD) as client:
        with pytest.raises(VartaConnectionError):
            await client.read()


async def test_invalid_json(aiohttp_server):
    app = make_app(data_body="<html>")
    async with await _client(aiohttp_server, app, username=USER, password=PASSWORD) as client:
        with pytest.raises(VartaConnectionError, match="invalid JSON"):
            await client.read()


async def test_unexpected_answer(aiohttp_server):
    app = make_app(data_body="[1, 2]")
    async with await _client(aiohttp_server, app, username=USER, password=PASSWORD) as client:
        with pytest.raises(VartaConnectionError, match="unexpected"):
            await client.read()


async def test_unreachable():
    async with WebClient("127.0.0.1", USER, PASSWORD, base_url="http://127.0.0.1:1") as client:
        with pytest.raises(VartaConnectionError):
            await client.read()


async def test_passed_session_is_not_closed(aiohttp_server):
    app = make_app()
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as session:
        server = await aiohttp_server(app)
        client = WebClient(
            "127.0.0.1", USER, PASSWORD, session=session, base_url=str(server.make_url("/"))
        )
        assert (await client.read()).soh == 85
        await client.close()
        assert not session.closed


def test_missing_values_are_none():
    data = WebData.from_api({"pulse": {"procImg": {"soh_pct": True, "cycles": "x"}}}, None)
    assert data.soh is None
    assert data.cycles is None
    assert data.grid_voltage is None
    assert data.active_errors == []


async def test_counter_drop_is_ignored(aiohttp_server):
    app = make_app()
    async with await _client(aiohttp_server, app, username=USER, password=PASSWORD) as client:
        first = await client.read()
        app[DATA]["pulse"]["procImg"]["counters"]["energyCounterAcIn_Ws"] = 0
        second = await client.read()
    assert first.charged_energy is not None
    assert second.charged_energy == first.charged_energy
    assert second.raw["pulse"]["procImg"]["counters"]["energyCounterAcIn_Ws"] == 0


async def test_counter_guard_can_be_disabled(aiohttp_server):
    app = make_app()
    async with await _client(
        aiohttp_server, app, username=USER, password=PASSWORD, guard_counters=False
    ) as client:
        await client.read()
        app[DATA]["pulse"]["procImg"]["counters"]["energyCounterAcIn_Ws"] = 0
        second = await client.read()
    assert second.charged_energy == 0


@pytest.mark.parametrize(
    ("raw_key", "attribute", "power", "accepted"),
    [
        ("energyCounterHouseIn_Ws", "grid_import_energy", 12_000, True),
        ("energyCounterHouseOut_Ws", "grid_export_energy", 12_000, True),
        ("energyCounterPvOut_Ws", "pv_energy", 12_000, True),
        ("energyCounterHouseIn_Ws", "grid_import_energy", 200_000, False),
        ("energyCounterAcIn_Ws", "charged_energy", 12_000, False),
    ],
)
async def test_counter_limits(aiohttp_server, monkeypatch, raw_key, attribute, power, accepted):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr("pyvartapulseneo.web.time", SimpleNamespace(monotonic=lambda: clock.now))
    app = make_app()
    counters = app[DATA]["pulse"]["procImg"]["counters"]
    start = counters[raw_key] = 3_600_000
    async with await _client(aiohttp_server, app, username=USER, password=PASSWORD) as client:
        await client.read()
        for minute in (1, 2, 3):
            clock.now = 60.0 * minute
            counters[raw_key] = start + power * 60 * minute
            value = getattr(await client.read(), attribute)
            assert value == pytest.approx((counters[raw_key] if accepted else start) / 3600)
