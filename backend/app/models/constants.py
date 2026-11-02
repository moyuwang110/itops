"""枚举常量（以字符串存储，兼容 SQLite/PG）。"""
from __future__ import annotations

# 集成类型
CFG_ZABBIX = "zabbix"
CFG_LLM = "llm"
CFG_LOG_PLATFORM = "log_platform"
CFG_NOTIFY_CHANNEL = "notify_channel"
CFG_VMWARE = "vmware"
CFG_CMDB = "cmdb"

CONFIG_TYPES = {CFG_ZABBIX, CFG_LLM, CFG_LOG_PLATFORM, CFG_NOTIFY_CHANNEL, CFG_VMWARE, CFG_CMDB}

# 大模型供应商
LLM_DEEPSEEK = "deepseek"
LLM_DOUBAO = "doubao"
LLM_QWEN = "qwen"
LLM_MINIMAX = "minimax"
LLM_PROVIDERS = {LLM_DEEPSEEK, LLM_DOUBAO, LLM_QWEN, LLM_MINIMAX}

# 日志平台
LOG_GRAYLOG = "graylog"
LOG_LOKI = "loki"
LOG_ELASTICSEARCH = "elasticsearch"
LOG_PROVIDERS = {LOG_GRAYLOG, LOG_LOKI, LOG_ELASTICSEARCH}

# 通知渠道
NOTIFY_FEISHU = "feishu"
NOTIFY_WECOM = "wecom"
NOTIFY_PROVIDERS = {NOTIFY_FEISHU, NOTIFY_WECOM}

# VMware
VCENTER_PROVIDER = "vcenter"
VMWARE_PROVIDERS = {VCENTER_PROVIDER}

# CMDB
ONEOPS_PROVIDER = "oneops"
CMDB_PROVIDERS = {ONEOPS_PROVIDER}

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
