# Changelog

所有值得关注的变更记录在此文件中。

格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

### 新增

- **Zabbix 巡检报告（HTML）**：报表中心 → 报表输出 → Zabbix 报表新增「巡检报告」「下载 HTML」入口。报告数据实时取自 Zabbix API（主机与接口、未解决问题、14 天告警事件、不支持监控项、维护窗口），输出自包含单文件 HTML，含核心指标总览（8 项 KPI）、巡检结论与风险分级、近 14 天告警堆叠趋势、未解决问题级别分布环形图、周环比对比、严重及以上告警明细、问题类型 TOP10、主机可用性与采集状态、近 7 天告警明细、问题集中主机 TOP10、本周新增采集异常、维护窗口；浏览器打开即可打印/另存 PDF。新增 `GET /report-output/zabbix/inspection` 接口与 `inspection_report_service`

### 删除

- **DHCP 信息模块下线**：移除侧边栏「DHCP 信息」菜单与页面、`/network-tools/dhcp*` 接口、Windows DHCP 租约推送（独立 X-Auth-Token）、租约快照存储、姓名映射及相关配置项（`DHCP_LEASE_FILES` / `DHCP_UPLOAD_TOKEN` / `DHCP_RETENTION_DAYS` / `DATA_DIR`）；保留地址扫描能力

### 调整

- **OpenObserve 改为默认组件**：取消 `logs` profile 可选部署，内置日志平台随 `docker compose up -d` 一并安装启动（日志查询与告警分析证据链的必要依赖）；数据卷仍为 `itops-o2data`，端口与账号密码仍可通过 `OPENOBSERVE_PORT` / `ZO_ROOT_USER_EMAIL` / `ZO_ROOT_USER_PASSWORD` 覆盖

## [0.4.0] - 2026-12-14

### 修复

- **OpenObserve 无法连接**：连通性测试报 `HTTP 400 Search stream not found` 的根因是配置的日志流不存在。现修正为实际日志流并匹配字段映射；日志流不存在时错误提示会列出组织下可用日志流；设置页新增「加载」按钮，可直接拉取并下拉选择日志流

### 移除

- **移除 Graylog / Loki / Elasticsearch 日志平台支持**：删除对应适配器、连通性测试与前端配置项，仅保留 OpenObserve；同步删除 Graylog 历史回填脚本、相关测试与文档说明

### 新增

- **服务器运行分析多主机与多格式导出**：主机选择支持多选（上限 10 台，按页签展示，单台失败不影响其他主机）；导出格式扩展为 Excel / HTML / PDF 三种——Excel 多主机时含「总览」Sheet+每主机 4 个 Sheet（Sheet 名清洗去重）；HTML 报告为自包含精美排版（报告头、总体统计、每主机 KPI/内联 SVG 趋势图/指标汇总表/异常归纳，打印友好样式）；PDF 复用同一 HTML 排版并注入自动打印脚本，浏览器打开即弹出打印对话框另存 PDF；后端 `analyze_hosts` 批量编排、`build_html_report`、`_build_workbook` 重构，新增 4 项测试（全量 191 通过）
- **服务器（虚拟机）运行分析模块**（报表中心 → 服务器运行分析 `/#/report-output/runtime`）：统一对接 Zabbix API，按主机 + 自定义时间范围（含近1小时/24小时/7天/30天快捷选项）拉取 CPU / 内存 / 磁盘空间 / 磁盘 IO / 网络带宽 / 进程数指标；后端完成清洗、聚合（min/avg/max/最新/P95）、异常归纳（百分数阈值 90/95 + 速率类均值+3σ 尖峰）与数据缺口检测（中位间隔法）；前端提供指标卡片、趋势折线图（阈值线 + 异常点标记）、指标明细表与异常归纳表；窗口 ≤72h 走 history 原始值、超长窗口自动切换 trend 小时聚合，分页拉取保证数据完整；支持导出 Excel（汇总分析 / 原始指标数据 / 异常点明细 / 数据缺口 4 个 Sheet，原始数据上限 20 万行防截断提示）；新增 `/host-runtime/analysis` 与 `/host-runtime/export` 接口及后端测试

### 调整

- **菜单结构调整**：「服务器运行分析」从「监控中心」迁移至「报表中心」（原「报表输出」升级为分组菜单，含「报表输出」「服务器运行分析」两个子项）；路由由 `/monitoring/runtime` 迁至 `/report-output/runtime`，旧地址自动重定向；图标重新分配（报表输出 Printer、报表中心 DataAnalysis）

### 优化

- **监控大屏可视化优化**：告警级别周分布改为近 7 天级别占比环形图（中心显示总数、图例带条数与百分比）；KPI 增加今日较昨日的升降；24 小时趋势标注峰值；TOP5 主机环形图下方补充 CPU / 内存 / 磁盘数值并增加悬停提示；最新告警支持点击跳转告警工作台；各趋势面板补充空数据状态；新增手动刷新按钮
- **菜单分级重构**：参考主流运维平台惯例，新增一级菜单「工作台」，将「AI 分析报告」从「告警中心」迁入并与「告警工作台」同组；「监控数据」更名为「监控中心」，「集成配置」更名为「系统配置」；所有路由保持不变，旧链接 / 书签 / 通知跳转均不失效

## [0.6.0] - 2026-12-01

新增「监控大屏」模块，仅展示 Zabbix 监控数据，用于值班室 / 展示大屏实时呈现监控态势。

### 新增

- **报表输出模块**（菜单「报表输出」`/#/report-output`）
  - Zabbix 报表：自定义时间范围（最长 366 天），统计告警总数 / 未恢复 / 已恢复 / 严重+灾难，展示每日趋势、级别分布、主机 TOP10 与告警明细
  - MYOPS 报表：统计告警接入、AI 分析报告与成功率、资产总数与失联数、IPAM 使用率与冲突、集成启用/异常情况，并展示告警与报告双趋势
  - 两类报表均支持 **CSV 导出**（UTF-8 BOM，Excel 打开中文不乱码；Zabbix 明细导出为全量数据）
  - 后端新增 `/api/v1/report-output/{zabbix,itops}` 与 `/export` 接口，基于本地 Alert / Report / 资产 / IPAM / 集成表聚合，不额外调用 Zabbix API
- **AI 分析驱动的自动处置（P1：白名单 + 人工确认）**
  - 新增 `/api/v1/remediations` 接口：Runbook 白名单、执行计划、确认执行、取消、Zabbix 脚本清单
  - 内置 4 个 Runbook（Ping 主机连通性 / 重启 Zabbix Agent / 清理临时文件 / 重启业务服务），AI 处置建议按关键词自动推荐，并标注对应 Zabbix 脚本是否已配置
  - 执行计划与执行分离：先生成计划（校验告警未恢复、目标主机、风险等级），再由人工在报告详情页「自动处置」页签二次确认执行
  - Zabbix 客户端新增 `script.get` / `script.execute` 封装；执行前按白名单脚本名精确解析，禁止任意脚本
  - 新增 `remediation_actions` 表，完整记录触发人、执行人、目标主机、脚本、结果与错误，可用于审计回放
  - 未配置对应 Zabbix 脚本时界面标记「未配置」并禁用生成计划；执行时返回可读的缺失提示

### 优化

- **代码清理**：移除前后端未使用的导入、变量与死代码（未使用的 `AgentOut`、`UsageBar`、`fmtPct`、`is_encrypted`、`dumps_json` 等），合并重复的 `_naive_utc` 实现为 `timeutil.to_naive_utc`；后端 ruff 静态检查零告警，测试全部通过
- **系统更名为 MYOPS 运维平台**：浏览器标题、登录页、侧边栏 Logo、后端应用名与通知测试文案统一改为 MYOPS 运维平台（容器名、镜像名、数据库名等技术标识保持不变）
- **菜单图标优化**：为所有一级、二级菜单补充与功能对应的图标，并消除重复图标（如告警列表改用 List、监控项查询改用 Search、集成配置各子项分别使用 Link / Memo / Message / Operation 等）
- **菜单命名优化**：工作台 → 告警工作台；分析报告 → AI 分析报告；主机与监控项 → 监控项查询；资产变更 → 变更记录；IPAM 地址管理 → IPAM 管理；AI Agent → AI 分析 Agent；Zabbix主机 → Zabbix 主机；页面标题与菜单保持一致
- **菜单调整**：「虚拟机管理」移入「监控数据」菜单并更名为 **Vcenter**；原「主机」更名为 **Zabbix 主机**
- **监控大屏重构为趋势主导**：顶部标题改为「Zabbix 监控态势大屏」，聚焦领导查看的趋势数据：
  - 核心区新增「近 7 天告警周趋势」（堆叠面积图：总量边框线 + 严重+灾难红色层 + 一般严重黄色层），每日总量直接标注在面积图上方
  - 新增「告警级别周分布」（近 7 天灾难/严重/一般严重堆叠面积）、「24 小时告警趋势（小时级）」
  - 右侧辅助趋势：「主机活跃度周趋势」（每日有告警的主机数）、「告警恢复率周趋势」（折线 + 90% 目标线标注）
  - 精简 KPI 为 4 项（近 7 天告警、严重+灾难、24h 告警、主机在线率），移除资产/集成/分析成功率等 ITOPS 业务指标
  - 最新告警精简为近 5 条，资源 TOP5 主机圆弧缩小
- **后端 `/dashboard/trends` 新接口**（支持 `min_severity` 参数）：返回 `alert_trend_day`（近 7 天按天总量/严重+灾难/一般严重）、`severity_trend_day`（近 7 天按天各级别）、`recovery_rate_trend_day`（近 7 天恢复率）、`alert_trend_hour`（24h 小时桶）、`host_alert_trend_day`（近 7 天主机活跃度），复用现有 Alert 表聚合，无额外 Zabbix 调用
- **主机资源 TOP5 / 平均资源使用率接口沿用之前的改动**（`usage_avg` / `usage_hosts`），`summary` 的 `problem_hosts_top` / `recent_resolved` 保留供告警列表使用

## [0.5.0] - 2026-11-30

新增 OpenObserve 作为可选日志平台，沿用现有日志查询页与告警分析证据链。

### 新增

- **OpenObserve 日志适配器**：`POST /api/{org}/_search`（SQL）查询，支持组织 / 日志流 / 主机 / 消息 / 级别 / 来源字段配置；时间按微秒换算，响应归一化为与现有平台一致的 `ts/host/source/level/message`
- **多关键词检索**：`str_match` 或 `match_all`（`message_field=__all__`）实现 OR 语义，主机精确过滤
- **安全防护**：SQL 单引号转义，流名与字段名白名单校验，防止查询结构注入
- **配置入口**：设置页「日志平台」新增 OpenObserve 卡片（地址 / 组织 / 日志流 / 账号 / 字段映射 / SSL）
- **可选部署**：`docker compose --profile logs up -d` 启动内置 OpenObserve（数据卷 `itops-o2data`，默认端口 5080，账号密码可用环境变量覆盖）
- 告警分析自动纳入 OpenObserve 日志证据，单平台故障不影响其他平台
- **Graylog → OpenObserve 历史回填脚本** `scripts/migrate_graylog_to_o2.py`：按时间分片 + 分页拉取最近 N 天日志，保留原始 `_timestamp`，支持 `--dry-run`、`--check` 与断点续传（断点存于数据卷）
- **日志平台统一切换**：生产配置禁用 Graylog（认证已 401），仅启用 OpenObserve；采集端改推 O2 并完成 30 天历史回填后可下线 Graylog

## [0.4.2] - 2026-11-24

本轮针对 v0.4.1 的 CMDB 改动做代码审查后的缺陷修复，重点解决导入导出串类/串列、必填校验误伤存量数据与全新部署类型缺失。

### 修复

- **导入按类型分流**：导出全部类型后回填时按「类型」列（Excel 按 Sheet 名）分别落到对应类型，不再统一塞进请求参数指定的类型；未知类型行计入 skipped 并提示
- **导出列名去重**：属性别名与基础列（名称/状态/环境等）或同类型其它属性重名时加「类型名-」前缀；导入端同步兼容该前缀，保证导出→导入不丢列
- **必填校验只针对本次提交**：编辑存量资产时不再因历史缺失字段被整体拦截；新建与导入仍严格校验人工必填项
- **导入保护发现字段**：CSV/Excel 导入不会覆盖 `discovered` 属性（主机名、主 IP 等），保留同步数据权威性
- **导入保留来源**：更新已有资产不再改写 `source`，只写 `sync_source=file`，来源统计不再失真
- **导入补齐必填校验**：新建行缺少人工必填字段时进入 skipped 并返回具体字段名
- **四类上收内置**：人员、部门、域名、网络映射由「导入脚本创建的自定义类型」收敛为内置类型，全新部署也能直接使用全部 7 类
- **首次启动必填生效**：`ensure_builtin_types` 在应用 `FIELD_SPECS` 前显式 flush，解决全新库首次启动必填/枚举不落库
- **损坏文件友好提示**：无法解析的 Excel / CSV 返回 400 与原因，不再是 500
- **CSV 公式注入防护**：以 `= + - @` 开头的单元格导出时加 `'` 前缀
- **标签分隔兼容**：导入同时支持「、」「，」「,」三种分隔符
- **前端导出报错**：导出失败只提示一次，并能显示后端返回的具体原因（Blob 错误体解析）
- **清理死代码**：移除中间件 / 部署站点相关的同步与导入残留逻辑
- **告警详情串号**：`find_alert` 改为优先按 Zabbix `event_id` 解析、仅在未命中时回退本地主键，修复 event_id 与其它告警主键撞号时点开工作台展示另一条告警（同时影响确认/关闭/触发分析）；仪表盘、报告列表与通知链接统一改用 `event_id`，详情页切换告警时重新加载

### 测试

- 资产中心测试增至 52 项，新增导入分流、必填语义、发现字段保护、来源保留、标签拆分、导出列去重、CSV/Excel 往返与公式注入等用例

## [0.4.1] - 2026-11-23

本轮对 CMDB 做精简与易用性优化：类型收敛为 7 类、清理 OneOps 冗余登记字段，并补齐 CSV / Excel 导入导出闭环。

### 变更

- **类型精简为 7 类**：只保留服务器 / 网络映射 / 应用 / 数据库 / 人员 / 部门 / 域名；虚拟机、中间件、网络设备、资产盘点、部署站点、机房设施 6 类的类型、属性、实例、关系与变更日志已彻底删除
- **阻止重复播种**：`RETIRED_TYPE_CODES` 让 `ensure_builtin_types` 重启时不再创建已下线类型；`sync_vcenter` 在虚拟机类型缺失时自动跳过
- **类型更名**：数据库实例 → 数据库、应用系统 → 应用、公网端口映射 → 网络映射
- **登记字段优化**：删除 `oneops_type` / `oneops_alias` / `oneops_raw` / `op_duty` 冗余属性与实例 JSON 数据；为数据库、应用、人员、部门、网络映射、域名配置必填校验；数据库类型 / SLA 等级 / Zabbix 可用性补全枚举下拉；必填规格统一由 `FIELD_SPECS` 在启动时幂等应用
- **服务器开放端口**：端口映射按内网 IP 关联到服务器（原虚拟机）并在列表与详情展示

### 新增

- **资产导出**：`GET /assets/export?type_code=&format=csv|xlsx`，导出单类型或全部类型，含名称 / 身份标识 / 状态 / 环境 / 责任人 / 业务系统 / 标签与全部属性；CSV 带 BOM，Excel 分 Sheet
- **资产导入**：`POST /assets/import?type_code=&filename=`，自动识别 CSV / Excel，按身份标识幂等回填（其次身份属性、名称），新建记录标记 `source=import`
- **前端导入导出入口**：资产列表工具栏新增「导出 CSV / 导出 Excel」与「导入」按钮，导入前需选择具体资产类型，导入后自动刷新列表

## [0.4.0] - 2026-11-23

本轮用系统内置的「资产中心」替代原有 OneOps CMDB 只读对接，资产数据自主可控，并与告警、主机、IPAM 形成联动。

### 新增

- **内置资产中心（CMDB）**：新增 5 张表 `ci_types` / `ci_attributes` / `ci_instances` / `ci_relations` / `ci_change_logs`；单一实例表 + JSON 属性，不按类型分表，加字段不改表结构
- **6 类内置 CI 类型**：服务器 / 虚拟机 / 数据库实例 / 中间件 / 网络设备 / 应用系统，启动时幂等播种（`ensure_builtin_types`），重复调用不产生重复类型或属性
- **自定义属性**：每类类型允许最多 10 个人工自定义属性（内置属性不计入上限），可配置别名、类型（string/number/bool/date/enum/json）、枚举项、是否列表显示、是否必填
- **CI 实例全量 CRUD**：列表（类型 / 关键字 / 状态 / 责任人 / 业务系统 / 环境 / 标签 / 网段 CIDR 筛选 + 分页）、新建、编辑（字段级 diff 写审计）、软删除、恢复、批量改字段
- **关系与拓扑**：手工建立关系、删除、推断关系「采纳」转人工确认；`GET /assets/graph` 支持从根节点展开 1~2 跳（上限 200 节点，超出截断提示）
- **自动发现同步**：从 Zabbix 自动发现服务器（`identity_key` = 技术主机名 `host`）、从 vCenter 自动发现虚拟机（`identity_key` = MoRef `mor`）；每天凌晨 03:00（北京时间）自动执行，也可在资产列表页手动触发
- **字段所有权隔离**：`discovered`（仅同步写）/ `manual`（仅人写）/ `both`（人工优先，同步只填空白）——人工填写的机房、机柜、序列号在多次同步后不会被冲掉
- **Zabbix 主机资产清单接入**：主机概览接口新增 `selectInventory` 拉取，操作系统（`os_full`/`os`）、机房（`location`）、序列号（`serialno_a`）、型号、厂商自动写入资产中心；其中机房与序列号为 `both` 所有权（人工已填时以人工为准）
- **失联不删除**：同步源中消失的 CI 标记 `status=missing` 并写审计，页面灰显而非物理删除，避免同步抖动导致资产消失
- **关系自动推断**：虚拟机客户机 IP 与服务器主 IP 相同 → `same_asset`（置信度 0.7）；主机名去域名后缀匹配 → `same_asset`（0.5）；推断关系以虚线边展示，可一键采纳
- **变更审计**：`ci_change_logs` 记录字段级 diff（字段 / 变更前 / 变更后 / 操作人 / 来源），全局变更记录页支持按关键字、动作、操作人筛选
- **新接口**：`/api/v1/assets/*`（类型 / 属性 / 实例 / 关系 / 拓扑 / 同步 / 统计 / 变更 / 反查 / 网段归属）
- **告警详情「所属资产」卡片**：按告警 `host_ip` 与 `host` 反查资产中心，展示资产名称、类型、业务系统、责任人、环境与匹配方式，可点击跳转到资产中心
- **主机页联动**：主机名改为可点击链接，跳转到资产中心对应服务器资产
- **IPAM 网段联动**：网段卡片显示「关联资产 N」（按资产主 IP 落在 CIDR 内实时统计，不复制 IPAM 数据），可点击跳转并按网段过滤资产列表
- **仪表盘资产概览**：新增「资产中心概览」卡片，展示资产总数 / 失联资产 / 待确认关系三项指标并支持点击跳转
- **OneOps 存量数据导入**：新增 `backend/scripts/import_oneops.py`，将原 OneOps CMDB 数据一次性导入内置资产中心。映射到 6 类内置类型（服务器 / 虚拟机 / 数据库 / 中间件 / 网络设备 / 应用）并新增 7 个自定义类型（人员 / 部门 / 公网端口映射 / 域名 / 资产盘点 / 部署站点 / 机房设施）；`identity_key` 带 `oneops:` 前缀保证幂等，每条记录写 `action=import` 审计，未建字段的原始数据收进 `oneops_raw`。首次执行导入 1691 条：数据库 239（Oracle 131 / MSSQL 59 / MySQL 14 / Redis 35）、中间件 149、网络设备 22、应用 251、人员 249、部门 27、公网端口映射 192、域名 76、资产盘点 123、部署站点 84、机房设施 5、服务器 87、虚拟机 187
- **导入去重**：导入前比对发现源，OneOps `oa_vserver`（约 240 台已由 vCenter 发现）与 IPAM / DHCP / MAC 类数据跳过，避免同一资产重复录入

### 移除

- **移除 OneOps CMDB 对接**（`backend/app/integrations/cmdb/`、`backend/app/api/v1/cmdb.py`、`frontend/src/views/cmdb/CMDBView.vue`）：不再依赖外部 CMDB 窗口，改为系统内置资产中心
- 移除 `CFG_CMDB` 配置类型、`CMDB_PROVIDERS` 供应商枚举与相关配置校验分支；集成配置页移除「CMDB」页签

### 变更

- 前端菜单新增一级菜单「资产中心」（资产列表 / 类型与属性 / 关系拓扑 / 资产变更）；旧 `/cmdb` 路由重定向到 `/assets`，书签不失效
- `GET /assets/lookup` 新增 `hostname` 参数与 `match_type` / `match_score` 字段，按 IP 精确 > 身份标识 > 名称 > 主机名 > 模糊的优先级排序返回命中项
- **平台图标**：新设计图标作为网站 favicon（`/favicon.png`、`/favicon.ico`、`/apple-touch-icon.png`），并替换侧边栏与登录页 Logo
- **资产列表增强**：新增「环境」列与办公/运行环境筛选；隐藏 OneOps 类型列与所有序列号列；列支持显示/隐藏与上下移动（按资产类型保存在本地）；表头支持服务端排序（含属性列）
- **虚拟机开放端口**：虚拟机列表新增「开放端口」列，详情页新增「防火墙开放端口」区块，按内网 IP 关联公网端口映射展示
- **资产关联**：导入时自动推断 `端口映射→虚拟机`、`数据库/中间件→主机`、`应用/部署站点→主机` 关系；`--reset` 时同步清理关联，避免悬空关系
- `GET /assets/instances` 新增 `sort_by` / `sort_order` 参数，支持 `name`/`status`/`owner`/`business_system`/`environment`/`source`/`updated_at` 与 `attr:<字段名>` 排序；虚拟机列表项与详情返回 `open_ports`

### 文档

- 新增 `docs/cmdb-design.md`：内置 CMDB（方案 B）详细设计，含数据模型、字段所有权、自动发现、API 设计、前端设计、联动方案、里程碑与验收标准
- `docs/cmdb-design.md` 新增 6.5 节：OneOps 存量导入的类型映射、跳过规则、脚本用法与首次导入结果

### 测试

- 新增 `backend/tests/test_assets.py`（40 个用例）：覆盖内置类型播种与幂等、默认属性所有权、类型 / 属性 CRUD 与上限、实例 CRUD / 唯一键 / 软删恢复 / 字段所有权 / 变更日志 / 筛选、资产反查打分、网段 CIDR 归属统计、Zabbix / vCenter 同步与幂等 / 失败隔离 / 机房人工值不被覆盖、失联标记与恢复、关系推断 / CRUD / 采纳、拓扑一跳两跳、统计 / 变更 / 批量更新、API 层端点与鉴权
- 后端测试总数由 155 增至 167，全部通过

## [0.3.2] - 2026-11-18

### 修复

- **Zabbix 8.0 兼容（`unexpected parameter "auth"`）**：Zabbix 7.0 起移除了 JSON-RPC 请求体中的 `auth` 字段，认证改为 `Authorization: Bearer <token>` HTTP 头。此前客户端把 token 放在请求体 `auth`，升级到 8.0 后所有请求被拒（`Invalid parameter "/": unexpected parameter "auth"`）。
  - 现改为按版本自适应：首次调用时通过免认证的 `apiinfo.version` 探测版本（按 `base_url` 模块级缓存），7.0+ 走 Bearer 头，6.x 继续走请求体 `auth`；
  - 补充安全网：若对端仍报 `unexpected parameter "auth"`，自动切回 Bearer 头重试一次；
  - 连通性测试结果增加版本号，便于确认对端版本（如「连接成功，Zabbix 8.0.0，可访问主机 1 台」）；
  - API Token 读取时去除首尾空白，避免粘贴带入换行导致 401。

## [0.3.1] - 2026-10-29

本轮为代码重复专项治理：消除前后端重复实现、清理死代码，并修复一处功能缺陷（定时同步路径绕过告警降噪）。

### 修复

- **定时同步路径绕过告警降噪**（功能缺陷）：后台定时同步（`alert_sync_service`）此前直接 `db.add(Alert(...))` 入库，未经过 `alert_noise_service.evaluate_noise_reduction`，导致同步进来的告警缺少 `dedup_key` / `suppressed` / `correlation_group_id`，风暴期会重复入库。现改为统一走 `alert_service.ingest_alert`，与 Webhook 路径共用同一套降噪决策；新增 `deduped` 计数并写入同步日志
- **Loki 日志级别漏判 `panic`**：`loki.py` 自带一份 `guess_level` 副本且缺少 `panic` → `fatal` 归一化（Elasticsearch 早已复用共享实现）。现删除本地副本，统一使用 `log_helpers.guess_level`

### 优化

- **告警级别映射统一到 `models/constants.py`**：消除后端 4 份重复的 severity 映射表（`alert_service` / `alert_sync_service` / `api/v1/alerts` / `alert_noise_service`），新增 `SEVERITY_NUM_TO_LABEL` / `SEVERITY_LABEL_TO_NUM` / `SEVERITY_RANK` / `SEVERITY_NUM_TO_LABEL_STR`
- **vCenter 客户端获取抽取为公共服务**：新增 `backend/app/services/vmware_service.py`（`get_vcenter_client` / `list_vms_safe`），消除 `api/v1/alerts.py` 与 `api/v1/vmware.py` 中逐行等价的两份实现
- **Graylog / Elasticsearch 查询构造合并到基类**：新增 `LogPlatformClient._build_kv_query()`，消除两个适配器中逐行等价的 `_build_query` / `_query_string`
- **系统设置输出结构复用 Schema**：`api/v1/configs.py` 中两段重复的 12 字段字典改为复用 `schemas/config.py` 的 `SystemSettingOut`
- **前端告警表格抽取为公共组件**：新增 `frontend/src/components/AlertTable.vue`，告警列表页与已恢复告警页共用工具栏与表格（差异列通过 props 控制），消除约 70 行重复
- **前端级别映射与时间格式化统一到 `utils/format.js`**：新增 `SEVERITY_NUM_TO_LABEL` / `SEVERITY_OPTIONS` / `SEVERITY_LABELS` / `severityLabel()`；`ProblemsView` / `ReportListView` / `SettingsView` 移除本地副本；`IPAMView` 移除重复的 `formatTime` 改用共享 `fmtTime`
- **重复样式收敛到全局**：`.card-header-flex` / `.pager` / `.toolbar` / `.flex-grow` 统一到 `styles/index.css`，移除 DashboardView / WorkbenchView / IPAMView / HostsView / VMsView / ReportListView 中的重复定义
- **`GET /agents/providers` 补充 `default_base_url`**：前端可直接复用后端供应商元数据，减少硬编码

### 移除

- **删除死代码页面 `frontend/src/views/toolbox/AddressScanView.vue`**（256 行）：`/toolbox/scan` 早已重定向到 `/ipam`，功能被 IPAM 完全覆盖
- **删除后端未引用函数**：`ipam_service.subnet_addresses_all`、`prompt_builder.dumps_context`、`agent_service.get_default_agent`
- **删除未引用 Schema**：`schemas/config.py` 中的 `ConfigOut`（`SystemSettingOut` 已启用）
- **删除前端死代码**：`MonitoringView.vue` 未使用的 `fmtTime` import、`CMDBView.vue` 恒等函数 `formatVal`

### 测试

- 新增 `backend/tests/test_alert_sync.py`（7 个用例）：覆盖同步路径降噪合并、降噪字段写入、主机 IP 填充、级别映射、批量恢复、已恢复告警重新激活、`problem_to_parsed` 结构一致性
- 扩充 `backend/tests/test_vmware_adapter.py`：新增 `TestVMwareService`（4 个用例）覆盖 vCenter 客户端获取与异常转换
- 扩充 `backend/tests/test_log_adapters.py`：新增跨平台共享级别识别断言（含 `panic` → `fatal`）
- 后端测试总数由 138 增至 150，全部通过

## [0.3.0] - 2026-10-27

### 新增

- **告警列表主机 IP 列**：`alerts` 表新增 `host_ip` 字段；定时同步时通过 Zabbix `host.get + selectInterfaces` 批量查询填充；Webhook 报文兼容 `host_ip` / `ip` / `host_ipaddress` 三种字段名；告警详情与列表接口统一输出 `host_ip`；关键字搜索支持按 IP 匹配
- **VMware 告警联动分析**：新增 `GET /alerts/{event_id}/vmware` 接口，按告警的 `host_ip` 与 `host` 匹配 vCenter 虚拟机（优先 IP 精确匹配，其次主机名忽略大小写/去域名后缀匹配）；返回虚拟机详情（电源状态、OS、客户机 IP/主机名、CPU/内存、资源池、整体状态、Tools 状态）；告警工作台左侧新增「VMware 虚拟机信息」卡片并在页面加载时自动查询；vCenter 未配置或未匹配时返回友好提示
- **仪表盘 CPU / 内存 / 磁盘使用率 TOP5**：新增 `GET /dashboard/host-usage` 接口，返回三类资源使用率 TOP5 主机（百分比柱状图，≥85% 红色、≥70% 黄色）与主机可用性统计；前端三张横向 ECharts 柱状图；Zabbix 不可用时自动降级返回提示
- **仪表盘 24 小时告警趋势折线**：`GET /dashboard/summary` 新增 `alert_trend`（24 小时分桶，每小时 `total / problem / resolved` 三个计数）；前端 ECharts 多序列折线 + 面积填充，按小时展示告警到达与恢复节奏
- **监控数据 > 主机页面**：新增 `HostsView.vue`，列含主机名、IP（mono 字体）、主机组（标签）、Zabbix 可用性（带错误 tooltip）、CPU/内存/磁盘使用率进度条、监控状态；支持关键字与可用性筛选；后端新增 `GET /zabbix/hosts-overview` 接口（含 `keyword` / `limit` 参数，返回主机组、接口 IP、Agent 可用性、启用状态）
- **Zabbix 资源使用率采集**：`ZabbixClient` 新增 `list_hosts_overview()` 与 `host_usage_map()`；CPU 兼容 `system.cpu.util[,idle]` 做 100-value 转换；内存优先 `vm.memory.utilization` 兜底 `vm.memory.size[pused]`；磁盘兼容 `vfs.fs.size` 与 `vfs.fs.dependent.size` 取多文件系统最大值
- **虚拟机列宽可调 + 拖拽排序**：VMsView 改用动态列定义；拖动表头边框调整宽度、拖动表头移动列顺序（基于 Sortable.js）；列顺序与宽度持久化到 localStorage；提供「重置列设置」按钮；电源状态筛选；顶部统计卡片（总数 / 开机 / 关机 / 挂起）
- **IPAM 地址管理模块**：
  - `backend/app/models/ipam.py` 新增四张表：`vlans`（VLAN ID / 名称 / 备注 + 唯一约束）、`subnets`（网段 CIDR / 网关 / 用途 / VLAN 关联 / 自动扫描开关 / 扫描统计缓存）、`ip_addresses`（IP 状态 / MAC / 主机名 / 责任人 / 来源 / 冲突原因 / 变更计数 + subnet+ip 联合唯一）、`ip_change_logs`（IP 变更历史）
  - `backend/app/services/ipam_service.py`：VLAN CRUD、网段 CRUD（CIDR 严格校验、网关需在网段内）、扫描入库（调用已有 `network_tool_service.scan_addresses`）、手工登记/释放、冲突检测、变更日志、网段统计自动刷新
  - `backend/app/api/v1/ipam.py`：整套 `/ipam/*` REST 接口（VLAN CRUD、网段 CRUD + 立即扫描、地址列表 + 手工登记 + 释放、冲突列表、变更记录分页）
  - `frontend/src/views/ipam/IPAMView.vue`：网段管理（利用率进度条 + 立即扫描按钮 + 编辑/删除）、VLAN 管理（ID 1–4094 校验）、地址明细（状态筛选 / 关键词 / 仅看冲突）、变更记录三标签页；手工登记弹窗、网段 CIDR 输入时自动校验
  - **冲突检测**：MAC 重复（同一 MAC 出现在多个 IP）、已登记责任人但扫描未发现在线
  - **每日自动扫描**：`main.py` 新增 `_ipam_daily_scan_loop` 后台任务，北京时间 02:00 扫描所有 `subnets.auto_scan=true` 的网段，扫描失败不阻塞其他网段
  - **页面头部冲突告警条**：存在冲突 IP 时页面顶部自动出现红色 `el-alert`，显示冲突数量与原因，点击可定位到冲突地址

### 优化

- **磁盘使用率采集兼容性**：`host_usage_map` 的磁盘搜索由 `vfs.fs.size` 改为 `vfs.fs.`，兼容 Zabbix 6.x 推荐的 `vfs.fs.dependent.size[/,pused]` 形式
- **Zabbix 主机可用性标签统一**：新增 `_AVAILABLE_LABEL` 映射表，`host_usage_map` / `list_hosts_overview` / 前端主机页均使用同一套"可用 / 不可用 / 未知"文案
- **告警详情 VMware 接口降级保护**：vCenter 未配置时返回 `{matched: false, reason}` 而非抛 500，前端展示"未配置 VMware vCenter"提示

### 修复

- **告警列表 host_ip Webhook 入库路径**：`parse_zabbix_payload` / `ingest_alert` / `_apply_update` 补齐 `host_ip` 字段的解析、写入与更新逻辑，与同步路径对齐
- **主机资源查询失败不影响仪表盘**：`GET /dashboard/host-usage` 捕获 Zabbix `BizError` 后返回 `{available: false, reason}`，前端展示友好提示而非整块卡片空白
- **虚拟机 Sortable.js 与 el-table 配合**：`initSortable` 在 `onMounted` 与每次 `onEnd` 后通过 `nextTick` 重新绑定表头，避免 ref 失效导致拖动排序无响应

## [0.2.0] - 2026-09-29

### 新增

- **用户管理**：新增 `users` 表（用户名/密码哈希/头像），认证从配置文件硬编码改为数据库用户模式；启动时自动播种初始管理员（幂等）
- **个人设置**：点击右上角头像下拉菜单「个人设置」，可修改用户名、头像（URL 或本地上传转 base64）、密码（需验证原密码）
- **PostgreSQL 支持**：数据库切换为 PostgreSQL-18（`pgsql18.hdks.cn:5432`），驱动 `asyncpg`
- **未恢复问题独立菜单**：「监控数据」改为子菜单，新增「未恢复问题」页面
- **未恢复问题筛选**：支持按主机名关键字和告警级别筛选
- **日志查询筛选**：新增日志级别（fatal/error/warn/info/debug/trace）和来源筛选
- **AI Agent**：用户可创建多个 Agent（人设/系统提示词 + 绑定大模型供应商与模型），作为告警根因分析时的可调用身份
- **告警调用 Agent**：告警详情页「立即分析」可选择已配置 Agent，自动结合告警主机 Zabbix 指标趋势 + 跨平台日志上下文，按 Agent 人设完成分析
- **左侧菜单「AI Agent」**：进入 `/agents` 管理个人 Agent 列表（新建/编辑/删除/设为默认）
- **告警/未恢复问题级别多选筛选**：告警列表与未恢复问题的级别筛选由单选改为多选（`el-select multiple`），后端 `/alerts` 与 `/zabbix/problems` 均支持 `severities` 数组参数
- **分析报告手动删除**：报告列表新增「删除」按钮（`el-popconfirm` 二次确认），后端新增 `DELETE /reports/{id}`，不存在返回 404
- **工作台独立菜单**：新增「工作台」页面（`/workbench`），聚合展示未恢复告警、最近报告、集成配置状态，统计卡片可点击跳转
- **日志平台连通性测试**：集成配置「日志平台」页签新增「连通性测试」按钮，复用已有 `POST /configs/{id}/test` 接口，测试最近 5 分钟日志查询并展示结果
- **Zabbix 告警定时同步**：后端启动后台任务每 60 秒拉取 Zabbix 当前未恢复问题同步到本地 `alerts` 表；已不在 Zabbix 问题列表中的本地告警自动标记为 `resolved`（含 `recovered_at`）
- **告警列表数据源切换**：`GET /alerts` 由实时拉取 Zabbix 改为读取本地同步数据，支持 `status`（problem/resolved）、`severities`（多选）、`sort=severity`（按严重级别倒序）参数
- **已恢复告警菜单**：「告警中心」新增「已恢复告警」子菜单（`/alerts/resolved`），展示 `status=resolved` 的告警及恢复时间
- **工作台未恢复告警 Top10**：工作台告警表改为按严重级别倒序取 Top10，统计卡片展示未恢复告警总数
- **告警确认（忽略）功能**：告警列表与工作台新增「确认」按钮，点击后将 `alerts.acknowledged` 置为 `True`，该告警从默认列表隐藏；后端新增 `POST /alerts/{event_id}/acknowledge`；定时同步不会重置已确认状态
- **修复告警级别筛选失效**：axios 默认数组序列化格式为 `severities[]=3`，FastAPI `Query(list[int])` 无法解析导致级别筛选被忽略、返回全部告警；修复方式为在 [api.js](frontend/src/utils/api.js) 中配置 `paramsSerializer: { indexes: null }`，使数组序列化为 `severities=3&severities=4`
- **告警批量确认**：告警列表与工作台告警表新增多选列，选中后可点击「批量确认」按钮一次性忽略多条告警；后端新增 `POST /alerts/acknowledge-batch`（接收 `event_ids` 数组，返回 `acknowledged` 数量与 `not_found` 列表）
- **VMware vCenter 集成**：集成配置新增「VMware vCenter」页签，支持配置 vCenter 地址/端口/用户名/密码/证书校验及连通性测试；后端基于 pyvmomi 实现 `VCenterClient`（含 10s 连接超时）
- **虚拟机管理菜单**：新增「虚拟机管理」页面（`/vms`），对接 vCenter 拉取虚拟机清单，展示名称、电源状态、主机名、IP、操作系统、CPU、内存、资源池、整体状态，支持按名称/主机名/IP 关键字和电源状态筛选，顶部展示开/关/挂起统计
- **OneOps CMDB 集成**：集成配置新增「CMDB」页签，支持配置 CMDB 地址、用户名、密码及连通性测试；后端基于 httpx 实现 `OneOpsClient`，通过 `/api/v1/acl/login` 登录获取 `Access-Token`，调用 `/api/v0.1/ci_types`、`/api/v0.1/ci`、`/api/v0.1/statistics`、`/api/v0.1/relation_types` 获取配置项数据
- **CMDB 配置项菜单**：新增「CMDB 配置项」页面（`/cmdb`），通过后端代理调用 OneOps API 拉取 CI 实例列表（名称、CI 类型、IP、操作系统、状态、位置），支持按 CI 类型筛选和关键字搜索，顶部展示实例总数/类型数/关系数统计，点击「详情」查看完整属性；另提供「打开 CMDB 系统」按钮在新窗口访问完整 CMDB 功能

### 修复

- **Zabbix `problem.get` 报错**：移除 `problem.get` 不支持的 `selectHosts` 参数，改用 `trigger.get` + `selectHosts` 关联主机
- **登录「请求校验参数失败」**：修复 `auth.js` 的 `login()` 函数参数解构问题，将 Vue 响应式 form 对象提取为纯对象再提交
- **大模型 401 鉴权失败**：MiniMax 密钥为国内区，将 `base_url` 从 `https://api.minimax.io/v1` 修正为 `https://api.minimax.cn/v1`
- **`reports` 表缺 `agent_id` 列 500**：`create_all` 不会给已有表加列，新增 `_apply_pg_schema_diffs()` 自动 `ADD COLUMN IF NOT EXISTS`
- **Zabbix webhook 入库时区错误**：Zabbix 传来的 aware datetime 与 PG naive TIMESTAMP 相减报错，`_parse_time()` 统一转 naive UTC

### 变更

- 默认管理员密码改为 `ITOPS@ecidh.com`
- 认证响应（`/auth/login`、`/auth/me`）增加 `avatar` 字段
- 新增接口：`GET /auth/me`、`PUT /auth/profile`、`PUT /auth/password`
- 新增 Agent 接口：`GET /agents`、`GET /agents/providers`、`POST /agents`、`PUT /agents/{id}`、`DELETE /agents/{id}`、`POST /agents/{id}/default`
- 告警分析接口 `/alerts/{id}/analyze` 新增 `agent_id` 查询参数
- `reports` 表新增 `agent_id`、`agent_name` 字段，记录生成该报告的 Agent
- Zabbix `/problems` 接口新增 `host`、`severities` 查询参数
- 日志 `/query` 接口新增 `level`、`source` 查询参数
- **告警列表数据源改为实时拉取 Zabbix 当前未恢复问题**：`GET /alerts` 不再读本地 `alerts` 表，直接调 Zabbix `current_problems()`，支持 `host`/`severity` 筛选；`GET /alerts/{event_id}` 优先查本地记录（含报告/通知），无则从 Zabbix 回退；`POST /alerts/{event_id}/analyze` 首次分析时自动按 eventid 创建本地记录

## [0.1.0] - 2026-09-23

首个公开版本。

### 新增

- **告警接入**：Zabbix Webhook 接收端点，按 `event_id` 幂等去重，支持可选 Token 校验；恢复报文与 problem 原始报文分字段保存
- **监控数据**：Zabbix 主机/监控项/历史/趋势/当前问题查询接口
- **日志聚合**：Graylog / Loki / Elasticsearch 三平台统一查询适配器与归一化输出
- **AI 根因分析**：MiniMax / DeepSeek / 豆包 / 通义千问 四供应商降级链；告警+指标+日志上下文聚合；结构化根因报告；JSON 解析失败自动修复重试
- **分析触发**：自动入队 + 手动/重新触发；后台异步执行，pending/processing/success/failed 状态机；启动回收崩溃残留的 processing 任务
- **报告**：列表（时间/级别/关键词筛选）、详情、Markdown 导出、手动推送
- **通知**：飞书 interactive 卡片 + 企业微信 markdown，含签名校验；自动/手动推送，超长截断
- **前端工作台**：告警详情同屏集成指标趋势图、相关日志、AI 结论、通知时间线；亮/暗/跟随系统三态主题；响应式布局
- **安全**：Fernet 凭据加密、接口脱敏、JWT 登出黑名单落库、默认密钥启动强校验、CORS 凭证策略
- **部署**：Docker Compose 一键部署，SQLite/PostgreSQL 可切换，非 root 运行

### 已知限制

- 仅单管理员账号，不支持多租户/RBAC
- 真实 Zabbix / 日志平台 / 大模型 / 群机器人需用户提供凭据联调
- 响应式在 390/1024/1440/1920 真实视口下需最终人工走查
