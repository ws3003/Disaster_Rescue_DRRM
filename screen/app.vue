<!--
  大屏主壳：顶部状态栏 + 主内容区 + 底部导航（feidu 倾斜导航视觉）。
  tab 切换保留 feidu 的 click 切换机制；总览为主屏，复杂信息用页签展开。
-->
<template>
  <div class="app-screen" :style="bgStyle">
    <div class="app-inner">
      <TopStatusBar />
      <main class="app-main">
        <ScreenOverview v-if="tab === 'overview'" />
        <AlertsCenter v-else-if="tab === 'alerts'" />
        <EvidenceCenter v-else-if="tab === 'evidence'" />
        <TaskCenter v-else-if="tab === 'tasks'" />
        <SmartCenter v-else-if="tab === 'smart'" />
      </main>
      <BottomNav v-model="tab" />
    </div>
  </div>
</template>

<script setup lang="ts">
import bg from '~/assets/imgs/bg.jpg'
import type { MainTab } from '../composables/tabs'

const tab = ref<MainTab>('overview')

const bgStyle = computed(() => ({
  backgroundImage: `linear-gradient(rgba(4, 8, 18, 0.55), rgba(5, 10, 24, 0.62)), url(${bg})`,
}))
</script>

<style scoped>
.app-main {
  flex: 1;
  min-height: 0;
  padding: 6px 14px 2px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
</style>