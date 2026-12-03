<!-- 「智能分析」页签：左侧 AI 分析（自动分析历史卡片），右侧语音问答（文本，独立）。
     AI 分析区只读消费 /api/history?tool=auto_analysis（自动 VLM→LLM→契约 留痕）；
     语音问答走 /api/assistant（文本模式，不触发画面分析）。两者相互独立。 -->
<template>
  <div class="smart-center">
    <div class="sc-ai">
      <AutoAnalysisPanel />
    </div>
    <div class="smart-right">
      <VoicePanel />
    </div>
  </div>
</template>

<script setup lang="ts">
import AutoAnalysisPanel from '../smart/AutoAnalysisPanel.vue'
import VoicePanel from '../voice/VoicePanel.vue'
</script>

<style scoped>
.smart-center {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 7fr 2fr; /* AI 分析 ≈78% / 语音问答 ≈22% */
  gap: 14px;
}
.sc-ai {
  min-width: 0;
  min-height: 0;
}
.smart-right {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  justify-content: flex-start; /* 顶部对齐，消除语音面板垂直悬浮的上下留白 */
}
</style>