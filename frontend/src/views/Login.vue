<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, session, setToken } from '../api'

const router = useRouter()
const mode = ref('login')
const username = ref('')
const password = ref('')
const email = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  error.value = ''
  busy.value = true
  try {
    const path = mode.value === 'login' ? '/auth/login/' : '/auth/register/'
    const body = { username: username.value.trim(), password: password.value }
    if (mode.value === 'register' && email.value) body.email = email.value
    const data = await api.post(path, body)
    setToken(data.token)
    session.user = data.user
    router.push('/')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="login-wrap">
    <div class="card login-card">
      <div class="brand big"><span class="brand-mark">▶</span> Cartoon Studio</div>
      <p class="muted">Vídeos de desenhos animados com personagens que mantêm sempre a mesma identidade.</p>
      <form @submit.prevent="submit" class="stack">
        <label>Utilizador
          <input v-model="username" autocomplete="username" required autofocus />
        </label>
        <label v-if="mode === 'register'">Email (opcional)
          <input v-model="email" type="email" autocomplete="email" />
        </label>
        <label>Palavra-passe
          <input v-model="password" type="password" required minlength="8"
                 :autocomplete="mode === 'login' ? 'current-password' : 'new-password'" />
        </label>
        <p v-if="error" class="error">{{ error }}</p>
        <button class="btn primary" :disabled="busy">
          {{ mode === 'login' ? 'Entrar' : 'Criar conta' }}
        </button>
      </form>
      <button class="link" @click="mode = mode === 'login' ? 'register' : 'login'; error = ''">
        {{ mode === 'login' ? 'Ainda não tens conta? Regista-te' : 'Já tens conta? Entra' }}
      </button>
    </div>
  </div>
</template>
