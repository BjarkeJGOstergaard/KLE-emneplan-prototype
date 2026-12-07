<script setup>
import { computed, ref } from 'vue'
import { suggest, describeError } from '../api'
import { modeLabel, modeShort, modeSub } from '../lib/modes'
import { normaliseSuggestions } from '../lib/shape'
import { toBarWidths } from '../lib/relevance'
import DocumentInput from '../components/DocumentInput.vue'
import SuggestionCard from '../components/SuggestionCard.vue'

// Feature 1: document → ranked KLE suggestions. The view holds no knowledge of
// the AI mode beyond passing it to the cards for their reasoning state.
const props = defineProps({
  mode: { type: String, default: 'off' },
  inputDisabled: { type: Boolean, default: false },
})

const emit = defineEmits(['suggested'])

const suggestions = ref([])
const loading = ref(false)
const error = ref('')
const hasRun = ref(false)

// Relevans is normalised across the current result set: shortest distance = widest bar.
const barWidths = computed(() => toBarWidths(suggestions.value))

async function runSuggest({ text, file }) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const payload = await suggest({ text, file })
    suggestions.value = normaliseSuggestions(payload)
    hasRun.value = true
  } catch (err) {
    suggestions.value = []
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
        <span class="badge">{{ modeShort(props.mode) }}</span>
        {{ modeLabel(props.mode) }}
      </h2>
      <p class="mode-sub">{{ modeSub(props.mode) }}</p>

      <p v-if="props.inputDisabled" class="notice">
        Emneplanen er ikke klar endnu — forslag kan ikke beregnes.
      </p>
      <p v-else-if="loading" class="notice">Søger i emneplanen og rangerer kandidater…</p>
      <p v-else-if="error" class="notice notice-error">{{ error }}</p>
      <p v-else-if="!suggestions.length" class="notice">
        {{ hasRun ? 'Ingen forslag på dette dokument. Prøv en anden tekst eller fil.' : 'Ingen forslag endnu.' }}
      </p>

      <SuggestionCard
        v-for="(suggestion, index) in suggestions"
        :key="suggestion.key ?? index"
        :suggestion="suggestion"
        :bar-width="barWidths[index] ?? 0"
        :rank="index + 1"
        :mode="props.mode"
      />
    </section>

    <p class="footer-note">
      Alle forslag er vejledende. Relevans er altid vektorafstand fra søgningen — aldrig en AI-vurdering.
    </p>
  </div>
</template>
