"""AC-2 / TR-6.1：Zabbix 适配器参数拼装与归一化（Mock JSON-RPC）。"""
from __future__ import annotations

import pytest

from app.core.exceptions import IntegrationError
from app.integrations.zabbix.client import ZabbixClient


@pytest.fixture
def client_zx():
    return ZabbixClient({"url": "http://zabbix.example", "api_token": "tok"})


async def test_search_hosts_normalized(client_zx, monkeypatch):
    captured = {}

    async def fake_call(method, params=None):
        captured["method"] = method
        captured["params"] = params
        return [
            {"hostid": "1", "host": "web01", "name": "Web-01", "status": "0",
             "interfaces": [{"ip": "10.0.0.1", "dns": "", "useip": "1"}]},
        ]

    monkeypatch.setattr(client_zx, "_call", fake_call)
    hosts = await client_zx.search_hosts(keyword="web", limit=5)
    assert captured["method"] == "host.get"
    assert captured["params"]["search"] == {"host": "web", "name": "web"}
    assert hosts == [{
        "host_id": "1", "host": "web01", "name": "Web-01",
        "ip": "10.0.0.1", "monitored": True,
    }]


async def test_history_sorted_ascending(client_zx, monkeypatch):
    async def fake_call(method, params=None):
        assert method == "history.get"
        assert params["history"] == 0
        assert params["time_from"] <= params["time_till"]
        return [
            {"clock": "300", "value": "3"},
            {"clock": "100", "value": "1"},
            {"clock": "200", "value": "2"},
        ]

    monkeypatch.setattr(client_zx, "_call", fake_call)
    points = await client_zx.history("123", 0, 100, 400)
    assert [p["ts"] for p in points] == [100, 200, 300]


async def test_items_and_problems(client_zx, monkeypatch):
    async def fake_call(method, params=None):
        if method == "item.get":
            return [{"itemid": "9", "name": "CPU 使用率", "key_": "cpu.util",
                     "value_type": "0", "units": "%", "lastvalue": "12",
                     "state": "0", "status": "0"}]
        if method == "problem.get":
            return [{"eventid": "77", "name": "磁盘满", "severity": "4",
                     "clock": "1700000000", "acknowledged": "0",
                     "hosts": [{"hostid": "1", "host": "db01", "name": "DB-01"}]}]
        return []

    monkeypatch.setattr(client_zx, "_call", fake_call)
    items = await client_zx.list_items("1")
    assert items[0]["item_id"] == "9"
    assert items[0]["value_type"] == 0
    problems = await client_zx.current_problems()
    assert problems[0]["event_id"] == "77"
    assert problems[0]["hosts"][0]["host"] == "db01"


async def test_rpc_error_raises_integration_error(client_zx, monkeypatch):
    class _Resp:
        status_code = 200
        text = '{"error":{}}'

        def json(self):
            return {"error": {"message": "Not authorized", "data": "no perm"}}

    class _FakeHTTP:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *x):
            return None

        async def post(self, *a, **k):
            return _Resp()

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", _FakeHTTP)
    with pytest.raises(IntegrationError):
        await client_zx._rpc("host.get", {}, auth="tok", retry_login=False)


async def test_auth_uses_bearer_header(client_zx, monkeypatch):
    """7.0+ 移除请求体 auth，token 必须走 Authorization 头。"""
    from app.integrations.zabbix import client as zx_mod

    captured = {}

    class _Resp:
        status_code = 200
        text = "{}"

        def json(self):
            return {"result": []}

    class _HTTP:
        async def post(self, url, json=None, headers=None, timeout=None):
            captured["payload"] = json
            captured["headers"] = headers
            return _Resp()

    monkeypatch.setattr(zx_mod, "_get_http_client", lambda _v: _HTTP())
    await client_zx._rpc("host.get", {}, auth="tok123", retry_login=False)

    assert "auth" not in captured["payload"]
    assert captured["headers"]["Authorization"] == "Bearer tok123"


async def test_auth_mode_follows_version(client_zx, monkeypatch):
    """6.x 走请求体 auth，7.0+ 走 Bearer 头。"""
    async def _v6():
        return "6.0.11"

    async def _v8():
        return "8.0.0"

    monkeypatch.setattr(client_zx, "_api_version", _v6)
    await client_zx._detect_auth_mode()
    assert client_zx._auth_in_body is True

    monkeypatch.setattr(client_zx, "_api_version", _v8)
    client_zx._mode_detected = False
    await client_zx._detect_auth_mode()
    assert client_zx._auth_in_body is False


def test_host_available_legacy_field():
    """6.x：host.available 直接可用。"""
    row = {"available": "2", "interfaces": [{"type": "1", "available": "1"}]}
    assert ZabbixClient._host_available(row) == "2"


def test_host_available_from_interface():
    """7.0+/8.0：host.available 已移除，改读 Agent 接口可用性。"""
    row = {"interfaces": [
        {"type": "2", "available": "0", "error": ""},
        {"type": "1", "available": "1", "error": ""},
    ]}
    assert ZabbixClient._host_available(row) == "1"
    assert ZabbixClient._host_error(row) == ""


def test_host_available_falls_back_to_active():
    row = {"active_available": "1", "interfaces": []}
    assert ZabbixClient._host_available(row) == "1"
