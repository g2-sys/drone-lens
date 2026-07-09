<script setup lang="ts">
import { ref, onMounted, onUnmounted } from 'vue'
import nipplejs from 'nipplejs'

const stickZone = ref<HTMLElement | null>(null)
const connected = ref(false)
const axes = ref({ yaw: 0, pitch: 0 })

let joystick: ReturnType<typeof nipplejs.create> | null = null
let ws: WebSocket | null = null
let sendInterval: ReturnType<typeof setInterval> | null = null
let zoomInterval: ReturnType<typeof setInterval> | null = null

const SPEED = 60

function connectWS() {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  ws = new WebSocket(`${protocol}//${window.location.host}/ws/gimbal`)
  ws.onopen = () => { connected.value = true }
  ws.onclose = () => { connected.value = false }
  ws.onerror = () => { connected.value = false }
}

function send(action: string, data: Record<string, number> = {}) {
  if (!ws || ws.readyState !== WebSocket.OPEN) return
  ws.send(JSON.stringify({ action, ...data }))
}

function sendMove() {
  send('move', { yaw: Math.round(axes.value.yaw), pitch: Math.round(axes.value.pitch) })
}

function initJoystick() {
  if (!stickZone.value) return

  joystick = nipplejs.create({
    zone: stickZone.value,
    mode: 'static',
    position: { left: '50%', top: '50%' },
    color: '#22d3ee',
    size: 120,
    restOpacity: 0.7,
  })
  joystick.on('move', (_evt: any, data: any) => {
    const force = Math.min(data.force, 1.0)
    const angle = data.angle.radian
    axes.value.yaw = Math.cos(angle) * force * SPEED
    axes.value.pitch = Math.sin(angle) * force * SPEED
  })
  joystick.on('end', () => {
    axes.value.yaw = 0
    axes.value.pitch = 0
    sendMove()
  })
}

function startZoom(direction: number) {
  send('zoom', { direction })
  zoomInterval = setInterval(() => send('zoom', { direction }), 200)
}

function stopZoom() {
  if (zoomInterval) {
    clearInterval(zoomInterval)
    zoomInterval = null
  }
  send('zoom', { direction: 0 })
}

function center() {
  send('center')
}

function photo() {
  send('photo')
}

onMounted(() => {
  connectWS()
  setTimeout(initJoystick, 100)
  sendInterval = setInterval(sendMove, 100)
})

onUnmounted(() => {
  if (sendInterval) clearInterval(sendInterval)
  if (zoomInterval) clearInterval(zoomInterval)
  joystick?.destroy()
  ws?.close()
})
</script>

<template>
  <div class="flex items-center gap-4 px-4 py-3 select-none">
    <!-- Gimbal stick -->
    <div class="flex flex-col items-center">
      <span class="text-[10px] text-drone-muted mb-1 font-bold">GIMBAL</span>
      <div
        ref="stickZone"
        class="relative w-[120px] h-[120px] bg-drone-surface/50 rounded-full border border-drone-border/50"
      >
        <div class="absolute inset-0 flex items-center justify-center pointer-events-none"><div class="w-full h-px bg-drone-border/30" /></div>
        <div class="absolute inset-0 flex items-center justify-center pointer-events-none"><div class="h-full w-px bg-drone-border/30" /></div>
      </div>
    </div>

    <!-- Action buttons -->
    <div class="flex-1 grid grid-cols-2 gap-2">
      <button
        class="py-2 rounded-lg text-xs font-bold bg-drone-surface border border-drone-border text-drone-text"
        @mousedown="startZoom(1)" @mouseup="stopZoom" @mouseleave="stopZoom"
        @touchstart.prevent="startZoom(1)" @touchend.prevent="stopZoom"
      >
        ZOOM IN
      </button>
      <button
        class="py-2 rounded-lg text-xs font-bold bg-drone-surface border border-drone-border text-drone-text"
        @mousedown="startZoom(-1)" @mouseup="stopZoom" @mouseleave="stopZoom"
        @touchstart.prevent="startZoom(-1)" @touchend.prevent="stopZoom"
      >
        ZOOM OUT
      </button>
      <button
        class="py-2 rounded-lg text-xs font-bold bg-drone-surface border border-drone-border text-drone-text"
        @click="center"
      >
        CENTER
      </button>
      <button
        class="py-2 rounded-lg text-xs font-bold bg-drone-accent/20 border border-drone-accent/50 text-drone-accent"
        @click="photo"
      >
        PHOTO
      </button>
    </div>

    <!-- Connection indicator -->
    <span
      class="w-2 h-2 rounded-full shrink-0"
      :class="connected ? 'bg-drone-success' : 'bg-drone-danger'"
    />
  </div>
</template>
