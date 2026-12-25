<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  createDetectTask,
  getCareOrders,
  getDetectorStatus,
  getTask,
  getTaskDetections,
  getTaskTracks,
  getTrackTrajectory,
  pauseTask,
  previewUrl,
  resumeTask,
  stopTask,
} from '../api'
import { useVideoStore } from '../stores/videos'
import { fitVideoBox } from '../utils/videoFit'
import type { AnalysisTask, CareOrder, DetectorStatus, DetectionFrame, TrackStats, TrajectoryPoint } from '../types'

const route = useRoute()
const store = useVideoStore()
const status = ref<DetectorStatus | null>(null)
const selectedVideoId = ref<number | null>(null)
const careOrders = ref<CareOrder[]>([])
const selectedOrderId = ref<number | null>(null)
const pendingOrderId = ref<number | null>(route.query.order_id ? Number(route.query.order_id) : null)

// 当前视频可关联的工单：已关联此视频、尚未创建分析任务、未取消
const linkableOrders = computed(() =>
  careOrders.value.filter(
    (o) => o.video_id === selectedVideoId.value && !o.task_id && o.status !== 'CANCELLED',
  ),
)

watch(selectedVideoId, () => {
  if (selectedOrderId.value !== null && !linkableOrders.value.some((o) => o.id === selectedOrderId.value)) {
    selectedOrderId.value = null
  }
})

async function loadCareOrders(): Promise<void> {
  try {
    careOrders.value = await getCareOrders()
  } catch {
    /* ignore */
  }
}

function applyPendingOrder(): void {
  if (pendingOrderId.value === null) return
  const o = careOrders.value.find((x) => x.id === pendingOrderId.value)
  pendingOrderId.value = null
  if (!o || !o.video_id) return
  if (!store.videos.some((v) => v.id === o.video_id)) return
  selectedVideoId.value = o.video_id
  if (!o.task_id && o.status !== 'CANCELLED') selectedOrderId.value = o.id
}
const task = ref<AnalysisTask | null>(null)
const frames = ref<DetectionFrame[]>([])
const framesByIndex = new Map<number, DetectionFrame>()
const pollTimer = ref<number | null>(null)
const detectionsLoading = ref(false)
const tracks = ref<TrackStats[]>([])
const selectedTrackId = ref<number | null>(null)
const trajectory = ref<TrajectoryPoint[]>([])
let loadedCount = 0

const videoRef = ref<HTMLVideoElement>()
const canvasRef = ref<HTMLCanvasElement>()
const playerBoxRef = ref<HTMLDivElement>()
const replayOn = ref(false)
const currentFrame = ref<DetectionFrame | null>(null)

const PALETTE = ['#e6194B', '#3cb44b', '#4363d8', '#f58231', '#911eb4', '#42d4f4', '#f032e6', '#bfef45']

const selectedVideo = computed(() => store.videos.find((v) => v.id === selectedVideoId.value) ?? null)
const videoSrc = computed(() => (selectedVideoId.value !== null ? previewUrl(selectedVideoId.value) : ''))
const isRunning = computed(() => task.value?.status === 'running')
const isPaused = computed(() => task.value?.status === 'paused')

const stats = computed(() => {
  const fs = frames.value
  if (!fs.length) return { persons: 0, avgMs: '0', frames: 0 }
  const persons = fs.reduce((a, f) => a + f.person_count, 0)
  const avg = fs.reduce((a, f) => a + f.inference_ms, 0) / fs.length
  return { persons, avgMs: avg.toFixed(2), frames: fs.length }
})

function colorFor(trackId: number | null): string {
  if (trackId === null) return '#00c853'
  return PALETTE[trackId % PALETTE.length]
}

function apiError(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return detail ?? fallback
}

async function loadStatus(): Promise<void> {
  try {
    status.value = await getDetectorStatus()
  } catch {
    ElMessage.error('获取模型状态失败')
  }
}

async function startDetect(): Promise<void> {
  if (selectedVideoId.value === null) {
    ElMessage.warning('请先选择视频')
    return
  }
  try {
    const linkedOrder = selectedOrderId.value !== null ? careOrders.value.find((o) => o.id === selectedOrderId.value) : null
    const t = await createDetectTask(selectedVideoId.value, linkedOrder?.id ?? null)
    task.value = t
    frames.value = []
    framesByIndex.clear()
    loadedCount = 0
    currentFrame.value = null
    tracks.value = []
    selectedTrackId.value = null
    trajectory.value = []
    replayOn.value = false
    startPolling(t.id)
    ElMessage.success(linkedOrder ? `检测任务已启动，已关联工单 ${linkedOrder.order_code}` : '检测任务已启动')
    if (linkedOrder) await loadCareOrders()
  } catch (err) {
    ElMessage.error(apiError(err, '启动失败'))
  }
}

function startPolling(taskId: number): void {
  if (pollTimer.value) window.clearInterval(pollTimer.value)
  pollTimer.value = window.setInterval(async () => {
    try {
      const t = await getTask(taskId)
      task.value = t
      const done = ['success', 'failed', 'stopped'].includes(t.status)
      await loadDetectionsIfNew(taskId, t.processed_frames, done)
      if (done) {
        if (pollTimer.value) {
          window.clearInterval(pollTimer.value)
          pollTimer.value = null
        }
        if (t.status === 'success') {
          ElMessage.success('检测完成')
          await loadTracks(taskId)
        } else if (t.status === 'failed') {
          ElMessage.error(`任务失败：${t.error_message}`)
        }
      }
    } catch {
      /* 忽略轮询错误 */
    }
  }, 600)
}

async function loadTracks(taskId: number): Promise<void> {
  try {
    tracks.value = await getTaskTracks(taskId)
  } catch {
    /* ignore */
  }
}

async function loadDetectionsIfNew(taskId: number, processed: number, done: boolean): Promise<void> {
  if (detectionsLoading.value) return
  if (!done && processed - loadedCount < 30) return
  detectionsLoading.value = true
  try {
    const all = await getTaskDetections(taskId)
    loadedCount = all.length
    for (const f of all) {
      if (!framesByIndex.has(f.frame_index)) framesByIndex.set(f.frame_index, f)
    }
    frames.value = all
  } catch {
    /* ignore */
  } finally {
    detectionsLoading.value = false
  }
}

async function selectTrack(trackId: number): Promise<void> {
  selectedTrackId.value = trackId
  trajectory.value = []
  if (task.value) {
    try {
      trajectory.value = await getTrackTrajectory(task.value.id, trackId)
    } catch (err) {
      ElMessage.error(apiError(err, '加载轨迹失败'))
    }
  }
  drawFrame()
}

async function doPause(): Promise<void> {
  if (!task.value) return
  try {
    task.value = await pauseTask(task.value.id)
  } catch (err) {
    ElMessage.error(apiError(err, '暂停失败'))
  }
}

async function doResume(): Promise<void> {
  if (!task.value) return
  try {
    task.value = await resumeTask(task.value.id)
  } catch (err) {
    ElMessage.error(apiError(err, '继续失败'))
  }
}

async function doStop(): Promise<void> {
  if (!task.value) return
  try {
    task.value = await stopTask(task.value.id)
  } catch (err) {
    ElMessage.error(apiError(err, '停止失败'))
  }
}

function onVideoTimeUpdate(): void {
  if (!videoRef.value || !replayOn.value) return
  const fps = selectedVideo.value?.fps ?? 25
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

  // 选中人员的历史轨迹（真实坐标）
  if (selectedTrackId.value !== null && trajectory.value.length > 1) {
    ctx.beginPath()
    ctx.strokeStyle = 'rgba(255,255,255,0.85)'
    ctx.lineWidth = 2
    trajectory.value.forEach((p, i) => {
      const cx = (p.bbox[0] + p.bbox[2]) / 2
      const cy = (p.bbox[1] + p.bbox[3]) / 2
      if (i === 0) ctx.moveTo(cx, cy)
      else ctx.lineTo(cx, cy)
    })
    ctx.stroke()
  }

  const f = currentFrame.value
  if (!f) return
  ctx.lineWidth = 3
  ctx.font = '16px sans-serif'
  for (const d of f.detections) {
    const [x1, y1, x2, y2] = d.bbox
    const color = colorFor(d.track_id)
    ctx.strokeStyle = color
    ctx.fillStyle = color
    ctx.strokeRect(x1, y1, x2 - x1, y2 - y1)
    const label =
      d.track_id !== null
        ? `ID${d.track_id} ${d.class_name} ${d.confidence.toFixed(2)}`
        : `${d.class_name} ${d.confidence.toFixed(2)}`
    ctx.fillText(label, x1, Math.max(y1 - 8, 6))
  }
}

function toggleReplay(): void {
  replayOn.value = !replayOn.value
  if (replayOn.value) {
    const v = videoRef.value
    if (v) v.play().catch(() => undefined)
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
  loadStatus()
  await Promise.all([store.fetchVideos(), loadCareOrders()])
  applyPendingOrder()
  window.addEventListener('resize', onWindowResize)
})

onBeforeUnmount(() => {
  if (pollTimer.value) window.clearInterval(pollTimer.value)
  window.removeEventListener('resize', onWindowResize)
})
</script>

<template>
  <div>
    <el-card shadow="never">
      <template #header>模型与 GPU 状态</template>
      <el-descriptions :column="3" border size="small">
        <el-descriptions-item label="GPU">{{ status?.gpu_name ?? '-' }}</el-descriptions-item>
        <el-descriptions-item label="CUDA 可用">{{ status?.cuda_available ? '是' : '否' }}</el-descriptions-item>
        <el-descriptions-item label="推理设备">{{ status?.device ?? '-' }}</el-descriptions-item>
        <el-descriptions-item label="模型状态">
          <el-tag :type="status?.loaded ? 'success' : 'danger'" size="small">
            {{ status?.loaded ? '已加载' : (status?.load_error ?? '未加载') }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="半精度 FP16">{{ status?.half ? '启用' : '关闭' }}</el-descriptions-item>
        <el-descriptions-item label="置信度阈值">{{ status?.conf_threshold }}</el-descriptions-item>
      </el-descriptions>
    </el-card>

    <el-card shadow="never" class="card">
      <template #header>视频检测任务（YOLO 检测 + ByteTrack 跟踪）</template>
      <div class="row">
        <el-select v-model="selectedVideoId" placeholder="选择已上传视频" style="width: 260px" :disabled="isRunning || isPaused">
          <el-option v-for="v in store.videos" :key="v.id" :label="`${v.name}（${v.width}×${v.height} ${v.fps ?? '-'}fps）`" :value="v.id" />
        </el-select>
        <el-select
          v-model="selectedOrderId"
          placeholder="关联照护工单（可选，用于身份绑定）"
          clearable
          style="width: 280px"
          :disabled="isRunning || isPaused || selectedVideoId === null"
        >
          <el-option
            v-for="o in linkableOrders"
            :key="o.id"
            :label="`${o.order_code}｜${o.caregiver_name}→${o.elder_name}`"
            :value="o.id"
          />
        </el-select>
        <el-button type="primary" :disabled="isRunning || isPaused" @click="startDetect">开始检测</el-button>
        <el-button :disabled="!isRunning" @click="doPause">暂停</el-button>
        <el-button :disabled="!isPaused" @click="doResume">继续</el-button>
        <el-button type="danger" :disabled="!(isRunning || isPaused)" @click="doStop">停止</el-button>
      </div>
      <div v-if="selectedVideoId !== null && linkableOrders.length === 0" class="order-hint">
        该视频暂无待分析的已关联工单；如需身份绑定，请先在「照护工单」中为该视频关联工单。
      </div>

      <template v-if="task">
        <el-progress :percentage="Math.round(task.progress)" :stroke-width="14" class="progress" />
        <div class="stats">
          <span>状态：<el-tag size="small">{{ task.status }}</el-tag></span>
          <span>已处理：{{ task.processed_frames }} / {{ task.total_frames }}</span>
          <span>设备：{{ task.device ?? '-' }}</span>
          <span>累计检测人次：{{ stats.persons }}</span>
          <span>累计跟踪人数：{{ tracks.length }}</span>
          <span>平均推理：{{ stats.avgMs }} ms</span>
          <span v-if="task.error_message">错误：{{ task.error_message }}</span>
        </div>
      </template>
    </el-card>

    <el-card shadow="never" class="card">
      <template #header>
        <div class="row">
          检测回放
          <el-button size="small" :type="replayOn ? 'primary' : 'default'" @click="toggleReplay">
            {{ replayOn ? '关闭叠加' : '叠加检测框' }}
          </el-button>
        </div>
      </template>
      <div v-if="selectedVideo" class="player">
        <div ref="playerBoxRef" class="player-box">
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
          当前帧：
          <template v-if="currentFrame">
            第 {{ currentFrame.frame_index }} 帧（t={{ currentFrame.timestamp.toFixed(2) }}s）
            可见 {{ currentFrame.person_count }} 人 / 跟踪 {{ currentFrame.track_count }} 个
            <span v-for="(d, i) in currentFrame.detections" :key="i" class="det-chip" :style="{ color: colorFor(d.track_id) }">
              {{ d.track_id !== null ? `ID${d.track_id}` : '未关联' }} {{ d.confidence.toFixed(2) }}
            </span>
          </template>
          <span v-else>无检测数据（播放或等待任务处理）</span>
        </div>
      </div>
      <el-empty v-else description="请先选择视频" />
    </el-card>

    <el-card v-if="tracks.length > 0" shadow="never" class="card">
      <template #header>跟踪人员列表（点击查看轨迹）</template>
      <div class="row tracks-row">
        <el-tag
          v-for="t in tracks"
          :key="t.track_id"
          :type="selectedTrackId === t.track_id ? 'success' : 'info'"
          effect="plain"
          class="track-tag"
          @click="selectTrack(t.track_id)"
        >
          ID{{ t.track_id }}：{{ t.frame_count }} 帧（{{ t.first_frame }}-{{ t.last_frame }}） conf {{ t.max_confidence.toFixed(2) }}
        </el-tag>
      </div>
      <el-table v-if="selectedTrackId !== null && trajectory.length" :data="trajectory" size="small" max-height="260" class="traj-table">
        <el-table-column prop="frame_index" label="帧号" width="90" />
        <el-table-column label="时间" width="100">
          <template #default="{ row }">{{ row.timestamp.toFixed(2) }}s</template>
        </el-table-column>
        <el-table-column label="置信度" width="100">
          <template #default="{ row }">{{ row.confidence.toFixed(3) }}</template>
        </el-table-column>
        <el-table-column label="中心坐标" width="160">
          <template #default="{ row }">
            {{ ((row.bbox[0] + row.bbox[2]) / 2).toFixed(0) }}, {{ ((row.bbox[1] + row.bbox[3]) / 2).toFixed(0) }}
          </template>
        </el-table-column>
        <el-table-column label="bbox" min-width="180">
          <template #default="{ row }">[{{ row.bbox.join(', ') }}]</template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>
</template>

<style scoped>
.card {
  margin-top: 16px;
}
.row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.order-hint {
  margin-top: 8px;
  font-size: 12px;
  color: #909399;
}
.progress {
  margin-top: 14px;
}
.stats {
  margin-top: 10px;
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  font-size: 13px;
  color: #606266;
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
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.det-chip {
  background: #f0f2f5;
  border-radius: 4px;
  padding: 2px 6px;
  font-size: 12px;
}
.tracks-row {
  margin-bottom: 10px;
}
.track-tag {
  cursor: pointer;
}
.traj-table {
  margin-top: 6px;
}
</style>
