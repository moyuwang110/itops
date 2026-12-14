"""服务器（虚拟机）运行情况查询与导出接口（需登录）。

支持一次查询多台主机（单次上限 10 台），导出格式：
- xlsx：Excel（汇总分析 / 原始指标数据 / 异常点明细 / 数据缺口）
- html：自包含精美 HTML 报告（内联 SVG 图表，可直接浏览器打开）
- pdf：基于同一 HTML 的浏览器打印（打开即弹出打印对话框，另存为 PDF）
"""
from __future__ import annotations

import time
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.exceptions import BizError
from app.services import host_runtime_service, zabbix_service

router = APIRouter(prefix="/host-runtime", tags=["host-runtime"],
                   dependencies=[Depends(get_current_user)])

XLSX_MEDIA = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _parse_window(start: str | None, end: str | None) -> tuple[int, int]:
    now = int(time.time())
    try:
        end_ts = zabbix_service.parse_time(end) or now
        start_ts = zabbix_service.parse_time(start) or end_ts - 86400
    except ValueError as exc:
        raise BizError(str(exc), code="bad_time") from exc
    if start_ts >= end_ts:
        raise BizError("开始时间必须早于结束时间", code="bad_range")
    if end_ts - start_ts > 366 * 86400:
        raise BizError("时间范围最长 366 天", code="bad_range")
    return start_ts, end_ts


def _parse_host_ids(host_ids: list[str] | None, host_id: str | None) -> list[str]:
    ids = [h.strip() for h in (host_ids or []) if h and h.strip()]
    if not ids and host_id:
        ids = [host_id.strip()]
    if not ids:
        raise BizError("请至少选择一台主机", code="no_host")
    return ids


@router.get("/analysis", summary="服务器运行分析（支持多主机/指标聚合/异常归纳/数据缺口）")
async def analysis(
    host_ids: list[str] | None = Query(default=None, description="主机ID列表（可重复参数）"),
    host_id: str | None = Query(default=None, description="单主机ID（兼容）"),
    start: str | None = Query(default=None, description="秒级时间戳或 ISO8601"),
    end: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    ids = _parse_host_ids(host_ids, host_id)
    start_ts, end_ts = _parse_window(start, end)
    return await host_runtime_service.analyze_hosts(db, ids, start_ts, end_ts)


@router.get("/export", summary="导出运行分析（format=xlsx|html|pdf）")
async def export(
    host_ids: list[str] | None = Query(default=None),
    host_id: str | None = Query(default=None, description="单主机ID（兼容）"),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
    fmt: str = Query(default="xlsx", pattern="^(xlsx|html|pdf)$", alias="format"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    ids = _parse_host_ids(host_ids, host_id)
    start_ts, end_ts = _parse_window(start, end)

    if fmt == "xlsx":
        content, filename = await host_runtime_service.export_hosts_xlsx(
            db, ids, start_ts, end_ts)
        return Response(content, media_type=XLSX_MEDIA, headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "Content-Length": str(len(content)),
        })

    bundle = await host_runtime_service.analyze_hosts(db, ids, start_ts, end_ts)
    ok = [r for r in bundle["results"] if not r.get("error")]
    if not ok:
        raise BizError("所选主机均未取得监控数据，无法导出", code="no_data")
    html = host_runtime_service.build_html_report(
        bundle["window"], bundle["results"], auto_print=(fmt == "pdf"))

    if fmt == "pdf":
        # 浏览器打开后自动弹出打印对话框（另存 PDF），保留完整排版
        return Response(html, media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": "inline"})

    content = html.encode("utf-8")
    s_label = time.strftime("%Y%m%d%H%M", time.localtime(start_ts))
    e_label = time.strftime("%Y%m%d%H%M", time.localtime(end_ts))
    host_names = "-".join(((r.get("host") or {}).get("host") or "h")
                          .replace("/", "_")[:16] for r in ok[:3])
    if len(ok) > 3:
        host_names += f"-等{len(ok)}台"
    filename = f"runtime_{host_names}_{s_label}-{e_label}.html"
    return Response(content, media_type="text/html; charset=utf-8", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
        "Content-Length": str(len(content)),
    })
