<template>
  <div class="page-container" v-loading="loading">
    <div class="head-row">
      <h2 class="page-title">报表输出</h2>
      <div class="actions">
        <el-radio-group v-model="type" size="default" @change="load">
          <el-radio-button label="zabbix">Zabbix 报表</el-radio-button>
          <el-radio-button label="itops">MYOPS 报表</el-radio-button>
        </el-radio-group>
        <el-date-picker
          v-model="range" type="daterange" value-format="YYYY-MM-DD"
          start-placeholder="开始日期" end-placeholder="结束日期"
          :clearable="false" style="width: 260px"
        />
        <el-button type="primary" :icon="Search" @click="load">查询</el-button>
        <el-button :icon="Download" :loading="exporting" @click="exportCsv">导出 CSV</el-button>
        <template v-if="type === 'zabbix'">
          <el-button type="success" :icon="Document" @click="openInspection(false)">巡检报告</el-button>
          <el-button :icon="Files" @click="openInspection(true)">下载 HTML</el-button>
        </template>
      </div>
    </div>

    <!-- Zabbix 报表 -->
    <template v-if="type === 'zabbix'">
      <div class="stat-grid">
        <div v-for="s in zabbixStats" :key="s.label" class="stat-card">
          <div class="stat-value" :style="{ color: s.color }">{{ s.value }}</div>
          <div class="stat-label">{{ s.label }}</div>
        </div>
      </div>

      <el-card shadow="never" style="margin-top: 14px">
        <template #header>
          <div class="card-head">
            <span>每日告警趋势</span>
            <span class="text-muted">{{ rangeLabel }}</span>
          </div>
        </template>
        <EChart v-if="zabbix.daily.length" :option="dailyOption" height="260px" />
        <el-empty v-else description="该时间段无告警数据" :image-size="70" />
      </el-card>

      <el-row :gutter="14" style="margin-top: 14px">
        <el-col :xs="24" :md="10">
          <el-card shadow="never">
            <template #header>告警级别分布</template>
            <EChart v-if="hasSeverity" :option="severityOption" height="240px" />
            <el-empty v-else description="无数据" :image-size="60" />
          </el-card>
        </el-col>
        <el-col :xs="24" :md="14">
          <el-card shadow="never">
            <template #header>告警主机 TOP10</template>
            <EChart v-if="zabbix.host_top.length" :option="hostOption" height="240px" />
            <el-empty v-else description="无数据" :image-size="60" />
          </el-card>
        </el-col>
      </el-row>

      <el-card shadow="never" style="margin-top: 14px">
        <template #header>
          <div class="card-head">
            <span>告警明细</span>
            <span class="text-muted">最多展示 500 条，完整内容请导出 CSV</span>
          </div>
        </template>
        <el-table :data="zabbix.detail" size="small" stripe style="width: 100%">
          <el-table-column label="发生时间" width="170">
            <template #default="{ row }">{{ fmtTime(row.occurred_at) }}</template>
          </el-table-column>
          <el-table-column prop="host" label="主机" min-width="140" show-overflow-tooltip />
          <el-table-column prop="host_ip" label="主机 IP" width="140" />
          <el-table-column label="级别" width="100">
            <template #default="{ row }">
              <el-tag :type="severityTag(row.severity)" size="small">{{ row.severity || '未分级' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.status === 'resolved' ? 'success' : 'danger'" size="small" effect="plain">
                {{ row.status === 'resolved' ? '已恢复' : '未恢复' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="title" label="告警标题" min-width="260" show-overflow-tooltip />
          <template #empty>该时间段无告警数据</template>
        </el-table>
      </el-card>
    </template>

    <!-- MYOPS 报表 -->
    <template v-else>
      <div class="stat-grid">
        <div v-for="s in itopsStats" :key="s.label" class="stat-card">
          <div class="stat-value" :style="{ color: s.color }">{{ s.value }}</div>
          <div class="stat-label">{{ s.label }}</div>
        </div>
      </div>

      <el-card shadow="never" style="margin-top: 14px">
        <template #header>
          <div class="card-head">
            <span>告警与分析报告趋势</span>
            <span class="text-muted">{{ rangeLabel }}</span>
          </div>
        </template>
        <EChart v-if="itops.alert_daily.length" :option="itopsTrendOption" height="260px" />
        <el-empty v-else description="暂无数据" :image-size="70" />
      </el-card>

      <el-row :gutter="14" style="margin-top: 14px">
        <el-col :xs="24" :md="12">
          <el-card shadow="never">
            <template #header>AI 分析情况</template>
            <el-table :data="analysisRows" size="small" border>
              <el-table-column prop="label" label="状态" width="120" />
              <el-table-column prop="count" label="数量" />
              <template #empty>该时间段无分析记录</template>
            </el-table>
          </el-card>
        </el-col>
        <el-col :xs="24" :md="12">
          <el-card shadow="never">
            <template #header>运行概览</template>
            <el-descriptions :column="1" border size="small">
              <el-descriptions-item label="资产总数">{{ itops.summary.assets_total ?? 0 }}</el-descriptions-item>
              <el-descriptions-item label="失联资产">{{ itops.summary.assets_missing ?? 0 }}</el-descriptions-item>
              <el-descriptions-item label="IP 地址">
                {{ itops.summary.ip_used ?? 0 }} / {{ itops.summary.ip_total ?? 0 }}
                （使用率 {{ itops.summary.ip_utilization ?? 0 }}%）
              </el-descriptions-item>
              <el-descriptions-item label="IP 冲突数">{{ itops.summary.ip_conflict ?? 0 }}</el-descriptions-item>
              <el-descriptions-item label="集成">
                已启用 {{ itops.summary.integrations_enabled ?? 0 }} /
                {{ itops.summary.integrations_total ?? 0 }}，异常 {{ itops.summary.integrations_abnormal ?? 0 }}
              </el-descriptions-item>
            </el-descriptions>
          </el-card>
        </el-col>
      </el-row>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { Document, Download, Files, Search } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import api from '../utils/api'
import EChart from '../components/EChart.vue'
import { fmtTime, severityTag } from '../utils/format'

const type = ref('zabbix')
const loading = ref(false)
const exporting = ref(false)
const range = ref(defaultRange())

const zabbix = reactive({
  summary: {},
  severity_dist: {},
  daily: [],
  host_top: [],
  detail: [],
})
const itops = reactive({
  summary: {},
  analysis: {},
  alert_daily: [],
  report_daily: [],
})

function pad(n) {
  return String(n).padStart(2, '0')
}

function defaultRange() {
  const end = new Date()
  const start = new Date()
  start.setDate(end.getDate() - 6)
  const f = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
  return [f(start), f(end)]
}

const rangeLabel = computed(() => `${range.value[0]} ~ ${range.value[1]}`)

function params() {
  return {
    start: new Date(`${range.value[0]}T00:00:00`).toISOString(),
    end: new Date(`${range.value[1]}T23:59:59`).toISOString(),
  }
}

const zabbixStats = computed(() => {
  const s = zabbix.summary || {}
  return [
    { label: '告警总数', value: s.total ?? 0, color: '#409eff' },
    { label: '未恢复', value: s.problem ?? 0, color: '#f56c6c' },
    { label: '已恢复', value: s.resolved ?? 0, color: '#67c23a' },
    { label: '严重 + 灾难', value: s.critical ?? 0, color: '#e6a23c' },
  ]
})

const itopsStats = computed(() => {
  const s = itops.summary || {}
  return [
    { label: '告警接入数', value: s.alerts ?? 0, color: '#409eff' },
    { label: 'AI 分析报告', value: s.reports ?? 0, color: '#67c23a' },
    { label: '分析成功率', value: s.success_rate == null ? '-' : `${s.success_rate}%`, color: '#67c23a' },
    { label: '资产总数', value: s.assets_total ?? 0, color: '#409eff' },
    { label: '失联资产', value: s.assets_missing ?? 0, color: '#f56c6c' },
    { label: 'IP 使用率', value: s.ip_total ? `${s.ip_utilization}%` : '-', color: '#e6a23c' },
  ]
})

const hasSeverity = computed(() => Object.keys(zabbix.severity_dist || {}).length > 0)

const analysisRows = computed(() => {
  const a = itops.analysis || {}
  return [
    { label: '成功', count: a.success ?? 0 },
    { label: '失败', count: a.failed ?? 0 },
    { label: '处理中', count: a.processing ?? 0 },
    { label: '待处理', count: a.pending ?? 0 },
  ]
})

const SEV_COLOR = {
  灾难: '#f56c6c',
  严重: '#f78989',
  一般严重: '#e6a23c',
  警告: '#f3d19e',
  信息: '#909399',
  未分级: '#c0c4cc',
  未分类: '#c0c4cc',
}

const dailyOption = computed(() => ({
  tooltip: { trigger: 'axis' },
  grid: { left: 10, right: 20, top: 20, bottom: 6, containLabel: true },
  xAxis: {
    type: 'category',
    boundaryGap: false,
    data: zabbix.daily.map((d) => d.date.slice(5)),
    axisLabel: { color: '#909399' },
    axisLine: { lineStyle: { color: '#dcdfe6' } },
  },
  yAxis: {
    type: 'value',
    minInterval: 1,
    axisLabel: { color: '#909399' },
    splitLine: { lineStyle: { color: '#ebeef5' } },
  },
  series: [{
    name: '告警数',
    type: 'line',
    smooth: true,
    showSymbol: false,
    data: zabbix.daily.map((d) => d.count),
    lineStyle: { width: 2, color: '#409eff' },
    itemStyle: { color: '#409eff' },
    areaStyle: {
      color: {
        type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
        colorStops: [
          { offset: 0, color: 'rgba(64,158,255,.28)' },
          { offset: 1, color: 'rgba(64,158,255,0)' },
        ],
      },
    },
  }],
}))

const severityOption = computed(() => {
  const dist = zabbix.severity_dist || {}
  return {
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, icon: 'circle', textStyle: { color: '#606266' } },
    series: [{
      type: 'pie',
      radius: ['45%', '68%'],
      center: ['50%', '44%'],
      label: { show: false },
      labelLine: { show: false },
      data: Object.entries(dist).map(([name, value]) => ({
        name, value,
        itemStyle: { color: SEV_COLOR[name] || '#409eff' },
      })),
    }],
  }
})

const hostOption = computed(() => {
  const items = [...(zabbix.host_top || [])].reverse()
  return {
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: { left: 10, right: 30, top: 10, bottom: 6, containLabel: true },
    xAxis: {
      type: 'value',
      minInterval: 1,
      axisLabel: { color: '#909399' },
      splitLine: { lineStyle: { color: '#ebeef5' } },
    },
    yAxis: {
      type: 'category',
      data: items.map((i) => i.host),
      axisLabel: { color: '#606266', width: 110, overflow: 'truncate' },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    series: [{
      type: 'bar',
      barMaxWidth: 14,
      data: items.map((i) => i.total),
      itemStyle: { color: '#409eff', borderRadius: [0, 7, 7, 0] },
      label: { show: true, position: 'right', color: '#606266' },
    }],
  }
})

const itopsTrendOption = computed(() => ({
  tooltip: { trigger: 'axis' },
  legend: { top: 0, right: 0, textStyle: { color: '#606266' } },
  grid: { left: 10, right: 20, top: 36, bottom: 6, containLabel: true },
  xAxis: {
    type: 'category',
    boundaryGap: false,
    data: itops.alert_daily.map((d) => d.date.slice(5)),
    axisLabel: { color: '#909399' },
    axisLine: { lineStyle: { color: '#dcdfe6' } },
  },
  yAxis: {
    type: 'value',
    minInterval: 1,
    axisLabel: { color: '#909399' },
    splitLine: { lineStyle: { color: '#ebeef5' } },
  },
  series: [
    {
      name: '告警接入',
      type: 'line',
      smooth: true,
      showSymbol: false,
      data: itops.alert_daily.map((d) => d.count),
      lineStyle: { width: 2, color: '#409eff' },
      itemStyle: { color: '#409eff' },
      areaStyle: { color: 'rgba(64,158,255,.2)' },
    },
    {
      name: '分析报告',
      type: 'line',
      smooth: true,
      showSymbol: false,
      data: itops.report_daily.map((d) => d.count),
      lineStyle: { width: 2, color: '#67c23a' },
      itemStyle: { color: '#67c23a' },
    },
  ],
}))

async function load() {
  loading.value = true
  try {
    if (type.value === 'zabbix') {
      const { data } = await api.get('/report-output/zabbix', { params: params() })
      Object.assign(zabbix, data)
    } else {
      const { data } = await api.get('/report-output/itops', { params: params() })
      Object.assign(itops, data)
    }
  } finally {
    loading.value = false
  }
}

function openInspection(download) {
  const url = `/api/v1/report-output/zabbix/inspection${download ? '?download=1' : ''}`
  window.open(url, '_blank')
}

async function exportCsv() {
  exporting.value = true
  try {
    const p = params()
    const resp = await api.get(`/report-output/${type.value}/export`, {
      params: p,
      responseType: 'blob',
    })
    const url = URL.createObjectURL(resp.data)
    const a = document.createElement('a')
    a.href = url
    a.download = `${type.value === 'itops' ? 'myops' : 'zabbix'}-report-${range.value[0]}-${range.value[1]}.csv`
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success('已导出 CSV')
  } finally {
    exporting.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.head-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 14px;
  margin-top: 6px;
}
.stat-card {
  padding: 16px 18px;
  background: var(--el-bg-color);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  text-align: center;
}
.stat-value {
  font-size: 26px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}
.stat-label {
  margin-top: 4px;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
</style>
