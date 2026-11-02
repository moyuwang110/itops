"""Zabbix 告警定时同步服务。

将 Zabbix 当前未恢复问题同步到本地 alerts 表：
- 新增的 problem → 本地创建 status=problem 记录
- 已存在的 problem → 更新标题/级别/主机等字段
- 本地 status=problem 但已不在 Zabbix 当前问题列表 → 标记为 resolved

入库统一走 alert_service.ingest_alert，与 Webhook 路径共用降噪逻辑。
"""
from __future__ import annotations

import logging

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timeutil import utcnow
from app.models.alert import Alert
from app.models.constants import ALERT_PROBLEM, ALERT_RESOLVED
from app.services import alert_noise_service, alert_service, zabbix_service

logger = logging.getLogger(__name__)


async def sync_zabbix_alerts(db: AsyncSession) -> dict[str, int]:
    """同步一次 Zabbix 当前未恢复问题到本地 alerts 表。

    返回 {created, updated, resolved, deduped}。
    Zabbix 未配置/未启用或调用失败时返回全零，不抛异常。
    """
    try:
        client = await zabbix_service.get_zabbix_client(db, require_enabled=True)
    except Exception:
        logger.debug("Zabbix 未配置或未启用，跳过告警同步")
        return {"created": 0, "updated": 0, "resolved": 0, "deduped": 0}

    try:
        problems = await client.current_problems(limit=500)
    except Exception as exc:  # noqa: BLE001
        logger.warning("同步 Zabbix 告警失败：%s", exc)
        return {"created": 0, "updated": 0, "resolved": 0, "deduped": 0}

    current_ids: set[str] = set()
    created = 0
    updated = 0
    deduped = 0

    # 读取系统设置（降噪策略），与 Webhook 路径保持一致
    from app.services.config_service import get_system_setting
    setting = await get_system_setting(db)

    # 收集所有 host_id，批量查询主机接口 IP（一次 RPC，避免 N+1）
    host_id_set: set[str] = set()
    for p in problems:
        hosts = p.get("hosts") or []
        if hosts:
            hid = hosts[0].get("host_id")
            if hid:
                host_id_set.add(str(hid))
    ip_map: dict[str, str] = {}
    if host_id_set:
        try:
            ip_map = await client.get_hosts_ip_map(list(host_id_set))
        except Exception as exc:  # noqa: BLE001
            logger.warning("查询 Zabbix 主机 IP 失败，告警 IP 字段将留空：%s", exc)

    for p in problems:
        hosts = p.get("hosts") or []
        host_ip = ""
        if hosts:
            host_ip = ip_map.get(str(hosts[0].get("host_id") or ""), "")

        parsed = alert_service.problem_to_parsed(p, host_ip=host_ip)
        eid = parsed["event_id"]
        if not eid:
            continue
        current_ids.add(eid)

        existing = (await db.execute(
            select(Alert).where(Alert.event_id == eid)
        )).scalar_one_or_none()

        if existing is not None:
            # 已恢复的告警重新出现时，恢复为 problem 状态
            if existing.status == ALERT_RESOLVED:
                existing.status = ALERT_PROBLEM
                existing.recovered_at = None
            # 不覆盖已有分析状态与报告关联，仅更新展示字段
            if parsed["title"]:
                existing.title = parsed["title"]
            if parsed["severity"]:
                existing.severity = parsed["severity"]
            if parsed["host"]:
                existing.host = parsed["host"]
            if parsed["host_id"]:
                existing.host_id = parsed["host_id"]
            if host_ip:
                existing.host_ip = host_ip
            if parsed["occurred_at"]:
                existing.occurred_at = parsed["occurred_at"]
            existing.raw_payload = p
            updated += 1
            continue

        # 新告警：与 Webhook 路径一致，先评估降噪再入库
        noise_result = await alert_noise_service.evaluate_noise_reduction(
            db, parsed, setting
        )
        if noise_result.get("action") == "dedup":
            # 去重合并到已有告警（dedup_count 已自增），提交并跳过新建
            await db.commit()
            deduped += 1
            continue

        await alert_service.ingest_alert(db, parsed, p, noise_result=noise_result)
        created += 1

    # 标记不再活跃的告警为已恢复
    if current_ids:
        result = await db.execute(
            update(Alert)
            .where(Alert.status == ALERT_PROBLEM)
            .where(~Alert.event_id.in_(current_ids))
            .values(status=ALERT_RESOLVED, recovered_at=utcnow())
        )
        resolved = result.rowcount or 0
    else:
        result = await db.execute(
            update(Alert)
            .where(Alert.status == ALERT_PROBLEM)
            .values(status=ALERT_RESOLVED, recovered_at=utcnow())
        )
        resolved = result.rowcount or 0

    await db.commit()
    logger.info(
        "Zabbix 告警同步完成：新增 %d，更新 %d，降噪合并 %d，恢复 %d",
        created, updated, deduped, resolved,
    )
    return {"created": created, "updated": updated, "resolved": resolved,
            "deduped": deduped}
