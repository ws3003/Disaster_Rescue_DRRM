/* 图表配置 · 温度/湿度趋势折线（feidu useAlarmChart 风格移植 + E7 阈值参考线） */
import type { ReadingsView } from '../adapters/readings'
import type { SensorView } from '../adapters/sensor'

export function useTempTrendOption(readings: ReadingsView | null, sensorCfg: SensorView | null) {
  const series = readings?.series || []
  const xs = series.map((p) => (p.ts ? String(p.ts).slice(11, 19) : ''))
  const temps = series.map((p) => p.temperature)
  const hums = series.map((p) => p.humidity)

  // E7 阈值参考线（/api/sensor 的档位线）
  const markLines: any[] = []
  const l1 = sensorCfg?.temperatureThreshold
  const l2 = sensorCfg?.level2Threshold
  if (l2 !== null && l2 !== undefined) markLines.push({ yAxis: l2, name: '2级', lineStyle: { color: '#e53935', type: 'dashed' }, label: { formatter: 'L2 {c}℃', fontSize: 11.5 } })
  if (l1 !== null && l1 !== undefined) markLines.push({ yAxis: l1, name: '1级', lineStyle: { color: '#ffb74d', type: 'dashed' }, label: { formatter: 'L1 {c}℃', fontSize: 11.5 } })

  // B：温度轴范围覆盖实时数据与 L1/L2 阈值线，保证一级预警线始终在可视区内
  //   （阈值来自 /api/sensor 配置，不在此硬编码；仅影响坐标轴展示，不改告警判断）
  const tempVals = temps.filter((v): v is number => typeof v === 'number')
  const baseMin = tempVals.length ? Math.min(...tempVals) : 0
  const baseMax = tempVals.length ? Math.max(...tempVals) : (l1 ?? 40)
  const lows = [baseMin, l1, l2].filter((v): v is number => typeof v === 'number')
  const highs = [baseMax, l1, l2].filter((v): v is number => typeof v === 'number')
  const low = Math.min(...lows)
  const high = Math.max(...highs)
  const pad = Math.max(2, (high - low) * 0.08)
  const tempAxisMin = Math.max(0, Math.floor(low - pad))
  const tempAxisMax = Math.ceil(high + pad)

  return {
    tooltip: {
      trigger: 'axis',
      backgroundColor: 'rgba(0,0,0,0.7)',
      textStyle: { color: '#fff' },
      formatter: (ps: any[]) => {
        if (!ps.length) return ''
        const head = xs[ps[0].dataIndex]
        return ps
          .map((p) => `${p.marker}${p.seriesName}: ${p.value === null ? '-' : p.value}`)
          .join('<br/>') + (head ? `<br/><span style="color:#8b9bb4">${head}</span>` : '')
      },
    },
    legend: {
      data: [
        { name: '温度', textStyle: { color: '#00ffcc' } },
        { name: '湿度', textStyle: { color: '#986EFF' } },
      ], /* 图例文字与折线同色 */
      textStyle: { fontSize: 12.5 },
      right: 6,
      top: 0,
    },
    grid: { left: 4, right: 14, top: 28, bottom: 6, containLabel: true },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: xs,
      axisLine: { lineStyle: { color: '#8b9bb4' } },
      axisTick: { show: false },
      axisLabel: { color: '#8b9bb4', fontSize: 11.5, interval: Math.max(0, Math.floor(xs.length / 8) - 1) },
    },
    yAxis: [
      {
        // 温度轴：范围已含 L1/L2 阈值，越低温也得能看到预警线
        type: 'value',
        name: '℃',
        nameTextStyle: { color: '#4c81dd', fontSize: 12 },
        min: tempAxisMin,
        max: tempAxisMax,
        splitLine: { lineStyle: { type: 'dashed', color: 'rgba(139,155,180,0.25)' } },
        axisLabel: { color: '#8b9bb4', fontSize: 11.5 },
      },
      {
        // 湿度轴：独立量程，不随温度阈值范围变化；去掉轴名文字，避免与图例“湿度”重复
        type: 'value',
        splitLine: { show: false },
        axisLabel: { color: '#8b9bb4', fontSize: 11.5 },
      },
    ],
    series: [
      {
        name: '温度',
        type: 'line',
        smooth: true,
        showSymbol: false,
        data: temps,
        lineStyle: { width: 2, color: '#00ffcc' },
        itemStyle: { color: '#00ffcc' },
        areaStyle: {
          color: {
            type: 'linear', x: 0, y: 0, x2: 0, y2: 1,
            colorStops: [
              { offset: 0, color: 'rgba(0,255,204,0.25)' },
              { offset: 1, color: 'rgba(41,121,255,0.02)' },
            ],
          },
        },
        markLine: markLines.length ? { silent: true, symbol: 'none', data: markLines } : undefined,
      },
      {
        name: '湿度',
        type: 'line',
        smooth: true,
        showSymbol: false,
        data: hums,
        yAxisIndex: 1,
        lineStyle: { width: 2, color: '#986EFF' },
        itemStyle: { color: '#986EFF' },
      },
    ],
  }
}