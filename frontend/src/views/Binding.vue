<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  createBinding,
  getBindings,
  getCareOrders,
  getIdentityStatus,
  getPersons,
  getTaskDetections,
  getTaskTracks,
  previewUrl,
  releaseBinding,
} from '../api'
import { fitVideoBox } from '../utils/videoFit'
import type { Binding, CareOrder, DetectionFrame, IdentityStatus, PersonProfile, TrackStats } from '../types'

const route = useRoute()
const orders = ref<CareOrder[]>([])
const selectedOrderId = ref<number | null>(null)
const order = computed(() => orders.value.find((o) => o.id === selectedOrderId.value) ?? null)
const identity = ref<IdentityStatus | null>(null)
const tracks = ref<TrackStats[]>([])
const bindings = ref<Binding[]>([])
const framesByIndex = new Map<number, DetectionFrame>()
const loading = ref(false)

const videoRef = ref<HTMLVideoElement>()
const canvasRef = ref<HTMLCanvasElement>()
const playerBoxRef = ref<HTMLDivElement>()
const currentFrame = ref<DetectionFrame | null>(null)
const replayOn = ref(false)

const caregivers = ref<PersonProfile[]>([])
const elders = ref<PersonProfile[]>([])
const bindTrackId = ref<number | null>(null)
const bindRole = ref<'CAREGIVER' | 'ELDER'>('CAREGIVER')
const bindPersonId = ref<number | null>(null)
const boundBy = ref('')
const binding = ref(false)

const PALETTE = ['#e6194B', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#42d4f4', '#f032e6', '#bfef45']

const videoSrc = computed(() => (order.value?.video_id ? previewUrl(order.value.video_id) : ''))

const boundByTrack = computed(() => {
  const m = new Map<number, Binding>()
  for (const b of bindings.value) {
    if (b.binding_status === 'ACTIVE') m.set(b.track_id, b)
  }
  return m
})

function colorFor(trackId: number): string {
  return PALETTE[trackId % PALETTE.length]
}

function apiError(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return detail ?? fallback
}

async function loadOrders(): Promise<void> {
  orders.value = await getCareOrders()
  const [cg, el] = await Promise.all([
    getPersons({ person_type: 'CAREGIVER', status: 'ACTIVE' }),
    getPersons({ person_type: 'ELDER', status: 'ACTIVE' }),
  ])
  caregivers.value = cg
  elders.value = el
}

async function selectOrder(orderId: number): Promise<void> {
  selectedOrderId.value = orderId
  loading.value = true
  try {
    const o = orders.value.find((x) => x.id === orderId)
    if (!o || o.task_id === null) {
      ElMessage.warning('该工单尚未关联分析任务')
      return
    }
    const [ist, tr, bd] = await Promise.all([
      getIdentityStatus(orderId),
      getTaskTracks(o.task_id),
      getBindings(o.task_id),
    ])
    identity.value = ist
    tracks.value = tr
    bindings.value = bd
    framesByIndex.clear()
    const dets = await getTaskDetections(o.task_id)
    for (const f of dets) framesByIndex.set(f.frame_index, f)
    if (o.video_id) replayOn.value = true
  } catch (err) {
    ElMessage.error(apiError(err, '加载工单数据失败'))
  } finally {
    loading.value = false
  }
}

function bindTrack(trackId: number): void {
  const existing = boundByTrack.value.get(trackId)
  if (existing) {
    ElMessage.warning(
      `ID ${trackId} 已绑定为${existing.role === 'CAREGIVER' ? '护工' : '老人'}：${existing.person_name}。` +
        '同一 ID 不能重复绑定给其他人；如需改绑请先解除原绑定，另一角色请选择视频中另一个人的 ID。',
    )
    return
  }
  bindTrackId.value = trackId
  bindRole.value = 'CAREGIVER'
  bindPersonId.value = null
}

async function submitBinding(): Promise<void> {
  if (!order.value?.task_id || bindTrackId.value === null || bindPersonId.value === null) {
    ElMessage.warning('请选择 track_id 与人员')
    return
  }
  binding.value = true
  try {
    await createBinding(order.value.task_id, {
      track_id: bindTrackId.value,
      person_id: bindPersonId.value,
      role: bindRole.value,
      bound_by: boundBy.value || '前端操作员',
    })
    ElMessage.success('绑定成功。护工与老人均绑定后，请到「交互状态分析」点击「重算交互分析」生成交互状态')
    bindTrackId.value = null
    bindPersonId.value = null
    await reload()
  } catch (err) {
    const detail = apiError(err, '绑定失败')
    if (detail.includes('已绑定给')) {
      ElMessage.warning(`${detail}（同一 ID 不能同时绑定两人，请先解除原绑定，或选择另一个人的 ID）`)
    } else {
      ElMessage.error(detail)
    }
  } finally {
    binding.value = false
  }
}

async function doRelease(b: Binding): Promise<void> {
  if (!order.value?.task_id) return
  try {
    await releaseBinding(order.value.task_id, b.id)
    ElMessage.success('已解除绑定')
    await reload()
  } catch (err) {
    ElMessage.error(apiError(err, '解除失败'))
  }
}

async function reload(): Promise<void> {
  if (!order.value?.task_id || !order.value) return
  const [ist, bd] = await Promise.all([
    getIdentityStatus(order.value.id),
    getBindings(order.value.task_id),
  ])
  identity.value = ist
  bindings.value = bd
}

function onVideoTimeUpdate(): void {
  if (!videoRef.value) return
  const fps = order.value?.video_id ? 25 : 25
  const fi = Math.floor(videoRef.value.currentTime * fps)
  currentFrame.value = framesByIndex.get(fi) ?? null
  drawFrame()
}

function drawFrame(): void {
  const canvas = canvasRef.value
  const video = videoRef.value
  if (!canvas || !video) return
  if (canvas.width !== video.videoWidth || canvas.height !== video.videoHeight) {
    canvas.width = video.videoWidth
    canvas.height = video.videoHeight
  }
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  const f = currentFrame.value
  if (!f) return
  ctx.lineWidth = 3
  ctx.font = '16px sans-serif'
  for (const d of f.detections) {
    if (d.track_id === null) continue
    const [x1, y1, x2, y2] = d.bbox
    const color = colorFor(d.track_id)
    ctx.strokeStyle = color
    ctx.fillStyle = color
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1)
    const b = boundByTrack.value.get(d.track_id)
    const label = b
      ? `${b.role === 'CAREGIVER' ? '护工' : '老人'}：${b.person_name}（ID ${d.track_id}）`
      : `未绑定（ID ${d.track_id}）`
    ctx.fillText(label, x1, Math.max(y1 - 8, 6))
  }
}

function onVideoMeta(): void {
  fitVideoBox(playerBoxRef.value, videoRef.value)
  drawFrame()
}

function onWindowResize(): void {
  fitVideoBox(playerBoxRef.value, videoRef.value)
  drawFrame()
}

onMounted(async () => {
  window.addEventListener('resize', onWindowResize)
  try {
    await loadOrders()
    const qid = Number(route.query.order_id)
    if (qid && orders.value.some((o) => o.id === qid)) {
      await selectOrder(qid)
    }
  } catch (err) {
    ElMessage.error(apiError(err, '加载工单失败'))
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onWindowResize)
})
</script>

<template>
  <div>
    <el-card shadow="never">
      <template #header>选择照护工单进行身份确认</template>
      <el-select v-model="selectedOrderId" placeholder="选择工单（须已关联分析任务）" style="width: 340px" @change="selectOrder">
        <el-option
          v-for="o in orders"
          :key="o.id"
          :label="`${o.order_code}｜${o.caregiver_name}→${o.elder_name}`"
          :value="o.id"
        />
      </el-select>
    </el-card>

    <el-card v-if="order" shadow="never" class="card">
      <template #header>
        <span>身份绑定状态：护工 {{ identity?.caregiver ? `${identity.caregiver.person_name}（ID ${identity.caregiver.track_id}）` : '未绑定' }}
        ｜ 老人 {{ identity?.elder ? `${identity.elder.person_name}（ID ${identity.elder.track_id}）` : '未绑定' }}
        ｜ 未绑定 {{ identity?.unbound_tracks.length ?? 0 }} 个</span>
        <el-tag
          v-if="identity"
          size="small"
          :type="identity.consistent ? 'success' : 'warning'"
          class="consist-tag"
        >
          {{ identity.consistent ? '人员一致' : '人员不一致（绑定人≠工单指定人）' }}
        </el-tag>
      </template>
      <div class="layout">
        <!-- 左：视频 + ID 叠加 -->
        <div class="left">
          <div v-if="videoSrc" ref="playerBoxRef" class="player-box">
            <video
              ref="videoRef"
              :src="videoSrc"
              controls
              @loadedmetadata="onVideoMeta"
              @timeupdate="onVideoTimeUpdate"
            />
            <canvas ref="canvasRef" class="overlay" />
          </div>
          <div class="frame-info">
            <span v-if="currentFrame">第 {{ currentFrame.frame_index }} 帧｜时间 {{ currentFrame.timestamp.toFixed(2) }}s｜可见 {{ currentFrame.person_count }} 人</span>
            <span v-else>播放视频以显示检测框</span>
          </div>
        </div>
        <!-- 右：跟踪人员 + 绑定操作 -->
        <div class="right">
          <div class="block">
            <div class="block-title">跟踪人员列表</div>
            <el-alert
              v-if="tracks.length === 1"
              type="warning"
              show-icon
              :closable="false"
              class="track-alert"
              :title="`当前检测结果只有 1 条人员轨迹（ID ${tracks[0].track_id}），只能绑定护工或老人中的一个。请使用画面中同时出现两位人员的视频重新检测后再绑定。`"
            />
            <div v-else-if="tracks.length === 0" class="muted">检测结果中没有人员轨迹</div>
            <div v-else class="track-hint">
              共 {{ tracks.length }} 条人员轨迹。护工与老人须绑定视频中两个不同人员的 ID（未绑定的 ID 可点选）。
            </div>
            <div class="track-list">
              <div
                v-for="t in tracks"
                :key="t.track_id"
                class="track-item"
                :class="{ selected: bindTrackId === t.track_id }"
                @click="bindTrack(t.track_id)"
              >
                <span class="track-id" :style="{ color: colorFor(t.track_id) }">ID{{ t.track_id }}</span>
                <span class="track-meta">{{ t.frame_count }} 帧（{{ t.first_frame }}-{{ t.last_frame }}）</span>
                <el-tag v-if="boundByTrack.get(t.track_id)" size="small" type="success">
                  {{ boundByTrack.get(t.track_id)!.role === 'CAREGIVER' ? '护工' : '老人' }}：{{ boundByTrack.get(t.track_id)!.person_name }}
                </el-tag>
                <el-tag v-else size="small" type="info">未绑定</el-tag>
              </div>
            </div>
          </div>

          <div v-if="bindTrackId !== null" class="block">
            <div class="block-title">绑定 ID{{ bindTrackId }}</div>
            <div class="bind-row">
              <el-radio-group v-model="bindRole" @change="bindPersonId = null">
                <el-radio value="CAREGIVER">护工</el-radio>
                <el-radio value="ELDER">老人</el-radio>
              </el-radio-group>
              <el-select v-model="bindPersonId" placeholder="选择人员" style="width: 200px">
                <el-option
                  v-for="p in bindRole === 'CAREGIVER' ? caregivers : elders"
                  :key="p.id"
                  :label="p.name"
                  :value="p.id"
                />
              </el-select>
              <el-input v-model="boundBy" placeholder="操作人（可选）" style="width: 140px" />
              <el-button type="primary" :loading="binding" @click="submitBinding">确认绑定</el-button>
            </div>
          </div>

          <div class="block">
            <div class="block-title">已绑定（点击解除）</div>
            <div class="bind-list">
              <div v-for="b in bindings.filter((x) => x.binding_status === 'ACTIVE')" :key="b.id" class="bind-item">
                <span>{{ b.role === 'CAREGIVER' ? '护工' : '老人' }} {{ b.person_name }}（ID {{ b.track_id }}）</span>
                <span class="bind-time">绑定于 {{ new Date(b.bound_at).toLocaleString() }}</span>
                <el-button size="small" type="danger" @click="doRelease(b)">解除</el-button>
              </div>
              <div v-if="!bindings.some((x) => x.binding_status === 'ACTIVE')" class="muted">暂无有效绑定</div>
            </div>
          </div>

          <div class="block">
            <div class="block-title">绑定历史（含已解除）</div>
            <div class="bind-list">
              <div v-for="b in bindings" :key="b.id" class="bind-item muted">
                <span>{{ b.role === 'CAREGIVER' ? '护工' : '老人' }} {{ b.person_name }}（ID {{ b.track_id }}）</span>
                <span>{{ b.binding_status === 'ACTIVE' ? '有效' : `已解除 ${b.released_at ? new Date(b.released_at).toLocaleString() : ''}` }}</span>
              </div>
              <div v-if="bindings.length === 0" class="muted">暂无绑定记录</div>
            </div>
          </div>
        </div>
      </div>
    </el-card>

    <el-card v-else shadow="never" class="card">
      <el-empty description="请选择一个已关联分析任务的工单" />
    </el-card>
  </div>
</template>

<style scoped>
.card {
  margin-top: 16px;
}
.layout {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
}
.left {
  flex: 1 1 480px;
  min-width: 380px;
}
.right {
  flex: 1 1 360px;
  min-width: 320px;
}
.player-box {
  position: relative;
  background: #000;
  border-radius: 4px;
  overflow: hidden;
}
.player-box video {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: contain;
}
.overlay {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
.frame-info {
  margin-top: 8px;
  font-size: 13px;
  color: #606266;
}
.consist-tag {
  margin-left: 12px;
}

.block {
  margin-top: 12px;
}
.block-title {
  font-weight: 600;
  margin-bottom: 6px;
  color: #303133;
}
.track-list {
  max-height: 300px;
  overflow-y: auto;
}
.track-alert {
  margin-bottom: 8px;
}
.track-hint {
  font-size: 12px;
  color: #909399;
  margin-bottom: 6px;
}
.track-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 8px;
  border-radius: 4px;
  cursor: pointer;
  border: 1px solid #ebeef5;
  margin-bottom: 4px;
}
.track-item:hover,
.track-item.selected {
  border-color: #409eff;
  background: #ecf5ff;
}
.track-id {
  font-weight: 700;
  width: 48px;
}
.track-meta {
  flex: 1;
  color: #909399;
  font-size: 12px;
}
.bind-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.bind-list {
  max-height: 200px;
  overflow-y: auto;
}
.bind-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 0;
  font-size: 13px;
}
.bind-time {
  flex: 1;
  color: #909399;
  font-size: 12px;
}
.muted {
  color: #909399;
}
</style>
