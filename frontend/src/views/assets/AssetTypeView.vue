<template>
  <div class="page-container">
    <h2 class="page-title">类型与属性</h2>

    <el-row :gutter="14">
      <el-col :xs="24" :md="7">
        <el-card shadow="never">
          <template #header>
            <div class="card-header-flex">
              <b>CI 类型</b>
              <el-button type="primary" size="small" :icon="Plus" @click="openTypeCreate">新建类型</el-button>
            </div>
          </template>
          <el-menu :default-active="String(activeTypeId)" @select="onSelect">
            <el-menu-item v-for="t in types" :key="t.id" :index="String(t.id)">
              <span class="menu-row">
                <span>{{ t.name }}</span>
                <el-tag size="small" effect="plain">{{ t.instance_count }}</el-tag>
              </span>
            </el-menu-item>
          </el-menu>
        </el-card>
      </el-col>

      <el-col :xs="24" :md="17">
        <el-card shadow="never">
          <template #header>
            <div class="card-header-flex">
              <div>
                <b>{{ currentType?.name || '-' }}</b>
                <span class="mono text-muted"> {{ currentType?.code }}</span>
                <el-tag v-if="currentType?.is_builtin" size="small" type="info" effect="plain">内置</el-tag>
              </div>
              <div>
                <el-button size="small" :icon="Edit" @click="openTypeEdit">编辑类型</el-button>
                <el-button size="small" :icon="Plus" @click="openAttrCreate">新增属性</el-button>
                <el-button v-if="currentType && !currentType.is_builtin" size="small" type="danger"
                           plain @click="removeType">删除类型</el-button>
              </div>
            </div>
          </template>

          <el-table :data="attributes" v-loading="loading" border size="small">
            <el-table-column prop="name" label="字段名" min-width="140">
              <template #default="{ row }"><span class="mono">{{ row.name }}</span></template>
            </el-table-column>
            <el-table-column prop="alias" label="中文别名" min-width="130" />
            <el-table-column prop="data_type" label="类型" width="90" align="center">
              <template #default="{ row }">{{ typeLabels[row.data_type] || row.data_type }}</template>
            </el-table-column>
            <el-table-column label="所有权" width="120" align="center">
              <template #default="{ row }">
                <el-tag :type="ownerTag(row.owner)" size="small" effect="plain">
                  {{ ownerLabels[row.owner] || row.owner }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="列表显示" width="90" align="center">
              <template #default="{ row }">
                <el-tag v-if="row.show_in_list" type="success" size="small">是</el-tag>
                <span v-else class="text-muted">否</span>
              </template>
            </el-table-column>
            <el-table-column label="必填" width="80" align="center">
              <template #default="{ row }">
                <el-tag v-if="row.required" type="danger" size="small">是</el-tag>
                <span v-else class="text-muted">否</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="140">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openAttrEdit(row)">编辑</el-button>
                <el-button link type="danger" size="small" @click="removeAttr(row)">删除</el-button>
              </template>
            </el-table-column>
            <template #empty><el-empty description="暂无属性定义" /></template>
          </el-table>

          <el-alert class="tip" type="info" :closable="false" show-icon>
            <template #title>
              <span class="tip-text">
                <b>discovered</b>：只能由自动同步写入，人工编辑时会被跳过；
                <b>manual</b>：只能人工填写，同步不会覆盖；
                <b>both</b>：同步可写，但人工填过之后以人工值为准。
              </span>
            </template>
          </el-alert>
        </el-card>
      </el-col>
    </el-row>

    <!-- 类型编辑弹窗 -->
    <el-dialog v-model="typeVisible" :title="typeForm.id ? '编辑类型' : '新建类型'" width="520px">
      <el-form :model="typeForm" label-width="100px" size="small">
        <el-form-item label="类型编码" required>
          <el-input v-model="typeForm.code" :disabled="!!typeForm.id" placeholder="如 storage" />
        </el-form-item>
        <el-form-item label="类型名称" required>
          <el-input v-model="typeForm.name" placeholder="如 存储设备" />
        </el-form-item>
        <el-form-item label="身份字段">
          <el-input v-model="typeForm.identity_attr" placeholder="用于生成唯一身份标识的字段名" />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="typeForm.sort_order" :min="1" :max="999" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="typeForm.enabled" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="typeForm.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="typeVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveType">保存</el-button>
      </template>
    </el-dialog>

    <!-- 属性编辑弹窗 -->
    <el-dialog v-model="attrVisible" :title="attrForm.id ? '编辑属性' : '新增属性'" width="520px">
      <el-form :model="attrForm" label-width="100px" size="small">
        <el-form-item label="字段名" required>
          <el-input v-model="attrForm.name" :disabled="!!attrForm.id" placeholder="英文名，如 bandwidth_mbps" />
        </el-form-item>
        <el-form-item label="中文别名" required>
          <el-input v-model="attrForm.alias" placeholder="如 带宽(Mbps)" />
        </el-form-item>
        <el-form-item label="数据类型">
          <el-select v-model="attrForm.data_type" style="width: 100%">
            <el-option v-for="(label, key) in typeLabels" :key="key" :label="label" :value="key" />
          </el-select>
        </el-form-item>
        <el-form-item label="所有权">
          <el-select v-model="attrForm.owner" style="width: 100%">
            <el-option v-for="(label, key) in ownerLabels" :key="key" :label="label" :value="key" />
          </el-select>
        </el-form-item>
        <el-form-item label="可选项" v-if="attrForm.data_type === 'enum'">
          <el-select v-model="attrForm.enum_options" multiple filterable allow-create
                     default-first-option style="width: 100%" placeholder="回车添加" />
        </el-form-item>
        <el-form-item label="列表显示">
          <el-switch v-model="attrForm.show_in_list" />
        </el-form-item>
        <el-form-item label="参与搜索">
          <el-switch v-model="attrForm.searchable" />
        </el-form-item>
        <el-form-item label="必填">
          <el-switch v-model="attrForm.required" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="attrVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveAttr">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { Edit, Plus } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '../../utils/api'

const typeLabels = { string: '文本', number: '数值', bool: '布尔', date: '日期', enum: '枚举', json: 'JSON' }
const ownerLabels = { discovered: '自动发现', manual: '人工维护', both: '双向' }

const types = ref([])
const activeTypeId = ref(null)
const attributes = ref([])
const loading = ref(false)
const saving = ref(false)

const typeVisible = ref(false)
const typeForm = reactive({ id: null, code: '', name: '', identity_attr: 'name', sort_order: 99, enabled: true, remark: '' })

const attrVisible = ref(false)
const attrForm = reactive({
  id: null, name: '', alias: '', data_type: 'string', owner: 'manual',
  required: false, unique_flag: false, enum_options: [], searchable: false, show_in_list: false,
})

const currentType = computed(() => types.value.find((t) => t.id === activeTypeId.value))

function ownerTag(o) {
  return { discovered: 'primary', manual: 'success', both: 'warning' }[o] || 'info'
}

async function loadTypes() {
  const { data } = await api.get('/assets/types')
  types.value = data || []
  if (!activeTypeId.value && types.value.length) {
    activeTypeId.value = types.value[0].id
    await loadAttrs()
  }
}

async function loadAttrs() {
  if (!activeTypeId.value) return
  loading.value = true
  try {
    const { data } = await api.get(`/assets/types/${activeTypeId.value}/attributes`)
    attributes.value = data || []
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '获取属性失败')
  } finally {
    loading.value = false
  }
}

function onSelect(index) {
  activeTypeId.value = Number(index)
  loadAttrs()
}

function openTypeCreate() {
  Object.assign(typeForm, {
    id: null, code: '', name: '', identity_attr: 'name', sort_order: 99, enabled: true, remark: '',
  })
  typeVisible.value = true
}

function openTypeEdit() {
  if (!currentType.value) return
  Object.assign(typeForm, {
    id: currentType.value.id, code: currentType.value.code, name: currentType.value.name,
    identity_attr: currentType.value.identity_attr, sort_order: currentType.value.sort_order,
    enabled: currentType.value.enabled, remark: currentType.value.remark,
  })
  typeVisible.value = true
}

async function saveType() {
  if (!typeForm.code.trim() || !typeForm.name.trim()) {
    ElMessage.warning('请填写类型编码与名称')
    return
  }
  saving.value = true
  try {
    if (typeForm.id) {
      await api.put(`/assets/types/${typeForm.id}`, {
        name: typeForm.name, identity_attr: typeForm.identity_attr,
        sort_order: typeForm.sort_order, enabled: typeForm.enabled, remark: typeForm.remark,
      })
    } else {
      await api.post('/assets/types', {
        code: typeForm.code, name: typeForm.name,
        identity_attr: typeForm.identity_attr, sort_order: typeForm.sort_order,
        enabled: typeForm.enabled, remark: typeForm.remark,
      })
    }
    ElMessage.success('保存成功')
    typeVisible.value = false
    await loadTypes()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function removeType() {
  try {
    await ElMessageBox.confirm(`确认删除类型「${currentType.value.name}」？`, '删除确认', { type: 'warning' })
  } catch { return }
  try {
    await api.delete(`/assets/types/${currentType.value.id}`)
    ElMessage.success('已删除')
    activeTypeId.value = null
    await loadTypes()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '删除失败')
  }
}

function openAttrCreate() {
  Object.assign(attrForm, {
    id: null, name: '', alias: '', data_type: 'string', owner: 'manual',
    required: false, unique_flag: false, enum_options: [], searchable: false, show_in_list: false,
  })
  attrVisible.value = true
}

function openAttrEdit(row) {
  Object.assign(attrForm, {
    id: row.id, name: row.name, alias: row.alias, data_type: row.data_type,
    owner: row.owner, required: row.required, unique_flag: row.unique_flag,
    enum_options: [...(row.enum_options || [])], searchable: row.searchable,
    show_in_list: row.show_in_list,
  })
  attrVisible.value = true
}

async function saveAttr() {
  if (!attrForm.name.trim() || !attrForm.alias.trim()) {
    ElMessage.warning('请填写字段名与中文别名')
    return
  }
  saving.value = true
  try {
    if (attrForm.id) {
      await api.put(`/assets/attributes/${attrForm.id}`, {
        alias: attrForm.alias, data_type: attrForm.data_type, owner: attrForm.owner,
        required: attrForm.required, unique_flag: attrForm.unique_flag,
        enum_options: attrForm.enum_options, searchable: attrForm.searchable,
        show_in_list: attrForm.show_in_list,
      })
    } else {
      await api.post(`/assets/types/${activeTypeId.value}/attributes`, {
        name: attrForm.name, alias: attrForm.alias, data_type: attrForm.data_type,
        owner: attrForm.owner, required: attrForm.required, unique_flag: attrForm.unique_flag,
        enum_options: attrForm.enum_options, searchable: attrForm.searchable,
        show_in_list: attrForm.show_in_list,
      })
    }
    ElMessage.success('保存成功')
    attrVisible.value = false
    await loadAttrs()
    await loadTypes()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function removeAttr(row) {
  try {
    await ElMessageBox.confirm(`确认删除属性「${row.alias}」？已填写的值不会清除。`, '删除确认', { type: 'warning' })
  } catch { return }
  try {
    await api.delete(`/assets/attributes/${row.id}`)
    ElMessage.success('已删除')
    await loadAttrs()
  } catch (e) {
    ElMessage.error(e.response?.data?.message || '删除失败')
  }
}

onMounted(loadTypes)
</script>

<style scoped>
.menu-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
}
.tip {
  margin-top: 14px;
}
.tip-text {
  font-size: 12px;
  line-height: 1.7;
}
</style>
