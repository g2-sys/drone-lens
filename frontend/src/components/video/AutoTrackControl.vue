<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'

interface TrackStatus {
  enabled: boolean
  engaged: boolean
  connected: boolean
  tracking: boolean
  centered: boolean
  err_pan_deg: number
  err_tilt_deg: number
  box_age_ms: number | null
  near_yaw_stop: boolean
  pitch_clamped: boolean
  error?: string
}

const api = useApi()
const toast = useToast()

const s = ref<TrackStatus | null>(null)
const busy = ref(false)
let poll: ReturnType<typeof setInterval> | null = null

// The feature is usable only when the backend service is enabled in config.
const available = computed(() => !!s.value?.enabled && !s.value?.error)
const engaged = computed(() => !!s.value?.engaged)

const btnLabel = computed(() => (!available.value ? 'UNAVAILABLE' : engaged.value ? 'DISENGAGE' : 'ENGAGE'))
const btnClass = computed(() => {
  if (!available.value) return 'bg-drone-surface border-drone-border text-drone-muted opacity-50 cursor-not-allowed'
  if (engaged.value) return 'bg-drone-danger/20 border-drone-danger text-drone-danger'
  return 'bg-drone-accent/20 border-drone-accent/50 text-drone-accent'
})

const fmt = (v?: number) => (v ?? 0).toFixed(1)

async function refresh() {
  try {
    s.value = await api.get<TrackStatus>('/api/tracking/status')
  } catch {
    /* backend momentarily unreachable — keep last known state */
  }
}

async function toggle() {
  const cur = s.value
  if (busy.value || !cur || !cur.enabled) return
  busy.value = true
  try {
    const resp = await api.post<TrackStatus>(cur.engaged ? '/api/tracking/disable' : '/api/tracking/enable')
    if (resp?.error) toast.error(`Auto-track: ${resp.error}`)
    else {
      s.value = resp
      toast.info(resp.engaged ? 'Auto-track engaged' : 'Auto-track disengaged')
    }
  } catch (e: any) {
    toast.error(`Auto-track: ${e.message}`)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  refresh()
  poll = setInterval(refresh, 700)
})
onUnmounted(() => {
  if (poll) clearInterval(poll)
})
</script>

<template>
  <div class="flex items-center gap-3 px-4 py-2 select-none">
    <span class="text-[10px] text-drone-muted font-bold shrink-0">AUTO-TRACK</span>

    <button
      class="px-4 py-2 rounded-lg text-xs font-bold border transition-colors shrink-0"
      :class="btnClass"
      :disabled="!available || busy"
      @click="toggle"
    >
      {{ btnLabel }}
    </button>

    <!-- Live status -->
    <div class="flex items-center gap-3 text-[10px] font-bold flex-1 min-w-0 overflow-hidden">
      <!-- engaged lamp -->
      <span v-if="engaged" class="flex items-center gap-1 text-drone-success">
        <span class="w-2 h-2 rounded-full bg-drone-success animate-pulse" />ON
      </span>

      <!-- feed connection -->
      <span class="flex items-center gap-1">
        <span class="w-2 h-2 rounded-full" :class="s?.connected ? 'bg-drone-success' : 'bg-drone-danger'" />
        <span class="text-drone-muted">FEED</span>
      </span>

      <!-- target lock -->
      <span :class="s?.tracking ? 'text-drone-success' : 'text-drone-muted'">
        {{ s?.tracking ? 'TARGET' : 'NO TARGET' }}
      </span>

      <!-- centering error while actively tracking -->
      <span v-if="engaged && s?.tracking" :class="s?.centered ? 'text-drone-success' : 'text-drone-accent'">
        {{ s?.centered ? 'CENTERED' : `err ${fmt(s?.err_pan_deg)}° / ${fmt(s?.err_tilt_deg)}°` }}
      </span>

      <!-- gimbal near a mechanical limit -->
      <span v-if="s?.near_yaw_stop || s?.pitch_clamped" class="text-drone-danger">LIMIT</span>
    </div>
  </div>
</template>
