<script setup>
import { onMounted } from 'vue'
import RankBoard from './RankBoard.vue'

const props = defineProps({
  api: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: '' },
  sourcePluginId: { type: String, default: '' },
})
const emit = defineEmits(['action', 'switch', 'close', 'layout'])

onMounted(() => emit('layout', { maxWidth: '88rem' }))
</script>

<template>
  <div class="dyrank-page">
    <RankBoard
      :api="props.api"
      :plugin-id="props.pluginId"
      :source-plugin-id="props.sourcePluginId"
      compact
    >
      <template #header-actions>
        <VBtn size="small" variant="tonal" prepend-icon="mdi-cog-outline" @click="emit('switch')">
          配置
        </VBtn>
        <VBtn size="small" variant="text" prepend-icon="mdi-close" @click="emit('close')">
          关闭
        </VBtn>
      </template>
    </RankBoard>
  </div>
</template>

<style scoped>
.dyrank-page {
  display: flex;
  flex-direction: column;
  gap: 0.75rem;
  padding: 1.25rem 1.5rem 1.5rem;
  overscroll-behavior: contain;
}

@media (max-width: 600px) {
  .dyrank-page {
    gap: 0.6rem;
    padding: 0.75rem 0.75rem 1rem;
  }
}
</style>
