<script setup>
import { computed, nextTick, ref } from 'vue'
import { isAiMode } from '../lib/modes'
import RelevansBar from './RelevansBar.vue'
import EvidencePanel from './EvidencePanel.vue'

// One ranked suggestion. Contents follow the approved wireframe card plus the
// two mode-specific states demanded by ADR-0006/ADR-0007: LLM reasoning when the
// backend supplied it, otherwise the static note.
const props = defineProps({
  suggestion: { type: Object, required: true },
  barWidth: { type: Number, default: 0 },
  rank: { type: Number, default: 1 },
  mode: { type: String, default: 'off' },
})

const showBegrundelse = ref(false)
const showBeviser = ref(false)

const begrundelseEl = ref(null)
const beviserEl = ref(null)

const hasBegrundelse = computed(() => Boolean(props.suggestion.begrundelse))

// Expansions render below their toggle. When the card sits near the fold the
// new content would land off-screen, so scroll it just into view — the
// expansion then appears right where the user pressed.
async function revealIntoView(el) {
  await nextTick()
  el?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
}

async function toggleBegrundelse() {
  showBegrundelse.value = !showBegrundelse.value
  if (showBegrundelse.value) await revealIntoView(begrundelseEl.value)
}

async function toggleBeviser() {
  showBeviser.value = !showBeviser.value
  if (showBeviser.value) await revealIntoView(beviserEl.value)
}
</script>

<template>
  <article class="card">
    <div class="card-head">
      <span class="kle">{{ suggestion.nr || '—' }}</span>
      <div>
        <h3>{{ suggestion.titel }}</h3>
        <p v-if="suggestion.path" class="card-sub">{{ suggestion.path }}</p>
      </div>
      <span class="rank">#{{ rank }}</span>
    </div>

    <div v-if="suggestion.udgaar || suggestion.handlingsfacet" class="card-flags">
      <span v-if="suggestion.udgaar" class="badge-status badge-udgaaet">Udgået</span>
      <span v-if="suggestion.handlingsfacet" class="chip chip-facet">{{ suggestion.handlingsfacet }}</span>
    </div>

    <RelevansBar :width="barWidth" />

    <div class="actions">
      <button
        v-if="hasBegrundelse"
        class="toggle"
        type="button"
        :aria-expanded="showBegrundelse"
        @click="toggleBegrundelse"
      >
        {{ showBegrundelse ? 'Skjul begrundelse' : 'Vis begrundelse' }}
      </button>
      <button
        class="toggle"
        type="button"
        :aria-expanded="showBeviser"
        @click="toggleBeviser"
      >
        {{ showBeviser ? 'Skjul beviser' : 'Beviser fra emneplanen' }}
      </button>
    </div>

    <div v-if="hasBegrundelse && showBegrundelse" ref="begrundelseEl" class="section">
      <h4>Begrundelse</h4>
      <p>{{ suggestion.begrundelse }}</p>
    </div>
    <p v-else-if="!hasBegrundelse && !isAiMode(mode)" class="static-note">
      AI er slået fra — forslagene er rene søgeresultater. Vælg selv ud fra beviserne.
    </p>
    <p v-else-if="!hasBegrundelse" class="static-note">
      Sprogmodellen gav ingen begrundelse for dette forslag. Vurder selv ud fra beviserne.
    </p>

    <div v-if="showBeviser" ref="beviserEl">
      <EvidencePanel :suggestion="suggestion" />
    </div>
  </article>
</template>
