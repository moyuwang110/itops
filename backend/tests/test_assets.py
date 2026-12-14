"""资产中心（内置 CMDB）单元测试。

覆盖：
1. 内置类型与默认属性播种（幂等）
2. 类型/属性 CRUD 与内置类型保护
3. CI 实例 CRUD、唯一身份键、软删除与恢复
4. 属性所有权：discovered 不被人工编辑、both 人工优先
5. 同步写入不覆盖人工字段、失联标记 missing
6. 关系 CRUD、推断关系置信度与采纳
7. 统计与变更记录
8. API 层端点
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.core.exceptions import BizError
from app.models.constants import (
    CI_OWNER_BOTH,
    CI_OWNER_DISCOVERED,
    CI_OWNER_MANUAL,
    CI_SOURCE_MANUAL,
    CI_SOURCE_VCENTER,
    CI_SOURCE_ZABBIX,
    CI_STATUS_MISSING,
)
from app.services import asset_service, asset_sync_service


# ---------- 夹具 ----------


@pytest.fixture(autouse=True)
async def _seed(db_session):
    await asset_service.ensure_builtin_types(db_session, include_retired=True)
    yield


# ---------- 内置类型播种 ----------


async def test_builtin_types_seeded(db_session):
    types = await asset_service.list_types(db_session)
    codes = {t["code"] for t in types}
    assert {"server", "vm", "database", "middleware", "network_device", "app"} <= codes
    server = next(t for t in types if t["code"] == "server")
    assert server["is_builtin"] is True


async def test_ensure_builtin_types_idempotent(db_session):
    before = await asset_service.list_types(db_session)
    await asset_service.ensure_builtin_types(db_session)
    await asset_service.ensure_builtin_types(db_session)
    after = await asset_service.list_types(db_session)
    assert len(before) == len(after)
    attrs = await asset_service.list_attributes(db_session, before[0]["id"])
    await asset_service.ensure_builtin_types(db_session)
    attrs2 = await asset_service.list_attributes(db_session, before[0]["id"])
    assert len(attrs) == len(attrs2)


async def test_default_attributes_present(db_session):
    server = await asset_service.get_type_by_code(db_session, "server")
    attrs = await asset_service.get_attribute_map(db_session, server.id)
    assert attrs["primary_ip"]["owner"] == CI_OWNER_DISCOVERED
    # 机房与序列号人工优先：人工已填时同步不覆盖
    assert attrs["idc"]["owner"] == CI_OWNER_BOTH
    assert attrs["serial_no"]["owner"] == CI_OWNER_BOTH
    assert attrs["os"]["owner"] == CI_OWNER_BOTH
    assert attrs["rack"]["owner"] == CI_OWNER_MANUAL


# ---------- 类型与属性 ----------


async def test_create_and_delete_custom_type(db_session):
    t = await asset_service.create_type(db_session, {"code": "storage", "name": "存储"})
    assert t["code"] == "storage"
    with pytest.raises(BizError):
        await asset_service.create_type(db_session, {"code": "storage"})
    await asset_service.delete_type(db_session, t["id"])
    assert await asset_service.get_type_by_code(db_session, "storage") is None


async def test_builtin_type_cannot_delete(db_session):
    server = await asset_service.get_type_by_code(db_session, "server")
    with pytest.raises(BizError):
        await asset_service.delete_type(db_session, server.id)


async def test_type_with_instances_cannot_delete(db_session):
    t = await asset_service.create_type(db_session, {"code": "storage", "name": "存储"})
    await asset_service.create_instance(db_session, {
        "type_code": "storage", "name": "nas-01", "identity_key": "nas-01"})
    with pytest.raises(BizError):
        await asset_service.delete_type(db_session, t["id"])


async def test_create_attribute_and_limit(db_session):
    server = await asset_service.get_type_by_code(db_session, "server")
    attr = await asset_service.create_attribute(db_session, server.id, {
        "name": "bandwidth_mbps", "alias": "带宽(Mbps)", "data_type": "number"})
    assert attr["alias"] == "带宽(Mbps)"
    with pytest.raises(BizError):
        await asset_service.create_attribute(db_session, server.id, {"name": "bandwidth_mbps"})
    # 补满到上限（已建 1 个）
    for i in range(asset_service.MAX_CUSTOM_ATTRS_PER_TYPE - 1):
        await asset_service.create_attribute(
            db_session, server.id, {"name": f"custom_{i}"})
    with pytest.raises(BizError):
        await asset_service.create_attribute(db_session, server.id, {"name": "over_limit"})


# ---------- CI 实例 ----------


async def test_create_instance_and_detail(db_session):
    ci = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "owner": "张三", "business_system": "电商"})
    assert ci["name"] == "web-01"
    assert ci["type_code"] == "server"
    detail = await asset_service.get_instance_detail(db_session, ci["id"])
    assert detail["owner"] == "张三"
    assert "changes" in detail


async def test_duplicate_identity_key_rejected(db_session):
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    with pytest.raises(BizError):
        await asset_service.create_instance(db_session, {
            "type_code": "server", "name": "web-02", "identity_key": "web-01"})


async def test_soft_delete_and_restore(db_session):
    ci = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    await asset_service.delete_instance(db_session, ci["id"])
    with pytest.raises(BizError):
        await asset_service.get_instance(db_session, ci["id"])
    restored = await asset_service.restore_instance(db_session, ci["id"])
    assert restored["is_deleted"] is False
    assert await asset_service.get_instance(db_session, ci["id"])


async def test_manual_edit_cannot_touch_discovered_field(db_session):
    ci = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "attributes": {"primary_ip": "10.0.0.1"}})
    updated = await asset_service.update_instance(db_session, ci["id"], {
        "attributes": {"primary_ip": "9.9.9.9", "idc": "A栋"}})
    # discovered 字段被跳过
    assert updated["attributes"]["primary_ip"] == "10.0.0.1"
    # manual 字段可写
    assert updated["attributes"]["idc"] == "A栋"


async def test_update_instance_writes_change_log(db_session):
    ci = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    await asset_service.update_instance(db_session, ci["id"], {"owner": "李四"})
    logs = await asset_service.list_changes(db_session, ci_id=ci["id"])
    assert logs["total"] >= 2
    assert any(l["field"] == "owner" and l["new_value"] == "李四" for l in logs["items"])


async def test_list_instances_filters(db_session):
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "owner": "张三", "business_system": "电商"})
    await asset_service.create_instance(db_session, {
        "type_code": "vm", "name": "vm-01", "identity_key": "vm-01",
        "owner": "李四", "business_system": "支付"})
    r = await asset_service.list_instances(db_session, type_code="server")
    assert r["total"] == 1
    r = await asset_service.list_instances(db_session, owner="李四")
    assert r["total"] == 1
    r = await asset_service.list_instances(db_session, business_system="电商")
    assert r["total"] == 1
    r = await asset_service.list_instances(db_session, keyword="web")
    assert r["total"] == 1


async def test_lookup_by_ip(db_session):
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "attributes": {"primary_ip": "192.168.1.10"}})
    hits = await asset_service.lookup_by_ip(db_session, "192.168.1.10")
    assert len(hits) == 1
    assert hits[0]["name"] == "web-01"


# ---------- 同步与字段所有权 ----------


async def test_upsert_discovered_does_not_overwrite_manual_field(db_session):
    # idc 是内置 manual 属性，直接使用
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01",
        {"primary_ip": "10.0.0.1"}, CI_SOURCE_ZABBIX)
    # 人工填机房
    ci = (await asset_service.list_instances(db_session, type_code="server"))["items"][0]
    await asset_service.update_instance(db_session, ci["id"], {"attributes": {"idc": "B栋"}})
    # 再次同步，机房不应被覆盖
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01",
        {"primary_ip": "10.0.0.2"}, CI_SOURCE_ZABBIX)
    detail = await asset_service.get_instance_detail(db_session, ci["id"])
    assert detail["attributes"]["idc"] == "B栋"
    assert detail["attributes"]["primary_ip"] == "10.0.0.2"


async def test_both_attribute_keeps_manual_value(db_session):
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01", {"os": "CentOS 7"}, CI_SOURCE_ZABBIX)
    ci = (await asset_service.list_instances(db_session, type_code="server"))["items"][0]
    await asset_service.update_instance(db_session, ci["id"], {"attributes": {"os": "Rocky 8"}})
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01", {"os": "CentOS 7"}, CI_SOURCE_ZABBIX)
    detail = await asset_service.get_instance_detail(db_session, ci["id"])
    assert detail["attributes"]["os"] == "Rocky 8"


async def test_mark_missing_marks_absent_assets(db_session):
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01", {}, CI_SOURCE_ZABBIX)
    await asset_service.upsert_discovered(
        db_session, "server", "web-02", "web-02", {}, CI_SOURCE_ZABBIX)
    count = await asset_service.mark_missing(
        db_session, "server", CI_SOURCE_ZABBIX, {"web-01"})
    assert count == 1
    items = (await asset_service.list_instances(db_session, type_code="server"))["items"]
    by_key = {i["identity_key"]: i for i in items}
    assert by_key["web-02"]["status"] == CI_STATUS_MISSING
    assert by_key["web-01"]["status"] != CI_STATUS_MISSING


async def test_missing_asset_restored_when_reappears(db_session):
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01", {}, CI_SOURCE_ZABBIX)
    await asset_service.mark_missing(db_session, "server", CI_SOURCE_ZABBIX, set())
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01", {}, CI_SOURCE_ZABBIX)
    items = (await asset_service.list_instances(db_session, type_code="server"))["items"]
    assert items[0]["status"] != CI_STATUS_MISSING


async def test_sync_zabbix_creates_instances(db_session):
    hosts = [
        {"host": "web-01", "name": "web-01", "ip": "10.0.0.1",
         "hostgroups": ["Linux"], "available_label": "可用", "os": "Rocky 8",
         "location": "A栋", "serial_no": "SN1"},
        {"host": "web-02", "name": "web-02", "ip": "10.0.0.2",
         "hostgroups": [], "available_label": "未知", "os": "", "location": "",
         "serial_no": ""},
    ]
    with patch("app.services.zabbix_service.query_hosts_overview",
               new=AsyncMock(return_value=hosts)):
        result = await asset_sync_service.sync_zabbix(db_session)
    assert result["created"] == 2
    assert result["total"] == 2
    items = (await asset_service.list_instances(db_session, type_code="server"))["items"]
    assert {i["identity_key"] for i in items} == {"web-01", "web-02"}
    by_key = {i["identity_key"]: i for i in items}
    assert by_key["web-01"]["attributes"]["os"] == "Rocky 8"
    assert by_key["web-01"]["attributes"]["idc"] == "A栋"
    assert by_key["web-01"]["attributes"]["serial_no"] == "SN1"


async def test_sync_zabbix_keeps_manual_idc(db_session):
    """机房（both 所有权）：人工已填时同步不覆盖，人工未填时同步填入。"""
    hosts = [{"host": "web-01", "name": "web-01", "ip": "10.0.0.1",
              "hostgroups": [], "available_label": "可用", "os": "", "location": "A栋",
              "serial_no": ""}]
    with patch("app.services.zabbix_service.query_hosts_overview",
               new=AsyncMock(return_value=hosts)):
        await asset_sync_service.sync_zabbix(db_session)
    ci = (await asset_service.list_instances(db_session, type_code="server"))["items"][0]
    assert ci["attributes"]["idc"] == "A栋"
    # 人工改为 B栋后再次同步，仍应保持 B栋
    await asset_service.update_instance(
        db_session, ci["id"], {"attributes": {"idc": "B栋"}})
    with patch("app.services.zabbix_service.query_hosts_overview",
               new=AsyncMock(return_value=hosts)):
        await asset_sync_service.sync_zabbix(db_session)
    detail = await asset_service.get_instance_detail(db_session, ci["id"])
    assert detail["attributes"]["idc"] == "B栋"


async def test_sync_zabbix_idempotent(db_session):
    hosts = [{"host": "web-01", "name": "web-01", "ip": "10.0.0.1",
              "hostgroups": [], "available_label": "可用", "description": ""}]
    with patch("app.services.zabbix_service.query_hosts_overview",
               new=AsyncMock(return_value=hosts)):
        await asset_sync_service.sync_zabbix(db_session)
        second = await asset_sync_service.sync_zabbix(db_session)
    assert second["created"] == 0
    assert second["updated"] == 1
    items = (await asset_service.list_instances(db_session, type_code="server"))["items"]
    assert len(items) == 1


async def test_sync_vcenter_uses_moref_as_identity(db_session):
    vms = [{"mor": "vm-101", "name": "app-01", "guest_ip": "10.0.0.5",
            "guest_hostname": "app01", "power_state": "poweredOn",
            "guest_os": "Linux", "num_cpu": 4, "memory_mb": 8192,
            "resource_pool": "rp1", "guest_tools_status": "toolsOk", "annotation": ""}]
    client = AsyncMock()
    client.disconnect = AsyncMock()
    with patch("app.services.vmware_service.get_vcenter_client",
               new=AsyncMock(return_value=client)), \
         patch("app.services.vmware_service.list_vms_safe",
               new=AsyncMock(return_value=vms)):
        result = await asset_sync_service.sync_vcenter(db_session)
    assert result["created"] == 1
    items = (await asset_service.list_instances(db_session, type_code="vm"))["items"]
    assert items[0]["identity_key"] == "vm-101"
    assert items[0]["attributes"]["num_cpu"] == 4


async def test_infer_relations_by_ip(db_session):
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01",
        {"primary_ip": "10.0.0.1"}, CI_SOURCE_ZABBIX)
    await asset_service.upsert_discovered(
        db_session, "vm", "vm-101", "app-01",
        {"guest_ip": "10.0.0.1"}, CI_SOURCE_VCENTER)
    added = await asset_sync_service.infer_relations(db_session)
    assert added == 1
    rels = await asset_service.list_relations(db_session, 1)
    assert rels[0]["relation_type"] == "same_asset"
    assert rels[0]["confidence"] == 0.7
    assert rels[0]["source"] == "inferred"


async def test_infer_relations_by_hostname(db_session):
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01",
        {"primary_ip": "10.0.0.1", "hostname": "web01.example.com"},
        CI_SOURCE_ZABBIX)
    await asset_service.upsert_discovered(
        db_session, "vm", "vm-101", "app-01",
        {"guest_hostname": "WEB01"}, CI_SOURCE_VCENTER)
    added = await asset_sync_service.infer_relations(db_session)
    assert added == 1


async def test_sync_all_isolates_source_failure(db_session):
    with patch("app.services.asset_sync_service.sync_zabbix",
               new=AsyncMock(side_effect=BizError("Zabbix 挂了"))), \
         patch("app.services.asset_sync_service.sync_vcenter",
               new=AsyncMock(return_value={"source": "vcenter", "created": 0,
                                           "updated": 0, "missing": 0, "total": 0})):
        result = await asset_sync_service.sync_all(db_session)
    assert result["ok"] is False
    assert result["errors"][0]["source"] == "zabbix"


# ---------- 关系 ----------


async def test_create_and_delete_relation(db_session):
    a = await asset_service.create_instance(db_session, {
        "type_code": "app", "name": "shop", "identity_key": "shop",
        "attributes": {"app_code": "shop", "app_name": "shop", "owner": "测试"}})
    b = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    rel = await asset_service.create_relation(db_session, {
        "src_id": a["id"], "dst_id": b["id"], "relation_type": "runs_on"})
    assert rel["src_name"] == "shop"
    assert rel["dst_name"] == "web-01"
    with pytest.raises(BizError):
        await asset_service.create_relation(db_session, {
            "src_id": a["id"], "dst_id": b["id"], "relation_type": "runs_on"})
    await asset_service.delete_relation(db_session, rel["id"])
    assert await asset_service.list_relations(db_session, a["id"]) == []


async def test_relation_self_rejected(db_session):
    a = await asset_service.create_instance(db_session, {
        "type_code": "app", "name": "shop", "identity_key": "shop",
        "attributes": {"app_code": "shop", "app_name": "shop", "owner": "测试"}})
    with pytest.raises(BizError):
        await asset_service.create_relation(db_session, {
            "src_id": a["id"], "dst_id": a["id"], "relation_type": "runs_on"})


async def test_adopt_relation(db_session):
    a = await asset_service.create_instance(db_session, {
        "type_code": "app", "name": "shop", "identity_key": "shop",
        "attributes": {"app_code": "shop", "app_name": "shop", "owner": "测试"}})
    b = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    rel = await asset_service.create_relation(db_session, {
        "src_id": a["id"], "dst_id": b["id"], "relation_type": "runs_on"})
    # 改为推断来源后再采纳
    from app.models.asset import CIRelation
    row = await db_session.get(CIRelation, rel["id"])
    row.source = "inferred"
    await db_session.commit()
    adopted = await asset_service.adopt_relation(db_session, rel["id"])
    assert adopted["source"] == "manual"
    assert adopted["confidence"] == 1.0


async def test_graph_expands_one_hop(db_session):
    a = await asset_service.create_instance(db_session, {
        "type_code": "app", "name": "shop", "identity_key": "shop",
        "attributes": {"app_code": "shop", "app_name": "shop", "owner": "测试"}})
    b = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    c = await asset_service.create_instance(db_session, {
        "type_code": "vm", "name": "vm-01", "identity_key": "vm-01"})
    await asset_service.create_relation(db_session, {
        "src_id": a["id"], "dst_id": b["id"], "relation_type": "runs_on"})
    await asset_service.create_relation(db_session, {
        "src_id": b["id"], "dst_id": c["id"], "relation_type": "runs_on"})
    g = await asset_service.graph(db_session, a["id"], depth=1)
    names = {n["name"] for n in g["nodes"]}
    assert names == {"shop", "web-01"}
    g2 = await asset_service.graph(db_session, a["id"], depth=2)
    assert len(g2["nodes"]) == 3


# ---------- 统计与变更 ----------


async def test_stats(db_session):
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    s = await asset_service.stats(db_session)
    assert s["total"] == 1
    assert any(t["type_code"] == "server" and t["count"] == 1 for t in s["by_type"])
    assert s["by_source"].get(CI_SOURCE_MANUAL) == 1


async def test_list_changes_global(db_session):
    ci = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    await asset_service.update_instance(db_session, ci["id"], {"owner": "王五"})
    logs = await asset_service.list_changes(db_session, keyword="web-01")
    assert logs["total"] >= 1
    logs2 = await asset_service.list_changes(db_session, action="create")
    assert logs2["total"] >= 1


async def test_bulk_update(db_session):
    a = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    b = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-02", "identity_key": "web-02"})
    res = await asset_service.bulk_update(
        db_session, [a["id"], b["id"]], {"owner": "批量"})
    assert res["updated"] == 2


# ---------- API 层 ----------


async def test_api_assets_flow(client, auth_headers):
    # 类型
    resp = await client.get("/api/v1/assets/types", headers=auth_headers)
    assert resp.status_code == 200
    codes = {t["code"] for t in resp.json()}
    assert "server" in codes

    # 新建实例
    resp = await client.post("/api/v1/assets/instances", headers=auth_headers, json={
        "type_code": "server", "name": "web-01", "identity_key": "web-01"})
    assert resp.status_code == 200
    ci_id = resp.json()["id"]

    # 列表
    resp = await client.get("/api/v1/assets/instances?type_code=server", headers=auth_headers)
    assert resp.json()["total"] == 1

    # 详情
    resp = await client.get(f"/api/v1/assets/instances/{ci_id}", headers=auth_headers)
    assert resp.json()["name"] == "web-01"

    # 更新
    resp = await client.put(f"/api/v1/assets/instances/{ci_id}", headers=auth_headers,
                            json={"owner": "赵六"})
    assert resp.json()["owner"] == "赵六"

    # 统计
    resp = await client.get("/api/v1/assets/stats", headers=auth_headers)
    assert resp.json()["total"] == 1

    # 变更记录
    resp = await client.get("/api/v1/assets/changes", headers=auth_headers)
    assert resp.json()["total"] >= 1

    # 删除
    resp = await client.delete(f"/api/v1/assets/instances/{ci_id}", headers=auth_headers)
    assert resp.status_code == 200


async def test_api_assets_requires_auth(client):
    resp = await client.get("/api/v1/assets/instances")
    assert resp.status_code in (401, 403)


# ---------- M3 联动：反查 / 网段归属 ----------


async def test_lookup_assets_by_ip_prefers_exact_match(db_session):
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "attributes": {"primary_ip": "192.168.1.10"}})
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-02", "identity_key": "web-02",
        "attributes": {"primary_ip": "192.168.1.100"}})
    hits = await asset_service.lookup_assets(db_session, ip="192.168.1.10")
    assert hits[0]["name"] == "web-01"
    assert hits[0]["match_type"] == "ip"


async def test_lookup_assets_by_hostname(db_session):
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "attributes": {"hostname": "web-01"}})
    hits = await asset_service.lookup_assets(db_session, hostname="web-01")
    assert len(hits) == 1
    assert hits[0]["match_type"] in ("identity", "hostname")


async def test_lookup_assets_returns_empty_without_target(db_session):
    assert await asset_service.lookup_assets(db_session) == []


async def test_list_instances_filter_by_cidr(db_session):
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "attributes": {"primary_ip": "192.168.1.10"}})
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "db-01", "identity_key": "db-01",
        "attributes": {"primary_ip": "10.0.0.5"}})
    r = await asset_service.list_instances(db_session, cidr="192.168.1.0/24")
    assert r["total"] == 1
    assert r["items"][0]["name"] == "web-01"


async def test_subnet_asset_counts(db_session):
    from app.models.ipam import Subnet

    subnet = Subnet(name="办公区", cidr="192.168.1.0/24")
    db_session.add(subnet)
    await db_session.flush()
    await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "attributes": {"primary_ip": "192.168.1.10"}})
    counts = await asset_service.subnet_asset_counts(db_session)
    assert counts.get(subnet.id) == 1


async def test_api_lookup_and_subnet_assets(client, auth_headers):
    resp = await client.post("/api/v1/assets/instances", headers=auth_headers, json={
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "attributes": {"primary_ip": "192.168.1.10"}})
    assert resp.status_code == 200

    resp = await client.get("/api/v1/assets/lookup?ip=192.168.1.10", headers=auth_headers)
    assert resp.json()["total"] == 1
    assert resp.json()["items"][0]["name"] == "web-01"

    resp = await client.get("/api/v1/assets/lookup?hostname=web-01", headers=auth_headers)
    assert resp.json()["total"] == 1

    resp = await client.get("/api/v1/assets/subnet-assets", headers=auth_headers)
    assert resp.status_code == 200
    assert "counts" in resp.json()


# ---------- 文件导入 ----------


async def test_import_routes_rows_by_type_column(db_session):
    result = await asset_service.import_instances(db_session, "server", [
        {"类型": "服务器", "名称": "web-01", "主机名": "web-01", "主 IP": "10.0.0.1"},
        {"类型": "域名", "名称": "a.example.com", "域名": "a.example.com", "状态": "在线"},
    ])
    assert result["created"] == 2
    assert result["skipped"] == 0
    assert (await asset_service.list_instances(db_session, type_code="server"))["total"] == 1
    assert (await asset_service.list_instances(db_session, type_code="domain"))["total"] == 1


async def test_import_skips_rows_missing_required(db_session):
    result = await asset_service.import_instances(db_session, "app", [
        {"类型": "应用", "应用编码": "shop", "应用名称": "商城"},
        {"类型": "应用", "应用编码": "pay", "应用名称": "支付", "负责人": "张三"},
    ])
    assert result["created"] == 1
    assert result["skipped"] == 1
    assert any("必填字段未填写" in e for e in result["errors"])


async def test_import_does_not_overwrite_discovered_attribute(db_session):
    await asset_service.upsert_discovered(
        db_session, "server", "web-01", "web-01",
        {"primary_ip": "10.0.0.1"}, CI_SOURCE_ZABBIX)
    await asset_service.import_instances(db_session, "server", [
        {"类型": "服务器", "名称": "web-01", "主机名": "web-01", "主 IP": "10.9.9.9",
         "机房": "A栋"},
    ])
    items = (await asset_service.list_instances(db_session, type_code="server"))["items"]
    attrs = items[0]["attributes"]
    assert attrs["primary_ip"] == "10.0.0.1"   # 发现字段不被导入覆盖
    assert attrs["idc"] == "A栋"               # 人工字段正常回填


async def test_import_preserves_original_source(db_session):
    ci = await asset_service.create_instance(db_session, {
        "type_code": "server", "name": "web-01", "identity_key": "web-01",
        "source": CI_SOURCE_VCENTER,
        "attributes": {"primary_ip": "10.0.0.1"}})
    result = await asset_service.import_instances(db_session, "server", [
        {"类型": "服务器", "名称": "web-01", "主机名": "web-01", "机房": "B栋"},
    ])
    assert result["updated"] == 1
    detail = await asset_service.get_instance_detail(db_session, ci["id"])
    assert detail["source"] == CI_SOURCE_VCENTER
    assert detail["sync_source"] == "file"


async def test_import_splits_tags(db_session):
    await asset_service.import_instances(db_session, "app", [
        {"类型": "应用", "应用编码": "shop", "应用名称": "商城", "负责人": "张三",
         "标签": "核心、电商"},
    ])
    items = (await asset_service.list_instances(db_session, type_code="app"))["items"]
    assert items[0]["tags"] == ["核心", "电商"]


# ---------- 必填校验语义 ----------


async def test_update_existing_instance_skips_unrelated_required(db_session):
    from app.models.asset import CIInstance

    # 直接落库模拟历史存量数据（缺 owner）
    t = await asset_service.get_type_by_code(db_session, "app")
    ci = CIInstance(type_id=t.id, name="shop", identity_key="shop", status="in_use",
                    attributes={"app_code": "shop", "app_name": "商城"})
    db_session.add(ci)
    await db_session.flush()
    updated = await asset_service.update_instance(db_session, ci.id, {
        "attributes": {"tech_stack": "Vue"}})
    assert updated["attributes"]["tech_stack"] == "Vue"
    # 显式提交空值仍会被拦截
    with pytest.raises(BizError):
        await asset_service.update_instance(db_session, ci.id, {
            "attributes": {"app_code": ""}})


async def test_create_missing_required_rejected(db_session):
    with pytest.raises(BizError):
        await asset_service.create_instance(db_session, {
            "type_code": "app", "name": "shop", "identity_key": "shop",
            "attributes": {"app_code": "shop", "app_name": "商城"}})


# ---------- 导入导出接口 ----------


async def test_export_single_type_has_unique_headers(client, auth_headers, db_session):
    await asset_service.create_instance(db_session, {
        "type_code": "domain", "name": "a.example.com", "identity_key": "a.example.com",
        "status": "in_use",
        "attributes": {"D_name": "a.example.com", "status": "在线"}})
    resp = await client.get("/api/v1/assets/export?type_code=domain&format=csv",
                            headers=auth_headers)
    assert resp.status_code == 200
    text = resp.content.decode("utf-8-sig")
    headers = text.splitlines()[0].split(",")
    assert len(headers) == len(set(headers))          # 无重复列
    assert headers.count("状态") == 1                  # 属性 status 不与 CI 状态重名


async def test_export_all_then_import_round_trip(client, auth_headers, db_session):
    ci = await asset_service.create_instance(db_session, {
        "type_code": "domain", "name": "b.example.com", "identity_key": "b.example.com",
        "attributes": {"D_name": "b.example.com", "status": "在线"}})
    resp = await client.get("/api/v1/assets/export?format=csv", headers=auth_headers)
    assert resp.status_code == 200

    resp = await client.post(
        "/api/v1/assets/import?type_code=server&filename=all.csv",
        headers={**auth_headers, "Content-Type": "text/csv"},
        content=resp.content)
    assert resp.status_code == 200
    data = resp.json()
    assert data["created"] == 0
    assert data["updated"] >= 1

    detail = await asset_service.get_instance_detail(db_session, ci["id"])
    assert detail["attributes"]["status"] == "在线"    # 前缀列可回填


async def test_single_type_export_import_keeps_colliding_attribute(
        client, auth_headers, db_session):
    ci = await asset_service.create_instance(db_session, {
        "type_code": "domain", "name": "c.example.com", "identity_key": "c.example.com",
        "attributes": {"D_name": "c.example.com", "status": "离线", "remark": "备注"}})
    resp = await client.get("/api/v1/assets/export?type_code=domain&format=csv",
                            headers=auth_headers)
    resp = await client.post(
        "/api/v1/assets/import?type_code=domain",
        headers={**auth_headers, "Content-Type": "text/csv"},
        content=resp.content)
    assert resp.status_code == 200
    assert resp.json()["created"] == 0
    detail = await asset_service.get_instance_detail(db_session, ci["id"])
    assert detail["attributes"]["status"] == "离线"
    assert detail["attributes"]["remark"] == "备注"


async def test_import_broken_excel_returns_400(client, auth_headers):
    resp = await client.post(
        "/api/v1/assets/import?type_code=server&filename=bad.xlsx",
        headers={**auth_headers, "Content-Type": "application/octet-stream"},
        content=b"PK\x03\x04not-a-real-workbook")
    assert resp.status_code == 400


async def test_export_escapes_formula_injection(client, auth_headers, db_session):
    await asset_service.create_instance(db_session, {
        "type_code": "department", "name": "=cmd()", "identity_key": "=cmd()",
        "attributes": {"bu_name": "=cmd()"}})
    resp = await client.get("/api/v1/assets/export?type_code=department&format=csv",
                            headers=auth_headers)
    text = resp.content.decode("utf-8-sig")
    assert "'=cmd()" in text
