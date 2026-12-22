<script setup>
import { computed, onMounted, ref } from 'vue'

const props = defineProps({
  api: { type: Object, default: () => ({}) },
  pluginId: { type: String, default: '' },
  sourcePluginId: { type: String, default: '' },
  compact: { type: Boolean, default: false },
})

const chartOptions = [
  { key: 'entertainment_teleplay_v2', name: '剧集榜', icon: 'mdi-television-classic' },
  { key: 'entertainment_movie_v3_cinema', name: '院线电影', icon: 'mdi-movie-open' },
  { key: 'entertainment_movie_v3_network', name: '网络电影', icon: 'mdi-filmstrip' },
  { key: 'entertainment_show_v2', name: '综艺榜', icon: 'mdi-television-play' },
]
const periodOptions = [
  { value: 2, label: '实时榜' },
  { value: 1, label: '日榜' },
  { value: 0, label: '周榜' },
]
const movieTypeOptions = [
  { value: 0, label: '全部' },
  { value: 1, label: '热映' },
  { value: 2, label: '待映' },
]

const activeTab = ref('rank')
const chartKey = ref(chartOptions[0].key)
const billboardType = ref(2)
const movieType = ref(0)
const version = ref(0)
const versions = ref([])
const versionsLoading = ref(false)
const board = ref(null)
const loading = ref(false)
const error = ref('')
const history = ref([])
const lastRun = ref(null)
const historyLoading = ref(false)
const historyError = ref('')
const running = ref(false)
const runMessage = ref('')
const runError = ref('')
const itemStatuses = ref({})
const subscribing = ref({})
const snackbar = ref({ show: false, text: '', color: 'success' })

let boardSeq = 0
let versionsSeq = 0
let historySeq = 0
let statusSeq = 0

const isCinema = computed(() => chartKey.value === 'entertainment_movie_v3_cinema')
const currentChart = computed(
  () => chartOptions.find(option => option.key === chartKey.value) || chartOptions[0],
)
const versionOptions = computed(() => [
  { title: '当前版本', value: 0 },
  ...versions.value.slice(0, 3).map(item => ({
    title: `版本 ${item.version}${item.active_time_text ? ` · ${item.active_time_text}` : ''}`,
    value: item.version,
  })),
])

function unwrap(response) {
  if (!response || response.success !== true) {
    throw new Error(response && response.message ? response.message : '请求失败')
  }
  return response.data
}

function errorText(err) {
  return err && err.message ? err.message : String(err || '请求失败')
}

function apiUrl(path) {
  return `plugin/${props.pluginId}${path}`
}

async function loadBoard(force = false) {
  if (!props.pluginId) {
    error.value = '插件 ID 缺失'
    return
  }
  const seq = ++boardSeq
  loading.value = true
  error.value = ''
  try {
    const params = {
      chart_key: chartKey.value,
      billboard_type: billboardType.value,
      version: version.value,
      count: 30,
      movie_type: isCinema.value ? movieType.value : 0,
    }
    if (force) params.force = true
    const data = unwrap(await props.api.get(apiUrl('/billboard'), { params }))
    if (seq !== boardSeq) return
    board.value = data
    void loadItemStatuses(data && Array.isArray(data.items) ? data.items : [])
  } catch (err) {
    if (seq === boardSeq) {
      error.value = errorText(err)
      board.value = null
    }
  } finally {
    if (seq === boardSeq) loading.value = false
  }
}

async function loadVersions(force = false) {
  if (!props.pluginId) return
  const seq = ++versionsSeq
  versionsLoading.value = true
  try {
    const params = { chart_key: chartKey.value, billboard_type: billboardType.value }
    if (force) params.force = true
    const data = unwrap(await props.api.get(apiUrl('/versions'), { params }))
    if (seq !== versionsSeq) return
    versions.value = data.versions || []
  } catch (err) {
    if (seq === versionsSeq) versions.value = []
  } finally {
    if (seq === versionsSeq) versionsLoading.value = false
  }
}

async function loadHistory() {
  if (!props.pluginId) return
  const seq = ++historySeq
  historyLoading.value = true
  historyError.value = ''
  try {
    const data = unwrap(await props.api.get(apiUrl('/history')))
    if (seq !== historySeq) return
    history.value = data.items || []
    lastRun.value = data.last_run || null
  } catch (err) {
    if (seq === historySeq) {
      historyError.value = errorText(err)
      history.value = []
      lastRun.value = null
    }
  } finally {
    if (seq === historySeq) historyLoading.value = false
  }
}

async function refreshCurrent() {
  if (activeTab.value === 'history') {
    await loadHistory()
    return
  }
  await Promise.all([loadVersions(true), loadBoard(true)])
}

function selectChart(key) {
  if (chartKey.value === key) return
  chartKey.value = key
  version.value = 0
  if (!isCinema.value) movieType.value = 0
  loadVersions()
  loadBoard()
}

function selectPeriod(value) {
  if (billboardType.value === value) return
  billboardType.value = value
  version.value = 0
  loadVersions()
  loadBoard()
}

function selectVersion(value) {
  if (version.value === value) return
  version.value = value
  loadBoard()
}

function selectMovieType(value) {
  if (movieType.value === value) return
  movieType.value = value
  loadBoard()
}

function switchTab(tab) {
  activeTab.value = tab
  if (tab === 'history') loadHistory()
}

async function runNow() {
  if (running.value) return
  running.value = true
  runMessage.value = ''
  runError.value = ''
  try {
    const data = unwrap(await props.api.post(apiUrl('/run'), {}))
    runMessage.value = (data && data.message) || '已提交后台执行'
  } catch (err) {
    runError.value = errorText(err)
  } finally {
    running.value = false
  }
}

function onPosterError(item) {
  item.poster = ''
}

function itemKey(item) {
  if (item && item.item_id) return String(item.item_id)
  return `${item && item.title ? item.title : ''}:${item && item.release_date ? item.release_date : ''}:${item && item.type ? item.type : ''}`
}

function itemYear(item) {
  const match = String((item && item.release_date) || '').match(/(19|20)\d{2}/)
  return match ? match[0] : ''
}

function itemMediaType(item) {
  if ((item && item.type_text === '电影') || Number(item && item.type) === 3) return '电影'
  return '电视剧'
}

function statusQuery(item) {
  const query = {
    title: item.title,
    mtype: itemMediaType(item),
  }
  const year = itemYear(item)
  if (year) query.year = year
  if (item.media_source && item.media_id) {
    query.media_source = item.media_source
    query.media_id = String(item.media_id)
  }
  return query
}

function statusState(item) {
  return itemStatuses.value[itemKey(item)] || {
    state: 'loading',
    subscribed: false,
    inLibrary: false,
  }
}

function isStatusLoading(item) {
  return statusState(item).state === 'loading'
}

function isSubscribing(item) {
  return !!subscribing.value[itemKey(item)]
}

function isSubscribed(item) {
  const state = statusState(item)
  return state.state === 'ready' && state.subscribed
}

function isInLibrary(item) {
  const state = statusState(item)
  return state.state === 'ready' && !state.subscribed && state.inLibrary
}

function isStatusSpinning(item) {
  return isSubscribing(item) || isStatusLoading(item)
}

function subscribeIcon(item) {
  if (isSubscribing(item) || isStatusLoading(item)) return 'mdi-loading'
  const state = statusState(item)
  if (state.state === 'error') return 'mdi-refresh'
  if (state.subscribed) return 'mdi-heart'
  if (state.inLibrary) return 'mdi-check-circle-outline'
  return 'mdi-heart-outline'
}

function subscribeLabel(item) {
  if (isSubscribing(item)) return '订阅中'
  const state = statusState(item)
  if (state.state === 'loading') return '查询中'
  if (state.state === 'error') return '重试'
  if (state.subscribed) return '已订阅'
  if (state.inLibrary) return '已在库'
  return '订阅'
}

function subscribeColor(item) {
  if (isSubscribing(item) || isStatusLoading(item)) return 'white'
  const state = statusState(item)
  if (state.state === 'error') return 'warning'
  if (state.subscribed) return 'error'
  if (state.inLibrary) return 'success'
  return 'white'
}

function setItemStatus(item, next) {
  itemStatuses.value = {
    ...itemStatuses.value,
    [itemKey(item)]: { ...next },
  }
}

async function loadItemStatuses(items) {
  const targets = Array.isArray(items) ? items.filter(item => item && item.title) : []
  if (!targets.length) return
  const seq = ++statusSeq
  const loadingMap = { ...itemStatuses.value }
  for (const item of targets) {
    loadingMap[itemKey(item)] = { state: 'loading', subscribed: false, inLibrary: false }
  }
  itemStatuses.value = loadingMap
  try {
    const result = await props.api.post('media/status', targets.map(statusQuery), {
      feedback: 'silent',
      timeout: 8000,
    })
    const list = Array.isArray(result)
      ? result
      : result && Array.isArray(result.data)
        ? result.data
        : null
    if (!list || list.length !== targets.length) throw new Error('订阅状态响应格式错误')
    if (seq !== statusSeq) return
    const nextMap = { ...itemStatuses.value }
    targets.forEach((item, index) => {
      const status = list[index] || {}
      nextMap[itemKey(item)] = {
        state: 'ready',
        subscribed: Boolean(status.subscribed),
        inLibrary: Boolean(status.item_id),
      }
    })
    itemStatuses.value = nextMap
  } catch (err) {
    if (seq !== statusSeq) return
    const nextMap = { ...itemStatuses.value }
    for (const item of targets) {
      nextMap[itemKey(item)] = { state: 'error', subscribed: false, inLibrary: false }
    }
    itemStatuses.value = nextMap
  }
}

async function retryItemStatus(item) {
  await loadItemStatuses([item])
}

function showToast(text, color = 'success') {
  snackbar.value = { show: true, text, color }
}

function onCardAction(item) {
  const state = statusState(item)
  if (isSubscribing(item) || state.state === 'loading') return
  if (state.state === 'error') {
    void retryItemStatus(item)
    return
  }
  if (state.subscribed || state.inLibrary) return
  void subscribeItem(item)
}

async function subscribeItem(item) {
  if (!props.pluginId) return
  const key = itemKey(item)
  if (subscribing.value[key] || isSubscribed(item) || isInLibrary(item)) return
  subscribing.value[key] = true
  try {
    const data = unwrap(
      await props.api.post(apiUrl('/subscribe'), {
        chart_key: chartKey.value,
        billboard_type: billboardType.value,
        version: version.value,
        movie_type: isCinema.value ? movieType.value : 0,
        item_id: item.item_id || '',
        rank: item.rank || 0,
      }),
    )
    const status = (data && data.status) || 'added'
    const message = (data && data.message) || ''
    if (['disabled', 'not_found', 'unmatched', 'failed'].includes(status)) {
      showToast(message || '订阅失败，请稍后重试', 'error')
      return
    }
    if (status === 'in_library') {
      setItemStatus(item, { state: 'ready', subscribed: false, inLibrary: true })
    } else {
      setItemStatus(item, { state: 'ready', subscribed: true, inLibrary: false })
    }
    showToast(
      message || (status === 'in_library' ? '媒体库已存在该片，无需订阅' : '已添加订阅'),
      status === 'in_library' ? 'info' : 'success',
    )
  } catch (err) {
    showToast(errorText(err), 'error')
  } finally {
    delete subscribing.value[key]
  }
}

function rankClass(rank) {
  return rank >= 1 && rank <= 3 ? `dyrank-rank--top${rank}` : ''
}

function typeClass(item) {
  if (!item) return ''
  if (item.type_text === '电影' || Number(item.type) === 3) return 'dyrank-type--movie'
  if (item.type_text === '电视剧' || Number(item.type) === 1) return 'dyrank-type--tv'
  return ''
}

function statusClass(text) {
  if (text === '热映') return 'dyrank-status--showing'
  if (text === '待映') return 'dyrank-status--upcoming'
  return ''
}

function tmdbLink(item) {
  if (!item || item.media_source !== 'themoviedb' || !item.media_id) return ''
  const segment = item.type === '电视剧' ? 'tv' : 'movie'
  return `https://www.themoviedb.org/${segment}/${encodeURIComponent(item.media_id)}`
}

onMounted(() => {
  loadVersions()
  loadBoard()
})
</script>

<template>
  <div class="dyrank-board" :class="{ 'dyrank-board--compact': compact }">
    <div class="dyrank-header">
      <div class="dyrank-heading-group">
        <div class="dyrank-heading">抖音影视热度榜</div>
        <div class="dyrank-subheading">
          <span>{{ currentChart.name }}</span>
          <span v-if="board && board.billboard_type_name">· {{ board.billboard_type_name }}</span>
          <span v-if="board && board.version > 0">· 历史版本 #{{ board.version }}</span>
          <span v-if="board && board.active_time_text">· 更新于 {{ board.active_time_text }}</span>
        </div>
      </div>
      <div class="dyrank-header-actions">
        <VBtn
          size="small"
          variant="tonal"
          rounded="pill"
          prepend-icon="mdi-refresh"
          :loading="loading || historyLoading"
          @click="refreshCurrent"
        >
          刷新
        </VBtn>
        <VBtn
          size="small"
          color="primary"
          variant="tonal"
          rounded="pill"
          prepend-icon="mdi-play"
          :loading="running"
          @click="runNow"
        >
          立即执行订阅
        </VBtn>
        <slot name="header-actions" />
      </div>
    </div>

    <div class="dyrank-tabs">
      <VBtn
        size="small"
        rounded="pill"
        :variant="activeTab === 'rank' ? 'flat' : 'text'"
        :color="activeTab === 'rank' ? 'primary' : undefined"
        @click="switchTab('rank')"
      >
        榜单
      </VBtn>
      <VBtn
        size="small"
        rounded="pill"
        :variant="activeTab === 'history' ? 'flat' : 'text'"
        :color="activeTab === 'history' ? 'primary' : undefined"
        @click="switchTab('history')"
      >
        订阅记录
      </VBtn>
    </div>

    <VAlert v-if="runMessage" type="success" variant="tonal" density="compact">{{ runMessage }}</VAlert>
    <VAlert v-if="runError" type="error" variant="tonal" density="compact">{{ runError }}</VAlert>

    <template v-if="activeTab === 'rank'">
      <div class="dyrank-toolbar">
        <div class="dyrank-chart-buttons">
          <VBtn
            v-for="chart in chartOptions"
            :key="chart.key"
            size="small"
            rounded="pill"
            :variant="chartKey === chart.key ? 'flat' : 'tonal'"
            :color="chartKey === chart.key ? 'primary' : undefined"
            :prepend-icon="chart.icon"
            @click="selectChart(chart.key)"
          >
            {{ chart.name }}
          </VBtn>
        </div>

        <div class="dyrank-controls">
          <div class="dyrank-field dyrank-field--period">
            <VSelect
              :model-value="billboardType"
              :items="periodOptions"
              item-title="label"
              item-value="value"
              label="榜单周期"
              density="compact"
              variant="outlined"
              hide-details
              @update:model-value="selectPeriod"
            />
          </div>
          <div class="dyrank-field dyrank-field--version">
            <VSelect
              :model-value="version"
              :items="versionOptions"
              item-title="title"
              item-value="value"
              label="版本"
              density="compact"
              variant="outlined"
              hide-details
              :loading="versionsLoading"
              @update:model-value="selectVersion"
            />
          </div>
          <div v-if="isCinema" class="dyrank-field dyrank-field--movie">
            <VSelect
              :model-value="movieType"
              :items="movieTypeOptions"
              item-title="label"
              item-value="value"
              label="院线电影筛选"
              density="compact"
              variant="outlined"
              hide-details
              @update:model-value="selectMovieType"
            />
          </div>
        </div>
      </div>

      <VAlert v-if="error" type="error" variant="tonal">{{ error }}</VAlert>
      <VProgressLinear v-if="loading" indeterminate color="primary" rounded />

      <div v-if="board && board.items && board.items.length" class="dyrank-grid">
        <div
          v-for="item in board.items"
          :key="item.item_id || `${item.rank}-${item.title}`"
          class="dyrank-card"
          :class="rankClass(item.rank)"
        >
          <img
            v-if="item.poster"
            :src="item.poster"
            :alt="item.title"
            class="dyrank-poster"
            loading="lazy"
            referrerpolicy="no-referrer"
            @error="onPosterError(item)"
          />
          <div v-else class="dyrank-poster dyrank-poster--fallback">
            <span>{{ item.title.slice(0, 1) }}</span>
          </div>

          <div class="dyrank-card-shade"></div>

          <span class="dyrank-badge dyrank-badge--rank" :class="rankClass(item.rank)">
            {{ item.rank }}
          </span>
          <span v-if="item.score_text" class="dyrank-badge dyrank-badge--score">
            <VIcon icon="mdi-fire" size="12" class="dyrank-score-icon" />
            {{ item.score_text }}
          </span>

          <div class="dyrank-card-detail">
            <div class="dyrank-card-title">{{ item.title }}</div>
            <div class="dyrank-card-meta">
              <span v-if="item.type_text" class="dyrank-type" :class="typeClass(item)">
                {{ item.type_text }}
              </span>
              <span
                v-if="item.release_status_text"
                class="dyrank-status"
                :class="statusClass(item.release_status_text)"
              >
                {{ item.release_status_text }}
              </span>
              <span v-if="item.episodes">{{ item.episodes }}集</span>
              <span v-if="item.release_date">{{ item.release_date }}</span>
            </div>
            <div v-if="item.actors && item.actors.length" class="dyrank-card-actors">
              {{ item.actors.join(' / ') }}
            </div>
            <div class="dyrank-card-actions">
              <VBtn
                size="small"
                rounded="circle"
                density="compact"
                class="dyrank-subscribe-btn"
                variant="tonal"
                :color="subscribeColor(item)"
                :title="subscribeLabel(item)"
                :aria-label="subscribeLabel(item)"
                :aria-disabled="isStatusLoading(item) || isSubscribing(item) || isSubscribed(item) || isInLibrary(item)"
                :aria-busy="isStatusSpinning(item)"
                @click.stop="onCardAction(item)"
              >
                <VIcon
                  :icon="subscribeIcon(item)"
                  size="15"
                  class="dyrank-subscribe-icon"
                  :class="{ 'dyrank-spin': isStatusSpinning(item) }"
                />
              </VBtn>
            </div>
          </div>
        </div>
      </div>
      <VAlert v-else-if="!loading && !error" type="info" variant="tonal">
        暂无榜单数据
      </VAlert>
    </template>

    <template v-else>
      <VAlert v-if="historyError" type="error" variant="tonal">{{ historyError }}</VAlert>
      <VProgressLinear v-if="historyLoading" indeterminate color="primary" rounded />

      <div v-if="lastRun" class="dyrank-panel">
        <div class="dyrank-panel-title">最近一次自动订阅</div>
        <div class="dyrank-last-run-message">{{ lastRun.message || '—' }}</div>
        <div class="dyrank-last-run-meta">
          <span v-if="lastRun.started_at">开始：{{ lastRun.started_at }}</span>
          <span v-if="lastRun.finished_at">结束：{{ lastRun.finished_at }}</span>
          <span v-if="lastRun.charts && lastRun.charts.length">
            榜单：{{ lastRun.charts.join('、') }}
          </span>
        </div>
      </div>

      <template v-if="history.length">
        <div class="dyrank-section-title">已添加订阅</div>
        <div class="dyrank-history-grid">
          <component
            :is="tmdbLink(item) ? 'a' : 'div'"
            v-for="(item, index) in history"
            :key="item.unique || `${item.title}-${index}`"
            :href="tmdbLink(item) || undefined"
            :target="tmdbLink(item) ? '_blank' : undefined"
            :rel="tmdbLink(item) ? 'noopener noreferrer' : undefined"
            class="dyrank-history-card"
            :class="{ 'dyrank-history-card--link': tmdbLink(item) }"
          >
            <div class="dyrank-history-poster">
              <img
                v-if="item.poster"
                :src="item.poster"
                :alt="item.title"
                loading="lazy"
                referrerpolicy="no-referrer"
                @error="onPosterError(item)"
              />
              <span v-else>{{ item.title.slice(0, 1) }}</span>
            </div>
            <div class="dyrank-history-main">
              <div class="dyrank-history-title">{{ item.title }}</div>
              <div class="dyrank-history-meta">
                <span class="dyrank-type" :class="typeClass(item)">{{ item.type }}</span>
                <span v-if="item.chart_name">{{ item.chart_name }} · 第{{ item.rank }}名</span>
                <span v-if="item.score_text">热度 {{ item.score_text }}</span>
                <span v-if="item.year">{{ item.year }}</span>
                <span v-if="item.season">S{{ String(item.season).padStart(2, '0') }}</span>
              </div>
              <div v-if="item.time" class="dyrank-history-time">{{ item.time }}</div>
            </div>
          </component>
        </div>
      </template>
      <VAlert v-else-if="!historyLoading && !historyError" type="info" variant="tonal">
        暂无订阅记录
      </VAlert>
    </template>
    <VSnackbar
      v-model="snackbar.show"
      :color="snackbar.color"
      :timeout="3200"
      location="bottom"
      rounded="pill"
    >
      {{ snackbar.text }}
    </VSnackbar>
  </div>
</template>

<style scoped>
.dyrank-board {
  display: flex;
  flex-direction: column;
  gap: 0.9rem;
  color: rgba(var(--v-theme-on-surface, 244, 244, 246), 0.94);
}

.dyrank-board--compact {
  padding: 0.25rem 0;
}

.dyrank-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem 1rem;
  flex-wrap: wrap;
}

.dyrank-heading-group {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0.15rem 0.65rem;
  min-width: 0;
}

.dyrank-heading {
  font-size: 1.35rem;
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.01em;
  white-space: nowrap;
}

.dyrank-subheading {
  display: flex;
  flex-wrap: wrap;
  gap: 0.2rem 0.35rem;
  margin-top: 0;
  font-size: 0.78rem;
  color: rgba(var(--v-theme-on-surface, 244, 244, 246), 0.62);
}

.dyrank-header-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  align-items: center;
  gap: 0.5rem;
  margin-left: auto;
}

.dyrank-tabs {
  display: flex;
  gap: 0.25rem;
}

.dyrank-toolbar {
  position: sticky;
  top: 0;
  z-index: 4;
  display: flex;
  flex-wrap: wrap;
  align-items: flex-start;
  gap: 0.75rem 1rem;
  padding: 0.75rem;
  border: 1px solid var(--mp-border, rgba(255, 255, 255, 0.08));
  border-radius: 16px;
  background: rgb(var(--v-theme-surface, 23, 24, 28));
  box-shadow: 0 0.35rem 1rem rgba(0, 0, 0, 0.16);
}

.dyrank-chart-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
}

.dyrank-controls {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  flex: 1 1 auto;
  min-width: 0;
}

.dyrank-field {
  flex: 0 1 auto;
  width: 10rem;
  max-width: 100%;
  min-width: 0;
}

.dyrank-field--version {
  width: 16rem;
}

.dyrank-field--movie {
  width: 11rem;
}

.dyrank-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(9rem, 1fr));
  gap: 1rem;
}

.dyrank-card {
  position: relative;
  display: block;
  aspect-ratio: 2 / 3;
  min-width: 0;
  border-radius: 20px;
  overflow: hidden;
  isolation: isolate;
  background: var(--mp-surface, #17181c);
  border: 1px solid var(--mp-border, rgba(255, 255, 255, 0.08));
  color: var(--mp-on-media, #f8fafc);
  transform: translateZ(0);
  transition: transform 0.3s, box-shadow 0.2s;
}

.dyrank-card:hover {
  transform: translate3d(0, -0.25rem, 0);
  box-shadow: 0 0.75rem 1.5rem rgba(0, 0, 0, 0.32);
}

.dyrank-poster {
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
  background: rgba(128, 128, 128, 0.14);
}

.dyrank-poster--fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  background: linear-gradient(135deg, rgba(141, 81, 249, 0.42), rgba(13, 14, 17, 0.92));
  color: rgba(248, 250, 252, 0.72);
  font-size: 2rem;
  font-weight: 700;
}

.dyrank-card-shade {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: linear-gradient(
    180deg,
    rgba(13, 14, 17, 0.22) 0%,
    rgba(13, 14, 17, 0) 22%,
    rgba(13, 14, 17, 0.06) 46%,
    rgba(13, 14, 17, 0.72) 74%,
    rgba(13, 14, 17, 0.96) 100%
  );
}

.dyrank-badge {
  position: absolute;
  top: 0.5rem;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  gap: 0.2rem;
  height: 1.375rem;
  padding: 0 0.4375rem;
  border-radius: 9999px;
  border: 1px solid rgba(248, 250, 252, 0.14);
  background: rgba(13, 14, 17, 0.72);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.22);
  color: var(--mp-on-media, #f8fafc);
  font-size: 0.6875rem;
  font-weight: 600;
  line-height: 1;
  white-space: nowrap;
}

.dyrank-badge--rank {
  left: 0.5rem;
  min-width: 1.375rem;
  justify-content: center;
}

.dyrank-badge--rank::before {
  content: '';
  flex: 0 0 auto;
  width: 0.3438rem;
  height: 0.3438rem;
  border-radius: 50%;
  background: #8c9bb0;
}

.dyrank-rank--top1 .dyrank-badge--rank::before {
  background: #ffc83d;
}

.dyrank-rank--top2 .dyrank-badge--rank::before {
  background: #c7d0dc;
}

.dyrank-rank--top3 .dyrank-badge--rank::before {
  background: #d08a52;
}

.dyrank-badge--score {
  right: 0.5rem;
}

.dyrank-score-icon {
  color: #ffb74d;
}

.dyrank-card-detail {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 1;
  display: flex;
  flex-direction: column;
  gap: 0.1875rem;
  min-width: 0;
  padding: 1.75rem 0.625rem 0.625rem;
}

.dyrank-card-title {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
  color: var(--mp-on-media, #f8fafc);
  font-size: 0.875rem;
  font-weight: 600;
  line-height: 1.3;
}

.dyrank-card-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.125rem 0.375rem;
  color: var(--mp-on-media-muted, rgba(248, 250, 252, 0.78));
  font-size: 0.6875rem;
  line-height: 1.35;
}

.dyrank-type {
  display: inline-flex;
  align-items: center;
  gap: 0.2rem;
}

.dyrank-type::before {
  content: '';
  flex: 0 0 auto;
  width: 0.3438rem;
  height: 0.3438rem;
  border-radius: 50%;
  background: #8c9bb0;
}

.dyrank-type--tv::before {
  background: #64b5f6;
}

.dyrank-type--movie::before {
  background: #81c784;
}

.dyrank-status {
  font-weight: 600;
}

.dyrank-status--showing {
  color: #ffcc80;
}

.dyrank-status--upcoming {
  color: #90caf9;
}

.dyrank-card-actors {
  overflow: hidden;
  color: rgba(248, 250, 252, 0.62);
  font-size: 0.6875rem;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dyrank-card-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 0.125rem;
}

.dyrank-subscribe-btn {
  width: 1.5rem;
  min-width: 1.5rem;
  height: 1.5rem;
  min-height: 1.5rem;
  padding: 0;
  border-radius: 50%;
}

.dyrank-subscribe-btn[aria-disabled='true'] {
  cursor: default;
}

.dyrank-subscribe-btn :deep(.v-btn__content) {
  min-width: 0;
  padding: 0;
}

.dyrank-subscribe-icon {
  flex: 0 0 auto;
}

.dyrank-spin {
  animation: dyrank-spin 0.9s linear infinite;
}

@keyframes dyrank-spin {
  to {
    transform: rotate(360deg);
  }
}

.dyrank-panel {
  padding: 0.9rem 1rem;
  border: 1px solid var(--mp-border, rgba(255, 255, 255, 0.08));
  border-radius: 16px;
  background: var(--mp-surface, #17181c);
}

.dyrank-panel-title {
  margin-bottom: 0.35rem;
  font-size: 0.95rem;
  font-weight: 600;
}

.dyrank-last-run-message {
  font-size: 0.88rem;
  margin-bottom: 0.35rem;
}

.dyrank-last-run-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0.2rem 0.75rem;
  font-size: 0.78rem;
  color: rgba(var(--v-theme-on-surface, 244, 244, 246), 0.62);
}

.dyrank-section-title {
  font-size: 0.95rem;
  font-weight: 600;
}

.dyrank-history-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(15rem, 1fr));
  gap: 0.75rem;
}

.dyrank-history-card {
  display: flex;
  align-items: stretch;
  gap: 0.75rem;
  min-width: 0;
  padding: 0.625rem;
  border: 1px solid var(--mp-border, rgba(255, 255, 255, 0.08));
  border-radius: 16px;
  background: var(--mp-surface, #17181c);
  color: inherit;
  text-decoration: none;
  transition: transform 0.3s, box-shadow 0.2s;
}

.dyrank-history-card--link:hover {
  transform: translate3d(0, -0.15rem, 0);
  box-shadow: 0 0.5rem 1.15rem rgba(0, 0, 0, 0.28);
}

.dyrank-history-poster {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 3rem;
  aspect-ratio: 2 / 3;
  border-radius: 10px;
  overflow: hidden;
  background: rgba(128, 128, 128, 0.16);
  color: rgba(var(--v-theme-on-surface, 244, 244, 246), 0.6);
  font-size: 1.1rem;
  font-weight: 700;
}

.dyrank-history-poster img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.dyrank-history-main {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  gap: 0.2rem;
  min-width: 0;
}

.dyrank-history-title {
  font-size: 0.9rem;
  font-weight: 600;
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dyrank-history-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.15rem 0.55rem;
  font-size: 0.75rem;
  color: rgba(var(--v-theme-on-surface, 244, 244, 246), 0.65);
}

.dyrank-history-time {
  margin-top: auto;
  font-size: 0.7rem;
  color: rgba(var(--v-theme-on-surface, 244, 244, 246), 0.5);
}

@media (max-width: 600px) {
  .dyrank-board {
    gap: 0.7rem;
  }

  .dyrank-heading {
    font-size: 1.15rem;
  }

  .dyrank-toolbar {
    gap: 0.5rem;
    padding: 0.5rem;
  }

  .dyrank-chart-buttons {
    flex-wrap: nowrap;
    overflow-x: auto;
    max-width: 100%;
    padding-bottom: 2px;
  }

  .dyrank-controls {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    flex-basis: 100%;
  }

  .dyrank-field,
  .dyrank-field--version,
  .dyrank-field--movie {
    width: auto;
    max-width: none;
  }

  .dyrank-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }

  .dyrank-badge {
    top: 0.375rem;
    height: 1.25rem;
    padding: 0 0.375rem;
    font-size: 0.625rem;
  }

  .dyrank-badge--rank {
    left: 0.375rem;
    min-width: 1.25rem;
  }

  .dyrank-badge--score {
    right: 0.375rem;
  }

  .dyrank-card-detail {
    padding: 1.4rem 0.4375rem 0.4375rem;
  }

  .dyrank-card-title {
    font-size: 0.8125rem;
    line-height: 1.26;
  }

  .dyrank-card-meta {
    gap: 0.1rem 0.3rem;
    font-size: 0.625rem;
  }

  .dyrank-card-actors {
    display: none;
  }

  .dyrank-card-actions {
    margin-top: 0.1rem;
  }

  .dyrank-subscribe-btn {
    width: 1.375rem;
    min-width: 1.375rem;
    height: 1.375rem;
    min-height: 1.375rem;
    padding: 0;
  }

  .dyrank-history-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 350px) {
  .dyrank-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
