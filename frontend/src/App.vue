<script setup>
import { onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { api, session, setToken } from './api'

const router = useRouter()

onMounted(async () => {
  if (session.token && !session.user) {
    try {
      session.user = await api.get('/auth/me/')
    } catch {
      /* o handler de 401 trata da sessão expirada */
    }
  }
})

async function logout() {
  try {
    await api.post('/auth/logout/')
  } catch {
    /* ignorar */
  }
  setToken('')
  session.user = null
  router.push('/login')
}
</script>

<template>
  <header v-if="session.token" class="topbar">
    <RouterLink to="/" class="brand"><span class="brand-mark">▶</span> Cartoon Studio</RouterLink>
    <nav>
      <RouterLink to="/" exact-active-class="active">Vídeos</RouterLink>
      <RouterLink to="/characters" active-class="active">Personagens</RouterLink>
    </nav>
    <div class="spacer"></div>
    <span v-if="session.user" class="who">{{ session.user.username }}</span>
    <button class="btn ghost small" @click="logout">Sair</button>
  </header>
  <main :class="{ narrow: !session.token }">
    <RouterView />
  </main>
</template>
