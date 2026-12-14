import { createRouter, createWebHistory } from 'vue-router'
import { session } from './api'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: () => import('./views/Login.vue'), meta: { public: true } },
    { path: '/', component: () => import('./views/Projects.vue') },
    { path: '/characters', component: () => import('./views/Characters.vue') },
    { path: '/projects/:id', component: () => import('./views/ProjectEditor.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach((to) => {
  if (!to.meta.public && !session.token) return '/login'
  if (to.path === '/login' && session.token) return '/'
})

export default router
