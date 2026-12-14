"""总览仪表盘汇总接口。"""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.exceptions import BizError
from app.core.timeutil import to_iso, utcnow
from app.models.alert import Alert
from app.models.report import Report
from app.models.constants import (
    ALERT_PROBLEM,
    ALERT_RESOLVED,
    ANALYSIS_FAILED,
    ANALYSIS_PENDING,
    ANALYSIS_PROCESSING,
    ANALYSIS_SUCCESS,
    SEVERITY_LABEL_TO_NUM,
)
from app.services import alert_service, asset_service, zabbix_service
from app.services.config_service import list_configs

router = APIRouter(prefix="/dashboard", tags=["dashboard"],
                   dependencies=[Depends(get_current_user)])


@router.get("/summary", summary="总览：告警统计/分析成功率/最新告警/集成状态")
async def summary(
    min_severity: int = Query(0, ge=0, le=5, description="仅统计不低于该级别的告警（0-5）"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    since = utcnow() - timedelta(hours=24)
    # 大屏可要求「一般严重及以上」，过滤掉更低级别告警
    severity_labels = (
        [label for label, num in SEVERITY_LABEL_TO_NUM.items() if num >= min_severity]
        if min_severity > 0 else None
    )

    base = select(Alert).where(Alert.occurred_at >= since)
    if severity_labels:
        base = base.where(Alert.severity.in_(severity_labels))
    alerts_24h = (await db.execute(base)).scalars().all()

    severity_dist: dict[str, int] = {}
    status_dist = {"problem": 0, "resolved": 0}
    for alert in alerts_24h:
        severity_dist[alert.severity or "未分级"] = (
            severity_dist.get(alert.severity or "未分级", 0) + 1
        )
        status_dist[alert.status] = status_dist.get(alert.status, 0) + 1

    # 按小时聚合最近 24 小时告警趋势（以当前整点为终点）
    now = utcnow()
    end_hour = now.replace(minute=0, second=0, microsecond=0)
    buckets: list[dict] = []
    for i in range(23, -1, -1):
        hour_start = end_hour - timedelta(hours=i)
        buckets.append({
            "hour": hour_start.strftime("%H:00"),
            "total": 0,
            "problem": 0,
            "resolved": 0,
        })
    index_base = end_hour - timedelta(hours=23)
    for alert in alerts_24h:
        if alert.occurred_at is None:
            continue
        offset = int((alert.occurred_at - index_base).total_seconds() // 3600)
        if offset < 0 or offset >= len(buckets):
            continue
        b = buckets[offset]
        b["total"] += 1
        if alert.status == ALERT_PROBLEM:
            b["problem"] += 1
        elif alert.status == ALERT_RESOLVED:
            b["resolved"] += 1

    analyzed = [a for a in alerts_24h
                if a.analysis_status in (ANALYSIS_SUCCESS, ANALYSIS_FAILED)]
    success = sum(1 for a in analyzed if a.analysis_status == ANALYSIS_SUCCESS)
    success_rate = round(success / len(analyzed) * 100, 1) if analyzed else None

    latest = await alert_service.list_alerts(db, page=1, page_size=10, severities=severity_labels)

    # 未恢复告警主机 TOP5（按当前未恢复告警数量）
    problem_host_stmt = select(Alert.host, func.count(Alert.id).label("cnt")).where(
        Alert.status == ALERT_PROBLEM, Alert.host != ""
    )
    if severity_labels:
        problem_host_stmt = problem_host_stmt.where(Alert.severity.in_(severity_labels))
    problem_host_stmt = (
        problem_host_stmt.group_by(Alert.host)
        .order_by(func.count(Alert.id).desc())
        .limit(5)
    )
    problem_hosts_top = [
        {"host": host, "count": int(cnt)}
        for host, cnt in (await db.execute(problem_host_stmt)).all()
    ]

    # 最近恢复告警（按恢复时间倒序）
    resolved_stmt = select(Alert).where(
        Alert.status == ALERT_RESOLVED, Alert.recovered_at.is_not(None)
    )
    if severity_labels:
        resolved_stmt = resolved_stmt.where(Alert.severity.in_(severity_labels))
    resolved_stmt = resolved_stmt.order_by(Alert.recovered_at.desc()).limit(5)
    recent_resolved = [
        {
            "id": a.id,
            "event_id": a.event_id,
            "host": a.host,
            "host_ip": a.host_ip,
            "title": a.title,
            "severity": a.severity,
            "occurred_at": to_iso(a.occurred_at),
            "recovered_at": to_iso(a.recovered_at),
        }
        for a in (await db.execute(resolved_stmt)).scalars().all()
    ]

    report_total = (await db.execute(
        select(func.count()).select_from(Report)
    )).scalar() or 0

    integrations: list[dict] = []
    labels = {
        "zabbix": "Zabbix", "llm": "大模型",
        "log_platform": "日志平台", "notify_channel": "通知渠道",
    }
    for cfg in await list_configs(db):
        integrations.append({
            "type": cfg.type,
            "type_label": labels.get(cfg.type, cfg.type),
            "provider": cfg.provider,
            "name": cfg.name,
            "enabled": cfg.enabled,
            "is_default": cfg.is_default,
            "last_test_ok": cfg.last_test_ok,
            "last_test_at": to_iso(cfg.last_test_at),
            "last_test_message": cfg.last_test_message,
        })

    try:
        asset_stats = await asset_service.stats(db)
    except Exception:  # 资产表尚未初始化时不影响仪表盘
        asset_stats = {"total": 0, "missing": 0, "inferred_relations": 0}

    return {
        "window": "24h",
        "total_24h": len(alerts_24h),
        "severity_dist": severity_dist,
        "status_dist": status_dist,
        "analysis": {
            "success": sum(1 for a in alerts_24h if a.analysis_status == ANALYSIS_SUCCESS),
            "failed": sum(1 for a in alerts_24h if a.analysis_status == ANALYSIS_FAILED),
            "processing": sum(1 for a in alerts_24h if a.analysis_status == ANALYSIS_PROCESSING),
            "pending": sum(1 for a in alerts_24h if a.analysis_status == ANALYSIS_PENDING),
            "success_rate": success_rate,
        },
        "latest_alerts": latest["items"],
        "problem_hosts_top": problem_hosts_top,
        "recent_resolved": recent_resolved,
        "report_total": report_total,
        "integrations": integrations,
        "alert_trend": buckets,
        "assets": {
            "total": asset_stats.get("total", 0),
            "missing": asset_stats.get("missing", 0),
            "inferred_relations": asset_stats.get("inferred_relations", 0),
        },
    }


@router.get("/trends", summary="大屏趋势：告警周趋势/级别趋势/恢复率/主机/资源")
async def trends(
    min_severity: int = Query(3, ge=0, le=5, description="仅统计不低于该级别的告警（大屏默认3=一般严重及以上）"),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """领导查看的多维度趋势数据：
    - alert_trend_day: 近 7 天按天的告警总量 / 严重+灾难 / 一般严重
    - severity_trend_day: 近 7 天按天的各高优级别告警数（堆叠面积）
    - recovery_rate_trend_day: 近 7 天按天的告警恢复率（%）
    - alert_trend_hour: 近 24 小时按小时的告警总量 / 未恢复（和 summary.alert_trend 口径一致）
    - host_alert_trend_day: 近 7 天每天出现告警的主机数（作为主机活跃度近似）
    """
    now = utcnow()
    # 近 7 天：以当天为最后一天，向前 6 天，共 7 个日桶
    day_buckets: list[dict] = []
    for i in range(6, -1, -1):
        day_start = (now - timedelta(days=i)).replace(hour=0, minute=0, second=0, microsecond=0)
        day_buckets.append({
            "date": day_start.strftime("%m-%d"),
            "day_start": day_start,
            "day_end": day_start + timedelta(days=1),
            "total": 0,
            "crit": 0,  # 灾难 + 严重
            "gen": 0,   # 一般严重
            "warn": 0,  # 警告
            "resolved": 0,
            "hosts": set(),
        })

    # 严重级别集合（一般严重及以上）
    severity_labels = (
        [label for label, num in SEVERITY_LABEL_TO_NUM.items() if num >= min_severity]
        if min_severity > 0 else None
    )
    # 近 8 天拉全量（避免恢复时间跨天的告警漏掉）
    since = now - timedelta(days=8)
    query = select(Alert).where(
        func.coalesce(Alert.occurred_at, Alert.created_at) >= since
    )
    if severity_labels:
        query = query.where(Alert.severity.in_(severity_labels))
    all_alerts = (await db.execute(query)).scalars().all()

    # 填充日桶
    for a in all_alerts:
        # 告警发生日期（或创建日期兜底）
        occurred = a.occurred_at or a.created_at
        if occurred is None:
            continue
        # 找到对应的日桶
        bucket = None
        for b in day_buckets:
            if b["day_start"] <= occurred < b["day_end"]:
                bucket = b
                break
        if bucket is None:
            continue
        bucket["total"] += 1
        bucket["hosts"].add(a.host or "")
        sev = a.severity or "未分类"
        if sev in ("灾难", "严重"):
            bucket["crit"] += 1
        elif sev == "一般严重":
            bucket["gen"] += 1
        elif sev == "警告":
            bucket["warn"] += 1
        # 恢复统计：按恢复日期入桶
        if a.status == ALERT_RESOLVED and a.recovered_at:
            rec_bucket = None
            for b in day_buckets:
                if b["day_start"] <= a.recovered_at < b["day_end"]:
                    rec_bucket = b
                    break
            if rec_bucket:
                rec_bucket["resolved"] += 1

    # 清理临时字段，输出前端友好结构
    alert_trend_day = [
        {
            "date": b["date"],
            "total": b["total"],
            "crit": b["crit"],
            "gen": b["gen"],
            "warn": b["warn"],
        }
        for b in day_buckets
    ]
    severity_trend_day = [
        {
            "date": b["date"],
            "灾难": 0,  # 这俩可能不在 min_severity≥3 里？不，都在，crit已经合并，这里拆分
            "严重": 0,
            "一般严重": b["gen"],
            "警告": b["warn"],
        }
        for b in day_buckets
    ]
    # 拆分 crit 到灾难/严重：需要再统计一次
    for i, a in enumerate(all_alerts):
        occurred = a.occurred_at or a.created_at
        if occurred is None:
            continue
        for j, b in enumerate(day_buckets):
            if b["day_start"] <= occurred < b["day_end"]:
                sev = a.severity or "未分类"
                if sev == "灾难":
                    severity_trend_day[j]["灾难"] += 1
                elif sev == "严重":
                    severity_trend_day[j]["严重"] += 1
                break

    recovery_rate_trend_day = []
    host_alert_trend_day = []
    for b in day_buckets:
        total = b["total"]
        resolved = b["resolved"]
        rate = round(resolved / total * 100, 1) if total > 0 else None
        recovery_rate_trend_day.append({"date": b["date"], "rate": rate, "resolved": resolved, "total": total})
        host_alert_trend_day.append({"date": b["date"], "hosts": len(b["hosts"]) - (1 if "" in b["hosts"] else 0)})

    # 近 24 小时小时桶（复用 summary 逻辑，只拉近 24h 的≥min_severity告警）
    since_24h = now - timedelta(hours=24)
    query_24h = select(Alert).where(Alert.occurred_at >= since_24h)
    if severity_labels:
        query_24h = query_24h.where(Alert.severity.in_(severity_labels))
    alerts_24h = (await db.execute(query_24h)).scalars().all()

    end_hour = now.replace(minute=0, second=0, microsecond=0)
    hour_buckets: list[dict] = []
    for i in range(23, -1, -1):
        hour_start = end_hour - timedelta(hours=i)
        hour_buckets.append({"hour": hour_start.strftime("%H:00"), "total": 0, "problem": 0})
    index_base = end_hour - timedelta(hours=23)
    for a in alerts_24h:
        if a.occurred_at is None:
            continue
        offset = int((a.occurred_at - index_base).total_seconds() // 3600)
        if 0 <= offset < len(hour_buckets):
            hour_buckets[offset]["total"] += 1
            if a.status == ALERT_PROBLEM:
                hour_buckets[offset]["problem"] += 1

    return {
        "min_severity": min_severity,
        "window_day": 7,
        "window_hour": 24,
        "alert_trend_day": alert_trend_day,
        "severity_trend_day": severity_trend_day,
        "recovery_rate_trend_day": recovery_rate_trend_day,
        "alert_trend_hour": hour_buckets,
        "host_alert_trend_day": host_alert_trend_day,
    }


@router.get("/host-usage", summary="主机资源 TOP5 与可用性统计（Zabbix）")
async def host_usage(top: int = 5, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        return {"available": True, **(await zabbix_service.query_usage_top(db, top=top))}
    except BizError as exc:
        # Zabbix 未配置/不可用时不阻塞仪表盘，由前端展示提示
        return {"available": False, "reason": exc.message}
