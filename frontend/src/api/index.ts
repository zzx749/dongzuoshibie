import axios from 'axios'
import type {
  ActionConfig,
  ActionEvent,
  ActionSummary,
  AnalysisTask,
  Binding,
  CameraDetectStats,
  CameraDevice,
  CameraTestResult,
  CareOrder,
  DetectionFrame,
  DetectorStatus,
  FrameQuality,
  IdentityStatus,
  InteractionRecord,
  InteractionSummary,
  PersonProfile,
  PoseConfig,
  PoseFramePair,
  PoseRecord,
  QualitySummary,
  TrackStats,
  TrajectoryPoint,
  VideoSource,
} from '../types'

export const api = axios.create({ baseURL: '/api', timeout: 30000 })

export async function getVideos(): Promise<VideoSource[]> {
  const res = await api.get<VideoSource[]>('/videos')
  return res.data
}

export async function uploadVideo(
  file: File,
  onProgress?: (percent: number) => void,
): Promise<VideoSource> {
  const form = new FormData()
  form.append('file', file)
  const res = await api.post<VideoSource>('/videos/upload', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: (e) => {
      if (e.total) onProgress?.(Math.round((e.loaded / e.total) * 100))
    },
  })
  return res.data
}

export function previewUrl(id: number): string {
  return `/api/videos/${id}/preview`
}

export async function deleteVideo(id: number): Promise<void> {
  await api.delete(`/videos/${id}`)
}

export async function getCameras(): Promise<CameraDevice[]> {
  const res = await api.get<{ count: number; devices: CameraDevice[] }>('/cameras')
  return res.data.devices
}

export async function testCamera(index: number): Promise<CameraTestResult> {
  const res = await api.post<CameraTestResult>('/cameras/test', { device_index: index })
  return res.data
}

export function cameraStreamUrl(index: number): string {
  return `/api/cameras/${index}/preview`
}

export async function startCamera(index: number): Promise<void> {
  await api.post(`/cameras/${index}/start`)
}

export async function getCameraFrame(index: number): Promise<Blob> {
  const res = await api.get(`/cameras/${index}/frame`, { responseType: 'blob', timeout: 4000 })
  return res.data
}

export async function stopCamera(index: number): Promise<void> {
  await api.post(`/cameras/${index}/stop`)
}

export interface CameraRecordStatus {
  recording: boolean
  device_index: number
  frames: number
  seconds: number
  width: number | null
  height: number | null
  fps: number | null
  error?: string | null
}

export async function startCameraRecord(index: number): Promise<CameraRecordStatus> {
  const res = await api.post<CameraRecordStatus>(`/cameras/${index}/record/start`)
  return res.data
}

export async function stopCameraRecord(index: number): Promise<VideoSource> {
  const res = await api.post<VideoSource>(`/cameras/${index}/record/stop`, null, { timeout: 20000 })
  return res.data
}

export async function getCameraRecordStatus(index: number): Promise<CameraRecordStatus> {
  const res = await api.get<CameraRecordStatus>(`/cameras/${index}/record/status`)
  return res.data
}

export async function getCameraRecordFrame(index: number): Promise<Blob> {
  const res = await api.get(`/cameras/${index}/record/frame`, { responseType: 'blob', timeout: 4000 })
  return res.data
}

export async function getDetectorStatus(): Promise<DetectorStatus> {
  const res = await api.get<DetectorStatus>('/detector/status')
  return res.data
}

export async function createDetectTask(videoSourceId: number, careOrderId?: number | null): Promise<AnalysisTask> {
  const payload: { video_source_id: number; care_order_id?: number } = { video_source_id: videoSourceId }
  if (careOrderId != null) payload.care_order_id = careOrderId
  const res = await api.post<AnalysisTask>('/tasks/detect', payload)
  return res.data
}

export async function getTask(id: number): Promise<AnalysisTask> {
  const res = await api.get<AnalysisTask>(`/tasks/${id}`)
  return res.data
}

export async function getTaskDetections(id: number): Promise<DetectionFrame[]> {
  const res = await api.get<DetectionFrame[]>(`/tasks/${id}/detections?limit=100000`)
  return res.data
}

export async function pauseTask(id: number): Promise<AnalysisTask> {
  const res = await api.post<AnalysisTask>(`/tasks/${id}/pause`)
  return res.data
}

export async function resumeTask(id: number): Promise<AnalysisTask> {
  const res = await api.post<AnalysisTask>(`/tasks/${id}/resume`)
  return res.data
}

export async function stopTask(id: number): Promise<AnalysisTask> {
  const res = await api.post<AnalysisTask>(`/tasks/${id}/stop`)
  return res.data
}

export async function getTaskTracks(id: number): Promise<TrackStats[]> {
  const res = await api.get<TrackStats[]>(`/tasks/${id}/tracks`)
  return res.data
}

export async function getTrackTrajectory(id: number, trackId: number): Promise<TrajectoryPoint[]> {
  const res = await api.get<TrajectoryPoint[]>(`/tasks/${id}/tracks/${trackId}`)
  return res.data
}

// ---- 人员档案 / 工单 / 身份绑定 ----
export async function getPersons(params: {
  person_type?: string
  status?: string
  keyword?: string
} = {}): Promise<PersonProfile[]> {
  const res = await api.get<PersonProfile[]>('/persons', { params })
  return res.data
}

export async function createPerson(data: Partial<PersonProfile>): Promise<PersonProfile> {
  const res = await api.post<PersonProfile>('/persons', data)
  return res.data
}

export async function updatePerson(id: number, data: Partial<PersonProfile>): Promise<PersonProfile> {
  const res = await api.put<PersonProfile>(`/persons/${id}`, data)
  return res.data
}

export async function disablePerson(id: number): Promise<void> {
  await api.delete(`/persons/${id}`)
}

export async function getCareOrders(params: { status?: string; keyword?: string } = {}): Promise<CareOrder[]> {
  const res = await api.get<CareOrder[]>('/care-orders', { params })
  return res.data
}

export async function createCareOrder(data: Partial<CareOrder>): Promise<CareOrder> {
  const res = await api.post<CareOrder>('/care-orders', data)
  return res.data
}

export async function updateCareOrder(id: number, data: Partial<CareOrder>): Promise<CareOrder> {
  const res = await api.put<CareOrder>(`/care-orders/${id}`, data)
  return res.data
}

export async function linkVideo(orderId: number, videoId: number): Promise<CareOrder> {
  const res = await api.post<CareOrder>(`/care-orders/${orderId}/link-video`, { video_id: videoId })
  return res.data
}

export async function getIdentityStatus(orderId: number): Promise<IdentityStatus> {
  const res = await api.get<IdentityStatus>(`/care-orders/${orderId}/identity-status`)
  return res.data
}

export async function getBindings(taskId: number, status?: string): Promise<Binding[]> {
  const res = await api.get<Binding[]>(`/tasks/${taskId}/bindings`, { params: { status } })
  return res.data
}

export async function createBinding(
  taskId: number,
  data: { track_id: number; person_id: number; role: string; bound_by?: string; remark?: string },
): Promise<Binding> {
  const res = await api.post<Binding>(`/tasks/${taskId}/bindings`, data)
  return res.data
}

export async function releaseBinding(taskId: number, bindingId: number): Promise<Binding> {
  const res = await api.post<Binding>(`/tasks/${taskId}/bindings/${bindingId}/release`)
  return res.data
}

export async function rebindBinding(
  taskId: number,
  bindingId: number,
  data: { person_id?: number; role?: string; bound_by?: string; remark?: string },
): Promise<Binding> {
  const res = await api.put<Binding>(`/tasks/${taskId}/bindings/${bindingId}`, data)
  return res.data
}

export async function getTaskInteractions(
  taskId: number,
  params: Record<string, string | number> = {},
): Promise<{ total: number; items: InteractionRecord[] }> {
  const res = await api.get(`/tasks/${taskId}/interactions`, { params })
  return res.data
}

export async function getInteractionSummary(taskId: number): Promise<InteractionSummary> {
  const res = await api.get<InteractionSummary>(`/tasks/${taskId}/interactions/summary`)
  return res.data
}

export async function analyzeTaskInteractions(taskId: number): Promise<InteractionSummary> {
  const res = await api.post<InteractionSummary>(`/tasks/${taskId}/interactions/analyze`)
  return res.data
}

export async function getPoseConfig(): Promise<PoseConfig> {
  const res = await api.get<PoseConfig>('/pose/config')
  return res.data
}

export async function getTaskPose(
  taskId: number,
  params: Record<string, string | number> = {},
): Promise<{ total: number; items: PoseRecord[] }> {
  const res = await api.get(`/tasks/${taskId}/pose`, { params })
  return res.data
}

export async function getFramePose(taskId: number, frameIndex: number): Promise<PoseFramePair> {
  const res = await api.get<PoseFramePair>(`/tasks/${taskId}/frames/${frameIndex}/pose`)
  return res.data
}

export async function analyzeTaskPose(taskId: number): Promise<{ total_records: number; observed: number; low_confidence: number; missing: number; invalid: number }> {
  const res = await api.post(`/tasks/${taskId}/pose/analyze`)
  return res.data
}

export async function getTaskQuality(
  taskId: number,
  params: Record<string, string | number> = {},
): Promise<{ total: number; items: FrameQuality[] }> {
  const res = await api.get(`/tasks/${taskId}/quality`, { params })
  return res.data
}

export async function getQualitySummary(taskId: number): Promise<QualitySummary> {
  const res = await api.get<QualitySummary>(`/tasks/${taskId}/quality/summary`)
  return res.data
}

export async function analyzeTaskQuality(taskId: number): Promise<QualitySummary> {
  const res = await api.post<QualitySummary>(`/tasks/${taskId}/quality/analyze`)
  return res.data
}

export async function getActionConfig(): Promise<ActionConfig> {
  const res = await api.get<ActionConfig>('/actions/config')
  return res.data
}

export async function getTaskActions(
  taskId: number,
  params: Record<string, string | number> = {},
): Promise<{ total: number; items: ActionEvent[] }> {
  const res = await api.get(`/tasks/${taskId}/actions`, { params })
  return res.data
}

export async function getActionSummary(taskId: number): Promise<ActionSummary> {
  const res = await api.get<ActionSummary>(`/tasks/${taskId}/actions/summary`)
  return res.data
}

export async function analyzeTaskActions(taskId: number): Promise<ActionSummary> {
  const res = await api.post<ActionSummary>(`/tasks/${taskId}/actions/analyze`)
  return res.data
}

export function cameraDetectStreamUrl(index: number): string {
  return `/api/cameras/${index}/detect`
}

export async function getCameraDetectFrame(index: number): Promise<Blob | null> {
  const res = await api.get(`/cameras/${index}/detect-frame`, {
    responseType: 'blob',
    timeout: 4000,
    validateStatus: (s) => s === 200 || s === 204,
  })
  return res.status === 200 ? res.data : null
}

export async function getCameraDetectStats(index: number): Promise<CameraDetectStats> {
  const res = await api.get<CameraDetectStats>(`/cameras/${index}/detect-stats`)
  return res.data
}

export async function stopCameraDetect(index: number): Promise<void> {
  await api.post(`/cameras/${index}/detect-stop`)
}
