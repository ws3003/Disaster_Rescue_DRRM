/* 适配层 · /api/sensor —— E7 传感器配置（阈值档位，用于环境警戒判断）
 * 原始结构（webui/api.py sensor_config）：
 * { ok, sensor_id, temperature_threshold, level2_threshold, recovery_threshold,
 *   sample_period_seconds, reader, dht11_pin }
 */
import { num } from '../api/http'

export interface SensorView {
  sensorId: string | null
  temperatureThreshold: number | null
  level2Threshold: number | null
  recoveryThreshold: number | null
  samplePeriodSeconds: number | null
  reader: string | null
  dht11Pin: number | null
}

export function adaptSensor(raw: any): SensorView {
  return {
    sensorId: raw?.sensor_id || null,
    temperatureThreshold: num(raw?.temperature_threshold),
    level2Threshold: num(raw?.level2_threshold),
    recoveryThreshold: num(raw?.recovery_threshold),
    samplePeriodSeconds: num(raw?.sample_period_seconds),
    reader: raw?.reader || null,
    dht11Pin: num(raw?.dht11_pin),
  }
}

/** E7 警戒档位：>= L2 高温 / >= 阈值 一级 / >= 恢复线 警戒 / 其余 正常 */
export type AlarmLevel = 'L2' | 'L1' | 'WARN' | 'NORMAL'

export function alarmLevel(temp: number | null, s: SensorView | null): AlarmLevel {
  if (temp === null) return 'NORMAL'
  if (s?.level2Threshold !== null && s?.level2Threshold !== undefined && temp >= (s.level2Threshold as number)) return 'L2'
  if (s?.temperatureThreshold !== null && s?.temperatureThreshold !== undefined && temp >= (s.temperatureThreshold as number)) return 'L1'
  if (s?.recoveryThreshold !== null && s?.recoveryThreshold !== undefined && temp >= (s.recoveryThreshold as number)) return 'WARN'
  return 'NORMAL'
}

export const ALARM_LEVEL_TEXT: Record<AlarmLevel, string> = {
  L2: '2级高温',
  L1: '1级高温',
  WARN: '接近阈值',
  NORMAL: '正常',
}