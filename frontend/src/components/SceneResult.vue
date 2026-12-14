<script setup>
import { STATUS_LABEL } from '../format'

defineProps({
  scene: { type: Object, required: true },
  index: { type: Number, required: true },
  busy: Boolean,
})
const emit = defineEmits(['regenerate'])
</script>

<template>
  <div class="card result">
    <div class="row between">
      <div class="row gap">
        <span class="scene-num">{{ index + 1 }}</span>
        <strong>{{ scene.title || `Cena ${index + 1}` }}</strong>
        <span class="chip" :class="scene.status">{{ STATUS_LABEL[scene.status] }}</span>
      </div>
      <span v-if="scene.cost" class="muted small">${{ Number(scene.cost).toFixed(2) }}</span>
    </div>

    <video v-if="scene.video_url" :src="scene.video_url" controls preload="metadata" playsinline></video>
    <div v-else-if="scene.status === 'queued' || scene.status === 'generating'" class="progress-box">
      <div class="bar" :class="{ indet: !scene.progress }">
        <div :style="{ width: scene.progress ? scene.progress + '%' : '' }"></div>
      </div>
      <span class="muted small">
        {{ scene.status === 'queued' ? 'Em fila…' : scene.progress ? `A gerar… ${scene.progress}%` : 'A gerar… pode demorar alguns minutos' }}
      </span>
    </div>
    <div v-else class="placeholder">Ainda sem vídeo</div>

    <p v-if="scene.error" class="error small">{{ scene.error }}</p>
    <p v-if="scene.notice" class="hint">{{ scene.notice }}</p>

    <div class="row gap">
      <button class="btn small" :disabled="busy || scene.status === 'queued' || scene.status === 'generating'"
              @click="emit('regenerate')">
        {{ scene.status === 'completed' ? 'Gerar de novo' : scene.status === 'failed' ? 'Tentar de novo' : 'Gerar esta cena' }}
      </button>
      <a v-if="scene.video_url" class="btn ghost small" :href="scene.video_url" download>Descarregar clipe</a>
    </div>
  </div>
</template>
