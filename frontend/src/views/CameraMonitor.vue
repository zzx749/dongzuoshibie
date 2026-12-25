<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  getCameraFrame,
  getCameraRecordFrame,
  getCameraRecordStatus,
  getCameras,
  startCamera,
  startCameraRecord,
  stopCamera,
  stopCameraRecord,
  testCamera,
} from '../api'
import type { CameraDevice, CameraTestResult, VideoSource } from '../types'

const router = useRouter()
const devices = ref<CameraDevice[]>([])
const selected = ref<number | null>(null)
const testResult = ref<CameraTestResult | null>(null)
const testing = ref(false)
const streaming = ref(false)
const canvasRef = ref<HTMLCanvasElement>()

// 录制状态
const recording = ref(false)
const recordStarting = ref(false)
const recordStopping = ref(false)
const recordInfo = ref({ frames: 0, seconds: 0, width: null as number | null, height: null as number | null, fps: null as number | null })
const lastSaved = ref<VideoSource | null>(null)

let pollTimer: number | null = null
let recordFrameTimer: number | null = null
let recordStatusTimer: number | null = null
let inFlight = false
let inFlightRec = false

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

async function handleTest(): Promise<void> {
  if (selected.value === null || recording.value) return
  testing.value = true
  try {
    testResult.value = await testCamera(selected.value)
  } catch (err) {
    ElMessage.error(apiError(err, '摄像头测试失败'))
  } finally {
    testing.value = false
  }
}

async function handleStart(): Promise<void> {
  if (selected.value === null || recording.value) return
  try {
    await startCamera(selected.value)
    streaming.value = true
    if (pollTimer) window.clearInterval(pollTimer)
    pollTimer = window.setInterval(async () => {
      if (inFlight || selected.value === null) return
      inFlight = true
      try {
        const blob = await getCameraFrame(selected.value)
        await drawBlob(blob)
      } catch {
        /* 单帧失败忽略，下帧继续 */
      } finally {
        inFlight = false
      }
    }, 120)
  } catch (err) {
    ElMessage.error(apiError(err, '摄像头打开失败'))
  }
}

async function handleStop(): Promise<void> {
  streaming.value = false
  if (pollTimer) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
  if (selected.value !== null) {
    try {
      await stopCamera(selected.value)
    } catch (err) {
      ElMessage.error(apiError(err, '停止失败'))
    }
  }
}

// ---------------- 录制 ----------------
function clearRecordTimers(): void {
  if (recordFrameTimer) {
    window.clearInterval(recordFrameTimer)
    recordFrameTimer = null
  }
  if (recordStatusTimer) {
    window.clearInterval(recordStatusTimer)
    recordStatusTimer = null
  }
}

function startRecordPolling(index: number): void {
  clearRecordTimers()
  recordFrameTimer = window.setInterval(async () => {
    if (inFlightRec || !recording.value || selected.value !== index) return
    inFlightRec = true
    try {
      const blob = await getCameraRecordFrame(index)
      await drawBlob(blob)
    } catch {
      /* 单帧失败忽略 */
    } finally {
      inFlightRec = false
    }
  }, 120)
  recordStatusTimer = window.setInterval(async () => {
    if (!recording.value || selected.value !== index) return
    try {
      const s = await getCameraRecordStatus(index)
      recordInfo.value = { frames: s.frames, seconds: s.seconds, width: s.width, height: s.height, fps: s.fps }
    } catch {
      /* ignore */
    }
  }, 500)
}

async function handleRecordStart(): Promise<void> {
  if (selected.value === null || recording.value) return
  recordStarting.value = true
  try {
    if (streaming.value) await handleStop() // 释放预览对摄像头的占用
    lastSaved.value = null
    const r = await startCameraRecord(selected.value)
    recording.value = true
    recordInfo.value = { frames: 0, seconds: 0, width: r.width, height: r.height, fps: r.fps }
    startRecordPolling(selected.value)
  } catch (err) {
    ElMessage.error(apiError(err, '开始录制失败'))
  } finally {
    recordStarting.value = false
  }
}

async function handleRecordStop(): Promise<void> {
  if (selected.value === null || !recording.value || recordStopping.value) return
  recordStopping.value = true
  const idx = selected.value
  try {
    const v = await stopCameraRecord(idx)
    lastSaved.value = v
    ElMessage.success(`录制已保存：${v.name}`)
  } catch (err) {
    ElMessage.error(apiError(err, '停止录制失败'))
  } finally {
    recording.value = false
    clearRecordTimers()
    recordStopping.value = false
  }
}

function handleDeviceChange(): void {
  if (recording.value) return
  handleStop()
}

function goDetect(): void {
  router.push('/detect')
}

function goVideos(): void {
  router.push('/videos')
}

onMounted(loadDevices)
onBeforeUnmount(() => {
  if (pollTimer) window.clearInterval(pollTimer)
  clearRecordTimers()
  // 离开页面时若仍在录制：自动停止并保存，避免后台持续占用摄像头
  if (recording.value && selected.value !== null) {
    stopCameraRecord(selected.value).catch(() => undefined)
  }
})
</script>

<template>
  <div>
    <el-card shadow="never">
      <template #header>摄像头设备</template>
      <div class="row">
        <el-select
          v-model="selected"
          placeholder="选择摄像头"
          style="width: 220px"
          :disabled="recording"
          @change="handleDeviceChange"
        >
          <el-option
            v-for="d in devices"
            :key="d.device_index"
            :label="`摄像头 ${d.device_index}（${d.width}×${d.height}）`"
            :value="d.device_index"
          />
        </el-select>
        <el-button :loading="testing" :disabled="recording" @click="handleTest">测试画面</el-button>
        <el-button type="primary" :disabled="streaming || recording" @click="handleStart">开始实时监测</el-button>
        <el-button type="danger" :disabled="!streaming" @click="handleStop">停止</el-button>
        <el-button type="success" :loading="recordStarting" :disabled="recording || selected === null" @click="handleRecordStart">
          开始录制
        </el-button>
        <el-button type="danger" :loading="recordStopping" :disabled="!recording" @click="handleRecordStop">
          停止录制并保存
        </el-button>
      </div>
      <div v-if="recording" class="record-status">
        <span class="dot" /> 录制中 ｜ {{ recordInfo.seconds.toFixed(1) }} s ｜ {{ recordInfo.frames }} 帧 ｜
        {{ recordInfo.width }}×{{ recordInfo.height }} @ {{ recordInfo.fps ?? '-' }} fps
      </div>
      <el-alert
        v-if="devices.length === 0"
        type="warning"
        show-icon
        :closable="false"
        title="未检测到可用摄像头"
        description="请检查摄像头连接后重新进入页面"
        class="alert"
      />
    </el-card>

    <el-card shadow="never" class="card">
      <template #header>{{ recording ? '实时预览（录制中）' : '实时预览' }}</template>
      <div v-if="streaming || recording" class="preview">
        <canvas ref="canvasRef" class="cam-canvas" />
      </div>
      <el-empty v-else description="尚未开始实时监测" />
    </el-card>

    <el-card v-if="lastSaved" shadow="never" class="card">
      <template #header>录制已保存</template>
      <div class="saved-row">
        <span>
          视频 <b>{{ lastSaved.name }}</b>（{{ lastSaved.width }}×{{ lastSaved.height }}，
          {{ lastSaved.duration != null ? lastSaved.duration.toFixed(1) + 's' : '-' }}）已加入视频库，可进行视频检测、身份绑定与交互/姿态分析。
        </span>
        <el-button type="primary" size="small" @click="goDetect">前往视频检测</el-button>
        <el-button size="small" @click="goVideos">视频管理</el-button>
      </div>
    </el-card>

    <el-card v-if="testResult" shadow="never" class="card">
      <template #header>测试画面（{{ testResult.device_index }} 号摄像头）</template>
      <div class="test-box">
        <img :src="testResult.image_base64" alt="测试画面" style="max-width: 100%" />
        <div class="meta">
          分辨率 {{ testResult.width }}×{{ testResult.height }} ｜ 帧率
          {{ testResult.fps ?? '未知' }}
        </div>
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.alert {
  margin-top: 12px;
}
.record-status {
  margin-top: 10px;
  font-size: 13px;
  color: #e6a23c;
  display: flex;
  align-items: center;
  gap: 6px;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #f56c6c;
  display: inline-block;
  animation: blink 1s infinite;
}
@keyframes blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.25; }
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
.saved-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 14px;
  color: #303133;
}
.test-box {
  display: flex;
  flex-direction: column;
  align-items: center;
  background: #000;
  border-radius: 4px;
  padding: 8px;
}
.meta {
  color: #909399;
  font-size: 13px;
  margin-top: 6px;
}
</style>
