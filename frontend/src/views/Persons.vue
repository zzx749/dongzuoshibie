<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { createPerson, disablePerson, getPersons, updatePerson } from '../api'
import type { PersonProfile } from '../types'

const persons = ref<PersonProfile[]>([])
const loading = ref(false)
const filterType = ref('')
const filterStatus = ref('')
const keyword = ref('')
const dialogVisible = ref(false)
const editing = ref<PersonProfile | null>(null)
const form = ref({
  person_code: '',
  name: '',
  person_type: 'CAREGIVER',
  gender: '',
  age: null as number | null,
  phone: '',
  department: '',
  remark: '',
})

function apiError(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return detail ?? fallback
}

async function load(): Promise<void> {
  loading.value = true
  try {
    persons.value = await getPersons({
      person_type: filterType.value || undefined,
      status: filterStatus.value || undefined,
      keyword: keyword.value || undefined,
    })
  } catch (err) {
    ElMessage.error(apiError(err, '加载人员失败'))
  } finally {
    loading.value = false
  }
}

function openCreate(type: 'CAREGIVER' | 'ELDER'): void {
  editing.value = null
  form.value = {
    person_code: '',
    name: '',
    person_type: type,
    gender: '',
    age: null,
    phone: '',
    department: '',
    remark: '',
  }
  dialogVisible.value = true
}

function openEdit(p: PersonProfile): void {
  editing.value = p
  form.value = {
    person_code: p.person_code,
    name: p.name,
    person_type: p.person_type,
    gender: p.gender ?? '',
    age: p.age,
    phone: p.phone ?? '',
    department: p.department ?? '',
    remark: p.remark ?? '',
  }
  dialogVisible.value = true
}

async function submit(): Promise<void> {
  if (!form.value.name.trim() || !form.value.person_code.trim()) {
    ElMessage.warning('请填写姓名与人员编号')
    return
  }
  try {
    if (editing.value) {
      await updatePerson(editing.value.id, {
        name: form.value.name,
        gender: form.value.gender,
        age: form.value.age,
        phone: form.value.phone,
        department: form.value.department,
        remark: form.value.remark,
      })
      ElMessage.success('已保存')
    } else {
      await createPerson({ ...form.value, gender: form.value.gender || null, age: form.value.age })
      ElMessage.success('已创建')
    }
    dialogVisible.value = false
    load()
  } catch (err) {
    ElMessage.error(apiError(err, '操作失败'))
  }
}

async function toggleStatus(p: PersonProfile): Promise<void> {
  if (p.status === 'ACTIVE') {
    try {
      await ElMessageBox.confirm(`确定停用「${p.name}」？停用后不能用于新的绑定。`, '停用确认', {
        type: 'warning',
      })
    } catch {
      return
    }
    await disablePerson(p.id)
  } else {
    await updatePerson(p.id, { status: 'ACTIVE' })
  }
  ElMessage.success('操作成功')
  load()
}

onMounted(load)
</script>

<template>
  <div>
    <el-card shadow="never">
      <div class="toolbar">
        <el-select v-model="filterType" placeholder="全部类型" style="width: 130px" clearable @change="load">
          <el-option label="护工" value="CAREGIVER" />
          <el-option label="老人" value="ELDER" />
        </el-select>
        <el-select v-model="filterStatus" placeholder="全部状态" style="width: 120px" clearable @change="load">
          <el-option label="正常" value="ACTIVE" />
          <el-option label="停用" value="DISABLED" />
        </el-select>
        <el-input v-model="keyword" placeholder="姓名 / 编号搜索" style="width: 220px" clearable @keyup.enter="load" @clear="load" />
        <el-button type="primary" @click="load">查询</el-button>
        <div class="spacer" />
        <el-button type="success" @click="openCreate('CAREGIVER')">新增护工</el-button>
        <el-button type="warning" @click="openCreate('ELDER')">新增老人</el-button>
      </div>
    </el-card>

    <el-card shadow="never" class="card">
      <el-table :data="persons" v-loading="loading" empty-text="暂无人员">
        <el-table-column prop="person_code" label="编号" width="140" />
        <el-table-column prop="name" label="姓名" width="150" />
        <el-table-column label="类型" width="90">
          <template #default="{ row }">
            <el-tag :type="row.person_type === 'CAREGIVER' ? 'success' : 'warning'" size="small">
              {{ row.person_type === 'CAREGIVER' ? '护工' : '老人' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="gender" label="性别" width="70" />
        <el-table-column prop="age" label="年龄" width="70" />
        <el-table-column prop="department" label="部门/护理区" min-width="120" />
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag :type="row.status === 'ACTIVE' ? 'success' : 'danger'" size="small">
              {{ row.status === 'ACTIVE' ? '正常' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="160" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button size="small" :type="row.status === 'ACTIVE' ? 'danger' : 'success'" @click="toggleStatus(row)">
              {{ row.status === 'ACTIVE' ? '停用' : '启用' }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" :title="editing ? '编辑人员' : '新增人员'" width="520px">
      <el-form ref="formRef" :model="form" label-width="90px">
        <el-form-item label="类型">
          <el-radio-group v-model="form.person_type" :disabled="!!editing">
            <el-radio value="CAREGIVER">护工</el-radio>
            <el-radio value="ELDER">老人</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="人员编号">
          <el-input v-model="form.person_code" :disabled="!!editing" placeholder="唯一编号" />
        </el-form-item>
        <el-form-item label="姓名">
          <el-input v-model="form.name" placeholder="姓名" />
        </el-form-item>
        <el-form-item label="性别">
          <el-input v-model="form.gender" placeholder="男 / 女" />
        </el-form-item>
        <el-form-item label="年龄">
          <el-input-number v-model="form.age" :min="0" :max="150" />
        </el-form-item>
        <el-form-item label="部门/护理区">
          <el-input v-model="form.department" />
        </el-form-item>
        <el-form-item label="联系电话">
          <el-input v-model="form.phone" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.spacer {
  flex: 1;
}
.card {
  margin-top: 16px;
}
</style>
