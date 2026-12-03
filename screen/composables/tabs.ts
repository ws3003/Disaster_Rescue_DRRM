/* 大屏页签定义（app.vue / BottomNav 共用） */
export type MainTab = 'overview' | 'alerts' | 'evidence' | 'tasks' | 'smart'

export const TABS: { key: MainTab; label: string }[] = [
  { key: 'overview', label: '总览' },
  { key: 'alerts', label: '告警中心' },
  { key: 'evidence', label: '取证档案' },
  { key: 'tasks', label: '任务流水' },
  { key: 'smart', label: '智能分析' },
]