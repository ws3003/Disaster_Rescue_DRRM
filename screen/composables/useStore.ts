/* 数据适配层 —— 集中 Store：所有真实接口的轮询单例都从这里取。
 * 轮询间隔对齐现有 DataV 大屏(screen.js)的负载画像，不给后端加压。
 * echoes 先于 alerts 创建，避免 alerts 首次轮询时引用未初始化状态。
 */
import { usePoll, type PollState } from './api/usePoll'
import { adaptObserve, type ObserveView } from './adapters/observe'
import { adaptSystem, type SystemView } from './adapters/system'
import { adaptReadings, type ReadingsView } from './adapters/readings'
import { adaptSensor, type SensorView } from './adapters/sensor'
import { adaptAlerts, adaptEchoes, type AlertItem, type EchoMap } from './adapters/alerts'
import { adaptMedia, type MediaItem } from './adapters/media'
import { adaptDisposition, type DispositionItem } from './adapters/disposition'
import { adaptHistory, type TaskFlowRow } from './adapters/history'
import { adaptAuto, type AutoAnalysis } from './adapters/auto'

export interface Store {
  observe: PollState<ObserveView>
  system: PollState<SystemView>
  readings: PollState<ReadingsView>
  sensor: PollState<SensorView>
  alerts: PollState<AlertItem[]>
  echoes: PollState<EchoMap>
  media: PollState<MediaItem[]>
  disposition: PollState<DispositionItem[]>
  history: PollState<TaskFlowRow[]>
  autoAnalysis: PollState<AutoAnalysis[]>
}

const echoes = usePoll<EchoMap>('alert-echoes', '/api/alert-echoes', 10000, adaptEchoes)

const store: Store = {
  observe: usePoll<ObserveView>('observe', '/api/observe', 1000, adaptObserve),
  system: usePoll<SystemView>('system', '/api/system', 10000, adaptSystem),
  readings: usePoll<ReadingsView>('readings-1h', '/api/readings?window=1h', 5000, adaptReadings),
  sensor: usePoll<SensorView>('sensor', '/api/sensor', 30000, adaptSensor),
  alerts: usePoll<AlertItem[]>('alerts', '/api/alerts?page_size=30', 3000, (raw: any) =>
    adaptAlerts(raw, echoes.data.value || {}),
  ),
  media: usePoll<MediaItem[]>('media', '/api/media?page_size=24', 15000, adaptMedia),
  disposition: usePoll<DispositionItem[]>('disposition', '/api/disposition?limit=20', 10000, adaptDisposition),
  history: usePoll<TaskFlowRow[]>('history', '/api/history?hours=24&logs=60', 10000, adaptHistory),
  // 自动分析（VLM→LLM→契约 留痕）：15s 轮询，与 AI 决策页 ai.js 一致；tool 前缀过滤只取 auto_analysis
  autoAnalysis: usePoll<AutoAnalysis[]>(
    'auto-analysis',
    '/api/history?hours=24&logs=60&tool=auto_analysis',
    15000,
    adaptAuto,
  ),
}

export function useStore(): Store {
  return store
}