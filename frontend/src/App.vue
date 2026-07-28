<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useWebSocket } from '@/composables/useWebSocket'
import { updateTelemetry, setLinkLatency, useTelemetry } from '@/composables/useTelemetry'
import { useTheme } from '@/composables/useTheme'
import ToastContainer from '@/components/controls/ToastContainer.vue'

const router = useRouter()
const route = useRoute()
const telemetry = useTelemetry()
const { theme, toggle: toggleTheme } = useTheme()

// Connect telemetry WebSocket
const { connected: wsConnected, connect, send } = useWebSocket({
  url: '/ws/telemetry',
  onMessage: (data) => {
    // Latency probe reply — not vehicle state.
    if (data.type === 'pong') {
      if (typeof data.t === 'number') setLinkLatency(Date.now() - data.t)
      return
    }
    updateTelemetry(data)
  },
})

// Measure link round-trip latency once a second.
let pingTimer: ReturnType<typeof setInterval> | null = null

onMounted(() => {
  connect()
  pingTimer = setInterval(() => {
    if (wsConnected.value) send({ type: 'ping', t: Date.now() })
    else setLinkLatency(-1)
  }, 1000)
})
onUnmounted(() => {
  if (pingTimer) clearInterval(pingTimer)
})

const tabs = [
  { name: 'fly', label: 'Fly', icon: 'fly' },
  { name: 'plan', label: 'Plan', icon: 'plan' },
  { name: 'logs', label: 'Logs', icon: 'logs' },
  { name: 'settings', label: 'Settings', icon: 'settings' },
]

function navigateTo(name: string) {
  router.push({ name })
}
</script>

<template>
  <div class="h-full flex flex-col relative">
    <!-- Toast notifications -->
    <ToastContainer />

    <!-- Status bar -->
    <header class="flex items-center justify-between px-3 py-1.5 bg-drone-surface border-b border-drone-border text-xs shrink-0">
      <div class="flex items-center gap-2">
        <span
          class="w-2 h-2 rounded-full"
          :class="telemetry.connected ? 'bg-drone-success' : 'bg-drone-danger'"
        />
        <span class="font-medium">{{ telemetry.connected ? 'CONNECTED' : 'DISCONNECTED' }}</span>
      </div>
      <div class="flex items-center gap-3">
        <span
          class="px-2 py-0.5 rounded text-xs font-bold"
          :class="telemetry.armed ? 'bg-drone-danger/20 text-drone-danger' : 'bg-drone-muted/20 text-drone-muted'"
        >
          {{ telemetry.mode }}
        </span>
        <span v-if="telemetry.remaining >= 0" class="flex items-center gap-1">
          <span :class="telemetry.remaining < 20 ? 'text-drone-danger' : telemetry.remaining < 40 ? 'text-drone-warning' : 'text-drone-success'">
            {{ telemetry.remaining }}%
          </span>
        </span>
        <span class="text-drone-muted">
          {{ telemetry.satellites }}sat
        </span>
        <!-- Light/dark toggle -->
        <button
          class="text-drone-muted hover:text-drone-text"
          :aria-label="theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'"
          @click="toggleTheme"
        >
          <svg v-if="theme === 'dark'" class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
          </svg>
          <svg v-else class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
          </svg>
        </button>
      </div>
    </header>

    <!-- Main content area -->
    <main class="flex-1 overflow-hidden">
      <router-view />
    </main>

    <!-- Disconnected overlay -->
    <div
      v-if="!wsConnected"
      class="absolute top-8 left-0 right-0 z-[2000] flex justify-center pointer-events-none"
    >
      <div class="bg-drone-danger/90 text-white text-xs font-bold px-4 py-1.5 rounded-b-lg animate-pulse">
        DISCONNECTED — Reconnecting...
      </div>
    </div>

    <!-- Bottom tab bar -->
    <nav class="flex items-center bg-drone-surface border-t border-drone-border shrink-0 relative">
      <button
        v-for="tab in tabs"
        :key="tab.name"
        class="flex-1 flex flex-col items-center py-2 text-xs transition-colors"
        :class="route.name === tab.name ? 'text-drone-accent' : 'text-drone-muted'"
        @click="navigateTo(tab.name)"
      >
        <svg class="w-5 h-5 mb-0.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <!-- Fly icon (quadcopter) -->
          <path v-if="tab.icon === 'fly'" d="M5 5 19 19M19 5 5 19M1.8 5a3.2 3.2 0 1 0 6.4 0a3.2 3.2 0 1 0-6.4 0M15.8 5a3.2 3.2 0 1 0 6.4 0a3.2 3.2 0 1 0-6.4 0M1.8 19a3.2 3.2 0 1 0 6.4 0a3.2 3.2 0 1 0-6.4 0M15.8 19a3.2 3.2 0 1 0 6.4 0a3.2 3.2 0 1 0-6.4 0" stroke-linejoin="round" />
          <!-- Plan icon (pin) -->
          <path v-else-if="tab.icon === 'plan'" d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z M12 7a3 3 0 1 0 0 6 3 3 0 0 0 0-6z" />
          <!-- Logs icon (folder) -->
          <path v-else-if="tab.icon === 'logs'" d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z" />
          <!-- Settings icon (gear) -->
          <path v-else-if="tab.icon === 'settings'" d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z" />
        </svg>
        <span>{{ tab.label }}</span>
      </button>
    </nav>
  </div>
</template>
