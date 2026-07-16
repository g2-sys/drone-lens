<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useWebSocket } from '@/composables/useWebSocket'
import { updateTelemetry, useTelemetry } from '@/composables/useTelemetry'
import ToastContainer from '@/components/controls/ToastContainer.vue'
import VideoPlayer from '@/components/video/VideoPlayer.vue'

const router = useRouter()
const route = useRoute()
const telemetry = useTelemetry()
const showMoreMenu = ref(false)

// Connect telemetry WebSocket
const { connected: wsConnected, connect } = useWebSocket({
  url: '/ws/telemetry',
  onMessage: (data) => {
    updateTelemetry(data)
  },
})

onMounted(() => {
  connect()
})

const mainTabs = [
  { name: 'fly', label: 'Fly', icon: 'fly' },
  { name: 'plan', label: 'Plan', icon: 'plan' },
  { name: 'params', label: 'Params', icon: 'params' },
]

const moreTabs = [
  { name: 'calibration', label: 'Calibration' },
  { name: 'fence', label: 'Fence' },
  { name: 'logs', label: 'Logs' },
  { name: 'joystick', label: 'Joystick' },
  { name: 'video', label: 'Video' },
  { name: 'settings', label: 'Settings' },
]

function navigateTo(name: string) {
  router.push({ name })
  showMoreMenu.value = false
}

function toggleMore() {
  showMoreMenu.value = !showMoreMenu.value
}

function closeMore() {
  showMoreMenu.value = false
}
</script>

<template>
  <div class="h-full flex flex-col relative" @click="closeMore">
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
      </div>
    </header>

    <!-- Main content area -->
    <main class="flex-1 overflow-hidden">
      <router-view />
    </main>

    <!-- Persistent, app-level video surface. Mounted once and never destroyed;
         teleports into the active view's <VideoSlot>. This is what keeps the
         camera stream alive across navigation. -->
    <VideoPlayer />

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
        v-for="tab in mainTabs"
        :key="tab.name"
        class="flex-1 flex flex-col items-center py-2 text-xs transition-colors"
        :class="route.name === tab.name ? 'text-drone-accent' : 'text-drone-muted'"
        @click.stop="navigateTo(tab.name)"
      >
        <svg class="w-5 h-5 mb-0.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <!-- Fly icon -->
          <path v-if="tab.icon === 'fly'" d="M12 2L2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5" />
          <!-- Plan icon -->
          <path v-if="tab.icon === 'plan'" d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z M12 7a3 3 0 1 0 0 6 3 3 0 0 0 0-6z" />
          <!-- Params icon -->
          <path v-if="tab.icon === 'params'" d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z" />
        </svg>
        <span>{{ tab.label }}</span>
      </button>

      <!-- More button -->
      <button
        class="flex-1 flex flex-col items-center py-2 text-xs transition-colors"
        :class="moreTabs.some(t => t.name === route.name) ? 'text-drone-accent' : 'text-drone-muted'"
        @click.stop="toggleMore"
      >
        <svg class="w-5 h-5 mb-0.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <line x1="3" y1="6" x2="21" y2="6" />
          <line x1="3" y1="12" x2="21" y2="12" />
          <line x1="3" y1="18" x2="21" y2="18" />
        </svg>
        <span>More</span>
      </button>

      <!-- More dropdown -->
      <div
        v-if="showMoreMenu"
        class="absolute bottom-full right-0 mb-1 mr-1 bg-drone-surface border border-drone-border rounded-lg shadow-xl overflow-hidden min-w-[160px] z-50"
        @click.stop
      >
        <button
          v-for="tab in moreTabs"
          :key="tab.name"
          class="w-full text-left px-4 py-3 text-sm hover:bg-drone-border/50 transition-colors"
          :class="route.name === tab.name ? 'text-drone-accent' : 'text-drone-text'"
          @click="navigateTo(tab.name)"
        >
          {{ tab.label }}
        </button>
      </div>
    </nav>
  </div>
</template>
