<script setup>
import { computed, ref } from 'vue'
import { formatFileSize } from '../lib/format'

// Document input for the Forslag view: paste text or hand over a .txt/.pdf file
// (ticket 0002). Owns its own input state and emits a single submit event.
const props = defineProps({
  disabled: { type: Boolean, default: false },
  loading: { type: Boolean, default: false },
})

const emit = defineEmits(['submit'])

const ACCEPTED_EXTENSIONS = ['.txt', '.pdf']

const text = ref('')
const file = ref(null)
const fileError = ref('')
const isDragging = ref(false)
const fileInput = ref(null)

const canSubmit = computed(
  () => !props.disabled && !props.loading && (Boolean(file.value) || text.value.trim().length > 0),
)

const fileType = computed(() => (file.value?.name?.toLowerCase().endsWith('.pdf') ? 'PDF' : 'TXT'))
const fileSize = computed(() => formatFileSize(file.value?.size))

function openPicker() {
  if (props.disabled || props.loading) return
  fileInput.value?.click()
}

function acceptFile(candidate) {
  if (!candidate) return
  const name = (candidate.name || '').toLowerCase()
  if (!ACCEPTED_EXTENSIONS.some((extension) => name.endsWith(extension))) {
    fileError.value = 'Kun .txt- og PDF-filer understøttes.'
    return
  }
  fileError.value = ''
  file.value = candidate
}

function onFilePicked(event) {
  acceptFile(event.target.files?.[0])
  event.target.value = '' // allow re-picking the same file
}

function onDrop(event) {
  isDragging.value = false
  if (props.disabled || props.loading) return
  acceptFile(event.dataTransfer?.files?.[0])
}

function removeFile() {
  file.value = null
  fileError.value = ''
  if (fileInput.value) fileInput.value.value = ''
}

function submit() {
  if (!canSubmit.value) return
  emit('submit', { text: text.value, file: file.value })
}
</script>

<template>
  <div class="input-grid">
    <div class="panel">
      <label class="field-label" for="document-input">Indsæt teksten fra dit dokument her</label>
      <textarea
        id="document-input"
        v-model="text"
        rows="10"
        :disabled="disabled || loading"
        placeholder="Sæt teksten ind her — eller upload en fil nedenfor."
      ></textarea>

      <div
        class="upload"
        :class="{ 'is-disabled': disabled || loading, 'is-dragover': isDragging }"
        role="button"
        tabindex="0"
        @click="openPicker"
        @keydown.enter.prevent="openPicker"
        @keydown.space.prevent="openPicker"
        @dragover.prevent="isDragging = true"
        @dragleave.prevent="isDragging = false"
        @drop.prevent="onDrop"
      >
        … eller upload en .txt-/PDF-fil
        <span>Træk filen hertil eller klik for at vælge</span>
      </div>
      <input
        ref="fileInput"
        class="visually-hidden"
        type="file"
        accept=".txt,.pdf,text/plain,application/pdf"
        :disabled="disabled || loading"
        @change="onFilePicked"
      />

      <div v-if="file" class="file-chip">
        <span class="file-icon">{{ fileType }}</span>
        <span>{{ file.name }}</span>
        <span v-if="fileSize" class="size">{{ fileSize }}</span>
        <span class="spacer"></span>
        <button type="button" @click="removeFile">Fjern</button>
      </div>

      <p v-if="fileError" class="notice notice-error" style="margin: 10px 0 0">{{ fileError }}</p>

      <div class="primary-row">
        <button class="btn-primary" type="button" :disabled="!canSubmit" @click="submit">
          {{ loading ? 'Søger i emneplanen…' : 'Foreslå KLE-emner' }}
        </button>
        <span class="hint">
          {{
            file
              ? 'Den valgte fil sendes til forslagspipelinen.'
              : 'Indsat tekst sendes til forslagspipelinen.'
          }}
        </span>
      </div>
    </div>
  </div>
</template>

<style>
/* Hidden but still clickable/downloadable through the labelled upload zone. */
.visually-hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
}
</style>
