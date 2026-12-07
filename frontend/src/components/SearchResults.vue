<script setup>
import RelevansBar from './RelevansBar.vue'

// Ranked search hits for the Gennemse view. Each row is a keyboard-reachable
// "button" so it can contain block content (the relevans bar).
defineProps({
  results: { type: Array, default: () => [] },
  widths: { type: Array, default: () => [] },
  selected: { type: String, default: '' },
})

const emit = defineEmits(['select'])
</script>

<template>
  <div v-if="results.length" class="results" aria-label="Søgeresultater" aria-live="polite">
    <div
      v-for="(result, index) in results"
      :key="result.key ?? index"
      class="result"
      :class="{ 'is-selected': result.nr === selected }"
      role="button"
      tabindex="0"
      @click="emit('select', result)"
      @keydown.enter.prevent="emit('select', result)"
      @keydown.space.prevent="emit('select', result)"
    >
      <span class="kle">{{ result.nr || '—' }}</span>
      <span class="result-body">
        <span class="title">{{ result.titel }}</span>
        <span v-if="result.path" class="path">{{ result.path }}</span>
        <span v-if="result.udgaar" class="badge-status">Udgået</span>
        <RelevansBar :width="widths[index] ?? 0" />
      </span>
      <span class="open">Åbn detaljer</span>
    </div>
  </div>
</template>
