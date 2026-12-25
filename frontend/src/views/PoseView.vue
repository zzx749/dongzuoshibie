<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  analyzeTaskPose,
  getCareOrders,
  getIdentityStatus,
  getPoseConfig,
  getTaskPose,
  getVideos,
  previewUrl,
} from '../api'
import type { CareOrder, IdentityStatus, PoseConfig, PoseRecord, VideoSource } from '../types'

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
const poseByFrame = new Map<number, { caregiver: PoseRecord | null; elder: PoseRecord | null }>()
const currentPose = ref<{ caregiver: PoseRecord | null; elder: PoseRecord | null } | null>(null)
const analyzing = ref(false)
const loading = ref(false)

const videoRef = ref<HTMLVideoElement>()
const canvasRef = ref<HTMLCanvasElement>()
const videoSrc = computed(() => (order.value?.video_id ? previewUrl(order.value.video_id) : ''))
const videoFps = computed(() => videos.value.find((v) => v.id === order.value?.video_id)?.fps ?? 25)

const COLOR = { caregiver: '#4363d8', elder: '#f58231' }

function apiError(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return detail ?? fallback
}

async function loadBase(): Promise<void> {
  const [os, vs, cfg] = await Promise.all([getCareOrders(), getVideos(), getPoseConfig()])
  orders.value = os.filter((o) => o.task_id !== null)
  videos.value = vs
  poseConfig.value = cfg
}

async function selectOrder(orderId: number): Promise<void> {
  selectedOrderId.value = orderId
  loading.value = true
  poseByFrame.clear()
  currentPose.value = null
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

onMounted(loadBase)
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
          <div v-if="videoSrc" class="player-box">
            <video
              ref="videoRef"
              :src="videoSrc"
              controls
              @loadedmetadata="draw"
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
          </el-descriptions>
        </div>
      </div>

      <div class="block">
        <div class="block-title">护理动作分类（V1 暂不可用）</div>
        <el-alert
          type="info"
          show-icon
          :closable="false"
          title="护理动作分类模型尚未完成真实数据训练，当前暂不可用。"
          description="7.1 阶段仅提供姿态关键点提取与展示；动作分类需在具备真实标注数据并完成训练与验证后启用。"
        />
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
  display: block;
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
.muted {
  color: #909399;
}
</style>
