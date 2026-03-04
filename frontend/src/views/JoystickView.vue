<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useToast } from '@/composables/useToast'
import nipplejs from 'nipplejs'

const telemetry = useTelemetry()
const toast = useToast()

const leftStickZone = ref<HTMLElement | null>(null)
const rightStickZone = ref<HTMLElement | null>(null)
const enabled = ref(false)

const axes = ref({ roll: 0, pitch: 0, throttle: 0, yaw: 0 })

let leftJoystick: ReturnType<typeof nipplejs.create> | null = null
let rightJoystick: ReturnType<typeof nipplejs.create> | null = null
let ws: WebSocket | null = null
let sendInterval: ReturnType<typeof setInterval> | null = null

function connectWS() {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  ws = new WebSocket(`${protocol}//${window.location.host}/ws/telemetry`)
}

function sendAxes() {
  if (!ws || ws.readyState !== WebSocket.OPEN || !enabled.value) return
  ws.send(JSON.stringify({
    type: 'joystick',
    roll: axes.value.roll,
    pitch: axes.value.pitch,
    throttle: axes.value.throttle,
    yaw: axes.value.yaw,
  }))
}

function toggleEnabled() {
  enabled.value = !enabled.value
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: enabled.value ? 'joystick_enable' : 'joystick_disable' }))
  }
  if (enabled.value) {
    toast.warning('RC Override ENABLED \u2014 Physical RC has priority')
  } else {
    toast.info('RC Override disabled')
    axes.value = { roll: 0, pitch: 0, throttle: 0, yaw: 0 }
  }
}

function initJoysticks() {
  if (!leftStickZone.value || !rightStickZone.value) return

  leftJoystick = nipplejs.create({
    zone: leftStickZone.value,
    mode: 'static',
    position: { left: '50%', top: '50%' },
    color: '#f59e0b',
    size: 120,
    restOpacity: 0.7,
  })
  leftJoystick.on('move', (_evt: any, data: any) => {
    if (!enabled.value) return
    const force = Math.min(data.force, 1.0)
    const angle = data.angle.radian
    axes.value.yaw = Math.cos(angle) * force
    axes.value.throttle = Math.sin(angle) * force
  })
  leftJoystick.on('end', () => { axes.value.yaw = 0; axes.value.throttle = 0 })

  rightJoystick = nipplejs.create({
    zone: rightStickZone.value,
    mode: 'static',
    position: { left: '50%', top: '50%' },
    color: '#3b82f6',
    size: 120,
    restOpacity: 0.7,
  })
  rightJoystick.on('move', (_evt: any, data: any) => {
    if (!enabled.value) return
    const force = Math.min(data.force, 1.0)
    const angle = data.angle.radian
    axes.value.roll = Math.cos(angle) * force
    axes.value.pitch = Math.sin(angle) * force
  })
  rightJoystick.on('end', () => { axes.value.roll = 0; axes.value.pitch = 0 })
}

onMounted(() => {
  connectWS()
  setTimeout(initJoysticks, 100)
  sendInterval = setInterval(sendAxes, 50)
})

onUnmounted(() => {
  if (sendInterval) clearInterval(sendInterval)
  if (enabled.value && ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify({ type: 'joystick_disable' }))
  }
  leftJoystick?.destroy()
  rightJoystick?.destroy()
  ws?.close()
})
</script>

<template>
  <div class="h-full flex flex-col bg-drone-bg select-none">
    <!-- Header -->
    <div class="shrink-0 px-4 py-2 border-b border-drone-border flex items-center justify-between">
      <div>
        <h1 class="text-sm font-bold text-drone-text">Virtual Joystick</h1>
        <p class="text-[10px] text-drone-muted">Mode: {{ telemetry.mode }} &middot; {{ telemetry.armed ? 'ARMED' : 'DISARMED' }}</p>
      </div>
      <button
        class="px-4 py-1.5 rounded-lg text-xs font-bold"
        :class="enabled ? 'bg-red-500 text-white animate-pulse' : 'bg-green-500/20 text-green-400 border border-green-500/50'"
        @click="toggleEnabled"
      >{{ enabled ? 'OVERRIDE ON' : 'Enable Override' }}</button>
    </div>

    <!-- Axes readout -->
    <div class="shrink-0 px-4 py-1.5 border-b border-drone-border/50 flex items-center justify-center gap-4 text-[10px] font-mono text-drone-muted">
      <span>T: {{ axes.throttle.toFixed(2) }}</span>
      <span>Y: {{ axes.yaw.toFixed(2) }}</span>
      <span>R: {{ axes.roll.toFixed(2) }}</span>
      <span>P: {{ axes.pitch.toFixed(2) }}</span>
    </div>

    <!-- Joystick area -->
    <div class="flex-1 flex items-center justify-center gap-4 px-4 py-4">
      <div class="flex-1 flex flex-col items-center">
        <span class="text-[10px] text-drone-muted mb-2 font-bold">THROTTLE / YAW</span>
        <div ref="leftStickZone" class="relative w-full aspect-square max-w-[200px] bg-drone-surface/50 rounded-full border border-drone-border/50">
          <div class="absolute inset-0 flex items-center justify-center pointer-events-none"><div class="w-full h-px bg-drone-border/30" /></div>
          <div class="absolute inset-0 flex items-center justify-center pointer-events-none"><div class="h-full w-px bg-drone-border/30" /></div>
        </div>
      </div>
      <div class="flex-1 flex flex-col items-center">
        <span class="text-[10px] text-drone-muted mb-2 font-bold">ROLL / PITCH</span>
        <div ref="rightStickZone" class="relative w-full aspect-square max-w-[200px] bg-drone-surface/50 rounded-full border border-drone-border/50">
          <div class="absolute inset-0 flex items-center justify-center pointer-events-none"><div class="w-full h-px bg-drone-border/30" /></div>
          <div class="absolute inset-0 flex items-center justify-center pointer-events-none"><div class="h-full w-px bg-drone-border/30" /></div>
        </div>
      </div>
    </div>

    <!-- Safety note -->
    <div class="shrink-0 px-4 py-2 bg-drone-surface border-t border-drone-border">
      <p class="text-[10px] text-drone-muted text-center">
        {{ enabled ? 'RC Override active \u2014 Physical RC always has priority.' : 'Virtual joystick sends RC_CHANNELS_OVERRIDE. Physical RC transmitter always takes priority.' }}
      </p>
    </div>
  </div>
</template>
