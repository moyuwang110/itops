"""运维工具箱：地址扫描（需登录）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_current_user
from app.core.exceptions import BizError
from app.services import network_tool_service

router = APIRouter(prefix="/network-tools", tags=["network-tools"],
                   dependencies=[Depends(get_current_user)])


@router.get("/scan", summary="地址扫描（仅私网）")
async def scan(
    cidr: str = Query(..., min_length=1, description="CIDR，如 192.168.1.0/24"),
) -> dict:
    try:
        return await network_tool_service.scan_addresses(cidr)
    except ValueError as exc:
        raise BizError(str(exc), code="bad_request", http_status=400)
