<template>
  <div class="page-container">
    <h2 class="page-title">服务器运行分析</h2>

    <!-- 顶部筛选栏 -->
    <el-card shadow="never" class="toolbar">
      <div class="toolbar-row">
        <el-select v-model="hostIds" multiple collapse-tags collapse-tags-tooltip
                   filterable placeholder="选择服务器 / 虚拟机（可多选，最多 10 台）"
                   style="min-width: 300px; max-width: 420px" :loading="hostLoading"
                   :multiple-limit="10">
          <el-option v-for="h in hosts" :key="h.host_id"
                     :label="`${h.name || h.host} (${h.ip || '-'})`" :value="h.host_id" />
        </el-select>
        <el-date-picker v-model="range" type="datetimerange" :shortcuts="shortcuts"
                        start-placeholder="开始时间" end-placeholder="结束时间"
                        format="YYYY-MM-DD HH:mm" value-format="x"
                        :clearable="false" style="width: 360px" @change="load" />
        <el-button type="primary" :icon="Search" :loading="loading" @click="load">查询</el-button>
        <el-dropdown v-if="analysis" trigger="click" @command="onExport">
          <el-button type="success" :loading="exporting">
            <el-icon style="margin-right:5px"><Download /></el-icon>
            导出<el-icon style="margin-left:3px"><ArrowDown /></el-icon>
          </el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="xlsx">Excel 工作簿（原始数据 + 汇总）</el-dropdown-item>
              <el-dropdown-item command="html">HTML 报告（图表排版，可直接打开）</el-dropdown-item>
              <el-dropdown-item command="pdf">PDF 报告（浏览器打印排版）</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <span v-if="analysis" class="toolbar-summary">
          <span class="muted">
            {{ okCount }}/{{ analysis.results.length }} 台成功 · 监控点 {{ totalPoints }} · 异常 {{ totalAnom }} · 缺口 {{ totalGaps }}
          </span>
        </span>
      </div>
    </el-card>

    <div v-loading="loading" class="content">
      <el-empty v-if="!analysis && !loading"
                description="选择服务器（可多选）与时间范围后点击「查询」，查看运行指标、异常归纳并导出报告" />
      <template v-else-if="analysis && analysis.results.length">
        <el-tabs v-model="activeTab" type="card" class="host-tabs">
          <el-tab-pane v-for="(r, i) in analysis.results" :key="r.host.host_id"
                       :name="String(i)">
            <template #label>
              <span :class="{ 'tab-err': r.error }">{{ hostTitle(r) }}</span>
            </template>

            <el-alert v-if="r.error" type="error" :closable="false" class="mb12"
                      :title="`主机 ${hostTitle(r)} 分析失败`" :description="r.error" />
            <template v-else>
              <!-- 关键指标汇总卡片 -->
              <div class="kpi-grid">
                <div v-for="c in kpiCards(r)" :key="c.label" class="kpi-card">
                  <div class="kpi-label">{{ c.label }}</div>
                  <div class="kpi-value" :style="{ color: c.color || '' }">{{ c.value }}</div>
                  <div class="kpi-sub">{{ c.sub }}</div>
                </div>
              </div>

              <el-alert v-if="r.fetch_errors?.length" type="warning" :closable="false"
                        :title="`部分监控项取数失败：${r.fetch_errors.join('；')}`" class="mb12" />
              <el-alert v-if="r.missing_categories?.length" type="info" :closable="false" class="mb12"
                        :title="`该主机未监控以下类别项：${r.missing_categories.map(c => categoryLabel[c] || c).join('、')}`" />

              <!-- CPU / 内存使用率 -->
              <el-card v-if="cpuMemMetrics(r).length" shadow="never" class="mb12">
                <template #header><span class="card-title">CPU / 内存使用率（%）</span></template>
                <EChart :option="cpuMemOption(r)" height="300px" />
              </el-card>

              <!-- 磁盘空间 -->
              <el-card v-if="ofCat(r, 'disk_space').length" shadow="never" class="mb12">
                <template #header><span class="card-title">磁盘空间使用率（%）· 各文件系统</span></template>
                <EChart :option="diskSpaceOption(r)" height="300px" />
              </el-card>

              <!-- 磁盘 IO -->
              <el-card v-if="ofCat(r, 'disk_io').length" shadow="never" class="mb12">
                <template #header><span class="card-title">磁盘 IO · {{ ioUnits(r) }}</span></template>
                <EChart :option="diskIoOption(r)" height="300px" />
              </el-card>

              <!-- 网络带宽 -->
              <el-card v-if="ofCat(r, 'network').length" shadow="never" class="mb12">
                <template #header><span class="card-title">网络带宽 · {{ netUnits(r) }}</span></template>
                <EChart :option="networkOption(r)" height="300px" />
              </el-card>

              <!-- 进程数 -->
              <el-card v-if="ofCat(r, 'process').length" shadow="never" class="mb12">
                <template #header><span class="card-title">进程数（个）</span></template>
                <EChart :option="processOption(r)" height="240px" />
              </el-card>

              <!-- 指标明细 -->
              <el-card shadow="never" class="mb12">
                <template #header>
                  <span class="card-title">指标统计明细</span>
                  <el-tag :type="overallTag(r)" effect="dark" size="small" style="margin-left:8px">
                    {{ r.overall.status_label }}
                  </el-tag>
                </template>
                <el-table :data="r.metrics" size="small" border>
                  <el-table-column prop="category_label" label="类别" width="90" />
                  <el-table-column prop="name" label="指标名称" min-width="170" show-overflow-tooltip />
                  <el-table-column prop="key_" label="Key" min-width="160" show-overflow-tooltip />
                  <el-table-column label="来源" width="72">
                    <template #default="{ row }">
                      <el-tag size="small" effect="plain">{{ row.source === 'history' ? '历史值' : '小时聚合' }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="summary.count" label="点数" width="80" align="right" />
                  <el-table-column label="最小" width="80" align="right">
                    <template #default="{ row }">{{ fmtNum(row.summary.min) }}</template>
                  </el-table-column>
                  <el-table-column label="平均" width="80" align="right">
                    <template #default="{ row }">{{ fmtNum(row.summary.avg) }}</template>
                  </el-table-column>
                  <el-table-column label="最大" width="80" align="right">
                    <template #default="{ row }">{{ fmtNum(row.summary.max) }}</template>
                  </el-table-column>
                  <el-table-column label="最新" width="80" align="right">
                    <template #default="{ row }">{{ fmtNum(row.summary.last) }}</template>
                  </el-table-column>
                  <el-table-column label="P95" width="80" align="right">
                    <template #default="{ row }">{{ fmtNum(row.summary.p95) }}</template>
                  </el-table-column>
                  <el-table-column label="异常" width="70" align="right">
                    <template #default="{ row }">{{ row.anomalies.count }}</template>
                  </el-table-column>
                  <el-table-column label="状态" width="76">
                    <template #default="{ row }">
                      <el-tag size="small" :type="levelTag(row.anomalies.level)">
                        {{ levelLabel(row.anomalies.level) }}
                      </el-tag>
                    </template>
                  </el-table-column>
                </el-table>
              </el-card>

              <!-- 异常归纳 -->
              <el-card shadow="never">
                <template #header><span class="card-title">异常归纳与数据缺口</span></template>
                <el-table :data="r.issues" size="small" border :max-height="320">
                  <el-table-column label="级别" width="90">
                    <template #default="{ row }">
                      <el-tag size="small" :type="levelTag(row.level)" effect="dark">
                        {{ levelLabel(row.level) }}
                      </el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column label="类别" width="90">
                    <template #default="{ row }">{{ categoryLabel[row.category] || row.category }}</template>
                  </el-table-column>
                  <el-table-column prop="metric" label="指标" min-width="170" show-overflow-tooltip />
                  <el-table-column prop="message" label="说明" min-width="380" show-overflow-tooltip />
                  <template #empty><el-empty description="所选时间窗口内无异常" :image-size="60" /></template>
                </el-table>
              </el-card>
            </template>
          </el-tab-pane>
        </el-tabs>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ArrowDown, Download, Search } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import api from '../../utils/api'
import EChart from '../../components/EChart.vue'
import { useThemeStore } from '../../stores/theme'

const theme = useThemeStore()
const hosts = ref([])
const hostLoading = ref(false)
const hostIds = ref([])
const range = ref([Date.now() - 24 * 3600e3, Date.now()])
const loading = ref(false)
const exporting = ref(false)
const analysis = ref(null)   // { window, results: [...] }
const activeTab = ref('0')

const categoryLabel = { cpu: 'CPU', memory: '内存', disk_space: '磁盘空间', disk_io: '磁盘IO', network: '网络带宽', process: '进程' }

const shortcuts = [
  { text: '近1小时', value: () => [new Date(Date.now() - 3600e3), new Date()] },
  { text: '近24小时', value: () => [new Date(Date.now() - 24 * 3600e3), new Date()] },
  { text: '近7天', value: () => [new Date(Date.now() - 7 * 24 * 3600e3), new Date()] },
  { text: '近30天', value: () => [new Date(Date.now() - 30 * 24 * 3600e3), new Date()] },
]

const okResults = computed(() => (analysis.value?.results || []).filter((r) => !r.error))
const okCount = computed(() => okResults.value.length)
const totalPoints = computed(() => okResults.value.reduce((s, r) => s + r.overall.total_points, 0))
const totalAnom = computed(() => okResults.value.reduce((s, r) => s + r.overall.total_anomalies, 0))
const totalGaps = computed(() => okResults.value.reduce((s, r) => s + r.overall.total_gaps, 0))

function hostTitle(r) {
  const h = r.host || {}
  const name = h.name && h.name !== h.host ? `${h.name}` : (h.host || h.host_id)
  return r.error ? `${name}（失败）` : name
}
function overallTag(r) {
  return ({ normal: 'success', warning: 'warning', critical: 'danger' })[r.overall?.status] || 'info'
}

// ---------- 每主机数据视图 ----------
function ofCat(r, cat) {
  return (r.metrics || []).filter((m) => m.category === cat)
}
function primaryOf(r, cat) {
  const items = ofCat(r, cat)
  if (!items.length) return []
  const primary = items.find((m) => m.primary)
  return [primary || items[0]]
}
function cpuMemMetrics(r) {
  return [...primaryOf(r, 'cpu'), ...primaryOf(r, 'memory')]
}
function ioUnits(r) { return ofCat(r, 'disk_io')[0]?.units || 'Bps' }
function netUnits(r) { return ofCat(r, 'network')[0]?.units || 'Bps' }

function kpiCards(r) {
  const agg = {}
  for (const m of r.metrics || []) {
    const s = m.summary
    const a = (agg[m.category] ||= { max: null, avgSum: 0, count: 0, last: null })
    if (s.max != null) a.max = a.max == null ? s.max : Math.max(a.max, s.max)
    if (s.avg != null && s.count) { a.avgSum += s.avg * s.count; a.count += s.count }
    if (s.last != null) a.last = s.last
  }
  const f = (v) => (v == null ? '--' : Number(v).toFixed(1))
  const avgOf = (c) => (agg[c] ? f(agg[c].avgSum / Math.max(agg[c].count, 1)) : '--')
  return [
    { label: 'CPU 使用率 %', value: f(agg.cpu?.max ?? null), sub: `均值 ${avgOf('cpu')}`, color: '#409eff' },
    { label: '内存使用率 %', value: f(agg.memory?.max ?? null), sub: `均值 ${avgOf('memory')}`, color: '#a78bfa' },
    { label: '磁盘空间峰值 %', value: f(agg.disk_space?.max ?? null), sub: '各文件系统最大值', color: '#faad14' },
    { label: '网络 / IO 峰值', value: `${f(Math.max(agg.network?.max ?? 0, agg.disk_io?.max ?? 0))}`, sub: `${netUnits(r)}`, color: '#22d3ee' },
    { label: '进程数（最新）', value: agg.process?.last ?? '--', sub: 'proc.num 最新值', color: '#67c23a' },
    { label: '监控点总数', value: r.overall.total_points, sub: '全量拉取无遗漏', color: '' },
    { label: '异常点', value: r.overall.total_anomalies, sub: '超阈值 / 尖峰', color: r.overall.total_anomalies ? '#ff7a45' : '' },
    { label: '数据缺口', value: r.overall.total_gaps, sub: '按中位间隔检测', color: r.overall.total_gaps ? '#ff7a45' : '' },
  ]
}

// ---------- 图表 ----------
function axisColor() { return theme.isDark ? '#c9d1d9' : '#606266' }
function splitColor() { return theme.isDark ? 'rgba(255,255,255,.08)' : 'rgba(0,0,0,.06)' }

function anomalyMarkPoints(m, cap = 30) {
  const pts = (m.anomalies.points || []).slice(-cap)
  return pts.map((p) => ({
    coord: [p.ts * 1000, p.value],
    itemStyle: { color: p.level === 'critical' ? '#ff4d4f' : '#faad14' },
  }))
}

function baseOption(units, fmt) {
  return {
    tooltip: { trigger: 'axis', valueFormatter: (v) => `${fmt ? fmt(v) : v} ${units || ''}`.trim() },
    legend: { top: 0, textStyle: { color: axisColor() } },
    grid: { left: 56, right: 18, top: 30, bottom: 42 },
    xAxis: {
      type: 'time',
      axisLabel: { color: axisColor(), formatter: (v) => new Date(v).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }) },
    },
    yAxis: {
      type: 'value', name: units || '',
      axisLabel: { color: axisColor(), formatter: fmt },
      splitLine: { lineStyle: { color: splitColor() } },
      nameTextStyle: { color: axisColor() },
    },
  }
}

function percentSeries(m, color) {
  return {
    name: `${categoryLabel[m.category]}·${m.name}`, type: 'line', smooth: true,
    showSymbol: false, sampling: 'lttb',
    data: m.display.map((p) => [p.ts * 1000, p.value]),
    lineStyle: { width: 1.6, color }, itemStyle: { color },
    markLine: {
      silent: true, symbol: 'none', label: { formatter: '{c}%' },
      lineStyle: { type: 'dashed' },
      data: [
        { yAxis: 90, lineStyle: { color: '#faad14' }, label: { color: '#faad14' } },
        { yAxis: 95, lineStyle: { color: '#ff4d4f' }, label: { color: '#ff4d4f' } },
      ],
    },
    markPoint: { symbolSize: 9, data: anomalyMarkPoints(m) },
  }
}

function rateSeries(m, i, readColor, writeColor) {
  const color = /read|读/i.test(m.name) ? readColor
    : /write|写/i.test(m.name) ? writeColor
      : FS_COLORS[i % FS_COLORS.length]
  return {
    name: m.name, type: 'line', smooth: true, showSymbol: false, sampling: 'lttb',
    data: m.display.map((p) => [p.ts * 1000, p.value]),
    lineStyle: { width: 1.4, color }, itemStyle: { color },
    markPoint: { symbolSize: 9, data: anomalyMarkPoints(m) },
  }
}

const FS_COLORS = ['#409eff', '#67c23a', '#faad14', '#ff7a45', '#a78bfa', '#22d3ee', '#ff4d4f']

function cpuMemOption(r) {
  const opt = baseOption('%')
  opt.series = cpuMemMetrics(r).map((m) =>
    percentSeries(m, m.category === 'cpu' ? '#409eff' : '#a78bfa'))
  return opt
}
function diskSpaceOption(r) {
  const items = ofCat(r, 'disk_space')
  const opt = baseOption('%')
  opt.series = items.map((m, i) => ({
    name: m.name, type: 'line', smooth: true, showSymbol: false, sampling: 'lttb',
    data: m.display.map((p) => [p.ts * 1000, p.value]),
    lineStyle: { width: 1.4, color: FS_COLORS[i % FS_COLORS.length] },
    itemStyle: { color: FS_COLORS[i % FS_COLORS.length] },
    markLine: i === 0 ? {
      silent: true, symbol: 'none', label: { formatter: '{c}%' },
      lineStyle: { type: 'dashed' },
      data: [{ yAxis: 90, lineStyle: { color: '#faad14' }, label: { color: '#faad14' } }],
    } : undefined,
    markPoint: { symbolSize: 9, data: anomalyMarkPoints(m) },
  }))
  return opt
}
function diskIoOption(r) {
  const opt = baseOption(ioUnits(r), fmtRate)
  opt.series = ofCat(r, 'disk_io').map((m, i) => rateSeries(m, i, '#22d3ee', '#faad14'))
  return opt
}
function networkOption(r) {
  const opt = baseOption(netUnits(r), fmtRate)
  opt.series = ofCat(r, 'network').map((m, i) =>
    /in|入/i.test(m.name) ? rateSeries(m, i, '#409eff', '#67c23a') : rateSeries(m, i, '#67c23a', '#22d3ee'))
  return opt
}
function processOption(r) {
  const opt = baseOption('')
  opt.series = ofCat(r, 'process').map((m, i) => ({
    name: m.name, type: 'line', smooth: true, showSymbol: false, sampling: 'lttb',
    data: m.display.map((p) => [p.ts * 1000, p.value]),
    lineStyle: { width: 1.4, color: FS_COLORS[i % FS_COLORS.length] },
    itemStyle: { color: FS_COLORS[i % FS_COLORS.length] },
  }))
  return opt
}

// ---------- 工具 ----------
function fmtNum(v) {
  if (v == null) return '--'
  const n = Number(v)
  return Number.isFinite(n) ? (Math.abs(n) >= 100 ? n.toFixed(0) : n.toFixed(2).replace(/\.?0+$/, '')) : '--'
}
function fmtRate(v) {
  if (v == null || !Number.isFinite(Number(v))) return '--'
  const units = ['', 'K', 'M', 'G', 'T']
  let n = Number(v); let i = 0
  while (n >= 1000 && i < units.length - 1) { n /= 1000; i++ }
  return `${n >= 100 ? n.toFixed(0) : n.toFixed(1)}${units[i]}`
}
function levelTag(level) {
  return { normal: 'success', warning: 'warning', critical: 'danger', gap: 'info' }[level] || 'info'
}
function levelLabel(level) {
  return { normal: '正常', warning: '警告', critical: '严重', gap: '缺口' }[level] || level
}

function sec(ms) { return Math.floor(Number(ms) / 1000) }

async function loadHosts() {
  hostLoading.value = true
  try {
    const { data } = await api.get('/zabbix/hosts', { params: { limit: 500 } })
    hosts.value = data
  } finally { hostLoading.value = false }
}

async function load() {
  if (!hostIds.value.length) {
    ElMessage.warning('请先选择至少一台主机')
    return
  }
  if (!range.value || range.value.length !== 2) {
    ElMessage.warning('请选择查询时间范围')
    return
  }
  loading.value = true
  analysis.value = null
  try {
    const { data } = await api.get('/host-runtime/analysis', {
      params: { host_ids: hostIds.value, start: sec(range.value[0]), end: sec(range.value[1]) },
    })
    analysis.value = data
    activeTab.value = String(
      Math.max(0, data.results.findIndex((r) => !r.error)))
  } catch {
    analysis.value = null
  } finally { loading.value = false }
}

// ---------- 导出 ----------
function exportQuery(format) {
  const qs = new URLSearchParams()
  hostIds.value.forEach((h) => qs.append('host_ids', h))
  qs.append('start', sec(range.value[0]))
  qs.append('end', sec(range.value[1]))
  qs.append('format', format)
  return `/api/v1/host-runtime/export?${qs.toString()}`
}

function onExport(cmd) {
  if (!analysis.value) return
  if (cmd === 'pdf' || cmd === 'html') {
    // HTML 下载 / PDF 打印：直接打开接口地址（同源携带登录 Cookie）
    window.open(exportQuery(cmd), '_blank')
    return
  }
  exporting.value = true
  api.get('/host-runtime/export', {
    params: { host_ids: hostIds.value, start: sec(range.value[0]), end: sec(range.value[1]), format: 'xlsx' },
    responseType: 'blob',
  }).then((res) => {
    const blob = new Blob([res.data], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    const names = okResults.value.slice(0, 3).map((r) => hostTitle(r)).join('-')
    const s = new Date(Number(range.value[0])).toLocaleString('zh-CN', { hour12: false }).replaceAll('/', '-').replaceAll(':', '')
    const e = new Date(Number(range.value[1])).toLocaleString('zh-CN', { hour12: false }).replaceAll('/', '-').replaceAll(':', '')
    a.download = `运行分析_${names}_${s}-${e}.xlsx`
    a.click()
    URL.revokeObjectURL(a.href)
    ElMessage.success('Excel 导出成功')
  }).finally(() => { exporting.value = false })
}

onMounted(loadHosts)
</script>

<style scoped>
.toolbar-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.toolbar-summary { display: flex; align-items: center; gap: 10px; margin-left: auto; }
.muted { color: var(--el-text-color-secondary); font-size: 12px; }
.content { margin-top: 12px; min-height: 200px; }
.mb12 { margin-bottom: 12px; }
.card-title { font-weight: 600; font-size: 14px; }
.host-tabs :deep(.el-tabs__item) { font-size: 13px; }
.tab-err { color: var(--el-color-danger); }
.kpi-grid {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 10px; margin-bottom: 12px;
}
.kpi-card {
  background: var(--el-fill-color-light); border-radius: 8px;
  padding: 12px 14px; border: 1px solid var(--el-border-color-lighter);
}
.kpi-label { font-size: 12px; color: var(--el-text-color-secondary); }
.kpi-value { font-size: 22px; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }
.kpi-sub { font-size: 11px; color: var(--el-text-color-secondary); margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
</style>
