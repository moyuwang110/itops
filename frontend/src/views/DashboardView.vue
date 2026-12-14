<template>
  <div class="page-container">
    <h2 class="page-title">总览仪表盘</h2>

    <el-row :gutter="14">
      <el-col :xs="12" :sm="8" :md="4" v-for="c in statCards" :key="c.label">
        <el-card shadow="hover" class="stat-card stat-card-link" @click="go(c.to)">
          <div class="stat-icon" :style="{ background: c.bg, color: c.color }">
            <el-icon :size="22"><component :is="c.icon" /></el-icon>
          </div>
          <div class="stat-body">
            <div class="stat-value">{{ c.value }}</div>
            <div class="stat-label">{{ c.label }}</div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" style="margin-top: 14px">
      <template #header>
        <div class="card-header-flex">
          <span>最新告警 TOP5</span>
          <el-link type="primary" @click="$router.push('/alerts')">全部告警</el-link>
        </div>
      </template>
      <el-table :data="latestTop5" size="small" stripe style="width: 100%">
        <el-table-column prop="host" label="主机" min-width="130" show-overflow-tooltip />
        <el-table-column prop="title" label="告警" min-width="220" show-overflow-tooltip />
        <el-table-column label="级别" width="90">
          <template #default="{ row }">
            <el-tag :type="severityTag(row.severity)" size="small">{{ row.severity || '-' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="86">
          <template #default="{ row }">
            <el-tag :type="alertTag(row.status).type" size="small">{{ alertTag(row.status).label }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="分析" width="90">
          <template #default="{ row }">
            <el-tag :type="analysisTag(row.analysis_status).type" size="small" effect="plain">
              {{ analysisTag(row.analysis_status).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-link type="primary" @click="$router.push(`/alerts/${row.event_id}`)">工作台</el-link>
            <el-link v-if="row.status !== 'resolved'" type="danger" style="margin-left: 8px"
                     :disabled="resolvingId === row.id" @click="closeAlert(row)">关闭</el-link>
          </template>
        </el-table-column>
        <template #empty><el-empty description="暂无告警" :image-size="60" /></template>
      </el-table>
    </el-card>

    <el-card shadow="never" style="margin-top: 14px">
      <template #header>
        <div class="card-header-flex">
          <span>24 小时告警趋势</span>
          <span class="text-muted">按小时统计</span>
        </div>
      </template>
      <EChart v-if="total24h > 0" :option="trendOption" height="260px" />
      <el-empty v-else description="近 24 小时无告警" :image-size="70" />
    </el-card>

    <el-row :gutter="14" style="margin-top: 14px">
      <el-col :xs="24" :md="12">
        <el-card shadow="never">
          <template #header>24 小时告警级别分布</template>
          <EChart v-if="hasSeverity" :option="severityOption" height="200px" />
          <el-empty v-else description="近 24 小时无告警" :image-size="60" />
        </el-card>
      </el-col>
      <el-col :xs="24" :md="12">
        <el-card shadow="never">
          <template #header>告警恢复状态</template>
          <EChart v-if="total24h > 0" :option="statusOption" height="200px" />
          <el-empty v-else description="近 24 小时无告警" :image-size="60" />
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="14" style="margin-top: 14px">
      <el-col :xs="24" :md="8" v-for="item in topCards" :key="item.key">
        <el-card shadow="never" class="top-card">
          <template #header>
            <div class="card-header-flex">
              <span>{{ item.title }}</span>
              <el-tag size="small" effect="plain" :type="item.tagType">{{ item.tagText }}</el-tag>
            </div>
          </template>
          <EChart v-if="item.hasData" :option="item.option" height="240px" />
          <el-empty v-else :description="hostUsage.available === false ? hostUsage.reason : '暂无监控数据'"
                    :image-size="60" />
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" style="margin-top: 14px">
      <template #header>
        <div class="card-header-flex">
          <span>资产中心概览</span>
          <el-link type="primary" @click="$router.push('/assets')">进入资产中心</el-link>
        </div>
      </template>
      <el-row :gutter="14">
        <el-col :xs="12" :sm="8">
          <div class="asset-summary" @click="$router.push('/assets')">
            <div class="asset-summary-value">{{ summary.assets?.total ?? 0 }}</div>
            <div class="asset-summary-label">资产总数</div>
          </div>
        </el-col>
        <el-col :xs="12" :sm="8">
          <div class="asset-summary" @click="$router.push('/assets?status=missing')">
            <div class="asset-summary-value" :class="{ danger: summary.assets?.missing }">
              {{ summary.assets?.missing ?? 0 }}
            </div>
            <div class="asset-summary-label">失联资产</div>
          </div>
        </el-col>
        <el-col :xs="12" :sm="8">
          <div class="asset-summary" @click="$router.push('/assets/topology')">
            <div class="asset-summary-value" :class="{ warning: summary.assets?.inferred_relations }">
              {{ summary.assets?.inferred_relations ?? 0 }}
            </div>
            <div class="asset-summary-label">待确认关系</div>
          </div>
        </el-col>
      </el-row>
    </el-card>

    <el-card shadow="never" style="margin-top: 14px">
      <template #header>集成运行状态</template>
      <el-row :gutter="14">
        <el-col :xs="24" :sm="12" :md="6" v-for="g in groupedIntegrations" :key="g.type">
          <div class="integration-group">
            <div class="group-title">{{ g.label }}</div>
            <div v-for="i in g.items" :key="i.type + i.provider + i.name" class="integration-item">
              <div>
                <span class="integration-name">{{ i.name }}</span>
                <el-tag v-if="i.is_default" size="small" type="success" effect="plain" style="margin-left:6px">默认</el-tag>
                <span class="text-muted mono" style="margin-left:6px">{{ i.provider }}</span>
              </div>
              <div class="integration-right">
                <el-tag v-if="!i.enabled" size="small" type="info" effect="plain">已停用</el-tag>
                <el-tag v-else-if="i.last_test_ok === true" size="small" type="success">测试正常</el-tag>
                <el-tag v-else-if="i.last_test_ok === false" size="small" type="danger">测试失败</el-tag>
                <el-tag v-else size="small" type="warning" effect="plain">未测试</el-tag>
              </div>
            </div>
            <el-empty v-if="!g.items.length" :description="`未配置${g.label}`" :image-size="40" />
          </div>
        </el-col>
      </el-row>
    </el-card>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '../utils/api'
import EChart from '../components/EChart.vue'
import { alertTag, analysisTag, severityTag } from '../utils/format'
import { useThemeStore } from '../stores/theme'

const theme = useThemeStore()
const router = useRouter()
const summary = reactive({
  total_24h: 0,
  severity_dist: {},
  status_dist: { problem: 0, resolved: 0 },
  analysis: { success: 0, failed: 0, processing: 0, pending: 0, success_rate: null },
  latest_alerts: [],
  report_total: 0,
  integrations: [],
  alert_trend: [],
  assets: { total: 0, missing: 0, inferred_relations: 0 },
})
const hostUsage = reactive({
  available: true,
  reason: '',
  host_total: 0,
  availability: { available: 0, unavailable: 0, unknown: 0 },
  cpu_top: [],
  memory_top: [],
  disk_top: [],
})

const total24h = computed(() => summary.total_24h)
const hasSeverity = computed(() => Object.keys(summary.severity_dist).length > 0)
const latestTop5 = computed(() => (summary.latest_alerts || []).slice(0, 5))

const statCards = computed(() => [
  { label: '24 小时告警', value: summary.total_24h, icon: 'Bell', color: '#409eff', bg: 'rgba(64,158,255,.12)', to: '/alerts' },
  { label: '分析成功率', value: summary.analysis.success_rate == null ? '-' : `${summary.analysis.success_rate}%`, icon: 'CircleCheck', color: '#67c23a', bg: 'rgba(103,194,58,.12)', to: '/reports' },
  { label: '待处理告警', value: summary.status_dist.problem || 0, icon: 'Warning', color: '#f56c6c', bg: 'rgba(245,108,108,.12)', to: '/alerts' },
  { label: '受监控主机', value: hostUsage.available ? hostUsage.host_total : '-', icon: 'Monitor', color: '#909399', bg: 'rgba(144,147,153,.12)', to: '/monitoring/hosts' },
  { label: '分析报告', value: summary.report_total ?? 0, icon: 'Document', color: '#9b59b6', bg: 'rgba(155,89,182,.12)', to: '/reports' },
  { label: '启用集成', value: enabledCount.value, icon: 'Connection', color: '#e6a23c', bg: 'rgba(230,162,60,.12)', to: '/settings' },
])

const enabledCount = computed(() => summary.integrations.filter((i) => i.enabled).length)

const groupedIntegrations = computed(() => {
  const labels = { zabbix: 'Zabbix', llm: '大模型', log_platform: '日志平台', notify_channel: '通知渠道' }
  return Object.keys(labels).map((type) => ({
    type,
    label: labels[type],
    items: summary.integrations.filter((i) => i.type === type),
  }))
})

function barOption(list, unitLabel) {
  const items = (list || []).slice().reverse()
  return {
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      formatter: (p) => {
        const item = items[p[0].dataIndex] || {}
        return `${item.host || '-'}<br/>${unitLabel}：${p[0].value}%`
      },
    },
    grid: { left: 6, right: 44, top: 8, bottom: 6, containLabel: true },
    xAxis: {
      type: 'value',
      max: 100,
      axisLabel: { formatter: '{value}%', color: theme.isDark ? '#8b949e' : '#909399' },
      splitLine: { lineStyle: { type: 'dashed', opacity: 0.4 } },
    },
    yAxis: {
      type: 'category',
      data: items.map((i) => i.host || i.name || '-'),
      axisLabel: {
        width: 96,
        overflow: 'truncate',
        color: theme.isDark ? '#c9d1d9' : '#606266',
      },
      axisTick: { show: false },
    },
    series: [{
      type: 'bar',
      barMaxWidth: 16,
      data: items.map((i) => ({
        value: i.value,
        itemStyle: {
          borderRadius: [0, 4, 4, 0],
          color: i.value >= 85 ? '#f56c6c' : i.value >= 70 ? '#e6a23c' : '#409eff',
        },
      })),
      label: { show: true, position: 'right', formatter: '{c}%', color: theme.isDark ? '#c9d1d9' : '#606266' },
    }],
  }
}

function topList(key) {
  return (hostUsage[key] || []).map((r) => ({ host: r.host, value: r[key.replace('_top', '')] }))
}

const topCards = computed(() => {
  const defs = [
    { key: 'cpu_top', title: 'CPU 使用率 TOP5', field: 'cpu', tagType: 'danger' },
    { key: 'memory_top', title: '内存使用率 TOP5', field: 'memory', tagType: 'warning' },
    { key: 'disk_top', title: '磁盘使用率 TOP5', field: 'disk', tagType: 'info' },
  ]
  return defs.map((d) => {
    const list = topList(d.key)
    return {
      ...d,
      hasData: list.length > 0,
      tagText: list.length ? `最高 ${list[0].value}%` : '无数据',
      option: barOption(list, d.title.replace(' TOP5', '')),
    }
  })
})

const trendOption = computed(() => {
  const rows = summary.alert_trend || []
  return {
    tooltip: { trigger: 'axis' },
    legend: { bottom: 0, textStyle: { color: theme.isDark ? '#c9d1d9' : '#606266' } },
    grid: { left: 8, right: 16, top: 16, bottom: 42, containLabel: true },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: rows.map((r) => r.hour),
      axisLabel: { color: theme.isDark ? '#8b949e' : '#909399' },
    },
    yAxis: {
      type: 'value',
      minInterval: 1,
      axisLabel: { color: theme.isDark ? '#8b949e' : '#909399' },
      splitLine: { lineStyle: { type: 'dashed', opacity: 0.4 } },
    },
    series: [
      { name: '全部告警', type: 'line', smooth: true, showSymbol: false, areaStyle: { opacity: 0.18 }, data: rows.map((r) => r.total), itemStyle: { color: '#409eff' } },
      { name: '未恢复', type: 'line', smooth: true, showSymbol: false, data: rows.map((r) => r.problem), itemStyle: { color: '#f56c6c' } },
      { name: '已恢复', type: 'line', smooth: true, showSymbol: false, data: rows.map((r) => r.resolved), itemStyle: { color: '#67c23a' } },
    ],
  }
})

const severityOption = computed(() => {
  const entries = Object.entries(summary.severity_dist)
  const palette = { 灾难: '#f56c6c', 严重: '#f56c6c', 一般严重: '#e6a23c', 警告: '#e6a23c', 信息: '#909399', 未分类: '#c0c4cc' }
  return {
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, textStyle: { color: theme.isDark ? '#c9d1d9' : '#606266' } },
    series: [{
      type: 'pie',
      radius: ['40%', '62%'],
      center: ['50%', '46%'],
      label: { formatter: '{b}: {c}', fontSize: 11 },
      data: entries.map(([name, value]) => ({ name, value, itemStyle: { color: palette[name] || '#409eff' } })),
    }],
  }
})

const statusOption = computed(() => ({
  tooltip: { trigger: 'item' },
  legend: { bottom: 0, textStyle: { color: theme.isDark ? '#c9d1d9' : '#606266' } },
  series: [{
    type: 'pie',
    radius: ['50%', '66%'],
    center: ['50%', '46%'],
    label: { position: 'center', fontSize: 16, formatter: `${summary.total_24h}\n总告警` },
    data: [
      { name: '未恢复', value: summary.status_dist.problem || 0, itemStyle: { color: '#f56c6c' } },
      { name: '已恢复', value: summary.status_dist.resolved || 0, itemStyle: { color: '#67c23a' } },
    ],
  }],
}))

async function load() {
  const { data } = await api.get('/dashboard/summary')
  Object.assign(summary, data)
}

async function loadHostUsage() {
  try {
    const { data } = await api.get('/dashboard/host-usage')
    Object.assign(hostUsage, data)
  } catch (e) {
    hostUsage.available = false
    hostUsage.reason = e.response?.data?.message || '获取主机资源数据失败'
  }
}

const resolvingId = ref(null)

function go(path) {
  if (path) router.push(path)
}

async function closeAlert(row) {
  try {
    await ElMessageBox.confirm(
      `确认关闭「${row.host} - ${row.title}」？关闭后该告警将标记为已恢复。`,
      '关闭告警',
      { type: 'warning', confirmButtonText: '关闭', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  resolvingId.value = row.id
  try {
    await api.post(`/alerts/${row.event_id}/resolve`)
    ElMessage.success('告警已关闭')
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '关闭失败')
  } finally {
    resolvingId.value = null
  }
}

onMounted(() => {
  load()
  loadHostUsage()
})
</script>

<style scoped>
.stat-card :deep(.el-card__body) {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 18px;
}
.stat-card-link {
  cursor: pointer;
  transition: transform 0.15s ease, box-shadow 0.15s ease;
}
.stat-card-link:hover {
  transform: translateY(-2px);
}
.stat-icon {
  width: 46px;
  height: 46px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.stat-value {
  font-size: 24px;
  font-weight: 700;
  line-height: 1.2;
}
.stat-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.top-card {
  margin-bottom: 14px;
}
.integration-group {
  margin-bottom: 12px;
}
.asset-summary {
  text-align: center;
  padding: 10px 0;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.15s ease;
}
.asset-summary:hover {
  background: var(--el-fill-color-light);
}
.asset-summary-value {
  font-size: 24px;
  font-weight: 700;
  line-height: 1.2;
}
.asset-summary-value.danger {
  color: var(--el-color-danger);
}
.asset-summary-value.warning {
  color: var(--el-color-warning);
}
.asset-summary-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-top: 4px;
}
.group-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--el-text-color-secondary);
  margin-bottom: 6px;
}
.integration-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 7px 4px;
  border-bottom: 1px dashed var(--el-border-color-lighter);
}
.integration-name {
  font-size: 13px;
  font-weight: 500;
}
@media (max-width: 768px) {
  .stat-card :deep(.el-card__body) { padding: 12px; }
  .stat-value { font-size: 20px; }
}
</style>
