<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadFile, UploadInstance } from 'element-plus'
import { deleteVideo, previewUrl, uploadVideo } from '../api'
import { useVideoStore } from '../stores/videos'
import type { VideoSource } from '../types'

const store = useVideoStore()
const uploadRef = ref<UploadInstance>()
const uploading = ref(false)
const progress = ref(0)
const previewId = ref<number | null>(null)

const previewDialog = computed(() => previewId.value !== null)
const previewSrc = computed(() => (previewId.value !== null ? previewUrl(previewId.value) : ''))
const previewName = computed(
  () => store.videos.find((v) => v.id === previewId.value)?.name ?? '',
)

function formatSize(bytes: number | null): string {
  if (!bytes) return '-'
  const mb = bytes / 1024 / 1024
  return mb >= 1 ? `${mb.toFixed(2)} MB` : `${(bytes / 1024).toFixed(1)} KB`
}

function formatDuration(sec: number | null): string {
  if (!sec) return '-'
  const m = Math.floor(sec / 60)
  const s = Math.round(sec % 60)
  return `${m}:${String(s).padStart(2, '0')}`
}

function formatTime(iso: string): string {
  return new Date(iso).toLocaleString()
}

function apiError(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
  return detail ?? fallback
}

async function onFileChange(file: UploadFile): Promise<void> {
  if (file.status !== 'ready' || !file.raw) return
  uploading.value = true
  progress.value = 0
  try {
    const v = await uploadVideo(file.raw, (p) => {
      progress.value = p
    })
    store.addVideo(v)
    ElMessage.success(`上传成功：${v.name}`)
  } catch (err) {
    ElMessage.error(apiError(err, '上传失败'))
  } finally {
    uploading.value = false
    progress.value = 0
    uploadRef.value?.clearFiles()
  }
}

function openPreview(row: VideoSource): void {
  previewId.value = row.id
}

function closePreview(): void {
  previewId.value = null
}

async function handleDelete(v: VideoSource): Promise<void> {
  try {
    await ElMessageBox.confirm(`确定删除视频「${v.name}」？`, '删除确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteVideo(v.id)
    store.removeVideo(v.id)
    ElMessage.success('已删除')
  } catch (err) {
    ElMessage.error(apiError(err, '删除失败'))
  }
}

onMounted(() => {
  store.fetchVideos()
})
</script>

<template>
  <div>
    <el-card shadow="never">
      <div class="toolbar">
        <el-upload
          ref="uploadRef"
          :show-file-list="false"
          :auto-upload="false"
          :on-change="onFileChange"
          :disabled="uploading"
          accept="video/*"
        >
          <el-button type="primary" :loading="uploading">上传本地视频</el-button>
        </el-upload>
        <span class="tip">支持 MP4 / AVI / MOV / MKV / WEBM，最大 2GB</span>
      </div>
      <el-progress v-if="uploading" :percentage="progress" :stroke-width="12" class="progress" />
    </el-card>

    <el-card shadow="never" class="table-card">
      <el-table :data="store.videos" v-loading="store.loading" empty-text="暂无视频，请上传">
        <el-table-column prop="name" label="视频名称" min-width="200" show-overflow-tooltip />
        <el-table-column label="大小" width="110">
          <template #default="{ row }">{{ formatSize(row.file_size) }}</template>
        </el-table-column>
        <el-table-column label="时长" width="90">
          <template #default="{ row }">{{ formatDuration(row.duration) }}</template>
        </el-table-column>
        <el-table-column label="分辨率" width="110">
          <template #default="{ row }">
            {{ row.width && row.height ? `${row.width}×${row.height}` : '-' }}
          </template>
        </el-table-column>
        <el-table-column label="帧率" width="90">
          <template #default="{ row }">{{ row.fps != null ? row.fps.toFixed(2) : '-' }}</template>
        </el-table-column>
        <el-table-column label="上传时间" width="180">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="150" fixed="right">
          <template #default="{ row }">
            <el-button size="small" type="primary" @click="openPreview(row)">预览</el-button>
            <el-button size="small" type="danger" @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog
      :model-value="previewDialog"
      :title="previewName"
      width="60%"
      destroy-on-close
      @close="closePreview"
    >
      <video v-if="previewSrc" :src="previewSrc" controls autoplay style="width: 100%; max-height: 70vh; background: #000; object-fit: contain" />
    </el-dialog>
  </div>
</template>

<style scoped>
.toolbar {
  display: flex;
  align-items: center;
  gap: 16px;
}
.tip {
  font-size: 13px;
  color: #909399;
}
.progress {
  margin-top: 12px;
}
.table-card {
  margin-top: 16px;
}
</style>
