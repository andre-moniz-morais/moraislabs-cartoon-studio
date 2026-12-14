<script setup>
import { onMounted, reactive, ref } from 'vue'
import { api } from '../api'

const characters = ref([])
const loading = ref(true)
const error = ref('')
const editing = ref(null) // null | 'new' | personagem
const form = reactive({ name: '', description: '' })
const files = ref([])
const saving = ref(false)
const formError = ref('')

async function load() {
  try {
    characters.value = await api.get('/characters/')
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

function openNew() {
  editing.value = 'new'
  form.name = ''
  form.description = ''
  files.value = []
  formError.value = ''
}

function openEdit(c) {
  editing.value = c
  form.name = c.name
  form.description = c.description
  files.value = []
  formError.value = ''
}

function pickFiles(e) {
  files.value = [...files.value, ...Array.from(e.target.files)]
  e.target.value = ''
}

function preview(file) {
  return URL.createObjectURL(file)
}

async function save() {
  saving.value = true
  formError.value = ''
  try {
    let character
    if (editing.value === 'new') {
      character = await api.post('/characters/', { name: form.name, description: form.description })
    } else {
      character = await api.patch(`/characters/${editing.value.id}/`, { name: form.name, description: form.description })
    }
    for (const file of files.value) {
      const body = new FormData()
      body.append('image', file)
      character = await api.upload(`/characters/${character.id}/images/`, body)
    }
    editing.value = null
    await load()
  } catch (e) {
    formError.value = e.message
    await load()
    if (editing.value && editing.value !== 'new') {
      editing.value = characters.value.find((c) => c.id === editing.value.id) || null
    }
  } finally {
    saving.value = false
  }
}

async function removeImage(image) {
  try {
    const updated = await api.del(`/characters/${editing.value.id}/images/${image.id}/`)
    editing.value = updated
    await load()
  } catch (e) {
    formError.value = e.message
  }
}

async function remove(c) {
  if (!confirm(`Apagar a personagem «${c.name}»?`)) return
  try {
    await api.del(`/characters/${c.id}/`)
    await load()
  } catch (e) {
    error.value = e.message
  }
}

onMounted(load)
</script>

<template>
  <div class="page-head">
    <h1>Personagens</h1>
    <button class="btn primary" @click="openNew">Nova personagem</button>
  </div>
  <p class="muted">
    As personagens são fixas: a descrição e as imagens de referência acompanham todas as cenas em que
    aparecem, para manterem sempre a mesma identidade.
  </p>
  <p v-if="error" class="error">{{ error }}</p>
  <p v-if="loading" class="muted">A carregar…</p>
  <div v-else-if="!characters.length" class="empty">Ainda não tens personagens.</div>

  <div class="grid">
    <div v-for="c in characters" :key="c.id" class="card char-card">
      <div class="avatar big">
        <img v-if="c.images.length" :src="c.images[0].url" :alt="c.name" />
        <span v-else>{{ c.name[0] }}</span>
      </div>
      <div class="grow">
        <h3>{{ c.name }} <span v-if="c.is_global" class="chip planned">global</span></h3>
        <p class="muted small clamp">{{ c.description }}</p>
        <p class="muted small">{{ c.images.length }} imagem(ns) de referência</p>
        <div class="row gap">
          <button class="btn small" @click="openEdit(c)" :disabled="!c.is_mine">Editar</button>
          <button class="btn ghost small danger" @click="remove(c)" :disabled="!c.is_mine">Apagar</button>
        </div>
      </div>
    </div>
  </div>

  <div v-if="editing" class="modal-back" @mousedown.self="editing = null">
    <form class="card modal stack" @submit.prevent="save">
      <h2>{{ editing === 'new' ? 'Nova personagem' : 'Editar personagem' }}</h2>
      <label>Nome
        <input v-model="form.name" required maxlength="80" />
        <span class="hint">É o nome que o modelo de texto usa nas cenas. Tem de ser único.</span>
      </label>
      <label>Aspeto fixo
        <textarea v-model="form.description" rows="5" required
          placeholder="Ex.: gato laranja, olhos verdes grandes, laço azul ao pescoço, corpo redondo, estilo cartoon plano"></textarea>
        <span class="hint">Cores, roupa, traços e proporções. Esta descrição é injetada em todos os prompts.</span>
      </label>
      <div>
        <div class="label">Imagens de referência (JPG, PNG ou WebP, até 10 MB)</div>
        <div class="thumbs">
          <template v-if="editing !== 'new'">
            <div v-for="img in editing.images" :key="img.id" class="thumb">
              <img :src="img.url" alt="" />
              <button type="button" class="x" @click="removeImage(img)" title="Remover">×</button>
            </div>
          </template>
          <div v-for="(f, i) in files" :key="i" class="thumb">
            <img :src="preview(f)" alt="" />
            <button type="button" class="x" @click="files.splice(i, 1)" title="Remover">×</button>
          </div>
          <label class="thumb add">+
            <input type="file" accept="image/png,image/jpeg,image/webp" multiple hidden @change="pickFiles" />
          </label>
        </div>
        <span class="hint">Usa a personagem de frente, com fundo simples e o mesmo estilo de desenho em todas.</span>
      </div>
      <p v-if="formError" class="error">{{ formError }}</p>
      <div class="row gap end">
        <button type="button" class="btn ghost" @click="editing = null">Cancelar</button>
        <button class="btn primary" :disabled="saving">{{ saving ? 'A guardar…' : 'Guardar' }}</button>
      </div>
    </form>
  </div>
</template>
