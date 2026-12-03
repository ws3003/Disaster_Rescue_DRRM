/* 图表配置 · 人员状态构成环形图（feidu useOwnerChart 风格移植） */
import type { ObserveView } from '../adapters/observe'

const COLORS = ['#4B91FF', '#36CBCB', '#986EFF', '#FF6B6B', '#4DCB73']

// 图例固定在图像右侧竖排；按视口宽度分别配环形半径/圆心，保证图例与圆环互不重叠、留≥6px边距
export function useStatePieOption(observe: ObserveView | null) {
  const summary = observe?.summary || []
  const hasData = summary.some((s) => s.count > 0)
  const data = summary.map((s, i) => ({
    name: s.label,
    value: s.count,
    itemStyle: { color: COLORS[i % COLORS.length] },
  }))
  return {
    tooltip: {
      trigger: 'item',
      backgroundColor: 'rgba(0, 0, 0, 0.7)',
      borderColor: 'rgba(83, 145, 253, 0.1)',
      textStyle: { color: '#fff' },
      formatter: '{b}: {c}人 ({d}%)',
    },
    legend: {
      orient: 'vertical',
      right: 6,
      top: 'center',
      itemWidth: 16,
      itemHeight: 8,
      itemGap: 8,
      textStyle: { color: '#fff', fontSize: 12.5 },
    },
    graphic: hasData
      ? []
      : [
          {
            type: 'text',
            left: '38%',
            top: '45%',
            style: { text: '暂无人员', fill: '#8b9bb4', fontSize: 13 },
          },
        ],
    series: [
      {
        type: 'pie',
        radius: ['40%', '62%'],   /* 恢复“之前”的环形外观 */
        center: ['37%', '40%'],   /* 扇形图整体上移（圆心Y 45%→40%） */
        avoidLabelOverlap: false,
        itemStyle: { borderWidth: 3, borderColor: 'rgba(0,0,0,0.2)' },
        label: { show: false },
        emphasis: { label: { show: false } },
        data,
      },
    ],
  }
}