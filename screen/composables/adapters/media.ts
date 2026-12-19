/* 适配层 · /api/media —— E8 视频/图片证据列表（取证档案）
 * 原始结构（webui/api.py media_list）：
 * { ok, items:[{media_id,source,ref_id,media_type,status,upload_status,
 *               capture_result,captured_at,created_at,uploaded_at,retry_count,last_error}], meta }
 * 播放地址：/api/media/{media_id}/file（同源 + 会话 cookie，<img>/<video> 可直接加载）
 */
export interface MediaItem {
  key: string
  source: string
  mediaType: string
  status: string
  uploadStatus: string
  capturedAt: string
  created: string
  fileUrl: string
}

export function adaptMedia(raw: any): MediaItem[] {
  const items = Array.isArray(raw?.items) ? raw.items : []
  return items.map((m: any) => ({
    key: m.media_id,
    source: m.source || '',
    mediaType: m.media_type || '',
    status: m.status || '',
    uploadStatus: m.upload_status || '',
    capturedAt: m.captured_at || '',
    created: m.created_at || '',
    fileUrl: `/api/media/${m.media_id}/file`,
  }))
}