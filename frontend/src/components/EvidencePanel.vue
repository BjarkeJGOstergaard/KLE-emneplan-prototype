<script setup>
import { computed } from 'vue'
import ChipList from './ChipList.vue'

// Expandable evidence for one suggestion: the retrieved emne as the backend saw
// it, so the employee can verify the match themselves (ADR-0006).
const props = defineProps({
  suggestion: { type: Object, required: true },
})

const evidence = computed(() => props.suggestion.evidence ?? {})

// Fall back to the suggestion-level single facet when the evidence block has none.
const facets = computed(() => {
  const list = evidence.value.handlingsfacetter ?? []
  if (list.length) return list
  return props.suggestion.handlingsfacet ? [props.suggestion.handlingsfacet] : []
})

const hasAnything = computed(() => {
  const source = evidence.value
  return Boolean(
    source.vejledning ||
      source.matched_text ||
      (source.stikord ?? []).length ||
      facets.value.length ||
      (source.retskildereferencer ?? []).length,
  )
})
</script>

<template>
  <div class="section">
    <h4>Beviser fra emneplanen</h4>

    <div class="chunk">
      <div class="chunk-head">
        <span class="kle">{{ suggestion.nr || '—' }}</span>
        <span class="chunk-niveau">Emne</span>
        <span v-if="suggestion.udgaar" class="badge-status badge-udgaaet">Udgået</span>
      </div>

      <p v-if="suggestion.path" class="chunk-path">{{ suggestion.path }}</p>
      <p v-if="evidence.vejledning" class="chunk-snippet">&ldquo;{{ evidence.vejledning }}&rdquo;</p>

      <ChipList label="Handlingsfacet" :items="facets" variant="chip-facet" />
      <ChipList label="Stikord" :items="evidence.stikord ?? []" />

      <div v-if="evidence.matched_text" class="chunk-sub">
        <h4>Match i dokumentet</h4>
        <p class="chunk-snippet">&ldquo;{{ evidence.matched_text }}&rdquo;</p>
      </div>

      <div v-if="(evidence.retskildereferencer ?? []).length" class="chunk-sub">
        <h4>Retskildereferencer</h4>
        <ul class="retskilde">
          <li v-for="reference in evidence.retskildereferencer" :key="reference">{{ reference }}</li>
        </ul>
      </div>

      <p v-if="!hasAnything" class="muted-text">
        Backend'en sendte ingen beviser for dette forslag.
      </p>
    </div>
  </div>
</template>
