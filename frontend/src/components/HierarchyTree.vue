<script setup>
import { reactive } from 'vue'

// Hovedgruppe → Gruppe → Emne tree. The full plan is ~2400 emner, so children
// are only rendered once their parent has been opened — expansion state lives
// here, not in the DOM, which also lets BrowseView reveal a path on demand.
const props = defineProps({
  tree: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
  selected: { type: String, default: '' },
})

const emit = defineEmits(['select'])

const openHovedgrupper = reactive(new Set())
const openGrupper = reactive(new Set())

// Numbers should exist, but a defensive key keeps duplicate/missing ids working.
const keyOf = (node, level, index) => node.nr || `${level}-${index}`

function toggle(set, key, isOpen) {
  if (isOpen) set.add(key)
  else set.delete(key)
}

/** Open the ancestors of an emne number, e.g. "17.21.01" -> 17 open, 17.21 open. */
function expandTo({ hovedgruppe, gruppe } = {}) {
  if (hovedgruppe) openHovedgrupper.add(hovedgruppe)
  if (gruppe) openGrupper.add(gruppe)
}

defineExpose({ expandTo })
</script>

<template>
  <nav class="panel tree" aria-label="Emneplan: Hovedgruppe, Gruppe og Emne">
    <p class="panel-label">Emneplan</p>

    <p v-if="loading" class="tree-note">Indlæser emneplan…</p>
    <p v-else-if="error" class="tree-note">{{ error }}</p>
    <p v-else-if="!tree.length" class="tree-note">Emneplanen er ikke tilgængelig.</p>

    <template v-else>
      <details
        v-for="(hovedgruppe, hovedgruppeIndex) in tree"
        :key="keyOf(hovedgruppe, 'hg', hovedgruppeIndex)"
        :open="openHovedgrupper.has(keyOf(hovedgruppe, 'hg', hovedgruppeIndex))"
        @toggle="toggle(openHovedgrupper, keyOf(hovedgruppe, 'hg', hovedgruppeIndex), $event.target.open)"
      >
        <summary>
          <span class="kle">{{ hovedgruppe.nr }}</span>{{ hovedgruppe.titel }}
        </summary>

        <template v-if="openHovedgrupper.has(keyOf(hovedgruppe, 'hg', hovedgruppeIndex))">
          <details
            v-for="(gruppe, gruppeIndex) in hovedgruppe.grupper"
            :key="keyOf(gruppe, 'gr', gruppeIndex)"
            :open="openGrupper.has(keyOf(gruppe, 'gr', gruppeIndex))"
            @toggle="toggle(openGrupper, keyOf(gruppe, 'gr', gruppeIndex), $event.target.open)"
          >
            <summary>
              <span class="kle">{{ gruppe.nr }}</span>{{ gruppe.titel }}
            </summary>

            <ul v-if="openGrupper.has(keyOf(gruppe, 'gr', gruppeIndex))">
              <li v-for="(emne, emneIndex) in gruppe.emner" :key="keyOf(emne, 'em', emneIndex)">
                <button
                  class="emne-btn"
                  :class="{ 'is-selected': emne.nr === props.selected, udgaet: emne.udgaar }"
                  type="button"
                  @click="emit('select', emne)"
                >
                  <span class="kle">{{ emne.nr }}</span>
                  <span class="emne-title">{{ emne.titel }}</span>
                  <span v-if="emne.udgaar" class="badge-status">Udgået</span>
                </button>
              </li>
            </ul>
          </details>
        </template>
      </details>
    </template>
  </nav>
</template>
