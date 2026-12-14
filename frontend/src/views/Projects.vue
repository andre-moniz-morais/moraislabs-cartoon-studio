<script setup>
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api } from '../api'
import { fmtDate, STATUS_LABEL } from '../format'

const router = useRouter()
const projects = ref([])
const loading = ref(true)
const error = ref('')
const title = ref('')
const creating = ref(false)

async function load() {
  try {
    projects.value = await api.get('/projects/')
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function create() {
  if (!title.value.trim()) return
  creating.value = true
  error.value = ''
  try {
    const project = await api.post('/projects/', { title: title.value.trim() })
    router.push(`/projects/${project.id}`)
  } catch (e) {
    error.value = e.message
    creating.value = false
  }
}

async function remove(project) {
  if (!confirm(`Apagar «${project.title}» e todos os seus vídeos?`)) return
  try {
    await api.del(`/projects/${project.id}/`)
    projects.value = projects.value.filter((p) => p.id !== project.id)
  } catch (e) {
    error.value = e.message
  }
}

onMounted(load)
</script>

<template>
  <div class="page-head">
    <h1>Os teus vídeos</h1>
  </div>

  <form class="card row-form" @submit.prevent="create">
    <input v-model="title" placeholder="Título do novo vídeo, ex.: «O gato e o cão no jardim»" maxlength="200" />
    <button class="btn primary" :disabled="creating || !title.trim()">Novo vídeo</button>
  </form>
  <p v-if="error" class="error">{{ error }}</p>

  <p v-if="loading" class="muted">A carregar…</p>
  <div v-else-if="!projects.length" class="empty">
    <p>Ainda não tens vídeos. Cria primeiro as <RouterLink to="/characters">personagens</RouterLink> e depois um vídeo novo.</p>
  </div>
  <div class="grid">
    <div v-for="p in projects" :key="p.id" class="card project-card">
      <RouterLink :to="`/projects/${p.id}`" class="project-title">{{ p.title }}</RouterLink>
      <div class="row gap">
        <span class="chip" :class="p.status">{{ STATUS_LABEL[p.status] }}</span>
        <span v-if="p.scene_count" class="muted small">{{ p.completed_count }}/{{ p.scene_count }} cenas</span>
        <span v-if="p.final_status === 'done'" class="chip completed">MP4 final</span>
      </div>
      <div class="row between">
        <span class="muted small">{{ fmtDate(p.updated_at) }}</span>
        <button class="btn ghost small danger" @click="remove(p)">Apagar</button>
      </div>
    </div>
  </div>
</template>
