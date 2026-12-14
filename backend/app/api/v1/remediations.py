"""自动处置：Runbook 白名单、执行计划与执行接口。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.exceptions import BizError
from app.models.alert import Alert
from app.models.report import Report
from app.services import remediation_service

router = APIRouter(prefix="/remediations", tags=["remediations"],
                   dependencies=[Depends(get_current_user)])


class PlanRequest(BaseModel):
    alert_id: int
    report_id: int | None = None
    runbook_id: str


@router.get("/runbooks", summary="Runbook 白名单（可按告警给出推荐）")
async def list_runbooks(
    alert_id: int | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    alert = None
    result = None
    if alert_id is not None:
        alert = await db.get(Alert, alert_id)
        if alert is None:
            raise BizError("告警不存在", code="not_found", http_status=404)
        report = (await db.execute(
            select(Report).where(Report.alert_id == alert_id)
        )).scalars().first()
        result = report.result if report else None
    items = remediation_service.suggest_runbooks(alert, result)
    # 标注 Runbook 对应的 Zabbix 脚本是否真实存在，避免生成注定失败的计划
    try:
        scripts = await remediation_service.list_zabbix_scripts(db)
        names = {str(s.get("name")) for s in scripts}
        for it in items:
            it["script_available"] = it["zabbix_script"] in names
    except Exception:  # noqa: BLE001  Zabbix 不可用时不影响白名单展示
        for it in items:
            it["script_available"] = None
    return {"items": items}


@router.post("/plans", summary="生成执行计划（不执行）")
async def create_plan(
    body: PlanRequest,
    user: str = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    action = await remediation_service.create_plan(
        db,
        alert_id=body.alert_id,
        report_id=body.report_id,
        runbook_id=body.runbook_id,
        triggered_by="manual",
    )
    return remediation_service.serialize_action(action)


@router.get("/plans", summary="执行计划列表")
async def list_plans(
    alert_id: int | None = None,
    report_id: int | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict:
    actions = await remediation_service.list_plans(
        db, alert_id=alert_id, report_id=report_id, limit=limit
    )
    return {"items": [remediation_service.serialize_action(a) for a in actions]}


@router.post("/plans/{action_id}/execute", summary="确认执行计划")
async def execute_plan(
    action_id: int,
    user: str = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    action = await remediation_service.execute_plan(db, action_id, user)
    return remediation_service.serialize_action(action)


@router.post("/plans/{action_id}/cancel", summary="取消执行计划")
async def cancel_plan(
    action_id: int,
    db: AsyncSession = Depends(get_db),
) -> dict:
    action = await remediation_service.cancel_plan(db, action_id)
    return remediation_service.serialize_action(action)


@router.get("/zabbix-scripts", summary="列出 Zabbix 中可用于处置的脚本")
async def list_scripts(
    keyword: str = "",
    db: AsyncSession = Depends(get_db),
) -> dict:
    return {"items": await remediation_service.list_zabbix_scripts(db, keyword)}
