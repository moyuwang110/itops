"""Zabbix 告警定时同步服务测试：降噪一致性、状态流转。"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models.alert import Alert
from app.models.constants import ALERT_PROBLEM, ALERT_RESOLVED
from app.services import alert_service, alert_sync_service, zabbix_service


class _FakeClient:
    """模拟 ZabbixClient，仅提供同步服务用到的两个方法。"""

    def __init__(self, problems: list[dict]) -> None:
        self._problems = problems

    async def current_problems(self, limit: int = 500) -> list[dict]:
        return self._problems

    async def get_hosts_ip_map(self, host_ids: list[str]) -> dict[str, str]:
        return {hid: f"10.0.0.{i + 1}" for i, hid in enumerate(host_ids)}


def _problem(event_id: str, *, host: str = "host-01", title: str = "CPU 使用率过高",
             severity: str = "3", clock: int | None = None,
             objectid: str | None = None) -> dict:
    return {
        "event_id": event_id,
        # objectid 为触发器 ID：同一触发器的重复告警共享该 ID
        "objectid": objectid if objectid is not None else "trig-1",
        "name": title,
        "severity": severity,
        "clock": clock if clock is not None else int(time.time()),
        "hosts": [{"host": host, "host_id": "1001"}],
    }


@pytest.fixture
def fake_zabbix(monkeypatch):
    """替换 zabbix_service.get_zabbix_client 与系统设置读取。"""

    def _install(problems: list[dict]) -> None:
        client = _FakeClient(problems)
        monkeypatch.setattr(
            zabbix_service, "get_zabbix_client",
            _async_return(client),
        )

    return _install


def _async_return(value):
    async def _fn(*args, **kwargs):
        return value
    return _fn


def _settings(**kw):
    defaults = dict(
        dedup_enabled=True, dedup_window_minutes=5,
        suppression_enabled=True, correlation_enabled=True,
        storm_threshold=10, storm_window_minutes=5,
    )
    defaults.update(kw)
    return SimpleNamespace(**defaults)


@pytest.mark.asyncio
async def test_sync_applies_dedup(db_session, fake_zabbix, monkeypatch):
    """相同指纹的多条 problem 只入库一条，其余被降噪合并。"""
    from app.services import config_service
    monkeypatch.setattr(
        config_service, "get_system_setting",
        _async_return(_settings()),
    )
    fake_zabbix([
        _problem("evt-1"),
        _problem("evt-2"),
        _problem("evt-3"),
    ])

    result = await alert_sync_service.sync_zabbix_alerts(db_session)

    assert result["created"] == 1
    assert result["deduped"] == 2

    rows = (await db_session.execute(select(Alert))).scalars().all()
    assert len(rows) == 1
    assert rows[0].event_id == "evt-1"
    assert rows[0].dedup_count == 2
    assert rows[0].dedup_key


@pytest.mark.asyncio
async def test_sync_writes_noise_fields(db_session, fake_zabbix, monkeypatch):
    """同步入库的告警应带上 dedup_key 与 correlation_group_id（与 Webhook 路径一致）。"""
    from app.services import config_service
    monkeypatch.setattr(
        config_service, "get_system_setting",
        _async_return(_settings()),
    )
    fake_zabbix([_problem("evt-1", host="host-77")])

    await alert_sync_service.sync_zabbix_alerts(db_session)

    row = (await db_session.execute(
        select(Alert).where(Alert.event_id == "evt-1")
    )).scalar_one()
    assert row.dedup_key
    assert row.correlation_group_id
    assert row.suppressed is False
    assert row.status == ALERT_PROBLEM


@pytest.mark.asyncio
async def test_sync_fills_host_ip(db_session, fake_zabbix, monkeypatch):
    """同步时补齐主机 IP。"""
    from app.services import config_service
    monkeypatch.setattr(
        config_service, "get_system_setting",
        _async_return(_settings()),
    )
    fake_zabbix([_problem("evt-1")])

    await alert_sync_service.sync_zabbix_alerts(db_session)

    row = (await db_session.execute(
        select(Alert).where(Alert.event_id == "evt-1")
    )).scalar_one()
    assert row.host_ip == "10.0.0.1"


@pytest.mark.asyncio
async def test_sync_maps_severity_label(db_session, fake_zabbix, monkeypatch):
    """Zabbix 数字级别应转换为中文标签。"""
    from app.services import config_service
    monkeypatch.setattr(
        config_service, "get_system_setting",
        _async_return(_settings()),
    )
    fake_zabbix([_problem("evt-1", severity="4")])

    await alert_sync_service.sync_zabbix_alerts(db_session)

    row = (await db_session.execute(
        select(Alert).where(Alert.event_id == "evt-1")
    )).scalar_one()
    assert row.severity == "严重"


@pytest.mark.asyncio
async def test_sync_marks_missing_as_resolved(db_session, fake_zabbix, monkeypatch):
    """Zabbix 当前问题列表中不存在的本地告警被标记为已恢复。"""
    from app.services import config_service
    monkeypatch.setattr(
        config_service, "get_system_setting",
        _async_return(_settings()),
    )
    db_session.add(Alert(
        source="zabbix", event_id="evt-gone", host="host-old",
        title="旧告警", trigger_id="t-old", severity="警告",
        status=ALERT_PROBLEM, dedup_key="k-old", analysis_status="pending",
    ))
    await db_session.commit()

    fake_zabbix([_problem("evt-1")])
    result = await alert_sync_service.sync_zabbix_alerts(db_session)

    assert result["resolved"] >= 1
    row = (await db_session.execute(
        select(Alert).where(Alert.event_id == "evt-gone")
    )).scalar_one()
    assert row.status == ALERT_RESOLVED
    assert row.recovered_at is not None


@pytest.mark.asyncio
async def test_sync_reactivates_resolved_alert(db_session, fake_zabbix, monkeypatch):
    """已恢复的告警重新出现在 Zabbix 时恢复为未恢复状态。"""
    from app.services import config_service
    monkeypatch.setattr(
        config_service, "get_system_setting",
        _async_return(_settings()),
    )
    db_session.add(Alert(
        source="zabbix", event_id="evt-1", host="host-01",
        title="CPU 使用率过高", trigger_id="trig-1", severity="一般严重",
        status=ALERT_RESOLVED, recovered_at=alert_sync_service.utcnow(),
        analysis_status="success", dedup_key="k-1",
    ))
    await db_session.commit()

    fake_zabbix([_problem("evt-1")])
    await alert_sync_service.sync_zabbix_alerts(db_session)

    row = (await db_session.execute(
        select(Alert).where(Alert.event_id == "evt-1")
    )).scalar_one()
    assert row.status == ALERT_PROBLEM
    assert row.recovered_at is None
    # 分析状态与报告关联不被覆盖
    assert row.analysis_status == "success"


@pytest.mark.asyncio
async def test_problem_to_parsed_shape():
    """problem_to_parsed 产出与 parse_zabbix_payload 同构的字段。"""
    parsed = alert_sync_service.alert_service.problem_to_parsed(
        _problem("evt-9"), host_ip="10.0.0.9"
    )
    assert set(parsed) == {
        "event_id", "host", "host_id", "host_ip", "title", "trigger_id",
        "severity", "is_recovery", "occurred_at", "detail_text",
    }
    assert parsed["event_id"] == "evt-9"
    assert parsed["host"] == "host-01"
    assert parsed["host_ip"] == "10.0.0.9"
    assert parsed["severity"] == "一般严重"
    assert parsed["is_recovery"] is False


@pytest.mark.asyncio
async def test_find_alert_prefers_event_id_over_primary_key(db_session):
    """event_id 与其它告警主键撞号时，必须命中 event_id 对应的告警。

    回归场景：Zabbix event_id 也是纯数字，若先按本地主键匹配，
    点击告警进入工作台会展示另一条 id 相同的告警。
    """
    for evt in ("1", "3", "777"):
        parsed = alert_service.problem_to_parsed(_problem(evt), host_ip="")
        await alert_service.ingest_alert(db_session, parsed, {})
    rows = (await db_session.execute(select(Alert).order_by(Alert.id))).scalars().all()
    assert [(r.id, r.event_id) for r in rows] == [(1, "1"), (2, "3"), (3, "777")]

    found = await alert_service.find_alert(db_session, "3")
    assert found.id == 2 and found.event_id == "3"

    # event_id 未命中时才回退本地主键
    fallback = await alert_service.find_alert(db_session, "2")
    assert fallback.id == 2
