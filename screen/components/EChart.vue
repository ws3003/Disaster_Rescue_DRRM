<!-- 通用 ECharts 容器：接管 init/resize/dispose（对齐 feidu 的 watch+echarts 模式） -->
<script setup lang="ts">
import * as echarts from 'echarts'

const props = defineProps<{ option: any; height?: string }>()
const el = ref<HTMLElement>()
let chart: echarts.ECharts | null = null

function init() {
  if (el.value && !chart) {
    chart = echarts.init(el.value)
    if (props.option) chart.setOption(props.option)
  }
}
function onResize() {
  chart?.resize()
}

onMounted(() => {
  init()
  window.addEventListener('resize', onResize)
})
watch(el, init)
watch(
  () => props.option,
  (o) => {
    if (chart && o) chart.setOption(o, { notMerge: true })
  },
  { deep: true },
)
onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  chart?.dispose()
  chart = null
})
</script>

<template>
  <div ref="el" class="echart-box" :style="{ height: height || '100%' }"></div>
</template>

<style scoped>
.echart-box {
  width: 100%;
}
</style>