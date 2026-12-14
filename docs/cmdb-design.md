# ITOPS 内置 CMDB 详细设计（方案 B）

> 版本目标：0.4.0
> 状态：已实现（M1 数据底座 / M2 自动发现 / M3 关系与拓扑 / M4 OneOps 存量导入与切换 均已落地）
> 取代对象：现有 OneOps 只读对接（`app/integrations/cmdb`，0.4.0 已移除）

---

## 一、目标与范围

### 目标

1. 用系统内置的资产中心替代 OneOps 只读窗口，资产数据自主可控；
2. 以**自动发现为主、人工补全为辅**，避免"建了 CMDB 没人维护"的常见死局；
3. 与告警、主机、虚拟机、IPAM 形成联动，成为分析时的"业务上下文"。

### 范围内

| 能力 | 说明 |
| --- | --- |
| CI 类型/属性管理 | 精简为 7 类（服务器 / 网络映射 / 应用 / 数据库 / 人员 / 部门 / 域名）+ 有限自定义属性（不做通用建模引擎） |
| CI 实例 CRUD | 列表、筛选、详情、新建、编辑、删除、批量改字段 |
| 关系管理 | 手工挂关系 + 自动推断关系 + 关系图（一跳展开） |
| 自动发现 | 从 Zabbix 定时同步服务器；IPAM 作为虚拟节点参与拓扑 |
| 变更审计 | 字段级 diff + 操作人 + 来源（手工/同步/导入） |
| 导入导出 | OneOps 存量导入 + CSV / Excel 导入导出（含身份标识，可原样回填） |

### 范围外（明确不做）

- 通用动态建模引擎（任意类型/任意表单/查询 DSL）
- CMDB 独立 RBAC（系统当前无角色模型）
- 自动工单、自动巡检编排
- 与 OneOps 双向同步（只做单向导入）

---

## 二、设计原则

1. **内置类型优先**：只保留 7 个 CI 类型 + 每类 ≤ 10 个自定义属性，防止滑向"重写 OneOps"。
2. **单一实例表 + JSON 属性**：不按类型建表，加字段不改表结构。
3. **字段所有权隔离**：`discovered` 字段只由同步写，`manual` 字段只由人写，`both` 人优先、同步只填空白。
4. **不复制 IPAM 数据**：网段/VLAN 仍以 IPAM 表为准，拓扑中按需生成"虚拟节点"，避免双份真相。
5. **软删除 + 失联不删**：同步源里消失的 CI 标记 `missing`，不物理删除，保留历史。

---

## 三、总体架构

```
┌──────────────── 数据来源 ────────────────┐
│ Zabbix(164 台)   vCenter(VM)   OneOps(存量)│
│        │              │             │     │
│   discover 同步    discover 同步   一次性导入 │
└────────┴──────────────┴─────────────┴─────┘
                        │
        ┌───────────────▼────────────────┐
        │ asset_sync_service / import    │
        │  upsert by identity_key        │
        │  字段所有权 + 变更写审计        │
        └───────────────┬────────────────┘
                        │
        ┌───────────────▼────────────────┐
        │ ci_instances / ci_relations     │
        │ ci_types / ci_attributes        │
        │ ci_change_logs                  │
        └───────────────┬────────────────┘
                        │  asset_service
        ┌───────────────▼────────────────┐
        │ /api/v1/assets/*                │
        └───────────────┬────────────────┘
                        │
   前端「资产中心」：列表 / 详情 / 类型 / 拓扑 / 变更
                        │
        联动：告警详情、主机页、IPAM 网段
```

---

## 四、数据模型

新增 5 张表，全部继承 `Base, TimestampMixin`（与 IPAM 一致），由启动时 `create_all` 自动建表。

### 4.1 `ci_types` — CI 类型

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| id | int | PK | |
| code | varchar(32) | unique, index | 类型编码：server/vm/database/middleware/network_device/app |
| name | varchar(64) | | 中文名：服务器/虚拟机/… |
| icon | varchar(32) | | Element Plus 图标名 |
| identity_attr | varchar(32) | | 身份字段，用于生成 identity_key |
| is_builtin | bool | default true | 内置类型不可删 |
| enabled | bool | default true | |
| sort_order | int | default 0 | 菜单/筛选项排序 |

### 4.2 `ci_attributes` — 属性定义

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| id | int | PK | |
| type_id | int | index | 所属类型 |
| name | varchar(64) | | 字段名，如 `primary_ip` |
| alias | varchar(64) | | 中文别名，如 `主 IP` |
| data_type | varchar(16) | | string/number/bool/date/enum |
| owner | varchar(16) | default `manual` | discovered / manual / both |
| required | bool | default false | |
| unique_flag | bool | default false | 同类型内唯一 |
| enum_options | JSON | default [] | `data_type=enum` 时的可选项 |
| searchable | bool | default false | 是否参与关键字搜索 |
| show_in_list | bool | default false | 是否默认显示为列表列 |
| sort_order | int | default 0 | |
| | | unique(type_id, name) | |

### 4.3 `ci_instances` — CI 实例

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| id | int | PK | |
| type_id | int | index | |
| name | varchar(255) | index | 展示名（冗余，便于搜索） |
| identity_key | varchar(255) | | 身份键（见 4.5） |
| status | varchar(16) | index | in_use / idle / maintenance / missing / retired |
| source | varchar(16) | index | manual / zabbix / vcenter / oneops_import |
| attributes | JSON | | 属性键值对 |
| tags | JSON | default [] | 自由标签 |
| business_system | varchar(128) | index | 所属业务系统 |
| owner | varchar(64) | index | 责任人 |
| environment | varchar(32) | index | prod/staging/dev/office |
| last_synced_at | datetime | nullable | 最近同步时间 |
| sync_source | varchar(16) | default "" | 最近一次同步来源 |
| is_deleted | bool | default false | 软删除 |
| | | unique(type_id, identity_key) | |

索引：`(type_id, status)`、`(business_system, owner)`、`name`。

### 4.4 `ci_relations` — 关系

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| id | int | PK | |
| src_id | int | index | 源 CI |
| dst_id | int | index | 目标 CI |
| relation_type | varchar(32) | index | 见 4.6 |
| confidence | float | default 1.0 | 1.0 人工 / 0.7 IP 匹配 / 0.5 主机名匹配 |
| source | varchar(16) | default manual | manual / inferred |
| remark | varchar(255) | default "" | |
| | | unique(src_id, dst_id, relation_type) | |

### 4.5 `ci_change_logs` — 变更记录

结构对齐 `ip_change_logs`：

| 字段 | 说明 |
| --- | --- |
| ci_id / ci_name / ci_type | 定位 |
| action | create / update / delete / restore / sync / import |
| field / old_value / new_value | 字段级 diff |
| operator | 用户名或 `system:zabbix` / `system:vcenter` |
| detail | 附加说明（同步窗口、导入批次等） |
| created_at | 记录时间 |

索引：`(ci_id, created_at)`、`(action, created_at)`。

---

## 五、内置类型与字段

### 5.1 类型定义

| code | 名称 | identity_attr | 来源 |
| --- | --- | --- | --- |
| server | 服务器 | `hostname` | Zabbix 自动发现 / 手工 / 导入 |
| port_mapping | 网络映射 | `self_ID` | 手工 / 导入 |
| app | 应用 | `app_code` | 手工 / 导入 |
| database | 数据库 | `instance_name` | 手工 / 导入 |
| person | 人员 | `username` | 手工 / 导入 |
| department | 部门 | `bu_name` | 手工 / 导入 |
| domain | 域名 | `D_name` | 手工 / 导入 |

> 虚拟机、中间件、网络设备、资产盘点、部署站点、机房设施 6 类已彻底下线（类型、属性、实例、关系与变更日志一并清理），`RETIRED_TYPE_CODES` 阻止启动时重新播种。

### 5.2 属性清单

**server（服务器）**

| 字段 | 中文 | 类型 | 所有者 | 列表显示 |
| --- | --- | --- | --- | --- |
| hostname | 主机名 | string | discovered | ✅ |
| primary_ip | 主 IP | string | discovered | ✅ |
| os | 操作系统 | string | both | |
| cpu_cores | CPU 核数 | number | discovered | |
| memory_gb | 内存(GB) | number | discovered | |
| disk_gb | 磁盘(GB) | number | both | |
| host_groups | 主机组 | json | discovered | ✅ |
| zabbix_available | Zabbix 可用性 | enum | discovered | ✅ |
| idc | 机房 | string | both | |
| rack | 机柜位置 | string | manual | |
| serial_no | 序列号 | string | both | |
| purchase_date | 采购日期 | date | manual | |
| warranty_end | 保修到期 | date | manual | |

> `idc` / `serial_no` 取自 Zabbix 主机资产清单（inventory）的 `location` / `serialno_a`，因此设为 `both`：人工已填时以人工为准，人工未填时由同步填入。

**vm（虚拟机，已下线）**：类型与数据已删除，仅保留代码常量供历史同步逻辑兼容；`sync_vcenter` 在类型缺失时直接跳过。

**database / app / person / department / port_mapping / domain**：字段以人工维护为主（实例名、数据库类型、主 IP、应用编码、负责人、账号、部门名称、公网/内网端口、域名解析等）。

### 5.3 登记字段优化

- 删除 `oneops_type` / `oneops_alias` / `oneops_raw` / `op_duty` 四个冗余属性及其实例 JSON 数据，登记表只保留业务字段；
- 关键字段设置必填并在服务层校验：数据库（实例名 / 数据库类型 / 主 IP）、应用（应用编码 / 应用名称 / 负责人）、人员（账号 / 姓名）、部门（部门名称）、网络映射（公网 IP / 公网端口）、域名（域名）；
- 数据库类型、SLA 等级、Zabbix 可用性等枚举字段补全下拉选项，避免自由文本不一致；
- 必填规格由 `asset_service.FIELD_SPECS` 统一定义，启动时幂等应用。

### 5.4 导入导出

- `GET /assets/export?type_code=&format=csv|xlsx`：导出当前类型或全部类型的资产，含「名称 / 身份标识 / 状态 / 环境 / 责任人 / 业务系统 / 标签」及全部属性列；CSV 带 UTF-8 BOM，Excel 按类型分 Sheet；属性别名与基础列重名时列名加「类型名-」前缀（如「域名-状态」），导入端可反向识别；以 `= + - @` 开头的值会加 `'` 前缀防止公式注入；
- `POST /assets/import?type_code=&filename=`：接收原始文件体，自动识别 CSV / Excel，按「身份标识」幂等回填，其次按身份属性、名称匹配；带「类型」列（Excel 按 Sheet 名）时按类型分流，否则归入 `type_code` 指定类型；新建记录标记 `source=import`、`sync_source=file`，已有记录保留原 `source`；`discovered` 属性不被导入覆盖；缺少人工必填字段的行跳过并回报；损坏文件返回 400；
- 前端资产列表工具栏提供「导出 CSV / 导出 Excel」「导入」入口，导入前需选定具体资产类型。

---

## 六、自动发现与同步

### 6.1 来源映射

| 来源 | 目标类型 | identity_key | 写入字段 |
| --- | --- | --- | --- |
| Zabbix `host.get`（含 `selectInventory`） | server | `host`（技术主机名） | hostname / primary_ip / host_groups / zabbix_available / os / idc / serial_no |
| vCenter `list_vms` | vm | `mor` | guest_ip / guest_hostname / power_state / guest_os / num_cpu / memory_mb / resource_pool / esxi_host |
| IPAM `subnets` / `vlans` | **不复制** | — | 拓扑中按 `primary_ip` 反查生成虚拟节点 |
| OneOps | 内置类型 + 少量自定义类型 | `oneops:<类型>:<唯一键>` | 一次性导入，脚本 `backend/scripts/import_oneops.py`（见 6.5） |

**为什么 IPAM 不复制**：网段已由 IPAM 管理且每天扫描，复制进 CI 会产生两份真相。拓扑查询时按 `primary_ip` 落在哪个 CIDR 动态生成"网段节点"，展示为虚线框即可。

### 6.2 同步算法

```python
async def sync_source(db, source: str, run_started_at):
    items = await fetch_items(source)          # Zabbix / vCenter
    seen_keys = set()
    for item in items:
        key = build_identity(source, item)      # host / mor
        seen_keys.add(key)
        ci = await get_ci(db, type_code, key)
        if ci is None:
            ci = create_ci(...)                 # 写 ci_change_logs(action=sync, create)
        elif ci.source == "manual":
            merge_missing_only(ci, item)        # 只填空白字段
        else:
            diff_update(ci, item)               # 只覆盖 discovered 字段
        ci.last_synced_at = now
        ci.sync_source = source
        if ci.status == "missing":
            ci.status = "in_use"                # 重新出现则恢复
    # 本轮未出现：标记失联，不删除
    await mark_missing(db, type_code, source, before=run_started_at)
    await infer_relations(db)
```

关键点：

- **不覆盖人工字段**：`owner=manual` 的属性永远不写；`both` 仅在值为空时写。
- **失联不删**：`status='missing'`，页面上灰显并提供"清理"入口（需人工确认）。
- **幂等**：重复同步不产生重复 CI、不产生无实质变化的审计记录。
- **失败隔离**：单个来源失败不影响其他来源，返回各来源结果。

### 6.3 调度

在 `app/main.py` lifespan 中新增循环，与现有两个后台任务并列：

```python
async def _asset_sync_loop() -> None:
    # 北京时间每日 03:00（错开 IPAM 的 02:00）
    ...
```

同时提供 `POST /api/v1/assets/sync?source=all|zabbix|vcenter` 手动触发，页面「立即同步」按钮调用。

### 6.4 交叉关联（自动推断）

| 规则 | 关系 | 置信度 |
| --- | --- | --- |
| `vm.guest_ip == server.primary_ip` | same_asset | 0.7 |
| `vm.guest_hostname` 去域名后缀、小写后 `== server.hostname` | same_asset | 0.5 |
| `app` 人工挂 `runs_on` → server/vm | runs_on | 1.0（手工） |

推断只新增 `source=inferred` 的关系，不删除手工关系；界面上以虚线/浅色区分，可"采纳"（转 manual）或忽略。

### 6.5 OneOps 存量导入

脚本：`backend/scripts/import_oneops.py`（容器内执行：`docker exec -w /app <backend容器> python scripts_import.py`）。

```bash
python scripts/import_oneops.py --dry-run           # 只统计，不落库
python scripts/import_oneops.py                     # 正式导入（可重复执行，按 identity_key 幂等）
python scripts/import_oneops.py --only ORACLE,mssql # 仅导入指定 OneOps 类型
python scripts/import_oneops.py --reset             # 先清除上次导入的数据再导
```

实现要点：

- OneOps 搜索接口的 `ci_type` 参数不生效，按 Lucene `q=_type:<ci_types.id>` 过滤后分页拉取；
- `identity_key = oneops:<OneOps类型>:<唯一键>`，重复执行只回填不新建（`source=import`、`sync_source=oneops`）；
- 每条记录写一条 `action=import` 的变更审计；
- 未单独建属性的字段统一收进 `oneops_raw`(JSON)，保证不丢数据。

类型映射：

| OneOps 类型 | 目标类型 | 备注 |
| --- | --- | --- |
| server / feiliservers | server | 物理服务器 |
| yewu_vserver | vm | 业务虚拟机（与 vCenter 无重叠） |
| switch / firewall | network_device | 交换机 / 防火墙 |
| ORACLE / OA_ORAClE / feiliOracle | database | db_type=Oracle |
| mssql / OA_MSSQL / FELIKS_MSSQL | database | db_type=MSSQL |
| mysql / OA_Mysql / Redis / Redis_conn | database | MySQL / Redis |
| nginx | middleware | middleware_type=Nginx |
| app_ex | app | 应用模块 |
| employee | person（自定义） | 人员 |
| bu | department（自定义） | 部门 |
| internet_resources / OA_network | port_mapping（自定义） | 公网端口映射 |
| domain_name | domain（自定义） | 域名 |
| zichan | asset_inventory（自定义） | 资产盘点 |
| deployed_website | deploy_site（自定义） | 部署站点 |
| dcim_idc / dcim_server_room / dcim_rack | idc_facility（自定义） | 数据中心 / 机房 / 机柜 |

跳过：`oa_vserver`（265 台中约 240 台已由 vCenter 发现，避免重复）；`ipam_scope` / `ipam_subnet` / `ipam_address` / `DHCP` / `PC_MAC`（与系统 IPAM 重叠）；`Exception`（工单，非资产）。

首次导入结果：新增 1691 条（含数据库 239、中间件 149、网络设备 22、应用 251、人员 249、部门 27、公网端口映射 192、域名 76、资产盘点 123、部署站点 84、机房设施 5、服务器 87、虚拟机 187），与原有 447 条自动发现数据共存，总计 2138 条。

---

## 七、API 设计

统一前缀 `/api/v1/assets`，全部需登录（沿用 `get_current_user`）。

### 7.1 类型与属性

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/types` | 类型列表（含实例数） |
| POST | `/types` | 新建自定义类型（内置类型已预置） |
| PUT | `/types/{id}` | 改名/图标/启用 |
| DELETE | `/types/{id}` | 仅自定义类型可删，且需无实例 |
| GET | `/types/{id}/attributes` | 属性定义 |
| POST | `/types/{id}/attributes` | 新增属性 |
| PUT | `/attributes/{id}` | 修改别名/排序/必填 |
| DELETE | `/attributes/{id}` | 删除自定义属性（不删已存值） |

### 7.2 实例

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/instances` | 分页 + 筛选：type_code / keyword / status / owner / business_system / environment / tag / cidr |
| POST | `/instances` | 新建，自动写审计 |
| GET | `/instances/{id}` | 详情（含属性、关系、最近 20 条变更） |
| PUT | `/instances/{id}` | 编辑（字段级 diff 写审计） |
| DELETE | `/instances/{id}` | 软删除 |
| POST | `/instances/{id}/restore` | 恢复已删除实例 |
| POST | `/instances/bulk` | 批量改 status/owner/business_system |
| GET | `/lookup` | 按 ip / hostname / keyword 反查，返回命中项并附 `match_type`（ip / identity / name / hostname / fuzzy）与 `match_score`，按匹配度降序 |

> `cidr` 筛选按资产主 IP 落在给定 IPv4 网段内判定（分页前过滤），供 IPAM 网段联动使用。

### 7.3 关系与拓扑

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/instances/{id}/relations` | 该 CI 的所有关系（区分入/出） |
| POST | `/relations` | 手工建立关系 |
| DELETE | `/relations/{id}` | 删除 |
| POST | `/relations/{id}/adopt` | 推断关系转为人工确认 |
| GET | `/graph` | 参数 `root_id`、`depth`（默认 1，最大 2） |

### 7.4 同步、统计、变更

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/sync` | 手动触发同步（`source` = all / zabbix / vcenter），返回各来源 created/updated/missing |
| GET | `/stats` | 各类型数量、状态分布、缺失数、待确认推断关系数 |
| GET | `/subnet-assets` | 各 IPAM 网段内的资产数量（按主 IP 落在 CIDR 内实时统计，不复制 IPAM 数据） |
| GET | `/changes` | 全局变更记录（分页 + 筛选） |

> OneOps 存量导入已通过脚本实现（见 6.5）；CSV 导入导出仍待后续迭代；`/sync/status` 目前通过 `/stats` 的 `last_synced_at` 体现。

### 7.5 响应约定

- 列表统一 `{total, page, page_size, items}`；
- 实例输出统一补全 `type_code`、`type_name`、`attr_labels`（字段名→中文别名），前端不再自行拼别名；
- 错误沿用 `BizError`（code + message），与 IPAM 一致。

---

## 八、后端代码结构

新增文件（与现有分层完全对齐）：

```
backend/app/
├── models/asset.py                 # 5 张表
├── schemas/asset.py                # Pydantic 出入参
├── services/
│   ├── asset_service.py            # CRUD、筛选、关系、统计、审计
│   ├── asset_sync_service.py       # Zabbix/vCenter 发现与推断
│   └── asset_import_service.py     # OneOps / CSV 导入
└── api/v1/assets.py                # 路由聚合
```

改动文件：

| 文件 | 改动 |
| --- | --- |
| [models/constants.py](file:///data/ops/backend/app/models/constants.py) | 新增 CI 类型常量、关系类型常量、状态常量 |
| [api/v1/__init__.py](file:///data/ops/backend/app/api/v1/__init__.py) | 注册 `assets.router` |
| [main.py](file:///data/ops/backend/app/main.py) | 新增 `_asset_sync_loop` + lifespan 注册/取消 |
| [core/database.py](file:///data/ops/backend/app/core/database.py) | 无需改动（`create_all` 自动建表） |
| [services/zabbix_service.py](file:///data/ops/backend/app/services/zabbix_service.py) | 复用 `query_hosts_overview`，无需新增 |
| [services/vmware_service.py](file:///data/ops/backend/app/services/vmware_service.py) | 复用 `list_vms_safe`，无需新增 |

内置类型初始化：`asset_service.ensure_builtin_types(db)` 在 lifespan 启动时调用，**幂等**写入 6 个类型与默认属性（已有则跳过），与「启动播种管理员」同模式。

---

## 九、前端设计

### 9.1 路由与菜单

将现有顶层 `cmdb` 升级为一级菜单「资产中心」，含 4 个子页：

| 路径 | 名称 | 说明 |
| --- | --- | --- |
| `/assets` | 资产列表 | 默认页，类型切换 + 筛选 + 表格 |
| `/assets/types` | 类型与属性 | 管理员维护自定义属性 |
| `/assets/topology` | 关系拓扑 | 全屏关系图 + 一跳展开 |
| `/assets/changes` | 变更记录 | 全局审计流水 |

旧 `/cmdb` 保留路由重定向到 `/assets`，避免书签失效。

### 9.2 资产列表页

```
┌ 类型页签：服务器(164) 虚拟机(212) 数据库(8) 中间件(15) 网络设备(30) 应用(24) ┐
├ 筛选：关键字 | 状态 | 责任人 | 业务系统 | 环境 | [同步] [导入] [导出] [新建] ┤
├ 表格：名称 | 类型 | 关键属性(动态列) | 状态 | 责任人 | 业务系统 | 来源 | 操作 ┤
└ 分页                                                                          ┘
```

- 动态列由 `/types/{id}/attributes` 中 `show_in_list=true` 的属性生成，列名用 `alias`；
- 列宽/顺序复用 [VMsView.vue](file:///data/ops/frontend/src/views/virtualization/VMsView.vue) 的 localStorage 持久化方案；
- 「来源」列用标签区分：同步（蓝）/ 手工（绿）/ 导入（灰）；
- 行内「详情」打开抽屉：基本信息 + 属性分组 + 关系列表 + 最近变更。

### 9.3 关系拓扑页

- 顶部选择根节点（支持按名称/IP 搜索）；
- ECharts `graph` 力导向图，按类型着色、按关系类型着色边；
- 默认 `depth=1`，双击节点展开下一跳（调用 `/graph`），最多 2 层防卡顿；
- 推断关系用虚线边 + 悬浮提示"推断，置信度 0.7，可采纳"。

### 9.4 新增前端文件

```
frontend/src/views/assets/
├── AssetListView.vue        # 列表 + 详情抽屉 + 新建/编辑弹窗
├── AssetTypeView.vue        # 类型与属性维护
├── AssetTopologyView.vue    # 关系拓扑
└── AssetChangeView.vue      # 变更记录
frontend/src/components/
└── AssetPicker.vue          # 选 CI 的远程搜索下拉（建关系时复用）
```

---

## 十、与现有模块联动

| 位置 | 联动 |
| --- | --- |
| 告警详情 [AlertDetailView.vue](file:///data/ops/frontend/src/views/alerts/AlertDetailView.vue) | 新增「所属资产」卡片：用 `host_ip` 调 `/assets/lookup`，显示 CI 名称、业务系统、责任人、环境 |
| 主机页 [HostsView.vue](file:///data/ops/frontend/src/views/monitoring/HostsView.vue) | 行点击 → `/assets?type=server&keyword=<host>` |
| IPAM 网段卡片 | 显示"该网段关联资产 N 个"（按 `primary_ip` 落在 CIDR 内统计） |
| 仪表盘 | 「集成运行状态」旁增加"资产总数/失联数/待确认关系"三行小结（不新增卡片，避免页面上移） |

---

## 十一、权限与审计

- 当前系统只有登录态、无角色字段，本方案**不引入 RBAC**：所有接口需登录，写操作（新建/编辑/删除/类型管理/导入）同样仅要求登录。
- 审计在下一次 RBAC 落地时可按 `operator` 字段做追溯（`ci_change_logs.operator` 已记录用户名）。
- 同步操作记录为 `system:zabbix` / `system:vcenter`，与人工操作可区分。

---

## 十二、OneOps 存量迁移

### 迁移映射

| OneOps CI 类型 | 内置类型 | 说明 |
| --- | --- | --- |
| 物理服务器类 | server | `private_ip` → primary_ip，`sn` → serial_no |
| 虚拟机类 | vm | `vserver_name` → name |
| 数据库 / 中间件 / 网络设备 | 同名类型 | 字段一对一映射 |
| 无法映射的类型 | app（或自定义） | 原 JSON 存入 `attributes._legacy` |

### 步骤

1. 新增脚本 `backend/scripts/import_oneops.py`：读取现有集成配置 → 分页拉全量 CI → 按映射写 `ci_instances`（`source=oneops_import`）；
2. 属性别名自动生成为 `ci_attributes`（`owner=manual`），保留中文字段名；
3. 导入结果输出：成功/跳过/冲突清单，导出为 CSV 供人工核对；
4. 前端页面上线后，OneOps 集成配置改标注「仅导入用」，保留一个版本后删除 `integrations/cmdb`。

### 冲突处理

- 同一 `identity_key` 已存在（例如服务器已由 Zabbix 发现）→ 不新建，只回填 `manual` 字段；
- 差异字段记录到 `ci_change_logs`（`action=import`），便于回溯。

---

## 十三、性能与索引

| 关注点 | 方案 |
| --- | --- |
| 列表分页 | 默认 50，最大 200；`(type_id, status)` 复合索引 |
| 关键字搜索 | 搜 `name` / `identity_key` + `searchable` 属性；属性搜索用 `CAST(attributes AS TEXT) LIKE`，10k 量级足够 |
| 审计膨胀 | `ci_change_logs` 按 `(ci_id, created_at)` 索引；同步产生的无差异更新不写记录 |
| 同步开销 | Zabbix 一次 `host.get`、vCenter 一次 `list_vms`（现有实现），全量内存 diff，不做逐条查询 |
| 拓扑 | 单次最多 2 层、单层最多 200 节点，超出提示缩小范围 |

---

## 十四、实施里程碑

| 里程碑 | 内容 | 产出 | 状态 |
| --- | --- | --- | --- |
| **M1 数据底座** | 5 张表 + 内置类型播种 + CRUD 接口 + 列表/详情页 | 可手工建资产 | ✅ 0.4.0 已交付 |
| **M2 自动发现** | Zabbix / vCenter 同步 + 字段所有权 + 失联标记 + 手动/定时触发 | 资产自动灌满 | ✅ 0.4.0 已交付 |
| **M3 关系与拓扑** | 关系 CRUD + 推断 + 关系图 + 联动告警详情 / 主机页 / IPAM / 仪表盘 | 有业务上下文 | ✅ 0.4.0 已交付 |
| **M4 迁移与切换** | OneOps 导入 + 类型属性管理 + 变更页 + 下线旧 CMDB 窗口 | 替代完成 | ✅ 0.4.0 已交付；OneOps 存量导入已执行（1691 条，见 6.5） |

每个里程碑均可独立上线，M1 后系统即具备可用资产台账。

---

## 十五、测试计划

| 层 | 用例要点 |
| --- | --- |
| 单元 | 字段所有权合并（discovered/manual/both）、identity_key 生成、diff 产出审计、推断关系置信度 |
| 接口 | CRUD 全流程、唯一键冲突、软删除后查询、批量改字段、lookup 命中/未命中、分页筛选 |
| 同步 | mock Zabbix/vCenter：新增/更新/失联/恢复/人工字段不被覆盖/幂等重跑 |
| 导入 | 字段映射正确、重复 identity 只回填不新建、非法行跳过并回报（脚本已实现，纯函数单测待补） |
| 前端 | 构建零错误；列表动态列随类型切换；拓扑展开不重叠；详情抽屉数据完整 |

实际落地：`backend/tests/test_assets.py` 共 52 个用例，覆盖类型/属性/实例/关系/同步/反查/网段归属/API 鉴权，以及导入分流、必填语义、发现字段保护、来源保留、标签拆分、导出列去重与 CSV/Excel 往返；后端测试总数由 155 增至 179，全部通过；前端 `npm run build` 零错误。

---

## 十六、风险与对策

| 风险 | 影响 | 对策 |
| --- | --- | --- |
| 范围失控（想做成通用 CMDB） | 工期与复杂度翻倍 | 硬性约束：6 个内置类型、每类 ≤10 自定义属性 |
| 资产无人维护 | 数据逐渐失真 | 自动发现兜底；页面显示"最近同步时间"，超过 7 天标黄 |
| Zabbix / vCenter 不可用 | 同步失败 | 失败隔离，保留上次数据并记录 `sync/status` 错误 |
| 推断关系误报 | 拓扑失真 | 置信度分级、虚线展示、需人工采纳才转正 |
| IPAM 与 CI 双份数据 | 数据打架 | 不复制网段，拓扑按 IP 反查动态生成 |
| OneOps 下线过早 | 存量数据丢失 | 先导入并核对，保留旧只读入口一个版本 |

---

## 十七、验收标准

1. 「资产中心」可完成：按类型浏览、关键字/状态/责任人筛选、新建→编辑→软删除全流程；
2. 每日自动同步后，服务器数量与 Zabbix 主机数一致（±失联），虚拟机数量与 vCenter 一致；
3. 人工维护的机房、机柜、序列号在同一 CI 多次同步后**不被覆盖**；
4. 告警详情能显示该 IP 对应的资产名称、业务系统、责任人；
5. 拓扑页可展示应用 → 服务器 → 虚拟机的一跳关系，推断关系有明确标识；
6. 全局变更记录可按 CI、操作人、动作筛选；
7. OneOps 存量数据导入后核对无遗漏，旧 `/cmdb` 路径仍可访问（重定向）；
8. 后端测试全绿，前端构建零错误。
