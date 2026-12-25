<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { getCameras, getCameraFrame, startCamera, stopCamera, testCamera } from '../api'
import type { CameraDevice, CameraTestResult } from '../types'

const devices = ref<CameraDevice[]>([])
const selected = ref<number | null>(null)
const testResult = ref<CameraTestResult | null>(null)
const testing = ref(false)
const streaming = ref(false)
const canvasRef = ref<HTMLCanvasElement>()

let pollTimer: number | null = null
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

async function handleTest(): Promise<void> {
  if (selected.value === null) return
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
  if (selected.value === null) return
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

onMounted(loadDevices)
onBeforeUnmount(() => {
  if (pollTimer) window.clearInterval(pollTimer)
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
          @change="handleStop"
        >
          <el-option
            v-for="d in devices"
            :key="d.device_index"
            :label="`摄像头 ${d.device_index}（${d.width}×${d.height}）`"
            :value="d.device_index"
          />
        </el-select>
        <el-button :loading="testing" @click="handleTest">测试画面</el-button>
        <el-button type="primary" :disabled="streaming" @click="handleStart">开始实时监测</el-button>
        <el-button type="danger" :disabled="!streaming" @click="handleStop">停止</el-button>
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
      <template #header>实时预览</template>
      <div v-if="streaming" class="preview">
        <canvas ref="canvasRef" class="cam-canvas" />
      </div>
      <el-empty v-else description="尚未开始实时监测" />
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
}
.alert {
  margin-top: 12px;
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
