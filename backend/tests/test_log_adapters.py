"""AC-4 / TR-9.1：OpenObserve 参数拼装与归一化（Mock HTTP）。"""
from __future__ import annotations

import pytest

from app.core.exceptions import IntegrationError
from app.integrations.logs.base import LogQuery
from app.integrations.logs.openobserve import OpenObserveClient


class _Resp:
    def __init__(self, payload, status=200, text=None):
        self._p = payload
        self.status_code = status
        self.text = text if text is not None else str(payload)

    def json(self):
        return self._p


class _FakeHTTP:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status
        self.calls = []
        self.last_headers = {}

    def __call__(self, *a, **k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *x):
        return None

    async def get(self, url, params=None, headers=None, auth=None):
        self.calls.append(("GET", url, params))
        self.last_headers = headers or {}
        return _Resp(self.payload, self.status)

    async def post(self, url, json=None, headers=None):
        self.calls.append(("POST", url, json))
        self.last_headers = headers or {}
        return _Resp(self.payload, self.status)


@pytest.fixture
def q():
    return LogQuery(start_ts=1700000000, end_ts=1700003600,
                    host="web01", limit=20,
                    keywords=["error", "timeout"])


async def test_openobserve(monkeypatch, q):
    payload = {"took": 12, "total": 1, "hits": [
        {"_timestamp": 1700000000123456, "host": "web01",
         "message": "connection refused", "level": "error", "service": "nginx"},
    ]}
    fake = _FakeHTTP(payload)
    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", fake)
    client = OpenObserveClient({"url": "http://o2:5080", "org": "default",
                                "stream": "app_logs", "username": "u", "password": "p"})
    rows = await client.query(q)
    assert rows[0]["ts"] == 1700000000
    assert rows[0]["host"] == "web01"
    assert rows[0]["level"] == "error"
    assert rows[0]["message"] == "connection refused"
    assert rows[0]["source"] == "nginx"
    method, url, body = fake.calls[0]
    assert url.endswith("/api/default/_search")
    sql = body["query"]["sql"]
    assert 'FROM "app_logs"' in sql
    assert "str_match(\"message\", 'error')" in sql
    assert "str_match(\"message\", 'timeout')" in sql
    assert '"host" = \'web01\'' in sql
    assert body["query"]["start_time"] == 1700000000_000000
    assert body["query"]["end_time"] == 1700003600_000000
    assert body["query"]["size"] == 20
    assert fake.last_headers["Authorization"].startswith("Basic ")


def test_openobserve_escapes_quotes():
    client = OpenObserveClient({"url": "http://o2:5080"})
    sql = client._build_sql(LogQuery(1700000000, 1700003600,
                                     keywords=["O'Brien"], host="a'b"))
    assert "'O''Brien'" in sql
    assert "\"host\" = 'a''b'" in sql


def test_openobserve_rejects_unsafe_identifier():
    with pytest.raises(IntegrationError):
        OpenObserveClient({"url": "http://o2:5080", "stream": 'x" OR 1=1 --'})


async def test_openobserve_lists_log_streams(monkeypatch):
    payload = {"list": [
        {"name": "windows", "stream_type": "logs"},
        {"name": "bytes_committed", "stream_type": "metrics"},
        {"name": "default", "stream_type": "logs"},
    ]}
    fake = _FakeHTTP(payload)
    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", fake)
    client = OpenObserveClient({"url": "http://o2:5080", "org": "default"})
    assert await client.list_streams() == ["default", "windows"]
    assert fake.calls[0][1].endswith("/api/default/streams")


async def test_openobserve_stream_not_found_hint(monkeypatch, q):
    streams = {"list": [{"name": "windows", "stream_type": "logs"}]}

    class _StreamAware(_FakeHTTP):
        async def post(self, url, json=None, headers=None):
            return _Resp(None, status=400,
                         text='{"message":"Search stream not found: app_logs"}')

        async def get(self, url, params=None, headers=None, auth=None):
            return _Resp(streams)

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", _StreamAware(None))
    client = OpenObserveClient({"url": "http://o2:5080", "stream": "app_logs"})
    with pytest.raises(IntegrationError) as exc:
        await client.query(q)
    assert "windows" in str(exc.value)


async def test_disabled_platform_rejected(client, auth_headers):
    # 未配置任何日志平台
    resp = await client.get(
        "/api/v1/logs/query", params={"platform": "openobserve", "keyword": "error"},
        headers=auth_headers,
    )
    assert resp.status_code == 400
    assert resp.json()["code"] == "config_missing"


async def test_http_error_wrapped(monkeypatch, q):
    class _ErrHTTP(_FakeHTTP):
        async def post(self, *a, **k):
            return _Resp({"error": "denied"}, status=401)

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", _ErrHTTP(None))
    with pytest.raises(IntegrationError):
        await OpenObserveClient({"url": "http://o2:5080"}).query(q)


def test_split_keywords_or_semantics():
    """m7：关键词按逗号或空白切分，OR 语义，中文逗号同样支持。"""
    from app.integrations.logs.log_helpers import split_keywords
    assert split_keywords("oom timeout,panic，崩溃 error") == [
        "oom", "timeout", "panic", "崩溃", "error"
    ]
    assert split_keywords("  ") == []


def test_guess_level_shared_by_adapter():
    """级别识别为共享实现：panic 归一化为 fatal。"""
    from app.integrations.logs import openobserve
    from app.integrations.logs.log_helpers import guess_level
    assert openobserve.guess_level is guess_level
    assert guess_level("panic: runtime error") == "fatal"
    assert guess_level("FATAL something") == "fatal"
    assert guess_level("ERROR failed") == "error"
    assert guess_level("warn low disk") == "warning"
    assert guess_level("plain message") == ""
