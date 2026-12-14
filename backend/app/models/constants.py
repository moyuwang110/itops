"""枚举常量（以字符串存储，兼容 SQLite/PG）。"""
from __future__ import annotations

# 集成类型
CFG_ZABBIX = "zabbix"
CFG_LLM = "llm"
CFG_LOG_PLATFORM = "log_platform"
CFG_NOTIFY_CHANNEL = "notify_channel"
CFG_VMWARE = "vmware"

CONFIG_TYPES = {CFG_ZABBIX, CFG_LLM, CFG_LOG_PLATFORM, CFG_NOTIFY_CHANNEL, CFG_VMWARE}

# 大模型供应商
LLM_DEEPSEEK = "deepseek"
LLM_DOUBAO = "doubao"
LLM_QWEN = "qwen"
LLM_MINIMAX = "minimax"
LLM_PROVIDERS = {LLM_DEEPSEEK, LLM_DOUBAO, LLM_QWEN, LLM_MINIMAX}

# 日志平台（仅保留 OpenObserve）
LOG_OPENOBSERVE = "openobserve"
LOG_PROVIDERS = {LOG_OPENOBSERVE}

# 通知渠道
NOTIFY_FEISHU = "feishu"
NOTIFY_WECOM = "wecom"
NOTIFY_PROVIDERS = {NOTIFY_FEISHU, NOTIFY_WECOM}

# VMware
VCENTER_PROVIDER = "vcenter"
VMWARE_PROVIDERS = {VCENTER_PROVIDER}

# ---------- 内置 CMDB（资产中心） ----------

# CI 类型编码
CI_TYPE_SERVER = "server"
CI_TYPE_VM = "vm"
CI_TYPE_DATABASE = "database"
CI_TYPE_MIDDLEWARE = "middleware"
CI_TYPE_NETWORK_DEVICE = "network_device"
CI_TYPE_APP = "app"
CI_TYPE_PORT_MAPPING = "port_mapping"
CI_TYPE_PERSON = "person"
CI_TYPE_DEPARTMENT = "department"
CI_TYPE_DOMAIN = "domain"
CI_BUILTIN_TYPES = {
    CI_TYPE_SERVER, CI_TYPE_VM, CI_TYPE_DATABASE,
    CI_TYPE_MIDDLEWARE, CI_TYPE_NETWORK_DEVICE, CI_TYPE_APP,
    CI_TYPE_PORT_MAPPING, CI_TYPE_PERSON, CI_TYPE_DEPARTMENT, CI_TYPE_DOMAIN,
}

# CI 状态
CI_STATUS_IN_USE = "in_use"
CI_STATUS_IDLE = "idle"
CI_STATUS_MAINTENANCE = "maintenance"
CI_STATUS_MISSING = "missing"
CI_STATUS_RETIRED = "retired"
CI_STATUSES = {
    CI_STATUS_IN_USE, CI_STATUS_IDLE, CI_STATUS_MAINTENANCE,
    CI_STATUS_MISSING, CI_STATUS_RETIRED,
}

# CI 来源
CI_SOURCE_MANUAL = "manual"
CI_SOURCE_ZABBIX = "zabbix"
CI_SOURCE_VCENTER = "vcenter"
CI_SOURCE_IMPORT = "import"
CI_SOURCES = {CI_SOURCE_MANUAL, CI_SOURCE_ZABBIX, CI_SOURCE_VCENTER, CI_SOURCE_IMPORT}

# 属性所有权：discovered 只由同步写入；manual 只由人工写入；both 人工优先
CI_OWNER_DISCOVERED = "discovered"
CI_OWNER_MANUAL = "manual"
CI_OWNER_BOTH = "both"
CI_OWNERS = {CI_OWNER_DISCOVERED, CI_OWNER_MANUAL, CI_OWNER_BOTH}

# 关系类型
CI_REL_RUNS_ON = "runs_on"
CI_REL_DEPENDS_ON = "depends_on"
CI_REL_CONTAINS = "contains"
CI_REL_SAME_ASSET = "same_asset"
CI_REL_CONNECTED_TO = "connected_to"
CI_REL_TYPES = {
    CI_REL_RUNS_ON, CI_REL_DEPENDS_ON, CI_REL_CONTAINS,
    CI_REL_SAME_ASSET, CI_REL_CONNECTED_TO,
}

# 关系来源：manual 人工确认 / inferred 自动推断
CI_REL_SOURCE_MANUAL = "manual"
CI_REL_SOURCE_INFERRED = "inferred"

# 变更动作
CI_ACTION_CREATE = "create"
CI_ACTION_UPDATE = "update"
CI_ACTION_DELETE = "delete"
CI_ACTION_RESTORE = "restore"
CI_ACTION_SYNC = "sync"
CI_ACTION_IMPORT = "import"
CI_ACTIONS = {
    CI_ACTION_CREATE, CI_ACTION_UPDATE, CI_ACTION_DELETE,
    CI_ACTION_RESTORE, CI_ACTION_SYNC, CI_ACTION_IMPORT,
}

# 告警状态
ALERT_PROBLEM = "problem"
ALERT_RESOLVED = "resolved"

# 告警级别（Zabbix severity 数字 ↔ 中文标签）
SEVERITY_NUM_TO_LABEL = {
    0: "未分类", 1: "信息", 2: "警告", 3: "一般严重", 4: "严重", 5: "灾难",
}
SEVERITY_LABEL_TO_NUM = {v: k for k, v in SEVERITY_NUM_TO_LABEL.items()}
SEVERITY_RANK = {label: num for num, label in SEVERITY_NUM_TO_LABEL.items()}
# 字符串数字键版本（webhook 载荷中的 severity 为字符串）
SEVERITY_NUM_TO_LABEL_STR = {str(k): v for k, v in SEVERITY_NUM_TO_LABEL.items()}

# 分析状态
ANALYSIS_PENDING = "pending"
ANALYSIS_PROCESSING = "processing"
ANALYSIS_SUCCESS = "success"
ANALYSIS_FAILED = "failed"
ANALYSIS_STATUSES = {
    ANALYSIS_PENDING, ANALYSIS_PROCESSING, ANALYSIS_SUCCESS, ANALYSIS_FAILED
}
