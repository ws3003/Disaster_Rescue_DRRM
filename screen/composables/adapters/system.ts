/* 适配层 · /api/system —— 系统健康聚合（顶部状态栏/环境当前值）
 * 原始结构（webui/api.py system_overview）：
 * { ok, pid, uptime_s, framebus:{...}, pipeline:{seq,frame_count,ok_frames,
 *   fallback_frames,fps,last_error,source,source_online}, db:{...},
 *   sensor:{latest_reading:{temperature,humidity,device_captured_at}, sensors:{...}},
 *   cloud:{enabled,configured_enabled,reachable,cloud_endpoint,fallback_enabled,...},
 *   agent:{last_log_ts,last_log_tool}, version, source }
 */
import { num } from '../api/http'

export interface SystemView {
  version?: string
  source: string | null
  sourceOnline: boolean
  fps: number
  seq: number
  okFrames: number
  lastError: string | null
  uptimeS: number | null
  hasFrame: boolean
  cloudEnabled: boolean
  cloudConfigured: boolean
  cloudReachable: boolean
  cloudFallback: boolean
  temp: number | null
  humidity: number | null
  tempAt: string | null
  ds18b20Status: string | null
  lastLogTs: string | null
  pid: number | null
  fallbackFrames: number | null
  cloudEndpoint: string | null
  cloudLogs: number | null
  cloudSuccess: number | null
  cloudFallback: number | null
  cloudLastTs: string | null
  cloudLastTool: string | null
  dht11Status: string | null
  agentTool: string | null
}

export function adaptSystem(raw: any): SystemView {
  const pipe = raw?.pipeline || {}
  const framebus = raw?.framebus || {}
  const cloud = raw?.cloud || {}
  const sensor = raw?.sensor || {}
  const lr = sensor.latest_reading || {}
  const sensors = sensor.sensors || {}
  return {
    version: raw?.version,
    source: raw?.source ?? pipe.source ?? null,
    sourceOnline: !!pipe.source_online,
    fps: num(pipe.fps) ?? 0,
    seq: Number(pipe.seq || 0),
    okFrames: Number(pipe.ok_frames || 0),
    lastError: pipe.last_error || null,
    uptimeS: num(raw?.uptime_s),
    hasFrame: !!framebus.has_frame,
    cloudEnabled: !!cloud.enabled,
    cloudConfigured: !!cloud.configured_enabled,
    cloudReachable: !!cloud.reachable,
    cloudFallback: !!cloud.fallback_enabled,
    temp: num(lr.temperature),
    humidity: num(lr.humidity),
    tempAt: lr.device_captured_at || null,
    ds18b20Status: sensors['ds18b20-01']?.status || null,
    lastLogTs: raw?.agent?.last_log_ts || null,
    pid: num(raw?.pid),
    fallbackFrames: num(pipe.fallback_frames),
    cloudEndpoint: cloud.cloud_endpoint || null,
    cloudLogs: num(cloud.logs),
    cloudSuccess: num(cloud.success),
    cloudFallback: num(cloud.fallback),
    cloudLastTs: cloud.last?.ts || null,
    cloudLastTool: cloud.last?.tool_name || null,
    dht11Status: sensors['dht11-01']?.status || null,
    agentTool: raw?.agent?.last_log_tool || null,
  }
}