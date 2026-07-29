<script setup lang="ts">
import { ref, computed } from 'vue'
import { useTelemetry } from '@/composables/useTelemetry'
import { useApi } from '@/composables/useApi'
import { useToast } from '@/composables/useToast'

// Slide-to-arm toggle. The deliberate drag IS the safety gesture (no confirm
// dialog): drag the knob fully right to arm, fully left to disarm. A tap or a
// partial drag snaps back and does nothing.
const telemetry = useTelemetry()
const api = useApi()
const toast = useToast()

const armed = computed(() => telemetry.armed)

// Track geometry (px). Knob travel = track width - knob - 2*inset.
const TRACK_W = 144
const KNOB = 36
const INSET = 3
const TRAVEL = TRACK_W - KNOB - INSET * 2
const THRESHOLD = 0.65 // fraction of travel required to flip

// Knob left offset (px) while actively dragging; null = resting (armed drives it).
const dragX = ref<number | null>(null)
const busy = ref(false)

// Resting position: left when disarmed, full-right when armed.
const restX = computed(() => (armed.value ? TRAVEL : 0))
const knobLeft = computed(() => INSET + (dragX.value ?? restX.value))

function onPointerDown(ev: PointerEvent) {
  if (busy.value) return
  const knob = ev.currentTarget as HTMLElement
  knob.setPointerCapture?.(ev.pointerId)
  const startPointer = ev.clientX
  const startX = restX.value

  const move = (e: PointerEvent) => {
    const next = startX + (e.clientX - startPointer)
    dragX.value = Math.min(TRAVEL, Math.max(0, next))
  }
  const up = async () => {
    knob.releasePointerCapture?.(ev.pointerId)
    window.removeEventListener('pointermove', move)
    window.removeEventListener('pointerup', up)
    const pos = dragX.value ?? startX
    dragX.value = null // let `armed` drive the resting position
    if (armed.value && pos <= TRAVEL * (1 - THRESHOLD)) {
      await disarm()
    } else if (!armed.value && pos >= TRAVEL * THRESHOLD) {
      await arm()
    }
  }
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', up)
}

async function arm() {
  busy.value = true
  try {
    await api.arm()
    toast.success('Vehicle armed')
  } catch (e: any) {
    toast.error(`Arm failed: ${e.message}`)
  } finally {
    busy.value = false
  }
}

async function disarm() {
  busy.value = true
  try {
    await api.disarm()
    toast.success('Vehicle disarmed')
  } catch (e: any) {
    toast.error(`Disarm failed: ${e.message}`)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div
    class="relative rounded-full border select-none touch-none"
    :class="armed
      ? 'bg-drone-danger/20 border-drone-danger/50'
      : 'bg-drone-surface border-drone-border'"
    :style="{ width: `${TRACK_W}px`, height: `${KNOB + INSET * 2}px` }"
  >
    <!-- Label centered in the track -->
    <span
      class="absolute inset-0 flex items-center justify-center text-xs font-bold pointer-events-none"
      :class="armed ? 'text-drone-danger pr-8' : 'text-drone-muted pl-8'"
    >
      {{ armed ? 'ARMED' : 'DISARMED' }}
    </span>

    <!-- Knob -->
    <div
      class="absolute top-[3px] rounded-full flex items-center justify-center cursor-grab active:cursor-grabbing"
      :class="[
        armed ? 'bg-drone-danger text-white' : 'bg-drone-success text-white',
        dragX === null ? 'transition-[left] duration-200' : '',
      ]"
      :style="{ width: `${KNOB}px`, height: `${KNOB}px`, left: `${knobLeft}px` }"
      @pointerdown="onPointerDown"
    >
      <!-- Directional hint chevrons: point right when disarmed, left when armed -->
      <svg class="w-4 h-4" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
        <template v-if="armed">
          <path d="M15 6l-6 6 6 6" />
          <path d="M11 6l-6 6 6 6" opacity="0.5" />
        </template>
        <template v-else>
          <path d="M9 6l6 6-6 6" />
          <path d="M13 6l6 6-6 6" opacity="0.5" />
        </template>
      </svg>
    </div>
  </div>
</template>
