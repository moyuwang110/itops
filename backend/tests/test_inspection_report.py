"""Zabbix 巡检报告：数据采集与 HTML 渲染测试（使用假客户端，不依赖真实 Zabbix）。"""
from __future__ import annotations

import time

import pytest

from app.services import inspection_report_service as svc


class FakeClient:
    """按方法名返回预置数据的 Zabbix 客户端替身。"""

    base_url = "http://zabbix.example/api_jsonrpc.php"

    def __init__(self) -> None:
        now = int(time.time())
        self._hosts = [
            {
                "hostid": "1", "host": "web01", "name": "Web-01",
                "status": "0", "maintenance_status": "0",
                "interfaces": [{"interfaceid": "1", "ip": "10.0.0.1", "type": "1",
                                "main": "1", "available": "1", "error": ""}],
            },
            {
                "hostid": "2", "host": "db01", "name": "DB-01",
                "status": "0", "maintenance_status": "1",
                "interfaces": [{"interfaceid": "2", "ip": "10.0.0.2", "type": "1",
                                "main": "1", "available": "2",
                                "error": "Connection refused"}],
            },
        ]
        self._problems = [
            {"eventid": "10", "objectid": "100", "clock": str(now - 3600),
             "severity": "5", "name": "数据库空间不足", "acknowledged": "0",
             "tags": [{"tag": "scope", "value": "capacity"}]},
            {"eventid": "11", "objectid": "101", "clock": str(now - 7200),
             "severity": "2", "name": "CPU 使用率偏高", "acknowledged": "1",
             "tags": []},
            {"eventid": "12", "objectid": "101", "clock": str(now - 9000),
             "severity": "2", "name": "CPU 使用率偏高", "acknowledged": "0",
             "tags": []},
        ]

    async def api_version(self) -> str:
        return "8.0.0"

    async def call(self, method: str, params: dict | None = None):
        params = params or {}
        if method == "host.get":
            return self._hosts
        if method == "problem.get":
            return self._problems
        if method == "trigger.get":
            mapping = {"100": [{"host": "db01", "name": "DB-01"}],
                       "101": [{"host": "web01", "name": "Web-01"}]}
            return [{"triggerid": tid, "hosts": mapping.get(tid, [])}
                    for tid in params.get("triggerids", [])]
        if method == "event.get":
            return [{"eventid": "1", "clock": str(int(time.time())), "severity": "2"}]
        if method == "item.get":
            if params.get("countOutput"):
                return 500
            return [{
                "itemid": "1", "name": "Windows updates: Last KB ID",
                "state": "1", "lastclock": str(int(time.time()) - 600),
                "error": "WMI query timeout.",
                "hosts": [{"host": "web01", "name": "Web-01"}],
            }]
        if method == "maintenance.get":
            return []
        return []


@pytest.mark.asyncio
async def test_collect_summarizes_zabbix_data(monkeypatch):
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(FakeClient()))
    data = await svc.collect(None)

    assert data["version"] == "8.0.0"
    assert data["host_total"] == 2
    assert data["in_maintenance"] == 1
    assert len(data["iface_unavailable"]) == 1
    assert data["problem_total"] == 3
    assert data["problem_unacked"] == 2
    assert data["sev_counts"][5] == 1
    assert data["sev_counts"][2] == 2
    assert data["severe"][0]["name"] == "数据库空间不足"
    assert data["severe"][0]["host"] == "DB-01"
    assert data["problem_types"] == 2
    assert data["top_problems"][0]["count"] == 2
    assert data["top_hosts"][0] == ("Web-01", 2)
    assert data["new_unsupported"][0]["name"] == "Windows updates: Last KB ID"
    assert data["unsupported_total"] == 1
    assert data["risk"] == "high"  # 存在灾难级


@pytest.mark.asyncio
async def test_render_html_contains_sections(monkeypatch):
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(FakeClient()))
    data = await svc.collect(None)
    html = svc.render_html(data, "http://zabbix.example")

    assert "Zabbix 监控巡检报告" in html
    assert "高风险" in html
    assert "一、核心指标总览" in html
    assert "二、巡检结论" in html
    assert "三、告警与问题趋势" in html
    assert "四、严重及以上告警明细" in html
    assert "五、未解决问题分布 TOP10" in html
    assert "六、主机可用性与采集状态" in html
    assert "七、近 7 天告警明细" in html
    assert "八、问题集中的主机 TOP10" in html
    assert "九、采集异常监控项" in html
    assert "十、维护窗口" in html
    assert "当前没有配置维护窗口" in html
    assert "<svg" in html and "<rect" in html
    assert "DB-01" in html and "WMI query timeout." in html
    # 自包含：不引用外部 CSS/JS/图片
    assert "http://zabbix.example" in html
    assert "<script" not in html
    assert "src=" not in html


async def _async_return(value):
    return value
