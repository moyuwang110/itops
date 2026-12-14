<template>
  <div class="screen-root">
    <div class="screen-stage">
      <!-- 顶部栏 -->
      <header class="scr-header">
        <div class="h-left">
          <span class="live-dot"></span>
          <span class="h-title">Zabbix 监控态势大屏</span>
          <span class="h-sub">TREND CENTER · 面向领导与运维团队</span>
        </div>
        <div class="h-right">
          <span v-if="errorMsg" class="h-err">数据获取失败</span>
          <span class="h-meta">最近更新 {{ lastUpdated || '--:--:--' }}</span>
          <span class="h-meta">{{ countdown }}s 后刷新</span>
          <span class="h-clock">{{ clock }}</span>
          <button class="h-btn" :disabled="loading" @click="refreshNow">{{ loading ? '刷新中…' : '刷新' }}</button>
          <button class="h-btn" @click="toggleFullscreen">{{ isFullscreen ? '退出全屏' : '全屏' }}</button>
          <button class="h-btn" @click="goDashboard">返回总览</button>
        </div>
      </header>

      <!-- KPI：4 个核心数字 -->
      <section class="kpi-row">
        <div v-for="k in kpiCards" :key="k.label" class="kpi-card">
          <div class="kpi-icon" :style="{ color: k.color, background: k.bg }">
            <el-icon :size="22"><component :is="k.icon" /></el-icon>
          </div>
          <div class="kpi-body">
            <div class="kpi-value" :style="{ color: k.valueColor || '#eaf6ff' }">{{ k.value }}</div>
            <div class="kpi-sub">{{ k.sub }}</div>
            <div class="kpi-label">{{ k.label }}</div>
          </div>
          <i class="kpi-bar" :style="{ background: k.color }"></i>
        </div>
      </section>

      <!-- 主体：左核心趋势 + 右辅助 -->
      <section class="scr-main">
        <!-- 左列：核心趋势（占 65%） -->
        <div class="col col-left">
          <!-- 核心大趋势：近 7 天告警周趋势（堆叠面积） -->
          <div class="panel panel-core">
            <div class="panel-head">
              <span class="panel-title">近 7 天告警周趋势</span>
              <span class="panel-tip">≥一般严重 · 单位：条</span>
            </div>
            <div v-if="weekTotal" class="chart-wrap"><EChart :option="weekTrendOption" height="100%" /></div>
            <div v-else class="panel-empty">近 7 天暂无高优级别告警</div>
          </div>

          <!-- 告警级别占比（环形） -->
          <div class="panel">
            <div class="panel-head">
              <span class="panel-title">近 7 天告警级别占比</span>
              <span class="panel-tip">≥一般严重 · 共 {{ fmtNum(weekTotal) }} 条</span>
            </div>
            <div v-if="hasSeverityWeek" class="chart-wrap"><EChart :option="severityDonutOption" height="100%" /></div>
            <div v-else class="panel-empty">近 7 天高优级别告警均为 0</div>
          </div>

          <!-- 24h 小时趋势（折线，最小） -->
          <div class="panel">
            <div class="panel-head">
              <span class="panel-title">24 小时告警趋势（小时级）</span>
              <span class="panel-tip">近 24 小时 · 共 {{ fmtNum(hourTotal) }} 条</span>
            </div>
            <div v-if="hourTotal" class="chart-wrap"><EChart :option="hourTrendOption" height="100%" /></div>
            <div v-else class="panel-empty">近 24 小时暂无高优级别告警</div>
          </div>
        </div>

        <!-- 右列：辅助趋势 + TOP5 + 最新告警（占 35%） -->
        <div class="col col-right">
          <!-- 主机告警活跃度周趋势 -->
          <div class="panel panel-host">
            <div class="panel-head">
              <span class="panel-title">主机活跃度周趋势</span>
              <span class="panel-tip">每日有告警主机数 · 峰值 {{ hostPeak }}</span>
            </div>
            <div v-if="hostPeak" class="chart-wrap"><EChart :option="hostTrendOption" height="100%" /></div>
            <div v-else class="panel-empty">近 7 天无主机产生高优告警</div>
          </div>

          <!-- 恢复率周趋势 -->
          <div class="panel panel-recovery">
            <div class="panel-head">
              <span class="panel-title">告警恢复率周趋势</span>
              <span class="panel-tip">%（恢复数 / 当日发生数）</span>
            </div>
            <div v-if="recoveryHasData" class="chart-wrap"><EChart :option="recoveryTrendOption" height="100%" /></div>
            <div v-else class="panel-empty">暂无可计算的恢复率数据</div>
          </div>

          <!-- 资源 TOP5 圆弧（缩小） -->
          <div class="panel ring-panel">
            <div class="panel-head">
              <span class="panel-title">资源消耗 TOP5 主机</span>
              <span class="ring-legend">
                <span><i class="dot" style="background:#22d3ee"></i>CPU</span>
                <span><i class="dot" style="background:#a78bfa"></i>内存</span>
                <span><i class="dot" style="background:#faad14"></i>磁盘</span>
              </span>
            </div>
            <div v-if="topHosts.length" class="ring-row">
              <div v-for="h in topHosts" :key="h.host" class="ring-item"
                   :title="`${h.host}｜CPU ${pct(h.cpu)}%｜内存 ${pct(h.memory)}%｜磁盘 ${pct(h.disk)}%`">
                <div class="ring-chart">
                  <EChart :option="h.option" height="100%" />
                </div>
                <div class="ring-center-label ellipsis" :title="h.host">{{ h.host }}</div>
                <div class="ring-vals mono">
                  <span style="color:#22d3ee">{{ pct(h.cpu) }}</span>
                  <span style="color:#a78bfa">{{ pct(h.memory) }}</span>
                  <span style="color:#faad14">{{ pct(h.disk) }}</span>
                </div>
              </div>
            </div>
            <div v-else class="panel-empty">
              {{ hostUsage.available === false ? 'Zabbix 数据不可用' : '暂无数据' }}
            </div>
          </div>

          <!-- 最新告警（精简 5 条） -->
          <div class="panel alerts-panel">
            <div class="panel-head">
              <span class="panel-title">最新告警</span>
              <span class="panel-tip">≥一般严重 · 近 5 条</span>
            </div>
            <div class="alert-head">
              <span>时间</span>
              <span>主机</span>
              <span>告警标题</span>
              <span>级别</span>
            </div>
            <div class="alert-body">
              <div v-for="a in latestAlerts" :key="a.event_id || a.id"
                   class="alert-row" :class="{ problem: a.status === 'problem' }"
                   title="点击查看告警工作台" @click="openAlert(a)">
                <span class="mono">{{ shortTime(a.occurred_at) }}</span>
                <span class="ellipsis" :title="a.host">{{ a.host || '-' }}</span>
                <span class="ellipsis" :title="a.title">{{ a.title || '-' }}</span>
                <span class="sev">
                  <i class="dot" :style="{ background: sevColor(a.severity) }"></i>{{ a.severity || '未分类' }}
                </span>
              </div>
              <div v-if="!latestAlerts.length" class="panel-empty">暂无告警</div>
            </div>
          </div>
        </div>
      </section>

      <!-- 底部状态条 -->
      <footer class="scr-footer">
        <span>
          <i class="dot" :style="{ background: errorMsg ? '#ff4d4f' : '#22d3ee' }"></i>
          {{ errorMsg ? '数据源异常' : '数据源正常' }}
        </span>
        <span>统计口径：一般严重及以上 · 数据来源 Zabbix · 刷新间隔 30s</span>
        <span>{{ clock }}</span>
      </footer>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import api from '../utils/api'
import EChart from '../components/EChart.vue'

const router = useRouter()

const REFRESH_SECONDS = 30
const MIN_SEVERITY = 3  // 一般严重及以上

// 统一的 ECharts 配色与样式常量（经验 1566426：复用模板）
const AXIS_COLOR = '#8fa3b8'
const TEXT_COLOR = '#cfe3f7'
const SPLIT_COLOR = 'rgba(255,255,255,.06)'
const TOOLTIP_BASE = {
  backgroundColor: 'rgba(8,23,38,.94)',
  borderColor: 'rgba(64,158,255,.35)',
  textStyle: { color: TEXT_COLOR, fontSize: 12 },
}

// -------- 响应式状态 --------
const trends = reactive({
  alert_trend_day: [],
  severity_trend_day: [],
  recovery_rate_trend_day: [],
  alert_trend_hour: [],
  host_alert_trend_day: [],
})
const summary = reactive({
  total_24h: 0,
  severity_dist: {},
  latest_alerts: [],
  status_dist: { problem: 0, resolved: 0 },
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

const clock = ref('')
const countdown = ref(REFRESH_SECONDS)
const lastUpdated = ref('')
const errorMsg = ref('')
const isFullscreen = ref(false)

// -------- 工具函数 --------
function fmtNum(v) {
  if (v === null || v === undefined || v === '') return '0'
  const n = Number(v)
  return Number.isFinite(n) ? n.toLocaleString('zh-CN') : String(v)
}
function pad(n) { return String(n).padStart(2, '0') }
function timeOnly(d) { return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}` }
function shortTime(t) {
  if (!t) return '-'
  const d = new Date(t)
  if (Number.isNaN(d.getTime())) return String(t).slice(-8)
  return timeOnly(d)
}
const SEV_COLOR = { 灾难: '#ff4d4f', 严重: '#ff7a45', 一般严重: '#faad14', 警告: '#e6a23c', 信息: '#8fa3b8', 未分类: '#5c6b7d' }
function sevColor(sev) { return SEV_COLOR[sev] || '#5c6b7d' }

// -------- 派生 KPI --------
const weekTotal = computed(() => trends.alert_trend_day.reduce((s, d) => s + d.total, 0))
const weekCrit = computed(() => trends.alert_trend_day.reduce((s, d) => s + (d.crit || 0), 0))
const weekLatest = computed(() => trends.alert_trend_day[trends.alert_trend_day.length - 1] || { total: 0, crit: 0 })
const dayPrev = computed(() => trends.alert_trend_day[trends.alert_trend_day.length - 2] || { total: 0, crit: 0 })
const latestAlerts = computed(() => (summary.latest_alerts || []).slice(0, 5))

// 今日相对昨日变化：0 显示持平，正数上升、负数下降
function deltaText(v) {
  if (!v) return '持平'
  return v > 0 ? `↑${v}` : `↓${Math.abs(v)}`
}

const kpiCards = computed(() => [
  {
    label: '近 7 天告警（≥一般严重）',
    sub: `今日 ${weekLatest.value.total} 条 · 较昨日 ${deltaText(weekLatest.value.total - dayPrev.value.total)}`,
    value: fmtNum(weekTotal.value),
    icon: 'Bell', color: '#22d3ee', bg: 'rgba(34,211,238,.13)',
  },
  {
    label: '近 7 天 严重 + 灾难',
    sub: `今日 ${weekLatest.value.crit} 条 · 较昨日 ${deltaText(weekLatest.value.crit - dayPrev.value.crit)}`,
    value: fmtNum(weekCrit.value),
    icon: 'CircleClose', color: '#ff7a45', bg: 'rgba(255,122,69,.13)',
    valueColor: weekCrit.value ? '#ffa940' : '#eaf6ff',
  },
  {
    label: '近 24 小时告警',
    sub: `未恢复 ${summary.status_dist.problem || 0} 条`,
    value: fmtNum(summary.total_24h),
    icon: 'Warning', color: '#e6a23c', bg: 'rgba(230,162,60,.13)',
  },
  {
    label: '受监控主机 / 在线',
    sub: hostUsage.available ? `在线率 ${onlineRate.value}%` : 'Zabbix 不可用',
    value: hostUsage.available ? `${fmtNum(hostUsage.availability.available)} / ${fmtNum(hostUsage.host_total)}` : '-',
    icon: 'Monitor', color: '#409eff', bg: 'rgba(64,158,255,.13)',
  },
])

const onlineRate = computed(() => {
  const a = hostUsage.availability || {}
  const total = (a.available || 0) + (a.unavailable || 0) + (a.unknown || 0)
  return total ? Math.round(((a.available || 0) / total) * 100) : 0
})

// -------- 派生趋势数据 --------
const hasSeverityWeek = computed(() => trends.severity_trend_day.some((d) => (d['灾难'] || d['严重'] || d['一般严重'] || 0) > 0))
const hourTotal = computed(() => trends.alert_trend_hour.reduce((s, d) => s + (d.total || 0), 0))
const hostPeak = computed(() => trends.host_alert_trend_day.reduce((m, d) => Math.max(m, d.hosts || 0), 0))
const recoveryHasData = computed(() => trends.recovery_rate_trend_day.some((d) => d.rate != null))

// 近 7 天各级别合计（用于占比环形图）
const severityTotals = computed(() => {
  const t = { 灾难: 0, 严重: 0, 一般严重: 0 }
  trends.severity_trend_day.forEach((d) => {
    t['灾难'] += d['灾难'] || 0
    t['严重'] += d['严重'] || 0
    t['一般严重'] += d['一般严重'] || 0
  })
  return t
})

// 合并 CPU/内存/磁盘 TOP 取前 5 台（复用之前的圆弧逻辑）
const topHosts = computed(() => {
  const map = new Map()
  const merge = (list, field) => {
    ;(list || []).forEach((r) => {
      const key = r.host || r.ip || '-'
      const cur = map.get(key) || { host: r.host || r.ip || '-', cpu: null, memory: null, disk: null }
      if (r[field] != null) cur[field] = Math.max(cur[field] ?? 0, Number(r[field]))
      map.set(key, cur)
    })
  }
  merge(hostUsage.cpu_top, 'cpu')
  merge(hostUsage.memory_top, 'memory')
  merge(hostUsage.disk_top, 'disk')
  return [...map.values()]
    .map((h) => ({ ...h, score: Math.max(h.cpu ?? -1, h.memory ?? -1, h.disk ?? -1) }))
    .filter((h) => h.score >= 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, 5)
    .map((h) => ({ ...h, option: ringOption(h) }))
})

// -------- ECharts 配置（经验：统一模板） --------

// 1. 近 7 天告警周趋势（堆叠面积：总 + 严重+灾难 + 一般严重）
const weekTrendOption = computed(() => {
  const days = trends.alert_trend_day.map((d) => d.date)
  return {
    textStyle: { color: TEXT_COLOR },
    tooltip: { trigger: 'axis', ...TOOLTIP_BASE, axisPointer: { type: 'cross' } },
    legend: {
      top: 2, right: 6, itemWidth: 12, itemHeight: 6,
      textStyle: { color: AXIS_COLOR, fontSize: 12 },
      data: ['一般严重', '严重+灾难', '告警总量'],
    },
    grid: { left: 10, right: 16, top: 40, bottom: 2, containLabel: true },
    xAxis: {
      type: 'category', boundaryGap: false, data: days,
      axisLine: { lineStyle: { color: 'rgba(64,158,255,.25)' } },
      axisTick: { show: false },
      axisLabel: { color: AXIS_COLOR, fontSize: 12 },
    },
    yAxis: {
      type: 'value', minInterval: 1,
      axisLabel: { color: AXIS_COLOR, fontSize: 12 },
      splitLine: { lineStyle: { color: SPLIT_COLOR } },
    },
    series: [
      // 最下层：一般严重（黄色）
      {
        name: '一般严重', type: 'line', smooth: true, stack: 'sev',
        showSymbol: false,
        data: trends.alert_trend_day.map((d) => d.gen || 0),
        lineStyle: { width: 1.5, color: '#faad14' },
        itemStyle: { color: '#faad14' },
        areaStyle: { color: 'rgba(250,173,20,.22)' },
      },
      // 中层：严重+灾难（红色）
      {
        name: '严重+灾难', type: 'line', smooth: true, stack: 'sev',
        showSymbol: false,
        data: trends.alert_trend_day.map((d) => d.crit || 0),
        lineStyle: { width: 1.5, color: '#ff4d4f' },
        itemStyle: { color: '#ff4d4f' },
        areaStyle: { color: 'rgba(255,77,79,.28)' },
      },
      // 顶层：总量边框线（青色，粗，突出）
      {
        name: '告警总量', type: 'line', smooth: true,
        showSymbol: true, symbolSize: 6,
        data: trends.alert_trend_day.map((d) => d.total || 0),
        lineStyle: { width: 2.5, color: '#22d3ee' },
        itemStyle: { color: '#22d3ee', borderColor: '#0a1725', borderWidth: 2 },
        label: { show: true, position: 'top', color: '#eaf6ff', fontSize: 12, fontWeight: 600 },
      },
    ],
  }
})

// 2. 近 7 天告警级别占比（环形 + 中心总数）
const severityDonutOption = computed(() => {
  const entries = [
    { name: '灾难', value: severityTotals.value['灾难'], color: SEV_COLOR['灾难'] },
    { name: '严重', value: severityTotals.value['严重'], color: SEV_COLOR['严重'] },
    { name: '一般严重', value: severityTotals.value['一般严重'], color: SEV_COLOR['一般严重'] },
  ]
  const total = entries.reduce((s, e) => s + e.value, 0)
  return {
    textStyle: { color: TEXT_COLOR },
    tooltip: {
      trigger: 'item', ...TOOLTIP_BASE,
      formatter: (p) => `${p.marker}${p.name}<br/>${p.value} 条（${p.percent}%）`,
    },
    title: {
      text: String(total), subtext: '告警总数',
      left: '34%', top: '36%', textAlign: 'center',
      textStyle: { color: '#eaf6ff', fontSize: 26, fontWeight: 700 },
      subtextStyle: { color: '#6d8aa5', fontSize: 11 },
    },
    legend: {
      orient: 'vertical', right: 4, top: 'middle',
      itemWidth: 9, itemHeight: 9, itemGap: 14,
      textStyle: { color: AXIS_COLOR, fontSize: 11 },
      formatter: (name) => {
        const e = entries.find((x) => x.name === name) || { value: 0 }
        const pctText = total ? Math.round((e.value / total) * 100) : 0
        return `${name}  ${e.value} 条 · ${pctText}%`
      },
    },
    series: [{
      type: 'pie', center: ['34%', '50%'], radius: ['52%', '72%'],
      avoidLabelOverlap: true,
      itemStyle: { borderColor: '#0a1725', borderWidth: 2 },
      label: { show: false }, labelLine: { show: false },
      data: entries.map((e) => ({ name: e.name, value: e.value, itemStyle: { color: e.color } })),
    }],
  }
})

// 3. 24h 小时趋势（折线）
const hourTrendOption = computed(() => {
  const hours = trends.alert_trend_hour.map((d) => d.hour)
  return {
    textStyle: { color: TEXT_COLOR },
    tooltip: { trigger: 'axis', ...TOOLTIP_BASE },
    legend: {
      top: 0, right: 6, itemWidth: 10, itemHeight: 6,
      textStyle: { color: AXIS_COLOR, fontSize: 11 },
      data: ['全部', '未恢复'],
    },
    grid: { left: 6, right: 12, top: 28, bottom: 2, containLabel: true },
    xAxis: {
      type: 'category', boundaryGap: false, data: hours,
      axisLine: { lineStyle: { color: 'rgba(64,158,255,.25)' } },
      axisTick: { show: false },
      axisLabel: { color: AXIS_COLOR, fontSize: 10, interval: 3 },
    },
    yAxis: {
      type: 'value', minInterval: 1,
      axisLabel: { color: AXIS_COLOR, fontSize: 10 },
      splitLine: { lineStyle: { color: SPLIT_COLOR } },
    },
    series: [
      {
        name: '全部', type: 'line', smooth: true, showSymbol: false,
        data: trends.alert_trend_hour.map((d) => d.total),
        lineStyle: { width: 2, color: '#22d3ee' },
        itemStyle: { color: '#22d3ee' },
        areaStyle: { color: 'rgba(34,211,238,.2)' },
        markPoint: {
          symbol: 'roundRect', symbolSize: [38, 20], symbolOffset: [0, -12],
          itemStyle: { color: '#22d3ee' },
          label: { color: '#06131f', fontSize: 10, fontWeight: 700, formatter: '峰值 {c}' },
          data: [{ type: 'max', name: '峰值' }],
        },
      },
      {
        name: '未恢复', type: 'line', smooth: true, showSymbol: false,
        data: trends.alert_trend_hour.map((d) => d.problem),
        lineStyle: { width: 1.5, color: '#ff4d4f' },
        itemStyle: { color: '#ff4d4f' },
      },
    ],
  }
})

// 4. 主机活跃度周趋势（折线）
const hostTrendOption = computed(() => ({
  textStyle: { color: TEXT_COLOR },
  tooltip: { trigger: 'axis', ...TOOLTIP_BASE },
  grid: { left: 8, right: 16, top: 10, bottom: 2, containLabel: true },
  xAxis: {
    type: 'category', boundaryGap: false,
    data: trends.host_alert_trend_day.map((d) => d.date),
    axisLine: { lineStyle: { color: 'rgba(64,158,255,.25)' } },
    axisTick: { show: false },
    axisLabel: { color: AXIS_COLOR, fontSize: 11 },
  },
  yAxis: {
    type: 'value', minInterval: 1,
    axisLabel: { color: AXIS_COLOR, fontSize: 11 },
    splitLine: { lineStyle: { color: SPLIT_COLOR } },
  },
  series: [{
    type: 'line', smooth: true, showSymbol: true, symbolSize: 7,
    data: trends.host_alert_trend_day.map((d) => d.hosts),
    lineStyle: { width: 2, color: '#a78bfa' },
    itemStyle: { color: '#a78bfa', borderColor: '#0a1725', borderWidth: 2 },
    areaStyle: { color: 'rgba(167,139,250,.22)' },
    label: { show: true, position: 'top', color: '#eaf6ff', fontSize: 11 },
  }],
}))

// 5. 恢复率周趋势（折线 + 目标线）
const recoveryTrendOption = computed(() => ({
  textStyle: { color: TEXT_COLOR },
  tooltip: {
    trigger: 'axis', ...TOOLTIP_BASE,
    formatter: (params) => {
      const p = params[0]
      const d = trends.recovery_rate_trend_day[p.dataIndex] || {}
      return `<b>${d.date}</b><br/>恢复率：${d.rate ?? '--'}%<br/>恢复 ${d.resolved} / 发生 ${d.total}`
    },
  },
  grid: { left: 8, right: 16, top: 14, bottom: 2, containLabel: true },
  xAxis: {
    type: 'category', boundaryGap: false,
    data: trends.recovery_rate_trend_day.map((d) => d.date),
    axisLine: { lineStyle: { color: 'rgba(64,158,255,.25)' } },
    axisTick: { show: false },
    axisLabel: { color: AXIS_COLOR, fontSize: 11 },
  },
  yAxis: {
    type: 'value', min: 0, max: 100,
    axisLabel: { color: AXIS_COLOR, fontSize: 11, formatter: '{value}%' },
    splitLine: { lineStyle: { color: SPLIT_COLOR } },
  },
  series: [
    {
      type: 'line', smooth: true, showSymbol: true, symbolSize: 7,
      data: trends.recovery_rate_trend_day.map((d) => d.rate ?? null),
      lineStyle: { width: 2, color: '#67c23a' },
      itemStyle: { color: '#67c23a', borderColor: '#0a1725', borderWidth: 2 },
      areaStyle: {
        color: {
          type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
          colorStops: [
            { offset: 0, color: 'rgba(103,194,58,.28)' },
            { offset: 1, color: 'rgba(103,194,58,0)' },
          ],
        },
      },
      markLine: {
        silent: true, symbol: 'none',
        lineStyle: { color: '#faad14', type: 'dashed', width: 1 },
        data: [{ yAxis: 90, label: { formatter: '目标 90%', color: '#faad14', fontSize: 10 } }],
      },
      label: { show: true, position: 'top', color: '#eaf6ff', fontSize: 11, formatter: (p) => `${p.value ?? '--'}%` },
    },
  ],
}))

// 6. 单台主机三层圆弧（CPU/内存/磁盘）
function ringOption(h) {
  const makeRing = (radius, value, color) => ({
    type: 'gauge', center: ['50%', '50%'], radius,
    startAngle: 90, endAngle: -270, min: 0, max: 100, splitNumber: 0,
    axisLine: { lineStyle: { width: 6, color: [[1, 'rgba(255,255,255,.07)']] } },
    progress: {
      show: true, width: 6, roundCap: true,
      itemStyle: { color: (value ?? 0) >= 90 ? '#ff4d4f' : color },
    },
    pointer: { show: false }, axisTick: { show: false }, splitLine: { show: false },
    axisLabel: { show: false }, detail: { show: false }, title: { show: false },
    data: [{ value: value ?? 0 }], animationDuration: 600,
  })
  return {
    textStyle: { color: TEXT_COLOR },
    tooltip: {
      show: true, ...TOOLTIP_BASE,
      formatter: () => `${h.host}<br/>CPU ${pct(h.cpu)}%<br/>内存 ${pct(h.memory)}%<br/>磁盘 ${pct(h.disk)}%`,
    },
    series: [makeRing('44%', h.cpu, '#22d3ee'), makeRing('56%', h.memory, '#a78bfa'), makeRing('68%', h.disk, '#faad14')],
  }
}

// 百分比展示：空值显示 --
function pct(v) {
  if (v === null || v === undefined || v === '') return '--'
  const n = Number(v)
  return Number.isFinite(n) ? Math.round(n) : '--'
}

// -------- 数据加载 --------
const loading = ref(false)
async function loadAll() {
  if (loading.value) return
  loading.value = true
  try {
    const [tRes, sRes, hRes] = await Promise.all([
      api.get('/dashboard/trends', { params: { min_severity: MIN_SEVERITY } }),
      api.get('/dashboard/summary', { params: { min_severity: MIN_SEVERITY } }),
      api.get('/dashboard/host-usage', { params: { top: 5 }, _silentError: true })
        .catch((e) => ({ data: { available: false, reason: e.response?.data?.message || '监控数据不可用' } })),
    ])
    Object.assign(trends, tRes.data)
    Object.assign(summary, sRes.data)
    Object.assign(hostUsage, hRes.data)
    lastUpdated.value = timeOnly(new Date())
    errorMsg.value = ''
  } catch (e) {
    errorMsg.value = e.response?.data?.message || '数据获取失败'
  } finally {
    loading.value = false
  }
}

// -------- 时钟 / 全屏 --------
let timer = null
function tickSecond() {
  const now = new Date()
  const week = ['日', '一', '二', '三', '四', '五', '六'][now.getDay()]
  clock.value = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} 周${week} ${timeOnly(now)}`
  countdown.value -= 1
  if (countdown.value <= 0) {
    countdown.value = REFRESH_SECONDS
    if (!document.hidden) loadAll()
  }
}
function onVisibilityChange() { if (!document.hidden) loadAll() }
function onFullscreenChange() { isFullscreen.value = !!document.fullscreenElement }
async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) await document.exitFullscreen()
    else await document.documentElement.requestFullscreen()
  } catch {}
}
// 手动刷新：重置倒计时并立即拉取
function refreshNow() {
  countdown.value = REFRESH_SECONDS
  loadAll()
}
// 最新告警点击进入告警工作台（优先 event_id）
function openAlert(a) {
  const key = a.event_id || a.id
  if (key) router.push(`/alerts/${key}`)
}
function goDashboard() {
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {})
  router.push('/dashboard')
}

onMounted(() => {
  onFullscreenChange()
  tickSecond()
  document.addEventListener('visibilitychange', onVisibilityChange)
  document.addEventListener('fullscreenchange', onFullscreenChange)
  timer = setInterval(tickSecond, 1000)
  loadAll()
})
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  document.removeEventListener('fullscreenchange', onFullscreenChange)
})
</script>

<style scoped>
/* ========== 基础骨架 ========== */
.screen-root {
  position: fixed; inset: 0; overflow: hidden;
  background:
    radial-gradient(1200px 620px at 50% -12%, rgba(34,211,238,.1), transparent 62%),
    radial-gradient(900px 520px at 0% 105%, rgba(64,158,255,.1), transparent 62%),
    #060d1a;
  color: #cfe3f7;
  font-family: -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif;
}
.screen-stage {
  width: 100%; height: 100%;
  display: flex; flex-direction: column;
  padding: clamp(10px, 1.5vh, 18px) clamp(12px, 1.2vw, 26px);
  box-sizing: border-box;
}

/* ========== 顶部 ========== */
.scr-header {
  flex: 0 0 clamp(46px, 5.4vh, 60px);
  display: flex; align-items: center; justify-content: space-between;
  padding: 0 18px;
  border-bottom: 1px solid rgba(64,158,255,.22);
  background: linear-gradient(90deg, rgba(34,211,238,.14), rgba(34,211,238,0) 58%);
  border-radius: 6px;
}
.h-left { display: flex; align-items: baseline; gap: 14px; }
.live-dot {
  width: 9px; height: 9px; border-radius: 50%;
  background: #22d3ee; box-shadow: 0 0 0 0 rgba(34,211,238,.6);
  animation: pulse 1.8s infinite; align-self: center;
}
@keyframes pulse {
  0%{box-shadow:0 0 0 0 rgba(34,211,238,.55)}
  70%{box-shadow:0 0 0 10px rgba(34,211,238,0)}
  100%{box-shadow:0 0 0 0 rgba(34,211,238,0)}
}
.h-title {
  font-size: clamp(18px, 1.6vw, 28px); font-weight: 700;
  letter-spacing: clamp(1px, .2vw, 3px); color: #eaf6ff;
  text-shadow: 0 0 18px rgba(34,211,238,.55); white-space: nowrap;
}
.h-sub { font-size: 11px; letter-spacing: 2px; color: #53708c; white-space: nowrap; }
.h-right { display: flex; align-items: center; gap: clamp(8px, .8vw, 16px); }
.h-clock { font-size: clamp(15px, 1.2vw, 20px); font-weight: 600; color: #eaf6ff; font-variant-numeric: tabular-nums; white-space: nowrap; }
.h-meta { font-size: 12px; color: #8fa3b8; }
.h-err { font-size: 12px; color: #ff7875; border: 1px solid rgba(255,77,79,.45); background: rgba(255,77,79,.14); border-radius: 3px; padding: 2px 8px; }
.h-btn { font-size: 12px; color: #9fd8ff; background: rgba(34,211,238,.08); border: 1px solid rgba(34,211,238,.35); border-radius: 3px; padding: 4px 12px; cursor: pointer; transition: all .2s; }
.h-btn:hover { color: #eaf6ff; background: rgba(34,211,238,.2); box-shadow: 0 0 12px rgba(34,211,238,.35); }

/* ========== KPI ========== */
.kpi-row {
  flex: 0 0 clamp(86px, 10vh, 112px);
  display: grid; grid-template-columns: repeat(4, 1fr);
  gap: clamp(8px, .8vw, 16px); margin-top: clamp(8px, 1.4vh, 16px);
}
.kpi-card {
  position: relative; display: flex; align-items: center; gap: 14px;
  padding: 0 20px; overflow: hidden;
  background: linear-gradient(180deg, rgba(18,40,66,.85), rgba(10,23,38,.78));
  border: 1px solid rgba(64,158,255,.22); border-radius: 6px;
}
.kpi-card::after { content: ''; position: absolute; inset: 0; pointer-events: none; background: radial-gradient(130px 80px at 88% 8%, rgba(34,211,238,.14), transparent 70%); }
.kpi-icon { width: 46px; height: 46px; border-radius: 10px; display: flex; align-items: center; justify-content: center; flex: 0 0 auto; }
.kpi-value { font-size: clamp(22px, 2vw, 32px); font-weight: 700; line-height: 1.1; font-variant-numeric: tabular-nums; text-shadow: 0 0 16px rgba(34,211,238,.35); }
.kpi-sub {
  font-size: 11px; color: #6d8aa5; margin-top: 2px;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.kpi-label { font-size: 13px; color: #cfe3f7; margin-top: 1px; letter-spacing: 0.5px; }
.kpi-bar { position: absolute; left: 0; bottom: 0; width: 100%; height: 2px; opacity: .6; }

/* ========== 主体布局 ========== */
.scr-main {
  flex: 1 1 auto; display: flex; gap: 14px; margin-top: 14px; min-height: 0;
}
.col { display: flex; flex-direction: column; gap: 12px; min-height: 0; }
.col-left { flex: 1 1 65%; min-width: 0; }
.col-right { flex: 0 0 35%; min-width: 380px; }
.panel {
  position: relative; display: flex; flex-direction: column; min-height: 0; overflow: hidden;
  flex: 1 1 0; /* 趋势面板平分剩余高度，避免图表容器高度为 0 */
  padding: 8px 12px 10px;
  background: linear-gradient(180deg, rgba(14,31,52,.86), rgba(9,21,36,.82));
  border: 1px solid rgba(64,158,255,.22); border-radius: 6px;
}
/* 左列：核心趋势 46%，另外两张各 27%；右列：两张趋势各 22%、圆弧 26%、列表占剩余 */
.panel-core { flex: 0 0 46%; }
.panel-host, .panel-recovery { flex: 0 0 22%; }
.panel-head { flex: 0 0 26px; display: flex; align-items: center; justify-content: space-between; }
.panel-title {
  position: relative; padding-left: 14px;
  font-size: clamp(13px, .92vw, 16px); font-weight: 600; letter-spacing: 1px;
  color: #e3f2ff; white-space: nowrap;
}
.panel-title::before {
  content: ''; position: absolute; left: 0; top: 50%; transform: translateY(-50%);
  width: 3px; height: 13px; background: #22d3ee; box-shadow: 0 0 8px rgba(34,211,238,.8);
}
.panel-tip { font-size: 11px; color: #8fa3b8; white-space: nowrap; }
.panel-empty { flex: 1 1 auto; display: flex; align-items: center; justify-content: center; font-size: 12px; color: #5f7891; }
.chart-wrap { flex: 1 1 0; min-height: 0; position: relative; }

/* ========== 右列圆弧 ========== */
.ring-panel { flex: 0 0 26%; }
.ring-row { flex: 1 1 auto; display: flex; gap: 4px; min-height: 0; }
.ring-item { flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; }
.ring-chart { position: relative; flex: 1 1 0; min-height: 0; }
.ring-center-label {
  flex: 0 0 auto; text-align: center;
  font-size: 10px; color: #cfe3f7; margin-top: -2px; padding: 0 2px;
}
.ring-legend { display: flex; align-items: center; gap: 10px; font-size: 11px; color: #8fa3b8; white-space: nowrap; }
.ring-legend .dot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; margin-right: 4px; vertical-align: 1px; }
.ring-vals {
  flex: 0 0 auto; display: flex; justify-content: center; gap: 6px;
  font-size: 10px; line-height: 1.3; font-variant-numeric: tabular-nums;
}

/* ========== 最新告警 ========== */
.alerts-panel { flex: 1 1 0; }
.alert-head, .alert-row {
  display: grid; grid-template-columns: 78px 140px 1fr 80px;
  align-items: center; gap: 10px;
}
.alert-head {
  flex: 0 0 26px; padding: 0 10px; margin-top: 4px;
  font-size: 12px; color: #6d8aa5; background: rgba(64,158,255,.08); border-radius: 3px;
}
.alert-body { flex: 1 1 auto; min-height: 0; overflow-y: auto; padding-top: 2px; }
.alert-row {
  height: 38px; padding: 0 10px; font-size: 12px; cursor: pointer;
  border-bottom: 1px dashed rgba(64,158,255,.12);
  transition: background .15s ease;
}
.alert-row:nth-child(odd) { background: rgba(64,158,255,.04); }
.alert-row:hover { background: rgba(34,211,238,.13); }
.alert-row.problem { box-shadow: inset 2px 0 0 rgba(255,77,79,.65); }
.mono { font-variant-numeric: tabular-nums; color: #8fa3b8; font-size: 11px; }
.ellipsis { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.sev { display: flex; align-items: center; gap: 5px; font-size: 11px; }
.dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; flex: 0 0 auto; }
.alert-body::-webkit-scrollbar { width: 4px; }
.alert-body::-webkit-scrollbar-thumb { background: rgba(64,158,255,.35); border-radius: 2px; }

/* ========== 底部 ========== */
.scr-footer {
  flex: 0 0 30px; margin-top: 8px;
  display: flex; align-items: center; justify-content: space-between;
  padding: 0 6px; font-size: 12px; color: #5f7891;
  border-top: 1px solid rgba(64,158,255,.14);
}
.scr-footer span { display: flex; align-items: center; gap: 6px; }

/* ========== 响应式 ========== */
@media (max-width: 1500px) {
  .h-sub { display: none; }
  .col-right { flex-basis: 38%; }
}
@media (max-width: 1280px) {
  .h-meta { display: none; }
  .alert-head, .alert-row { grid-template-columns: 68px 110px 1fr 72px; gap: 6px; }
  .col-right { flex-basis: 40%; min-width: 340px; }
}
@media (max-height: 760px) {
  .h-sub { display: none; }
  .scr-footer { display: none; }
  .kpi-icon { width: 38px; height: 38px; }
  .ring-center-label, .ring-vals { display: none; }
}
</style>
