export interface VideoSource {
  id: number
  name: string
  source_type: string
  path: string | null
  device_index: number | null
  rtsp_url: string | null
  width: number | null
  height: number | null
  fps: number | null
  duration: number | null
  file_size: number | null
  created_at: string
}

export interface CameraDevice {
  device_index: number
  available: boolean
  width: number | null
  height: number | null
  fps: number | null
}

export interface CameraTestResult {
  device_index: number
  width: number | null
  height: number | null
  fps: number | null
  image_base64: string
}

export interface AnalysisTask {
  id: number
  video_source_id: number | null
  status: string
  progress: number
  total_frames: number | null
  processed_frames: number
  error_message: string | null
  device: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface DetectorStatus {
  model_path: string
  model_exists: boolean
  loaded: boolean
  device: string | null
  gpu_name: string | null
  cuda_available: boolean
  half: boolean
  conf_threshold: number
  imgsz: number
  load_error: string | null
}

export interface Detection {
  class_id: number
  class_name: string
  confidence: number
  bbox: number[] // [x1, y1, x2, y2]
  track_id: number | null
}

export interface DetectionFrame {
  task_id: number
  frame_index: number
  timestamp: number
  person_count: number
  track_count: number
  inference_ms: number
  device: string | null
  detections: Detection[]
}

export interface TrackStats {
  track_id: number
  first_frame: number
  last_frame: number
  frame_count: number
  max_confidence: number
  first_timestamp: number | null
  last_timestamp: number | null
}

export interface TrajectoryPoint {
  frame_index: number
  timestamp: number
  confidence: number
  bbox: number[]
}

export interface PersonProfile {
  id: number
  person_code: string
  name: string
  person_type: string // CAREGIVER | ELDER
  gender: string | null
  age: number | null
  phone: string | null
  department: string | null
  status: string // ACTIVE | DISABLED
  remark: string | null
  created_at: string
  updated_at: string
}

export interface CareOrder {
  id: number
  order_code: string
  caregiver_id: number
  elder_id: number
  caregiver_name: string | null
  elder_name: string | null
  video_id: number | null
  task_id: number | null
  service_start_time: string | null
  service_end_time: string | null
  status: string
  service_description: string | null
  remark: string | null
  created_at: string
  updated_at: string
}

export interface Binding {
  id: number
  task_id: number
  track_id: number
  person_id: number
  person_name: string
  person_code: string
  role: string
  binding_status: string
  bound_at: string
  released_at: string | null
  bound_by: string | null
  remark: string | null
}

export interface IdentityStatus {
  care_order_id: number
  task_id: number | null
  video_id: number | null
  caregiver: Binding | null
  elder: Binding | null
  unbound_tracks: number[]
  caregiver_consistent: boolean
  elder_consistent: boolean
  consistent: boolean
}

export interface InteractionRecord {
  task_id: number
  care_order_id: number | null
  frame_index: number
  timestamp: number
  caregiver_track_id: number | null
  elder_track_id: number | null
  caregiver_person_id: number | null
  elder_person_id: number | null
  state: string
  raw_state: string | null
  distance_center: number | null
  distance_normalized: number | null
  distance_bbox: number | null
  iou: number | null
  relative_direction: string | null
  confidence: number
  is_observed: boolean
  quality_status: string
  reason: string | null
  algorithm_version: string | null
}

export interface StateStat {
  state: string
  frames: number
  duration: number
}

export interface InteractionSummary {
  task_id: number
  care_order_id: number | null
  total_frames: number
  valid_observed_frames: number
  analyzable_frames: number
  state_change_count: number
  states: StateStat[]
  reason_counts: Record<string, number>
  message: string | null
}

export interface PoseRecord {
  task_id: number
  care_order_id: number | null
  track_id: number
  person_id: number | null
  role: string | null
  frame_index: number
  timestamp: number
  bbox: number[] | null
  keypoints: number[][] | null // 17×3 [x, y, conf]
  keypoint_valid_mask: number[] | null // 17×3 0/1
  quality_status: string
  reason: string | null
  coordinate_space: string | null
  model_version: string | null
}

export interface PoseFramePair {
  frame_index: number
  timestamp: number
  caregiver: PoseRecord | null
  elder: PoseRecord | null
}

export interface PoseConfig {
  model_name: string
  model_exists: boolean
  loaded: boolean
  device: string | null
  gpu_name: string | null
  half: boolean
  crop_expand: number
  min_box: number
  match_iou: number
  keypoint_conf_thresh: number
  load_error: string | null
}

export interface FrameQuality {
  task_id: number
  frame_index: number
  timestamp: number
  quality_score: number
  is_trusted: boolean
  reasons: string[]
  blur_score: number
  mean_brightness: number
  overexposed_ratio: number
  occlusion_ratio: number
  interpolated: boolean
  interpolated_keypoints: Record<string, number[][]> | null
  algorithm_version: string | null
}

export interface QualitySummary {
  task_id: number
  total_frames: number
  trusted_frames: number
  untrusted_frames: number
  interpolated_frames: number
  avg_quality_score: number
  reason_counts: Record<string, number>
  message: string | null
}

export interface ActionConfig {
  available: boolean
  prototype: boolean
  classes: string[]
  labels: Record<string, string>
  model_version: string | null
  dataset_version: string | null
  arch: string | null
  conf_threshold: number
  window_sec: number
  step_sec: number
  frames: number
  trigger_states: string[]
  message: string | null
}

export interface ActionEvent {
  id: number
  task_id: number
  care_order_id: number | null
  actor_track_id: number | null
  actor_person_id: number | null
  actor_role: string | null
  target_track_id: number | null
  target_person_id: number | null
  target_role: string | null
  action_class: string
  confidence: number
  start_frame: number
  end_frame: number
  start_time: number
  end_time: number
  trigger_state: string | null
  model_version: string | null
  dataset_version: string | null
}

export interface ActionClassStat {
  action_class: string
  count: number
  duration: number
}

export interface ActionSummary {
  task_id: number
  total_events: number
  classes: ActionClassStat[]
  message: string | null
}

export interface CameraDetectStats {
  device_index: number
  running: boolean
  frames: number
  persons: number
  last_person_count: number
  current_tracks: number
  total_tracks: number
  track_ids: number[]
  last_inference_ms: number
  avg_inference_ms: number
  fps: number
  device: string | null
  error: string | null
}
