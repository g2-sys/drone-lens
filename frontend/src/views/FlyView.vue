<script setup lang="ts">
import { ref, watch, onUnmounted } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'
import DroneMap from '@/components/map/DroneMap.vue'
import AttitudeIndicator from '@/components/hud/AttitudeIndicator.vue'
import CompassRing from '@/components/hud/CompassRing.vue'
import TelemetryStrip from '@/components/hud/TelemetryStrip.vue'
import ModeSelector from '@/components/controls/ModeSelector.vue'
import MessagesPanel from '@/components/controls/MessagesPanel.vue'
import VideoPanel from '@/components/video/VideoPanel.vue'
import GimbalJoystick from '@/components/video/GimbalJoystick.vue'

const telemetry = useTelemetry()
const api = useApi()
const toast = useToast()
const showArmConfirm = ref(false)
const showHud = ref(true)

// ArduPilot messages panel. The MSG button shows a red dot while a warning or
// worse (severity <= 4) has been seen recently; it clears when none arrive for
// WARN_WINDOW_MS, so a still-active (repeating) warning keeps it lit.
const showMessages = ref(false)
const activeWarning = ref(false)
const WARN_WINDOW_MS = 32000
let warnTimer: ReturnType<typeof setTimeout> | null = null
watch(
  () => telemetry.lastStatusSeq,
  () => {
    if (telemetry.lastStatusSeverity <= 4) {
      activeWarning.value = true
      if (warnTimer) clearTimeout(warnTimer)
      warnTimer = setTimeout(() => { activeWarning.value = false }, WARN_WINDOW_MS)
    }
  },
)
function openMessages() {
  showMessages.value = true
}
onUnmounted(() => {
  if (warnTimer) clearTimeout(warnTimer)
})

// Which view fills the screen. The other shrinks into the lower-left squircle
// preview. The video feed is always the default primary view on load.
type View = 'video' | 'map'
const primaryView = ref<View>('video')

// Class list for a view layer: full-screen when primary, corner squircle
// preview (tap to make primary) when secondary. Both layers stay mounted at
// all times — we only swap classes — so the video keeps streaming while it is
// the preview and nothing re-initializes on a swap.
function layerClass(view: View): string {
  const base = 'absolute overflow-hidden'
  if (primaryView.value === view) return `${base} inset-0`
  return `${base} bottom-4 left-4 w-[216px] h-[168px] z-[1100] rounded-[1.75rem] border-2 border-white/30 shadow-2xl cursor-pointer active:scale-95 transition-transform`
}

function formatTime(seconds: number): string {
  const m = Math.floor(seconds / 60)
  const s = Math.floor(seconds % 60)
  return `${m}:${s.toString().padStart(2, '0')}`
}

async function handleArm() {
  if (telemetry.armed) {
    try {
      await api.disarm()
      toast.success('Vehicle disarmed')
    } catch (e: any) {
      toast.error(`Disarm failed: ${e.message}`)
    }
  } else {
    showArmConfirm.value = true
  }
}

async function confirmArm() {
  showArmConfirm.value = false
  try {
    await api.arm()
    toast.success('Vehicle armed')
  } catch (e: any) {
    toast.error(`Arm failed: ${e.message}`)
  }
}

async function handleRtl() {
  try {
    await api.rtl()
    toast.warning('RTL activated')
  } catch (e: any) {
    toast.error(`RTL failed: ${e.message}`)
  }
}

async function handleLand() {
  try {
    await api.land()
    toast.info('Landing...')
  } catch (e: any) {
    toast.error(`Land failed: ${e.message}`)
  }
}
</script>

<template>
  <div class="h-full flex flex-col relative">
    <!-- Primary / secondary view area: camera feed + map share the screen.
         One fills the screen, the other becomes a tappable lower-left squircle.
         Both layers stay mounted (class swap only) so the video keeps streaming
         while it is the preview and nothing re-initializes on a swap. -->
    <div class="flex-1 relative overflow-hidden bg-black">
      <!-- Video layer -->
      <div
        :class="layerClass('video')"
        @click="primaryView !== 'video' && (primaryView = 'video')"
      >
        <div class="w-full h-full" :class="{ 'pointer-events-none': primaryView !== 'video' }">
          <VideoPanel />
        </div>
      </div>

      <!-- Map layer -->
      <div
        :class="layerClass('map')"
        @click="primaryView !== 'map' && (primaryView = 'map')"
      >
        <div class="w-full h-full" :class="{ 'pointer-events-none': primaryView !== 'map' }">
          <DroneMap :show-zoom="primaryView === 'map'" />
        </div>
      </div>

      <!-- HUD overlay (top-left, floating over the primary view) -->
      <div
        v-if="showHud"
        class="absolute top-2 left-2 z-[1000] flex gap-2 pointer-events-none"
      >
        <AttitudeIndicator
          :roll="telemetry.roll"
          :pitch="telemetry.pitch"
          :size="100"
        />
        <CompassRing
          :heading="telemetry.heading"
          :size="100"
        />
      </div>

      <!-- HUD toggle button (top-right corner) -->
      <button
        class="absolute top-2 right-2 z-[1000] bg-drone-surface/80 border border-drone-border rounded-lg px-2 py-1.5 text-xs"
        :class="showHud ? 'text-drone-accent' : 'text-drone-muted'"
        @click="showHud = !showHud"
      >
        HUD
      </button>

      <!-- Status text overlay (bottom of view) -->
      <div
        v-if="telemetry.lastStatusText"
        class="absolute bottom-1 left-1 right-1 z-[1000] text-center"
      >
        <span
          class="inline-block px-3 py-1 rounded text-xs font-mono bg-drone-bg/80 border border-drone-border/50 max-w-full truncate"
          :class="
            telemetry.lastStatusSeverity <= 3
              ? 'text-drone-danger'
              : telemetry.lastStatusSeverity <= 4
                ? 'text-drone-warning'
                : 'text-drone-muted'
          "
        >
          {{ telemetry.lastStatusText }}
        </span>
      </div>

      <!-- Flight time badge (top center, when armed) -->
      <div
        v-if="telemetry.armed"
        class="absolute top-2 left-1/2 -translate-x-1/2 z-[1000]"
      >
        <span class="bg-drone-danger/20 border border-drone-danger/40 text-drone-danger rounded-full px-3 py-0.5 text-xs font-bold font-mono">
          {{ formatTime(telemetry.flightTime) }}
        </span>
      </div>

      <!-- Fence breach warning -->
      <div
        v-if="telemetry.fenceBreach"
        class="absolute top-12 left-1/2 -translate-x-1/2 z-[1000] animate-pulse"
      >
        <span class="bg-drone-danger text-white rounded px-3 py-1 text-sm font-bold">
          FENCE BREACH
        </span>
      </div>

      <!-- Gimbal control — a single persistent overlay pinned bottom-right.
           Rendered once (never v-if'd on primaryView) so its /ws/gimbal socket
           stays connected and it floats over whichever view is primary. Sized to
           its content so it only captures touches within its own footprint. -->
      <div class="absolute bottom-4 right-4 z-[1200] scale-150 origin-bottom-right bg-drone-bg/70 backdrop-blur-sm rounded-2xl border border-drone-border/50 shadow-xl">
        <GimbalJoystick compact />
      </div>
    </div>

    <!-- Telemetry strip -->
    <div class="shrink-0">
      <TelemetryStrip />
    </div>

    <!-- Action bar -->
    <div class="flex items-center gap-2 px-3 py-2 bg-drone-surface border-t border-drone-border shrink-0">
      <!-- ARM / DISARM -->
      <button
        class="py-2 px-4 rounded-lg text-sm font-bold transition-colors"
        :class="telemetry.armed
          ? 'bg-drone-danger/20 text-drone-danger border border-drone-danger/50'
          : 'bg-drone-success/20 text-drone-success border border-drone-success/50'"
        @click="handleArm"
      >
        {{ telemetry.armed ? 'DISARM' : 'ARM' }}
      </button>

      <!-- Mode selector -->
      <ModeSelector />

      <!-- Messages -->
      <button
        class="relative py-2 px-3 rounded-lg text-sm font-bold bg-drone-surface border border-drone-border text-drone-text"
        @click="openMessages"
      >
        MSG
        <span
          v-if="activeWarning"
          class="absolute -top-1 -right-1 w-3 h-3 rounded-full bg-drone-danger border border-drone-surface"
        />
      </button>

      <!-- Spacer -->
      <div class="flex-1" />

      <!-- RTL -->
      <button
        class="py-2 px-3 rounded-lg text-sm font-bold bg-drone-warning/20 text-drone-warning border border-drone-warning/50"
        @click="handleRtl"
      >
        RTL
      </button>

      <!-- LAND -->
      <button
        class="py-2 px-3 rounded-lg text-sm font-bold bg-drone-accent/20 text-drone-accent border border-drone-accent/50"
        @click="handleLand"
      >
        LAND
      </button>
    </div>

    <!-- Live ArduPilot messages panel -->
    <MessagesPanel :open="showMessages" @close="showMessages = false" />

    <!-- Arm confirmation dialog -->
    <Teleport to="body">
      <div v-if="showArmConfirm" class="fixed inset-0 bg-black/60 flex items-center justify-center z-[9998]">
        <div class="bg-drone-surface rounded-xl p-6 mx-4 max-w-sm border border-drone-border shadow-2xl">
          <h3 class="text-lg font-bold mb-2">Confirm Arm</h3>
          <p class="text-sm text-drone-muted mb-1">Are you sure you want to arm the vehicle?</p>
          <p class="text-xs text-drone-warning mb-4">Ensure area is clear and props are safe.</p>
          <div class="flex gap-3">
            <button
              class="flex-1 py-2.5 rounded-lg bg-drone-border text-drone-text text-sm"
              @click="showArmConfirm = false"
            >
              Cancel
            </button>
            <button
              class="flex-1 py-2.5 rounded-lg bg-drone-danger text-white font-bold text-sm"
              @click="confirmArm"
            >
              ARM
            </button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>
