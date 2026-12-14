<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { fmtContext, fmtPrice } from '../format'

const props = defineProps({
  modelValue: { type: String, default: '' },
  models: { type: Array, default: () => [] },
  kind: { type: String, default: 'text' },
  loading: Boolean,
  error: { type: String, default: '' },
  note: { type: String, default: '' },
  disabled: Boolean,
})
const emit = defineEmits(['update:modelValue', 'retry'])

const open = ref(false)
const query = ref('')
const root = ref(null)

const selected = computed(() => props.models.find((m) => m.id === props.modelValue))
const filtered = computed(() => {
  const q = query.value.trim().toLowerCase()
  if (!q) return props.models
  return props.models.filter((m) => `${m.name} ${m.id}`.toLowerCase().includes(q))
})

function meta(m) {
  const parts = []
  if (props.kind === 'text') {
    if (m.intelligence_index !== null && m.intelligence_index !== undefined) parts.push(`índice ${Math.round(m.intelligence_index)}`)
    if (m.context_length) parts.push(fmtContext(m.context_length))
    if (m.price_in !== null && m.price_in !== undefined) parts.push(`${fmtPrice(m.price_in)}/M entrada`)
  } else {
    if (m.supported_resolutions?.length) parts.push(m.supported_resolutions.join(' · '))
    if (m.supported_durations?.length) parts.push(`${m.supported_durations.join('/')} s`)
    if (m.price_hint) parts.push(`desde ${fmtPrice(m.price_hint)}`)
  }
  return parts.join(' · ')
}

function pick(model) {
  emit('update:modelValue', model.id)
  open.value = false
  query.value = ''
}

function onDocClick(e) {
  if (root.value && !root.value.contains(e.target)) open.value = false
}
onMounted(() => document.addEventListener('mousedown', onDocClick))
onBeforeUnmount(() => document.removeEventListener('mousedown', onDocClick))
</script>

<template>
  <div class="picker" ref="root">
    <button type="button" class="picker-btn" :disabled="disabled || loading" @click="open = !open">
      <template v-if="loading">A carregar modelos…</template>
      <template v-else-if="selected">
        <span class="rank">#{{ selected.rank }}</span>
        <strong>{{ selected.name }}</strong>
      </template>
      <template v-else-if="modelValue">{{ modelValue }}</template>
      <template v-else>Escolher modelo</template>
      <span class="caret">▾</span>
    </button>
    <p v-if="error" class="error small">
      {{ error }} <button type="button" class="link" @click="emit('retry')">Tentar de novo</button>
    </p>
    <div v-if="open" class="picker-pop">
      <input v-model="query" placeholder="Pesquisar modelo…" class="picker-search" autofocus />
      <p v-if="note" class="hint note">{{ note }}</p>
      <ul>
        <li v-for="m in filtered" :key="m.id" :class="{ on: m.id === modelValue }" @click="pick(m)">
          <span class="rank">#{{ m.rank }}</span>
          <div class="grow">
            <div class="name">{{ m.name }}</div>
            <div class="muted small">{{ m.id }}</div>
            <div v-if="meta(m)" class="muted small">{{ meta(m) }}</div>
          </div>
          <div class="tags" v-if="kind === 'video'">
            <span v-if="m.supports_references" class="tag ok" title="Aceita imagens de referência das personagens">referências</span>
            <span v-else-if="m.supports_references === false" class="tag warn" title="Só usa a descrição das personagens">sem referências</span>
            <span v-if="m.requires_image" class="tag warn">exige imagem</span>
          </div>
        </li>
        <li v-if="!filtered.length" class="muted small empty-row">Nenhum modelo encontrado.</li>
      </ul>
    </div>
  </div>
</template>
