"""自动处置：Runbook 白名单、执行计划与 Zabbix 脚本执行。

安全设计：
- AI / 前端只能从内置 Runbook 白名单中选择，不能指定任意脚本或命令；
- 计划生成与执行分离，执行前必须由人工确认；
- 执行记录完整落库（谁、何时、对哪台主机、哪个脚本、结果如何），可用于审计回放。
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizError, ConfigMissingError
from app.core.timeutil import to_iso, utcnow
from app.models.alert import Alert
from app.models.constants import ALERT_RESOLVED
from app.models.remediation import RemediationAction
from app.services.zabbix_service import get_zabbix_client

logger = logging.getLogger(__name__)

# Runbook 白名单：每一项对应 Zabbix 中一个预置脚本（脚本名需在 Zabbix 中存在并允许手动执行）
BUILTIN_RUNBOOKS: list[dict[str, Any]] = [
    {
        "id": "ping_host",
        "name": "Ping 主机连通性",
        "description": "调用 Zabbix 内置 Ping 脚本探测目标主机，用于快速判断网络可达性（只读操作）。",
        "risk": "low",
        "zabbix_script": "Ping",
        "keywords": ["ping", "不可达", "网络", "timeout", "超时", "unreachable"],
    },
    {
        "id": "restart_agent",
        "name": "重启 Zabbix Agent",
        "description": "在目标主机重启 Zabbix Agent，适用于 Agent 不可用 / 无监控数据。",
        "risk": "low",
        "zabbix_script": "Restart Zabbix agent",
        "keywords": ["agent", "不可用", "not available", "无数据", "采集"],
    },
    {
        "id": "clear_temp",
        "name": "清理临时文件",
        "description": "清理目标主机临时目录，适用于磁盘使用率过高（需在 Zabbix 中预置脚本）。",
        "risk": "medium",
        "zabbix_script": "Clear temp files",
        "keywords": ["磁盘", "disk", "空间", "space", "inode", "临时"],
    },
    {
        "id": "restart_service",
        "name": "重启业务服务",
        "description": "重启目标主机上的业务服务（服务名固定写在 Zabbix 脚本中）。",
        "risk": "medium",
        "zabbix_script": "Restart service",
        "keywords": ["服务", "service", "进程", "process", "down", "停止"],
    },
]

_RUNBOOK_MAP = {r["id"]: r for r in BUILTIN_RUNBOOKS}


def get_runbook(runbook_id: str) -> dict[str, Any] | None:
    return _RUNBOOK_MAP.get(runbook_id)


def list_runbooks() -> list[dict[str, Any]]:
    return [dict(r) for r in BUILTIN_RUNBOOKS]


def suggest_runbooks(alert: Alert | None, result: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """按告警标题 + AI 处置建议关键词给 Runbook 打分，命中越多越靠前。"""
    text = " ".join([
        alert.title if alert else "",
        alert.detail_text if alert else "",
        " ".join(str(s) for s in ((result or {}).get("remediation") or [])),
    ]).lower()

    scored: list[dict[str, Any]] = []
    for rb in BUILTIN_RUNBOOKS:
        hits = [kw for kw in rb["keywords"] if kw.lower() in text]
        scored.append({
            "id": rb["id"],
            "name": rb["name"],
            "description": rb["description"],
            "risk": rb["risk"],
            "zabbix_script": rb["zabbix_script"],
            "match_keywords": hits,
            "recommended": bool(hits),
            "score": len(hits),
        })
    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored


def serialize_action(action: RemediationAction) -> dict[str, Any]:
    return {
        "id": action.id,
        "alert_id": action.alert_id,
        "report_id": action.report_id,
        "runbook_id": action.runbook_id,
        "runbook_name": action.runbook_name,
        "risk": action.risk,
        "zabbix_script": action.zabbix_script,
        "targets": action.targets or [],
        "params": action.params or {},
        "precheck": action.precheck or [],
        "status": action.status,
        "result": action.result or [],
        "error": action.error or "",
        "triggered_by": action.triggered_by,
        "executed_by": action.executed_by,
        "executed_at": to_iso(action.executed_at),
        "finished_at": to_iso(action.finished_at),
        "created_at": to_iso(action.created_at),
        "updated_at": to_iso(action.updated_at),
    }


def _build_precheck(alert: Alert, runbook: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    checks.append({
        "name": "告警未恢复",
        "ok": alert.status != ALERT_RESOLVED,
        "message": "" if alert.status != ALERT_RESOLVED else "告警已恢复，无需执行",
    })
    checks.append({
        "name": "目标主机",
        "ok": bool(alert.host),
        "message": alert.host or "告警未关联主机",
    })
    checks.append({
        "name": "风险等级",
        "ok": runbook["risk"] == "low",
        "message": "低风险，可直接执行" if runbook["risk"] == "low" else "中风险，执行前请确认业务影响",
    })
    return checks


async def create_plan(
    db: AsyncSession,
    *,
    alert_id: int,
    report_id: int | None,
    runbook_id: str,
    triggered_by: str = "manual",
) -> RemediationAction:
    """生成执行计划（不执行）：校验白名单、告警状态与目标主机。"""
    alert = await db.get(Alert, alert_id)
    if alert is None:
        raise BizError("告警不存在", code="not_found", http_status=404)
    if alert.status == ALERT_RESOLVED:
        raise BizError("告警已恢复，无需执行处置", code="alert_resolved", http_status=400)

    runbook = get_runbook(runbook_id)
    if runbook is None:
        raise BizError("不支持的 Runbook，请从白名单中选择", code="invalid_runbook", http_status=400)

    if not alert.host:
        raise BizError("告警未关联主机，无法生成执行计划", code="no_target", http_status=400)

    action = RemediationAction(
        alert_id=alert.id,
        report_id=report_id,
        runbook_id=runbook["id"],
        runbook_name=runbook["name"],
        risk=runbook["risk"],
        zabbix_script=runbook["zabbix_script"],
        targets=[{
            "host": alert.host,
            "host_id": alert.host_id or "",
            "ip": alert.host_ip or "",
        }],
        params={},
        precheck=_build_precheck(alert, runbook),
        status="pending",
        triggered_by=triggered_by,
    )
    db.add(action)
    await db.commit()
    await db.refresh(action)
    return action


async def list_plans(
    db: AsyncSession,
    *,
    alert_id: int | None = None,
    report_id: int | None = None,
    limit: int = 20,
) -> list[RemediationAction]:
    stmt = select(RemediationAction)
    if alert_id is not None:
        stmt = stmt.where(RemediationAction.alert_id == alert_id)
    if report_id is not None:
        stmt = stmt.where(RemediationAction.report_id == report_id)
    stmt = stmt.order_by(RemediationAction.id.desc()).limit(limit)
    return list((await db.execute(stmt)).scalars().all())


async def cancel_plan(db: AsyncSession, action_id: int) -> RemediationAction:
    action = await db.get(RemediationAction, action_id)
    if action is None:
        raise BizError("执行计划不存在", code="not_found", http_status=404)
    if action.status != "pending":
        raise BizError("仅待执行状态的计划可以取消", code="invalid_status", http_status=400)
    action.status = "cancelled"
    await db.commit()
    await db.refresh(action)
    return action


async def _resolve_host_id(client: Any, target: dict[str, Any]) -> str:
    host_id = str(target.get("host_id") or "")
    if host_id:
        return host_id
    host = str(target.get("host") or "")
    hits = await client.search_hosts(keyword=host, limit=5)
    for h in hits:
        if h.get("host") == host or h.get("name") == host:
            return str(h["host_id"])
    if hits:
        return str(hits[0]["host_id"])
    raise BizError(f"无法在 Zabbix 中定位主机「{host}」", code="host_not_found", http_status=400)


async def execute_plan(db: AsyncSession, action_id: int, username: str) -> RemediationAction:
    """执行计划：解析白名单脚本 → 逐台主机调用 Zabbix script.execute → 记录结果。"""
    action = await db.get(RemediationAction, action_id)
    if action is None:
        raise BizError("执行计划不存在", code="not_found", http_status=404)
    if action.status != "pending":
        raise BizError("该计划已执行或已取消，不能重复执行", code="invalid_status", http_status=400)

    alert = await db.get(Alert, action.alert_id)
    if alert is not None and alert.status == ALERT_RESOLVED:
        raise BizError("告警已恢复，取消执行", code="alert_resolved", http_status=400)

    try:
        client = await get_zabbix_client(db)
    except ConfigMissingError as exc:
        raise BizError(f"Zabbix 未配置或未启用：{exc.message}", code="zabbix_unavailable",
                       http_status=400) from exc

    # 1) 按白名单脚本名解析 scriptid（拒绝任意脚本）
    try:
        scripts = await client.list_scripts(name=action.zabbix_script)
    except Exception as exc:  # noqa: BLE001  Zabbix 调用失败统一转为可读错误
        raise BizError(f"查询 Zabbix 脚本失败：{exc}", code="zabbix_error",
                       http_status=502) from exc

    matched = next((s for s in scripts if s.get("name") == action.zabbix_script), None)
    if matched is None:
        # 再查一次全量脚本，便于在报错里提示当前可用脚本
        try:
            all_scripts = await client.list_scripts()
        except Exception:  # noqa: BLE001
            all_scripts = []
        available = "、".join(str(s.get("name")) for s in all_scripts[:8]) or "无"
        raise BizError(
            f"Zabbix 中未找到脚本「{action.zabbix_script}」，请先在 Zabbix → 告警 → 脚本 中创建并授权。"
            f"当前可用脚本：{available}",
            code="script_not_found", http_status=400,
        )
    script_id = str(matched["script_id"])

    # 2) 解析目标主机
    try:
        host_ids = [await _resolve_host_id(client, t) for t in (action.targets or [])]
    except BizError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise BizError(f"解析目标主机失败：{exc}", code="zabbix_error", http_status=502) from exc

    # 3) 逐台执行
    action.status = "executing"
    action.executed_by = username
    action.executed_at = utcnow()
    await db.commit()

    results: list[dict[str, Any]] = []
    errors: list[str] = []
    for host_id in host_ids:
        try:
            resp = await client.execute_script(script_id, host_id)
            success = str(resp.get("response", "")).lower() == "success"
            results.append({
                "host_id": host_id,
                "success": success,
                "value": str(resp.get("value", ""))[:2000],
            })
            if not success:
                errors.append(str(resp.get("value") or "执行返回非 success"))
        except Exception as exc:  # noqa: BLE001
            results.append({"host_id": host_id, "success": False, "error": str(exc)})
            errors.append(str(exc))

    action.result = results
    action.status = "success" if results and not errors else "failed"
    action.error = "；".join(errors)[:2000]
    action.finished_at = utcnow()
    await db.commit()
    await db.refresh(action)

    logger.info("自动处置执行完成：plan=%s runbook=%s host=%s status=%s operator=%s",
                action.id, action.runbook_id, host_ids, action.status, username)
    return action


async def list_zabbix_scripts(db: AsyncSession, keyword: str = "") -> list[dict[str, Any]]:
    """列出 Zabbix 中可手动执行的脚本，便于管理员核对 Runbook 映射。"""
    try:
        client = await get_zabbix_client(db)
    except ConfigMissingError as exc:
        raise BizError(f"Zabbix 未配置或未启用：{exc.message}", code="zabbix_unavailable",
                       http_status=400) from exc
    scripts = await client.list_scripts(name=keyword or None)
    # 只展示允许手动执行的脚本（scope 2=主机操作，4=事件操作）
    return [s for s in scripts if str(s.get("scope")) in ("2", "4", "1")]
