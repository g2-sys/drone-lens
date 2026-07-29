<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import nipplejs from 'nipplejs'
import { useGimbalKeyboard } from '@/composables/useGimbalKeyboard'

const { enabled: keyboardEnabled } = useGimbalKeyboard()

const props = withDefaults(defineProps<{
  // Compact layout for the lower-right corner of the Fly view: a smaller stick,
  // zoom +/-, center + look-down, and a live angle readout.
  compact?: boolean
  // Bumped by the parent after the panel is moved/resized. nipplejs caches the
  // stick's center at creation, so we recreate the stick on change.
  reinitKey?: number
}>(), {
  compact: false,
  reinitKey: 0,
})

const stickZone = ref<HTMLElement | null>(null)
const connected = ref(false)
const axes = ref({ yaw: 0, pitch: 0 })

// Latest gimbal attitude (deg) relative to center = (0,0), pushed by the backend
// over /ws/gimbal. Null until the first attitude frame arrives (shows "--").
const attitude = ref<{ yaw: number; pitch: number } | null>(null)

function angleLabel(v: number | undefined): string {
  if (v === undefined) return '--'
  const r = Math.round(v)
  return `${r >= 0 ? '+' : ''}${r}°`
}
const pitchLabel = computed(() => angleLabel(attitude.value?.pitch))
const yawLabel = computed(() => angleLabel(attitude.value?.yaw))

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
  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data)
      if (msg.type === 'attitude') {
        attitude.value = { yaw: msg.yaw, pitch: msg.pitch }
      }
    } catch {
      // ignore malformed frames
    }
  }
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

  // Re-init safe: nipplejs caches the zone position at creation, so drop any
  // existing instance before recreating (after the panel was moved/scaled).
  joystick?.destroy()

  joystick = nipplejs.create({
    zone: stickZone.value,
    mode: 'static',
    position: { left: '50%', top: '50%' },
    color: '#22d3ee',
    size: props.compact ? 90 : 120,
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

// Recreate the stick after the parent reports a move/scale so its center tracks
// the panel's new position/size.
watch(() => props.reinitKey, () => initJoystick())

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

// Snap the gimbal to straight down (nadir). Backend support lands in Stage 3.
function lookDown() {
  send('look_down')
}

function photo() {
  send('photo')
}

// --- Keyboard control (arrow keys pan/tilt, '=' zoom in, '-' zoom out) --------
// Opt-in via Settings. Reuses the same axes/zoom plumbing as the on-screen stick.
const ARROWS: Record<string, 'left' | 'right' | 'up' | 'down'> = {
  ArrowLeft: 'left',
  ArrowRight: 'right',
  ArrowUp: 'up',
  ArrowDown: 'down',
}
const pressedDirs = new Set<'left' | 'right' | 'up' | 'down'>()
let zoomKey: string | null = null

function recomputeAxes() {
  axes.value.yaw = (pressedDirs.has('right') ? SPEED : 0) + (pressedDirs.has('left') ? -SPEED : 0)
  axes.value.pitch = (pressedDirs.has('up') ? SPEED : 0) + (pressedDirs.has('down') ? -SPEED : 0)
}

function isTextTarget(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null
  if (!t) return false
  return t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable
}

function onKeyDown(e: KeyboardEvent) {
  if (!keyboardEnabled.value || e.repeat || isTextTarget(e)) return

  const dir = ARROWS[e.key]
  if (dir) {
    e.preventDefault()
    pressedDirs.add(dir)
    recomputeAxes()
    sendMove()
    return
  }

  if (e.key === '=' || e.key === '+' || e.key === '-' || e.key === '_') {
    e.preventDefault()
    if (zoomKey) return // already zooming in some direction
    zoomKey = e.key
    startZoom(e.key === '-' || e.key === '_' ? -1 : 1)
  }
}

function onKeyUp(e: KeyboardEvent) {
  const dir = ARROWS[e.key]
  if (dir) {
    if (pressedDirs.delete(dir)) {
      recomputeAxes()
      sendMove()
    }
    return
  }

  if (e.key === zoomKey) {
    zoomKey = null
    stopZoom()
  }
}

// Stop the gimbal immediately if the feature is switched off mid-press.
watch(keyboardEnabled, (on) => {
  if (on) return
  pressedDirs.clear()
  recomputeAxes()
  sendMove()
  if (zoomKey) {
    zoomKey = null
    stopZoom()
  }
})

onMounted(() => {
  connectWS()
  setTimeout(initJoystick, 100)
  sendInterval = setInterval(sendMove, 100)
  window.addEventListener('keydown', onKeyDown)
  window.addEventListener('keyup', onKeyUp)
})

onUnmounted(() => {
  if (sendInterval) clearInterval(sendInterval)
  if (zoomInterval) clearInterval(zoomInterval)
  window.removeEventListener('keydown', onKeyDown)
  window.removeEventListener('keyup', onKeyUp)
  joystick?.destroy()
  ws?.close()
})
</script>

<template>
  <!-- Compact corner cluster: angle readout + connection, mini stick, zoom, center, look-down -->
  <div v-if="props.compact" class="flex flex-col items-center gap-1.5 p-1.5 select-none w-[110px]">
    <!-- Angle indicator (pitch up/down, yaw left/right; center = 0,0) -->
    <div class="self-stretch flex items-center justify-between px-1 py-0.5 rounded bg-drone-surface/60 border border-drone-border/40 font-mono text-[10px] leading-none text-drone-text">
      <span class="flex items-center gap-0.5" title="Pitch (up/down)">
        <!-- Up/down double arrow -->
        <svg class="w-3 h-3 text-drone-muted" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 4v16M8 8l4-4 4 4M8 16l4 4 4-4" />
        </svg>
        {{ pitchLabel }}
      </span>
      <span class="flex items-center gap-0.5" title="Yaw (left/right)">
        <!-- Left/right double arrow -->
        <svg class="w-3 h-3 text-drone-muted" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M4 12h16M8 8l-4 4 4 4M16 8l4 4-4 4" />
        </svg>
        {{ yawLabel }}
      </span>
    </div>

    <!-- Connection status (under the angle display) -->
    <span
      class="w-2 h-2 rounded-full shrink-0"
      :class="connected ? 'bg-drone-success' : 'bg-drone-danger'"
      :title="connected ? 'Gimbal connected' : 'Gimbal disconnected'"
    />

    <!-- Mini stick (unchanged size) -->
    <div
      ref="stickZone"
      data-nodrag
      class="relative w-[90px] h-[90px] bg-drone-surface/50 rounded-full border border-drone-border/50"
    >
      <div class="absolute inset-0 flex items-center justify-center pointer-events-none"><div class="w-full h-px bg-drone-border/30" /></div>
      <div class="absolute inset-0 flex items-center justify-center pointer-events-none"><div class="h-full w-px bg-drone-border/30" /></div>
    </div>

    <!-- Zoom row (compact) -->
    <div class="flex gap-1 self-stretch">
      <button
        data-nodrag
        class="flex-1 py-1 rounded-md text-sm font-bold bg-drone-surface border border-drone-border text-drone-text leading-none"
        @mousedown="startZoom(1)" @mouseup="stopZoom" @mouseleave="stopZoom"
        @touchstart.prevent="startZoom(1)" @touchend.prevent="stopZoom"
      >
        +
      </button>
      <button
        data-nodrag
        class="flex-1 py-1 rounded-md text-sm font-bold bg-drone-surface border border-drone-border text-drone-text leading-none"
        @mousedown="startZoom(-1)" @mouseup="stopZoom" @mouseleave="stopZoom"
        @touchstart.prevent="startZoom(-1)" @touchend.prevent="stopZoom"
      >
        −
      </button>
    </div>

    <!-- Action row (compact): center (house) + look-down (arrow down) -->
    <div class="flex gap-1 self-stretch">
      <button
        data-nodrag
        class="flex-1 py-1 rounded-md bg-drone-surface border border-drone-border text-drone-text flex items-center justify-center"
        title="Center"
        @click="center"
      >
        <svg class="w-3 h-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round">
          <path d="M12 3L2 12h3v8h6v-6h2v6h6v-8h3L12 3z" />
        </svg>
      </button>
      <button
        data-nodrag
        class="flex-1 py-1 rounded-md bg-drone-surface border border-drone-border text-drone-text flex items-center justify-center"
        title="Look down (nadir)"
        @click="lookDown"
      >
        <svg class="w-3 h-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
          <path d="M12 5v14M5 12l7 7 7-7" />
        </svg>
      </button>
    </div>
  </div>

  <!-- Full variant -->
  <div v-else class="flex items-center gap-4 px-4 py-3 select-none">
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
