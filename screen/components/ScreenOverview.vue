<!-- 总览三栏贯通布局：
     左=人员统计 / 风险等级 / 最新告警（告警只在左栏）
     中=区域地图(上) + 实时监控/救援任务(下, 左右两栏)，整列上下贯通
     右=环境监测 / 语音问答，整列上下贯通 -->
<template>
  <div class="overview">
    <div class="ov-left">
      <PersonStats />
      <RiskLevelPanel />
      <AlarmList :max="8" />
    </div>

    <div class="ov-mid">
      <div class="ov-map"><SiteMapPanel /></div>
      <div class="ov-lower">
        <div class="ov-video"><LiveVideoPanel /></div>
        <div class="ov-task"><RescueTaskPanel :max="8" /></div>
      </div>
    </div>

    <div class="ov-right">
      <EnvMonitor />
      <div class="ov-voice"><VoicePanel /></div>
    </div>
  </div>
</template>

<style scoped>
/* 三栏贯通：不再有底部独立行，中列/右列从顶到底占满 */
.overview {
  flex: 1;
  min-height: 0;
  display: grid;
  gap: 10px;
  grid-template-columns: 340px minmax(0, 1fr) 320px;
  grid-template-rows: minmax(0, 1fr);
  grid-template-areas: 'left mid right';
}

/* ---------- 左栏：人员统计 / 风险 / 最新告警 ---------- */
.ov-left {
  grid-area: left;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ov-left :deep(.person-stats) { flex: 1.75 1 0; height: auto; min-height: 0; }
.ov-left :deep(.risk-panel) { flex: 1.2 1 0; min-height: 0; overflow-y: auto; }
.ov-left :deep(.alarm-list) { flex: 1.1 1 0; min-height: 0; }
/* 贯通后左栏高度增加，环形图保持适度尺寸 */
.ov-left :deep(.ps-pie) { min-height: 160px; }

/* 告警卡片在窄栏内保持单列，标题可自然换行 */
.ov-left :deep(.al-item) { line-height: 1.45; }
.ov-left :deep(.al-top .al-title) {
  min-width: 0;
  white-space: normal;
  overflow: visible;
  text-overflow: clip;
  line-height: 1.4;
}
.ov-left :deep(.al-foot) {
  flex-wrap: wrap;
  gap: 3px 8px;
  align-items: baseline;
}
.ov-left :deep(.al-sub) {
  flex: 1 1 100%;
  white-space: normal;
  overflow: visible;
  text-overflow: clip;
  line-height: 1.5;
}

/* ---------- 中栏：地图 + 下方实时监控/救援任务 ---------- */
.ov-mid {
  grid-area: mid;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ov-map { flex: 1 1 auto; min-height: 0; }
.ov-lower {
  flex: 0 0 clamp(200px, 40%, 420px);
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr);
  gap: 10px;
}
.ov-video, .ov-task { min-width: 0; min-height: 0; }

/* ---------- 右栏：环境监测 + 语音问答 ---------- */
.ov-right {
  grid-area: right;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ov-right :deep(.env-monitor) { flex: 1.35 1 0; min-height: 0; }
.ov-voice {
  flex: 1 1 0;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
.ov-voice :deep(.voice-panel) {
  flex: 1 1 auto;
  min-height: 0;
  height: auto;
  max-height: 100%;
}

/* 语音问答总览内紧凑排版（隐藏说明区，保留对话与输入） */
.ov-voice :deep(.vp-notices) { display: none; }
.ov-voice :deep(.vp-badge) { display: none; }
.ov-voice :deep(.vp-chat) { max-height: none; gap: 6px; }
.ov-voice :deep(.vp-bubble) { font-size: 13.5px; padding: 6px 9px; line-height: 1.5; }
.ov-voice :deep(.vp-inputbar) { margin-top: 6px; gap: 6px; }
.ov-voice :deep(.vp-input) { min-height: 32px; padding: 6px 8px; font-size: 14px; }
.ov-voice :deep(.vp-micbtn),
.ov-voice :deep(.vp-send) { height: 32px; padding: 0 10px; font-size: 14px; }

@media (max-width: 1500px) {
  .overview { grid-template-columns: 260px minmax(0, 1fr) 280px; }
}

/* 矮屏：压缩左栏统计卡与环形图高度，避免统计盘被裁切（1920×1080 不受影响） */
@media (max-width: 1679px) and (max-height: 950px) {
  .ov-left :deep(.stat-card) { padding: 5px 4px 6px; }
  .ov-left :deep(.stat-label) { font-size: 12.5px; }
  .ov-left :deep(.stat-value) { font-size: 22px; }
  .ov-left :deep(.ps-pie) { min-height: 120px; }
}
@media (max-width: 1679px) and (max-height: 820px) {
  .ov-left :deep(.stat-value) { font-size: 20px; }
  .ov-left :deep(.ps-pie) { min-height: 90px; }
}

/* 窄窗口：下方左右两栏空间有限，任务流水收紧标题/字号，视频 HUD 同步缩小 */
@media (max-width: 1679px) {
  .ov-task :deep(.tp-note) { display: none; }
  .ov-task :deep(.s-title) { font-size: 18px; }
  .ov-task :deep(.tf-summary) { font-size: 16px; }
  .ov-task :deep(.tf-tool) { font-size: 13px; }
  .ov-task :deep(.tf-ts) { font-size: 13px; }
  .ov-task :deep(.tf-sub) { font-size: 12.5px; }
  .ov-video :deep(.video-hud) { font-size: 13px; padding: 3px 8px; gap: 6px; }
  .ov-video :deep(.tag) { font-size: 13px; padding: 3px 8px; }
}

/* 方案 B：全屏/超宽视口（≥1680px）下仅总览页放大关键字号与板式密度 */
@media (min-width: 1680px) {
  .overview { grid-template-columns: 340px minmax(0, 1fr) 320px; }
  .overview :deep(.s-title)     { font-size: 21px; } /* 各面板标题 19→21 */
  .overview :deep(.stat-value),
  .overview :deep(.stat-num)    { font-size: 30px; } /* 关键指标数值 26→30 */
  .overview :deep(.stat-label)  { font-size: 15px; }
  .overview :deep(.ps-total)    { font-size: 17px; }
  .overview :deep(.ps-item)     { font-size: 16px; }
  .overview :deep(.ps-pri)      { font-size: 14px; }
  .overview :deep(.rp-row)      { font-size: 17px; }
  .overview :deep(.rp-sub)      { font-size: 15px; }
  .overview :deep(.al-title)    { font-size: 19px; }
  .overview :deep(.al-foot)     { font-size: 16px; }
  .overview :deep(.al-source)   { font-size: 14px; }
  /* 全屏放大任务流水主文字（summary/tool/ts/sub），技术详情保持小 */
  .overview :deep(.ov-task .tf-summary) { font-size: 22px; }
  .overview :deep(.ov-task .tf-tool)    { font-size: 15px; }
  .overview :deep(.ov-task .tf-ts)      { font-size: 16px; }
  .overview :deep(.ov-task .tf-sub)     { font-size: 15px; }
}
</style>
