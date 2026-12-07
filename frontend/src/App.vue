<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { getHealth, reindex, describeError } from './api'
import { modeLabel, modeNote } from './lib/modes'
import { formatCount } from './lib/format'
import SuggestView from './views/SuggestView.vue'
import BrowseView from './views/BrowseView.vue'

// App shell: tab switch, the active AI mode (from /api/health), and the
// ingestion gate that decides whether input may be used at all.

const INGESTION_POLL_MS = 4000

const tab = ref('forslag')

// Views mount lazily on first visit and then stay alive, so switching tabs does
// not throw away search results or suggestions.
const mountedViews = reactive(new Set(['forslag']))
watch(tab, (value) => mountedViews.add(value))

const health = ref(null)
const healthError = ref('')
const reindexing = ref(false)
const reindexError = ref('')

const provider = computed(() => {
  const value = health.value?.llm_provider
  return typeof value === 'string' && value ? value.toLowerCase() : 'unknown'
})
const activeModeLabel = computed(() => modeLabel(provider.value))
const activeModeNote = computed(() => modeNote(provider.value))

const ingestion = computed(() => health.value?.ingestion ?? 'unknown')
const isIngesting = computed(() => ingestion.value === 'pending' || ingestion.value === 'running')
const ingestionFailed = computed(() => ingestion.value === 'failed')
const emneCount = computed(() => formatCount(health.value?.counts?.emner))
const udgaaetCount = computed(() => formatCount(health.value?.counts?.udgaar))

// The plan cannot be queried while ingestion is in flight.
const inputDisabled = computed(() => isIngesting.value)

let pollTimer = null

function stopPolling() {
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

async function loadHealth() {
  try {
    health.value = await getHealth()
    healthError.value = ''
  } catch (err) {
    health.value = null
    healthError.value = describeError(err, 'Tilstanden kunne ikke hentes.')
  }

  // Keep polling only while ingestion is running: first startup takes minutes.
  stopPolling()
  if (isIngesting.value) pollTimer = setTimeout(loadHealth, INGESTION_POLL_MS)
}

async function triggerReindex() {
  if (reindexing.value) return
  reindexing.value = true
  reindexError.value = ''
  try {
    await reindex()
    await loadHealth()
  } catch (err) {
    reindexError.value = describeError(err, 'Emneplanen kunne ikke genindlæses.')
  } finally {
    reindexing.value = false
  }
}

onMounted(loadHealth)
onBeforeUnmount(stopPolling)
</script>

<template>
  <div class="wrap">
    <header class="topbar">
      <div class="brand">
        <strong>KLE-opslag</strong>
        <span class="tag">Prototype</span>
        <span class="sub">Kommunernes fælles journalplan</span>
      </div>
      <nav class="tabs" role="tablist" aria-label="Visninger">
        <button
          id="tab-forslag"
          class="tab"
          :class="{ 'is-active': tab === 'forslag' }"
          type="button"
          role="tab"
          :aria-selected="tab === 'forslag'"
          aria-controls="view-forslag"
          @click="tab = 'forslag'"
        >
          Forslag
        </button>
        <button
          id="tab-gennemse"
          class="tab"
          :class="{ 'is-active': tab === 'gennemse' }"
          type="button"
          role="tab"
          :aria-selected="tab === 'gennemse'"
          aria-controls="view-gennemse"
          @click="tab = 'gennemse'"
        >
          Gennemse
        </button>
      </nav>
    </header>

    <div class="mode-strip" role="status">
      <span class="label">Aktiv AI-tilstand</span>
      <span class="badge">{{ activeModeLabel }}</span>
      <span v-if="emneCount" class="badge badge-soft">Emneplan: {{ emneCount }} emner</span>
      <span v-if="udgaaetCount" class="badge badge-soft">{{ udgaaetCount }} udgåede</span>
      <span class="note">{{ activeModeNote }}</span>
    </div>

    <p v-if="isIngesting" class="notice">
      Emneplanen indlæses — første opstart kan tage flere minutter.
    </p>

    <div v-else-if="ingestionFailed" class="notice notice-error">
      <p>Emneplanen kunne ikke indlæses, så forslag og søgning virker ikke endnu.</p>
      <p v-if="health?.error" class="notice-detail">{{ health.error }}</p>
      <p v-if="reindexError" class="notice-detail">{{ reindexError }}</p>
      <button class="toggle" type="button" :disabled="reindexing" @click="triggerReindex">
        {{ reindexing ? 'Genindlæser…' : 'Genindlæs emneplan' }}
      </button>
    </div>

    <p v-else-if="healthError" class="notice notice-error">{{ healthError }}</p>

    <main>
      <section
        v-show="tab === 'forslag'"
        id="view-forslag"
        class="view"
        role="tabpanel"
        aria-labelledby="tab-forslag"
      >
        <SuggestView :mode="provider" :input-disabled="inputDisabled" @suggested="loadHealth" />
      </section>

      <section
        v-if="mountedViews.has('gennemse')"
        v-show="tab === 'gennemse'"
        id="view-gennemse"
        class="view"
        role="tabpanel"
        aria-labelledby="tab-gennemse"
      >
        <BrowseView />
      </section>
    </main>
  </div>
</template>
