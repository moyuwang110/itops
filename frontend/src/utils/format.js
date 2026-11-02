// 级别/状态标签映射
export const SEVERITY_TYPE = {
  灾难: 'danger',
  严重: 'danger',
  一般严重: 'warning',
  警告: 'warning',
  信息: 'info',
  未分类: 'info',
}

// Zabbix severity 数字 → 中文标签（与后端 models/constants.py 一致）
export const SEVERITY_NUM_TO_LABEL = {
  0: '未分类', 1: '信息', 2: '警告', 3: '一般严重', 4: '严重', 5: '灾难',
}

// 级别下拉选项（供多选筛选使用）
export const SEVERITY_OPTIONS = [
  { value: 5, label: '灾难' },
  { value: 4, label: '严重' },
  { value: 3, label: '一般严重' },
  { value: 2, label: '警告' },
  { value: 1, label: '信息' },
  { value: 0, label: '未分类' },
]

export function severityLabel(num) {
  return SEVERITY_NUM_TO_LABEL[String(num)] || (num ? String(num) : '未分级')
}

// 中文级别标签列表（由轻到重），用于标签数组与配色映射
export const SEVERITY_LABELS = ['未分类', '信息', '警告', '一般严重', '严重', '灾难']

export const ANALYSIS_STATUS = {
  pending: { label: '待分析', type: 'info' },
  processing: { label: '分析中', type: 'warning' },
  success: { label: '分析成功', type: 'success' },
  failed: { label: '分析失败', type: 'danger' },
}

export const ALERT_STATUS = {
  problem: { label: '未恢复', type: 'danger' },
  resolved: { label: '已恢复', type: 'success' },
}

export function severityTag(sev) {
  return SEVERITY_TYPE[sev] || 'info'
}

export function analysisTag(status) {
  return ANALYSIS_STATUS[status] || { label: status, type: 'info' }
}

export function alertTag(status) {
  return ALERT_STATUS[status] || { label: status, type: 'info' }
}

export function fmtTime(t) {
  if (!t) return '-'
  const d = new Date(t)
  if (Number.isNaN(d.getTime())) return t
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}
