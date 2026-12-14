<template>
  <div class="page-container">
    <h2 class="page-title">关系拓扑</h2>

    <el-card shadow="never">
      <div class="toolbar">
        <el-select v-model="rootId" filterable remote reserve-keyword :remote-method="searchRoots"
                   placeholder="选择根节点（名称 / IP）" style="width: 300px" @change="loadGraph">
          <el-option v-for="o in rootOptions" :key="o.id"
                     :label="`${o.name}（${o.type_name}）`" :value="o.id" />
        </el-select>
        <el-select v-model="depth" style="width: 130px" @change="loadGraph">
          <el-option label="展开 1 层" :value="1" />
          <el-option label="展开 2 层" :value="2" />
        </el-select>
        <el-button type="primary" :icon="Search" :loading="loading" @click="loadGraph">查看</el-button>
        <span class="flex-grow" />
        <span class="text-muted">双击节点可展开下一跳；虚线边为自动推断关系</span>
        <el-button :icon="Refresh" :loading="loading" @click="loadGraph">刷新</el-button>
      </div>

      <el-alert v-if="truncated" class="tip" type="warning" :closable="false" show-icon
                title="节点数量过多，已按上限截断，请选择更具体的根节点" />

      <div v-loading="loading" class="chart-wrap">
        <el-empty v-if="!nodes.length && !loading" description="请选择根节点查看关系拓扑" />
        <div v-else ref="chartRef" class="chart"></div>
      </div>

      <el-table v-if="edges.length" :data="edges" border size="small" class="rel-table">
        <el-table-column prop="src_name" label="源资产" min-width="160" show-overflow-tooltip />
        <el-table-column label="关系" width="140">
          <template #default="{ row }">{{ relLabels[row.relation_type] || row.relation_type }}</template>
        </el-table-column>
        <el-table-column prop="dst_name" label="目标资产" min-width="160" show-overflow-tooltip />
        <el-table-column label="来源" width="110" align="center">
          <template #default="{ row }">
            <el-tag :type="row.source === 'inferred' ? 'warning' : 'success'" size="small" effect="plain">
              {{ row.source === 'inferred' ? `推断 ${row.confidence}` : '人工确认' }}
            </el-tag>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Refresh, Search } from '@element-plus/icons-vue'
import * as echarts from 'echarts'
import api from '../../utils/api'

const relLabels = {
  runs_on: '运行于', depends_on: '依赖', contains: '包含',
  same_asset: '同一资产', connected_to: '连接到',
}
const typeColors = {
  server: '#409eff', vm: '#909399', database: '#67c23a',
  middleware: '#e6a23c', network_device: '#9254de', app: '#f56c6c',
}

const chartRef = ref(null)
const rootId = ref(null)
const depth = ref(1)
const nodes = ref([])
const edges = ref([])
const rootOptions = ref([])
const truncated = ref(false)
const loading = ref(false)
let chart = null

async function searchRoots(keyword) {
  try {
    const { data } = await api.get('/assets/instances', {
      params: { keyword: keyword || undefined, page_size: 50 },
    })
    rootOptions.value = data.items || []
  } catch { rootOptions.value = [] }
}

async function loadGraph() {
  if (!rootId.value) {
    ElMessage.warning('请先选择根节点')
    return
  }
  loading.value = true
  try {
    const { data } = await api.get('/assets/graph', {
      params: { root_id: rootId.value, depth: depth.value },
    })
    nodes.value = data.nodes || []
    edges.value = data.edges || []
    truncated.value = !!data.truncated
    await nextTick()
    render()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '加载拓扑失败')
  } finally {
    loading.value = false
  }
}

function render() {
  if (!chartRef.value) return
  if (!chart) chart = echarts.init(chartRef.value)
  const nodeList = nodes.value.map((n) => ({
    id: String(n.id),
    name: n.name,
    category: typeColors[n.type_code] ? 0 : 1,
    symbolSize: 46,
    value: n.type_name,
    itemStyle: { color: typeColors[n.type_code] || '#c0c4cc' },
    label: { show: true, position: 'bottom', fontSize: 11, color: '#606266' },
  }))
  const index = new Map(nodes.value.map((n) => [String(n.id), n]))
  const linkList = edges.value.map((e) => ({
    source: String(e.src_id),
    target: String(e.dst_id),
    relationType: relLabels[e.relation_type] || e.relation_type,
    lineStyle: {
      type: e.source === 'inferred' ? 'dashed' : 'solid',
      width: e.source === 'inferred' ? 1.5 : 2,
      curveness: 0.12,
    },
    label: {
      show: true,
      formatter: relLabels[e.relation_type] || e.relation_type,
      fontSize: 10,
      color: '#909399',
    },
  }))
  chart.setOption({
    tooltip: {
      formatter: (p) => {
        if (p.dataType === 'edge') {
          return `关系：${p.data.relationType}`
        }
        const n = index.get(String(p.data.id))
        if (!n) return p.name
        const attrs = n.attributes || {}
        const lines = Object.entries(attrs).slice(0, 4)
          .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join('、') : (v ?? '-')}`).join('<br/>')
        return `<b>${n.name}</b><br/>类型：${n.type_name}<br/>${lines}`
      },
    },
    legend: [{ data: ['资产'], top: 0 }],
    series: [{
      type: 'graph',
      layout: 'force',
      roam: true,
      draggable: true,
      categories: [{ name: '资产' }],
      data: nodeList,
      links: linkList,
      force: { repulsion: 320, edgeLength: [90, 160], gravity: 0.08 },
      emphasis: { focus: 'adjacency' },
      label: { show: true },
    }],
  })
  chart.off('dblclick')
  chart.on('dblclick', (p) => {
    if (p.dataType !== 'node') return
    const id = Number(p.data.id)
    if (id === rootId.value) return
    rootId.value = id
    loadGraph()
  })
}

function onResize() {
  if (chart) chart.resize()
}

watch(() => rootId.value, (v) => {
  if (v && !rootOptions.value.find((o) => o.id === v)) searchRoots('')
})

onMounted(async () => {
  await searchRoots('')
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  if (chart) chart.dispose()
  chart = null
})
</script>

<style scoped>
.chart-wrap {
  min-height: 420px;
}
.chart {
  width: 100%;
  height: 460px;
}
.rel-table {
  margin-top: 14px;
}
.tip {
  margin-bottom: 12px;
}
</style>
