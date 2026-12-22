<script setup>
import { ref, watch } from 'vue'

const props = defineProps({
  initialConfig: { type: Object, default: () => ({}) },
  api: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: '' },
  sourcePluginId: { type: String, default: '' },
})
const emit = defineEmits(['save', 'close', 'switch', 'layout'])

const chartOptions = [
  { title: '剧集榜', value: 'entertainment_teleplay_v2', defaultPeriod: 1, defaultCount: 5 },
  { title: '院线电影', value: 'entertainment_movie_v3_cinema', defaultPeriod: 0, defaultCount: 3 },
  { title: '网络电影', value: 'entertainment_movie_v3_network', defaultPeriod: 0, defaultCount: 3 },
  { title: '综艺榜', value: 'entertainment_show_v2', defaultPeriod: 0, defaultCount: 2 },
]
const periodOptions = [
  { title: '实时榜', value: 2 },
  { title: '日榜', value: 1 },
  { title: '周榜', value: 0 },
]
const movieTypeOptions = [
  { title: '全部', value: 0 },
  { title: '热映', value: 1 },
  { title: '待映', value: 2 },
]
const defaultCharts = [
  'entertainment_teleplay_v2',
  'entertainment_movie_v3_cinema',
  'entertainment_movie_v3_network',
]

const enabled = ref(false)
const onlyonce = ref(false)
const cron = ref('0 9 * * *')
const chartEnabled = ref({})
const chartPeriods = ref({})
const chartCounts = ref({})
const movieType = ref(0)
const cacheTtlMinutes = ref(60)
const notify = ref(true)
const clearHistory = ref(false)

function clampLimit(value, fallback = 0) {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) return fallback
  return Math.max(0, Math.min(30, Math.trunc(numeric)))
}

function validPeriod(value) {
  const numeric = Number(value)
  return [0, 1, 2].includes(numeric) ? numeric : null
}

function loadConfig(config) {
  const source = config && typeof config === 'object' ? config : {}
  enabled.value = source.enabled === true
  onlyonce.value = source.onlyonce === true
  cron.value = typeof source.cron === 'string' && source.cron.trim() ? source.cron.trim() : '0 9 * * *'
  const rawMovieType = Number(source.movie_type)
  movieType.value = [0, 1, 2].includes(rawMovieType) ? rawMovieType : 0
  const rawCacheTtl = Number(source.cache_ttl_minutes)
  cacheTtlMinutes.value = Number.isFinite(rawCacheTtl)
    ? Math.max(0, Math.min(1440, Math.trunc(rawCacheTtl)))
    : 60
  notify.value = source.notify !== false
  clearHistory.value = source.clear_history === true

  const rawSubscriptions =
    source.chart_subscriptions &&
    typeof source.chart_subscriptions === 'object' &&
    !Array.isArray(source.chart_subscriptions)
      ? source.chart_subscriptions
      : null
  const rawLimits =
    source.chart_limits && typeof source.chart_limits === 'object' && !Array.isArray(source.chart_limits)
      ? source.chart_limits
      : null
  const legacyCharts = Array.isArray(source.subscribe_charts)
    ? source.subscribe_charts.filter(key => chartOptions.some(option => option.value === key))
    : [...defaultCharts]
  const legacyCount = clampLimit(source.count, 5) || 5
  const legacyPeriod = validPeriod(source.billboard_type) ?? 2
  const enabledMap = {}
  const periodMap = {}
  const countMap = {}

  for (const option of chartOptions) {
    let chartOn = false
    let period = option.defaultPeriod
    let count = option.defaultCount
    if (rawSubscriptions) {
      const item = rawSubscriptions[option.value]
      if (item && typeof item === 'object') {
        const storedCount = clampLimit(item.count, 0)
        const storedPeriod = validPeriod(item.billboard_type)
        if (storedCount > 0) {
          chartOn = true
          count = storedCount
          period = storedPeriod ?? option.defaultPeriod
        }
      }
    } else if (rawLimits) {
      const storedCount = clampLimit(rawLimits[option.value], 0)
      if (storedCount > 0) {
        chartOn = true
        count = storedCount
        period = legacyPeriod
      }
    } else if (legacyCharts.includes(option.value)) {
      chartOn = true
      count = legacyCount
      period = legacyPeriod
    }
    enabledMap[option.value] = chartOn
    periodMap[option.value] = period
    countMap[option.value] = count
  }
  chartEnabled.value = enabledMap
  chartPeriods.value = periodMap
  chartCounts.value = countMap
}

watch(() => props.initialConfig, loadConfig, { immediate: true })

function saveConfig() {
  const numericCacheTtl = Number(cacheTtlMinutes.value)
  const normalizedCacheTtl = Number.isFinite(numericCacheTtl)
    ? Math.max(0, Math.min(1440, Math.trunc(numericCacheTtl)))
    : 60
  cacheTtlMinutes.value = normalizedCacheTtl
  const chartSubscriptions = {}
  for (const option of chartOptions) {
    if (!chartEnabled.value[option.value]) continue
    const raw = Number(chartCounts.value[option.value])
    const normalized = Number.isFinite(raw) ? Math.max(1, Math.min(30, Math.trunc(raw))) : 5
    chartCounts.value[option.value] = normalized
    chartSubscriptions[option.value] = {
      billboard_type: validPeriod(chartPeriods.value[option.value]) ?? option.defaultPeriod,
      count: normalized,
    }
  }
  emit('save', {
    enabled: enabled.value,
    onlyonce: onlyonce.value,
    cron: (cron.value || '').trim() || '0 9 * * *',
    chart_subscriptions: chartSubscriptions,
    movie_type: Number(movieType.value),
    cache_ttl_minutes: normalizedCacheTtl,
    notify: notify.value,
    clear_history: clearHistory.value,
  })
}
</script>

<template>
  <div class="dyrank-config">
    <div class="dyrank-config-heading">抖音影视榜单配置</div>

    <div class="dyrank-config-switches">
      <VSwitch v-model="enabled" label="启用插件" hide-details />
      <VSwitch v-model="onlyonce" label="保存后立即运行一次" hide-details />
      <VSwitch v-model="notify" label="新增订阅时发送通知" hide-details />
    </div>

    <VTextField
      v-model="cron"
      label="自动订阅周期（cron）"
      hint="5 位 cron 表达式，默认 0 9 * * *（每天 09:00）"
      persistent-hint
      density="compact"
      variant="outlined"
    />

    <div class="dyrank-config-section">
      <div class="dyrank-config-section-label">各榜单订阅周期和条数</div>
      <div class="dyrank-chart-cards">
        <div
          v-for="chart in chartOptions"
          :key="chart.value"
          class="dyrank-chart-card"
          :class="{ 'dyrank-chart-card--off': !chartEnabled[chart.value] }"
        >
          <VSwitch
            v-model="chartEnabled[chart.value]"
            :label="chart.title"
            color="primary"
            hide-details
            density="compact"
          />
          <div class="dyrank-chart-card-fields">
            <VSelect
              v-model="chartPeriods[chart.value]"
              :items="periodOptions"
              item-title="title"
              item-value="value"
              label="订阅周期"
              density="compact"
              variant="outlined"
              hide-details
              :disabled="!chartEnabled[chart.value]"
            />
            <VTextField
              v-model.number="chartCounts[chart.value]"
              type="number"
              min="1"
              max="30"
              label="订阅前 N 名"
              density="compact"
              variant="outlined"
              hide-details
              :disabled="!chartEnabled[chart.value]"
            />
          </div>
        </div>
      </div>
      <div class="dyrank-config-note">
        每张榜单可单独开启，并分别选择订阅周期和前 N 名（1-30）。例如：剧集榜订阅日榜前 5，院线电影订阅周榜前 3，综艺榜订阅周榜前 2。
      </div>
    </div>

    <div class="dyrank-config-grid">
      <VSelect
        v-model="movieType"
        :items="movieTypeOptions"
        item-title="title"
        item-value="value"
        label="院线电影筛选"
        density="compact"
        variant="outlined"
        hide-details
      />
      <VTextField
        v-model.number="cacheTtlMinutes"
        type="number"
        min="0"
        max="1440"
        label="实时榜缓存（分钟）"
        density="compact"
        variant="outlined"
        hide-details
      />
    </div>
    <div class="dyrank-config-note">
      实时榜默认缓存 60 分钟；日榜固定 1 天，周榜固定 7 天；实时榜缓存设为 0 表示不缓存。院线电影筛选仅对院线电影榜生效。
    </div>

    <VSwitch v-model="clearHistory" label="保存时清理订阅历史" hide-details />

    <VAlert type="info" variant="tonal" density="compact">
      自动订阅会按各榜单分别配置的周期和前 N 名识别媒体信息并添加到 MoviePilot 订阅，已存在的订阅和媒体库中已有的内容会自动跳过。
      默认每天 09:00 执行一次，也可以点击“保存后立即运行一次”或榜单页的“立即执行订阅”。
      榜单页读取接口会按缓存时间缓存结果，点击页面“刷新”按钮可忽略缓存强制更新。
    </VAlert>

    <div class="dyrank-config-actions">
      <VBtn variant="text" @click="emit('switch')">查看榜单</VBtn>
      <VBtn variant="text" @click="emit('close')">取消</VBtn>
      <VBtn color="primary" @click="saveConfig">保存</VBtn>
    </div>
  </div>
</template>

<style scoped>
.dyrank-config {
  display: flex;
  flex-direction: column;
  gap: 1rem;
  padding: 1.5rem;
  overscroll-behavior: contain;
}

.dyrank-config-heading {
  font-size: 1.1rem;
  font-weight: 600;
  line-height: 1.4;
}

.dyrank-config-switches {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem 1.5rem;
}

.dyrank-config-section {
  display: flex;
  flex-direction: column;
  gap: 0.5rem;
}

.dyrank-config-section-label {
  font-size: 0.88rem;
  font-weight: 600;
  color: rgba(var(--v-theme-on-surface, 244, 244, 246), 0.86);
}

.dyrank-chart-cards {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.6rem;
}

.dyrank-chart-card {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
  padding: 0.35rem 0.6rem 0.6rem;
  border: 1px solid var(--mp-border, rgba(255, 255, 255, 0.08));
  border-radius: 12px;
  background: rgba(var(--v-theme-on-surface, 244, 244, 246), 0.03);
  transition: opacity 0.2s;
}

.dyrank-chart-card--off {
  opacity: 0.72;
}

.dyrank-chart-card-fields {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr);
  gap: 0.5rem;
}

.dyrank-config-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
  align-items: start;
  gap: 0.75rem;
}

.dyrank-config-note {
  font-size: 0.75rem;
  line-height: 1.5;
  color: rgba(var(--v-theme-on-surface, 244, 244, 246), 0.62);
}

.dyrank-config-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 0.5rem;
  padding-top: 0.25rem;
}

@media (max-width: 600px) {
  .dyrank-config {
    gap: 0.85rem;
    padding: 1rem;
  }

  .dyrank-chart-cards {
    grid-template-columns: 1fr;
  }
}
</style>
