<script setup lang="ts">
import { ref, onMounted, onUnmounted, computed } from 'vue'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import { useBattery } from '@/composables/useBattery'

const api = useApi()
const toast = useToast()

// Battery voltage-bar max override (blank = auto-track peak).
const { overrideMax, peakVoltage, setOverrideMax } = useBattery()
function onOverrideInput(e: Event) {
  const raw = (e.target as HTMLInputElement).value.trim()
  setOverrideMax(raw === '' ? null : Number(raw))
}

interface CalStatus {
  cal_type: string
  state: string
  step: number
  total_steps: number
  position: string
  progress: number
  message: string
  compass_fitness: number[]
}

const status = ref<CalStatus>({
  cal_type: '', state: 'idle', step: 0, total_steps: 0,
  position: '', progress: 0, message: '', compass_fitness: [],
})

const calMode = ref<'accel' | 'compass' | 'level' | null>(null)
let ws: WebSocket | null = null
let pollTimer: ReturnType<typeof setInterval> | null = null

const isActive = computed(() => status.value.state === 'in_progress' || status.value.state === 'waiting_position')
const isComplete = computed(() => status.value.state === 'complete')
const isFailed = computed(() => status.value.state === 'failed')
const isIdle = computed(() => status.value.state === 'idle')

const accelPositions = ['Level', 'Left side', 'Right side', 'Nose down', 'Nose up', 'On back']
const accelIcons = ['\u2B06', '\u2B05', '\u27A1', '\u2B07', '\u2197', '\u21A9']

const currentPositionLabel = computed(() => {
  if (status.value.cal_type !== 'accel') return ''
  return accelPositions[status.value.step] || ''
})

function connectWS() {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const wsUrl = `${protocol}//${window.location.host}/api/calibration/ws`
  ws = new WebSocket(wsUrl)
  ws.onmessage = (event) => {
    try { status.value = JSON.parse(event.data) } catch { /* ignore */ }
  }
  ws.onclose = () => { if (isActive.value) startPolling() }
  ws.onerror = () => { startPolling() }
}

function startPolling() {
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    try { status.value = await api.get('/api/calibration/status') } catch { /* ignore */ }
  }, 200)
}

function stopPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

async function startAccelCal() {
  calMode.value = 'accel'
  try {
    await api.post('/api/calibration/accel/start')
    toast.info('Place vehicle level and confirm')
    connectWS()
  } catch (e: any) { toast.error(`Failed: ${e.message}`) }
}

async function startSimpleAccelCal() {
  calMode.value = 'accel'
  try {
    await api.post('/api/calibration/accel/simple')
    toast.info('Keep vehicle level...')
    connectWS()
  } catch (e: any) { toast.error(`Failed: ${e.message}`) }
}

async function startLevelCal() {
  calMode.value = 'level'
  try {
    await api.post('/api/calibration/level/start')
    toast.info('Keep vehicle level...')
    connectWS()
  } catch (e: any) { toast.error(`Failed: ${e.message}`) }
}

async function startCompassCal() {
  calMode.value = 'compass'
  try {
    await api.post('/api/calibration/compass/start')
    toast.info('Rotate vehicle in all orientations')
    connectWS()
  } catch (e: any) { toast.error(`Failed: ${e.message}`) }
}

async function confirmStep() {
  try { await api.post('/api/calibration/accel/confirm') } catch (e: any) { toast.error(`Confirm failed: ${e.message}`) }
}

async function acceptCompass() {
  try {
    await api.post('/api/calibration/compass/accept')
    toast.success('Compass calibration accepted')
  } catch (e: any) { toast.error(`Accept failed: ${e.message}`) }
}

async function cancelCal() {
  try {
    await api.post('/api/calibration/cancel')
    toast.info('Calibration cancelled')
    calMode.value = null
  } catch (e: any) { toast.error(`Cancel failed: ${e.message}`) }
}

function reset() {
  calMode.value = null
  status.value = { cal_type: '', state: 'idle', step: 0, total_steps: 0, position: '', progress: 0, message: '', compass_fitness: [] }
  stopPolling()
  ws?.close()
  ws = null
}

onMounted(() => {
  api.get('/api/calibration/status').then(s => {
    status.value = s
    if (s.state !== 'idle') {
      calMode.value = s.cal_type?.includes('compass') ? 'compass' : 'accel'
      connectWS()
    }
  }).catch(() => {})
})

onUnmounted(() => { stopPolling(); ws?.close() })
</script>

<template>
  <div class="h-full overflow-y-auto bg-drone-bg">
    <!-- Header -->
    <div class="px-4 py-3 border-b border-drone-border">
      <h1 class="text-lg font-bold text-drone-text">Sensor Calibration</h1>
      <p class="text-xs text-drone-muted mt-0.5">Calibrate accelerometer and compass sensors</p>
    </div>

    <!-- Menu (idle) -->
    <div v-if="isIdle && !calMode" class="p-4 space-y-3">
      <div class="bg-drone-surface border border-drone-border rounded-lg p-4">
        <h2 class="text-sm font-bold text-drone-text mb-1">Accelerometer</h2>
        <p class="text-xs text-drone-muted mb-3">Full 6-position calibration for accurate attitude</p>
        <div class="flex gap-2">
          <button class="flex-1 py-2 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="startAccelCal">Full Cal (6-pos)</button>
          <button class="flex-1 py-2 rounded-lg text-xs font-bold bg-drone-surface border border-drone-border text-drone-text" @click="startSimpleAccelCal">Simple (Level)</button>
        </div>
      </div>
      <div class="bg-drone-surface border border-drone-border rounded-lg p-4">
        <h2 class="text-sm font-bold text-drone-text mb-1">Level Horizon</h2>
        <p class="text-xs text-drone-muted mb-3">Re-level the horizon after accel calibration</p>
        <button class="w-full py-2 rounded-lg text-xs font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50" @click="startLevelCal">Calibrate Level</button>
      </div>
      <div class="bg-drone-surface border border-drone-border rounded-lg p-4">
        <h2 class="text-sm font-bold text-drone-text mb-1">Compass</h2>
        <p class="text-xs text-drone-muted mb-3">Rotate vehicle to calibrate magnetometer</p>
        <button class="w-full py-2 rounded-lg text-xs font-bold bg-blue-500/20 text-blue-400 border border-blue-500/50" @click="startCompassCal">Start Compass Cal</button>
      </div>
      <div class="bg-drone-surface border border-drone-border rounded-lg p-4">
        <h2 class="text-sm font-bold text-drone-text mb-1">Battery</h2>
        <p class="text-xs text-drone-muted mb-3">Max voltage for the top-bar battery gauge</p>
        <label class="text-xs text-drone-muted block mb-1">Max Voltage (V)</label>
        <input
          type="number" step="0.1" min="3" max="60" placeholder="Auto"
          :value="overrideMax ?? ''"
          class="w-full bg-drone-bg border border-drone-border rounded px-2 py-1.5 text-xs text-drone-text"
          @input="onOverrideInput"
        />
        <p class="text-[10px] text-drone-muted mt-1">Blank = auto-track peak (currently {{ peakVoltage.toFixed(1) }} V)</p>
      </div>
    </div>

    <!-- Active calibration -->
    <div v-if="isActive" class="p-4">
      <!-- Accel wizard -->
      <div v-if="calMode === 'accel'" class="space-y-4">
        <h2 class="text-sm font-bold text-center text-drone-text">Accelerometer Calibration</h2>
        <div class="grid grid-cols-3 gap-2">
          <div
            v-for="(pos, i) in accelPositions" :key="i"
            class="flex flex-col items-center p-2 rounded-lg border text-center"
            :class="i < status.step ? 'border-green-500/50 bg-green-500/10 text-green-400' : i === status.step ? 'border-drone-accent bg-drone-accent/10 text-drone-accent' : 'border-drone-border text-drone-muted'"
          >
            <span class="text-lg mb-1">{{ accelIcons[i] }}</span>
            <span class="text-[10px] font-bold">{{ pos }}</span>
            <span v-if="i < status.step" class="text-[10px]">Done</span>
          </div>
        </div>
        <div v-if="status.state === 'waiting_position'" class="text-center bg-drone-accent/10 border border-drone-accent/50 rounded-lg p-4">
          <p class="text-sm font-bold text-drone-accent mb-2">Place vehicle: {{ currentPositionLabel }}</p>
          <button class="px-6 py-2 rounded-lg text-sm font-bold bg-drone-accent text-white" @click="confirmStep">Confirm Position</button>
        </div>
        <div v-if="status.state === 'in_progress'" class="text-center">
          <div class="animate-pulse text-drone-accent text-sm font-bold">{{ status.message || 'Calibrating...' }}</div>
        </div>
        <p class="text-xs text-center text-drone-muted">Step {{ status.step + 1 }} / {{ status.total_steps }}</p>
      </div>

      <!-- Compass wizard -->
      <div v-if="calMode === 'compass'" class="space-y-4">
        <h2 class="text-sm font-bold text-center text-drone-text">Compass Calibration</h2>
        <div class="flex justify-center">
          <div class="relative w-32 h-32">
            <svg class="w-32 h-32 -rotate-90" viewBox="0 0 128 128">
              <circle cx="64" cy="64" r="56" stroke-width="8" stroke="#2a2d3a" fill="none" />
              <circle cx="64" cy="64" r="56" stroke-width="8" stroke="#3b82f6" fill="none" stroke-linecap="round"
                :stroke-dasharray="352" :stroke-dashoffset="352 - (352 * status.progress / 100)" class="transition-all duration-300" />
            </svg>
            <div class="absolute inset-0 flex items-center justify-center">
              <span class="text-2xl font-bold text-blue-400">{{ Math.round(status.progress) }}%</span>
            </div>
          </div>
        </div>
        <p class="text-sm text-center text-drone-muted">{{ status.message || 'Rotate vehicle slowly in all orientations...' }}</p>
        <div class="bg-drone-surface border border-drone-border rounded-lg p-3 text-xs text-drone-muted">
          <p class="font-bold mb-1">Tips:</p>
          <ul class="list-disc list-inside space-y-0.5">
            <li>Rotate vehicle slowly around all 3 axes</li>
            <li>Move away from metal objects and electronics</li>
            <li>Keep rotating until progress reaches 100%</li>
          </ul>
        </div>
      </div>

      <!-- Level -->
      <div v-if="calMode === 'level'" class="space-y-4">
        <h2 class="text-sm font-bold text-center text-drone-text">Level Horizon</h2>
        <div class="animate-pulse text-center text-drone-accent text-sm font-bold py-8">
          {{ status.message || 'Keep vehicle level...' }}
        </div>
      </div>

      <button class="w-full mt-4 py-2 rounded-lg text-xs font-bold text-drone-danger border border-drone-danger/30" @click="cancelCal">Cancel Calibration</button>
    </div>

    <!-- Complete / Failed -->
    <div v-if="isComplete || isFailed" class="p-4 text-center">
      <div class="w-16 h-16 mx-auto mb-4 rounded-full flex items-center justify-center text-3xl"
        :class="isComplete ? 'bg-green-500/20 text-green-400' : 'bg-red-500/20 text-red-400'">
        {{ isComplete ? '\u2713' : '\u2717' }}
      </div>
      <h2 class="text-lg font-bold mb-1" :class="isComplete ? 'text-green-400' : 'text-red-400'">
        {{ isComplete ? 'Calibration Complete' : 'Calibration Failed' }}
      </h2>
      <p class="text-sm text-drone-muted mb-2">{{ status.message }}</p>
      <div v-if="isComplete && status.compass_fitness.length > 0" class="mb-4">
        <p class="text-xs text-drone-muted">Compass fitness:</p>
        <p v-for="(f, i) in status.compass_fitness" :key="i" class="text-xs text-drone-text">
          Compass {{ i + 1 }}: {{ f.toFixed(4) }}
        </p>
      </div>
      <div class="flex gap-2">
        <button v-if="isComplete && calMode === 'compass'" class="flex-1 py-2 rounded-lg text-xs font-bold bg-green-500/20 text-green-400 border border-green-500/50" @click="acceptCompass">Accept</button>
        <button class="flex-1 py-2 rounded-lg text-xs font-bold bg-drone-surface border border-drone-border text-drone-text" @click="reset">Done</button>
      </div>
    </div>
  </div>
</template>
