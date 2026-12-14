"""将 OneOps CMDB 存量数据导入内置资产中心。

用法（在 backend 目录下）：
    python scripts/import_oneops.py --dry-run          # 只统计，不落库
    python scripts/import_oneops.py                    # 实际导入
    python scripts/import_oneops.py --only ORACLE,mssql # 只导入指定 OneOps 类型
    python scripts/import_oneops.py --reset            # 先清空上次导入的 OneOps 数据再导

设计要点：
- OneOps 搜索接口的 `ci_type` 参数不生效，必须用 Lucene 的 `_type:<ci_types.id>` 过滤；
- identity_key 统一加来源前缀 `oneops:<类型>:<原唯一键>`，避免不同来源同名冲突，且可重复执行；
- 数据按“内置类型映射 + 少量自定义类型”组织，只保留 7 类：服务器、网络映射、应用、数据库、人员、部门、域名；
- 每条记录写一条 action=import 的变更审计；
- 未单独建属性的字段以扁平键存放在 attributes 中，保留原始信息但不展示。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from sqlalchemy import delete, or_, select  # noqa: E402

from app.core.database import AsyncSessionLocal  # noqa: E402
from app.models.asset import (  # noqa: E402
    CIChangeLog,
    CIInstance,
    CIRelation,
    CIType,
)
from app.models.config import IntegrationConfig  # noqa: E402
from app.models.constants import (  # noqa: E402
    CI_ACTION_IMPORT,
    CI_SOURCE_IMPORT,
    CI_STATUS_IN_USE,
    CI_STATUS_MAINTENANCE,
    CI_STATUS_RETIRED,
)
from app.services import asset_service, asset_sync_service, config_service  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger("import_oneops")

PAGE_SIZE = 200


# ------------------------------------------------------------------
# OneOps 客户端
# ------------------------------------------------------------------


class OneOpsClient:
    def __init__(self, base_url: str, username: str, password: str):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.client: httpx.AsyncClient | None = None
        self.types_by_name: dict[str, dict[str, Any]] = {}

    async def __aenter__(self) -> "OneOpsClient":
        self.client = httpx.AsyncClient(base_url=self.base_url, verify=False, timeout=120)
        resp = await self.client.post(
            "/api/v1/acl/login",
            json={"username": self.username, "password": self.password},
        )
        resp.raise_for_status()
        data = resp.json()
        token = (data.get("access_token") or data.get("token")
                 or (data.get("data") or {}).get("token"))
        if not token:
            raise RuntimeError(f"OneOps 登录失败：{data}")
        self.client.headers["Access-Token"] = token
        types = (await self.client.get("/api/v0.1/ci_types")).json()["ci_types"]
        self.types_by_name = {t["name"]: t for t in types}
        return self

    async def __aexit__(self, *exc) -> None:
        if self.client:
            await self.client.aclose()

    async def count(self, type_id: int) -> int:
        resp = await self.client.post(
            "/api/v0.1/ci/search", json={"page": 1, "page_size": 1, "q": f"_type:{type_id}"})
        return int(resp.json().get("numfound") or 0)

    async def fetch_all(self, type_id: int, limit: int | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page = 1
        while True:
            resp = await self.client.post("/api/v0.1/ci/search", json={
                "page": page, "page_size": PAGE_SIZE, "q": f"_type:{type_id}"})
            rows = resp.json().get("result") or []
            out.extend(rows)
            if limit and len(out) >= limit:
                return out[:limit]
            if len(rows) < PAGE_SIZE:
                return out
            page += 1
            if page > 200:  # 防御：避免死循环
                return out


# ------------------------------------------------------------------
# 值处理
# ------------------------------------------------------------------


def first(record: dict[str, Any], keys: list[str]) -> Any:
    for key in keys:
        if key in record and record[key] not in (None, "", [], {}):
            return record[key]
    return ""


def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        parts = [as_text(v) for v in value]
        return ", ".join(p for p in parts if p)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value).strip()


_SIZE_RE = re.compile(r"^\s*([\d.]+)\s*(TB|GB|MB|T|G|M)?\s*$", re.I)


def to_number(value: Any) -> float | None:
    if value in (None, "", [], {}):
        return None
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def size_to_gb(value: Any) -> float | None:
    """把 '32' / '32G' / '1.47TB' 统一换算为 GB（纯数字按 GB 计）。"""
    if value in (None, "", [], {}):
        return None
    match = _SIZE_RE.match(str(value))
    if not match:
        return None
    num = float(match.group(1))
    unit = (match.group(2) or "G").upper()
    factor = {"T": 1024, "TB": 1024, "G": 1, "GB": 1, "M": 1 / 1024, "MB": 1 / 1024}[unit]
    return round(num * factor, 2)


def to_mb(value: Any) -> float | None:
    gb = size_to_gb(value)
    return None if gb is None else round(gb * 1024, 1)


def norm_status(value: Any) -> str:
    text = as_text(value)
    if not text:
        return CI_STATUS_IN_USE
    if any(k in text for k in ("下线", "停用", "废弃", "退役", "报废", "offline", "retired")):
        return CI_STATUS_RETIRED
    if any(k in text for k in ("维护", "检修", "maintenance")):
        return CI_STATUS_MAINTENANCE
    return CI_STATUS_IN_USE


def norm_env(value: Any) -> str:
    text = as_text(value)
    if not text:
        return ""
    if "运行" in text or "生产" in text or "prod" in text.lower():
        return "prod"
    if "办公" in text or "office" in text.lower():
        return "office"
    if "测试" in text or "test" in text.lower() or "dev" in text.lower():
        return "dev"
    return text[:32]


# ------------------------------------------------------------------
# 导入规则
# ------------------------------------------------------------------

BUILTIN_RULES: dict[str, list[dict[str, Any]]] = {
    "server": [
        {
            "src": "server",
            "name": ["server_name", "sn", "private_ip"],
            "map": {
                "hostname": ["server_name"],
                "primary_ip": ["private_ip", "ilo_ip"],
                "os": ["os_version"],
                "cpu_cores": ["logic_cpu_count", "cpu_count"],
                "memory_gb": ["ram_size"],
                "serial_no": ["sn"],
                "rack": ["rack"],
                "idc": ["server_room"],
            },
            "extra": ["bu", "env", "manufacturer", "device_spec", "ilo_ip", "os_version"],
        },
        {
            "src": "feiliservers",
            "name": ["ip", "server_name", "hostname"],
            "map": {
                "hostname": ["hostname", "server_name", "ip"],
                "primary_ip": ["ip"],
                "os": ["os_version"],
                "cpu_cores": ["cpu_count"],
                "memory_gb": ["ram_size"],
                "serial_no": ["sn"],
            },
            "extra": ["bu", "env", "os_version"],
        },
    ],
    "database": [
        {  # Oracle 系
            "src": "ORACLE",
            "name": ["db_name", "SERVCIE_NAME"],
            "const": {"db_type": "Oracle"},
            "map": {"instance_name": ["db_name"], "version": ["db_version"],
                    "port": ["db_port"], "primary_ip": ["db_ip", "DB_VIP"]},
            "extra": ["cluster_role", "domain_name", "SCAN_IP", "status"],
        },
        {
            "src": "OA_ORAClE",
            "name": ["db_name"],
            "const": {"db_type": "Oracle"},
            "map": {"instance_name": ["db_name"], "version": ["db_version"],
                    "port": ["db_port"], "primary_ip": ["db_ip", "DB_VIP"]},
            "extra": ["cluster_role", "status"],
        },
        {
            "src": "feiliOracle",
            "name": ["instance_name", "hostip"],
            "const": {"db_type": "Oracle"},
            "map": {"instance_name": ["instance_name"], "version": ["version"],
                    "primary_ip": ["hostip"]},
            "extra": ["servertype", "desc", "starttime"],
        },
        {  # SQL Server 系
            "src": "mssql",
            "name": ["db_name", "middleware_name"],
            "const": {"db_type": "MSSQL"},
            "map": {"instance_name": ["db_name"], "version": ["db_version"],
                    "port": ["db_port"], "primary_ip": ["db_ip", "H3C_IP"]},
            "extra": ["project_name", "instance_role", "vserver_name", "status"],
        },
        {
            "src": "OA_MSSQL",
            "name": ["db_name"],
            "const": {"db_type": "MSSQL"},
            "map": {"instance_name": ["db_name"], "version": ["db_version"],
                    "port": ["db_port"], "primary_ip": ["db_ip"]},
            "extra": ["project_name", "status"],
        },
        {
            "src": "FELIKS_MSSQL",
            "name": ["db_name"],
            "const": {"db_type": "MSSQL"},
            "map": {"instance_name": ["db_name"], "version": ["db_version"],
                    "port": ["db_port"], "primary_ip": ["db_ip"]},
            "extra": ["project_name", "status"],
        },
        {  # MySQL 系
            "src": "mysql",
            "name": ["db_name"],
            "const": {"db_type": "MySQL"},
            "map": {"instance_name": ["db_name"], "version": ["db_version"],
                    "port": ["db_port"], "primary_ip": ["db_ip"]},
            "extra": ["project_name", "status"],
        },
        {
            "src": "OA_Mysql",
            "name": ["db_name"],
            "const": {"db_type": "MySQL"},
            "map": {"instance_name": ["db_name"], "version": ["db_version"],
                    "port": ["db_port"], "primary_ip": ["db_ip"]},
            "extra": ["project_name", "status"],
        },
        {  # Redis
            "src": "Redis",
            "name": ["db_name"],
            "const": {"db_type": "Redis"},
            "map": {"instance_name": ["db_name"], "version": ["db_version"],
                    "port": ["db_port"], "primary_ip": ["db_ip"]},
            "extra": ["status"],
        },
        {
            "src": "Redis_conn",
            "name": ["NO", "db_name"],
            "const": {"db_type": "Redis"},
            "map": {"instance_name": ["db_name", "NO"], "primary_ip": ["db_ip"]},
            "extra": ["status"],
        },
    ],
    "app": [
        {
            "src": "app_ex",
            "name": ["website_name", "app_des"],
            "map": {"app_code": ["website_name"], "app_name": ["app_des", "app_ex"],
                    "owner": ["op_duty"], "tech_stack": ["app_ex"]},
            "extra": ["app_IP", "db_name", "department", "website_name", "deploy_time"],
        },
    ],
}

# OneOps 状态/文本字段 → 用于推导 CI 状态、责任人、业务系统
STATUS_FIELDS = ["status", "netdev_status", "switch_status", "employee_status"]
OWNER_FIELDS = ["op_duty", "bu_owner", "owner", "real_name"]
BIZ_FIELDS = ["project_name", "bu", "department", "bu_name", "app_product", "website_name"]
ENV_FIELDS = ["env", "environment"]

# OneOps 类型本身带有的环境语义（原始 env 为空时兜底）
OFFICE_SOURCES = {"OA_ORAClE", "OA_MSSQL", "OA_Mysql", "OA_network"}
PROD_SOURCES = {
    "server", "feiliservers", "yewu_vserver", "switch", "firewall",
    "ORACLE", "feiliOracle", "mssql", "FELIKS_MSSQL", "mysql", "Redis",
    "Redis_conn", "nginx", "internet_resources",
}

# OneOps 数据源 → 已内置类型的映射（类型定义见 asset_service.BUILTIN_TYPES）
# 这里只描述「从哪个 OneOps 类型取哪些字段」
CUSTOM_TYPES: list[dict[str, Any]] = [
    {
        "code": "person", "name": "人员", "icon": "User", "identity": "username",
        "sort_order": 5, "remark": "从 OneOps employee 导入",
        "attrs": [],
        "sources": [{
            "src": "employee", "name": ["real_name", "username"],
            "map": {"username": ["username"], "real_name": ["real_name"],
                    "dept": ["dept"], "email": ["email"],
                    "employee_status": ["employee_status"]},
            "extra": ["employee_status"]}],
    },
    {
        "code": "department", "name": "部门", "icon": "OfficeBuilding", "identity": "bu_name",
        "sort_order": 6, "remark": "从 OneOps bu 导入",
        "attrs": [],
        "sources": [{
            "src": "bu", "name": ["bu_name"],
            "map": {"bu_name": ["bu_name"], "bu_owner": ["bu_owner"],
                    "bu_owner_email": ["bu_owner_email"], "parent_dept": ["parent_dept"]},
            "extra": ["parent_dept"]}],
    },
    {
        "code": "port_mapping", "name": "网络映射", "icon": "Connection",
        "identity": "self_ID", "sort_order": 2, "remark": "从 OneOps 公网映射导入",
        "attrs": [],
        "sources": [
            {"src": "internet_resources", "name": ["Memo", "domain_name", "self_ID"],
             "map": {"self_ID": ["self_ID"], "domain_name": ["domain_name"],
                     "Dst_IP": ["Dst_IP"], "internet_port": ["internet_port"],
                     "vserver_ip": ["vserver_ip"], "Intranet_port": ["Intranet_port"],
                     "Memo": ["Memo"]}},
            {"src": "OA_network", "name": ["Memo", "domain_name", "self_ID"],
             "map": {"self_ID": ["self_ID"], "domain_name": ["domain_name"],
                     "Dst_IP": ["Dst_IP"], "internet_port": ["internet_port"],
                     "vserver_ip": ["vserver_ip"], "Intranet_port": ["Intranet_port"],
                     "Memo": ["Memo"]}},
        ],
    },
    {
        "code": "domain", "name": "域名", "icon": "Link", "identity": "D_name",
        "sort_order": 7, "remark": "从 OneOps domain_name 导入",
        "attrs": [],
        "sources": [{
            "src": "domain_name", "name": ["D_name"],
            "map": {"D_name": ["D_name"], "Dst_IP": ["Dst_IP"],
                    "status": ["status"], "remark": ["remark"]},
            "extra": ["status"]}],
    },
]

SKIPPED_TYPES = {
    "ipam_scope", "ipam_subnet", "ipam_address", "DHCP", "PC_MAC",  # 与系统 IPAM 重叠，按约定跳过
    "Exception",  # 异常处理工单，非资产
}


# ------------------------------------------------------------------
# 类型准备
# ------------------------------------------------------------------


async def ensure_custom_types(db) -> dict[str, CIType]:
    """确保导入用到的类型存在（类型与属性已由 asset_service.ensure_builtin_types 播种）。"""
    await asset_service.ensure_builtin_types(db)
    result: dict[str, CIType] = {}
    for spec in CUSTOM_TYPES:
        t = await asset_service.get_type_by_code(db, spec["code"])
        if t is None:
            log.warning(f"- 类型 {spec['code']} 不存在，跳过该类型的导入")
            continue
        result[spec["code"]] = t
    return result


# ------------------------------------------------------------------
# 落库
# ------------------------------------------------------------------


async def upsert_import(db, type_id: int, type_code: str, identity_key: str,
                        name: str, attrs: dict[str, Any], status: str,
                        owner: str, business_system: str, environment: str,
                        operator: str) -> str:
    row = (await db.execute(select(CIInstance).where(
        CIInstance.type_id == type_id, CIInstance.identity_key == identity_key))).scalar_one_or_none()
    now = datetime.now()
    if row is None:
        ci = CIInstance(
            type_id=type_id, identity_key=identity_key, name=name, status=status,
            source=CI_SOURCE_IMPORT, sync_source="oneops", attributes=attrs,
            owner=owner, business_system=business_system, environment=environment,
            last_synced_at=now,
        )
        db.add(ci)
        await db.flush()
        db.add(CIChangeLog(
            ci_id=ci.id, ci_name=name, ci_type=type_code, action=CI_ACTION_IMPORT,
            field="", old_value="", new_value="", operator=operator,
            detail="从 OneOps 导入新建"))
        return "created"

    merged = dict(row.attributes or {})
    merged.update(attrs)
    changed = [k for k, v in attrs.items() if (row.attributes or {}).get(k) != v]
    row.attributes = merged
    row.name = name or row.name
    row.status = status
    if owner:
        row.owner = owner
    if business_system:
        row.business_system = business_system
    if environment:
        row.environment = environment
    row.sync_source = "oneops"
    row.last_synced_at = now
    if changed:
        db.add(CIChangeLog(
            ci_id=row.id, ci_name=row.name, ci_type=type_code, action=CI_ACTION_IMPORT,
            field=", ".join(changed[:20]), old_value="",
            new_value="", operator=operator, detail=f"从 OneOps 导入更新，{len(changed)} 个字段变化"))
    return "updated" if changed else "unchanged"


def transform(record: dict[str, Any], rule: dict[str, Any], oneops_type: str,
              unique_key: str) -> dict[str, Any]:
    attrs: dict[str, Any] = {}
    for target, candidates in (rule.get("map") or {}).items():
        value = first(record, candidates)
        if value in (None, "", [], {}):
            continue
        if target in ("cpu_cores", "num_cpu", "qty", "u_count"):
            attrs[target] = to_number(value)
            if attrs[target] is None:
                attrs.pop(target)
        elif target == "memory_gb":
            gb = size_to_gb(value)
            if gb is None:
                attrs["memory_gb_raw"] = as_text(value)
            else:
                attrs[target] = gb
        elif target == "memory_mb":
            mb = to_mb(value)
            if mb is None:
                attrs["memory_mb_raw"] = as_text(value)
            else:
                attrs[target] = mb
        elif target == "port":
            num = to_number(value)
            attrs[target] = int(num) if num is not None else as_text(value)
        elif target == "power_state":
            text = as_text(value)
            attrs[target] = ("poweredOn" if any(k in text for k in ("在线", "运行", "on"))
                             else "poweredOff" if any(k in text for k in ("关机", "停", "off"))
                             else text)
        elif target == "moref":
            attrs[target] = f"oneops-{oneops_type}-{as_text(value)}"
        else:
            attrs[target] = as_text(value)

    for key, value in (rule.get("const") or {}).items():
        attrs[key] = value

    for key in rule.get("extra") or []:
        value = record.get(key)
        if value in (None, "", [], {}):
            continue
        if isinstance(value, (str, int, float, bool)):
            attrs[key] = value
        else:
            attrs[key] = value

    name = as_text(first(record, rule.get("name") or [])) or as_text(record.get(unique_key)) or str(record.get("_id"))
    owner = as_text(first(record, OWNER_FIELDS))[:64]
    biz = as_text(first(record, BIZ_FIELDS))[:128]
    env = norm_env(first(record, ENV_FIELDS))
    if not env:
        if oneops_type in OFFICE_SOURCES:
            env = "office"
        elif oneops_type in PROD_SOURCES:
            env = "prod"
    status = norm_status(first(record, STATUS_FIELDS))
    key_value = as_text(record.get(unique_key)) or str(record.get("_id"))
    identity_key = f"oneops:{oneops_type}:{key_value}"[:255]
    return {
        "identity_key": identity_key, "name": name[:255], "attrs": attrs,
        "status": status, "owner": owner, "business_system": biz, "environment": env,
    }


# ------------------------------------------------------------------
# 主流程
# ------------------------------------------------------------------


async def load_oneops_config(db) -> dict[str, str]:
    row = (await db.execute(select(IntegrationConfig).where(
        IntegrationConfig.type == "cmdb", IntegrationConfig.provider == "oneops"))).scalar_one_or_none()
    if row is None:
        raise RuntimeError("未找到 OneOps 配置（integration_configs: type=cmdb, provider=oneops）")
    plain = config_service.decrypt_settings(row)
    return {"base_url": plain.get("base_url", ""), "username": plain.get("username", ""),
            "password": plain.get("password", "")}


async def reset_imported(db) -> int:
    """删除上次从 OneOps 导入的 CI（仅 source=import 且 sync_source=oneops）。"""
    ids = (await db.execute(select(CIInstance.id).where(
        CIInstance.source == CI_SOURCE_IMPORT,
        CIInstance.sync_source == "oneops"))).scalars().all()
    if ids:
        await db.execute(delete(CIChangeLog).where(CIChangeLog.ci_id.in_(ids)))
        # 关系随实例一起清理，避免留下指向已删除实例的悬空关系
        await db.execute(delete(CIRelation).where(
            or_(CIRelation.src_id.in_(ids), CIRelation.dst_id.in_(ids))))
        await db.execute(delete(CIInstance).where(CIInstance.id.in_(ids)))
    await db.commit()
    return len(ids)


async def run(args) -> None:
    async with AsyncSessionLocal() as db:
        cfg = await load_oneops_config(db)
        log.info(f"OneOps: {cfg['base_url']}  用户: {cfg['username']}")

        if args.reset and not args.dry_run:
            removed = await reset_imported(db)
            log.info(f"已清除上次导入的 {removed} 条记录")

        custom_types = await ensure_custom_types(db)

        only = {s.strip() for s in args.only.split(",") if s.strip()} if args.only else None

        summary: list[tuple[str, str, int, int, int]] = []
        async with OneOpsClient(cfg["base_url"], cfg["username"], cfg["password"]) as oc:
            jobs: list[tuple[str, dict[str, Any], CIType]] = []
            for code, rules in BUILTIN_RULES.items():
                t = await asset_service.get_type_by_code(db, code)
                if t is None:
                    log.warning(f"- 跳过 {code}：资产类型不存在")
                    continue
                for rule in rules:
                    jobs.append((code, rule, t))
            for spec in CUSTOM_TYPES:
                t = custom_types.get(spec["code"])
                if t is None:
                    continue
                for rule in spec["sources"]:
                    jobs.append((spec["code"], rule, t))

            for type_code, rule, target_type in jobs:
                src = rule["src"]
                if only and src not in only:
                    continue
                if src not in oc.types_by_name:
                    log.warning(f"- 跳过 {src}：OneOps 中不存在该类型")
                    continue
                meta = oc.types_by_name[src]
                total = await oc.count(meta["id"])
                if total == 0:
                    log.info(f"- {src}（{meta['alias']}）：0 条，跳过")
                    continue
                records = await oc.fetch_all(meta["id"], limit=args.limit)
                created = updated = unchanged = 0
                for record in records:
                    payload = transform(record, rule, src, meta["unique_key"])
                    if args.dry_run:
                        created += 1
                        continue
                    result = await upsert_import(
                        db, target_type.id, type_code, payload["identity_key"], payload["name"],
                        payload["attrs"], payload["status"], payload["owner"],
                        payload["business_system"], payload["environment"], "oneops-import")
                    if result == "created":
                        created += 1
                    elif result == "updated":
                        updated += 1
                    else:
                        unchanged += 1
                if not args.dry_run:
                    await db.commit()
                summary.append((src, type_code, created, updated, unchanged))
                tag = "（dry-run）" if args.dry_run else ""
                log.info(f"✓ {src}（{meta['alias']}）→ {type_code}："
                         f"新增 {created} / 更新 {updated} / 无变化 {unchanged}{tag}")

        if not args.dry_run:
            inferred = await asset_sync_service.infer_relations(db)
            log.info(f"✓ 关联推断：新增关系 {inferred} 条")

        log.info("\n==== 汇总 ====")
        for src, target, c, u, n in summary:
            log.info(f"  {src:<22} → {target:<16} 新增 {c:<4} 更新 {u:<4} 无变化 {n}")
        log.info(f"  合计：新增 {sum(s[2] for s in summary)}，更新 {sum(s[3] for s in summary)}，"
                 f"无变化 {sum(s[4] for s in summary)}")
        if args.dry_run:
            log.info("  dry-run 模式，未写入数据库")


def main() -> None:
    parser = argparse.ArgumentParser(description="OneOps → 资产中心 数据导入")
    parser.add_argument("--dry-run", action="store_true", help="只统计不落库")
    parser.add_argument("--only", default="", help="只导入指定 OneOps 类型，逗号分隔")
    parser.add_argument("--limit", type=int, default=None, help="每个类型最多导入条数")
    parser.add_argument("--reset", action="store_true", help="先清除上次导入的数据")
    args = parser.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
