"""资产中心（内置 CMDB）接口：类型、属性、CI 实例、关系、同步、统计与变更记录。"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.services import asset_service, asset_sync_service

router = APIRouter(prefix="/assets", tags=["assets"], dependencies=[Depends(get_current_user)])


# ---------- 入参模型 ----------


class TypeIn(BaseModel):
    code: str
    name: str = ""
    icon: str = "Box"
    identity_attr: str = "name"
    enabled: bool = True
    sort_order: int = 99
    remark: str = ""


class TypeUpdateIn(BaseModel):
    name: str | None = None
    icon: str | None = None
    identity_attr: str | None = None
    enabled: bool | None = None
    sort_order: int | None = None
    remark: str | None = None


class AttributeIn(BaseModel):
    name: str
    alias: str = ""
    data_type: str = "string"
    owner: str = "manual"
    required: bool = False
    unique_flag: bool = False
    enum_options: list[str] = Field(default_factory=list)
    searchable: bool = False
    show_in_list: bool = False


class AttributeUpdateIn(BaseModel):
    alias: str | None = None
    data_type: str | None = None
    owner: str | None = None
    required: bool | None = None
    unique_flag: bool | None = None
    enum_options: list[str] | None = None
    searchable: bool | None = None
    show_in_list: bool | None = None
    sort_order: int | None = None


class InstanceIn(BaseModel):
    type_code: str
    name: str = ""
    identity_key: str = ""
    status: str = "in_use"
    source: str = "manual"
    attributes: dict = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    business_system: str = ""
    owner: str = ""
    environment: str = ""


class InstanceUpdateIn(BaseModel):
    name: str | None = None
    status: str | None = None
    attributes: dict | None = None
    tags: list[str] | None = None
    business_system: str | None = None
    owner: str | None = None
    environment: str | None = None


class BulkUpdateIn(BaseModel):
    ids: list[int]
    status: str | None = None
    owner: str | None = None
    business_system: str | None = None
    environment: str | None = None


class RelationIn(BaseModel):
    src_id: int
    dst_id: int
    relation_type: str
    confidence: float = 1.0
    remark: str = ""


# ---------- 类型与属性 ----------


@router.get("/types", summary="CI 类型列表")
async def list_types(db: AsyncSession = Depends(get_db)) -> list[dict]:
    return await asset_service.list_types(db)


@router.post("/types", summary="新建自定义 CI 类型")
async def create_type(payload: TypeIn, db: AsyncSession = Depends(get_db),
                      user: str = Depends(get_current_user)) -> dict:
    return await asset_service.create_type(db, payload.model_dump(), operator=user)


@router.put("/types/{type_id}", summary="更新 CI 类型")
async def update_type(type_id: int, payload: TypeUpdateIn,
                      db: AsyncSession = Depends(get_db)) -> dict:
    return await asset_service.update_type(db, type_id, payload.model_dump(exclude_unset=True))


@router.delete("/types/{type_id}", summary="删除自定义 CI 类型")
async def delete_type(type_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    await asset_service.delete_type(db, type_id)
    return {"ok": True}


@router.get("/types/{type_id}/attributes", summary="属性定义列表")
async def list_attributes(type_id: int, db: AsyncSession = Depends(get_db)) -> list[dict]:
    return await asset_service.list_attributes(db, type_id)


@router.post("/types/{type_id}/attributes", summary="新增属性定义")
async def create_attribute(type_id: int, payload: AttributeIn,
                           db: AsyncSession = Depends(get_db)) -> dict:
    return await asset_service.create_attribute(db, type_id, payload.model_dump())


@router.put("/attributes/{attr_id}", summary="更新属性定义")
async def update_attribute(attr_id: int, payload: AttributeUpdateIn,
                           db: AsyncSession = Depends(get_db)) -> dict:
    return await asset_service.update_attribute(
        db, attr_id, payload.model_dump(exclude_unset=True))


@router.delete("/attributes/{attr_id}", summary="删除属性定义")
async def delete_attribute(attr_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    await asset_service.delete_attribute(db, attr_id)
    return {"ok": True}


# ---------- CI 实例 ----------


@router.get("/instances", summary="CI 实例列表")
async def list_instances(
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
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await asset_service.list_instances(
        db, type_code=type_code, keyword=keyword, status=status, owner=owner,
        business_system=business_system, environment=environment, tag=tag, cidr=cidr,
        include_deleted=include_deleted, sort_by=sort_by, sort_order=sort_order,
        page=page, page_size=page_size,
    )


@router.post("/instances", summary="新建 CI 实例")
async def create_instance(payload: InstanceIn, db: AsyncSession = Depends(get_db),
                          user: str = Depends(get_current_user)) -> dict:
    return await asset_service.create_instance(db, payload.model_dump(), operator=user)


@router.get("/lookup", summary="按 IP / 主机名反查资产")
async def lookup(ip: str = "", hostname: str = "", keyword: str = "",
                 db: AsyncSession = Depends(get_db)) -> dict:
    items = await asset_service.lookup_assets(db, ip=ip, hostname=hostname, keyword=keyword)
    return {"total": len(items), "items": items}


@router.get("/instances/{ci_id}", summary="CI 实例详情")
async def get_instance(ci_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    return await asset_service.get_instance_detail(db, ci_id)


@router.put("/instances/{ci_id}", summary="更新 CI 实例")
async def update_instance(ci_id: int, payload: InstanceUpdateIn,
                          db: AsyncSession = Depends(get_db),
                          user: str = Depends(get_current_user)) -> dict:
    return await asset_service.update_instance(
        db, ci_id, payload.model_dump(exclude_unset=True), operator=user)


@router.delete("/instances/{ci_id}", summary="删除 CI 实例（软删除）")
async def delete_instance(ci_id: int, db: AsyncSession = Depends(get_db),
                          user: str = Depends(get_current_user)) -> dict:
    await asset_service.delete_instance(db, ci_id, operator=user)
    return {"ok": True}


@router.post("/instances/{ci_id}/restore", summary="恢复已删除的 CI 实例")
async def restore_instance(ci_id: int, db: AsyncSession = Depends(get_db),
                           user: str = Depends(get_current_user)) -> dict:
    return await asset_service.restore_instance(db, ci_id, operator=user)


@router.post("/instances/bulk", summary="批量修改 CI 实例")
async def bulk_update(payload: BulkUpdateIn, db: AsyncSession = Depends(get_db),
                      user: str = Depends(get_current_user)) -> dict:
    data = payload.model_dump(exclude={"ids"})
    return await asset_service.bulk_update(db, payload.ids, data, operator=user)


# ---------- 导入导出 ----------

_EXPORT_HIDDEN = {"oneops_type", "oneops_alias", "oneops_raw", "op_duty", "sn", "serial_no"}
_STATUS_TEXT = {"in_use": "在用", "idle": "闲置", "maintenance": "维护中",
                "missing": "失联", "retired": "已退役"}
_ENV_TEXT = {"prod": "运行环境", "office": "办公环境", "staging": "预发", "dev": "测试"}
_BASE_HEADERS = ["名称", "身份标识", "状态", "环境", "责任人", "业务系统", "标签"]
# CI 基础列名，属性列与其冲突时加上类型前缀，避免导出后列名重复导致数据覆盖
_BASE_HEADER_SET = set(_BASE_HEADERS)


def _fmt_cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "、".join(str(x) for x in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _csv_safe(value: str) -> str:
    """防止 CSV 公式注入：以 = + - @ 开头的值会被 Excel 当作公式执行。"""
    if value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


async def _type_export(db: AsyncSession, t: dict) -> tuple[list[str], list[dict]]:
    """导出单个类型：返回去重后的表头与行数据。"""
    attrs = [a for a in await asset_service.list_attributes(db, t["id"])
             if a["name"] not in _EXPORT_HIDDEN]
    headers = list(_BASE_HEADERS)
    labeled: list[tuple[dict, str]] = []
    for a in attrs:
        label = a["alias"] or a["name"]
        if label in _BASE_HEADER_SET or label in headers:
            # 与基础列或同类型内其它属性重名，加类型前缀区分
            label = f"{t['name']}-{label}"
        headers.append(label)
        labeled.append((a, label))
    result = await asset_service.list_instances(
        db, type_code=t["code"], page=1, page_size=100000)
    rows = []
    for item in result["items"]:
        row = {
            "名称": _csv_safe(item["name"]),
            "身份标识": _csv_safe(item["identity_key"]),
            "状态": _STATUS_TEXT.get(item["status"], item["status"]),
            "环境": _ENV_TEXT.get(item["environment"], item["environment"] or ""),
            "责任人": item["owner"],
            "业务系统": item["business_system"],
            "标签": "、".join(item.get("tags") or []),
        }
        for a, label in labeled:
            row[label] = _csv_safe(_fmt_cell(
                (item.get("attributes") or {}).get(a["name"])))
        rows.append(row)
    return headers, rows


def _attachment(filename: str) -> dict[str, str]:
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}


@router.get("/export", summary="导出资产（CSV / Excel）")
async def export_instances(type_code: str = "", format: str = "csv",
                           db: AsyncSession = Depends(get_db)) -> Response:
    fmt = "xlsx" if format == "xlsx" else "csv"
    types = await asset_service.list_types(db, only_enabled=True)
    if type_code:
        types = [t for t in types if t["code"] == type_code]
        if not types:
            raise HTTPException(status_code=404, detail="资产类型不存在")
    if not types:
        raise HTTPException(status_code=400, detail="没有可导出的资产类型")
    stamp = datetime.now().strftime("%Y%m%d")

    if fmt == "csv":
        if type_code:
            headers, rows = await _type_export(db, types[0])
        else:
            # 全部类型：合并各类型列，同名列加类型前缀区分
            headers = ["类型"]
            rows = []
            for t in types:
                h, rs = await _type_export(db, t)
                for hh in h:
                    if hh not in headers:
                        headers.append(hh)
                for r in rs:
                    rows.append({"类型": t["name"], **r})
        buf = io.StringIO()
        buf.write("\ufeff")
        writer = csv.DictWriter(buf, fieldnames=headers, restval="", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        name = f"{types[0]['name'] if type_code else '资产中心'}_{stamp}.csv"
        return Response(content=buf.getvalue().encode("utf-8"),
                        media_type="text/csv; charset=utf-8",
                        headers=_attachment(name))

    wb = Workbook()
    wb.remove(wb.active)
    for t in types:
        headers, rows = await _type_export(db, t)
        ws = wb.create_sheet(title=t["name"][:31])
        ws.append(headers)
        for r in rows:
            ws.append([r.get(h, "") for h in headers])
        for i, h in enumerate(headers, start=1):
            ws.column_dimensions[get_column_letter(i)].width = max(12, min(32, len(h) * 2 + 6))
        ws.freeze_panes = "A2"
    bio = io.BytesIO()
    wb.save(bio)
    name = f"{types[0]['name'] if type_code else '资产中心'}_{stamp}.xlsx"
    return Response(
        content=bio.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=_attachment(name),
    )


def _excel_rows(body: bytes) -> list[dict]:
    """解析 Excel（可含多个 Sheet）返回行字典列表。"""
    try:
        wb = load_workbook(io.BytesIO(body), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"无法解析 Excel 文件：{exc}") from exc
    rows: list[dict[str, Any]] = []
    try:
        for ws in wb.worksheets:
            iterator = ws.iter_rows(values_only=True)
            headers = next(iterator, None)
            if not headers:
                continue
            # Sheet 名作为「类型」列，导入时按类型分流
            sheet_name = (ws.title or "").strip()
            for values in iterator:
                row = {
                    (str(h).strip() if h is not None else ""):
                        ("" if v is None else v)
                    for h, v in zip(headers, values)
                }
                if sheet_name:
                    row.setdefault("类型", sheet_name)
                rows.append(row)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"无法解析 Excel 文件：{exc}") from exc
    if not rows:
        raise HTTPException(status_code=400, detail="表格没有可导入的数据")
    return rows


@router.post("/import", summary="导入资产（CSV / Excel）")
async def import_instances(request: Request, type_code: str = Query(...),
                           filename: str = "", db: AsyncSession = Depends(get_db),
                           user: str = Depends(get_current_user)) -> dict:
    body = await request.body()
    if not body:
        raise HTTPException(status_code=400, detail="文件内容为空")
    lower = (filename or "").lower()
    if body[:2] == b"PK" or lower.endswith((".xlsx", ".xlsm")):
        rows = _excel_rows(body)
    else:
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = body.decode("gbk", errors="replace")
        try:
            rows = [
                {(k or "").strip(): (v or "").strip() for k, v in r.items()}
                for r in csv.DictReader(io.StringIO(text))
            ]
        except csv.Error as exc:
            raise HTTPException(status_code=400, detail=f"无法解析 CSV 文件：{exc}") from exc
    return await asset_service.import_instances(db, type_code, rows, operator=user)


# ---------- 关系与拓扑 ----------


@router.get("/instances/{ci_id}/relations", summary="某资产的关系列表")
async def instance_relations(ci_id: int, db: AsyncSession = Depends(get_db)) -> list[dict]:
    return await asset_service.list_relations(db, ci_id)


@router.post("/relations", summary="建立关系")
async def create_relation(payload: RelationIn, db: AsyncSession = Depends(get_db),
                          user: str = Depends(get_current_user)) -> dict:
    return await asset_service.create_relation(db, payload.model_dump(), operator=user)


@router.delete("/relations/{rel_id}", summary="删除关系")
async def delete_relation(rel_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    await asset_service.delete_relation(db, rel_id)
    return {"ok": True}


@router.post("/relations/{rel_id}/adopt", summary="推断关系转为人工确认")
async def adopt_relation(rel_id: int, db: AsyncSession = Depends(get_db)) -> dict:
    return await asset_service.adopt_relation(db, rel_id)


@router.get("/graph", summary="关系拓扑图")
async def graph(root_id: int = Query(ge=1), depth: int = Query(default=1, ge=1, le=2),
                db: AsyncSession = Depends(get_db)) -> dict:
    return await asset_service.graph(db, root_id, depth=depth)


# ---------- 同步、统计、变更 ----------


@router.post("/sync", summary="立即执行资产自动发现同步")
async def sync(source: str = "all", db: AsyncSession = Depends(get_db)) -> dict:
    return await asset_sync_service.sync_all(db, source=source)


@router.get("/stats", summary="资产统计")
async def stats(db: AsyncSession = Depends(get_db)) -> dict:
    return await asset_service.stats(db)


@router.get("/subnet-assets", summary="各 IPAM 网段内的资产数量")
async def subnet_assets(db: AsyncSession = Depends(get_db)) -> dict:
    counts = await asset_service.subnet_asset_counts(db)
    return {"counts": {str(k): v for k, v in counts.items()}}


@router.get("/changes", summary="全局变更记录")
async def changes(
    ci_id: int | None = None,
    action: str = "",
    operator: str = "",
    keyword: str = "",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await asset_service.list_changes(
        db, ci_id=ci_id, action=action, operator=operator,
        keyword=keyword, page=page, page_size=page_size,
    )
