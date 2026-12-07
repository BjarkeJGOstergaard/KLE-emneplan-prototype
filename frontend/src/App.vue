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
// After POST /api/reindex returns, the worker thread still has to record the new
// status, so the first health read can report the previous (failed) state. Poll a
// few times to let the same ingestion gate take over instead of the error notice.
const REINDEX_GRACE_MS = 750
const REINDEX_GRACE_ATTEMPTS = 8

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

// Ingestion progress (ticket 0011). The pipeline records `phase` plus a
// `progress`/`total` pair in ingestion_meta; /api/health surfaces them while a
// run is pending or running. Only a phase that reports a real count can drive a
// determinate bar — the fast phases (fetch, parse, store) keep the sweep.
// The labels are the Danish copy the user reads, so they live here next to the
// rest of the gate text, not in the backend.
const INGESTION_PHASES = {
  fetch: { label: 'Henter emneplan', counted: false },
  parse: { label: 'Læser emneplanen', counted: false },
  embed: { label: 'Beregner vektorer', counted: true },
  store: { label: 'Gemmer i databasen', counted: false },
}
const INGESTION_PHASE_FALLBACK = { label: 'Indlæser emneplanen', counted: false }

const ingestionPhase = computed(() => {
  const key = health.value?.phase
  // hasOwn: never let an inherited property name (e.g. "constructor") pick a label.
  return Object.hasOwn(INGESTION_PHASES, key) ? INGESTION_PHASES[key] : INGESTION_PHASE_FALLBACK
})

const progressTotal = computed(() => {
  const total = Number(health.value?.total ?? 0)
  return Number.isFinite(total) && total > 0 ? Math.round(total) : 0
})
const progressDone = computed(() => {
  const done = Number(health.value?.progress ?? 0)
  if (!Number.isFinite(done) || done < 0) return 0
  // A count that overtakes its total would draw a bar past the track.
  return progressTotal.value ? Math.min(Math.round(done), progressTotal.value) : Math.round(done)
})
const isDeterminate = computed(() => progressTotal.value > 0)
const progressPercent = computed(() =>
  progressTotal.value ? Math.round((progressDone.value / progressTotal.value) * 100) : 0,
)
const progressText = computed(() => {
  const phase = ingestionPhase.value
  if (isDeterminate.value && phase.counted) {
    return `${phase.label} ${formatCount(progressDone.value)} af ${formatCount(progressTotal.value)}…`
  }
  return `${phase.label}…`
})
// Indeterminate bars have no aria-valuenow, so the spoken label has to say that
// the duration is unknown; a determinate bar speaks its own count instead.
const progressValueText = computed(() =>
  isDeterminate.value ? progressText.value : `${progressText.value} Varigheden kendes ikke.`,
)

// The plan cannot be queried while ingestion is in flight.
const inputDisabled = computed(() => isIngesting.value)

let pollTimer = null

function delay(ms) {
  return new Promise((resolve) => {
    setTimeout(resolve, ms)
  })
}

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
    // Bounded grace polling: stops as soon as health reports pending/running (the
    // gate then continues polling on its own).
    for (let attempt = 0; attempt < REINDEX_GRACE_ATTEMPTS && !isIngesting.value; attempt += 1) {
      await delay(REINDEX_GRACE_MS)
      await loadHealth()
    }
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

    <!-- Ingestion gate. One block covers both cases where ingestion runs (cold
         start and Genindlæs emneplan), because /api/health reports the same
         pending/running status for both. Layout: heading, copy, phase line, bar,
         hint. The bar is determinate whenever the backend reports a total
         (ticket 0011) and falls back to the 0010 sweep for the fast phases. -->
    <section v-if="isIngesting" class="notice notice-loading" role="status" aria-live="polite">
      <p class="notice-title">Emneplanen indlæses</p>
      <p>
        Siden kører og arbejder på emneplanen. Ved første opstart hentes og indekseres
        hele planen, og det kan tage op til cirka en halv time; en genindlæsning plejer
        at gå hurtigere.
      </p>
      <p class="progress-phase">{{ progressText }}</p>
      <div
        class="progress"
        :class="{ 'progress-determinate': isDeterminate }"
        role="progressbar"
        aria-label="Indlæsning af emneplanen"
        :aria-valuemin="isDeterminate ? 0 : undefined"
        :aria-valuemax="isDeterminate ? progressTotal : undefined"
        :aria-valuenow="isDeterminate ? progressDone : undefined"
        :aria-valuetext="progressValueText"
      >
        <span
          class="progress-fill"
          :style="isDeterminate ? { width: progressPercent + '%' } : undefined"
        ></span>
      </div>
      <p v-if="isDeterminate">
        Fremdriften tælles i antal emner, der er færdigbehandlet. Siden tjekker selv
        tilstanden, og feltet nedenfor åbner af sig selv, når planen er klar.
      </p>
      <p v-else>
        Der findes endnu ingen procentvis fremdrift, så bjælken viser kun, at der arbejdes.
        Siden tjekker selv tilstanden, og feltet nedenfor åbner af sig selv, når planen er klar.
      </p>
    </section>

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
