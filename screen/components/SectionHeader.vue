<template>
  <div class="title-bar">
    <span class="title-bar__accent"></span>
    <span class="s-title">{{ title }}</span>
    <slot />
  </div>
</template>

<script setup lang="ts">
defineProps<{ title: string }>()
</script>