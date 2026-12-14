<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { api } from '../api'
import { STATUS_LABEL } from '../format'
import ModelPicker from '../components/ModelPicker.vue'
import SceneEditor from '../components/SceneEditor.vue'
import SceneResult from '../components/SceneResult.vue'

const route = useRoute()
const id = route.params.id
const ASPECTS = ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9']
const POLL_MS = 4000
const SAVE_MS = 700

const project = ref(null)
const scenes = ref([])
const allCharacters = ref([])
const step = ref(1)
const error = ref('')
const saveState = ref('')
const working = ref(false)

const form = reactive({
  title: '', brief: '', style: '', prompt_language: 'en', characters: [],
  text_model: '', video_model: '', aspect_ratio: '16:9', resolution: '', generate_audio: false,
})

const models = reactive({
  text: { list: [], loading: true, error: '', note: '' },
  video: { list: [], loading: true, error: '', note: '' },
})

let loaded = false
let formDirty = false
let applying = false // true enquanto o formulário é preenchido pelo servidor (não é edição do utilizador)
let sceneEpoch = 0 // sobe a cada edição/gravação de cena; evita sobrepor dados mais recentes
let saveTimer = null
let pollTimer = null
const sceneTimers = new Map()
const sceneRev = new Map()

// ---------------------------------------------------------------- derivados
const busy = computed(() => ['planning', 'generating'].includes(project.value?.status))
const planning = computed(() => project.value?.status === 'planning')
const generating = computed(() => project.value?.status === 'generating')
const videoModel = computed(() => models.video.list.find((m) => m.id === form.video_model) || null)
const cast = computed(() => allCharacters.value.filter((c) => form.characters.includes(c.id)))
const durations = computed(() => (videoModel.value?.supported_durations || []).map(Number))
const aspectOptions = computed(() => {
  const supported = videoModel.value?.supported_aspect_ratios || []
  const list = supported.length ? ASPECTS.filter((a) => supported.includes(a)) : ASPECTS
  return list.length ? list : ASPECTS
})
const resolutionOptions = computed(() => videoModel.value?.supported_resolutions || [])
const doneCount = computed(() => scenes.value.filter((s) => s.status === 'completed').length)
const allDone = computed(() => scenes.value.length > 0 && doneCount.value === scenes.value.length)
const hasResults = computed(() => scenes.value.some((s) => s.status !== 'idle') || project.value?.final_status === 'done')
const refsWarning = computed(
  () => cast.value.some((c) => c.images.length) && videoModel.value?.supports_references === false,
)

// ---------------------------------------------------------------- carregar
function applyProject(data, initial = false) {
  const previous = project.value?.status
  const { scenes: serverScenes, ...meta } = data
  project.value = meta

  if (initial || !formDirty) {
    applying = true
    for (const key of Object.keys(form)) form[key] = Array.isArray(data[key]) ? [...data[key]] : data[key]
    nextTick(() => { applying = false })
  }

  const local = new Map(scenes.value.map((s) => [s.id, s]))
  scenes.value = serverScenes.map((s) => {
    const mine = local.get(s.id)
    if (mine && sceneTimers.has(s.id)) {
      // edição local pendente: mantém os campos editáveis
      return { ...s, title: mine.title, prompt: mine.prompt, duration: mine.duration, characters: mine.characters }
    }
    return s
  })

  if (previous === 'planning' && data.status === 'planned') step.value = 2
  if (previous === 'generating' && data.status !== 'generating') step.value = 3
}

function needsPolling() {
  const p = project.value
  return !!p && (['planning', 'generating'].includes(p.status) || p.final_status === 'running')
}

function startPolling() {
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    try {
      applyProject(await api.get(`/projects/${id}/`))
    } catch {
      /* tenta outra vez no próximo ciclo */
    }
    if (!needsPolling()) stopPolling()
  }, POLL_MS)
}

function stopPolling() {
  clearInterval(pollTimer)
  pollTimer = null
}

async function loadModels(kind, refresh = false) {
  const state = models[kind]
  state.loading = true
  state.error = ''
  try {
    const data = await api.get(`/models/${kind}/${refresh ? '?refresh=1' : ''}`)
    state.list = data.models
    state.note = data.ranking
    if (loaded && !form[`${kind}_model`] && data.models.length && !busy.value) {
      form[`${kind}_model`] = data.models[0].id // pré-seleciona o #1
    }
  } catch (e) {
    state.error = e.message
  } finally {
    state.loading = false
  }
}

onMounted(async () => {
  try {
    const [data, chars] = await Promise.all([api.get(`/projects/${id}/`), api.get('/characters/')])
    allCharacters.value = chars
    applyProject(data, true)
    step.value = data.status === 'draft' ? 1 : hasResults.value ? 3 : 2
  } catch (e) {
    error.value = e.message
    return
  }
  loaded = true
  await Promise.all([loadModels('text'), loadModels('video')])
  if (needsPolling()) startPolling()
})

onBeforeUnmount(() => {
  stopPolling()
  clearTimeout(saveTimer)
  sceneTimers.forEach((t) => clearTimeout(t))
})

// ----------------------------------------------------------- guardar projeto
watch(
  form,
  () => {
    if (!loaded || busy.value || applying) return
    formDirty = true
    saveState.value = 'a guardar…'
    clearTimeout(saveTimer)
    saveTimer = setTimeout(saveForm, SAVE_MS)
  },
  { deep: true },
)

watch(
  () => form.video_model,
  () => {
    if (!videoModel.value) return
    if (form.resolution && !resolutionOptions.value.includes(form.resolution)) form.resolution = ''
    if (!aspectOptions.value.includes(form.aspect_ratio)) form.aspect_ratio = aspectOptions.value[0]
    if (!videoModel.value.audio_supported) form.generate_audio = false
  },
)

async function saveForm() {
  clearTimeout(saveTimer)
  if (!formDirty) return
  const epoch = sceneEpoch
  try {
    const data = await api.patch(`/projects/${id}/`, { ...form })
    formDirty = false
    const { scenes: serverScenes, ...meta } = data
    project.value = meta
    // refresca o prompt final das cenas (depende do estilo/elenco), se nada mudou entretanto
    if (epoch === sceneEpoch) {
      scenes.value = scenes.value.map((s) => {
        const fresh = serverScenes.find((x) => x.id === s.id)
        return fresh ? { ...s, final_prompt: fresh.final_prompt, characters: fresh.characters } : s
      })
    }
    saveState.value = 'guardado'
  } catch (e) {
    saveState.value = ''
    if (e.status !== 409) error.value = e.message
  }
}

function toggleCharacter(cid) {
  form.characters = form.characters.includes(cid)
    ? form.characters.filter((c) => c !== cid)
    : [...form.characters, cid]
}

// ------------------------------------------------------------------- passo 1
async function plan() {
  error.value = ''
  if (scenes.value.length && !confirm('Isto substitui as cenas atuais (e os vídeos já gerados). Continuar?')) return
  working.value = true
  try {
    await flushAll()
    applyProject(await api.post(`/projects/${id}/plan/`))
    if (project.value.status === 'planned') step.value = 2 // já terminou
    startPolling()
  } catch (e) {
    error.value = e.message
  } finally {
    working.value = false
  }
}

// ------------------------------------------------------------------- passo 2
function onSceneChange(scene, patch) {
  Object.assign(scene, patch)
  sceneEpoch++
  sceneRev.set(scene.id, (sceneRev.get(scene.id) || 0) + 1)
  clearTimeout(sceneTimers.get(scene.id))
  saveState.value = 'a guardar…'
  sceneTimers.set(scene.id, setTimeout(() => saveScene(scene), SAVE_MS))
}

async function saveScene(scene) {
  clearTimeout(sceneTimers.get(scene.id))
  const rev = sceneRev.get(scene.id)
  try {
    const data = await api.patch(`/scenes/${scene.id}/`, {
      title: scene.title, prompt: scene.prompt, duration: scene.duration, characters: scene.characters,
    })
    scene.final_prompt = data.final_prompt
    sceneEpoch++
    if (sceneRev.get(scene.id) === rev) sceneTimers.delete(scene.id)
    saveState.value = 'guardado'
  } catch (e) {
    sceneTimers.delete(scene.id)
    error.value = e.message
    saveState.value = ''
  }
}

async function flushAll() {
  await saveForm()
  const pending = scenes.value.filter((s) => sceneTimers.has(s.id))
  await Promise.all(pending.map((s) => saveScene(s)))
}

async function moveScene(index, delta) {
  const list = [...scenes.value]
  const target = index + delta
  if (target < 0 || target >= list.length) return
  ;[list[index], list[target]] = [list[target], list[index]]
  scenes.value = list
  try {
    await api.post(`/projects/${id}/scenes/reorder/`, { order: list.map((s) => s.id) })
  } catch (e) {
    error.value = e.message
  }
}

async function removeScene(scene) {
  if (!confirm('Apagar esta cena?')) return
  try {
    await api.del(`/scenes/${scene.id}/`)
    sceneTimers.delete(scene.id)
    scenes.value = scenes.value.filter((s) => s.id !== scene.id)
  } catch (e) {
    error.value = e.message
  }
}

async function addScene() {
  try {
    applyProject(await api.post(`/projects/${id}/scenes/`, {}))
  } catch (e) {
    error.value = e.message
  }
}

async function generateAll() {
  error.value = ''
  const pending = scenes.value.filter((s) => s.status !== 'completed').length || scenes.value.length
  const name = videoModel.value?.name || form.video_model
  if (!confirm(`Gerar ${pending} clipe(s) com «${name}»? Isto consome saldo do OpenRouter.`)) return
  working.value = true
  try {
    await flushAll()
    applyProject(await api.post(`/projects/${id}/generate/`, {}))
    step.value = 3
    startPolling()
  } catch (e) {
    error.value = e.message
  } finally {
    working.value = false
  }
}

// ------------------------------------------------------------------- passo 3
async function regenerate(scene) {
  error.value = ''
  try {
    await flushAll()
    await api.post(`/scenes/${scene.id}/generate/`)
    applyProject(await api.get(`/projects/${id}/`))
    startPolling()
  } catch (e) {
    error.value = e.message
  }
}

async function stitch() {
  error.value = ''
  try {
    applyProject(await api.post(`/projects/${id}/stitch/`))
    startPolling()
  } catch (e) {
    error.value = e.message
  }
}
</script>

<template>
  <p v-if="error && !project" class="error">{{ error }}</p>
  <p v-else-if="!project" class="muted">A carregar…</p>

  <template v-else>
    <div class="page-head">
      <RouterLink to="/" class="back">← Vídeos</RouterLink>
      <input v-model="form.title" class="title-input" :disabled="busy" maxlength="200" aria-label="Título" />
      <span class="chip" :class="project.status">{{ STATUS_LABEL[project.status] }}</span>
      <span class="muted small save-state">{{ saveState }}</span>
    </div>

    <nav class="steps">
      <button :class="{ on: step === 1 }" @click="step = 1"><b>1</b> História e modelos</button>
      <button :class="{ on: step === 2 }" :disabled="!scenes.length" @click="step = 2"><b>2</b> Cenas e prompts</button>
      <button :class="{ on: step === 3 }" :disabled="!hasResults" @click="step = 3"><b>3</b> Vídeos e MP4 final</button>
    </nav>

    <p v-if="project.error" class="error">{{ project.error }}</p>
    <p v-if="error" class="error">{{ error }}</p>

    <!-- PASSO 1 -->
    <section v-show="step === 1" class="stack">
      <div class="card stack">
        <label class="label">Descreve o vídeo, passo a passo
          <textarea v-model="form.brief" rows="9" :disabled="busy" maxlength="8000"
            placeholder="1. O Bolinha acorda no seu quarto e espreguiça-se.&#10;2. Sai de casa e encontra o Rex no jardim.&#10;3. Os dois brincam com uma bola e acabam a rir."></textarea>
        </label>
        <label class="label">Estilo visual
          <input v-model="form.style" :disabled="busy" />
        </label>
      </div>

      <div class="card stack">
        <div class="label">Elenco (personagens fixas neste vídeo)</div>
        <div v-if="allCharacters.length" class="char-tiles">
          <button v-for="c in allCharacters" :key="c.id" type="button" class="char-tile"
                  :class="{ on: form.characters.includes(c.id) }" :disabled="busy" @click="toggleCharacter(c.id)">
            <span class="avatar"><img v-if="c.images.length" :src="c.images[0].url" alt="" /><span v-else>{{ c.name[0] }}</span></span>
            <span>{{ c.name }}</span>
          </button>
        </div>
        <p v-else class="muted">Ainda não tens personagens. <RouterLink to="/characters">Cria a primeira</RouterLink>.</p>
        <p v-if="refsWarning" class="hint warn-text">
          O modelo de vídeo escolhido não aceita imagens de referência: a identidade depende só da descrição escrita.
        </p>
      </div>

      <div class="card two-col">
        <div>
          <div class="label">1) Modelo de texto — planeia as cenas</div>
          <ModelPicker v-model="form.text_model" :models="models.text.list" kind="text" :loading="models.text.loading"
                       :error="models.text.error" :note="models.text.note" :disabled="busy" @retry="loadModels('text', true)" />
          <label class="label top">Idioma dos prompts
            <select v-model="form.prompt_language" :disabled="busy">
              <option value="en">Inglês (recomendado)</option>
              <option value="pt">Português</option>
            </select>
          </label>
        </div>
        <div>
          <div class="label">2) Modelo de vídeo — gera os clipes</div>
          <ModelPicker v-model="form.video_model" :models="models.video.list" kind="video" :loading="models.video.loading"
                       :error="models.video.error" :note="models.video.note" :disabled="busy" @retry="loadModels('video', true)" />
          <div class="row gap wrap top">
            <label class="label">Formato
              <select v-model="form.aspect_ratio" :disabled="busy">
                <option v-for="a in aspectOptions" :key="a" :value="a">{{ a }}</option>
              </select>
            </label>
            <label class="label">Resolução
              <select v-model="form.resolution" :disabled="busy">
                <option value="">Predefinida</option>
                <option v-for="r in resolutionOptions" :key="r" :value="r">{{ r }}</option>
              </select>
            </label>
            <label v-if="videoModel?.audio_supported" class="label check">
              <input type="checkbox" v-model="form.generate_audio" :disabled="busy" /> Gerar áudio
            </label>
          </div>
        </div>
      </div>

      <div class="row gap end">
        <button v-if="scenes.length" class="btn ghost" @click="step = 2">Ir para as cenas</button>
        <button class="btn primary" :disabled="busy || working || !form.brief.trim() || !form.text_model" @click="plan">
          {{ planning ? 'A planear cenas…' : scenes.length ? 'Voltar a gerar a sequência de cenas' : 'Gerar sequência de cenas' }}
        </button>
      </div>
    </section>

    <!-- PASSO 2 -->
    <section v-show="step === 2" class="stack">
      <p class="muted">
        O modelo de texto dividiu o teu vídeo em clipes. Edita à vontade os prompts: é exatamente isto que será
        enviado ao modelo de vídeo <strong>{{ videoModel?.name || form.video_model || '—' }}</strong>
        (<button class="link" @click="step = 1">alterar</button>).
      </p>
      <SceneEditor v-for="(scene, i) in scenes" :key="scene.id" :scene="scene" :index="i" :count="scenes.length"
                   :cast="cast" :durations="durations" :disabled="busy"
                   @change="(patch) => onSceneChange(scene, patch)" @move="(d) => moveScene(i, d)"
                   @remove="removeScene(scene)" />
      <div class="row between">
        <button class="btn" :disabled="busy" @click="addScene">+ Adicionar cena</button>
        <div class="row gap">
          <button v-if="hasResults" class="btn ghost" @click="step = 3">Ver resultados</button>
          <button class="btn primary" :disabled="busy || working || !scenes.length || !form.video_model" @click="generateAll">
            {{ allDone ? 'Gerar tudo de novo' : 'Gerar vídeos' }}
          </button>
        </div>
      </div>
    </section>

    <!-- PASSO 3 -->
    <section v-show="step === 3" class="stack">
      <div class="card final">
        <div class="row between">
          <h2>Vídeo final (MP4)</h2>
          <span v-if="project.total_cost" class="muted small">Custo total: ${{ Number(project.total_cost).toFixed(2) }}</span>
        </div>
        <template v-if="project.final_video_url">
          <video :src="project.final_video_url" controls playsinline></video>
          <div class="row gap">
            <a class="btn primary" :href="project.final_video_url" download>Descarregar MP4</a>
            <button class="btn ghost" :disabled="busy" @click="stitch">Compilar de novo</button>
          </div>
        </template>
        <div v-else-if="project.final_status === 'running'" class="progress-box">
          <div class="bar indet"><div></div></div>
          <span class="muted small">A compilar os clipes num único MP4…</span>
        </div>
        <template v-else>
          <p class="muted">
            {{ generating ? 'Quando todos os clipes terminarem, o sistema junta-os automaticamente num único MP4.'
               : allDone ? 'Os clipes estão prontos; falta compilar o MP4 final.'
               : 'O MP4 final fica disponível quando todas as cenas estiverem geradas.' }}
          </p>
          <p v-if="project.final_error" class="error small">{{ project.final_error }}</p>
          <button v-if="allDone && !generating" class="btn primary" @click="stitch">Compilar vídeo final</button>
        </template>
      </div>

      <SceneResult v-for="(scene, i) in scenes" :key="scene.id" :scene="scene" :index="i" :busy="busy && !generating"
                   @regenerate="regenerate(scene)" />
      <div class="row gap end"><button class="btn ghost" @click="step = 2">Voltar a editar os prompts</button></div>
    </section>
  </template>
</template>
