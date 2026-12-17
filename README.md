# MYOPS 运维平台

<p align="center">
  <strong>告警接入 · AI 根因分析 · 自动处置 · 资产台账 · 监控报表</strong><br/>
  把「发现问题 → 定位根因 → 处置闭环 → 复盘沉淀」收进一个界面
</p>

<p align="center">
  <img alt="version" src="https://img.shields.io/badge/version-0.4.0-blue" />
  <img alt="python" src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white" />
  <img alt="fastapi" src="https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white" />
  <img alt="vue" src="https://img.shields.io/badge/Vue-3-42B883?logo=vuedotjs&logoColor=white" />
  <img alt="docker" src="https://img.shields.io/badge/Deploy-Docker%20Compose-2496ED?logo=docker&logoColor=white" />
  <img alt="license" src="https://img.shields.io/badge/License-MPL--2.0-green" />
</p>

---

## 这是什么

MYOPS 是一个**面向中小规模基础设施的自建运维平台**。它不替代 Zabbix，而是站在监控系统之上补齐运维最耗时的那一段：告警进来之后，自动把**指标趋势、相关日志、虚拟机归属、资产台账**汇聚成上下文，交给大模型做根因分析，产出可沉淀的分析报告并推送到 IM；需要动手时，通过**白名单 Runbook** 在人工确认后执行处置。

典型使用场景：

- **夜班收到一条 CPU 打满告警**：平台自动拉取告警前后 30 分钟指标 + 主机日志 + 同机其他告警，AI 给出「根因 / 证据链 / 影响面 / 处置建议 / 预防措施」，并推送到飞书群；
- **月初要做资源盘点**：直接在「报表中心」导出全量主机运行分析（Excel / HTML / PDF），或生成 Zabbix 告警周报；
- **想知道某台机器归谁、跑什么**：资产中心按 IP / 主机名反查，自动发现 + 人工维护双轨，人工字段不会被同步覆盖；
- **变更窗口被告警刷屏**：在告警工作台批量确认，报表与大屏统计不受干扰。

**技术底座**：Python 3.11 + FastAPI（全异步）+ SQLAlchemy 2.0；Vue 3 + Vite + Element Plus + ECharts；SQLite 零配置起步，可一键切 PostgreSQL；Docker Compose 单机部署。

---

## 核心能力

| 能力 | 一句话说明 | 亮点 |
| --- | --- | --- |
| **告警接入** | Zabbix Webhook + 60 秒定时兜底双通道 | 按 `event_id` 幂等；恢复报文不覆盖原始；去重/抑制/关联降噪 |
| **AI 根因分析** | 四家大模型降级链 | MiniMax / DeepSeek / 豆包 / 通义千问；上下文聚合；结构化报告；JSON 失败自动修复重试 |
| **自动处置** | 白名单 Runbook + 人工二次确认 | Ping / 重启 Agent / 清理临时文件 / 重启服务；全量审计落库；未配置脚本自动禁用 |
| **监控中心** | Zabbix 主机、监控项、问题查询 | 兼容 Zabbix 6.0 / 7.0 / 8.0（自动切换认证方式）；主机资源概览 |
| **报表中心** | 报表输出 + 服务器运行分析 | **Zabbix 巡检报告（HTML/打印 PDF）**；多主机运行分析（≤10 台）；Excel / HTML / PDF 导出 |
| **监控大屏** | 面向管理者的趋势大屏 | 7 天周趋势 + 24h 趋势 + 恢复率；30 秒自动刷新；深色科技风 |
| **资产中心（CMDB）** | 6 类 CI + 自动发现 + 关系拓扑 | Zabbix / vCenter 每日同步；字段所有权隔离；失联不删除；字段级审计 |
| **IPAM** | 网段、VLAN、IP 地址管理 | 冲突检测；每日自动扫描；变更审计与网段资产关联 |
| **日志聚合** | OpenObserve 统一查询 | 日志流自动发现；字段映射可配；注入防护 |
| **安全** | 凭据加密 + 会话管控 | Fernet 加密存储；接口脱敏；JWT 黑名单；登录限流；默认密钥启动强校验 |

---

## 整体架构

```mermaid
flowchart LR
    subgraph Ext[外部系统]
        Z[Zabbix]
        VC[vCenter]
        O2[OpenObserve]
        LLM[大模型 API]
        IM[飞书 / 企业微信]
    end

    subgraph FE[前端 Vue 3]
        UI[仪表盘 / 工作台 / 大屏 / 报表 / 资产 / 工具箱]
    end

    subgraph BE[后端 FastAPI]
        API[REST API]
        SVC[业务服务层]
        AD[适配器层]
        SVC --> AD
        API --> SVC
    end

    subgraph Task[后台任务]
        T1[告警同步 60s]
        T2[IPAM 扫描 每日]
        T3[资产同步 每日]
    end

    DB[(SQLite / PostgreSQL)]
    UI -->|JWT / Cookie| API
    AD --> Z & VC & O2 & LLM & IM
    SVC --> DB
    Task --> SVC
    Z -->|Webhook| API
```

| 层 | 职责 |
| --- | --- |
| 接入层 | Webhook 接收、定时同步、协议适配（Zabbix JSON-RPC / vCenter SOAP / OpenObserve SQL / OpenAI 兼容） |
| 业务层 | 告警降噪、上下文聚合、分析编排、处置白名单、资产与 IP 管理、报表统计 |
| 数据层 | 18 张表：告警 / 报告 / 用户 / 集成配置 / 资产 / IPAM / 处置审计 |
| 展示层 | 工作台同屏分析、趋势大屏、报表导出、资产拓扑 |

---

## 文档索引

| 文档 | 面向 | 内容 |
| --- | --- | --- |
| [设计文档](docs/01-设计文档.md) | 架构评审 / 开发 | 设计原则、模块划分、详细设计、数据模型、取舍与风险 |
| [技术文档](docs/02-技术文档.md) | 开发 / 运维 | 技术栈、工程结构、关键实现、接口规范、部署运维 |
| [功能文档](docs/03-功能文档.md) | 最终用户 | 快速开始、11 个模块操作指引、典型场景、FAQ |
| [资产中心设计](docs/cmdb-design.md) | 开发 | CMDB 字段所有权、发现与关系推断细节 |
| [部署文档](DEPLOY.md) | 运维 | 完整部署、配置顺序、备份与排障 |

---

## 功能特性

| 模块 | 能力 |
| --- | --- |
| 告警接入 | Zabbix Webhook 接收（独立 Token 校验），按 `event_id` 幂等去重；恢复报文不覆盖 problem 原始报文；定时任务每 60 秒同步当前未恢复问题到本地库；告警列表含**主机 IP**列，Webhook 自动解析 IP 字段 |
| 仪表盘 | 24 小时告警统计 + 分析成功率 + 最新告警 + 集成状态；**CPU / 内存 / 磁盘使用率 TOP5 主机**横向柱状图；**24 小时告警趋势折线**（全部 / 未恢复 / 已恢复）；主机可用性统计卡片 |
| 监控大屏 | **面向领导的 Zabbix 监控态势大屏** `/#/screen`（无侧边栏、流式自适应）；只统计一般严重及以上告警；核心区为「近 7 天告警周趋势」堆叠面积 + 级别占比环形图 + 24h 小时趋势；右侧辅助趋势：主机活跃度、告警恢复率（带 90% 目标线）、资源 TOP5 圆弧、最新告警（可点击跳转）；30 秒自动刷新 |
| 工作台 | 菜单含 **告警工作台** 与 **AI 分析报告**；告警详情同屏集成 VMware 信息、指标趋势（告警时刻 markLine）、相关日志、AI 结论、通知时间线 |
| 监控中心 | 菜单含 **Zabbix 主机 / 监控项查询 / 未恢复问题 / Vcenter**；主机概览页（主机组、Agent 可用性、CPU / 内存 / 磁盘进度条）；监控项历史(`history`)与趋势(`trend`)查询 |
| 告警中心 | 告警列表（筛选/分页/按 IP 搜索）、已恢复告警、详情（报告 / 通知记录 / VMware 联动）、单条与批量确认 |
| 报表中心 | **Zabbix 巡检报告**：实时取 Zabbix API 生成自包含 HTML 巡检报告（核心指标总览、巡检结论与风险分级、近 14 天告警堆叠趋势、未解决问题级别分布、周环比对比、严重及以上告警明细、问题 TOP10、主机可用性与采集状态、近 7 天告警明细、问题集中主机 TOP10、本周新增采集异常、维护窗口），浏览器打开即可打印/另存 PDF；**报表输出**：Zabbix 报表（告警总数 / 未恢复 / 已恢复 / 严重+灾难、每日趋势、级别分布、主机 TOP10、告警明细，最长 366 天）与 MYOPS 报表（告警接入、AI 分析、资产、IPAM、集成运行概览），均支持 **CSV 导出**（Excel 中文不乱码）；**服务器运行分析**：多主机批量查询（≤10 台，按页签展示），CPU / 内存 / 磁盘空间 / 磁盘 IO / 网络带宽 / 进程数，清洗聚合 + 异常归纳（阈值/尖峰）+ 数据缺口检测，支持 **Excel / HTML / PDF 三种导出**（Excel 含总览 + 每主机 4 Sheet；HTML/PDF 为内联 SVG 图表的排版报告） |
| 日志聚合 | OpenObserve 统一查询（日志流下拉选择、字段映射可配），输出归一化结构（时间戳/主机/来源/级别/消息）；日志流不存在时提示可用流名 |
| AI 根因分析 | MiniMax / DeepSeek / 豆包 / 通义千问 四供应商降级链；聚合告警+指标+日志上下文；结构化报告（根因/证据链/影响/处置/预防）；JSON 解析失败自动修复重试；错误透出供应商原始原因 |
| 自动处置 | **Runbook 白名单 + 人工确认**：Ping / 重启 Zabbix Agent / 清理临时文件 / 重启服务；AI 处置建议关键词推荐，生成执行计划 → 二次确认 → 调用 Zabbix `script.execute` 执行；执行记录（含操作人、目标主机、结果）落库审计；未配置脚本自动禁用 |
| 分析触发 | 告警到达按开关自动入队；界面手动/重新触发；**后台异步执行**，界面轮询状态（pending/processing/success/failed） |
| 通知推送 | 飞书 interactive 卡片 + 企业微信 markdown，支持签名校验；自动或手动推送，超长自动截断并附报告链接 |
| VMware 集成 | vCenter 虚拟机清单（电源状态 / OS / CPU / 内存 / 资源池）；**告警工作台 VMware 虚拟机信息卡片**（按主机 IP / 主机名自动匹配）；**Vcenter** 页面支持**列宽可调 + 列拖拽排序**（持久化 localStorage） |
| 资产中心（内置 CMDB） | 6 类内置 CI（服务器 / 虚拟机 / 数据库 / 中间件 / 网络设备 / 应用）+ 有限自定义属性；**Zabbix / vCenter 自动发现**（每天 03:00 同步，也可手动触发）；**字段所有权隔离**（`discovered` / `manual` / `both`）；**失联不删除**（标记 `missing`）；CRUD + 软删除恢复 + 批量改字段；**关系管理与拓扑图**（1~2 跳力导向）；**字段级变更审计**；与告警详情 / 主机页 / IPAM / 仪表盘联动 |
| IPAM 地址管理 | VLAN CRUD（ID 1–4094 校验）、网段 CRUD（CIDR / 网关 / 用途 / VLAN / 自动扫描开关）、IP 扫描入库 + 手工登记 / 释放、**冲突检测**（MAC 重复、已登记但未在线）、**每日自动扫描**（北京时间 02:00）、变更时间线；冲突页头部红色告警条；网段卡片显示**关联资产数** |
| 安全 | 第三方凭据 Fernet 加密存储；接口脱敏；JWT 登出黑名单落库；默认密钥/口令**启动强校验**；登录滑动窗口限频；处置白名单双重拦截 |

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
│   │   ├── api/v1/          # REST 接口（auth/configs/zabbix/ipam/webhooks/alerts/reports/logs/dashboard/vmware/assets/remediations/host-runtime/report-output）
│   │   ├── core/            # config / database / security(Fernet+JWT) / exceptions / timeutil / rate_limit
│   │   ├── integrations/    # 外部适配器：zabbix / llm(4家) / logs(OpenObserve) / notify(飞书+企微) / vmware
│   │   ├── models/          # SQLAlchemy 模型（18 张表：告警/报告/用户/配置/资产/IPAM/处置审计等）
│   │   ├── schemas/         # Pydantic 请求/响应
│   │   ├── services/        # 业务逻辑（alert/alert_sync/alert_noise/analysis/llm/log/metric/notify/report/config/prompt_builder/zabbix/ipam/network_tool/vmware/asset/asset_sync/remediation/host_runtime）
│   │   └── main.py          # 应用入口（启动回收 processing 任务、清理过期黑名单、告警同步 / IPAM 扫描 / 资产同步后台循环）
│   ├── scripts/             # 运维脚本（数据迁移等）
│   ├── tests/               # pytest 单元测试（190+ 项）
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── views/           # Dashboard / Screen(大屏) / Workbench / 告警 / 监控 / 日志 / 报表 / 资产 / IPAM / 设置 / VMs
│   │   │   ├── alerts/      # AlertList / AlertDetail(工作台) / ResolvedAlerts
│   │   │   ├── assets/      # AssetList / AssetType / AssetTopology / AssetChange
│   │   │   ├── monitoring/  # Hosts / Monitoring / Problems / Runtime(运行分析)
│   │   │   ├── ipam/ logs/ reports/ settings/ toolbox/ virtualization/
│   │   ├── layouts/         # MainLayout（折叠侧栏 + 响应式抽屉）
│   │   ├── stores/          # auth / theme（三态）
│   │   ├── utils/           # api（axios 拦截器+401 处理+withCredentials）/ format（级别映射与时间格式化）
│   │   └── components/      # EChart（监听 isDark 重绘）/ AlertTable（告警列表与已恢复告警共用表格）
│   ├── nginx.conf           # SPA + /api 反代（proxy_read_timeout 120s）
│   └── Dockerfile           # node22 → nginx 多阶段
├── docs/
│   ├── 01-设计文档.md       # 设计文档（架构 / 模块 / 数据 / 取舍）
│   ├── 02-技术文档.md       # 技术文档（实现 / 接口 / 部署运维）
│   ├── 03-功能文档.md       # 功能文档（面向用户的操作指引）
│   └── cmdb-design.md       # 资产中心（CMDB）详细设计
├── .env.example             # 环境变量模板（含默认密钥强校验说明）
├── docker-compose.yml       # 一键部署（含可选 postgres / logs profile）
├── LICENSE                  # Mozilla Public License 2.0
└── DEPLOY.md                # 详细部署与运维指引
```

---

## 快速开始

### Docker Compose（推荐）

```bash
git clone https://github.com/moyuwang110/myops.git
cd myops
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
.venv/bin/python -m pytest                  # 190+ passed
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
| GET | `/report-output/zabbix/inspection` | **Zabbix 巡检报告**（实时取数，自包含 HTML；`download=1` 下载） |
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
| GET | `/assets/export` `POST /assets/import` | 资产导出 / 导入（CSV、XLSX，按类型分流、幂等回填） |
| GET | `/host-runtime/analysis` | 服务器运行分析（`host_ids` 多主机 ≤10、任意起止时间；返回指标聚合 / 异常归纳 / 数据缺口） |
| GET | `/host-runtime/export` | 运行分析导出（`format=xlsx|html|pdf`） |
| GET | `/remediations/runbooks` | 处置 Runbook 白名单（含 Zabbix 脚本可用性） |
| POST | `/remediations/plans` | 基于告警生成处置计划（不执行） |
| POST | `/remediations/plans/{id}/execute` | 二次确认后执行处置（校验告警未恢复 / 主机存在 / 不重复执行） |
| GET | `/remediations/actions` | 处置执行记录（审计） |
| GET | `/logs/streams` | OpenObserve 可用日志流列表 |
| POST | `/network-tools/scan` | 地址扫描（仅私网、单次 ≤/24） |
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
                          │  2. 日志上下文（OpenObserve 归一化检索）│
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

- 后端测试：`cd backend && .venv/bin/python -m pytest`（190+ 通过，覆盖去重、脱敏、降级、JSON 解析容错、签名、JWT 黑名单、IPAM CRUD、资产中心字段所有权 / 同步 / 关系推断、处置白名单、运行分析聚合与导出等）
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
