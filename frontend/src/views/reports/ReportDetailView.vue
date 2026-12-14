<template>
  <div class="page-container" v-loading="loading">
    <div class="head-row">
      <el-button :icon="ArrowLeft" link @click="$router.push('/reports')">返回报告列表</el-button>
      <div>
        <el-button :icon="Promotion" @click="goWorkbench">进入告警工作台</el-button>
        <el-button type="primary" :icon="Download" @click="exportMd">导出 Markdown</el-button>
      </div>
    </div>

    <el-card v-if="report" shadow="never" style="margin-top:10px">
      <template #header>
        <div class="report-head">
          <div>
            <el-tag :type="severityTag(report.alert?.severity)" size="small">{{ report.alert?.severity || '未分级' }}</el-tag>
            <b style="margin-left:8px">{{ report.alert?.title }}</b>
            <span class="text-muted" style="margin-left:8px">{{ report.alert?.host }}</span>
          </div>
          <div class="text-muted">
            <span class="mono">{{ report.provider }}/{{ report.model }}</span>
            · {{ fmtTime(report.created_at) }} · 耗时 {{ (report.duration_ms / 1000).toFixed(1) }}s
          </div>
        </div>
      </template>

      <el-tabs v-model="tab">
        <el-tab-pane label="结构化结论" name="structured">
          <h4>可能根因</h4>
          <el-table :data="result.root_causes || []" size="small" border>
            <el-table-column label="置信度" width="100">
              <template #default="{ row }">
                <el-tag size="small" effect="plain">{{ typeof row === 'string' ? '-' : row.confidence }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="根因" min-width="200">
              <template #default="{ row }">{{ typeof row === 'string' ? row : row.cause }}</template>
            </el-table-column>
            <el-table-column label="依据" min-width="240">
              <template #default="{ row }">{{ typeof row === 'string' ? '' : row.reason }}</template>
            </el-table-column>
            <template #empty>无</template>
          </el-table>

          <h4>证据链</h4>
          <el-table :data="result.evidence || []" size="small" border>
            <el-table-column prop="type" label="类型" width="90" />
            <el-table-column prop="ref" label="引用" width="180" show-overflow-tooltip />
            <el-table-column prop="summary" label="说明" min-width="240" show-overflow-tooltip />
            <template #empty>无</template>
          </el-table>

          <h4>影响范围</h4>
          <div class="block-text">{{ result.impact || '未评估' }}</div>

          <h4>处置建议</h4>
          <ol v-if="result.remediation?.length" class="steps">
            <li v-for="(s, i) in result.remediation" :key="i">{{ typeof s === 'string' ? s : s.step }}</li>
          </ol>
          <div v-else class="text-muted">无</div>

          <h4>预防建议</h4>
          <ol v-if="result.prevention?.length" class="steps">
            <li v-for="(s, i) in result.prevention" :key="i">{{ typeof s === 'string' ? s : s.step }}</li>
          </ol>
          <div v-else class="text-muted">无</div>
        </el-tab-pane>

        <el-tab-pane label="自动处置" name="auto">
          <el-alert
            type="warning" :closable="false" show-icon
            title="仅支持白名单 Runbook；AI 建议仅作参考，执行前请人工确认目标主机与业务影响"
            style="margin-bottom: 8px"
          />

          <h4>AI 处置建议</h4>
          <ol v-if="result.remediation?.length" class="steps">
            <li v-for="(s, i) in result.remediation" :key="i">{{ typeof s === 'string' ? s : s.step }}</li>
          </ol>
          <div v-else class="text-muted">暂无处置建议</div>

          <h4>可用 Runbook（白名单）</h4>
          <el-table :data="runbooks" size="small" border>
            <el-table-column label="Runbook" min-width="170">
              <template #default="{ row }">
                <b>{{ row.name }}</b>
                <el-tag v-if="row.recommended" size="small" type="success" style="margin-left: 6px">AI 推荐</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="风险" width="80">
              <template #default="{ row }">
                <el-tag size="small" :type="row.risk === 'low' ? 'success' : 'warning'" effect="plain">
                  {{ row.risk === 'low' ? '低' : '中' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="zabbix_script" label="Zabbix 脚本" width="190">
              <template #default="{ row }">
                {{ row.zabbix_script }}
                <el-tag v-if="row.script_available === false" size="small" type="danger" effect="plain"
                        style="margin-left: 6px">未配置</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="description" label="说明" min-width="260" show-overflow-tooltip />
            <el-table-column label="操作" width="100" fixed="right">
              <template #default="{ row }">
                <el-button link type="primary" :disabled="!report.alert?.id || row.script_available === false"
                           @click="createPlan(row)">
                  生成计划
                </el-button>
              </template>
            </el-table-column>
            <template #empty>暂无可用 Runbook</template>
          </el-table>

          <h4>执行记录</h4>
          <el-table :data="plans" size="small" border>
            <el-table-column prop="id" label="#" width="62" />
            <el-table-column prop="runbook_name" label="Runbook" width="160" show-overflow-tooltip />
            <el-table-column label="目标主机" min-width="140" show-overflow-tooltip>
              <template #default="{ row }">
                {{ (row.targets || []).map(t => t.host).join(', ') || '-' }}
              </template>
            </el-table-column>
            <el-table-column label="风险" width="72">
              <template #default="{ row }">
                <el-tag size="small" :type="row.risk === 'low' ? 'success' : 'warning'" effect="plain">
                  {{ row.risk === 'low' ? '低' : '中' }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTag(row.status).type">{{ statusTag(row.status).label }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="生成时间" width="160">
              <template #default="{ row }">{{ fmtTime(row.created_at) }}</template>
            </el-table-column>
            <el-table-column label="执行结果" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">
                <span v-if="row.error" style="color: var(--el-color-danger)">{{ row.error }}</span>
                <span v-else>{{ resultText(row) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="130" fixed="right">
              <template #default="{ row }">
                <template v-if="row.status === 'pending'">
                  <el-button link type="danger" :loading="executingId === row.id" @click="executePlan(row)">
                    确认执行
                  </el-button>
                  <el-button link @click="cancelPlan(row)">取消</el-button>
                </template>
                <span v-else class="text-muted">{{ row.executed_by || '-' }}</span>
              </template>
            </el-table-column>
            <template #empty>暂无执行记录</template>
          </el-table>
        </el-tab-pane>

        <el-tab-pane label="Markdown 原文" name="md">
          <pre class="md-pre">{{ report.markdown }}</pre>
        </el-tab-pane>
      </el-tabs>
    </el-card>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowLeft, Download, Promotion } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '../../utils/api'
import { fmtTime, severityTag } from '../../utils/format'

const route = useRoute()
const router = useRouter()
const report = ref(null)
const loading = ref(false)
const tab = ref('structured')
const result = ref({})

// 自动处置
const runbooks = ref([])
const plans = ref([])
const executingId = ref(0)
const alertId = computed(() => report.value?.alert?.id)

const STATUS_MAP = {
  pending: { label: '待执行', type: 'info' },
  executing: { label: '执行中', type: 'warning' },
  success: { label: '成功', type: 'success' },
  failed: { label: '失败', type: 'danger' },
  cancelled: { label: '已取消', type: 'info' },
}

function statusTag(status) {
  return STATUS_MAP[status] || { label: status || '-', type: 'info' }
}

function resultText(row) {
  const list = row.result || []
  if (!list.length) return '-'
  const ok = list.filter((r) => r.success).length
  return `${ok}/${list.length} 台成功`
}

async function load() {
  loading.value = true
  try {
    const { data } = await api.get(`/reports/${route.params.id}`)
    report.value = data
    result.value = data.result || {}
    await Promise.all([loadRunbooks(), loadPlans()])
  } finally {
    loading.value = false
  }
}

async function loadRunbooks() {
  if (!alertId.value) return
  const { data } = await api.get('/remediations/runbooks', {
    params: { alert_id: alertId.value },
    _silentError: true,
  })
  runbooks.value = data.items || []
}

async function loadPlans() {
  const { data } = await api.get('/remediations/plans', {
    params: { report_id: route.params.id },
    _silentError: true,
  })
  plans.value = data.items || []
}

async function createPlan(rb) {
  await ElMessageBox.confirm(
    `基于 Runbook「${rb.name}」生成执行计划？生成后仍需再次确认才会真正执行。`,
    '生成执行计划',
    { type: 'warning' },
  )
  const { data } = await api.post('/remediations/plans', {
    alert_id: alertId.value,
    report_id: Number(route.params.id),
    runbook_id: rb.id,
  })
  const warns = (data.precheck || []).filter((c) => !c.ok)
  if (warns.length) {
    ElMessage.warning(`计划已生成，但存在提示：${warns.map((c) => c.message).join('；')}`)
  } else {
    ElMessage.success('执行计划已生成，请在下方执行记录中确认执行')
  }
  await loadPlans()
}

async function executePlan(row) {
  const hosts = (row.targets || []).map((t) => t.host).join('、') || '-'
  await ElMessageBox.confirm(
    `即将在主机「${hosts}」上执行 Zabbix 脚本「${row.zabbix_script}」。\n风险等级：${row.risk === 'low' ? '低' : '中'}，请确认业务影响可接受。`,
    '确认执行处置',
    { type: 'warning', confirmButtonText: '确认执行', confirmButtonClass: 'el-button--danger' },
  )
  executingId.value = row.id
  try {
    const { data } = await api.post(`/remediations/plans/${row.id}/execute`)
    if (data.status === 'success') {
      ElMessage.success('处置执行成功')
    } else {
      ElMessage.error(data.error || '处置执行失败')
    }
    await loadPlans()
  } finally {
    executingId.value = 0
  }
}

async function cancelPlan(row) {
  await api.post(`/remediations/plans/${row.id}/cancel`)
  ElMessage.info('已取消执行计划')
  await loadPlans()
}

function goWorkbench() {
  // 详情接口按 Zabbix event_id 解析，内部主键仅作兜底
  router.push(`/alerts/${report.value.alert?.event_id || report.value.alert_id}`)
}

async function exportMd() {
  const resp = await api.get(`/reports/${route.params.id}/export`, { responseType: 'blob' })
  const url = URL.createObjectURL(resp.data)
  const a = document.createElement('a')
  a.href = url
  a.download = `myops-report-${report.value.alert_id}.md`
  a.click()
  URL.revokeObjectURL(url)
}

onMounted(load)
</script>

<style scoped>
.head-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.report-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
h4 {
  margin: 16px 0 8px;
}
.block-text {
  background: var(--el-fill-color-light);
  border-radius: 6px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.8;
  white-space: pre-wrap;
}
.steps {
  font-size: 13px;
  line-height: 2;
  margin: 0;
  padding-left: 22px;
}
.md-pre {
  background: var(--el-fill-color-light);
  border-radius: 6px;
  padding: 14px;
  font-size: 12px;
  line-height: 1.7;
  overflow: auto;
  max-height: 70vh;
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
