"""资产中心（内置 CMDB）服务：类型、属性、CI 实例、关系、统计与变更审计。

设计要点：
- 单一实例表 + JSON 属性，不按类型分表；
- 属性所有权（discovered / manual / both）隔离，同步只写 discovered，人工字段不被覆盖；
- 软删除 + 失联标记（missing），来源消失不物理删除。
"""
from __future__ import annotations

import ipaddress
import logging
from typing import Any

from sqlalchemy import String, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import BizError
from app.core.timeutil import to_iso, utcnow
from app.models.asset import (
    CIAttribute,
    CIChangeLog,
    CIInstance,
    CIRelation,
    CIType,
)
from app.models.constants import (
    CI_ACTION_CREATE,
    CI_ACTION_DELETE,
    CI_ACTION_IMPORT,
    CI_ACTION_RESTORE,
    CI_ACTION_SYNC,
    CI_ACTION_UPDATE,
    CI_OWNER_BOTH,
    CI_OWNER_DISCOVERED,
    CI_OWNER_MANUAL,
    CI_REL_SOURCE_MANUAL,
    CI_SOURCE_IMPORT,
    CI_STATUS_IN_USE,
    CI_STATUS_MISSING,
    CI_TYPE_APP,
    CI_TYPE_DATABASE,
    CI_TYPE_DEPARTMENT,
    CI_TYPE_DOMAIN,
    CI_TYPE_MIDDLEWARE,
    CI_TYPE_NETWORK_DEVICE,
    CI_TYPE_PERSON,
    CI_TYPE_PORT_MAPPING,
    CI_TYPE_SERVER,
    CI_TYPE_VM,
)

logger = logging.getLogger(__name__)

# ---------- 内置类型与默认属性 ----------

BUILTIN_TYPES: list[dict[str, Any]] = [
    {
        "code": CI_TYPE_SERVER, "name": "服务器", "icon": "Monitor",
        "identity_attr": "hostname", "sort_order": 1,
        "attributes": [
            ("hostname", "主机名", "string", CI_OWNER_DISCOVERED, True),
            ("primary_ip", "主 IP", "string", CI_OWNER_DISCOVERED, True),
            ("os", "操作系统", "string", CI_OWNER_BOTH, False),
            ("cpu_cores", "CPU 核数", "number", CI_OWNER_DISCOVERED, False),
            ("memory_gb", "内存(GB)", "number", CI_OWNER_DISCOVERED, False),
            ("disk_gb", "磁盘(GB)", "number", CI_OWNER_BOTH, False),
            ("host_groups", "主机组", "json", CI_OWNER_DISCOVERED, True),
            ("zabbix_available", "Zabbix 可用性", "enum", CI_OWNER_DISCOVERED, True),
            ("idc", "机房", "string", CI_OWNER_BOTH, False),
            ("rack", "机柜位置", "string", CI_OWNER_MANUAL, False),
            ("serial_no", "序列号", "string", CI_OWNER_BOTH, False),
            ("purchase_date", "采购日期", "date", CI_OWNER_MANUAL, False),
            ("warranty_end", "保修到期", "date", CI_OWNER_MANUAL, False),
        ],
    },
    {
        "code": CI_TYPE_VM, "name": "虚拟机", "icon": "Cpu",
        "identity_attr": "moref", "sort_order": 2,
        "attributes": [
            ("moref", "vCenter MoRef", "string", CI_OWNER_DISCOVERED, False),
            ("guest_ip", "客户机 IP", "string", CI_OWNER_DISCOVERED, True),
            ("guest_hostname", "客户机主机名", "string", CI_OWNER_DISCOVERED, True),
            ("power_state", "电源状态", "enum", CI_OWNER_DISCOVERED, True),
            ("guest_os", "操作系统", "string", CI_OWNER_DISCOVERED, False),
            ("num_cpu", "vCPU", "number", CI_OWNER_DISCOVERED, True),
            ("memory_mb", "内存(MB)", "number", CI_OWNER_DISCOVERED, True),
            ("resource_pool", "资源池", "string", CI_OWNER_DISCOVERED, False),
            ("esxi_host", "宿主机", "string", CI_OWNER_DISCOVERED, True),
            ("tools_status", "Tools 状态", "enum", CI_OWNER_DISCOVERED, False),
            ("annotation", "备注", "string", CI_OWNER_DISCOVERED, False),
        ],
    },
    {
        "code": CI_TYPE_DATABASE, "name": "数据库", "icon": "Coin",
        "identity_attr": "instance_name", "sort_order": 4,
        "attributes": [
            ("instance_name", "实例名", "string", CI_OWNER_MANUAL, True),
            ("db_type", "数据库类型", "enum", CI_OWNER_MANUAL, True),
            ("version", "版本", "string", CI_OWNER_MANUAL, False),
            ("port", "端口", "number", CI_OWNER_MANUAL, False),
            ("primary_ip", "主 IP", "string", CI_OWNER_MANUAL, True),
            ("data_size_gb", "数据量(GB)", "number", CI_OWNER_MANUAL, False),
            ("sla_level", "SLA 等级", "enum", CI_OWNER_MANUAL, False),
        ],
    },
    {
        "code": CI_TYPE_MIDDLEWARE, "name": "中间件", "icon": "Files",
        "identity_attr": "instance_name", "sort_order": 4,
        "attributes": [
            ("instance_name", "实例名", "string", CI_OWNER_MANUAL, True),
            ("middleware_type", "中间件类型", "enum", CI_OWNER_MANUAL, True),
            ("version", "版本", "string", CI_OWNER_MANUAL, False),
            ("port", "端口", "number", CI_OWNER_MANUAL, False),
            ("primary_ip", "主 IP", "string", CI_OWNER_MANUAL, True),
            ("cluster_name", "集群名", "string", CI_OWNER_MANUAL, False),
            ("sla_level", "SLA 等级", "enum", CI_OWNER_MANUAL, False),
        ],
    },
    {
        "code": CI_TYPE_NETWORK_DEVICE, "name": "网络设备", "icon": "Connection",
        "identity_attr": "mgmt_ip", "sort_order": 5,
        "attributes": [
            ("mgmt_ip", "管理 IP", "string", CI_OWNER_MANUAL, True),
            ("device_type", "设备类型", "enum", CI_OWNER_MANUAL, True),
            ("vendor", "厂商", "string", CI_OWNER_MANUAL, False),
            ("model", "型号", "string", CI_OWNER_MANUAL, False),
            ("sn", "序列号", "string", CI_OWNER_MANUAL, False),
            ("os_version", "系统版本", "string", CI_OWNER_MANUAL, False),
            ("rack", "机柜位置", "string", CI_OWNER_MANUAL, False),
        ],
    },
    {
        "code": CI_TYPE_APP, "name": "应用", "icon": "Grid",
        "identity_attr": "app_code", "sort_order": 3,
        "attributes": [
            ("app_code", "应用编码", "string", CI_OWNER_MANUAL, True),
            ("app_name", "应用名称", "string", CI_OWNER_MANUAL, True),
            ("owner", "负责人", "string", CI_OWNER_MANUAL, True),
            ("tech_stack", "技术栈", "string", CI_OWNER_MANUAL, False),
            ("repo_url", "代码仓库", "string", CI_OWNER_MANUAL, False),
            ("sla_level", "SLA 等级", "enum", CI_OWNER_MANUAL, False),
        ],
    },
    {
        "code": CI_TYPE_PORT_MAPPING, "name": "网络映射", "icon": "Connection",
        "identity_attr": "self_ID", "sort_order": 2,
        "attributes": [
            ("self_ID", "编号", "string", CI_OWNER_MANUAL, True),
            ("domain_name", "域名", "string", CI_OWNER_MANUAL, True),
            ("Dst_IP", "公网 IP", "string", CI_OWNER_MANUAL, True),
            ("internet_port", "公网端口", "string", CI_OWNER_MANUAL, True),
            ("vserver_ip", "内网 IP", "string", CI_OWNER_MANUAL, False),
            ("Intranet_port", "内网端口", "string", CI_OWNER_MANUAL, False),
            ("Memo", "备注", "string", CI_OWNER_MANUAL, False),
        ],
    },
    {
        "code": CI_TYPE_PERSON, "name": "人员", "icon": "User",
        "identity_attr": "username", "sort_order": 5,
        "attributes": [
            ("username", "账号", "string", CI_OWNER_MANUAL, True),
            ("real_name", "姓名", "string", CI_OWNER_MANUAL, True),
            ("dept", "部门", "string", CI_OWNER_MANUAL, False),
            ("email", "邮箱", "string", CI_OWNER_MANUAL, False),
            ("employee_status", "在职状态", "enum", CI_OWNER_MANUAL, True),
        ],
    },
    {
        "code": CI_TYPE_DEPARTMENT, "name": "部门", "icon": "OfficeBuilding",
        "identity_attr": "bu_name", "sort_order": 6,
        "attributes": [
            ("bu_name", "部门名称", "string", CI_OWNER_MANUAL, True),
            ("bu_owner", "负责人", "string", CI_OWNER_MANUAL, False),
            ("bu_owner_email", "负责人邮箱", "string", CI_OWNER_MANUAL, False),
            ("parent_dept", "上级部门", "string", CI_OWNER_MANUAL, False),
        ],
    },
    {
        "code": CI_TYPE_DOMAIN, "name": "域名", "icon": "Link",
        "identity_attr": "D_name", "sort_order": 7,
        "attributes": [
            ("D_name", "域名", "string", CI_OWNER_MANUAL, True),
            ("Dst_IP", "解析 IP", "string", CI_OWNER_MANUAL, False),
            ("status", "状态", "enum", CI_OWNER_MANUAL, True),
            ("remark", "备注", "string", CI_OWNER_MANUAL, False),
        ],
    },
]

# 登记字段规格：必填与枚举选项（启动播种时幂等生效）
# required 仅对人工维护（manual/both）的属性生效；discovered 属性由同步负责，不在此强制。
FIELD_SPECS: dict[str, dict[str, dict[str, Any]]] = {
    CI_TYPE_SERVER: {
        "hostname": {"required": True},
        "primary_ip": {"required": True},
        "zabbix_available": {"enum_options": ["可用", "不可用", "未知"]},
    },
    CI_TYPE_DATABASE: {
        "instance_name": {"required": True},
        "db_type": {"required": True, "enum_options": [
            "Oracle", "MySQL", "MSSQL", "PostgreSQL", "Redis", "MongoDB", "其他"]},
        "primary_ip": {"required": True},
        "sla_level": {"enum_options": ["核心", "重要", "一般"]},
    },
    CI_TYPE_APP: {
        "app_code": {"required": True},
        "app_name": {"required": True},
        "owner": {"required": True},
        "sla_level": {"enum_options": ["核心", "重要", "一般"]},
    },
    CI_TYPE_PERSON: {
        "username": {"required": True},
        "real_name": {"required": True},
        "employee_status": {"enum_options": ["在职", "离职"]},
    },
    CI_TYPE_DEPARTMENT: {
        "bu_name": {"required": True},
    },
    CI_TYPE_PORT_MAPPING: {
        "Dst_IP": {"required": True},
        "internet_port": {"required": True},
    },
    CI_TYPE_DOMAIN: {
        "D_name": {"required": True},
        "status": {"enum_options": ["在线", "离线", "待解析"]},
    },
}

# 每类允许的自定义属性上限，防止范围失控
MAX_CUSTOM_ATTRS_PER_TYPE = 10


def _builtin_attr_names(type_code: str) -> list[str]:
    """内置属性的字段名集合（不计入自定义属性上限）。"""
    for spec in BUILTIN_TYPES:
        if spec["code"] == type_code:
            return [a[0] for a in spec["attributes"]]
    return []


# ---------- 序列化 ----------


def _type_row(t: CIType, instance_count: int = 0) -> dict[str, Any]:
    return {
        "id": t.id,
        "code": t.code,
        "name": t.name,
        "icon": t.icon,
        "identity_attr": t.identity_attr,
        "is_builtin": bool(t.is_builtin),
        "enabled": bool(t.enabled),
        "sort_order": t.sort_order,
        "remark": t.remark,
        "instance_count": instance_count,
    }


def _attr_row(a: CIAttribute) -> dict[str, Any]:
    return {
        "id": a.id,
        "type_id": a.type_id,
        "name": a.name,
        "alias": a.alias,
        "data_type": a.data_type,
        "owner": a.owner,
        "required": bool(a.required),
        "unique_flag": bool(a.unique_flag),
        "enum_options": a.enum_options or [],
        "searchable": bool(a.searchable),
        "show_in_list": bool(a.show_in_list),
        "sort_order": a.sort_order,
    }


def _instance_row(
    ci: CIInstance,
    type_code: str = "",
    type_name: str = "",
    labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "id": ci.id,
        "type_id": ci.type_id,
        "type_code": type_code,
        "type_name": type_name,
        "name": ci.name,
        "identity_key": ci.identity_key,
        "status": ci.status,
        "source": ci.source,
        "attributes": ci.attributes or {},
        "attr_labels": labels or {},
        "tags": ci.tags or [],
        "business_system": ci.business_system or "",
        "owner": ci.owner or "",
        "environment": ci.environment or "",
        "last_synced_at": to_iso(ci.last_synced_at),
        "sync_source": ci.sync_source or "",
        "is_deleted": bool(ci.is_deleted),
        "created_at": to_iso(ci.created_at),
        "updated_at": to_iso(ci.updated_at),
    }


def _relation_row(r: CIRelation, nodes: dict[int, dict[str, Any]]) -> dict[str, Any]:
    src = nodes.get(r.src_id, {})
    dst = nodes.get(r.dst_id, {})
    return {
        "id": r.id,
        "src_id": r.src_id,
        "dst_id": r.dst_id,
        "relation_type": r.relation_type,
        "confidence": r.confidence,
        "source": r.source,
        "remark": r.remark,
        "src_name": src.get("name", ""),
        "src_type": src.get("type_code", ""),
        "dst_name": dst.get("name", ""),
        "dst_type": dst.get("type_code", ""),
        "created_at": to_iso(r.created_at),
    }


def _log_row(l: CIChangeLog) -> dict[str, Any]:
    return {
        "id": l.id,
        "ci_id": l.ci_id,
        "ci_name": l.ci_name,
        "ci_type": l.ci_type,
        "action": l.action,
        "field": l.field,
        "old_value": l.old_value,
        "new_value": l.new_value,
        "operator": l.operator,
        "detail": l.detail,
        "created_at": to_iso(l.created_at),
    }


def _match_score(ci: CIInstance, attrs: dict[str, Any],
                 ip: str, hostname: str) -> tuple[int, str]:
    """给反查结果打分：分数越高匹配越精确。"""
    identity = (ci.identity_key or "").strip().lower()
    name = (ci.name or "").strip().lower()
    attr_ips = {
        str(v).strip().lower()
        for k, v in attrs.items()
        if isinstance(v, str) and k.endswith(("ip", "addr", "address"))
    }
    attr_hostnames = {
        str(v).strip().lower()
        for k, v in attrs.items()
        if isinstance(v, str) and ("hostname" in k or "host" in k)
    }
    if ip:
        if ip.lower() in attr_ips:
            return 100, "ip"
        if ip.lower() == identity:
            return 95, "ip"
        if ip.lower() in identity or ip.lower() in name:
            return 60, "ip-fuzzy"
    if hostname:
        if hostname == identity:
            return 90, "identity"
        if hostname == name:
            return 80, "name"
        if hostname in attr_hostnames:
            return 85, "hostname"
        if hostname in identity or hostname in name:
            return 55, "fuzzy"
    return 0, ""


# ---------- 类型与属性 ----------


# 已下线的内置类型：默认不再播种（仅历史数据/同步兼容时按需启用）
RETIRED_TYPE_CODES = {"vm", "middleware", "network_device"}


async def ensure_builtin_types(db: AsyncSession, include_retired: bool = False) -> None:
    """幂等播种内置类型与默认属性（启动时调用）。

    include_retired=True 时同时播种已下线类型，仅供测试与历史兼容使用。
    """
    existing = (await db.execute(select(CIType))).scalars().all()
    by_code = {t.code: t for t in existing}
    created = False
    for spec in BUILTIN_TYPES:
        if spec["code"] in RETIRED_TYPE_CODES and not include_retired:
            continue
        t = by_code.get(spec["code"])
        if t is None:
            t = CIType(
                code=spec["code"], name=spec["name"], icon=spec["icon"],
                identity_attr=spec["identity_attr"], is_builtin=True,
                enabled=True, sort_order=spec["sort_order"],
            )
            db.add(t)
            await db.flush()
            by_code[spec["code"]] = t
            created = True
        elif not t.is_builtin:
            # 历史上由导入脚本创建的类型，统一收敛为内置类型
            t.is_builtin = True
            created = True
        attrs = (await db.execute(
            select(CIAttribute).where(CIAttribute.type_id == t.id)
        )).scalars().all()
        have = {a.name for a in attrs}
        order = max((a.sort_order for a in attrs), default=0)
        for name, alias, dtype, owner, in_list in spec["attributes"]:
            if name in have:
                continue
            order += 1
            db.add(CIAttribute(
                type_id=t.id, name=name, alias=alias, data_type=dtype,
                owner=owner, show_in_list=in_list, sort_order=order,
            ))
            created = True
    # 新增的属性需先落库，后续规格应用才能读到（session 关闭了 autoflush）
    await db.flush()
    # 应用登记字段规格（必填 / 枚举选项）
    for code, rules in FIELD_SPECS.items():
        t = by_code.get(code)
        if t is None:
            continue
        attrs = (await db.execute(
            select(CIAttribute).where(CIAttribute.type_id == t.id)
        )).scalars().all()
        by_name = {a.name: a for a in attrs}
        for name, rule in rules.items():
            attr = by_name.get(name)
            if attr is None:
                continue
            if "required" in rule and bool(attr.required) != bool(rule["required"]):
                attr.required = bool(rule["required"])
                created = True
            if "enum_options" in rule and list(attr.enum_options or []) != list(rule["enum_options"]):
                attr.enum_options = list(rule["enum_options"])
                created = True
    if created:
        await db.commit()


async def list_types(db: AsyncSession, only_enabled: bool = False) -> list[dict[str, Any]]:
    types = (await db.execute(
        select(CIType).order_by(CIType.sort_order, CIType.id)
    )).scalars().all()
    counts = dict((await db.execute(
        select(CIInstance.type_id, func.count(CIInstance.id))
        .where(CIInstance.is_deleted.is_(False))
        .group_by(CIInstance.type_id)
    )).all())
    rows = []
    for t in types:
        if only_enabled and not t.enabled:
            continue
        rows.append(_type_row(t, counts.get(t.id, 0)))
    return rows


async def get_type_by_code(db: AsyncSession, code: str) -> CIType | None:
    return (await db.execute(
        select(CIType).where(CIType.code == code)
    )).scalar_one_or_none()


async def get_type(db: AsyncSession, type_id: int) -> CIType:
    t = await db.get(CIType, type_id)
    if t is None:
        raise BizError(f"CI 类型 {type_id} 不存在", code="not_found", http_status=404)
    return t


async def create_type(db: AsyncSession, payload: dict[str, Any],
                      operator: str = "system") -> dict[str, Any]:
    code = (payload.get("code") or "").strip()
    if not code:
        raise BizError("类型编码不能为空", code="invalid_param")
    if await get_type_by_code(db, code) is not None:
        raise BizError(f"类型编码 {code} 已存在", code="duplicate", http_status=409)
    t = CIType(
        code=code,
        name=(payload.get("name") or code).strip(),
        icon=(payload.get("icon") or "Box").strip(),
        identity_attr=(payload.get("identity_attr") or "name").strip(),
        is_builtin=False,
        enabled=bool(payload.get("enabled", True)),
        sort_order=int(payload.get("sort_order") or 99),
        remark=(payload.get("remark") or "").strip(),
    )
    db.add(t)
    await db.flush()
    await db.commit()
    return _type_row(t)


async def update_type(db: AsyncSession, type_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    t = await get_type(db, type_id)
    if "name" in payload and payload["name"] is not None:
        t.name = str(payload["name"]).strip()
    if "icon" in payload and payload["icon"] is not None:
        t.icon = str(payload["icon"]).strip()
    if "identity_attr" in payload and payload["identity_attr"] is not None:
        t.identity_attr = str(payload["identity_attr"]).strip()
    if "enabled" in payload and payload["enabled"] is not None:
        t.enabled = bool(payload["enabled"])
    if "sort_order" in payload and payload["sort_order"] is not None:
        t.sort_order = int(payload["sort_order"])
    if "remark" in payload and payload["remark"] is not None:
        t.remark = str(payload["remark"]).strip()
    await db.commit()
    return _type_row(t)


async def delete_type(db: AsyncSession, type_id: int) -> None:
    t = await get_type(db, type_id)
    if t.is_builtin:
        raise BizError("内置类型不可删除", code="builtin_protected")
    count = (await db.execute(
        select(func.count(CIInstance.id)).where(CIInstance.type_id == type_id)
    )).scalar_one()
    if count:
        raise BizError(f"该类型下仍有 {count} 个实例，无法删除", code="has_instances")
    await db.execute(delete(CIAttribute).where(CIAttribute.type_id == type_id))
    await db.delete(t)
    await db.commit()


async def list_attributes(db: AsyncSession, type_id: int) -> list[dict[str, Any]]:
    rows = (await db.execute(
        select(CIAttribute)
        .where(CIAttribute.type_id == type_id)
        .order_by(CIAttribute.sort_order, CIAttribute.id)
    )).scalars().all()
    return [_attr_row(a) for a in rows]


async def get_attribute_map(db: AsyncSession, type_id: int) -> dict[str, dict[str, Any]]:
    rows = (await db.execute(
        select(CIAttribute).where(CIAttribute.type_id == type_id)
    )).scalars().all()
    return {a.name: _attr_row(a) for a in rows}


async def create_attribute(db: AsyncSession, type_id: int,
                           payload: dict[str, Any]) -> dict[str, Any]:
    t = await get_type(db, type_id)
    name = (payload.get("name") or "").strip()
    if not name:
        raise BizError("字段名不能为空", code="invalid_param")
    exists = (await db.execute(
        select(CIAttribute.id).where(
            CIAttribute.type_id == type_id, CIAttribute.name == name)
    )).scalar_one_or_none()
    if exists:
        raise BizError(f"字段 {name} 已存在", code="duplicate", http_status=409)
    custom_count = (await db.execute(
        select(func.count(CIAttribute.id)).where(
            CIAttribute.type_id == type_id,
            CIAttribute.owner == CI_OWNER_MANUAL,
            CIAttribute.name.notin_(_builtin_attr_names(t.code)),
        )
    )).scalar_one()
    if custom_count >= MAX_CUSTOM_ATTRS_PER_TYPE:
        raise BizError(
            f"每个类型最多允许 {MAX_CUSTOM_ATTRS_PER_TYPE} 个人工属性", code="too_many_attrs")
    order = max((a.sort_order for a in (await db.execute(
        select(CIAttribute).where(CIAttribute.type_id == type_id)
    )).scalars().all()), default=0)
    attr = CIAttribute(
        type_id=type_id,
        name=name,
        alias=(payload.get("alias") or name).strip(),
        data_type=(payload.get("data_type") or "string").strip(),
        owner=(payload.get("owner") or CI_OWNER_MANUAL).strip(),
        required=bool(payload.get("required", False)),
        unique_flag=bool(payload.get("unique_flag", False)),
        enum_options=payload.get("enum_options") or [],
        searchable=bool(payload.get("searchable", False)),
        show_in_list=bool(payload.get("show_in_list", False)),
        sort_order=order + 1,
    )
    db.add(attr)
    await db.commit()
    return _attr_row(attr)


async def update_attribute(db: AsyncSession, attr_id: int,
                           payload: dict[str, Any]) -> dict[str, Any]:
    attr = await db.get(CIAttribute, attr_id)
    if attr is None:
        raise BizError(f"属性 {attr_id} 不存在", code="not_found", http_status=404)
    for field in ("alias", "data_type", "owner"):
        if payload.get(field) is not None:
            setattr(attr, field, str(payload[field]).strip())
    for field in ("required", "unique_flag", "searchable", "show_in_list"):
        if payload.get(field) is not None:
            setattr(attr, field, bool(payload[field]))
    if payload.get("enum_options") is not None:
        attr.enum_options = payload["enum_options"]
    if payload.get("sort_order") is not None:
        attr.sort_order = int(payload["sort_order"])
    await db.commit()
    return _attr_row(attr)


async def delete_attribute(db: AsyncSession, attr_id: int) -> None:
    attr = await db.get(CIAttribute, attr_id)
    if attr is None:
        raise BizError(f"属性 {attr_id} 不存在", code="not_found", http_status=404)
    await db.delete(attr)
    await db.commit()


# ---------- CI 实例 ----------


async def _labels_for(db: AsyncSession, type_id: int) -> dict[str, str]:
    rows = (await db.execute(
        select(CIAttribute).where(CIAttribute.type_id == type_id)
    )).scalars().all()
    return {a.name: (a.alias or a.name) for a in rows}


async def _validate_required(db: AsyncSession, type_id: int, attrs: dict[str, Any],
                             touched: set[str] | None = None) -> None:
    """校验人工维护的必填属性（发现字段由同步负责，不在此强制）。

    touched 非空时只校验本次提交涉及的字段，避免存量缺失数据被整体锁死。
    """
    defs = await get_attribute_map(db, type_id)
    missing = [
        (d["alias"] or name) for name, d in defs.items()
        if d.get("required") and d.get("owner") != CI_OWNER_DISCOVERED
        and (touched is None or name in touched)
        and str(attrs.get(name) if attrs.get(name) is not None else "").strip() == ""
    ]
    if missing:
        raise BizError(f"必填字段未填写：{'、'.join(missing[:8])}", code="invalid_param")


async def _type_maps(db: AsyncSession) -> tuple[dict[int, CIType], dict[int, str]]:
    types = (await db.execute(select(CIType))).scalars().all()
    return ({t.id: t for t in types}, {t.id: t.code for t in types})


async def list_instances(
    db: AsyncSession,
    type_code: str = "",
    keyword: str = "",
    status: str = "",
    owner: str = "",
    business_system: str = "",
    environment: str = "",
    tag: str = "",
    cidr: str = "",
    include_deleted: bool = False,
    sort_by: str = "",
    sort_order: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    type_map, code_map = await _type_maps(db)
    stmt = select(CIInstance)
    count_stmt = select(func.count(CIInstance.id))
    conds = []
    if not include_deleted:
        conds.append(CIInstance.is_deleted.is_(False))
    if type_code:
        tids = [tid for tid, t in type_map.items() if t.code == type_code]
        if not tids:
            return {"total": 0, "page": page, "page_size": page_size, "items": []}
        conds.append(CIInstance.type_id.in_(tids))
    if status:
        conds.append(CIInstance.status == status)
    if owner:
        conds.append(CIInstance.owner == owner)
    if business_system:
        conds.append(CIInstance.business_system == business_system)
    if environment:
        conds.append(CIInstance.environment == environment)
    if keyword:
        like = f"%{keyword}%"
        conds.append(or_(
            CIInstance.name.like(like),
            CIInstance.identity_key.like(like),
            CIInstance.business_system.like(like),
            CIInstance.owner.like(like),
            func.cast(CIInstance.attributes, String).like(like),
        ))
    if tag:
        conds.append(func.cast(CIInstance.tags, String).like(f"%{tag}%"))
    if cidr:
        net = _parse_cidr(cidr)
        matched = await _ids_in_net(db, net)
        if not matched:
            return {"total": 0, "page": page, "page_size": page_size, "items": []}
        conds.append(CIInstance.id.in_(matched))
    if conds:
        stmt = stmt.where(*conds)
        count_stmt = count_stmt.where(*conds)
    total = (await db.execute(count_stmt)).scalar_one()
    order_col = _sort_column(sort_by)
    if order_col is not None:
        order_clause = order_col.desc() if sort_order == "desc" else order_col.asc()
        stmt = stmt.order_by(order_clause, CIInstance.id.desc())
    else:
        stmt = stmt.order_by(CIInstance.updated_at.desc(), CIInstance.id.desc())
    rows = (await db.execute(
        stmt.offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()
    items = []
    label_cache: dict[int, dict[str, str]] = {}
    for ci in rows:
        if ci.type_id not in label_cache:
            label_cache[ci.type_id] = await _labels_for(db, ci.type_id)
        t = type_map.get(ci.type_id)
        items.append(_instance_row(
            ci, t.code if t else "", t.name if t else "", label_cache[ci.type_id]))
    # 服务器/虚拟机补充防火墙开放端口（按内网 IP 关联公网端口映射）
    if any(it["type_code"] in (CI_TYPE_SERVER, CI_TYPE_VM) for it in items):
        ports = await _port_map_by_private_ip(db)
        for it in items:
            if it["type_code"] == CI_TYPE_SERVER:
                ip = str((it.get("attributes") or {}).get("primary_ip") or "").strip()
                it["open_ports"] = ports.get(ip, [])
            elif it["type_code"] == CI_TYPE_VM:
                ip = str((it.get("attributes") or {}).get("guest_ip") or "").strip()
                it["open_ports"] = ports.get(ip, [])
    return {"total": total, "page": page, "page_size": page_size, "items": items}


_SORT_COLUMNS = {
    "name": CIInstance.name,
    "status": CIInstance.status,
    "owner": CIInstance.owner,
    "business_system": CIInstance.business_system,
    "environment": CIInstance.environment,
    "source": CIInstance.source,
    "updated_at": CIInstance.updated_at,
}


def _sort_column(sort_by: str):
    """把前端列键转换为排序表达式；属性列用 attr:<name>。"""
    sort_by = (sort_by or "").strip()
    if not sort_by:
        return None
    if sort_by.startswith("attr:"):
        name = sort_by[5:]
        if not name:
            return None
        if settings.database_url.startswith("postgres"):
            return func.json_extract_path_text(CIInstance.attributes, name)
        return func.json_extract(CIInstance.attributes, f"$.{name}")
    return _SORT_COLUMNS.get(sort_by)


async def _port_map_by_private_ip(db: AsyncSession) -> dict[str, list[dict[str, Any]]]:
    """公网端口映射按内网 IP 归组，供虚拟机展示开放端口。"""
    t = await get_type_by_code(db, "port_mapping")
    if t is None:
        return {}
    rows = (await db.execute(select(CIInstance).where(
        CIInstance.type_id == t.id, CIInstance.is_deleted.is_(False)))).scalars().all()
    out: dict[str, list[dict[str, Any]]] = {}
    for ci in rows:
        attrs = ci.attributes or {}
        ip = str(attrs.get("vserver_ip") or "").strip()
        if not ip:
            continue
        out.setdefault(ip, []).append({
            "id": ci.id,
            "name": ci.name,
            "public_ip": attrs.get("Dst_IP") or "",
            "public_port": attrs.get("internet_port") or "",
            "private_ip": attrs.get("vserver_ip") or "",
            "private_port": attrs.get("Intranet_port") or "",
            "remark": attrs.get("Memo") or "",
        })
    return out


async def _ids_in_net(db: AsyncSession, net: ipaddress.IPv4Network) -> list[int]:
    """返回主 IP 落在给定网段内的 CI 标识。"""
    rows = (await db.execute(
        select(CIInstance.id, CIInstance.attributes)
        .where(CIInstance.is_deleted.is_(False))
    )).all()
    out: list[int] = []
    for ci_id, attrs in rows:
        for ip in _extract_ips(attrs or {}):
            if ipaddress.ip_address(ip) in net:
                out.append(ci_id)
                break
    return out


def _parse_cidr(cidr: str) -> ipaddress.IPv4Network:
    try:
        net = ipaddress.ip_network((cidr or "").strip(), strict=False)
    except ValueError as exc:
        raise BizError(f"无效的 CIDR：{cidr}", code="bad_request") from exc
    if net.version != 4:
        raise BizError("仅支持 IPv4 网段", code="bad_request")
    return net


async def get_instance(db: AsyncSession, ci_id: int) -> CIInstance:
    ci = await db.get(CIInstance, ci_id)
    if ci is None or ci.is_deleted:
        raise BizError(f"资产 {ci_id} 不存在", code="not_found", http_status=404)
    return ci


async def get_instance_detail(db: AsyncSession, ci_id: int) -> dict[str, Any]:
    ci = await get_instance(db, ci_id)
    type_map, _ = await _type_maps(db)
    t = type_map.get(ci.type_id)
    labels = await _labels_for(db, ci.type_id)
    relations = await list_relations(db, ci_id)
    logs = (await db.execute(
        select(CIChangeLog).where(CIChangeLog.ci_id == ci_id)
        .order_by(CIChangeLog.created_at.desc(), CIChangeLog.id.desc()).limit(20)
    )).scalars().all()
    row = _instance_row(ci, t.code if t else "", t.name if t else "", labels)
    row["relations"] = relations
    row["changes"] = [_log_row(l) for l in logs]
    if t is not None and t.code in (CI_TYPE_SERVER, CI_TYPE_VM):
        field = "primary_ip" if t.code == CI_TYPE_SERVER else "guest_ip"
        ip = str((ci.attributes or {}).get(field) or "").strip()
        ports = await _port_map_by_private_ip(db) if ip else {}
        row["open_ports"] = ports.get(ip, [])
    return row


async def _write_log(db: AsyncSession, ci: CIInstance, type_code: str,
                     action: str, operator: str, field: str = "",
                     old_value: Any = "", new_value: Any = "",
                     detail: str = "") -> None:
    db.add(CIChangeLog(
        ci_id=ci.id, ci_name=ci.name, ci_type=type_code, action=action,
        field=field,
        old_value="" if old_value is None else str(old_value),
        new_value="" if new_value is None else str(new_value),
        operator=operator, detail=detail,
    ))


async def _commit(db: AsyncSession, *objs: CIInstance | None) -> None:
    """提交并刷新对象。

    created_at / updated_at 由服务端默认值生成，提交后属性被标记为过期，
    异步场景下直接读取会触发懒加载而报 MissingGreenlet，故提交后统一 refresh。
    """
    await db.commit()
    for obj in objs:
        if obj is not None:
            await db.refresh(obj)


async def create_instance(db: AsyncSession, payload: dict[str, Any],
                          operator: str = "system") -> dict[str, Any]:
    type_code = (payload.get("type_code") or "").strip()
    t = await get_type_by_code(db, type_code)
    if t is None:
        raise BizError(f"CI 类型 {type_code} 不存在", code="not_found", http_status=404)
    name = (payload.get("name") or "").strip()
    attrs = payload.get("attributes") or {}
    identity_key = (payload.get("identity_key") or "").strip()
    if not identity_key:
        identity_key = str(attrs.get(t.identity_attr) or name).strip()
    if not identity_key:
        raise BizError("缺少身份标识（identity_key）", code="invalid_param")
    await _validate_required(db, t.id, attrs)
    dup = (await db.execute(
        select(CIInstance.id).where(
            CIInstance.type_id == t.id, CIInstance.identity_key == identity_key)
    )).scalar_one_or_none()
    if dup:
        raise BizError(f"同类型下身份标识 {identity_key} 已存在",
                       code="duplicate", http_status=409)
    ci = CIInstance(
        type_id=t.id,
        name=name or identity_key,
        identity_key=identity_key,
        status=(payload.get("status") or CI_STATUS_IN_USE),
        source=(payload.get("source") or "manual"),
        attributes=attrs,
        tags=payload.get("tags") or [],
        business_system=(payload.get("business_system") or "").strip(),
        owner=(payload.get("owner") or "").strip(),
        environment=(payload.get("environment") or "").strip(),
    )
    db.add(ci)
    await db.flush()
    await _write_log(db, ci, t.code, CI_ACTION_CREATE, operator,
                     detail=f"新建 {t.name}：{ci.name}")
    await _commit(db, ci)
    labels = await _labels_for(db, t.id)
    return _instance_row(ci, t.code, t.name, labels)


async def update_instance(db: AsyncSession, ci_id: int, payload: dict[str, Any],
                          operator: str = "system") -> dict[str, Any]:
    ci = await get_instance(db, ci_id)
    type_map, _ = await _type_maps(db)
    t = type_map.get(ci.type_id)
    type_code = t.code if t else ""
    attr_defs = await get_attribute_map(db, ci.type_id)
    changed = False

    if payload.get("name") is not None:
        new_name = str(payload["name"]).strip()
        if new_name and new_name != ci.name:
            await _write_log(db, ci, type_code, CI_ACTION_UPDATE, operator,
                             "name", ci.name, new_name)
            ci.name = new_name
            changed = True
    for field in ("business_system", "owner", "environment"):
        if payload.get(field) is not None:
            new_val = str(payload[field]).strip()
            if new_val != (getattr(ci, field) or ""):
                await _write_log(db, ci, type_code, CI_ACTION_UPDATE, operator,
                                 field, getattr(ci, field) or "", new_val)
                setattr(ci, field, new_val)
                changed = True
    if payload.get("status") is not None:
        new_status = str(payload["status"]).strip()
        if new_status != ci.status:
            await _write_log(db, ci, type_code, CI_ACTION_UPDATE, operator,
                             "status", ci.status, new_status)
            ci.status = new_status
            changed = True
    if payload.get("tags") is not None:
        ci.tags = payload["tags"]
        changed = True
    if payload.get("attributes") is not None:
        new_attrs = dict(ci.attributes or {})
        touched: set[str] = set()
        for key, val in (payload["attributes"] or {}).items():
            defn = attr_defs.get(key)
            if defn and defn["owner"] == CI_OWNER_DISCOVERED:
                # 发现字段只能由同步写入，人工编辑跳过
                continue
            touched.add(key)
            old = new_attrs.get(key)
            if old != val:
                await _write_log(db, ci, type_code, CI_ACTION_UPDATE, operator,
                                 key, old if old is not None else "", val)
                new_attrs[key] = val
            elif key not in new_attrs:
                new_attrs[key] = val
        # 只校验本次提交涉及的字段：存量数据缺失的必填项不阻塞其它字段的修改
        await _validate_required(db, ci.type_id, new_attrs, touched)
        ci.attributes = new_attrs
        changed = True
    if changed:
        await _commit(db, ci)
    labels = await _labels_for(db, ci.type_id)
    return _instance_row(ci, type_code, t.name if t else "", labels)


async def delete_instance(db: AsyncSession, ci_id: int, operator: str = "system") -> None:
    ci = await get_instance(db, ci_id)
    type_map, _ = await _type_maps(db)
    t = type_map.get(ci.type_id)
    await _write_log(db, ci, t.code if t else "", CI_ACTION_DELETE, operator,
                     detail=f"删除资产 {ci.name}")
    ci.is_deleted = True
    await _commit(db, ci)


async def restore_instance(db: AsyncSession, ci_id: int, operator: str = "system") -> dict[str, Any]:
    ci = await db.get(CIInstance, ci_id)
    if ci is None:
        raise BizError(f"资产 {ci_id} 不存在", code="not_found", http_status=404)
    type_map, _ = await _type_maps(db)
    t = type_map.get(ci.type_id)
    ci.is_deleted = False
    await _write_log(db, ci, t.code if t else "", CI_ACTION_RESTORE, operator,
                     detail=f"恢复资产 {ci.name}")
    await _commit(db, ci)
    labels = await _labels_for(db, ci.type_id)
    return _instance_row(ci, t.code if t else "", t.name if t else "", labels)


async def bulk_update(db: AsyncSession, ci_ids: list[int], payload: dict[str, Any],
                      operator: str = "system") -> dict[str, Any]:
    updated = 0
    for ci_id in ci_ids:
        try:
            await update_instance(db, ci_id, payload, operator)
            updated += 1
        except BizError:
            continue
    return {"ok": True, "updated": updated}


# 文件导入：中文表头 ↔ 状态/环境值映射
IMPORT_STATUS_MAP = {
    "在用": "in_use", "in_use": "in_use", "使用中": "in_use",
    "闲置": "idle", "idle": "idle",
    "维护中": "maintenance", "维护": "maintenance", "maintenance": "maintenance",
    "失联": "missing", "missing": "missing",
    "已退役": "retired", "退役": "retired", "停用": "retired", "retired": "retired",
}
IMPORT_ENV_MAP = {
    "运行环境": "prod", "生产": "prod", "prod": "prod",
    "办公环境": "office", "办公": "office", "office": "office",
    "预发": "staging", "staging": "staging",
    "测试": "dev", "开发": "dev", "dev": "dev",
}
IMPORT_SPECIALS = {
    "类型": "type_name",
    "名称": "name", "name": "name",
    "身份标识": "identity_key", "identity_key": "identity_key",
    "状态": "status", "status": "status",
    "环境": "environment", "environment": "environment",
    "责任人": "owner", "owner": "owner",
    "业务系统": "business_system", "business_system": "business_system",
    "标签": "tags", "tags": "tags",
}


def _coerce_cell(value: Any, data_type: str) -> Any:
    if value is None:
        return ""
    if data_type == "number":
        try:
            num = float(str(value).strip())
            return int(num) if num.is_integer() else num
        except (TypeError, ValueError):
            return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value).strip()


def _split_tags(text: str) -> list[str]:
    """拆分标签：兼容导出用的「、」以及常见的「,」「，」分隔。"""
    normalized = text.replace("、", ",").replace("，", ",")
    return [x.strip() for x in normalized.split(",") if x.strip()]


async def import_instances(db: AsyncSession, type_code: str, rows: list[dict[str, Any]],
                           operator: str = "import") -> dict[str, Any]:
    """从 CSV/Excel 行列表批量导入资产（按 identity_key 幂等回填）。

    rows 中带「类型」列时按类型分流（导出全部类型后回填的场景），
    否则全部按 type_code 处理。
    """
    t = await get_type_by_code(db, type_code)
    if t is None:
        raise BizError(f"CI 类型 {type_code} 不存在", code="not_found", http_status=404)

    # 按「类型」列分流：先扫描一遍，确定每行归属的类型
    type_rows = await list_types(db)
    by_name = {row["name"]: row["code"] for row in type_rows}
    grouped: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for index, raw in enumerate(rows, start=2):
        row = {(str(k).strip() if k is not None else ""): v for k, v in raw.items()}
        target = t.code
        label = str(row.get("类型") or "").strip()
        if label:
            target = by_name.get(label, target)
        grouped.setdefault(target, []).append((index, row))

    created = updated = skipped = 0
    errors: list[str] = []
    for target_code, items in grouped.items():
        target = await get_type_by_code(db, target_code)
        if target is None:
            skipped += len(items)
            errors.append(f"资产类型 {target_code} 不存在，已跳过 {len(items)} 行")
            continue
        result = await _import_one_type(db, target, items, operator)
        created += result["created"]
        updated += result["updated"]
        skipped += result["skipped"]
        errors.extend(result["errors"])
    return {"type_code": type_code, "created": created, "updated": updated,
            "skipped": skipped, "errors": errors[:50]}


async def _import_one_type(db: AsyncSession, t: CIType,
                            items: list[tuple[int, dict[str, Any]]],
                            operator: str) -> dict[str, Any]:
    """导入单一类型的行。"""
    attr_defs = await get_attribute_map(db, t.id)
    label_map: dict[str, str] = {}
    for name, defn in attr_defs.items():
        label_map[name] = name
        label_map[f"{t.name}-{name}"] = name
        if defn.get("alias"):
            label_map[defn["alias"]] = name
            # 导出时与基础列重名的属性会加「类型名-」前缀，这里兼容回填
            label_map[f"{t.name}-{defn['alias']}"] = name

    existing_rows = (await db.execute(
        select(CIInstance).where(CIInstance.type_id == t.id)
    )).scalars().all()
    by_identity = {ci.identity_key: ci for ci in existing_rows}

    created = updated = skipped = 0
    errors: list[str] = []
    for index, row in items:
        special = {}
        attrs: dict[str, Any] = {}
        for label, value in row.items():
            if not label or label == "类型":
                continue
            if label in IMPORT_SPECIALS:
                special[IMPORT_SPECIALS[label]] = value
                continue
            key = label_map.get(label)
            if key:
                val = _coerce_cell(value, attr_defs[key]["data_type"])
                if val != "":
                    attrs[key] = val
        name = str(special.get("name") or attrs.get(t.identity_attr) or "").strip()
        identity = str(special.get("identity_key") or attrs.get(t.identity_attr) or name).strip()
        if not identity:
            skipped += 1
            errors.append(f"第 {index} 行缺少身份标识（{t.identity_attr} 或名称）")
            continue
        status = IMPORT_STATUS_MAP.get(str(special.get("status") or "").strip(), "")
        env = IMPORT_ENV_MAP.get(str(special.get("environment") or "").strip(), "")
        owner = str(special.get("owner") or "").strip()
        biz = str(special.get("business_system") or "").strip()
        tags_raw = str(special.get("tags") or "").strip()
        tags = _split_tags(tags_raw)

        ci = by_identity.get(identity)
        if ci is not None:
            merged = dict(ci.attributes or {})
            for key, val in attrs.items():
                defn = attr_defs.get(key)
                if defn and defn["owner"] == CI_OWNER_DISCOVERED:
                    # 发现字段只能由同步写入，导入不覆盖
                    continue
                merged[key] = val
            ci.attributes = merged
            if name:
                ci.name = name
            if status:
                ci.status = status
            if env:
                ci.environment = env
            if owner:
                ci.owner = owner
            if biz:
                ci.business_system = biz
            if tags:
                ci.tags = tags
            if ci.is_deleted:
                ci.is_deleted = False
            # 保留原来源，仅记录同步来源为文件，避免来源统计失真
            ci.sync_source = "file"
            await _write_log(db, ci, t.code, CI_ACTION_IMPORT, operator,
                             detail=f"文件导入更新：{ci.name}")
            updated += 1
        else:
            missing = [
                (attr_defs[key]["alias"] or key) for key, name_def in attr_defs.items()
                if name_def.get("required") and name_def.get("owner") != CI_OWNER_DISCOVERED
                and str(attrs.get(key) or "").strip() == ""
            ]
            if missing:
                skipped += 1
                errors.append(f"第 {index} 行必填字段未填写：{'、'.join(missing[:8])}")
                continue
            ci = CIInstance(
                type_id=t.id,
                name=name or identity,
                identity_key=identity,
                status=status or CI_STATUS_IN_USE,
                source=CI_SOURCE_IMPORT,
                sync_source="file",
                attributes=attrs,
                tags=tags,
                business_system=biz,
                owner=owner,
                environment=env,
            )
            db.add(ci)
            await db.flush()
            await _write_log(db, ci, t.code, CI_ACTION_IMPORT, operator,
                             detail=f"文件导入新建：{ci.name}")
            by_identity[identity] = ci
            created += 1
    await db.commit()
    return {"created": created, "updated": updated,
            "skipped": skipped, "errors": errors[:50]}


async def lookup_by_ip(db: AsyncSession, ip: str) -> list[dict[str, Any]]:
    """按 IP 反查 CI（供告警详情联动）。"""
    return await lookup_assets(db, ip=ip)


async def lookup_assets(db: AsyncSession, ip: str = "", hostname: str = "",
                        keyword: str = "") -> list[dict[str, Any]]:
    """按 IP / 主机名反查 CI，命中项带匹配方式与匹配度。

    匹配优先级：IP 精确 > 身份标识 > 名称 > 主机名属性 > 模糊包含。
    """
    ip = (ip or "").strip()
    hostname = (hostname or "").strip().lower()
    keyword = (keyword or "").strip()
    if keyword:
        ip = ip or keyword
        hostname = hostname or keyword.lower()
    if not ip and not hostname:
        return []

    type_map, _ = await _type_maps(db)
    conds = []
    if ip:
        conds.append(CIInstance.identity_key == ip)
        conds.append(func.cast(CIInstance.attributes, String).like(f"%{ip}%"))
    if hostname:
        conds.append(func.lower(CIInstance.identity_key) == hostname)
        conds.append(func.lower(CIInstance.name) == hostname)
        conds.append(func.cast(CIInstance.attributes, String).like(f"%{hostname}%"))
    rows = (await db.execute(
        select(CIInstance).where(CIInstance.is_deleted.is_(False), or_(*conds)).limit(100)
    )).scalars().all()

    scored: list[tuple[int, dict[str, Any]]] = []
    label_cache: dict[int, dict[str, str]] = {}
    for ci in rows:
        attrs = ci.attributes or {}
        score, match_type = _match_score(ci, attrs, ip, hostname)
        if score <= 0:
            continue
        if ci.type_id not in label_cache:
            label_cache[ci.type_id] = await _labels_for(db, ci.type_id)
        t = type_map.get(ci.type_id)
        row = _instance_row(ci, t.code if t else "", t.name if t else "", label_cache[ci.type_id])
        row["match_type"] = match_type
        row["match_score"] = score
        scored.append((score, row))
    scored.sort(key=lambda x: -x[0])
    return [row for _, row in scored[:20]]


# ---------- 关系 ----------


async def _node_map(db: AsyncSession, ids: list[int]) -> dict[int, dict[str, Any]]:
    if not ids:
        return {}
    type_map, _ = await _type_maps(db)
    rows = (await db.execute(
        select(CIInstance).where(CIInstance.id.in_(ids))
    )).scalars().all()
    out = {}
    for ci in rows:
        t = type_map.get(ci.type_id)
        out[ci.id] = {
            "id": ci.id, "name": ci.name,
            "type_code": t.code if t else "", "type_name": t.name if t else "",
            "status": ci.status,
            "attributes": ci.attributes or {},
        }
    return out


async def list_relations(db: AsyncSession, ci_id: int) -> list[dict[str, Any]]:
    rows = (await db.execute(
        select(CIRelation).where(
            or_(CIRelation.src_id == ci_id, CIRelation.dst_id == ci_id))
    )).scalars().all()
    if not rows:
        return []
    nodes = await _node_map(db, [r.src_id for r in rows] + [r.dst_id for r in rows])
    return [_relation_row(r, nodes) for r in rows]


async def create_relation(db: AsyncSession, payload: dict[str, Any],
                          operator: str = "system") -> dict[str, Any]:
    src_id = int(payload.get("src_id") or 0)
    dst_id = int(payload.get("dst_id") or 0)
    rel_type = (payload.get("relation_type") or "").strip()
    if not src_id or not dst_id:
        raise BizError("源与目标资产不能为空", code="invalid_param")
    if src_id == dst_id:
        raise BizError("不能与自身建立关系", code="invalid_param")
    if not rel_type:
        raise BizError("关系类型不能为空", code="invalid_param")
    await get_instance(db, src_id)
    await get_instance(db, dst_id)
    exists = (await db.execute(
        select(CIRelation.id).where(
            CIRelation.src_id == src_id, CIRelation.dst_id == dst_id,
            CIRelation.relation_type == rel_type)
    )).scalar_one_or_none()
    if exists:
        raise BizError("该关系已存在", code="duplicate", http_status=409)
    rel = CIRelation(
        src_id=src_id, dst_id=dst_id, relation_type=rel_type,
        confidence=float(payload.get("confidence") or 1.0),
        source=CI_REL_SOURCE_MANUAL,
        remark=(payload.get("remark") or "").strip(),
    )
    db.add(rel)
    await db.commit()
    nodes = await _node_map(db, [src_id, dst_id])
    return _relation_row(rel, nodes)


async def delete_relation(db: AsyncSession, rel_id: int) -> None:
    rel = await db.get(CIRelation, rel_id)
    if rel is None:
        raise BizError(f"关系 {rel_id} 不存在", code="not_found", http_status=404)
    await db.delete(rel)
    await db.commit()


async def adopt_relation(db: AsyncSession, rel_id: int) -> dict[str, Any]:
    """推断关系转人工确认。"""
    rel = await db.get(CIRelation, rel_id)
    if rel is None:
        raise BizError(f"关系 {rel_id} 不存在", code="not_found", http_status=404)
    rel.source = CI_REL_SOURCE_MANUAL
    rel.confidence = 1.0
    await db.commit()
    nodes = await _node_map(db, [rel.src_id, rel.dst_id])
    return _relation_row(rel, nodes)


async def graph(db: AsyncSession, root_id: int, depth: int = 1,
                max_nodes: int = 200) -> dict[str, Any]:
    """关系图：从根节点展开，最多 depth 层（最大 2），超出上限截断。"""
    depth = max(1, min(2, int(depth or 1)))
    visited: set[int] = {root_id}
    frontier = {root_id}
    edges: dict[int, CIRelation] = {}
    for _ in range(depth):
        if not frontier or len(visited) >= max_nodes:
            break
        rows = (await db.execute(
            select(CIRelation).where(
                or_(CIRelation.src_id.in_(frontier), CIRelation.dst_id.in_(frontier)))
        )).scalars().all()
        next_frontier: set[int] = set()
        for r in rows:
            edges[r.id] = r
            for nid in (r.src_id, r.dst_id):
                if nid not in visited and len(visited) < max_nodes:
                    visited.add(nid)
                    next_frontier.add(nid)
        frontier = next_frontier
    nodes = await _node_map(db, list(visited))
    rel_items = [_relation_row(r, nodes) for r in edges.values()]
    return {
        "nodes": list(nodes.values()),
        "edges": rel_items,
        "truncated": len(visited) >= max_nodes,
    }


# ---------- 与 IPAM 网段的关联 ----------


async def subnet_asset_counts(db: AsyncSession) -> dict[int, int]:
    """统计每个 IPAM 网段内落地的资产数量（按资产主 IP 落在 CIDR 内）。

    网段数据仍以 IPAM 为唯一真相，这里只在查询时做一次归属计算，不复制数据。
    """
    from app.models.ipam import Subnet

    subnets = (await db.execute(select(Subnet))).scalars().all()
    if not subnets:
        return {}
    nets: list[tuple[int, ipaddress.IPv4Network]] = []
    for s in subnets:
        try:
            nets.append((s.id, ipaddress.ip_network(s.cidr, strict=False)))
        except ValueError:
            continue
    if not nets:
        return {}

    rows = (await db.execute(
        select(CIInstance.attributes).where(CIInstance.is_deleted.is_(False))
    )).scalars().all()
    counts: dict[int, int] = {}
    for attrs in rows:
        for ip in _extract_ips(attrs or {}):
            for subnet_id, net in nets:
                if ipaddress.ip_address(ip) in net:
                    counts[subnet_id] = counts.get(subnet_id, 0) + 1
                    break
    return counts


def _extract_ips(attrs: dict[str, Any]) -> set[str]:
    """从资产属性中提取所有形似 IPv4 的值。"""
    out: set[str] = set()
    for value in attrs.values():
        candidates: list[Any] = []
        if isinstance(value, str):
            candidates.append(value)
        elif isinstance(value, list):
            candidates.extend(v for v in value if isinstance(v, str))
        for c in candidates:
            text = c.strip()
            if not text:
                continue
            try:
                out.add(str(ipaddress.ip_address(text)))
            except ValueError:
                continue
    return out


# ---------- 统计与变更 ----------


async def stats(db: AsyncSession) -> dict[str, Any]:
    type_map, _ = await _type_maps(db)
    by_type = dict((await db.execute(
        select(CIInstance.type_id, func.count(CIInstance.id))
        .where(CIInstance.is_deleted.is_(False)).group_by(CIInstance.type_id)
    )).all())
    by_status = dict((await db.execute(
        select(CIInstance.status, func.count(CIInstance.id))
        .where(CIInstance.is_deleted.is_(False)).group_by(CIInstance.status)
    )).all())
    by_source = dict((await db.execute(
        select(CIInstance.source, func.count(CIInstance.id))
        .where(CIInstance.is_deleted.is_(False)).group_by(CIInstance.source)
    )).all())
    inferred = (await db.execute(
        select(func.count(CIRelation.id)).where(CIRelation.source == "inferred")
    )).scalar_one()
    total_rel = (await db.execute(
        select(func.count(CIRelation.id))
    )).scalar_one()
    last_sync = (await db.execute(
        select(func.max(CIInstance.last_synced_at))
    )).scalar_one()
    return {
        "total": sum(by_type.values()),
        "by_type": [
            {"type_id": tid, "type_code": t.code, "type_name": t.name,
             "count": by_type.get(tid, 0)}
            for tid, t in sorted(type_map.items(), key=lambda kv: kv[1].sort_order)
        ],
        "by_status": by_status,
        "by_source": by_source,
        "missing": by_status.get(CI_STATUS_MISSING, 0),
        "relations": total_rel,
        "inferred_relations": inferred,
        "last_synced_at": to_iso(last_sync),
    }


async def list_changes(
    db: AsyncSession,
    ci_id: int | None = None,
    action: str = "",
    operator: str = "",
    keyword: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    conds = []
    if ci_id:
        conds.append(CIChangeLog.ci_id == ci_id)
    if action:
        conds.append(CIChangeLog.action == action)
    if operator:
        conds.append(CIChangeLog.operator == operator)
    if keyword:
        like = f"%{keyword}%"
        conds.append(or_(CIChangeLog.ci_name.like(like),
                         CIChangeLog.field.like(like),
                         CIChangeLog.detail.like(like)))
    stmt = select(CIChangeLog)
    count_stmt = select(func.count(CIChangeLog.id))
    if conds:
        stmt = stmt.where(*conds)
        count_stmt = count_stmt.where(*conds)
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (await db.execute(
        stmt.order_by(CIChangeLog.created_at.desc(), CIChangeLog.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )).scalars().all()
    return {
        "total": total, "page": page, "page_size": page_size,
        "items": [_log_row(l) for l in rows],
    }


# 供同步服务复用的辅助


async def upsert_discovered(
    db: AsyncSession,
    type_code: str,
    identity_key: str,
    name: str,
    discovered_attrs: dict[str, Any],
    source: str,
    operator: str = "system",
) -> tuple[CIInstance, bool]:
    """按身份键写入/更新 CI，遵守属性所有权。

    返回 (实例, 是否新建)。同步只写 discovered 属性；both 属性仅在为空时填充。
    """
    t = await get_type_by_code(db, type_code)
    if t is None:
        raise BizError(f"CI 类型 {type_code} 不存在", code="not_found", http_status=404)
    ci = (await db.execute(
        select(CIInstance).where(
            CIInstance.type_id == t.id, CIInstance.identity_key == identity_key)
    )).scalar_one_or_none()
    attr_defs = await get_attribute_map(db, t.id)
    created = False
    if ci is None:
        ci = CIInstance(
            type_id=t.id, name=name or identity_key, identity_key=identity_key,
            status=CI_STATUS_IN_USE, source=source, attributes={},
        )
        db.add(ci)
        await db.flush()
        created = True
        await _write_log(db, ci, t.code, CI_ACTION_SYNC, operator,
                         detail=f"自动发现新资产：{name}")
    attrs = dict(ci.attributes or {})
    for key, val in discovered_attrs.items():
        if val in (None, "", [], {}):
            continue
        defn = attr_defs.get(key)
        owner = defn["owner"] if defn else CI_OWNER_DISCOVERED
        if owner == CI_OWNER_MANUAL:
            continue
        if owner == CI_OWNER_BOTH and attrs.get(key) not in (None, ""):
            continue
        attrs[key] = val
    ci.attributes = attrs
    if name and (created or not ci.name):
        ci.name = name
    if ci.status == CI_STATUS_MISSING:
        ci.status = CI_STATUS_IN_USE
    ci.last_synced_at = utcnow()
    ci.sync_source = source
    if ci.source == "manual":
        ci.source = source
    await db.flush()
    return ci, created


async def mark_missing(db: AsyncSession, type_code: str, source: str,
                       seen_keys: set[str]) -> int:
    """把本轮未出现的同步资产标记为失联（不物理删除）。"""
    t = await get_type_by_code(db, type_code)
    if t is None:
        return 0
    rows = (await db.execute(
        select(CIInstance).where(
            CIInstance.type_id == t.id,
            CIInstance.sync_source == source,
            CIInstance.is_deleted.is_(False),
        )
    )).scalars().all()
    count = 0
    for ci in rows:
        if ci.identity_key in seen_keys:
            continue
        if ci.status == CI_STATUS_MISSING:
            continue
        ci.status = CI_STATUS_MISSING
        await _write_log(db, ci, type_code, CI_ACTION_SYNC, f"system:{source}",
                         "status", CI_STATUS_IN_USE, CI_STATUS_MISSING,
                         detail="同步源中已不存在该资产")
        count += 1
    return count
