"""资产自动发现：从 Zabbix / vCenter 同步 CI，并推断跨源关系。

关键约束：
- 同步只写 discovered 属性，人工维护的字段不被覆盖；
- 来源中消失的资产标记为 missing，不物理删除；
- 单个来源失败不影响其他来源。
"""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizError
from app.core.timeutil import utcnow
from app.models.asset import CIInstance, CIRelation
from app.models.constants import (
    CI_REL_CONNECTED_TO,
    CI_REL_RUNS_ON,
    CI_REL_SAME_ASSET,
    CI_REL_SOURCE_INFERRED,
    CI_SOURCE_VCENTER,
    CI_SOURCE_ZABBIX,
    CI_TYPE_APP,
    CI_TYPE_DATABASE,
    CI_TYPE_SERVER,
    CI_TYPE_VM,
)
from app.services import asset_service, vmware_service, zabbix_service

logger = logging.getLogger(__name__)

# 推断关系置信度
CONF_IP_MATCH = 0.7
CONF_HOSTNAME_MATCH = 0.5


def _norm_hostname(value: str) -> str:
    """去掉域名后缀并转小写，用于主机名比对。"""
    return (value or "").split(".")[0].strip().lower()


async def sync_zabbix(db: AsyncSession) -> dict[str, Any]:
    """从 Zabbix 同步主机为 server 类型 CI。"""
    hosts = await zabbix_service.query_hosts_overview(db, limit=2000)
    seen: set[str] = set()
    created = updated = 0
    for h in hosts:
        host = (h.get("host") or h.get("name") or "").strip()
        if not host:
            continue
        seen.add(host)
        attrs = {
            "hostname": host,
            "primary_ip": h.get("ip") or "",
            "host_groups": h.get("hostgroups") or [],
            "zabbix_available": h.get("available_label") or "",
            "os": h.get("os") or "",
            "idc": h.get("location") or "",
            "serial_no": h.get("serial_no") or "",
        }
        ci, is_new = await asset_service.upsert_discovered(
            db, CI_TYPE_SERVER, host, h.get("name") or host, attrs, CI_SOURCE_ZABBIX,
            operator="system:zabbix",
        )
        if is_new:
            created += 1
        else:
            updated += 1
    missing = await asset_service.mark_missing(db, CI_TYPE_SERVER, CI_SOURCE_ZABBIX, seen)
    await db.commit()
    return {"source": CI_SOURCE_ZABBIX, "created": created, "updated": updated,
            "missing": missing, "total": len(seen)}


async def sync_vcenter(db: AsyncSession) -> dict[str, Any]:
    """从 vCenter 同步虚拟机为 vm 类型 CI（vm 类型已下线时跳过）。"""
    if not await _type_id(db, CI_TYPE_VM):
        return {"source": CI_SOURCE_VCENTER, "created": 0, "updated": 0,
                "missing": 0, "total": 0, "skipped": True,
                "message": "虚拟机类型已下线，跳过 vCenter 同步"}
    client = await vmware_service.get_vcenter_client(db)
    try:
        vms = await vmware_service.list_vms_safe(client)
    finally:
        await client.disconnect()
    seen: set[str] = set()
    created = updated = 0
    for vm in vms:
        mor = (vm.get("mor") or "").strip()
        name = (vm.get("name") or "").strip()
        if not mor:
            continue
        seen.add(mor)
        attrs = {
            "moref": mor,
            "guest_ip": vm.get("guest_ip") or "",
            "guest_hostname": vm.get("guest_hostname") or "",
            "power_state": vm.get("power_state") or "",
            "guest_os": vm.get("guest_os") or "",
            "num_cpu": vm.get("num_cpu") or 0,
            "memory_mb": vm.get("memory_mb") or 0,
            "resource_pool": vm.get("resource_pool") or "",
            "tools_status": vm.get("guest_tools_status") or "",
            "annotation": vm.get("annotation") or "",
        }
        ci, is_new = await asset_service.upsert_discovered(
            db, CI_TYPE_VM, mor, name or mor, attrs, CI_SOURCE_VCENTER,
            operator="system:vcenter",
        )
        if is_new:
            created += 1
        else:
            updated += 1
    missing = await asset_service.mark_missing(db, CI_TYPE_VM, CI_SOURCE_VCENTER, seen)
    await db.commit()
    return {"source": CI_SOURCE_VCENTER, "created": created, "updated": updated,
            "missing": missing, "total": len(seen)}


async def _type_id(db: AsyncSession, code: str) -> int:
    """取类型 id。"""
    t = await asset_service.get_type_by_code(db, code)
    return t.id if t else 0


CONF_PORT_MAP = 0.9
CONF_IP_RUNS_ON = 0.8
CONF_APP_RUNS_ON = 0.6


async def infer_relations(db: AsyncSession) -> int:
    """推断跨类型资产关系。

    - 服务器 ↔ 虚拟机：IP / 主机名相同 → same_asset（虚拟机类型已下线，保留兼容）
    - 公网端口映射 → 服务器/虚拟机：内网 IP 相同 → connected_to（防火墙开放端口）
    - 数据库 → 主机：主 IP 相同 → runs_on
    - 应用 → 主机：应用 IP 相同 → runs_on
    """
    codes = (CI_TYPE_SERVER, CI_TYPE_VM, CI_TYPE_DATABASE, CI_TYPE_APP, "port_mapping")
    code_tid: dict[str, int] = {}
    for code in codes:
        tid = await _type_id(db, code)
        if tid:
            code_tid[code] = tid
    if not code_tid:
        return 0
    tid_code = {tid: code for code, tid in code_tid.items()}
    rows = (await db.execute(
        select(CIInstance).where(
            CIInstance.type_id.in_(list(code_tid.values())),
            CIInstance.is_deleted.is_(False),
        )
    )).scalars().all()
    by_code: dict[str, list[CIInstance]] = {code: [] for code in code_tid}
    for ci in rows:
        by_code[tid_code[ci.type_id]].append(ci)

    servers = by_code.get(CI_TYPE_SERVER, [])
    vms = by_code.get(CI_TYPE_VM, [])

    server_by_ip: dict[str, CIInstance] = {}
    server_by_host: dict[str, CIInstance] = {}
    for s in servers:
        attrs = s.attributes or {}
        ip = (attrs.get("primary_ip") or "").strip()
        if ip:
            server_by_ip.setdefault(ip, s)
        host = _norm_hostname(attrs.get("hostname") or s.name)
        if host:
            server_by_host.setdefault(host, s)

    vm_by_ip: dict[str, CIInstance] = {}
    for v in vms:
        ip = str((v.attributes or {}).get("guest_ip") or "").strip()
        if ip:
            vm_by_ip.setdefault(ip, v)

    # 主机 IP 索引：服务器优先，其次虚拟机
    host_by_ip: dict[str, CIInstance] = {}
    host_by_ip.update(vm_by_ip)
    host_by_ip.update(server_by_ip)

    existing = {
        (r.src_id, r.dst_id, r.relation_type)
        for r in (await db.execute(select(CIRelation))).scalars().all()
    }
    added = 0

    def add(src: CIInstance, dst: CIInstance, rel_type: str,
            confidence: float, remark: str) -> None:
        nonlocal added
        key = (src.id, dst.id, rel_type)
        if key in existing:
            return
        db.add(CIRelation(
            src_id=src.id, dst_id=dst.id, relation_type=rel_type,
            confidence=confidence, source=CI_REL_SOURCE_INFERRED, remark=remark,
        ))
        existing.add(key)
        added += 1

    # 1) 虚拟机与服务器：IP / 主机名匹配
    for vm in vms:
        attrs = vm.attributes or {}
        target: CIInstance | None = None
        confidence = 0.0
        vm_ip = (attrs.get("guest_ip") or "").strip()
        if vm_ip and vm_ip in server_by_ip:
            target, confidence = server_by_ip[vm_ip], CONF_IP_MATCH
        else:
            vm_host = _norm_hostname(attrs.get("guest_hostname") or vm.name)
            if vm_host and vm_host in server_by_host:
                target, confidence = server_by_host[vm_host], CONF_HOSTNAME_MATCH
        if target is not None:
            add(vm, target, CI_REL_SAME_ASSET, confidence, "由 IP/主机名自动匹配")

    # 2) 公网端口映射 → 服务器/虚拟机（防火墙开放端口）
    for pm in by_code.get("port_mapping", []):
        ip = str((pm.attributes or {}).get("vserver_ip") or "").strip()
        target = vm_by_ip.get(ip) or server_by_ip.get(ip)
        if target is not None:
            add(pm, target, CI_REL_CONNECTED_TO, CONF_PORT_MAP, "按内网 IP 匹配端口映射")

    # 3) 数据库 → 主机
    for ci in by_code.get(CI_TYPE_DATABASE, []):
        ip = str((ci.attributes or {}).get("primary_ip") or "").strip()
        host = host_by_ip.get(ip)
        if host is not None:
            add(ci, host, CI_REL_RUNS_ON, CONF_IP_RUNS_ON, "按主 IP 匹配宿主机")

    # 4) 应用 → 主机
    for ci in by_code.get(CI_TYPE_APP, []):
        attrs = ci.attributes or {}
        ip = str(attrs.get("app_IP") or attrs.get("app_ip") or "").strip()
        host = host_by_ip.get(ip)
        if host is not None:
            add(ci, host, CI_REL_RUNS_ON, CONF_APP_RUNS_ON, "按应用 IP 匹配宿主机")

    if added:
        await db.commit()
    return added


async def sync_all(db: AsyncSession, source: str = "all") -> dict[str, Any]:
    """执行同步。source: all / zabbix / vcenter。"""
    await asset_service.ensure_builtin_types(db)
    results: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    tasks = []
    if source in ("all", "zabbix"):
        tasks.append(("zabbix", sync_zabbix))
    if source in ("all", "vcenter"):
        tasks.append(("vcenter", sync_vcenter))
    for name, fn in tasks:
        try:
            results.append(await fn(db))
        except BizError as exc:
            errors.append({"source": name, "message": exc.message})
            logger.warning("资产同步失败 source=%s: %s", name, exc.message)
        except Exception as exc:  # noqa: BLE001
            errors.append({"source": name, "message": str(exc)})
            logger.exception("资产同步异常 source=%s", name)
    try:
        inferred = await infer_relations(db)
    except Exception as exc:  # noqa: BLE001
        logger.exception("关系推断失败: %s", exc)
        inferred = 0
    return {
        "ok": not errors,
        "synced_at": utcnow().isoformat(),
        "results": results,
        "errors": errors,
        "inferred_relations": inferred,
    }
