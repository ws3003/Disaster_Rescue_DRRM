<!-- 底部导航（feidu 倾斜按钮视觉）：总览 / 告警中心 / 取证档案 / 任务流水 -->
<template>
  <nav class="bottom-nav">
    <div class="bt-box">
      <div
        v-for="(t, i) in TABS"
        :key="t.key"
        class="nav-button"
        :class="[`nav-${i}`, tab === t.key ? 'active' : '']"
        @click="tab = t.key"
      >
        <span class="nav-text">{{ t.label }}</span>
      </div>
    </div>
  </nav>
</template>

<script setup lang="ts">
import { TABS, type MainTab } from '../composables/tabs'

const tab = defineModel<MainTab>({ required: true })
</script>

<style scoped>
.bottom-nav {
  display: flex;
  justify-content: center;
  align-items: center;
  padding: 10px 0 12px;
}
.bt-box {
  width: 700px;
  display: flex;
  align-items: center;
  justify-content: space-around;
}
.nav-button {
  border: 3px solid #4352b5;
  cursor: pointer;
  background-color: rgba(23, 24, 26, 0.5);
  padding: 0.3rem 0.5rem;
}
/* 由中间向两侧递减的倾斜，保留 feidu 的斜切风格 */
.nav-0 { transform: skewX(24deg); }
.nav-1 { transform: skewX(12deg); }
.nav-2 { transform: skewX(-12deg); }
.nav-3 { transform: skewX(-24deg); }
.nav-text {
  display: inline-block;
  transform: inherit;
  font-size: 16px;
  font-weight: 600;
  letter-spacing: 1px;
}
.nav-0 .nav-text { transform: skewX(-24deg); }
.nav-1 .nav-text { transform: skewX(-12deg); }
.nav-2 .nav-text { transform: skewX(12deg); }
.nav-3 .nav-text { transform: skewX(24deg); }
.nav-button.active {
  color: #41dca6;
  background-color: rgba(21, 19, 18, 0.7);
  border-color: #41dca6;
}
</style>