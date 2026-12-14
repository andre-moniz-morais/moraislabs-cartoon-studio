<script setup>
import { computed } from 'vue'

const props = defineProps({
  scene: { type: Object, required: true },
  index: { type: Number, required: true },
  count: { type: Number, required: true },
  cast: { type: Array, default: () => [] },
  durations: { type: Array, default: () => [] },
  disabled: Boolean,
})
const emit = defineEmits(['change', 'move', 'remove'])

const durationOptions = computed(() => {
  const base = props.durations.length ? props.durations : [3, 4, 5, 6, 8, 10]
  return base.includes(props.scene.duration) ? base : [...base, props.scene.duration].sort((a, b) => a - b)
})

function toggle(id) {
  const next = props.scene.characters.includes(id)
    ? props.scene.characters.filter((c) => c !== id)
    : [...props.scene.characters, id]
  emit('change', { characters: next })
}
</script>

<template>
  <div class="card scene">
    <div class="scene-head">
      <span class="scene-num">{{ index + 1 }}</span>
      <input class="scene-title" :value="scene.title" :disabled="disabled" placeholder="Título da cena"
             @input="emit('change', { title: $event.target.value })" />
      <label class="inline">Duração
        <select :value="scene.duration" :disabled="disabled" @change="emit('change', { duration: Number($event.target.value) })">
          <option v-for="d in durationOptions" :key="d" :value="d">{{ d }} s</option>
        </select>
      </label>
      <button class="btn ghost small" :disabled="disabled || index === 0" @click="emit('move', -1)" title="Subir">↑</button>
      <button class="btn ghost small" :disabled="disabled || index === count - 1" @click="emit('move', 1)" title="Descer">↓</button>
      <button class="btn ghost small danger" :disabled="disabled" @click="emit('remove')" title="Apagar cena">✕</button>
    </div>

    <label class="label">Prompt enviado ao modelo de vídeo
      <textarea :value="scene.prompt" rows="4" :disabled="disabled" maxlength="4000"
                @input="emit('change', { prompt: $event.target.value })"></textarea>
    </label>

    <div v-if="cast.length" class="row gap wrap">
      <span class="muted small">Personagens nesta cena:</span>
      <button v-for="c in cast" :key="c.id" type="button" class="chip-btn" :class="{ on: scene.characters.includes(c.id) }"
              :disabled="disabled" @click="toggle(c.id)">
        <span class="avatar tiny"><img v-if="c.images.length" :src="c.images[0].url" alt="" /><span v-else>{{ c.name[0] }}</span></span>
        {{ c.name }}
      </button>
    </div>

    <details class="final-prompt">
      <summary>Ver o prompt final completo (estilo + personagens fixas + cena)</summary>
      <pre>{{ scene.final_prompt }}</pre>
      <p class="hint">As imagens de referência das personagens desta cena seguem em anexo ao pedido, se o modelo as aceitar.</p>
    </details>
  </div>
</template>
