<script setup>
import RankBoard from './RankBoard.vue'

const props = defineProps({
  api: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: '' },
  sourcePluginId: { type: String, default: '' },
  navKey: { type: String, default: 'main' },
})
</script>

<template>
  <div class="dyrank-app-page">
    <RankBoard
      :api="props.api"
      :plugin-id="props.pluginId"
      :source-plugin-id="props.sourcePluginId"
    />
  </div>
</template>

<style scoped>
.dyrank-app-page {
  padding: 1rem 1.25rem 2rem;
  max-width: 100rem;
  margin: 0 auto;
}

@media (max-width: 600px) {
  .dyrank-app-page {
    padding: 0.5rem 0.5rem 1.5rem;
  }
}
</style>
