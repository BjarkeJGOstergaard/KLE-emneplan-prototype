<script setup>
import { computed, ref } from 'vue'
import { suggest, describeError } from '../api'
import { isAiMode, modeLabel, modeShort, modeSub } from '../lib/modes'
import { normaliseSuggestResponse } from '../lib/shape'
import { toBarWidths } from '../lib/relevance'
import DocumentInput from '../components/DocumentInput.vue'
import SuggestionCard from '../components/SuggestionCard.vue'

// Feature 1: document → ranked KLE suggestions. `suggestions` is always the
// retrieval top-k in distance order (ADR-0009); the LLM only annotates. In AI
// modes the backend additionally returns the same emner in the model's own order
// and the view shows both columns side by side (ADR-0010): "Vektorgenfinding
// (afstand)" and "Sprogmodel-vurdering". Off mode, a missing ranking and every
// degraded run keep the single measured column exactly as before. The view
// additionally shows the raw retrieval ("Rå genfinding") whenever an AI mode
// annotated the list, so the user always sees what the search itself found.
const props = defineProps({
  mode: { type: String, default: 'off' },
  inputDisabled: { type: Boolean, default: false },
})

const emit = defineEmits(['suggested'])

const suggestions = ref([])
const llmRanking = ref([])
const loading = ref(false)
const error = ref('')
const hasRun = ref(false)

// What the last run actually used (backend mode + any degradation notice).
// The mode banner shows the run's mode once there is one, else /api/health's.
const runMode = ref('')
const notice = ref('')
const showRawRetrieval = ref(false)

const displayMode = computed(() => runMode.value || props.mode)

// Relevans is normalised across the current result set: shortest distance = widest bar.
const barWidths = computed(() => toBarWidths(suggestions.value))

// Both columns show the same five emner, so the bar width is resolved per emne
// (`key`) and reused in both — the LLM column never shows a flattering re-scale.
const barWidthByKey = computed(() => {
  const widths = barWidths.value
  const map = {}
  suggestions.value.forEach((suggestion, index) => {
    map[suggestion.key] = widths[index] ?? 0
  })
  return map
})

// Two columns only when an AI mode produced a second ordering (ticket 0016).
const showDualColumns = computed(() => isAiMode(displayMode.value) && llmRanking.value.length > 0)

// Rå genfinding shows the measured distance as a number (comma decimal, Danish UI).
function formatDistance(relevans) {
  return relevans === null || relevans === undefined
    ? '—'
    : relevans.toFixed(3).replace('.', ',')
}

async function runSuggest({ text, file }) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const payload = await suggest({ text, file })
    const result = normaliseSuggestResponse(payload)
    suggestions.value = result.suggestions
    llmRanking.value = result.llmRanking
    runMode.value = result.mode
    notice.value = result.notice
    showRawRetrieval.value = false
    hasRun.value = true
  } catch (err) {
    suggestions.value = []
    llmRanking.value = []
    runMode.value = ''
    notice.value = ''
    error.value = describeError(err, 'Forslagene kunne ikke hentes.')
    hasRun.value = true
  } finally {
    loading.value = false
    // Health is re-read after every run so a mode switch on the backend shows up.
    emit('suggested')
  }
}
</script>

<template>
  <div>
    <DocumentInput :disabled="props.inputDisabled" :loading="loading" @submit="runSuggest" />

    <section class="results-column" aria-label="KLE-forslag">
      <h2>
        <span class="badge">{{ modeShort(displayMode) }}</span>
        {{ modeLabel(displayMode) }}
      </h2>
      <p class="mode-sub">{{ modeSub(displayMode) }}</p>

      <p v-if="notice" class="notice">{{ notice }}</p>

      <p v-if="props.inputDisabled" class="notice">
        Emneplanen er ikke klar endnu — forslag kan ikke beregnes.
      </p>
      <p v-else-if="loading" class="notice">Søger i emneplanen og rangerer kandidater…</p>
      <p v-else-if="error" class="notice notice-error">{{ error }}</p>
      <p v-else-if="!suggestions.length" class="notice">
        {{ hasRun ? 'Ingen forslag på dette dokument. Prøv en anden tekst eller fil.' : 'Ingen forslag endnu.' }}
      </p>

      <div v-if="showDualColumns" class="ranking-columns">
        <div class="ranking-column">
          <h3 class="ranking-heading">Vektorgenfinding (afstand)</h3>
          <SuggestionCard
            v-for="(suggestion, index) in suggestions"
            :key="suggestion.key ?? index"
            :suggestion="suggestion"
            :bar-width="barWidthByKey[suggestion.key] ?? 0"
            :rank="index + 1"
            :mode="displayMode"
          />
        </div>
        <div class="ranking-column">
          <h3 class="ranking-heading">
            Sprogmodel-vurdering
            <span class="badge">{{ modeShort(displayMode) }}</span>
          </h3>
          <SuggestionCard
            v-for="(suggestion, index) in llmRanking"
            :key="suggestion.key ?? index"
            :suggestion="suggestion"
            :bar-width="barWidthByKey[suggestion.key] ?? 0"
            :rank="index + 1"
            :mode="displayMode"
          />
        </div>
      </div>

      <template v-else>
        <SuggestionCard
          v-for="(suggestion, index) in suggestions"
          :key="suggestion.key ?? index"
          :suggestion="suggestion"
          :bar-width="barWidths[index] ?? 0"
          :rank="index + 1"
          :mode="displayMode"
        />
      </template>

      <div v-if="isAiMode(displayMode) && suggestions.length" class="raw-retrieval">
        <button
          class="toggle"
          type="button"
          :aria-expanded="showRawRetrieval"
          @click="showRawRetrieval = !showRawRetrieval"
        >
          {{ showRawRetrieval ? 'Skjul rå genfinding' : 'Vis rå genfinding' }}
        </button>
        <div v-if="showRawRetrieval" class="section">
          <h4>Rå genfinding — de emner søgningen fandt, før sprogmodellen vurderede dem</h4>
          <ol class="raw-list">
            <li v-for="suggestion in suggestions" :key="suggestion.key">
              <span class="kle">{{ suggestion.nr || '—' }}</span>
              <span>{{ suggestion.titel }}</span>
              <span class="raw-distance">afstand {{ formatDistance(suggestion.relevans) }}</span>
            </li>
          </ol>
          <p class="static-note">
            Samme emner som forslagene ovenfor — sprogmodellen kan ikke fjerne eller flytte emner på listen.
          </p>
        </div>
      </div>
    </section>

    <p class="footer-note">
      Alle forslag er vejledende. Relevans er altid vektorafstand fra søgningen — aldrig en AI-vurdering.
    </p>
  </div>
</template>
