<!-- 总览主屏：左=人员统计 · 中=现场视频（限宽不过度挤占）· 右=环境+风险 · 底=告警/处置/证据
     采用多栏 grid 分区，按内容分配宽度，不做机械三等分 -->
<template>
  <div class="overview">
    <div class="ov-stats"><PersonStats /><RiskLevelPanel /></div>
    <div class="ov-mid"><LiveVideoPanel /></div>
    <div class="ov-right"><EnvMonitor /></div>
    <div class="ov-alarms"><AlarmList :max="8" /></div>
    <div class="ov-tasks"><RescueTaskPanel :max="6" /></div>
    <div class="ov-evidence"><VideoEvidencePanel :max="8" /></div>
  </div>
</template>

<style scoped>
.overview {
  flex: 1;
  min-height: 0;
  display: grid;
  gap: 10px;
  grid-template-columns: 300px minmax(0, 1fr) 320px;
  grid-template-rows: minmax(0, 1fr) 246px;
  grid-template-areas:
    'stats mid envrisk'
    'alarms tasks evidence';
}
.ov-stats {
  grid-area: stats;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ov-stats :deep(.person-stats) { flex: 1.9 1 0; height: auto; min-height: 0; } /* 去掉 height:100%，避免挤掉下方风险面板 */
.ov-stats :deep(.risk-panel) { flex: 1.4 1 0; min-width: 0; min-height: 0; overflow-y: auto; } /* 内容多时可内部滚动，避免被裁剪 */
.ov-mid { grid-area: mid; min-width: 0; min-height: 0; }
.ov-right {
  grid-area: envrisk;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ov-alarms { grid-area: alarms; min-width: 0; min-height: 0; }

/* ---- 总览告警区局部排版覆盖（仅本页 .ov-alarms 生效；共享 AlarmList 与告警中心不受影响） ---- */
.ov-alarms :deep(.al-item) {
  line-height: 1.45;
}
/* 标题保持 17px，允许自然换行，不用省略号截断 */
.ov-alarms :deep(.al-top .al-title) {
  min-width: 0;
  white-space: normal;
  overflow: visible;
  text-overflow: clip;
  line-height: 1.4;
}
/* 底部信息允许换行；时间/状态/回执可同行，风险值/优先级独占下一行完整显示 */
.ov-alarms :deep(.al-foot) {
  flex-wrap: wrap;
  gap: 3px 8px;
  align-items: baseline;
}
.ov-alarms :deep(.al-sub) {
  flex: 1 1 100%;
  white-space: normal;
  overflow: visible;
  text-overflow: clip;
  line-height: 1.5;
}
.ov-tasks { grid-area: tasks; min-width: 0; min-height: 0; }
.ov-evidence { grid-area: evidence; min-width: 0; min-height: 0; }

@media (max-width: 1500px) {
  .overview {
    grid-template-columns: 260px minmax(0, 1fr) 280px;
  }
}

/* 方案 B：全屏/超宽视口（≥1680px）下仅总览页放大关键字号与板式密度，
   其它页面与普通窗口（<1680px）不受影响；不改全局 token。
   理论依据：kiosk 常态即 1920×1080 整窗（命中该查询），窄窗不命中。 */
@media (min-width: 1680px) {
  .overview { grid-template-columns: 340px minmax(0, 1fr) 320px; } /* 全屏左列加宽，摄像头仍为主区 */
  .overview :deep(.s-title)     { font-size: 21px; } /* 各面板标题 19→21 */
  .overview :deep(.stat-value),
  .overview :deep(.stat-num)    { font-size: 30px; } /* 关键指标数值 26→30 */
  .overview :deep(.stat-label)  { font-size: 15px; }
  .overview :deep(.ps-total)    { font-size: 17px; }
  .overview :deep(.ps-item)     { font-size: 16px; }
  .overview :deep(.ps-pri)      { font-size: 14px; }
  .overview :deep(.rp-row)      { font-size: 17px; }
  .overview :deep(.rp-sub)      { font-size: 15px; }
  .overview :deep(.al-title)    { font-size: 19px; } /* 告警标题 17→19 */
  .overview :deep(.al-foot)     { font-size: 16px; } /* 告警时间/风险行 15→16 */
  .overview :deep(.al-source)   { font-size: 14px; }
  /* C：全屏放大总览任务流水主文字（summary/tool/ts/sub），技术详情保持小 */
  .overview :deep(.ov-tasks .tf-summary) { font-size: 22px; }
  .overview :deep(.ov-tasks .tf-tool)    { font-size: 15px; }
  .overview :deep(.ov-tasks .tf-ts)      { font-size: 16px; }
  .overview :deep(.ov-tasks .tf-sub)     { font-size: 15px; }
}
</style>