<template>
  <div class="page-container">
    <h2 class="page-title">资产列表</h2>

    <el-card shadow="never">
      <el-tabs v-model="activeType" @tab-change="onTypeChange">
        <el-tab-pane name="">
          <template #label><span>全部</span></template>
        </el-tab-pane>
        <el-tab-pane v-for="t in types" :key="t.code" :name="t.code">
          <template #label>
            <span>{{ t.name }} <em class="count">{{ t.instance_count }}</em></span>
          </template>
        </el-tab-pane>
      </el-tabs>

      <div class="toolbar">
        <el-input v-model="keyword" placeholder="名称 / IP / 业务系统 / 责任人" clearable
                  style="width: 260px" :prefix-icon="Search" @keyup.enter="load" />
        <el-input v-model="cidrFilter" placeholder="网段 CIDR" clearable
                  style="width: 170px" @keyup.enter="load" @clear="load">
          <template #prefix><el-icon><Connection /></el-icon></template>
        </el-input>
        <el-select v-model="statusFilter" placeholder="状态" clearable style="width: 130px" @change="load">
          <el-option v-for="(label, key) in statusLabels" :key="key" :label="label" :value="key" />
        </el-select>
        <el-select v-model="envFilter" placeholder="环境" clearable style="width: 130px" @change="load">
          <el-option v-for="(label, key) in envLabels" :key="key" :label="label" :value="key" />
        </el-select>
        <el-select v-model="ownerFilter" placeholder="责任人" clearable style="width: 140px" @change="load">
          <el-option v-for="o in ownerOptions" :key="o" :label="o" :value="o" />
        </el-select>
        <el-button type="primary" :icon="Search" :loading="loading" @click="load">查询</el-button>
        <span class="flex-grow" />
        <span class="text-muted">共 {{ total }} 个资产</span>
        <el-button :icon="Setting" @click="colSettingVisible = true">列设置</el-button>
        <el-dropdown @command="doExport">
          <el-button :icon="Download" :loading="exporting">
            导出<el-icon class="el-icon--right"><ArrowDown /></el-icon>
          </el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="csv">导出 CSV</el-dropdown-item>
              <el-dropdown-item command="xlsx">导出 Excel</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-button :icon="Upload" :loading="importing" @click="triggerImport">导入</el-button>
        <input ref="fileInput" type="file" accept=".csv,.xlsx,.xlsm"
               style="display: none" @change="doImport" />
        <el-button :icon="Refresh" :loading="syncing" @click="doSync">立即同步</el-button>
        <el-button type="primary" :icon="Plus" @click="openCreate">新建资产</el-button>
      </div>

      <el-table :data="items" v-loading="loading" stripe border
                style="width: 100%; margin-top: 14px" @sort-change="onSortChange">
        <el-table-column v-for="col in visibleColumns" :key="col.key" :prop="col.key"
                         :label="col.label" :width="col.width" :min-width="col.minWidth"
                         :align="col.align || 'left'" :sortable="col.sortable ? 'custom' : false"
                         show-overflow-tooltip>
          <template #default="{ row }">
            <el-link v-if="col.key === 'name'" type="primary" @click="openDetail(row)">
              {{ row.name || row.identity_key }}
            </el-link>
            <el-tag v-else-if="col.key === 'type_name'" size="small" effect="plain">
              {{ row.type_name || row.type_code }}
            </el-tag>
            <el-tag v-else-if="col.key === 'status'" :type="statusTag(row.status)" size="small">
              {{ statusLabels[row.status] || row.status }}
            </el-tag>
            <el-tag v-else-if="col.key === 'environment'" :type="envTag(row.environment)"
                    size="small" effect="plain">{{ envLabel(row.environment) }}</el-tag>
            <el-tag v-else-if="col.key === 'source'" :type="sourceTag(row.source)"
                    size="small" effect="plain">{{ sourceLabel(row.source) }}</el-tag>
            <span v-else-if="col.key === 'open_ports'" class="mono">{{ portsText(row) }}</span>
            <span v-else-if="col.attr" :class="{ mono: isIpAttr(col.attrName) }">
              {{ formatAttr(row.attributes?.[col.attrName]) }}
            </span>
            <span v-else>{{ row[col.key] || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row)">详情</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无资产（可点击「立即同步」从 Zabbix / vCenter 自动发现）" />
        </template>
      </el-table>

      <el-pagination class="pager" background layout="total, sizes, prev, pager, next"
                     :total="total" v-model:current-page="page" v-model:page-size="pageSize"
                     :page-sizes="[20, 50, 100, 200]" @current-change="load" @size-change="load" />
    </el-card>

    <!-- 列设置 -->
    <el-dialog v-model="colSettingVisible" title="列设置" width="460px">
      <p class="text-muted" style="margin-top: 0">
        勾选显示列，用箭头调整顺序；设置按资产类型分别保存在本地。
      </p>
      <div v-for="(c, i) in columnConfig" :key="c.key" class="col-row">
        <el-checkbox v-model="c.visible" @change="saveColumnConfig">{{ c.label }}</el-checkbox>
        <span class="flex-grow" />
        <el-button-group>
          <el-button size="small" :icon="ArrowUp" :disabled="i === 0" @click="moveColumn(i, -1)" />
          <el-button size="small" :icon="ArrowDown" :disabled="i === columnConfig.length - 1"
                     @click="moveColumn(i, 1)" />
        </el-button-group>
      </div>
      <template #footer>
        <el-button type="primary" @click="colSettingVisible = false">完成</el-button>
      </template>
    </el-dialog>

    <!-- 详情抽屉 -->
    <el-drawer v-model="drawerVisible" :title="detail?.name || '资产详情'" size="720px">
      <div v-if="detail" v-loading="detailLoading">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="类型">{{ detail.type_name }}</el-descriptions-item>
          <el-descriptions-item label="身份标识">
            <span class="mono">{{ detail.identity_key }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="statusTag(detail.status)" size="small">{{ statusLabels[detail.status] }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="来源">{{ sourceLabel(detail.source) }}</el-descriptions-item>
          <el-descriptions-item label="责任人">{{ detail.owner || '-' }}</el-descriptions-item>
          <el-descriptions-item label="业务系统">{{ detail.business_system || '-' }}</el-descriptions-item>
          <el-descriptions-item label="环境">{{ envLabel(detail.environment) }}</el-descriptions-item>
          <el-descriptions-item label="最近同步">
            {{ detail.last_synced_at ? fmtTime(detail.last_synced_at) : '-' }}
          </el-descriptions-item>
        </el-descriptions>

        <h4 class="sec-title">属性</h4>
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item v-for="(v, k) in detail.attributes" :key="k" :label="detail.attr_labels?.[k] || k">
            {{ formatAttr(v) }}
          </el-descriptions-item>
        </el-descriptions>

        <template v-if="detail.open_ports && detail.open_ports.length">
          <h4 class="sec-title">防火墙开放端口</h4>
          <el-table :data="detail.open_ports" size="small" border>
            <el-table-column prop="public_ip" label="公网 IP" width="130" />
            <el-table-column prop="public_port" label="公网端口" width="100" align="center" />
            <el-table-column prop="private_ip" label="内网 IP" width="130" />
            <el-table-column prop="private_port" label="内网端口" width="100" align="center" />
            <el-table-column prop="remark" label="备注" min-width="140" show-overflow-tooltip />
          </el-table>
        </template>

        <h4 class="sec-title">
          关系
          <el-button link type="primary" size="small" @click="openRelationCreate">新增关系</el-button>
        </h4>
        <el-table :data="detail.relations || []" size="small" border>
          <el-table-column prop="src_name" label="源" min-width="140" show-overflow-tooltip />
          <el-table-column label="关系" width="130">
            <template #default="{ row }">{{ relLabels[row.relation_type] || row.relation_type }}</template>
          </el-table-column>
          <el-table-column prop="dst_name" label="目标" min-width="140" show-overflow-tooltip />
          <el-table-column label="来源" width="100" align="center">
            <template #default="{ row }">
              <el-tag :type="row.source === 'inferred' ? 'warning' : 'success'" size="small" effect="plain">
                {{ row.source === 'inferred' ? '推断' : '人工' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="120">
            <template #default="{ row }">
              <el-button v-if="row.source === 'inferred'" link type="primary" size="small"
                         @click="adopt(row)">采纳</el-button>
              <el-button link type="danger" size="small" @click="removeRelation(row)">删除</el-button>
            </template>
          </el-table-column>
          <template #empty><span class="text-muted">暂无关系</span></template>
        </el-table>

        <h4 class="sec-title">最近变更</h4>
        <el-timeline>
          <el-timeline-item v-for="c in detail.changes" :key="c.id" :timestamp="fmtTime(c.created_at)">
            <span class="mono">{{ c.action }}</span>
            <span v-if="c.field"> {{ c.field }}：{{ c.old_value || '-' }} → {{ c.new_value || '-' }}</span>
            <span v-else> {{ c.detail }}</span>
            <span class="text-muted"> · {{ c.operator }}</span>
          </el-timeline-item>
        </el-timeline>
      </div>
    </el-drawer>

    <!-- 新建 / 编辑弹窗 -->
    <el-dialog v-model="formVisible" :title="form.id ? '编辑资产' : '新建资产'" width="640px">
      <el-form :model="form" label-width="110px" size="small">
        <el-form-item label="类型" required>
          <el-select v-model="form.type_code" :disabled="!!form.id" style="width: 100%">
            <el-option v-for="t in types" :key="t.code" :label="t.name" :value="t.code" />
          </el-select>
        </el-form-item>
        <el-form-item label="名称" required>
          <el-input v-model="form.name" placeholder="展示名称" />
        </el-form-item>
        <el-form-item label="身份标识">
          <el-input v-model="form.identity_key" :disabled="!!form.id"
                    placeholder="同类型内唯一，留空则取名称" />
        </el-form-item>
        <el-form-item label="责任人">
          <el-input v-model="form.owner" />
        </el-form-item>
        <el-form-item label="业务系统">
          <el-input v-model="form.business_system" />
        </el-form-item>
        <el-form-item label="环境">
          <el-select v-model="form.environment" clearable style="width: 100%">
            <el-option label="运行环境" value="prod" />
            <el-option label="预发" value="staging" />
            <el-option label="测试" value="dev" />
            <el-option label="办公环境" value="office" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="form.status" style="width: 100%">
            <el-option v-for="(label, key) in statusLabels" :key="key" :label="label" :value="key" />
          </el-select>
        </el-form-item>
        <template v-if="editableAttrs.length">
          <el-divider content-position="left">{{ currentTypeName }}属性</el-divider>
          <el-form-item v-for="a in editableAttrs" :key="a.name" :label="a.alias" :required="a.required">
            <el-select v-if="a.data_type === 'enum'" v-model="form.attributes[a.name]" clearable style="width: 100%">
              <el-option v-for="o in a.enum_options" :key="o" :label="o" :value="o" />
            </el-select>
            <el-input-number v-else-if="a.data_type === 'number'" v-model="form.attributes[a.name]"
                             :controls="false" style="width: 100%" />
            <el-switch v-else-if="a.data_type === 'bool'" v-model="form.attributes[a.name]" />
            <el-input v-else v-model="form.attributes[a.name]" />
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="formVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <!-- 新增关系弹窗 -->
    <el-dialog v-model="relVisible" title="新增关系" width="520px">
      <el-form :model="relForm" label-width="100px" size="small">
        <el-form-item label="源资产" required>
          <el-select v-model="relForm.src_id" filterable style="width: 100%" @change="relForm.dst_id = null">
            <el-option v-for="o in allOptions" :key="o.id" :label="`${o.name}（${o.type_name}）`" :value="o.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="关系类型" required>
          <el-select v-model="relForm.relation_type" style="width: 100%">
            <el-option v-for="(label, key) in relLabels" :key="key" :label="label" :value="key" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标资产" required>
          <el-select v-model="relForm.dst_id" filterable style="width: 100%">
            <el-option v-for="o in allOptions" :key="o.id" :label="`${o.name}（${o.type_name}）`" :value="o.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="relVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveRelation">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Plus, Refresh, Search, Connection, Setting, ArrowUp, ArrowDown, Download, Upload } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '../../utils/api'
import { fmtTime } from '../../utils/format'

const statusLabels = {
  in_use: '在用', idle: '闲置', maintenance: '维护中',
  missing: '失联', retired: '已退役',
}
const sourceLabels = { manual: '手工', zabbix: 'Zabbix', vcenter: 'vCenter', import: '导入' }
const envLabels = { prod: '运行环境', office: '办公环境', staging: '预发', dev: '测试' }
const relLabels = {
  runs_on: '运行于', depends_on: '依赖', contains: '包含',
  same_asset: '同一资产', connected_to: '连接到',
}

const route = useRoute()

const types = ref([])
const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)
const keyword = ref('')
const cidrFilter = ref('')
const statusFilter = ref('')
const envFilter = ref('')
const ownerFilter = ref('')
const activeType = ref('')
const loading = ref(false)
const syncing = ref(false)
const importing = ref(false)
const exporting = ref(false)
const fileInput = ref(null)

const sortBy = ref('')
const sortOrder = ref('')
const colSettingVisible = ref(false)
const columnConfig = ref([])

const drawerVisible = ref(false)
const detail = ref(null)
const detailLoading = ref(false)

const formVisible = ref(false)
const saving = ref(false)
const form = reactive({
  id: null, type_code: '', name: '', identity_key: '', owner: '',
  business_system: '', environment: '', status: 'in_use', attributes: {},
})

const relVisible = ref(false)
const relForm = reactive({ src_id: null, dst_id: null, relation_type: 'runs_on' })
const allOptions = ref([])

const currentType = computed(() => types.value.find((t) => t.code === form.type_code))
const currentTypeName = computed(() => currentType.value?.name || '')
// 不展示的属性列：OneOps 上下文列、所有序列号列
const HIDDEN_ATTRS = new Set(['oneops_type', 'oneops_alias', 'oneops_raw', 'sn', 'serial_no'])
function isHiddenAttr(a) {
  return HIDDEN_ATTRS.has(a.name) || /序列号|OneOps/i.test(a.alias || '')
}

const BASE_COLUMN_DEFS = [
  { key: 'name', label: '名称', minWidth: 180, sortable: true },
  { key: 'type_name', label: '类型', width: 110, align: 'center' },
  { key: 'status', label: '状态', width: 100, align: 'center', sortable: true },
  { key: 'environment', label: '环境', width: 110, align: 'center', sortable: true },
  { key: 'owner', label: '责任人', width: 110, sortable: true },
  { key: 'business_system', label: '业务系统', width: 130, sortable: true },
  { key: 'source', label: '来源', width: 100, align: 'center', sortable: true },
  { key: 'open_ports', label: '开放端口', minWidth: 180, onlyType: 'server' },
]

function buildAvailableColumns(typeCode) {
  const base = BASE_COLUMN_DEFS.filter((c) => !c.onlyType || c.onlyType === typeCode)
  const attrs = (attrDefs.value[typeCode] || [])
    .filter((a) => a.show_in_list && !isHiddenAttr(a))
    .map((a) => ({
      key: `attr:${a.name}`, label: a.alias || a.name, attr: true, attrName: a.name,
      minWidth: a.data_type === 'json' ? 180 : 140, sortable: true,
    }))
  const nameCol = base.find((c) => c.key === 'name')
  const typeCol = base.find((c) => c.key === 'type_name')
  const rest = base.filter((c) => !['name', 'type_name'].includes(c.key))
  return [nameCol, typeCol, ...attrs, ...rest].filter(Boolean)
}

const visibleColumns = computed(() => {
  const avail = buildAvailableColumns(activeType.value)
  const defMap = Object.fromEntries(avail.map((c) => [c.key, c]))
  return columnConfig.value.filter((c) => c.visible).map((c) => defMap[c.key]).filter(Boolean)
})

function columnStorageKey() {
  return `asset-columns:${activeType.value || 'all'}`
}

function buildColumnConfig() {
  const avail = buildAvailableColumns(activeType.value)
  let saved = []
  try {
    saved = JSON.parse(localStorage.getItem(columnStorageKey()) || '[]') || []
  } catch { saved = [] }
  const defMap = Object.fromEntries(avail.map((c) => [c.key, c]))
  const config = []
  const seen = new Set()
  for (const s of saved) {
    if (defMap[s.key] && !seen.has(s.key)) {
      config.push({ key: s.key, label: defMap[s.key].label, visible: s.visible !== false })
      seen.add(s.key)
    }
  }
  for (const def of avail) {
    if (!seen.has(def.key)) config.push({ key: def.key, label: def.label, visible: true })
  }
  columnConfig.value = config
}

function saveColumnConfig() {
  localStorage.setItem(columnStorageKey(), JSON.stringify(
    columnConfig.value.map(({ key, visible }) => ({ key, visible }))))
}

function moveColumn(index, delta) {
  const target = index + delta
  if (target < 0 || target >= columnConfig.value.length) return
  const list = [...columnConfig.value]
  const [item] = list.splice(index, 1)
  list.splice(target, 0, item)
  columnConfig.value = list
  saveColumnConfig()
}
const editableAttrs = computed(() => {
  const t = types.value.find((x) => x.code === form.type_code)
  if (!t) return []
  return (attrDefs.value[t.code] || []).filter((a) => a.owner !== 'discovered')
})
const ownerOptions = computed(() => {
  const set = new Set()
  items.value.forEach((i) => i.owner && set.add(i.owner))
  return [...set]
})

const attrDefs = ref({})

function statusTag(s) {
  return { in_use: 'success', idle: 'info', maintenance: 'warning',
    missing: 'danger', retired: 'info' }[s] || 'info'
}
function sourceTag(s) {
  return { manual: 'success', zabbix: 'primary', vcenter: 'warning', import: 'info' }[s] || 'info'
}
function sourceLabel(s) {
  return sourceLabels[s] || s || '-'
}
function envLabel(v) {
  return envLabels[v] || v || '-'
}
function envTag(v) {
  return { prod: 'danger', office: 'warning', staging: 'primary', dev: 'info' }[v] || 'info'
}
function isIpAttr(name) {
  return /ip/i.test(name || '')
}
function portsText(row) {
  const ports = row.open_ports || []
  if (!ports.length) return '-'
  return ports.map((p) => (p.public_ip ? `${p.public_ip}:` : '') + (p.public_port || '?')).join('，')
}
function formatAttr(v) {
  if (v === null || v === undefined || v === '') return '-'
  if (Array.isArray(v)) return v.join('、') || '-'
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}

function onSortChange({ prop, order }) {
  if (!order) {
    sortBy.value = ''
    sortOrder.value = ''
  } else {
    sortBy.value = prop
    sortOrder.value = order === 'ascending' ? 'asc' : 'desc'
  }
  page.value = 1
  load()
}

async function loadTypes() {
  const { data } = await api.get('/assets/types')
  types.value = data || []
  const defs = {}
  for (const t of types.value) {
    const r = await api.get(`/assets/types/${t.id}/attributes`)
    defs[t.code] = r.data || []
  }
  attrDefs.value = defs
  buildColumnConfig()
}

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/assets/instances', {
      params: {
        type_code: activeType.value || undefined,
        keyword: keyword.value.trim() || undefined,
        cidr: cidrFilter.value.trim() || undefined,
        status: statusFilter.value || undefined,
        environment: envFilter.value || undefined,
        owner: ownerFilter.value || undefined,
        sort_by: sortBy.value || undefined,
        sort_order: sortOrder.value || undefined,
        page: page.value,
        page_size: pageSize.value,
      },
    })
    items.value = data.items || []
    total.value = data.total || 0
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '获取资产列表失败')
  } finally {
    loading.value = false
  }
}

function onTypeChange() {
  page.value = 1
  buildColumnConfig()
  load()
}

async function doSync() {
  syncing.value = true
  try {
    const { data } = await api.post('/assets/sync', null, { params: { source: 'all' } })
    const parts = (data.results || []).map(
      (r) => `${r.source}：新增 ${r.created}，更新 ${r.updated}，失联 ${r.missing}`)
    ElMessage.success(parts.join('；') || '同步完成')
    await loadTypes()
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '同步失败')
  } finally {
    syncing.value = false
  }
}

function triggerImport() {
  if (!activeType.value) {
    ElMessage.warning('请先选择具体资产类型，再执行导入')
    return
  }
  fileInput.value?.click()
}

async function doImport(evt) {
  const file = evt.target.files?.[0]
  evt.target.value = ''
  if (!file) return
  importing.value = true
  try {
    const { data } = await api.post('/assets/import', file, {
      params: { type_code: activeType.value, filename: file.name },
      headers: { 'Content-Type': 'application/octet-stream' },
    })
    const msg = `新增 ${data.created}，更新 ${data.updated}，跳过 ${data.skipped}`
    if (data.errors?.length) {
      ElMessage.warning(`导入完成：${msg}；${data.errors[0]}`)
    } else {
      ElMessage.success(`导入完成：${msg}`)
    }
    await loadTypes()
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.detail || '导入失败')
  } finally {
    importing.value = false
  }
}

async function doExport(format) {
  exporting.value = true
  try {
    const { data } = await api.get('/assets/export', {
      params: { type_code: activeType.value || undefined, format },
      responseType: 'blob',
      // 导出失败时由本组件统一提示，避免与全局拦截器重复弹窗
      _silentError: true,
    })
    const typeName = activeType.value
      ? (types.value.find((t) => t.code === activeType.value)?.name || '资产')
      : '资产中心'
    const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, '')
    const url = URL.createObjectURL(data)
    const a = document.createElement('a')
    a.href = url
    a.download = `${typeName}_${stamp}.${format}`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  } catch (e) {
    ElMessage.error(await exportErrorText(e))
  } finally {
    exporting.value = false
  }
}

// blob 响应体里取不到 JSON 错误信息，需要读 Blob 文本
async function exportErrorText(e) {
  const data = e.response?.data
  if (data instanceof Blob) {
    try {
      const text = await data.text()
      const parsed = JSON.parse(text)
      return parsed.message || parsed.detail || '导出失败'
    } catch {
      return '导出失败'
    }
  }
  return data?.message || data?.detail || '导出失败'
}

async function openDetail(row) {
  drawerVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    const { data } = await api.get(`/assets/instances/${row.id}`)
    detail.value = data
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '获取详情失败')
  } finally {
    detailLoading.value = false
  }
}

function openCreate() {
  Object.assign(form, {
    id: null, type_code: activeType.value || types.value[0]?.code || 'server',
    name: '', identity_key: '', owner: '', business_system: '',
    environment: '', status: 'in_use', attributes: {},
  })
  formVisible.value = true
}

function openEdit(row) {
  Object.assign(form, {
    id: row.id, type_code: row.type_code, name: row.name,
    identity_key: row.identity_key, owner: row.owner || '',
    business_system: row.business_system || '', environment: row.environment || '',
    status: row.status, attributes: { ...(row.attributes || {}) },
  })
  formVisible.value = true
}

async function save() {
  if (!form.name.trim()) {
    ElMessage.warning('请填写名称')
    return
  }
  // 新建时校验全部必填；编辑时只校验本次提交涉及的字段（存量缺失不阻塞其它修改）
  const attrs = form.attributes || {}
  const missing = editableAttrs.value.filter((a) => {
    if (!a.required) return false
    if (form.id) return a.name in attrs && String(attrs[a.name] ?? '').trim() === ''
    return String(attrs[a.name] ?? '').trim() === ''
  })
  if (missing.length) {
    ElMessage.warning(`请填写必填项：${missing.map((a) => a.alias || a.name).join('、')}`)
    return
  }
  saving.value = true
  try {
    if (form.id) {
      await api.put(`/assets/instances/${form.id}`, {
        name: form.name, status: form.status, owner: form.owner,
        business_system: form.business_system, environment: form.environment,
        attributes: form.attributes,
      })
    } else {
      await api.post('/assets/instances', {
        type_code: form.type_code, name: form.name,
        identity_key: form.identity_key, owner: form.owner,
        business_system: form.business_system, environment: form.environment,
        status: form.status, attributes: form.attributes,
      })
    }
    ElMessage.success('保存成功')
    formVisible.value = false
    await loadTypes()
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function remove(row) {
  try {
    await ElMessageBox.confirm(`确认删除资产「${row.name}」？`, '删除确认', { type: 'warning' })
  } catch { return }
  try {
    await api.delete(`/assets/instances/${row.id}`)
    ElMessage.success('已删除')
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '删除失败')
  }
}

async function loadAllOptions() {
  const { data } = await api.get('/assets/instances', { params: { page_size: 200 } })
  allOptions.value = data.items || []
}

function openRelationCreate() {
  relForm.src_id = detail.value?.id || null
  relForm.dst_id = null
  relForm.relation_type = 'runs_on'
  loadAllOptions()
  relVisible.value = true
}

async function saveRelation() {
  if (!relForm.src_id || !relForm.dst_id) {
    ElMessage.warning('请选择源与目标资产')
    return
  }
  saving.value = true
  try {
    await api.post('/assets/relations', {
      src_id: relForm.src_id, dst_id: relForm.dst_id,
      relation_type: relForm.relation_type,
    })
    ElMessage.success('关系已建立')
    relVisible.value = false
    if (detail.value) await openDetail(detail.value)
    await load()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '建立关系失败')
  } finally {
    saving.value = false
  }
}

async function adopt(row) {
  try {
    await api.post(`/assets/relations/${row.id}/adopt`)
    ElMessage.success('已采纳为人工确认')
    if (detail.value) await openDetail(detail.value)
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '操作失败')
  }
}

async function removeRelation(row) {
  try {
    await api.delete(`/assets/relations/${row.id}`)
    ElMessage.success('已删除')
    if (detail.value) await openDetail(detail.value)
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '删除失败')
  }
}

onMounted(async () => {
  // 支持从其它页面带参跳转：/assets?type=server&keyword=web-01 或 ?cidr=192.168.1.0/24
  const qType = String(route.query.type || '').trim()
  const qKeyword = String(route.query.keyword || '').trim()
  const qCidr = String(route.query.cidr || '').trim()
  const qStatus = String(route.query.status || '').trim()
  if (qType) activeType.value = qType
  if (qKeyword) keyword.value = qKeyword
  if (qCidr) cidrFilter.value = qCidr
  if (qStatus) statusFilter.value = qStatus
  await loadTypes()
  await load()
})
</script>

<style scoped>
.count {
  font-style: normal;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.sec-title {
  margin: 20px 0 10px;
  font-size: 14px;
}
.col-row {
  display: flex;
  align-items: center;
  padding: 6px 4px;
  border-bottom: 1px dashed var(--el-border-color-lighter);
}
</style>
