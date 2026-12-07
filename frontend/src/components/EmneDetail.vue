<script setup>
import ChipList from './ChipList.vue'

// Full emne detail panel for the Gennemse view. Pure presentation: BrowseView
// owns loading/error state and the /api/emner/{nr} fetch.
defineProps({
  emne: { type: Object, default: null },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
})
</script>

<template>
  <div class="panel detail" aria-live="polite">
    <p v-if="loading" class="notice">Indlæser emne…</p>
    <p v-else-if="error" class="notice notice-error">{{ error }}</p>
    <p v-else-if="!emne" class="notice">Vælg et emne i træet, eller søg for at se detaljer.</p>

    <template v-else>
      <div class="detail-head">
        <span class="kle">{{ emne.nr || '—' }}</span>
        <h3>{{ emne.titel }}</h3>
        <span class="status" :class="{ 'status-udgaaet': emne.udgaar }">
          {{ emne.udgaar ? 'Udgået' : 'Aktiv' }}
        </span>
      </div>

      <p v-if="emne.path" class="detail-path">{{ emne.path }}</p>

      <p v-if="emne.udgaar" class="static-note">
        Emnet er udgået og bør ikke bruges til nye sager. Det vises kun, så historiske sager stadig kan findes.
      </p>

      <section class="detail-section">
        <h4>Vejledning</h4>
        <p v-if="emne.vejledning">{{ emne.vejledning }}</p>
        <p v-else class="muted-text">Emnet har ingen vejledning.</p>
      </section>

      <section class="detail-section">
        <h4>Stikord</h4>
        <ChipList :items="emne.stikord ?? []" />
        <p v-if="!(emne.stikord ?? []).length" class="muted-text">Ingen stikord.</p>
      </section>

      <section class="detail-section">
        <h4>Handlingsfacetter</h4>
        <ChipList :items="emne.handlingsfacetter ?? []" variant="chip-facet" />
        <p v-if="!(emne.handlingsfacetter ?? []).length" class="muted-text">Ingen handlingsfacetter.</p>
      </section>

      <section class="detail-section">
        <h4>Retskildereferencer</h4>
        <ul v-if="(emne.retskildereferencer ?? []).length" class="retskilde">
          <li v-for="reference in emne.retskildereferencer" :key="reference">{{ reference }}</li>
        </ul>
        <p v-else class="muted-text">Ingen retskildereferencer.</p>
      </section>
    </template>
  </div>
</template>
