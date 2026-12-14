<template>
  <div class="page-container">
    <h2 class="page-title">变更记录</h2>

    <el-card shadow="never">
      <div class="toolbar">
        <el-input v-model="keyword" placeholder="资产名 / 字段 / 说明" clearable
                  style="width: 240px" :prefix-icon="Search" @keyup.enter="load" />
        <el-select v-model="actionFilter" placeholder="动作" clearable style="width: 130px" @change="load">
          <el-option v-for="(label, key) in actionLabels" :key="key" :label="label" :value="key" />
        </el-select>
        <el-input v-model="operatorFilter" placeholder="操作人" clearable
                  style="width: 160px" @keyup.enter="load" />
        <el-button type="primary" :icon="Search" :loading="loading" @click="load">查询</el-button>
        <span class="flex-grow" />
        <span class="text-muted">共 {{ total }} 条记录</span>
        <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      </div>

      <el-table :data="items" v-loading="loading" stripe border style="width: 100%; margin-top: 14px">
        <el-table-column label="时间" width="170">
          <template #default="{ row }">{{ fmtTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column prop="ci_name" label="资产" min-width="160" show-overflow-tooltip />
        <el-table-column prop="ci_type" label="类型" width="110" align="center">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ typeLabel(row.ci_type) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="动作" width="110" align="center">
          <template #default="{ row }">
            <el-tag :type="actionTag(row.action)" size="small">{{ actionLabels[row.action] || row.action }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="变更内容" min-width="280">
          <template #default="{ row }">
            <template v-if="row.field">
              <span class="mono">{{ row.field }}</span>：
              <span class="old">{{ row.old_value || '-' }}</span>
              <span class="arrow"> → </span>
              <span class="new">{{ row.new_value || '-' }}</span>
            </template>
            <span v-else class="text-muted">{{ row.detail || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="operator" label="操作人" width="140" show-overflow-tooltip />
        <template #empty>
          <el-empty description="暂无变更记录" />
        </template>
      </el-table>

      <el-pagination class="pager" background layout="total, sizes, prev, pager, next"
                     :total="total" v-model:current-page="page" v-model:page-size="pageSize"
                     :page-sizes="[20, 50, 100, 200]" @current-change="load" @size-change="load" />
    </el-card>
  </div>
</template>

<script setup>
import { onMounted, ref } from 'vue'
import { Refresh, Search } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import api from '../../utils/api'
import { fmtTime } from '../../utils/format'

const actionLabels = {
  create: '新建', update: '更新', delete: '删除',
  restore: '恢复', sync: '同步', import: '导入',
}

const items = ref([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(50)
const keyword = ref('')
const actionFilter = ref('')
const operatorFilter = ref('')
const loading = ref(false)

function actionTag(a) {
  return { create: 'success', update: 'primary', delete: 'danger',
    restore: 'warning', sync: 'info', import: 'info' }[a] || 'info'
}
function typeLabel(t) {
  return { server: '服务器', vm: '虚拟机', database: '数据库',
    middleware: '中间件', network_device: '网络设备', app: '应用系统' }[t] || t || '-'
}

async function load() {
  loading.value = true
  try {
    const { data } = await api.get('/assets/changes', {
      params: {
        keyword: keyword.value.trim() || undefined,
        action: actionFilter.value || undefined,
        operator: operatorFilter.value.trim() || undefined,
        page: page.value,
        page_size: pageSize.value,
      },
    })
    items.value = data.items || []
    total.value = data.total || 0
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '获取变更记录失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.old {
  color: var(--el-color-danger);
  text-decoration: line-through;
}
.new {
  color: var(--el-color-success);
  font-weight: 600;
}
.arrow {
  color: var(--el-text-color-secondary);
}
</style>
