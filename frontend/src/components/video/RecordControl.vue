<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'

interface CameraState {
  yaw: number
  pitch: number
  roll: number
  zoom: number
  fov_h: number
  fov_v: number
}

interface RecorderStatus {
  enabled: boolean
  recording: boolean
  trigger: string | null
  armed: boolean
  current_file: string | null
  rows: number
  duration_s: number
  imu_rate_hz: number
  imu_rate_target: number
  gps_time_locked: boolean
  video: boolean
  camera: CameraState
}

const api = useApi()
const toast = useToast()

const s = ref<RecorderStatus | null>(null)
const busy = ref(false)
let poll: ReturnType<typeof setInterval> | null = null

const available = computed(() => !!s.value?.enabled)
const recording = computed(() => !!s.value?.recording)
// Recording auto-started by ARM can't be stopped by hand (disarm owns it).
const armLocked = computed(() => recording.value && s.value?.trigger === 'arm')

const btnLabel = computed(() =>
  !available.value ? 'UNAVAILABLE' : recording.value ? 'STOP REC' : 'RECORD',
)
const btnClass = computed(() => {
  if (!available.value || armLocked.value)
    return 'bg-drone-surface border-drone-border text-drone-muted opacity-50 cursor-not-allowed'
  if (recording.value) return 'bg-drone-danger/20 border-drone-danger text-drone-danger'
  return 'bg-drone-accent/20 border-drone-accent/50 text-drone-accent'
})

// IMU running well below target => link can't sustain the rate.
const imuLow = computed(
  () => recording.value && s.value != null && s.value.imu_rate_hz < s.value.imu_rate_target * 0.8,
)

const fmt = (v?: number) => (v ?? 0).toFixed(1)

async function refresh() {
  try {
    s.value = await api.get<RecorderStatus>('/api/recorder/status')
  } catch {
    /* backend momentarily unreachable — keep last known state */
  }
}

async function toggle() {
  const cur = s.value
  if (busy.value || !cur || !cur.enabled || armLocked.value) return
  busy.value = true
  try {
    const resp = await api.post<RecorderStatus>(
      cur.recording ? '/api/recorder/stop' : '/api/recorder/start',
    )
    s.value = resp
    toast.info(resp.recording ? 'Recording started' : 'Recording stopped')
  } catch (e: any) {
    toast.error(`Recorder: ${e.message}`)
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
    <span class="text-[10px] text-drone-muted font-bold shrink-0">RECORDER</span>

    <button
      class="px-4 py-2 rounded-lg text-xs font-bold border transition-colors shrink-0"
      :class="btnClass"
      :disabled="!available || busy || armLocked"
      @click="toggle"
    >
      {{ btnLabel }}
    </button>

    <!-- Live status -->
    <div class="flex items-center gap-3 text-[10px] font-bold flex-1 min-w-0 overflow-hidden">
      <!-- recording lamp -->
      <span v-if="recording" class="flex items-center gap-1 text-drone-danger">
        <span class="w-2 h-2 rounded-full bg-drone-danger animate-pulse" />REC
        <span class="text-drone-muted">{{ s?.duration_s?.toFixed(0) }}s</span>
      </span>

      <!-- IMU rate -->
      <span v-if="recording" :class="imuLow ? 'text-drone-danger' : 'text-drone-muted'">
        IMU {{ fmt(s?.imu_rate_hz) }}/{{ s?.imu_rate_target }}Hz
      </span>

      <!-- GPS time lock -->
      <span :class="s?.gps_time_locked ? 'text-drone-success' : 'text-drone-muted'">
        {{ s?.gps_time_locked ? 'GPS-TIME' : 'NO GPS TIME' }}
      </span>

      <!-- video -->
      <span v-if="recording && s?.video" class="text-drone-success">VIDEO</span>

      <!-- camera FOV / angles -->
      <span class="text-drone-muted truncate">
        FOV {{ fmt(s?.camera?.fov_h) }}° · z{{ fmt(s?.camera?.zoom) }}
      </span>

      <!-- auto (arm) hint -->
      <span v-if="armLocked" class="text-drone-warning">AUTO (ARM)</span>
    </div>
  </div>
</template>
