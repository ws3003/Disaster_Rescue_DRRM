<template>
  <div class="center-full"><VideoEvidencePanel /></div>
</template>

<style scoped>
.center-full {
  flex: 1;
  min-height: 0;
  min-width: 0;
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

/* ---- 取证档案页专用：覆盖共享 VideoEvidencePanel 的网格/图片尺寸 ---- */
/* 说明：仅在本页祖先 .center-full 下生效，总览页与共享组件本身不受影响 */
/* 桌面大屏每行最多 3 张、卡片均分可用区域；窄屏响应式减少列数 */
.center-full :deep(.ev-grid) {
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  align-content: start;
}
.center-full :deep(.ev-card) { padding: 8px; }
/* 照片预览区明显放大：16:9 统一比例，object-fit:cover 合理裁切 */
.center-full :deep(.ev-media) {
  height: auto;
  aspect-ratio: 16 / 9;
  min-height: 0;
}
/* 元信息保留在图片下方独立区块，可辨认、可折行，不与图片重叠 */
.center-full :deep(.ev-meta) {
  font-size: 15px;
  margin-top: 8px;
  row-gap: 4px;
  column-gap: 8px;
  line-height: 1.4;
}

@media (max-width: 900px) {
  .center-full :deep(.ev-grid) { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 560px) {
  .center-full :deep(.ev-grid) { grid-template-columns: 1fr; }
}
</style>