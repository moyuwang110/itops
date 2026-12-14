# MYOPS 运维平台

> 将「**告警接收 → 指标与日志上下文聚合 → AI 根因分析 → 报告沉淀 → IM 通知**」链路自动化，缩短 MTTR，减少运维人员在多平台间切换排查的成本。

- **后端**：Python 3.11 + FastAPI（异步） + SQLAlchemy 2.0
- **前端**：Vue 3 + Vite + Element Plus + ECharts
- **存储**：SQLite 默认零配置，可一键切换 PostgreSQL
- **部署**：Docker Compose 一键启动
- **版本**：0.4.0

---

## 功能特性

| 模块 | 能力 |
| --- | --- |
| 告警接入 | Zabbix Webhook 接收（独立 Token 校验），按 `event_id` 幂等去重；恢复报文不覆盖 problem 原始报文；定时任务每 60 秒同步当前未恢复问题到本地库；告警列表含**主机 IP**列，Webhook 自动解析 IP 字段 |
| 仪表盘 | 24 小时告警统计 + 分析成功率 + 最新告警 + 集成状态；**CPU / 内存 / 磁盘使用率 TOP5 主机**横向柱状图；**24 小时告警趋势折线**（全部 / 未恢复 / 已恢复）；主机可用性统计卡片 |
| 监控大屏 | **面向领导的 Zabbix 监控态势大屏** `/#/screen`（无侧边栏、流式自适应）；只统计一般严重及以上告警；核心区为「近 7 天告警周趋势」堆叠面积（总量边框线 + 严重+灾难红层 + 一般严重黄层）+ 级别周分布 + 24h 小时趋势；右侧辅助趋势：主机活跃度周趋势、告警恢复率周趋势（带 90% 目标线）、资源 TOP5 主机圆弧、最新告警 5 条；30 秒自动刷新 |
| 监控中心 | 菜单含 **Zabbix 主机 / 服务器运行分析 / 监控项查询 / 未恢复问题 / Vcenter**；Zabbix 主机/监控项/历史(`history`)/趋势(`trend`)/当前问题查询；**主机概览页**（主机组、Agent 可用性、CPU / 内存 / 磁盘使用率进度条）；**服务器运行分析**：自定义时间范围（快捷 近1小时/24小时/7天/30天），**支持多主机批量查询（上限10台，按页签展示）**，拉取 CPU / 内存 / 磁盘空间 / 磁盘 IO / 网络带宽 / 进程数指标，清洗聚合、异常归纳（阈值 + 尖峰检测）、数据缺口检测，趋势图带阈值线与异常点标记，支持 **Excel / HTML / PDF 三种导出**（Excel 含总览+每主机4 Sheet；HTML/PDF 为内联 SVG 图表的精美排版报告，PDF 走浏览器打印另存） |
| 报表中心 | 菜单含 **报表输出** 与 **服务器运行分析**（原监控中心下，路由迁至 `/report-output/runtime`，旧地址自动跳转）；**报表输出**：Zabbix 报表（自定义时间范围：告警总数 / 未恢复 / 已恢复 / 严重+灾难、每日趋势、级别分布、主机 TOP10、告警明细）与 MYOPS 报表（告警接入、AI 分析、资产、IPAM、集成运行概览），均支持 **CSV 导出**（Excel 中文不乱码）；**服务器运行分析**：多主机批量查询（上限10台）、CPU / 内存 / 磁盘空间 / 磁盘 IO / 网络带宽 / 进程数指标分析与异常归纳，支持 **Excel / HTML / PDF 三种导出** |
| 日志聚合 | OpenObserve 统一查询（日志流可选、字段映射可配），输出归一化结构（时间戳/主机/来源/级别/消息） |
| AI 根因分析 | MiniMax / DeepSeek / 豆包 / 通义千问 四供应商降级链；聚合告警+指标+日志上下文；结构化报告（根因/证据链/影响/处置/预防）；JSON 解析失败自动修复重试 |
| 自动处置 | **Runbook 白名单 + 人工确认**：Ping / 重启 Zabbix Agent / 清理临时文件 / 重启服务；AI 处置建议关键词推荐，生成执行计划 → 二次确认 → 调用 Zabbix `script.execute` 执行；执行记录（含操作人、目标主机、结果）落库审计；未配置脚本自动禁用 |
| 分析触发 | 告警到达按开关自动入队；界面手动/重新触发；**后台异步执行**，界面轮询状态（pending/processing/success/failed） |
| 通知推送 | 飞书 interactive 卡片 + 企业微信 markdown，支持签名校验；自动或手动推送，超长自动截断并附报告链接 |
| VMware 集成 | vCenter 虚拟机清单（电源状态 / OS / CPU / 内存 / 资源池）；**告警工作台 VMware 虚拟机信息卡片**（按主机 IP / 主机名自动匹配）；**Vcenter**（原虚拟机管理）页面支持**列宽可调 + 列拖拽排序**（Sortable.js，持久化 localStorage） |
| 资产中心（内置 CMDB） | 6 类内置 CI（服务器 / 虚拟机 / 数据库 / 中间件 / 网络设备 / 应用）+ 有限自定义属性；**Zabbix / vCenter 自动发现**（每天 03:00 自动同步，也可手动触发）；**字段所有权隔离**（`discovered` / `manual` / `both`，人工填写的机房 / 机柜 / 序列号不会被同步冲掉）；**失联不删除**（源中消失标记 `missing`）；CI 实例 CRUD + 软删除恢复 + 批量改字段；**关系管理**（手工挂关系 + 自动推断 `same_asset` + 一键采纳）与**关系拓扑图**（1~2 跳力导向图）；**字段级变更审计**；与告警详情 / 主机页 / IPAM 网段 / 仪表盘联动 |
| IPAM 地址管理 | VLAN CRUD（ID 1–4094 校验）、网段 CRUD（CIDR / 网关 / 用途 / VLAN 关联 / 自动扫描开关）、IP 地址扫描入库 + 手工登记 / 释放、**冲突检测**（MAC 重复、已登记但扫描未在线）、**每日自动扫描**（北京时间 02:00）、变更记录时间线；冲突 IP 页面头部红色告警条；网段卡片显示**关联资产数**（按资产主 IP 落在 CIDR 内实时统计） |
| Web 工作台 | 告警详情同屏集成 VMware 虚拟机信息、指标趋势图（ECharts + 告警时刻 markLine）、相关日志、AI 结论、通知时间线；亮/暗/跟随系统三态主题；响应式布局 |
| 安全 | 第三方凭据 Fernet 加密存储；接口脱敏；JWT 登出黑名单落库；默认密钥/口令**启动强校验**（生产模式未更换拒绝启动）；登录接口滑动窗口频率限制 |

---

## 技术栈

**后端**

| 类别 | 技术 |
| --- | --- |
| 框架 | FastAPI + Uvicorn |
| ORM | SQLAlchemy 2.0（async） |
| 数据库 | SQLite（aiosqlite）/ PostgreSQL（asyncpg） |
| 鉴权 | python-jose（JWT）+ httpOnly Cookie |
| 加密 | cryptography（Fernet） |
| HTTP 客户端 | httpx（共享连接池，按 verify_ssl 分组） |
| Zabbix 适配器 | 原生 JSON-RPC（兼容 6.0 / 7.0 / 8.0，7.0+ 自动改用 Bearer 头认证） |
| VMware 适配器 | pyvmomi |
| 测试 | pytest + pytest-asyncio + anyio |

**前端**

| 类别 | 技术 |
| --- | --- |
| 框架 | Vue 3 + Vite |
| UI | Element Plus |
| 状态 | Pinia |
| 路由 | Vue Router 4 |
| 图表 | ECharts 5 |
| HTTP | axios |
| 拖拽 | Sortable.js |

---

## 项目结构

```
.
├── backend/
│   ├── app/
│   │   ├── api/v1/          # REST 接口（auth/configs/zabbix/ipam/webhooks/alerts/reports/logs/dashboard/vmware/assets）
│   │   ├── core/            # config / database / security(Fernet+JWT) / exceptions / timeutil / rate_limit
│   │   ├── integrations/    # 外部适配器：zabbix / llm(4家) / logs(3家) / notify(飞书+企微) / vmware
│   │   ├── models/          # SQLAlchemy 模型（alert/report/config/revoked_token/agent/ipam/asset 五张表）
│   │   ├── schemas/         # Pydantic 请求/响应
│   │   ├── services/        # 业务逻辑（alert/alert_sync/alert_noise/analysis/llm/log/metric/notify/report/config/prompt_builder/zabbix/ipam/network_tool/vmware/asset/asset_sync）
│   │   └── main.py          # 应用入口（含启动回收 processing 任务、清理过期黑名单、Zabbix 告警同步后台循环、IPAM 每日扫描后台循环、资产每日同步后台循环 + 内置类型播种）
│   ├── tests/               # pytest 单元测试（167 个）
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── views/           # Login / Dashboard / AlertList / AlertDetail(工作台) / Monitoring / Hosts / Problems / Logs / Reports / Settings / Agents / VMs / IPAM / DhcpInfo
│   │   │   └── assets/      # AssetList / AssetType / AssetTopology / AssetChange（资产中心四页面）
│   │   ├── layouts/         # MainLayout（折叠侧栏 + 响应式抽屉）
│   │   ├── stores/          # auth / theme（三态）
│   │   ├── utils/           # api（axios 拦截器+401 处理+withCredentials）/ format（级别映射与时间格式化）
│   │   └── components/      # EChart（监听 isDark 重绘）/ AlertTable（告警列表与已恢复告警共用表格）
│   ├── nginx.conf           # SPA + /api 反代（proxy_read_timeout 120s）
│   └── Dockerfile           # node22 → nginx 多阶段
├── docs/
│   └── cmdb-design.md       # 内置资产中心（CMDB）详细设计
├── .env.example             # 环境变量模板（含默认密钥强校验说明）
├── docker-compose.yml       # 一键部署（含可选 postgres profile）
├── LICENSE                  # Mozilla Public License 2.0
└── DEPLOY.md                # 详细部署与运维指引
```

---

## 快速开始

### Docker Compose（推荐）

```bash
cd itops
cp .env.example .env
# 编辑 .env，必须修改以下三项（REQUIRE_SECURE_SECRETS=true 时未修改会拒绝启动）：
#   ADMIN_PASSWORD   管理员初始密码
#   JWT_SECRET_KEY   openssl rand -hex 32
#   FERNET_KEY       python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"
docker compose up -d --build
```

访问 `http://<服务器IP>:8080`，使用 `admin` 与 `.env` 中的密码登录。

可选内置日志平台 OpenObserve（默认端口 5080，账号密码可用 `ZO_ROOT_USER_EMAIL` / `ZO_ROOT_USER_PASSWORD` 覆盖）：

```bash
docker compose --profile logs up -d openobserve
```

启动后在「系统配置 → 日志平台」新增 OpenObserve，填写地址（容器内为 `http://openobserve:5080`）、组织、日志流与只读账号即可查询。

> 完整配置顺序、PostgreSQL 切换、本地开发、运维说明见 [DEPLOY.md](./DEPLOY.md)。

### 本地开发

```bash
# 后端
cd backend
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest                  # 167 passed
.venv/bin/python -m uvicorn app.main:app --reload --port 8010

# 前端
cd frontend
npm install
npm run dev                                  # http://localhost:5173，自动代理 /api → 8010
npm run build
```

---

## API 一览

所有业务接口（除登录与 Zabbix Webhook 外）均需在请求头携带 `Authorization: Bearer <JWT>`；0.2.0 起也支持 httpOnly Cookie 鉴权。基础路径 `/api/v1`。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/auth/login` | 管理员登录，返回 JWT + 设置 httpOnly Cookie |
| GET | `/auth/me` | 当前登录用户 |
| POST | `/auth/logout` | 退出登录（令牌入黑名单 + 清除 Cookie） |
| PUT | `/auth/profile` | 修改管理员用户名与头像 |
| PUT | `/auth/password` | 修改管理员密码（需验证原密码） |
| GET/POST/PUT/DELETE | `/configs` | 集成配置 CRUD（密钥加密+脱敏） |
| GET/PUT | `/configs/system` | 系统设置（自动分析开关、取数窗口、日志关键词、自动推送渠道） |
| GET | `/zabbix/hosts` `/zabbix/hosts-overview` `/zabbix/items` `/zabbix/history` `/zabbix/trend` `/zabbix/problems` | Zabbix 监控数据查询；`hosts-overview` 含主机组、Agent 可用性、CPU / 内存 / 磁盘使用率 |
| POST | `/webhooks/zabbix` | 接收 Zabbix 告警报文（独立 Token，不走 JWT） |
| GET | `/alerts` `/alerts/{id}` | 告警列表（筛选/分页/按 IP 搜索）、详情（含报告/通知记录/VMware 联动） |
| POST | `/alerts/{id}/analyze` | 手动触发/重新分析（后台异步，返回 `queued`，可选 `agent_id`） |
| POST | `/alerts/{id}/acknowledge` | 确认（忽略）单条告警 |
| POST | `/alerts/acknowledge-batch` | 批量确认告警 |
| GET | `/alerts/{id}/vmware` | 告警关联 VMware 虚拟机信息（按 host_ip / host 匹配 vCenter VM） |
| GET | `/reports` `/reports/{id}` `/reports/{id}/export` | 报告列表（支持时间/级别/关键词筛选）、详情、Markdown 导出 |
| POST | `/reports/{id}/notify` | 手动推送报告到通知渠道 |
| GET | `/report-output/zabbix` `/report-output/zabbix/export` | Zabbix 报表（自定义 `start`/`end`，最长 366 天）与 CSV 导出 |
| GET | `/report-output/itops` `/report-output/itops/export` | MYOPS 运维报表与 CSV 导出 |
| GET | `/logs/platforms` `/logs/query` | 已启用日志平台列表、统一日志查询 |
| GET | `/dashboard/summary` | 24h 告警统计、分析成功率、集成状态、**24h 告警趋势**（每小时 total/problem/resolved） |
| GET | `/dashboard/host-usage` | **主机资源 TOP5**（CPU / 内存 / 磁盘使用率 + 主机可用性统计） |
| GET/POST/PUT/DELETE | `/ipam/vlans` | VLAN CRUD |
| GET/POST/PUT/DELETE | `/ipam/subnets` | 网段 CRUD；`POST /subnets/{id}/scan` 立即扫描 |
| GET | `/ipam/addresses` | 网段内 IP 地址列表（支持状态 / 关键词 / 仅冲突筛选） |
| POST | `/ipam/addresses/assign` | 手工登记 / 分配 IP |
| POST | `/ipam/addresses/{id}/release` | 释放手工登记 |
| GET | `/ipam/conflicts` | 冲突 IP 地址列表 |
| GET | `/ipam/changelogs` | IP 变更记录（分页） |
| GET | `/vmware/vms` | vCenter 虚拟机清单 |
| GET/POST/PUT/DELETE | `/assets/types` | CI 类型 CRUD（内置类型不可删，有实例的自定义类型不可删） |
| GET/POST | `/assets/types/{id}/attributes` | 属性定义列表 / 新增属性（每类最多 10 个人工自定义属性） |
| PUT/DELETE | `/assets/attributes/{id}` | 修改 / 删除属性定义 |
| GET/POST | `/assets/instances` | CI 实例列表（类型 / 关键字 / 状态 / 责任人 / 业务系统 / 环境 / 标签 / 网段 CIDR 筛选 + 分页）、新建 |
| GET/PUT/DELETE | `/assets/instances/{id}` | 实例详情 / 编辑（字段级 diff 写审计）/ 软删除 |
| POST | `/assets/instances/{id}/restore` | 恢复已删除实例 |
| POST | `/assets/instances/bulk` | 批量修改实例字段 |
| GET | `/assets/lookup` | 按 IP / 主机名反查资产（带匹配方式与匹配度） |
| GET | `/assets/instances/{id}/relations` | 某资产的全部关系（区分入向 / 出向） |
| POST/DELETE | `/assets/relations` `/assets/relations/{id}` | 建立 / 删除关系 |
| POST | `/assets/relations/{id}/adopt` | 推断关系转为人工确认 |
| GET | `/assets/graph` | 关系拓扑图（`root_id` + `depth` 1~2，上限 200 节点） |
| POST | `/assets/sync` | 立即执行自动发现同步（`source` = all / zabbix / vcenter） |
| GET | `/assets/stats` | 资产统计（各类型数量、状态分布、失联数、待确认关系数） |
| GET | `/assets/subnet-assets` | 各 IPAM 网段内的资产数量 |
| GET | `/assets/changes` | 全局变更记录（分页 + 关键字 / 动作 / 操作人筛选） |
| POST | `/network-tools/scan` | 地址扫描 |
| GET | `/health` `/healthz` | 健康检查 |

> 接口完整结构可在本地以 `ENABLE_DOCS=true` 启动后访问 `/docs`（Swagger UI）。生产模板默认 `ENABLE_DOCS=false`。

---

## 分析工作流

```
Zabbix 告警 Webhook
        │
        ▼
  幂等入库（按 event_id 去重，同时解析 host_ip）
        │
        ├── auto_analysis=true ──► 后台异步 submit_analysis
        └── auto_analysis=false ─► 等待界面手动触发
                                         │
                                         ▼
                          ┌───────────────────────────────┐
                          │  1. 指标上下文（Zabbix 历史/趋势）│
                          │  2. 日志上下文（多平台 OR 检索）  │
                          │  3. VMware 虚拟机信息（如已配置） │
                          │  4. LLM 根因分析（主供应商→降级） │
                          │  5. 结构化报告落库 + Markdown    │
                          └───────────────────────────────┘
                                         │
                        ┌────────────────┴────────────────┐
                        ▼                                 ▼
                  分析成功 (success)                 分析失败 (failed，可重试)
                        │
                        ▼
              auto_notify_channels 已配置 ──► 飞书/企微推送卡片
```

- 主供应商超时/失败时按优先级自动降级到备用供应商；全部失败置 `failed` 并保留错误信息。
- LLM 返回的 JSON 解析失败时自动发起一次修复重试。
- 服务重启时会把上次崩溃停留在 `processing` 的告警重置为 `pending`，避免永久卡死。

---

## IPAM 工作流

```
创建 VLAN（可选）
        │
        ▼
创建网段（CIDR + 网关 + 自动扫描开关）
        │
        ├─► 立即扫描 ─► 调用 network_tool_service.scan_addresses
        │                  │
        │                  ▼
        │              IP 地址入库（自动状态：used/free/unknown）
        │                  │
        │                  ├─► _detect_conflicts（MAC 重复 / 已登记但未在线）
        │                  └─► refresh_subnet_stats（统计缓存更新）
        │
        └─► 每日 02:00 自动扫描（启用 auto_scan 的网段）

手工登记 IP
        │
        ▼
  addresses/assign（指定责任人/用途/备注）
        │
        ├─► source = manual
        ├─► 扫描若发现在线 → status = used（覆盖 reserved）
        └─► 扫描若未发现在线 → status = free，_detect_conflicts 标记冲突
```

---

## 资产中心工作流

```
Zabbix 主机 / vCenter 虚拟机
        │
        ▼
  每日 03:00 自动同步（或在资产列表页点「立即同步」）
        │
        ├─► upsert by identity_key
        │     Zabbix → server（identity_key = 技术主机名 host）
        │     vCenter → vm（identity_key = MoRef mor，改名不新建）
        │
        ├─► 字段所有权判定
        │     discovered → 直接覆盖
        │     manual     → 跳过（人工字段永不被同步覆盖）
        │     both       → 人工优先，仅当值为空才写入
        │
        ├─► 源中消失的 CI → status = missing（不物理删除）
        │
        └─► 关系推断
              vm.guest_ip == server.primary_ip → same_asset (0.7)
              主机名去域名后缀相等              → same_asset (0.5)
        │
        ▼
  ci_instances / ci_relations / ci_change_logs
        │
        ▼
  资产中心（列表 / 详情 / 类型与属性 / 关系拓扑 / 变更记录）
        │
        ├─► 告警详情「所属资产」卡片（按 host_ip / host 反查）
        ├─► 主机页主机名点击跳转
        ├─► IPAM 网段卡片「关联资产 N」（按主 IP 落在 CIDR 内统计）
        └─► 仪表盘资产总数 / 失联数 / 待确认关系
```

- **人工维护**在「类型与属性」页补全机房、机柜、序列号、责任人、业务系统等字段，这些字段在下一次同步中不会被覆盖。
- **推断关系**在拓扑图中以虚线展示，确认无误后可点「采纳」转为人工关系。

---

## 安全说明

- **凭据加密**：所有第三方平台的 api_key/token/webhook_url/sign_secret 以 Fernet 对称加密存储（密文前缀 `enc:v1:`）；接口返回时统一脱敏（`******` 或 `scheme://host/******`），脱敏值回传视为"未修改"沿用旧密文。
- **默认密钥强校验**：`REQUIRE_SECURE_SECRETS=true`（`.env.example` 默认开启）时，若 `ADMIN_PASSWORD` / `JWT_SECRET_KEY` / `FERNET_KEY` 仍为内置默认值则**拒绝启动**。
- **登出黑名单落库**：JWT 登出后 jti 写入 `revoked_tokens` 表（带过期时间），重启/多副本均有效；过期记录服务启动时自动清理。
- **CORS**：`CORS_ORIGINS=*` 时自动关闭 `allow_credentials`，避免浏览器拒绝。
- **登录限流**：Sliding Window，每 IP 每分钟最多 5 次登录尝试，超限返回 429。
- **Webhook 独立鉴权**：Zabbix Webhook 走 `X-Webhook-Token` / `?token=` 鉴权，不走 JWT，与业务接口隔离。

---

## 验证

- 后端测试：`cd backend && .venv/bin/python -m pytest`（167 passed，覆盖去重、脱敏、降级、JSON 解析容错、签名、JWT 黑名单、IPAM CRUD、资产中心 CRUD / 字段所有权 / 同步 / 关系推断 / 拓扑等）
- 前端构建：`cd frontend && npm run build`（零错误）

---

## 配置项速查

见 [.env.example](./.env.example)。关键项：

| 变量 | 说明 | 默认 |
| --- | --- | --- |
| `ADMIN_PASSWORD` | 管理员初始口令 | `ChangeMe_2026!`（强校验下必须改） |
| `JWT_SECRET_KEY` | JWT 签名密钥 | 内置默认（强校验下必须改） |
| `FERNET_KEY` | 第三方凭据加密密钥 | 内置默认（强校验下必须改） |
| `ZABBIX_WEBHOOK_TOKEN` | Webhook 校验 Token | 空（不校验） |
| `DATABASE_URL` | 数据库连接串 | SQLite |
| `REQUIRE_SECURE_SECRETS` | 启动强校验默认密钥 | `true` |
| `ENABLE_DOCS` | 是否开启 `/docs` | `false` |
| `CORS_ORIGINS` | 跨域来源 | `*` |
| `ANALYSIS_AUTO_ENABLED` | 告警到达自动分析 | `true` |
| `ANALYSIS_BEFORE_MINUTES` / `ANALYSIS_AFTER_MINUTES` | 指标/日志取数窗口 | 30 / 10 |
| `COOKIE_SECURE` | 登录 Cookie 是否加 Secure | `false`（HTTP 反代下保持 false） |
| `ALERT_SYNC_INTERVAL` | Zabbix 告警定时同步间隔（秒） | `60`（代码常量，非 env） |

---

## 许可

**Mozilla Public License 2.0（MPL-2.0）**。详见 [LICENSE](./LICENSE)。

本项目源代码在 MPL-2.0 条款下提供，可自由使用、修改与分发。若分发可执行形式，需同时提供对应源码形式。
