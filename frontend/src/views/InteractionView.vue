<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  analyzeTaskInteractions,
  getCareOrders,
  getIdentityStatus,
  getInteractionSummary,
  getTaskDetections,
  getTaskInteractions,
  getVideos,
  previewUrl,
} from '../api'
import { fitVideoBox } from '../utils/videoFit'
import type {
  CareOrder,
  DetectionFrame,
  IdentityStatus,
  InteractionRecord,
  InteractionSummary,
  VideoSource,
} from '../types'

const orders = ref<CareOrder[]>([])
const videos = ref<VideoSource[]>([])
const selectedOrderId = ref<number | null>(null)
const order = computed(() => orders.value.find((o) => o.id === selectedOrderId.value) ?? null)
const identity = ref<IdentityStatus | null>(null)
const summary = ref<InteractionSummary | null>(null)
const records = ref<InteractionRecord[]>([])
const recordsByFrame = new Map<number, InteractionRecord>()
const framesByIndex = new Map<number, DetectionFrame>()
const currentRec = ref<InteractionRecord | null>(null)
const loading = ref(false)
const analyzing = ref(false)

const videoRef = ref<HTMLVideoElement>()
const canvasRef = ref<HTMLCanvasElement>()
const playerBoxRef = ref<HTMLDivElement>()
const videoSrc = computed(() => (order.value?.video_id ? previewUrl(order.value.video_id) : ''))
const videoFps = computed(() => {
  const v = videos.value.find((x) => x.id === order.value?.video_id)
  return v?.fps ?? 25
})

const STATE_COLOR: Record<string, string> = {
  SEPARATED: '#909399',
  APPROACHING: '#409eff',
  CONTACT: '#e6a23c',
  UNKNOWN: '#f56c6c',
}
const STATE_LABEL: Record<string, string> = {
  SEPARATED: '分离',
  APPROACHING: '接近',
  CONTACT: '接触候选',
  UNKNOWN: '未知/不可判定',
}

const bindAlert = computed<{ type: 'warning' | 'error' | 'info'; text: string } | null>(() => {
  const ist = identity.value
  const s = summary.value
  if (!ist) return null
  if (!ist.caregiver || !ist.elder) {
    const parts = [
      ist.caregiver ? `护工已绑定（${ist.caregiver.person_name}，ID ${ist.caregiver.track_id}）` : '护工未绑定',
      ist.elder ? `老人已绑定（${ist.elder.person_name}，ID ${ist.elder.track_id}）` : '老人未绑定',
    ]
    return {
      type: 'warning',
      text: `身份绑定不完整（${parts.join('，')}）。交互状态判定需要护工与老人两个身份都已绑定，请先到「身份绑定」完成两人绑定（两人需对应视频中不同的 track_id）。`,
    }
  }
  if (!ist.consistent) {
    return {
      type: 'error',
      text: '身份绑定与工单指定人员不一致，无法进行交互分析（IDENTITY_INCONSISTENT）。请到「身份绑定」重新绑定工单指定人员。',
    }
  }
  const rc = s?.reason_counts ?? {}
  const stale = (rc['BINDING_INCOMPLETE'] ?? 0) > 0 || (rc['IDENTITY_INCONSISTENT'] ?? 0) > 0
  if (!s || s.total_frames === 0 || s.message) {
    return { type: 'info', text: '当前任务尚未生成交互记录，请点击「重算交互分析」按当前身份绑定计算。' }
  }
  if (stale) {
    return {
      type: 'warning',
      text: '检测任务运行时身份尚未绑定完整，当前交互记录为旧结果（BINDING_INCOMPLETE / IDENTITY_INCONSISTENT）。身份绑定现已就绪，请点击「重算交互分析」按当前绑定重新计算。',
    }
  }
  if (s.analyzable_frames === 0) {
    const missing = Object.keys(rc).filter((k) => k.endsWith('_MISSING') || k === 'LOST_TIMEOUT' || k === 'INVALID_BBOX')
    const missingText = missing.length ? `原因：${missing.map((k) => `${k} ${rc[k]} 帧`).join('，')}` : '无有效观测'
    return {
      type: 'warning',
      text: `已按当前绑定重算，但视频中未能同时观测到护工与老人对应的轨迹（${missingText}）。请确认绑定的 track_id 是否正确，且视频中两人同时出现（单人录像无法判定交互状态）。`,
    }
  }
  return null
})

const segments = computed(() => {
  const segs: { state: string; startFrame: number; startTime: number; endTime: number }[] = []
  let cur: { state: string; startFrame: number; startTime: number; endTime: number } | null = null
  for (const r of records.value) {
    if (!cur || cur.state !== r.state) {
      if (cur) segs.push(cur)
      cur = { state: r.state, startFrame: r.frame_index, startTime: r.timestamp, endTime: r.timestamp }
    }
    if (cur) cur.endTime = r.timestamp
  }
  if (cur) segs.push(cur)
  return segs
})

function apiError(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return detail ?? fallback
}

async function loadBase(): Promise<void> {
  const [os, vs] = await Promise.all([getCareOrders(), getVideos()])
  orders.value = os.filter((o) => o.task_id !== null)
  videos.value = vs
}

async function selectOrder(orderId: number): Promise<void> {
  selectedOrderId.value = orderId
  loading.value = true
  records.value = []
  recordsByFrame.clear()
  framesByIndex.clear()
  currentRec.value = null
  summary.value = null
  try {
    const o = orders.value.find((x) => x.id === orderId)
    if (!o || o.task_id === null) return
    const [ist, summ] = await Promise.all([
      getIdentityStatus(orderId),
      getInteractionSummary(o.task_id),
    ])
    identity.value = ist
    summary.value = summ
    const res = await getTaskInteractions(o.task_id, { page_size: 20000 })
    records.value = res.items
    for (const r of res.items) recordsByFrame.set(r.frame_index, r)
    const dets = await getTaskDetections(o.task_id)
    for (const f of dets) framesByIndex.set(f.frame_index, f)
  } catch (err) {
    ElMessage.error(apiError(err, '加载交互数据失败'))
  } finally {
    loading.value = false
  }
}

async function reanalyze(): Promise<void> {
  if (!order.value?.task_id) return
  analyzing.value = true
  try {
    if (order.value.id) {
      try {
        identity.value = await getIdentityStatus(order.value.id)
      } catch {
        /* ignore */
      }
    }
    summary.value = await analyzeTaskInteractions(order.value.task_id)
    records.value = []
    recordsByFrame.clear()
    const res = await getTaskInteractions(order.value.task_id, { page_size: 20000 })
    records.value = res.items
    for (const r of res.items) recordsByFrame.set(r.frame_index, r)
    ElMessage.success('交互分析已重算')
  } catch (err) {
    ElMessage.error(apiError(err, '重算失败'))
  } finally {
    analyzing.value = false
  }
}

function onTimeUpdate(): void {
  if (!videoRef.value) return
  const fi = Math.floor(videoRef.value.currentTime * videoFps.value)
  currentRec.value = recordsByFrame.get(fi) ?? null
  draw()
}

function draw(): void {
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

  const rec = currentRec.value
  if (!rec || !videoRef.value) return
  const fi = Math.floor(videoRef.value.currentTime * videoFps.value)
  const f = framesByIndex.get(fi)
  if (!f) return
  const cg = f.detections.find((d) => d.track_id === rec.caregiver_track_id)
  const el = f.detections.find((d) => d.track_id === rec.elder_track_id)

  ctx.lineWidth = 3
  ctx.font = '15px sans-serif'
  const drawBox = (d: DetectionFrame['detections'][number], color: string, label: string): void => {
    const [x1, y1, x2, y2] = d.bbox
    ctx.strokeStyle = color
    ctx.fillStyle = color
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1)
    ctx.fillText(label, x1, Math.max(y1 - 8, 14))
  }
  if (cg) {
    drawBox(cg, '#4363d8', `护工：${identity.value?.caregiver?.person_name ?? ''}（ID ${cg.track_id}）`)
  }
  if (el) {
    drawBox(el, '#f58231', `老人：${identity.value?.elder?.person_name ?? ''}（ID ${el.track_id}）`)
  }
  if (cg && el) {
    // 中心连线
    const c1 = [(cg.bbox[0] + cg.bbox[2]) / 2, (cg.bbox[1] + cg.bbox[3]) / 2]
    const c2 = [(el.bbox[0] + el.bbox[2]) / 2, (el.bbox[1] + el.bbox[3]) / 2]
    ctx.strokeStyle = 'rgba(255,255,255,0.9)'
    ctx.lineWidth = 1.5
    ctx.setLineDash([4, 4])
    ctx.beginPath()
    ctx.moveTo(c1[0], c1[1])
    ctx.lineTo(c2[0], c2[1])
    ctx.stroke()
    ctx.setLineDash([])
    for (const [x, y] of [c1, c2]) {
      ctx.beginPath()
      ctx.arc(x, y, 4, 0, Math.PI * 2)
      ctx.fill()
    }
  }
}

function seekTo(frameIndex: number): void {
  if (!videoRef.value) return
  videoRef.value.currentTime = frameIndex / videoFps.value
}

function fmtTime(t: number | null): string {
  if (t === null || t === undefined) return '-'
  return `${t.toFixed(2)}s`
}

function onVideoMeta(): void {
  fitVideoBox(playerBoxRef.value, videoRef.value)
  draw()
}

function onWindowResize(): void {
  fitVideoBox(playerBoxRef.value, videoRef.value)
  draw()
}

onMounted(() => {
  loadBase()
  window.addEventListener('resize', onWindowResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onWindowResize)
})
</script>

<template>
  <div>
    <el-card shadow="never">
      <template #header>选择照护工单（须已关联分析任务）</template>
      <div class="row">
        <el-select v-model="selectedOrderId" placeholder="选择工单" style="width: 340px" @change="selectOrder">
          <el-option
            v-for="o in orders"
            :key="o.id"
            :label="`${o.order_code}｜${o.caregiver_name}→${o.elder_name}（task#${o.task_id}）`"
            :value="o.id"
          />
        </el-select>
        <el-button type="warning" :loading="analyzing" :disabled="!order" @click="reanalyze">
          重算交互分析
        </el-button>
      </div>
    </el-card>

    <el-card v-if="order" shadow="never" class="card">
      <template #header>
        <span>交互状态分析：{{ order.caregiver_name }}（护工）↔ {{ order.elder_name }}（老人）</span>
        <el-tag
          v-if="identity"
          size="small"
          :type="identity.consistent ? 'success' : 'warning'"
          class="consist"
        >
          {{ identity.consistent ? '身份一致' : '身份不一致' }}
        </el-tag>
      </template>
      <el-alert
        v-if="bindAlert"
        :type="bindAlert.type"
        :title="bindAlert.text"
        show-icon
        :closable="false"
        class="bind-alert"
      >
        <template v-if="bindAlert.type !== 'error' && identity?.caregiver && identity?.elder && identity.consistent" #default>
          <el-button size="small" type="warning" :loading="analyzing" class="alert-btn" @click="reanalyze">
            重算交互分析
          </el-button>
        </template>
      </el-alert>
      <div class="layout">
        <div class="left">
          <div v-if="videoSrc" ref="playerBoxRef" class="player-box">
            <video
              ref="videoRef"
              :src="videoSrc"
              controls
              @loadedmetadata="onVideoMeta"
              @timeupdate="onTimeUpdate"
            />
            <canvas ref="canvasRef" class="overlay" />
          </div>
          <div class="frame-info">
            <template v-if="currentRec">
              帧 {{ currentRec.frame_index }}（t={{ fmtTime(currentRec.timestamp) }}）｜
              状态 <span :style="{ color: STATE_COLOR[currentRec.state] }">{{ STATE_LABEL[currentRec.state] ?? currentRec.state }}</span>
              ｜ {{ currentRec.is_observed ? '实际观测' : `预测(${currentRec.quality_status})` }}
            </template>
            <span v-else>播放视频查看各帧交互状态</span>
          </div>
        </div>

        <div class="right">
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="当前状态">
              <el-tag :color="STATE_COLOR[currentRec?.state ?? 'UNKNOWN']" style="color:#fff">
                {{ STATE_LABEL[currentRec?.state ?? 'UNKNOWN'] }}
              </el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="相对方位">{{ currentRec?.relative_direction ?? '-' }}</el-descriptions-item>
            <el-descriptions-item label="中心距离">{{ currentRec?.distance_center != null ? `${currentRec.distance_center} px` : '-' }}</el-descriptions-item>
            <el-descriptions-item label="归一化距离">{{ currentRec?.distance_normalized ?? '-' }}</el-descriptions-item>
            <el-descriptions-item label="边框距离">{{ currentRec?.distance_bbox != null ? `${currentRec.distance_bbox} px` : '-' }}</el-descriptions-item>
            <el-descriptions-item label="IoU">{{ currentRec?.iou ?? '-' }}</el-descriptions-item>
            <el-descriptions-item label="置信度">{{ currentRec?.confidence ?? '-' }}</el-descriptions-item>
            <el-descriptions-item label="数据质量">
              <span :style="{ color: currentRec?.quality_status === 'observed' ? '#67c23a' : '#e6a23c' }">
                {{ currentRec?.quality_status ?? '-' }}
              </span>
            </el-descriptions-item>
            <el-descriptions-item label="判定原因">{{ currentRec?.reason ?? '正常' }}</el-descriptions-item>
          </el-descriptions>
        </div>
      </div>

      <div class="block">
        <div class="block-title">状态时间轴（点击跳转）</div>
        <div class="timeline">
          <div
            v-for="(s, i) in segments"
            :key="i"
            class="seg"
            :style="{ background: STATE_COLOR[s.state], flexGrow: Math.max(0.2, s.endTime - s.startTime || 0.2) }"
            :title="`${STATE_LABEL[s.state] ?? s.state} ${fmtTime(s.startTime)}~${fmtTime(s.endTime)} 帧${s.startFrame}`"
            @click="seekTo(s.startFrame)"
          />
        </div>
        <div class="legend">
          <span v-for="st in ['SEPARATED', 'APPROACHING', 'CONTACT', 'UNKNOWN']" :key="st" class="legend-item">
            <i class="dot" :style="{ background: STATE_COLOR[st] }" />{{ STATE_LABEL[st] }}
          </span>
        </div>
      </div>

      <div class="block">
        <div class="block-title">统计</div>
        <el-table :data="summary?.states ?? []" size="small" style="max-width: 520px">
          <el-table-column label="状态" width="140">
            <template #default="{ row }">{{ STATE_LABEL[row.state] ?? row.state }}</template>
          </el-table-column>
          <el-table-column prop="frames" label="帧数" width="90" />
          <el-table-column label="持续时间" width="140">
            <template #default="{ row }">{{ row.duration.toFixed(3) }}s</template>
          </el-table-column>
        </el-table>
        <div class="stats-line">
          有效观测帧 {{ summary?.valid_observed_frames }} / 总 {{ summary?.total_frames }}｜
          可判定 {{ summary?.analyzable_frames }}｜
          状态变化 {{ summary?.state_change_count }} 次
        </div>
        <div class="stats-line muted">
          {{ summary?.message ?? '未绑定工单等特殊说明见上方原因' }}
        </div>
      </div>
    </el-card>

    <el-card v-else shadow="never" class="card">
      <el-empty description="请选择一个已关联分析任务的工单" />
    </el-card>
  </div>
</template>

<style scoped>
.row {
  display: flex;
  align-items: center;
  gap: 12px;
}
.card {
  margin-top: 16px;
}
.consist {
  margin-left: 12px;
}
.layout {
  display: flex;
  gap: 16px;
  flex-wrap: wrap;
}
.bind-alert {
  margin-bottom: 14px;
}
.alert-btn {
  margin-top: 6px;
}
.left {
  flex: 1 1 460px;
  min-width: 360px;
}
.right {
  flex: 0 0 320px;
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
.block {
  margin-top: 16px;
}
.block-title {
  font-weight: 600;
  margin-bottom: 8px;
  color: #303133;
}
.timeline {
  display: flex;
  height: 22px;
  border-radius: 4px;
  overflow: hidden;
  border: 1px solid #ebeef5;
}
.seg {
  cursor: pointer;
}
.legend {
  margin-top: 8px;
  display: flex;
  gap: 16px;
  font-size: 12px;
  color: #606266;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.dot {
  width: 10px;
  height: 10px;
  border-radius: 2px;
  display: inline-block;
}
.stats-line {
  margin-top: 10px;
  font-size: 13px;
  color: #303133;
}
.muted {
  color: #909399;
}
</style>
