<script setup>
// One labelled row of chips (stikord, handlingsfacetter). Renders nothing when
// the list is empty so callers do not need their own guards.
defineProps({
  label: { type: String, default: '' },
  items: { type: Array, default: () => [] },
  variant: { type: String, default: '' },
})
</script>

<template>
  <div v-if="items.length" class="chips-row">
    <span v-if="label" class="chip-label">{{ label }}</span>
    <span v-for="item in items" :key="item" class="chip" :class="variant">{{ item }}</span>
  </div>
</template>
