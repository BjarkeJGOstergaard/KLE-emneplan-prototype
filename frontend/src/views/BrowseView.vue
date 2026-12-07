<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { getEmne, getHierarchy, searchEmner, describeError } from '../api'
import { normaliseEmne, normaliseHierarchy, normaliseSuggestions, parentNumbers } from '../lib/shape'
import { toBarWidths } from '../lib/relevance'
import { formatHits } from '../lib/format'
import HierarchyTree from '../components/HierarchyTree.vue'
import SearchResults from '../components/SearchResults.vue'
import EmneDetail from '../components/EmneDetail.vue'

// Feature 2: deterministic browse and search. No LLM touches this view.
const SEARCH_DEBOUNCE_MS = 300

const hierarchy = ref([])
const hierarchyLoading = ref(true)
const hierarchyError = ref('')

const query = ref('')
const results = ref([])
const searchLoading = ref(false)
const searchError = ref('')
const lastQuery = ref('')
const barWidths = computed(() => toBarWidths(results.value))

const selectedNr = ref('')
const emne = ref(null)
const emneLoading = ref(false)
const emneError = ref('')
const treeRef = ref(null)
const gridRef = ref(null)

let debounceTimer = null
let requestSeq = 0

async function loadHierarchy() {
  hierarchyLoading.value = true
  hierarchyError.value = ''
  try {
    hierarchy.value = normaliseHierarchy(await getHierarchy())
  } catch (err) {
    hierarchy.value = []
    hierarchyError.value = describeError(err, 'Emneplanen kunne ikke hentes.')
  } finally {
    hierarchyLoading.value = false
  }
}

async function runSearch(term) {
  const seq = ++requestSeq
  try {
    const payload = await searchEmner(term)
    if (seq !== requestSeq) return // a newer query already answers for this one
    results.value = normaliseSuggestions(payload)
    lastQuery.value = term
    searchError.value = ''
  } catch (err) {
    if (seq !== requestSeq) return
    results.value = []
    lastQuery.value = term
    searchError.value = describeError(err, 'Søgningen fejlede.')
  } finally {
    if (seq === requestSeq) searchLoading.value = false
  }
}

watch(query, (value) => {
  if (debounceTimer) clearTimeout(debounceTimer)
  const term = value.trim()

  if (!term) {
    requestSeq += 1 // drop in-flight responses for a cleared query
    results.value = []
    lastQuery.value = ''
    searchError.value = ''
    searchLoading.value = false
    return
  }

  searchLoading.value = true
  debounceTimer = setTimeout(() => runSearch(term), SEARCH_DEBOUNCE_MS)
})

async function openEmne(nr) {
  if (!nr) return
  selectedNr.value = nr
  emneLoading.value = true
  emneError.value = ''
  try {
    emne.value = normaliseEmne(await getEmne(nr))
  } catch (err) {
    emne.value = null
    emneError.value = describeError(err, 'Emnet kunne ikke hentes.')
  } finally {
    emneLoading.value = false
  }
}

async function selectFromResult(result) {
  openEmne(result.nr)
  // Reveal the hit's branch of the tree so the employee keeps their bearings.
  treeRef.value?.expandTo(parentNumbers(result.nr))
  // The detail panel sits below the search hits; without this the visible
  // change happens at the bottom of the screen instead of where the user
  // pressed, so bring the emne detail up to the press position.
  await nextTick()
  gridRef.value?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

onMounted(loadHierarchy)
onBeforeUnmount(() => {
  if (debounceTimer) clearTimeout(debounceTimer)
})
</script>

<template>
  <div>
    <div class="search-row">
      <div class="field">
        <label for="browse-search">Søg i emneplanen…</label>
        <input
          id="browse-search"
          v-model="query"
          type="search"
          autocomplete="off"
          placeholder="Fx befordring eller 17.21"
        />
      </div>
    </div>

    <p class="notice">
      <template v-if="searchLoading">Søger…</template>
      <template v-else-if="searchError">{{ searchError }}</template>
      <template v-else-if="lastQuery">
        Deterministisk søgning: {{ formatHits(results.length) }} på “{{ lastQuery }}”. Ingen AI involveret.
      </template>
      <template v-else>Deterministisk søgning i emneplanen — ingen AI involveret.</template>
    </p>

    <SearchResults
      :results="results"
      :widths="barWidths"
      :selected="selectedNr"
      @select="selectFromResult"
    />

    <div ref="gridRef" class="browse-grid">
      <HierarchyTree
        ref="treeRef"
        :tree="hierarchy"
        :loading="hierarchyLoading"
        :error="hierarchyError"
        :selected="selectedNr"
        @select="(item) => openEmne(item.nr)"
      />
      <EmneDetail :emne="emne" :loading="emneLoading" :error="emneError" />
    </div>

    <p class="footer-note">
      Alle forslag er vejledende. Relevans er altid vektorafstand fra søgningen — aldrig en AI-vurdering.
    </p>
  </div>
</template>
