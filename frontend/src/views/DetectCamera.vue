<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getCameras, getCameraDetectFrame, getCameraDetectStats, stopCameraDetect } from '../api'
import type { CameraDetectStats, CameraDevice } from '../types'

const devices = ref<CameraDevice[]>([])
const selected = ref<number | null>(null)
const streaming = ref(false)
const stats = ref<CameraDetectStats | null>(null)
const canvasRef = ref<HTMLCanvasElement>()

let frameTimer: number | null = null
let statsTimer: number | null = null
let inFlight = false

function apiError(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return detail ?? fallback
}

async function loadDevices(): Promise<void> {
  try {
    const list = await getCameras()
    devices.value = list
    if (list.length > 0 && selected.value === null) selected.value = list[0].device_index
  } catch (err) {
    ElMessage.error(apiError(err, '获取摄像头列表失败'))
  }
}

async function drawBlob(blob: Blob): Promise<void> {
  const canvas = canvasRef.value
  if (!canvas) return
  const url = URL.createObjectURL(blob)
  const img = new Image()
  await new Promise<void>((resolve) => {
    img.onload = () => resolve()
    img.onerror = () => resolve()
    img.src = url
  })
  if (canvas.width !== img.width || canvas.height !== img.height) {
    canvas.width = img.width
    canvas.height = img.height
  }
  const ctx = canvas.getContext('2d')
  if (ctx) ctx.drawImage(img, 0, 0)
  URL.revokeObjectURL(url)
}

async function handleStart(): Promise<void> {
  if (selected.value === null) return
  streaming.value = true
  stats.value = null
  if (frameTimer) window.clearInterval(frameTimer)
  frameTimer = window.setInterval(async () => {
    if (inFlight || selected.value === null) return
    inFlight = true
    try {
      const blob = await getCameraDetectFrame(selected.value)
      if (blob) await drawBlob(blob)
    } catch {
      /* 单帧失败忽略 */
    } finally {
      inFlight = false
    }
  }, 120)
  if (statsTimer) window.clearInterval(statsTimer)
  statsTimer = window.setInterval(async () => {
    if (selected.value === null) return
    try {
      stats.value = await getCameraDetectStats(selected.value)
    } catch {
      /* ignore */
    }
  }, 1000)
}

async function handleStop(): Promise<void> {
  streaming.value = false
  if (frameTimer) {
    window.clearInterval(frameTimer)
    frameTimer = null
  }
  if (statsTimer) {
    window.clearInterval(statsTimer)
    statsTimer = null
  }
  if (selected.value !== null) {
    try {
      await stopCameraDetect(selected.value)
    } catch (err) {
      ElMessage.error(apiError(err, '停止失败'))
    }
  }
}

onMounted(loadDevices)
onBeforeUnmount(() => {
  if (frameTimer) window.clearInterval(frameTimer)
  if (statsTimer) window.clearInterval(statsTimer)
})
</script>

<template>
  <div>
    <el-card shadow="never">
      <template #header>摄像头实时人员检测</template>
      <div class="row">
        <el-select
          v-model="selected"
          placeholder="选择摄像头"
          style="width: 240px"
          :disabled="streaming"
        >
          <el-option
            v-for="d in devices"
            :key="d.device_index"
            :label="`摄像头 ${d.device_index}（${d.width}×${d.height}）`"
            :value="d.device_index"
          />
        </el-select>
        <el-button type="primary" :disabled="streaming" @click="handleStart">开始检测</el-button>
        <el-button type="danger" :disabled="!streaming" @click="handleStop">停止检测</el-button>
      </div>
      <el-alert
        v-if="devices.length === 0"
        type="warning"
        show-icon
        :closable="false"
        title="未检测到可用摄像头"
        class="alert"
      />
      <div v-if="streaming && stats" class="stats">
        <span>人数：<b>{{ stats.last_person_count }}</b></span>
        <span>当前跟踪：<b>{{ stats.current_tracks }}</b></span>
        <span>累计跟踪人数：{{ stats.total_tracks }}</span>
        <span>跟踪ID：{{ stats.track_ids.length ? stats.track_ids.join(', ') : '-' }}</span>
        <span>累计检测人次：{{ stats.persons }}</span>
        <span>帧数：{{ stats.frames }}</span>
        <span>平均推理：{{ stats.avg_inference_ms }} ms</span>
        <span>FPS：{{ stats.fps }}</span>
        <span>设备：{{ stats.device ?? '-' }}</span>
        <span v-if="stats.error" class="err">{{ stats.error }}</span>
      </div>
    </el-card>

    <el-card shadow="never" class="card">
      <template #header>实时画面（检测框）</template>
      <div v-if="streaming" class="preview">
        <canvas ref="canvasRef" class="cam-canvas" />
      </div>
      <el-empty v-else description="尚未开始检测" />
    </el-card>
  </div>
</template>

<style scoped>
.row {
  display: flex;
  align-items: center;
  gap: 12px;
}
.alert {
  margin-top: 12px;
}
.stats {
  margin-top: 10px;
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  font-size: 13px;
  color: #606266;
}
.err {
  color: #f56c6c;
}
.card {
  margin-top: 16px;
}
.preview {
  background: #000;
  border-radius: 4px;
  padding: 8px;
  display: flex;
  justify-content: center;
}
.cam-canvas {
  max-width: 100%;
  display: block;
}
</style>
