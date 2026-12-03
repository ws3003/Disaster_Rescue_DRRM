<template>
  <div class="center-page">
    <div class="cp-alerts"><AlarmList /></div>
    <div class="panel cp-note">
      <SectionHeader title="告警说明" />
      <ul class="cp-list">
        <li>人员告警（source=person）：来自视觉检测的高危状态（跌倒 / 躺卧 / 挥手求助），附风险分与优先级。</li>
        <li>环境告警（source=sensor）：来自 E7 温度传感器 DS18B20 的高温越线告警，附温度 / 阈值。</li>
        <li>钉钉✓：高危告警已送达群消息（回执来自 /api/alert-echoes）。</li>
        <li>严重告警（风险≥0.6 或 HIGH）红色置顶；本页为只读查询，处置动作在「任务流水」页留痕。</li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.center-page {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 2fr 1fr; /* 告警列表 / 告警说明 ≈ 2:1 */
  gap: 10px;
  overflow: hidden;
}
.cp-alerts {
  height: 100%;
  min-height: 0;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.cp-note {
  height: 100%;
  min-height: 0;
  min-width: 0;
  overflow-y: auto;
}
.cp-list {
  margin: 0;
  padding-left: 18px;
  color: var(--text-body);
  font-size: var(--fs-body);
  line-height: 1.7;
}

/* ---- 告警中心页专用：覆盖共享 AlarmList 的内部排版 ---- */
/* 说明：仅在本页祖先 .cp-alerts 下生效，总览页与共享组件本身不受影响 */
.cp-alerts :deep(.al-content) {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(480px, 1fr)); /* 桌面两列，更宽视口可响应式加列，但不低于 480px 保证文字不被挤压 */
  gap: 10px;
  align-content: start;
}
.cp-alerts :deep(.al-empty) { grid-column: 1 / -1; }
.cp-alerts :deep(.al-item) {
  min-width: 0;
  line-height: 1.45;
}
/* 告警对象：自然换行，禁止强制单行裁字 */
.cp-alerts :deep(.al-top .al-title) {
  font-size: 18px;
  white-space: normal;
  overflow: visible;
  text-overflow: clip;
}
/* 底部信息行：时间/风险值/状态/回执按需换行 */
.cp-alerts :deep(.al-foot) {
  flex-wrap: wrap;
  gap: 4px 12px;
  align-items: baseline;
}
/* 风险值/温度阈值说明：完整显示，不裁切 */
.cp-alerts :deep(.al-sub) {
  flex: 1 1 auto;
  white-space: normal;
  overflow: visible;
  text-overflow: clip;
  line-height: 1.55;
}
/* 风险等级徽章 14px→15px 更醒目 */
.cp-alerts :deep(.al-item .sev-chip) {
  font-size: 15px;
  padding: 3px 12px;
}
/* 来源短标签 13px→14px */
.cp-alerts :deep(.al-source) { font-size: 14px; }
</style>