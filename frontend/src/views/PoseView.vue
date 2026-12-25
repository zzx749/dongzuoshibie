<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  analyzeTaskActions,
  analyzeTaskPose,
  analyzeTaskQuality,
  getActionConfig,
  getCareOrders,
  getIdentityStatus,
  getPoseConfig,
  getQualitySummary,
  getTaskActions,
  getTaskPose,
  getTaskQuality,
  getActionSummary,
  getVideos,
  previewUrl,
} from '../api'
import type { ActionConfig, ActionEvent, ActionSummary, CareOrder, FrameQuality, IdentityStatus, PoseConfig, PoseRecord, QualitySummary, VideoSource } from '../types'
import { fitVideoBox } from '../utils/videoFit'

// COCO 17 关键点骨架连线
const SKELETON: [number, number][] = [
  [0, 1], [0, 2], [1, 3], [2, 4],
  [5, 6], [5, 7], [7, 9], [6, 8], [8, 10],
  [5, 11], [6, 12],
  [11, 12], [11, 13], [13, 15], [12, 14], [14, 16],
]

const orders = ref<CareOrder[]>([])
const videos = ref<VideoSource[]>([])
const selectedOrderId = ref<number | null>(null)
const order = computed(() => orders.value.find((o) => o.id === selectedOrderId.value) ?? null)
const identity = ref<IdentityStatus | null>(null)
const poseConfig = ref<PoseConfig | null>(null)
const actionConfig = ref<ActionConfig | null>(null)
const actionEvents = ref<ActionEvent[]>([])
const actionSummary = ref<ActionSummary | null>(null)
const actionAnalyzing = ref(false)
const poseByFrame = new Map<number, { caregiver: PoseRecord | null; elder: PoseRecord | null }>()
const currentPose = ref<{ caregiver: PoseRecord | null; elder: PoseRecord | null } | null>(null)
const analyzing = ref(false)
const loading = ref(false)

// 低质帧处理（质量）
const qualityByFrame = new Map<number, FrameQuality>()
const qualitySummary = ref<QualitySummary | null>(null)
const currentQuality = ref<FrameQuality | null>(null)
const qualityAnalyzing = ref(false)
const qualitySegments = computed(() => {
  const list = Array.from(qualityByFrame.values()).sort((a, b) => a.frame_index - b.frame_index)
  const segs: { trusted: boolean; start: number; end: number }[] = []
  let cur: { trusted: boolean; start: number; end: number } | null = null
  for (const q of list) {
    if (!cur || cur.trusted !== q.is_trusted) {
      if (cur) segs.push(cur)
      cur = { trusted: q.is_trusted, start: q.frame_index, end: q.frame_index }
    }
    if (cur) cur.end = q.frame_index
  }
  if (cur) segs.push(cur)
  return segs
})
const REASON_LABEL: Record<string, string> = { BLUR: '模糊', OVEREXPOSED: '过曝', OCCLUDED: '遮挡>50%' }

const videoRef = ref<HTMLVideoElement>()
const canvasRef = ref<HTMLCanvasElement>()
const playerBoxRef = ref<HTMLDivElement>()
const videoSrc = computed(() => (order.value?.video_id ? previewUrl(order.value.video_id) : ''))
const videoFps = computed(() => videos.value.find((v) => v.id === order.value?.video_id)?.fps ?? 25)

const COLOR = { caregiver: '#4363d8', elder: '#f58231' }

function apiError(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return detail ?? fallback
}

async function loadBase(): Promise<void> {
  const [os, vs, cfg, acfg] = await Promise.all([getCareOrders(), getVideos(), getPoseConfig(), getActionConfig()])
  orders.value = os.filter((o) => o.task_id !== null)
  videos.value = vs
  poseConfig.value = cfg
  actionConfig.value = acfg
}

async function selectOrder(orderId: number): Promise<void> {
  selectedOrderId.value = orderId
  loading.value = true
  poseByFrame.clear()
  qualityByFrame.clear()
  currentPose.value = null
  currentQuality.value = null
  qualitySummary.value = null
  try {
    const o = orders.value.find((x) => x.id === orderId)
    if (!o || o.task_id === null) return
    identity.value = await getIdentityStatus(orderId)
    const res = await getTaskPose(o.task_id, { page_size: 20000 })
    for (const r of res.items) {
      const k = r.frame_index
      const cur = poseByFrame.get(k) ?? { caregiver: null, elder: null }
      if (r.role === 'CAREGIVER') cur.caregiver = r
      else if (r.role === 'ELDER') cur.elder = r
      poseByFrame.set(k, cur)
    }
    const qres = await getTaskQuality(o.task_id, { page_size: 20000 })
    for (const q of qres.items) qualityByFrame.set(q.frame_index, q)
    qualitySummary.value = await getQualitySummary(o.task_id)
    actionEvents.value = []
    actionSummary.value = null
    if (actionConfig.value?.available) {
      const [ares, asum] = await Promise.all([getTaskActions(o.task_id), getActionSummary(o.task_id)])
      actionEvents.value = ares.items
      actionSummary.value = asum
    }
  } catch (err) {
    ElMessage.error(apiError(err, '加载姿态数据失败'))
  } finally {
    loading.value = false
  }
}

async function reExtract(): Promise<void> {
  if (!order.value?.task_id) return
  analyzing.value = true
  try {
    const r = await analyzeTaskPose(order.value.task_id)
    ElMessage.success(`姿态提取完成：记录 ${r.total_records}（观测 ${r.observed} / 低置信 ${r.low_confidence} / 缺失 ${r.missing} / 异常 ${r.invalid}）`)
    await selectOrder(order.value.id)
  } catch (err) {
    ElMessage.error(apiError(err, '姿态提取失败'))
  } finally {
    analyzing.value = false
  }
}

function onTimeUpdate(): void {
  if (!videoRef.value) return
  const fi = Math.floor(videoRef.value.currentTime * videoFps.value)
  currentPose.value = poseByFrame.get(fi) ?? null
  currentQuality.value = qualityByFrame.get(fi) ?? null
  draw()
}

async function analyzeQuality(): Promise<void> {
  if (!order.value?.task_id) return
  qualityAnalyzing.value = true
  try {
    const s = await analyzeTaskQuality(order.value.task_id)
    ElMessage.success(`质量分析完成：可信 ${s.trusted_frames} / 不可信 ${s.untrusted_frames} / 插值 ${s.interpolated_frames}`)
    await selectOrder(order.value.id)
  } catch (err) {
    ElMessage.error(apiError(err, '质量分析失败'))
  } finally {
    qualityAnalyzing.value = false
  }
}

function seekToFrame(frameIndex: number): void {
  if (videoRef.value) videoRef.value.currentTime = frameIndex / videoFps.value
}

async function runActionAnalyze(): Promise<void> {
  if (!order.value?.task_id || !actionConfig.value?.available) return
  actionAnalyzing.value = true
  try {
    const s = await analyzeTaskActions(order.value.task_id)
    actionSummary.value = s
    const a = await getTaskActions(order.value.task_id)
    actionEvents.value = a.items
    ElMessage.success(`动作分析完成：${s.total_events} 个动作事件`)
  } catch (err) {
    ElMessage.error(apiError(err, '动作分析失败'))
  } finally {
    actionAnalyzing.value = false
  }
}

function actionLabel(code: string): string {
  return actionConfig.value?.labels?.[code] ?? code
}

function onActionRowClick(row: ActionEvent): void {
  seekToFrame(row.start_frame)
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

  const pose = currentPose.value
  if (!pose) return

  const drawSkeleton = (rec: PoseRecord | null, color: string, label: string): void => {
    if (!rec?.keypoints || !rec.keypoint_valid_mask) return
    const kp = rec.keypoints
    const valid = rec.keypoint_valid_mask
    ctx.lineWidth = 3
    ctx.strokeStyle = color
    for (const [a, b] of SKELETON) {
      if (valid[a] && valid[b]) {
        ctx.beginPath()
        ctx.moveTo(kp[a][0], kp[a][1])
        ctx.lineTo(kp[b][0], kp[b][1])
        ctx.stroke()
      }
    }
    for (let i = 0; i < 17; i++) {
      ctx.beginPath()
      ctx.arc(kp[i][0], kp[i][1], 3.5, 0, Math.PI * 2)
      ctx.fillStyle = valid[i] ? color : '#909399'
      ctx.fill()
    }
    ctx.fillStyle = color
    ctx.font = '15px sans-serif'
    ctx.fillText(label, kp[5][0], Math.max(kp[5][1] - 8, 14))
  }

  drawSkeleton(pose.caregiver, COLOR.caregiver, `护工：${identity.value?.caregiver?.person_name ?? ''}（ID ${pose.caregiver?.track_id ?? '-'}）`)
  drawSkeleton(pose.elder, COLOR.elder, `老人：${identity.value?.elder?.person_name ?? ''}（ID ${pose.elder?.track_id ?? '-'}）`)
}

const qualityLabel: Record<string, string> = {
  observed: '观测',
  low_confidence: '低置信',
  missing: '缺失',
  invalid: '异常',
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
      <template #header>选择照护工单（姿态提取）</template>
      <div class="row">
        <el-select v-model="selectedOrderId" placeholder="选择工单" style="width: 340px" @change="selectOrder">
          <el-option
            v-for="o in orders"
            :key="o.id"
            :label="`${o.order_code}｜${o.caregiver_name}→${o.elder_name}（task#${o.task_id}）`"
            :value="o.id"
          />
        </el-select>
        <el-button type="warning" :loading="analyzing" :disabled="!order" @click="reExtract">
          提取/重提取姿态
        </el-button>
        <el-button type="warning" :loading="qualityAnalyzing" :disabled="!order" @click="analyzeQuality">
          质量分析
        </el-button>
      </div>
    </el-card>

    <el-card v-if="order" shadow="never" class="card">
      <template #header>
        姿态关键点分析：{{ order.caregiver_name }}（护工）↔ {{ order.elder_name }}（老人）
        <el-tag v-if="poseConfig" size="small" class="consist">
          {{ poseConfig.model_name }}｜{{ poseConfig.loaded ? poseConfig.device : '未加载' }}
        </el-tag>
      </template>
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
            <span v-if="currentPose">帧 {{ videoRef?.currentTime ? Math.floor(videoRef.currentTime * videoFps) : '-' }}｜播放视频查看骨架</span>
            <span v-else>播放视频查看骨架（护工蓝 / 老人橙）</span>
          </div>
        </div>

        <div class="right">
          <el-descriptions :column="1" border size="small">
            <el-descriptions-item label="护工姿态">
              <template v-if="currentPose?.caregiver">
                质量：{{ qualityLabel[currentPose.caregiver.quality_status] }}
                <span v-if="currentPose.caregiver.reason" class="muted">（{{ currentPose.caregiver.reason }}）</span>
              </template>
              <span v-else class="muted">无记录</span>
            </el-descriptions-item>
            <el-descriptions-item label="老人姿态">
              <template v-if="currentPose?.elder">
                质量：{{ qualityLabel[currentPose.elder.quality_status] }}
                <span v-if="currentPose.elder.reason" class="muted">（{{ currentPose.elder.reason }}）</span>
              </template>
              <span v-else class="muted">无记录</span>
            </el-descriptions-item>
            <el-descriptions-item label="关键点数(护工/老人)">
              <span v-if="currentPose?.caregiver?.keypoint_valid_mask">
                {{ currentPose.caregiver.keypoint_valid_mask.reduce((a, b) => a + b, 0) }}
              </span>
              <span v-else class="muted">-</span>
              /
              <span v-if="currentPose?.elder?.keypoint_valid_mask">
                {{ currentPose.elder.keypoint_valid_mask.reduce((a, b) => a + b, 0) }}
              </span>
              <span v-else class="muted">-</span>
            </el-descriptions-item>
            <el-descriptions-item label="坐标空间">original（原视频坐标）</el-descriptions-item>
            <el-descriptions-item label="姿态模型版本">{{ poseConfig?.model_name ?? '-' }}</el-descriptions-item>
            <el-descriptions-item label="帧质量">
              <template v-if="currentQuality">
                {{ currentQuality.quality_score }} 分
                <el-tag size="small" :type="currentQuality.is_trusted ? 'success' : 'danger'">
                  {{ currentQuality.is_trusted ? '可信' : '不可信' }}
                </el-tag>
                <span v-if="currentQuality.reasons.length">
                  （{{ currentQuality.reasons.map((r) => REASON_LABEL[r] ?? r).join('、') }}）
                </span>
                <span v-if="currentQuality.interpolated">｜已插值补全</span>
              </template>
              <span v-else class="muted">无质量记录</span>
            </el-descriptions-item>
          </el-descriptions>
        </div>
      </div>

      <div v-if="qualitySummary && qualitySummary.total_frames > 0" class="block">
        <div class="block-title">低质帧处理（遮挡&gt;50% / 模糊 / 过曝）</div>
        <div class="timeline">
          <div
            v-for="(s, i) in qualitySegments"
            :key="i"
            class="qseg"
            :style="{ background: s.trusted ? '#67c23a' : '#f56c6c', flexGrow: Math.max(0.2, s.end - s.start + 1) }"
            :title="`帧${s.start}-${s.end} ${s.trusted ? '可信' : '不可信'}`"
            @click="seekToFrame(s.start)"
          />
        </div>
        <div class="stats-line">
          可信 {{ qualitySummary.trusted_frames }} / 不可信 {{ qualitySummary.untrusted_frames }} / 插值补全 {{ qualitySummary.interpolated_frames }}｜平均质量分 {{ qualitySummary.avg_quality_score }}｜
          <span v-for="(n, r) in qualitySummary.reason_counts" :key="r">{{ REASON_LABEL[r] ?? r }} {{ n }}　</span>
        </div>
      </div>

      <div class="block">
        <div class="block-title">护理动作分类（V1）</div>
        <el-alert
          v-if="actionConfig && !actionConfig.available"
          type="info"
          show-icon
          :closable="false"
          :title="actionConfig.message || '动作分类模型尚未训练，当前暂不可用。'"
          :description="`候选类别：${Object.values(actionConfig.labels).join('、')}；需具备真实标注数据并完成训练与验证后启用。`"
        />
        <template v-else-if="actionConfig && actionConfig.available">
          <div class="row">
            <el-button type="primary" :loading="actionAnalyzing" :disabled="!order" @click="runActionAnalyze">分析动作</el-button>
            <span class="muted">模型 {{ actionConfig.arch }} / {{ actionConfig.model_version }} / 数据集 {{ actionConfig.dataset_version }}</span>
          </div>
          <el-alert
            v-if="actionConfig.prototype"
            type="warning"
            show-icon
            :closable="false"
            class="proto-alert"
            :title="actionConfig.message || '原型模型（非 V1 正式护理动作模型）'"
            description="该模型基于公开 HHI-Assist 骨架数据训练，仅用于管线演示；正式 V1 动作识别需真实标注视频数据训练后启用。"
          />
          <div v-if="actionSummary && actionSummary.total_events === 0" class="stats-line muted">
            {{ actionSummary.message || '暂无动作事件（点击“分析动作”）' }}
          </div>
          <el-table
            v-if="actionEvents.length"
            :data="actionEvents"
            size="small"
            max-height="260"
            class="action-table"
            @row-click="onActionRowClick"
          >
            <el-table-column label="动作" width="110">
              <template #default="{ row }">{{ actionLabel(row.action_class) }}</template>
            </el-table-column>
            <el-table-column label="执行者→对象" min-width="190">
              <template #default="{ row }">
                {{ identity?.caregiver?.person_name }}（ID {{ row.actor_track_id }}）→ {{ identity?.elder?.person_name }}（ID {{ row.target_track_id }}）
              </template>
            </el-table-column>
            <el-table-column label="置信度" width="80">
              <template #default="{ row }">{{ row.confidence.toFixed(2) }}</template>
            </el-table-column>
            <el-table-column label="时间" width="150">
              <template #default="{ row }">{{ row.start_time.toFixed(2) }}s ~ {{ row.end_time.toFixed(2) }}s</template>
            </el-table-column>
            <el-table-column label="触发" width="90">
              <template #default="{ row }">{{ row.trigger_state }}</template>
            </el-table-column>
          </el-table>
        </template>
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
  height: 20px;
  border-radius: 4px;
  overflow: hidden;
  border: 1px solid #ebeef5;
}
.qseg {
  cursor: pointer;
}
.stats-line {
  margin-top: 8px;
  font-size: 13px;
  color: #303133;
}
.action-table {
  margin-top: 8px;
}
.proto-alert {
  margin-top: 8px;
}
.muted {
  color: #909399;
}
</style>
