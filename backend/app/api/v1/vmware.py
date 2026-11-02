"""VMware vCenter 相关接口（需登录）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.services import vmware_service

router = APIRouter(prefix="/vmware", tags=["vmware"], dependencies=[Depends(get_current_user)])


@router.get("/vms", summary="获取 vCenter 虚拟机清单")
async def list_vms(db: AsyncSession = Depends(get_db)) -> dict:
    client = await vmware_service.get_vcenter_client(db)
    try:
        vms = await vmware_service.list_vms_safe(client)
    finally:
        await client.disconnect()
    powered_on = sum(1 for v in vms if v.get("power_state") == "poweredOn")
    powered_off = sum(1 for v in vms if v.get("power_state") == "poweredOff")
    suspended = sum(1 for v in vms if v.get("power_state") == "suspended")
    return {
        "total": len(vms),
        "powered_on": powered_on,
        "powered_off": powered_off,
        "suspended": suspended,
        "vms": vms,
    }
