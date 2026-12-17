"""报表输出：Zabbix 告警报表与 MYOPS 运维报表（自定义时间范围 + CSV 导出）。"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.exceptions import BizError
from app.core.timeutil import to_iso, to_naive_utc, utcnow
from app.models.alert import Alert
from app.models.config import IntegrationConfig
from app.models.constants import ALERT_PROBLEM, ALERT_RESOLVED
from app.models.ipam import IPAddress
from app.models.report import Report
from app.services import asset_service, inspection_report_service

router = APIRouter(prefix="/report-output", tags=["report-output"],
                   dependencies=[Depends(get_current_user)])

MAX_DAYS = 366


def _resolve_range(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    end = to_naive_utc(end) or utcnow()
    start = to_naive_utc(start) or (end - timedelta(days=7))
    if start > end:
        raise BizError("开始时间不能晚于结束时间", code="invalid_range", http_status=400)
    if (end - start).days > MAX_DAYS:
        raise BizError(f"时间范围不能超过 {MAX_DAYS} 天", code="range_too_large", http_status=400)
    return start, end


def _day_labels(start: datetime, end: datetime) -> list[str]:
    labels: list[str] = []
    cur = start.date()
    while cur <= end.date():
        labels.append(cur.isoformat())
        cur += timedelta(days=1)
    return labels


def _fill_daily(labels: list[str], counts: dict[str, int]) -> list[dict]:
    return [{"date": d, "count": int(counts.get(d, 0))} for d in labels]


def _csv_response(rows: list[list], filename: str) -> Response:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerows(rows)
    # 加 BOM，保证 Excel 打开中文不乱码
    content = "\ufeff" + buf.getvalue()
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


async def _zabbix_data(db: AsyncSession, start: datetime, end: datetime,
                       detail_limit: int | None = 500) -> dict:
    base = (Alert.occurred_at >= start, Alert.occurred_at <= end)

    # 汇总：按级别 + 状态聚合
    grouped = (await db.execute(
        select(Alert.severity, Alert.status, func.count(Alert.id))
        .where(*base).group_by(Alert.severity, Alert.status)
    )).all()
    total = problem = resolved = 0
    severity_dist: dict[str, int] = {}
    for sev, status, cnt in grouped:
        cnt = int(cnt)
        total += cnt
        severity_dist[sev or "未分级"] = severity_dist.get(sev or "未分级", 0) + cnt
        if status == ALERT_PROBLEM:
            problem += cnt
        elif status == ALERT_RESOLVED:
            resolved += cnt

    # 按天趋势
    day_col = func.date(Alert.occurred_at)
    day_rows = (await db.execute(
        select(day_col, func.count(Alert.id)).where(*base).group_by(day_col)
    )).all()
    counts = {str(d): int(c) for d, c in day_rows if d is not None}
    daily = _fill_daily(_day_labels(start, end), counts)

    # 主机 TOP10（按告警数）
    host_rows = (await db.execute(
        select(
            Alert.host,
            func.count(Alert.id).label("total"),
            func.sum(case((Alert.status == ALERT_PROBLEM, 1), else_=0)).label("problem"),
        )
        .where(*base, Alert.host != "")
        .group_by(Alert.host)
        .order_by(func.count(Alert.id).desc())
        .limit(10)
    )).all()
    host_top = [
        {"host": h, "total": int(t), "problem": int(p or 0)}
        for h, t, p in host_rows
    ]

    # 明细（页面预览默认最多 500 条；导出 CSV 时全量）
    detail_stmt = select(Alert).where(*base).order_by(Alert.occurred_at.desc())
    if detail_limit is not None:
        detail_stmt = detail_stmt.limit(detail_limit)
    detail_rows = (await db.execute(detail_stmt)).scalars().all()
    detail = [{
        "event_id": a.event_id,
        "occurred_at": to_iso(a.occurred_at),
        "host": a.host,
        "host_ip": a.host_ip,
        "severity": a.severity,
        "status": a.status,
        "title": a.title,
    } for a in detail_rows]

    return {
        "range": {"start": to_iso(start), "end": to_iso(end)},
        "summary": {
            "total": total,
            "problem": problem,
            "resolved": resolved,
            "critical": (severity_dist.get("灾难", 0) + severity_dist.get("严重", 0)),
        },
        "severity_dist": severity_dist,
        "daily": daily,
        "host_top": host_top,
        "detail": detail,
    }


async def _itops_data(db: AsyncSession, start: datetime, end: datetime) -> dict:
    alert_where = (Alert.occurred_at >= start, Alert.occurred_at <= end)
    report_where = (Report.created_at >= start, Report.created_at <= end)

    total_alerts = (await db.execute(
        select(func.count(Alert.id)).where(*alert_where)
    )).scalar_one()
    total_reports = (await db.execute(
        select(func.count(Report.id)).where(*report_where)
    )).scalar_one()

    # 分析状态分布（时间范围内发生的告警）
    analysis_rows = (await db.execute(
        select(Alert.analysis_status, func.count(Alert.id))
        .where(*alert_where).group_by(Alert.analysis_status)
    )).all()
    analysis = {str(k): int(v) for k, v in analysis_rows}
    done = int(analysis.get("success", 0)) + int(analysis.get("failed", 0))
    success_rate = round(analysis.get("success", 0) / done * 100, 1) if done else None

    # 告警 / 报告 按天趋势
    alert_day_rows = (await db.execute(
        select(func.date(Alert.occurred_at), func.count(Alert.id))
        .where(*alert_where).group_by(func.date(Alert.occurred_at))
    )).all()
    report_day_rows = (await db.execute(
        select(func.date(Report.created_at), func.count(Report.id))
        .where(*report_where).group_by(func.date(Report.created_at))
    )).all()
    labels = _day_labels(start, end)
    alert_daily = _fill_daily(labels, {str(d): int(c) for d, c in alert_day_rows if d})
    report_daily = _fill_daily(labels, {str(d): int(c) for d, c in report_day_rows if d})

    # 资产
    try:
        asset_stats = await asset_service.stats(db)
    except Exception:  # noqa: BLE001  资产表异常不影响报表
        asset_stats = {"total": 0, "missing": 0}

    # IPAM
    ip_total = (await db.execute(select(func.count(IPAddress.id)))).scalar_one()
    ip_used = (await db.execute(
        select(func.count(IPAddress.id)).where(IPAddress.status == "used")
    )).scalar_one()
    ip_conflict = (await db.execute(
        select(func.count(IPAddress.id)).where(IPAddress.status == "conflict")
    )).scalar_one()

    # 集成
    integrations = (await db.execute(select(IntegrationConfig))).scalars().all()
    enabled = [c for c in integrations if c.enabled]
    abnormal = [c for c in enabled if c.last_test_ok is False]

    return {
        "range": {"start": to_iso(start), "end": to_iso(end)},
        "summary": {
            "alerts": int(total_alerts),
            "reports": int(total_reports),
            "success_rate": success_rate,
            "assets_total": int(asset_stats.get("total", 0)),
            "assets_missing": int(asset_stats.get("missing", 0)),
            "ip_total": int(ip_total),
            "ip_used": int(ip_used),
            "ip_conflict": int(ip_conflict),
            "ip_utilization": round(ip_used / ip_total * 100, 1) if ip_total else 0,
            "integrations_total": len(integrations),
            "integrations_enabled": len(enabled),
            "integrations_abnormal": len(abnormal),
        },
        "analysis": {
            "success": int(analysis.get("success", 0)),
            "failed": int(analysis.get("failed", 0)),
            "processing": int(analysis.get("processing", 0)),
            "pending": int(analysis.get("pending", 0)),
            "success_rate": success_rate,
        },
        "alert_daily": alert_daily,
        "report_daily": report_daily,
    }


@router.get("/zabbix", summary="Zabbix 告警报表（自定义时间范围）")
async def zabbix_report(
    start: datetime | None = None,
    end: datetime | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict:
    s, e = _resolve_range(start, end)
    return await _zabbix_data(db, s, e)


@router.get("/zabbix/export", summary="导出 Zabbix 告警报表 CSV")
async def zabbix_export(
    start: datetime | None = None,
    end: datetime | None = None,
    db: AsyncSession = Depends(get_db),
) -> Response:
    s, e = _resolve_range(start, end)
    data = await _zabbix_data(db, s, e, detail_limit=None)
    rows: list[list] = [["发生时间", "主机", "主机IP", "级别", "状态", "告警标题", "event_id"]]
    for a in data["detail"]:
        rows.append([
            a["occurred_at"] or "",
            a["host"] or "",
            a["host_ip"] or "",
            a["severity"] or "",
            "未恢复" if a["status"] == ALERT_PROBLEM else "已恢复",
            a["title"] or "",
            a["event_id"] or "",
        ])
    filename = f"zabbix-report-{s:%Y%m%d}-{e:%Y%m%d}.csv"
    return _csv_response(rows, filename)


@router.get("/zabbix/inspection", summary="Zabbix 巡检报告（HTML，实时取数）")
async def zabbix_inspection(
    download: bool = Query(False, description="true 时作为附件下载，否则浏览器内预览/打印"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    html, _ = await inspection_report_service.build(db)
    filename = f"zabbix-inspection-{datetime.now():%Y%m%d-%H%M}.html"
    disposition = "attachment" if download else "inline"
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(filename)}",
            "Content-Length": str(len(html.encode("utf-8"))),
        },
    )


@router.get("/itops", summary="MYOPS 运维报表（自定义时间范围）")
async def itops_report(
    start: datetime | None = None,
    end: datetime | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict:
    s, e = _resolve_range(start, end)
    return await _itops_data(db, s, e)


@router.get("/itops/export", summary="导出 MYOPS 报表 CSV")
async def itops_export(
    start: datetime | None = None,
    end: datetime | None = None,
    db: AsyncSession = Depends(get_db),
) -> Response:
    s, e = _resolve_range(start, end)
    data = await _itops_data(db, s, e)
    sm = data["summary"]
    rows: list[list] = [["指标", "数值"]]
    rows += [
        ["时间范围", f"{data['range']['start']} ~ {data['range']['end']}"],
        ["告警接入数", sm["alerts"]],
        ["AI 分析报告数", sm["reports"]],
        ["分析成功率", f"{sm['success_rate']}%" if sm["success_rate"] is not None else "-"],
        ["资产总数", sm["assets_total"]],
        ["失联资产", sm["assets_missing"]],
        ["IP 地址总数", sm["ip_total"]],
        ["已使用 IP", sm["ip_used"]],
        ["IP 冲突数", sm["ip_conflict"]],
        ["IP 使用率", f"{sm['ip_utilization']}%"],
        ["集成总数", sm["integrations_total"]],
        ["已启用集成", sm["integrations_enabled"]],
        ["异常集成", sm["integrations_abnormal"]],
    ]
    rows += [[], ["日期", "告警数", "分析报告数"]]
    for a, r in zip(data["alert_daily"], data["report_daily"]):
        rows.append([a["date"], a["count"], r["count"]])
    filename = f"myops-report-{s:%Y%m%d}-{e:%Y%m%d}.csv"
    return _csv_response(rows, filename)
