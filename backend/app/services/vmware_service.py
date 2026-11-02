"""VMware vCenter 客户端获取与虚拟机清单查询（供 API 层复用）。"""
from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizError
from app.integrations import CLIENT_FACTORIES
from app.integrations.vmware import VCenterClient
from app.integrations.vmware.errors import VCenterError
from app.services import config_service


async def get_vcenter_client(db: AsyncSession) -> VCenterClient:
    """获取已启用的 vCenter 客户端（未配置则抛出 BizError）。

    调用方负责在 finally 中调用 client.disconnect()。
    """
    rows = await config_service.list_configs(db, "vmware")
    vcenter_cfg = next((r for r in rows if r.provider == "vcenter" and r.enabled), None)
    if vcenter_cfg is None:
        raise BizError("未配置或未启用 VMware vCenter Server，请先在集成配置中添加。",
                       code="not_configured", http_status=400)
    factory = CLIENT_FACTORIES.get("vcenter")
    if factory is None:
        raise BizError("vCenter 适配器未就绪", code="adapter_missing", http_status=500)
    plain = config_service.decrypt_settings(vcenter_cfg)
    client = factory(plain)
    await client.connect()
    return client


async def list_vms_safe(client: VCenterClient) -> list[dict[str, Any]]:
    """获取虚拟机清单，异常统一转换为 BizError。"""
    try:
        return await client.list_vms()
    except VCenterError as exc:
        raise BizError(str(exc), code=exc.code, http_status=exc.http_status)
    except Exception as exc:  # noqa: BLE001
        raise BizError(f"获取虚拟机清单失败：{exc}", code="vmware_error", http_status=502)
