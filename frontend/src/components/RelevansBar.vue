<script setup>
// Neutral relevans bar: width only, no numbers and no colours — the label
// states that the value is a retrieval vector distance (ADR-0006 / ADR-0007).
defineProps({
  width: { type: Number, default: 0 },
})
</script>

<template>
  <div class="relevans">
    <div class="relevans-label"><span>Relevans (baseret på vektorafstand)</span></div>
    <div class="bar-track" role="img" aria-label="Relativ relevans vist som bredde">
      <div class="bar-fill" :style="{ width: `${Math.max(0, Math.min(100, width))}%` }"></div>
    </div>
  </div>
</template>
