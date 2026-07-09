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
      path: '/params',
      name: 'params',
      component: () => import('./views/ParamsView.vue'),
    },
    {
      path: '/calibration',
      name: 'calibration',
      component: () => import('./views/CalibrationView.vue'),
    },
    {
      path: '/fence',
      name: 'fence',
      component: () => import('./views/FenceView.vue'),
    },
    {
      path: '/logs',
      name: 'logs',
      component: () => import('./views/LogsView.vue'),
    },
    {
      path: '/joystick',
      name: 'joystick',
      component: () => import('./views/JoystickView.vue'),
    },
    {
      path: '/video',
      name: 'video',
      component: () => import('./views/VideoView.vue'),
    },
    {
      path: '/settings',
      name: 'settings',
      component: () => import('./views/SettingsView.vue'),
    },
  ],
})

const app = createApp(App)
app.use(router)
app.mount('#app')
