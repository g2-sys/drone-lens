import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import './style.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'fly',
      component: () => import('./views/FlyView.vue'),
    },
    {
      path: '/plan',
      name: 'plan',
      component: () => import('./views/PlanView.vue'),
    },
    {
      path: '/logs',
      name: 'logs',
      component: () => import('./views/LogsView.vue'),
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('./views/SettingsView.vue'),
    },
    // Params + Calibration are now sub-tabs inside Settings; keep old paths as redirects.
    { path: '/params', redirect: '/settings' },
    { path: '/calibration', redirect: '/settings' },
  ],
})

const app = createApp(App)
app.use(router)
app.mount('#app')
