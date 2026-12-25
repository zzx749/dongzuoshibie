/**
 * 视频播放器尺寸适配：按视频固有宽高与可用区域计算容器尺寸（保持比例、限高、居中）。
 * 横屏/竖屏视频均适配；Canvas 叠加层与容器同尺寸，保证检测框/骨架坐标对齐。
 */
export function fitVideoBox(
  box: HTMLElement | null | undefined,
  video: HTMLVideoElement | null | undefined,
  maxHeightRatio = 0.62,
): void {
  if (!box || !video || !video.videoWidth || !video.videoHeight) return
  const parent = box.parentElement
  const availW = Math.max(200, parent ? parent.clientWidth : box.clientWidth)
  const availH = Math.max(180, Math.round(window.innerHeight * maxHeightRatio))
  const scale = Math.min(availW / video.videoWidth, availH / video.videoHeight)
  const w = Math.max(160, Math.round(video.videoWidth * scale))
  const h = Math.max(120, Math.round(video.videoHeight * scale))
  box.style.width = `${w}px`
  box.style.height = `${h}px`
  box.style.marginLeft = 'auto'
  box.style.marginRight = 'auto'
}
