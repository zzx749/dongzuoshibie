<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown } from '@element-plus/icons-vue'
import {
  createCareOrder,
  getCareOrders,
  getIdentityStatus,
  getPersons,
  getVideos,
  linkVideo,
  updateCareOrder,
} from '../api'
import type { CareOrder, IdentityStatus, PersonProfile, VideoSource } from '../types'

const router = useRouter()
const orders = ref<CareOrder[]>([])
const loading = ref(false)
const keyword = ref('')
const caregivers = ref<PersonProfile[]>([])
const elders = ref<PersonProfile[]>([])
const videos = ref<VideoSource[]>([])

const dialogVisible = ref(false)
const editing = ref<CareOrder | null>(null)
const form = ref({
  order_code: '',
  caregiver_id: null as number | null,
  elder_id: null as number | null,
  service_start_time: '',
  service_end_time: '',
  service_description: '',
  remark: '',
})

const detailVisible = ref(false)
const current = ref<CareOrder | null>(null)
const identity = ref<IdentityStatus | null>(null)

const linkVisible = ref(false)
const linkVideoId = ref<number | null>(null)

function apiError(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return detail ?? fallback
}

const statusLabel: Record<string, string> = {
  CREATED: '已创建',
  VIDEO_PENDING: '待关联视频',
  VIDEO_LINKED: '已关联视频',
  BINDING_PENDING: '待身份绑定',
  BINDING_COMPLETED: '身份绑定完成',
  ANALYZING: '分析中',
  COMPLETED: '已完成',
  CANCELLED: '已取消',
}

async function load(): Promise<void> {
  loading.value = true
  try {
    orders.value = await getCareOrders({ keyword: keyword.value || undefined })
  } catch (err) {
    ElMessage.error(apiError(err, '加载工单失败'))
  } finally {
    loading.value = false
  }
}

async function loadOptions(): Promise<void> {
  const [cg, el, vids] = await Promise.all([
    getPersons({ person_type: 'CAREGIVER', status: 'ACTIVE' }),
    getPersons({ person_type: 'ELDER', status: 'ACTIVE' }),
    getVideos(),
  ])
  caregivers.value = cg
  elders.value = el
  videos.value = vids
}

function openCreate(): void {
  editing.value = null
  form.value = {
    order_code: '',
    caregiver_id: null,
    elder_id: null,
    service_start_time: '',
    service_end_time: '',
    service_description: '',
    remark: '',
  }
  dialogVisible.value = true
}

function openEdit(o: CareOrder): void {
  editing.value = o
  form.value = {
    order_code: o.order_code,
    caregiver_id: o.caregiver_id,
    elder_id: o.elder_id,
    service_start_time: o.service_start_time ?? '',
    service_end_time: o.service_end_time ?? '',
    service_description: o.service_description ?? '',
    remark: o.remark ?? '',
  }
  dialogVisible.value = true
}

async function submit(): Promise<void> {
  if (!form.value.order_code.trim()) {
    ElMessage.warning('请填写工单编号')
    return
  }
  if (form.value.caregiver_id === null || form.value.elder_id === null) {
    ElMessage.warning('请选择护工和老人')
    return
  }
  const payload = {
    order_code: form.value.order_code,
    caregiver_id: form.value.caregiver_id,
    elder_id: form.value.elder_id,
    service_start_time: form.value.service_start_time || null,
    service_end_time: form.value.service_end_time || null,
    service_description: form.value.service_description || null,
    remark: form.value.remark || null,
  }
  try {
    if (editing.value) {
      await updateCareOrder(editing.value.id, payload)
      ElMessage.success('已保存')
    } else {
      await createCareOrder(payload)
      ElMessage.success('已创建')
    }
    dialogVisible.value = false
    load()
  } catch (err) {
    ElMessage.error(apiError(err, '保存失败'))
  }
}

async function openDetail(o: CareOrder): Promise<void> {
  current.value = o
  detailVisible.value = true
  try {
    identity.value = await getIdentityStatus(o.id)
  } catch (err) {
    ElMessage.error(apiError(err, '加载身份状态失败'))
  }
}

async function doLinkVideo(): Promise<void> {
  if (!current.value || linkVideoId.value === null) return
  try {
    await linkVideo(current.value.id, linkVideoId.value)
    ElMessage.success('已关联视频')
    linkVisible.value = false
    load()
    openDetail(current.value)
  } catch (err) {
    ElMessage.error(apiError(err, '关联视频失败'))
  }
}

async function doCancel(o: CareOrder): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定取消工单「${o.order_code}」？`, '取消确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await updateCareOrder(o.id, { status: 'CANCELLED' })
    ElMessage.success('已取消')
    load()
  } catch (err) {
    ElMessage.error(apiError(err, '取消失败'))
  }
}

function handleAction(cmd: string, row: CareOrder): void {
  if (cmd === 'edit') openEdit(row)
  else if (cmd === 'link') {
    current.value = row
    linkVisible.value = true
  } else if (cmd === 'detect') {
    router.push({ path: '/detect', query: { order_id: String(row.id) } })
  } else if (cmd === 'bind') {
    router.push({ path: '/binding', query: { order_id: String(row.id) } })
  } else if (cmd === 'cancel') doCancel(row)
}

onMounted(() => {
  load()
  loadOptions()
})
</script>

<template>
  <div>
    <el-card shadow="never">
      <div class="toolbar">
        <el-input v-model="keyword" placeholder="按工单编号搜索" style="width: 240px" clearable @keyup.enter="load" @clear="load" />
        <el-button type="primary" @click="load">查询</el-button>
        <div class="spacer" />
        <el-button type="success" @click="openCreate">新建工单</el-button>
      </div>
    </el-card>

    <el-card shadow="never" class="card">
      <el-table :data="orders" v-loading="loading" empty-text="暂无工单">
        <el-table-column prop="order_code" label="工单编号" width="150" />
        <el-table-column label="护工" width="120">
          <template #default="{ row }">{{ row.caregiver_name }}</template>
        </el-table-column>
        <el-table-column label="老人" width="120">
          <template #default="{ row }">{{ row.elder_name }}</template>
        </el-table-column>
        <el-table-column label="视频" width="80">
          <template #default="{ row }">{{ row.video_id ? `#${row.video_id}` : '-' }}</template>
        </el-table-column>
        <el-table-column label="任务" width="80">
          <template #default="{ row }">{{ row.task_id ? `#${row.task_id}` : '-' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'CANCELLED' ? 'info' : row.status === 'COMPLETED' ? 'success' : 'primary'">
              {{ statusLabel[row.status] ?? row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="服务时间" min-width="170">
          <template #default="{ row }">
            {{ row.service_start_time ? new Date(row.service_start_time).toLocaleString() : '-' }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" @click="openDetail(row)">详情</el-button>
            <el-button size="small" @click="openEdit(row)" :disabled="row.status === 'CANCELLED'">编辑</el-button>
            <el-dropdown trigger="click" class="more-dropdown" @command="(cmd: string) => handleAction(cmd, row)">
              <el-button size="small">
                更多<el-icon class="el-icon--right"><ArrowDown /></el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="link" :disabled="row.status === 'CANCELLED'">关联视频</el-dropdown-item>
                  <el-dropdown-item
                    v-if="row.video_id && !row.task_id && row.status !== 'CANCELLED'"
                    command="detect"
                  >
                    去检测分析
                  </el-dropdown-item>
                  <el-dropdown-item v-if="row.task_id && row.status !== 'CANCELLED'" command="bind">
                    去身份绑定
                  </el-dropdown-item>
                  <el-dropdown-item command="cancel" :disabled="row.status === 'CANCELLED'" divided>取消工单</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" :title="editing ? '编辑工单' : '新建工单'" width="520px">
      <el-form label-width="100px">
        <el-form-item label="工单编号">
          <el-input v-model="form.order_code" :disabled="!!editing" />
        </el-form-item>
        <el-form-item label="护工">
          <el-select v-model="form.caregiver_id" placeholder="选择护工" style="width: 100%">
            <el-option v-for="p in caregivers" :key="p.id" :label="`${p.name}（${p.person_code}）`" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="老人">
          <el-select v-model="form.elder_id" placeholder="选择老人" style="width: 100%">
            <el-option v-for="p in elders" :key="p.id" :label="`${p.name}（${p.person_code}）`" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="开始时间">
          <el-date-picker v-model="form.service_start_time" type="datetime" placeholder="选择时间" style="width: 100%" />
        </el-form-item>
        <el-form-item label="结束时间">
          <el-date-picker v-model="form.service_end_time" type="datetime" placeholder="选择时间" style="width: 100%" />
        </el-form-item>
        <el-form-item label="服务说明">
          <el-input v-model="form.service_description" type="textarea" :rows="2" />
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

    <el-dialog v-model="detailVisible" :title="current ? `工单 ${current.order_code}` : ''" width="620px">
      <template v-if="current">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="护工">{{ current.caregiver_name }}</el-descriptions-item>
          <el-descriptions-item label="老人">{{ current.elder_name }}</el-descriptions-item>
          <el-descriptions-item label="状态">{{ statusLabel[current.status] ?? current.status }}</el-descriptions-item>
          <el-descriptions-item label="分析任务">{{ current.task_id ? `#${current.task_id}` : '未关联' }}</el-descriptions-item>
        </el-descriptions>
        <el-divider>身份绑定状态</el-divider>
        <div v-if="identity" class="ident">
          <div class="ident-row">
            <span class="lbl">护工</span>
            <span v-if="identity.caregiver" class="val">
              {{ identity.caregiver.person_name }}（ID {{ identity.caregiver.track_id }}）已绑定
              {{ new Date(identity.caregiver.bound_at).toLocaleString() }}
            </span>
            <span v-else class="val muted">未绑定</span>
          </div>
          <div class="ident-row">
            <span class="lbl">老人</span>
            <span v-if="identity.elder" class="val">
              {{ identity.elder.person_name }}（ID {{ identity.elder.track_id }}）已绑定
              {{ new Date(identity.elder.bound_at).toLocaleString() }}
            </span>
            <span v-else class="val muted">未绑定</span>
          </div>
          <div class="ident-row">
            <span class="lbl">未绑定 ID</span>
            <span class="val">{{ identity.unbound_tracks.length ? identity.unbound_tracks.join(', ') : '无' }}</span>
          </div>
        </div>
      </template>
      <template #footer>
        <el-button @click="detailVisible = false">关闭</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="linkVisible" title="关联视频" width="420px">
      <el-select v-model="linkVideoId" placeholder="选择视频" style="width: 100%">
        <el-option v-for="v in videos" :key="v.id" :label="`${v.name}（${v.width}×${v.height} ${v.fps ?? '-'}fps）`" :value="v.id" />
      </el-select>
      <template #footer>
        <el-button @click="linkVisible = false">取消</el-button>
        <el-button type="primary" @click="doLinkVideo">确认关联</el-button>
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
.more-dropdown {
  /* 与相邻按钮保持一致的 12px 间距 */
  margin-left: 12px;
}
.ident-row {
  display: flex;
  gap: 12px;
  margin-bottom: 8px;
  font-size: 14px;
}
.lbl {
  width: 80px;
  color: #909399;
  flex-shrink: 0;
}
.val {
  color: #303133;
}
.muted {
  color: #909399;
}
</style>
